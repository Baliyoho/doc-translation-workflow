#!/usr/bin/env python3
"""R2 階段三：正式分批 Gemini Batch API 繁體中文翻譯流水線（鎖定 gemini-3.8-flash、長文件自動切段、術語注入、3M 節流、斷點續跑）。

特點：
- 預設鎖定單一模型 `gemini-3.8-flash`（Batch 5 折），只送純文字不含圖片 token。
- 針對百頁長文件（例如 40～154 頁）自動依頁數／區塊數／字元數切段（Chunking），避免撞上 `maxOutputTokens` 截斷 JSON；
  第 2 段起自動附帶首頁開頭與前段尾端之唯讀脈絡（`context_only_do_not_translate`），維持跨頁人名與術語連貫。
- 自動合併 SQLite `glossary` 表與 `src/glossary_seed.json` 注入 system prompt 並記錄 `glossary_version`（SHA-256）。
- 支援斷點續跑：`ocr_sha256` 一致且所有可譯區塊皆已有譯文的頁自動跳過；純圖片／空白頁零費用直接落地空譯文紀錄。
- 下載結果依 `uid` 精準回填為每頁獨立 `raw_runs/<translate-run>/page_XXXX.json`，與 `src/import_raw_runs.py` 100% 相容。
- `google.genai` 採延遲載入，Windows 無 SDK 環境亦可執行 `--dry-run`、切段規劃與單元測試。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import time
from contextlib import closing
from typing import Any

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import connect
from pipeline_batch_ocr import (
    DEFAULT_MODEL,
    TERMINAL_JOB_STATES,
    default_ocr_run_name,
    estimate_batch_cost_usd,
    load_api_key,
    load_manifest,
    model_slug,
    normalize_job_state,
    save_manifest,
)

REPO_ROOT = _SRC_DIR.parent

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "translations": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "uid": {"type": "STRING"},
                    "text_zh": {"type": "STRING"},
                },
                "required": ["uid", "text_zh"],
            },
        }
    },
    "required": ["translations"],
}


def default_translate_run_name(model_id: str = DEFAULT_MODEL) -> str:
    return f"translate_{model_slug(model_id)}"


def _make_client(env_path: pathlib.Path):
    from google import genai  # 延遲載入

    return genai.Client(api_key=load_api_key(env_path))


def load_merged_glossary_text(
    db_path: pathlib.Path | None,
    glossary_seed: pathlib.Path | None = REPO_ROOT / "src" / "glossary_seed.json",
) -> str:
    """合併 SQLite `glossary` 表與 `glossary_seed.json`（資料庫條目優先覆蓋同名詞條），產出穩定排序對照表文字。"""
    merged: dict[str, dict[str, str]] = {}
    if glossary_seed and glossary_seed.is_file():
        for it in json.loads(glossary_seed.read_text(encoding="utf-8")):
            k = str(it.get("term_en") or "").strip()
            if k:
                merged[k] = {
                    "term_en": k,
                    "term_zh": str(it.get("term_zh") or "").strip(),
                    "notes": str(it.get("notes") or "").strip(),
                }
    if db_path and db_path.is_file():
        with closing(connect(db_path)) as conn:
            for r in conn.execute("SELECT term_en, term_zh, notes FROM glossary ORDER BY term_en").fetchall():
                k = str(r["term_en"] or "").strip()
                if k:
                    merged[k] = {
                        "term_en": k,
                        "term_zh": str(r["term_zh"] or "").strip(),
                        "notes": str(r["notes"] or "").strip(),
                    }
    lines = []
    for k in sorted(merged.keys(), key=lambda s: s.lower()):
        it = merged[k]
        note = f"（{it['notes']}）" if it["notes"] else ""
        lines.append(f"- {it['term_en']} → {it['term_zh']}{note}")
    return "\n".join(lines)


def build_system_prompt(glossary_text: str) -> str:
    return f"""你是專精於 1910–1960 年代冷戰台美關係、美國國務院外交電報與財經史料的專業繁體中文歷史翻譯專家。

任務：你將收到一份歷史檔案的完整內容或其中一段連續頁面（每個文字區塊帶有唯一 `uid`、`block_type` 與英文 OCR 原文）。請充分利用**整份文件的跨頁上下文**（例如第 1 頁出現的人名全稱、機構縮寫與事件背景，沿用到後續頁面的簡稱與發言人），將 `blocks` 陣列中的每個區塊精準翻譯為自然、嚴謹、符合**台灣繁體中文**與歷史公文／財經史學慣用語的譯文。

規則：
1. 嚴格逐一對應：輸入 `blocks` 有多少個 `uid`，輸出 `translations` 陣列就必須包含完全相同數量與名稱的 `uid`，絕不可遺漏、不可合併、不可增刪。若輸入附有 `context_only_do_not_translate` 欄位，該欄位僅供參考前文脈絡與人名譯法，**切勿翻譯、也不要放進 `translations`**。
2. 語言風格：一律使用**台灣繁體中文**與中華民國／冷戰史料慣用語（例：「資訊」非「信息」、「計畫」非「項目」、「會計年度」、「新台幣」、「公函／電報」、「美援會」）；保持原文語氣（外交公文、會議逐字稿、手寫便箋各依其語氣翻譯），不可任意刪減或腦補不存在的事實。
3. 輕度修復明顯 OCR 小錯字：若英文原文因油印模糊出現顯而易見的單字拼寫殘缺，請依整份文件上下文自然翻出正確語意。
4. 表格區塊（`block_type == "table"` 且原文含 `<table>`）：**必須維持完全相同的 HTML `<table><tr><td>...</td></tr></table>` 結構與欄位數**，僅將儲存格內的英文譯為繁體中文；數字、百分比、金額、年份、檔號原樣保留。
5. 戳記與檔號（`seal`、`header`、`footer`）：簡潔準確翻譯（如 `DECLASSIFIED Authority NND 907710` → `已解密／解密文號 NND 907710`），公文電報編號、檔號（如 `893.00/10-2458`、`Desp. No. 196`）與日期準確保留。
6. 人名處理：歷史知名華人依史實姓名譯出（如尹仲容、李國鼎、嚴家淦、楊繼曾、蔣中正）；外國官員或罕見人名於該文件首次出現時譯名並加註原名（如「葉格（Joseph A. Yager）」），後續再出現可簡稱「葉格」或「詹姆士先生」。

核心歷史專有名詞對照表（Glossary，請優先遵循）：
{glossary_text}"""


def _extract_translatable_blocks(page_id: int, page_index: int, ocr_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(ocr_blocks, key=lambda b: (int(b.get("reading_order") or 0), int(b.get("id") or 0)))
    out: list[dict[str, Any]] = []
    for idx, b in enumerate(ordered, start=1):
        bid = int(b.get("id", idx))
        txt = str(b.get("text") or "").strip()
        if txt and str(b.get("block_type") or "") != "image":
            out.append(
                {
                    "uid": f"p{page_id:04d}_b{bid:04d}",
                    "page_id": page_id,
                    "block_id": bid,
                    "page_index": page_index,
                    "block_type": str(b.get("block_type") or "text"),
                    "text_en": txt,
                }
            )
    return out


def inspect_translate_page_state(
    page: dict[str, Any],
    ocr_sha256: str,
    expected_block_ids: set[str],
    trans_dir: pathlib.Path,
) -> str:
    """回傳單頁在譯文底稿目錄的狀態：`done`、`failed` 或 `pending`。"""
    fpath = trans_dir / f"page_{page['id']:04d}.json"
    if not fpath.is_file():
        return "pending"
    try:
        rec = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception:
        return "failed"
    if rec.get("sha256") and rec.get("sha256") != page["sha256"]:
        return "pending"
    if rec.get("ocr_sha256") and rec.get("ocr_sha256") != ocr_sha256:
        return "pending"
    if rec.get("error") or rec.get("parse_error"):
        return "failed"
    if str(rec.get("finish_reason") or "").upper() == "MAX_TOKENS":
        return "failed"
    trans_map = rec.get("translations") or {}
    if expected_block_ids and not all(str(trans_map.get(bid) or "").strip() for bid in expected_block_ids):
        return "failed"
    return "done"


def load_documents_for_translation(
    db_path: pathlib.Path,
    ocr_dir: pathlib.Path,
    trans_dir: pathlib.Path,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """讀取資料庫文件與已完成的 OCR 底稿，回傳文件清單與頁面狀態統計。"""
    counts = {
        "total_docs": 0,
        "total_pages": 0,
        "missing_ocr": 0,
        "ocr_failed": 0,
        "blank_pages": 0,
        "done": 0,
        "failed": 0,
        "pending": 0,
    }
    docs: list[dict[str, Any]] = []

    with closing(connect(db_path)) as conn:
        doc_rows = conn.execute("SELECT id, title, source_rel_path FROM documents ORDER BY id ASC").fetchall()
        counts["total_docs"] = len(doc_rows)
        for d in doc_rows:
            did = int(d["id"])
            tags = [
                str(r["name"])
                for r in conn.execute(
                    """
                    SELECT t.name FROM tags t
                    JOIN document_tags dt ON dt.tag_id = t.id
                    WHERE dt.document_id = ? AND dt.removed = 0
                    ORDER BY t.kind, dt.level, t.name
                    """,
                    (did,),
                ).fetchall()
            ]
            p_rows = conn.execute(
                """
                SELECT id, page_uid, document_id, page_index, media_rel_path, sha256
                FROM pages
                WHERE document_id = ?
                ORDER BY page_index ASC, id ASC
                """,
                (did,),
            ).fetchall()

            doc_pages: list[dict[str, Any]] = []
            for p in p_rows:
                counts["total_pages"] += 1
                pid = int(p["id"])
                ocr_file = ocr_dir / f"page_{pid:04d}.json"
                if not ocr_file.is_file():
                    counts["missing_ocr"] += 1
                    continue
                raw_ocr = ocr_file.read_bytes()
                try:
                    ocr_rec = json.loads(raw_ocr.decode("utf-8"))
                except Exception:
                    counts["ocr_failed"] += 1
                    continue
                if ocr_rec.get("error") or ocr_rec.get("parse_error") or str(ocr_rec.get("finish_reason") or "").upper() == "MAX_TOKENS":
                    counts["ocr_failed"] += 1
                    continue
                if ocr_rec.get("sha256") and ocr_rec.get("sha256") != p["sha256"]:
                    counts["missing_ocr"] += 1
                    continue

                ocr_sha = hashlib.sha256(raw_ocr).hexdigest()
                t_blocks = _extract_translatable_blocks(pid, int(p["page_index"]), ocr_rec.get("blocks") or [])
                expected_bids = {str(b["block_id"]) for b in t_blocks}
                p_dict = {
                    "id": pid,
                    "page_uid": p["page_uid"],
                    "document_id": did,
                    "page_index": int(p["page_index"]),
                    "sha256": p["sha256"],
                    "ocr_sha256": ocr_sha,
                    "blocks": t_blocks,
                    "expected_block_ids": expected_bids,
                    "char_count": sum(len(b["text_en"]) for b in t_blocks),
                }
                if not t_blocks:
                    counts["blank_pages"] += 1
                    p_dict["state"] = "blank"
                else:
                    st = inspect_translate_page_state(p_dict, ocr_sha, expected_bids, trans_dir)
                    counts[st] += 1
                    p_dict["state"] = st
                doc_pages.append(p_dict)

            docs.append(
                {
                    "document_id": did,
                    "title": str(d["title"]),
                    "source_rel_path": str(d["source_rel_path"]),
                    "tags": tags,
                    "pages": doc_pages,
                }
            )
    return docs, counts


def _summarize_context_snippet(pages: list[dict[str, Any]], *, max_chars: int = 1200, from_end: bool = False) -> str:
    """從一組頁面中擷取開頭或結尾的精簡脈絡文字，作為跨段翻譯的唯讀參考。"""
    snippets: list[str] = []
    ordered_pages = list(reversed(pages)) if from_end else pages
    total = 0
    for p in ordered_pages:
        blks = list(reversed(p["blocks"])) if from_end else p["blocks"]
        for b in blks:
            txt = b["text_en"].strip()
            if not txt or "<table" in txt.lower():
                continue
            piece = f"[p.{p['page_index']}] {txt}"
            if total + len(piece) > max_chars and snippets:
                break
            snippets.append(piece[:max_chars])
            total += len(piece)
            if total >= max_chars:
                break
        if total >= max_chars:
            break
    if from_end:
        snippets.reverse()
    return "\n".join(snippets)


def build_translation_chunks(
    docs: list[dict[str, Any]],
    *,
    max_pages_per_chunk: int = 20,
    max_blocks_per_chunk: int = 220,
    max_chars_per_chunk: int = 45_000,
    context_chars: int = 1200,
) -> list[dict[str, Any]]:
    """將每份文件依安全上限切分為 1 或多個連續頁面 chunk（第 2 段起附唯讀前文脈絡）。"""
    all_chunks: list[dict[str, Any]] = []
    for doc in docs:
        non_blank = [p for p in doc["pages"] if p["state"] != "blank"]
        if not non_blank:
            continue

        raw_groups: list[list[dict[str, Any]]] = []
        cur_pages: list[dict[str, Any]] = []
        cur_blocks = 0
        cur_chars = 0

        for p in non_blank:
            pb = len(p["blocks"])
            pc = p["char_count"]
            would_exceed = cur_pages and (
                len(cur_pages) >= max_pages_per_chunk
                or (cur_blocks + pb) > max_blocks_per_chunk
                or (cur_chars + pc) > max_chars_per_chunk
            )
            if would_exceed:
                raw_groups.append(cur_pages)
                cur_pages = []
                cur_blocks = 0
                cur_chars = 0
            cur_pages.append(p)
            cur_blocks += pb
            cur_chars += pc
        if cur_pages:
            raw_groups.append(cur_pages)

        total_parts = len(raw_groups)
        opening_ctx = _summarize_context_snippet(raw_groups[0][:2], max_chars=context_chars, from_end=False) if total_parts > 1 else ""

        for part_idx, grp in enumerate(raw_groups, start=1):
            prev_ctx = (
                _summarize_context_snippet(raw_groups[part_idx - 2][-2:], max_chars=context_chars, from_end=True)
                if part_idx > 1
                else ""
            )
            blocks = [
                {
                    "uid": b["uid"],
                    "page_index": b["page_index"],
                    "block_type": b["block_type"],
                    "text_en": b["text_en"],
                }
                for p in grp
                for b in p["blocks"]
            ]
            states = {p["state"] for p in grp}
            if states == {"done"}:
                chunk_state = "done"
            elif "failed" in states and "pending" not in states:
                chunk_state = "failed"
            else:
                chunk_state = "pending" if "pending" in states else "failed"

            char_total = sum(p["char_count"] for p in grp) + len(opening_ctx) + len(prev_ctx)
            # 粗估 token：英文約 3.5 字元/token，加上 system prompt ~1,500 tokens
            est_in_tokens = int(char_total / 3.5) + 1800
            est_out_tokens = int(sum(p["char_count"] for p in grp) / 2.2) + len(blocks) * 14

            all_chunks.append(
                {
                    "chunk_key": f"doc_{doc['document_id']:04d}_p{part_idx:02d}",
                    "document_id": doc["document_id"],
                    "doc_title": doc["title"],
                    "doc_tags": doc["tags"],
                    "total_doc_pages": len(doc["pages"]),
                    "part_index": part_idx,
                    "total_parts": total_parts,
                    "pages": grp,
                    "page_ids": [p["id"] for p in grp],
                    "blocks": blocks,
                    "block_count": len(blocks),
                    "char_count": sum(p["char_count"] for p in grp),
                    "opening_context": opening_ctx if part_idx > 1 else "",
                    "preceding_context": prev_ctx if part_idx > 1 else "",
                    "state": chunk_state,
                    "est_input_tokens": est_in_tokens,
                    "est_output_tokens": est_out_tokens,
                }
            )
    return all_chunks


def active_in_flight_chunk_keys(manifest: dict[str, Any]) -> tuple[set[str], int, int]:
    in_flight: set[str] = set()
    active_jobs = 0
    enqueued_tokens = 0
    for b in manifest.get("batches") or []:
        st = normalize_job_state(b.get("state"))
        if st not in TERMINAL_JOB_STATES and not b.get("downloaded"):
            active_jobs += 1
            enqueued_tokens += int(b.get("est_input_tokens") or 0)
            for ck in b.get("chunk_keys") or []:
                in_flight.add(str(ck))
    return in_flight, active_jobs, enqueued_tokens


def plan_translate_batches(
    chunks: list[dict[str, Any]],
    *,
    max_requests_per_batch: int = 80,
    max_est_tokens_per_batch: int = 600_000,
) -> list[dict[str, Any]]:
    batches: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    cur_tok = 0
    cur_out = 0

    for ch in chunks:
        tok = int(ch["est_input_tokens"])
        out_tok = int(ch["est_output_tokens"])
        would_exceed = cur and (len(cur) >= max_requests_per_batch or (cur_tok + tok) > max_est_tokens_per_batch)
        if would_exceed:
            batches.append(
                {
                    "chunks": cur,
                    "chunk_count": len(cur),
                    "page_count": sum(len(x["page_ids"]) for x in cur),
                    "block_count": sum(x["block_count"] for x in cur),
                    "est_input_tokens": cur_tok,
                    "est_output_tokens": cur_out,
                }
            )
            cur = []
            cur_tok = 0
            cur_out = 0
        cur.append(ch)
        cur_tok += tok
        cur_out += out_tok

    if cur:
        batches.append(
            {
                "chunks": cur,
                "chunk_count": len(cur),
                "page_count": sum(len(x["page_ids"]) for x in cur),
                "block_count": sum(x["block_count"] for x in cur),
                "est_input_tokens": cur_tok,
                "est_output_tokens": cur_out,
            }
        )
    return batches


def build_translate_batch_jsonl(
    chunks: list[dict[str, Any]],
    glossary_text: str,
    jsonl_path: pathlib.Path,
    *,
    thinking_level: str = "LOW",
) -> pathlib.Path:
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    sys_prompt = build_system_prompt(glossary_text)
    gen_cfg = {
        "temperature": 0.1,
        "maxOutputTokens": 65536,
        "thinkingConfig": {"thinkingLevel": thinking_level.upper()},
        "responseMimeType": "application/json",
        "responseSchema": RESPONSE_SCHEMA,
    }
    tmp_path = jsonl_path.with_suffix(".jsonl.tmp")
    with open(tmp_path, "w", encoding="utf-8") as fp:
        for ch in chunks:
            user_payload: dict[str, Any] = {
                "document_title": ch["doc_title"],
                "document_tags": ch["doc_tags"],
                "total_pages": ch["total_doc_pages"],
                "part": f"{ch['part_index']}/{ch['total_parts']}",
                "blocks": ch["blocks"],
            }
            if ch["opening_context"] or ch["preceding_context"]:
                user_payload["context_only_do_not_translate"] = {
                    "document_opening": ch["opening_context"],
                    "preceding_pages_tail": ch["preceding_context"],
                }
            user_text = (
                "請依整份文件上下文，將以下 JSON 中 `blocks` 內每一個區塊的 `text_en` 譯為台灣繁體中文 `text_zh`，"
                "並嚴格回傳所有 `uid` 對應的譯文：\n\n"
                + json.dumps(user_payload, ensure_ascii=False)
            )
            line_obj = {
                "key": ch["chunk_key"],
                "request": {
                    "systemInstruction": {"parts": [{"text": sys_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_text}]}],
                    "generationConfig": gen_cfg,
                },
            }
            fp.write(json.dumps(line_obj, ensure_ascii=False) + "\n")
    tmp_path.replace(jsonl_path)
    return jsonl_path


def write_blank_page_translations(
    docs: list[dict[str, Any]],
    trans_dir: pathlib.Path,
    *,
    model_id: str,
    prompt_ver: str,
    glossary_ver: str,
) -> int:
    """為無文字可譯的純圖／空白頁直接產出空譯文底稿，避免空耗 API 額度。"""
    written = 0
    trans_dir.mkdir(parents=True, exist_ok=True)
    for doc in docs:
        for p in doc["pages"]:
            if p["state"] != "blank":
                continue
            out_file = trans_dir / f"page_{p['id']:04d}.json"
            if out_file.is_file():
                try:
                    cur = json.loads(out_file.read_text(encoding="utf-8"))
                    if cur.get("ocr_sha256") == p["ocr_sha256"] and not cur.get("error"):
                        continue
                except Exception:
                    pass
            out_file.write_text(
                json.dumps(
                    {
                        "page_id": p["id"],
                        "page_uid": p.get("page_uid", ""),
                        "document_id": p["document_id"],
                        "sha256": p["sha256"],
                        "ocr_sha256": p["ocr_sha256"],
                        "model": model_id,
                        "prompt_version": prompt_ver,
                        "glossary_version": glossary_ver,
                        "finish_reason": "BLANK_SKIPPED",
                        "parse_error": None,
                        "translations": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            written += 1
    return written


def parse_translate_output_jsonl(
    raw_bytes: bytes,
    chunks_by_key: dict[str, dict[str, Any]],
    trans_dir: pathlib.Path,
    *,
    model_id: str,
    prompt_ver: str,
    glossary_ver: str,
    batch_id: str,
    job_name: str,
) -> dict[str, Any]:
    """解析單批翻譯回傳 JSONL，按頁拆分並以 `import_raw_runs.py` 相容格式保存每頁譯文底稿。"""
    trans_dir.mkdir(parents=True, exist_ok=True)
    total_prompt = 0
    total_candidates = 0
    total_thoughts = 0
    ok_pages = 0
    error_pages: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for line in raw_bytes.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        ckey = str(item.get("key") or "")
        ch = chunks_by_key.get(ckey)
        if not ch:
            continue
        seen_keys.add(ckey)

        if item.get("error"):
            err = item["error"]
            for p in ch["pages"]:
                error_pages.append({"page_id": p["id"], "chunk_key": ckey, "error": err})
                (trans_dir / f"page_{p['id']:04d}.json").write_text(
                    json.dumps(
                        {
                            "page_id": p["id"],
                            "page_uid": p.get("page_uid", ""),
                            "document_id": p["document_id"],
                            "sha256": p["sha256"],
                            "ocr_sha256": p["ocr_sha256"],
                            "model": model_id,
                            "prompt_version": prompt_ver,
                            "glossary_version": glossary_ver,
                            "chunk_key": ckey,
                            "batch_id": batch_id,
                            "job_name": job_name,
                            "error": err,
                            "translations": {},
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            continue

        resp = item.get("response") or {}
        usage = resp.get("usageMetadata") or {}
        total_prompt += int(usage.get("promptTokenCount") or 0)
        total_candidates += int(usage.get("candidatesTokenCount") or 0)
        total_thoughts += int(usage.get("thoughtsTokenCount") or 0)

        cands = resp.get("candidates") or []
        finish_reason = str(cands[0].get("finishReason") or "") if cands else ""
        parts = ((cands[0].get("content") or {}).get("parts")) if cands else []
        raw_text = "".join(str(x.get("text") or "") for x in (parts or []) if not x.get("thought"))

        uid_to_zh: dict[str, str] = {}
        parse_err: str | None = None
        try:
            obj = json.loads(raw_text)
            for row in obj.get("translations") or []:
                uid = str(row.get("uid") or "").strip()
                tzh = str(row.get("text_zh") or "")
                if uid:
                    uid_to_zh[uid] = tzh
        except Exception as exc:
            parse_err = f"{type(exc).__name__}: {exc}"

        for p in ch["pages"]:
            pid = p["id"]
            page_trans: dict[str, str] = {}
            missing_bids: list[str] = []
            for b in p["blocks"]:
                bid_str = str(b["block_id"])
                val = uid_to_zh.get(b["uid"], "")
                if val.strip():
                    page_trans[bid_str] = val
                else:
                    missing_bids.append(bid_str)

            page_parse_err = parse_err
            if not page_parse_err and missing_bids:
                page_parse_err = f"missing_translations:{','.join(missing_bids[:10])}"

            if page_parse_err or finish_reason.upper() == "MAX_TOKENS":
                error_pages.append(
                    {
                        "page_id": pid,
                        "chunk_key": ckey,
                        "parse_error": page_parse_err,
                        "finish_reason": finish_reason,
                    }
                )
            else:
                ok_pages += 1

            (trans_dir / f"page_{pid:04d}.json").write_text(
                json.dumps(
                    {
                        "page_id": pid,
                        "page_uid": p.get("page_uid", ""),
                        "document_id": p["document_id"],
                        "sha256": p["sha256"],
                        "ocr_sha256": p["ocr_sha256"],
                        "model": model_id,
                        "prompt_version": prompt_ver,
                        "glossary_version": glossary_ver,
                        "chunk_key": ckey,
                        "batch_id": batch_id,
                        "job_name": job_name,
                        "finish_reason": finish_reason,
                        "parse_error": page_parse_err,
                        "missing_block_ids": missing_bids,
                        "translations": page_trans,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

    missing_chunks = sorted(set(chunks_by_key.keys()) - seen_keys)
    for ck in missing_chunks:
        for p in chunks_by_key[ck]["pages"]:
            error_pages.append({"page_id": p["id"], "chunk_key": ck, "error": "missing_in_batch_output"})

    cost_usd = estimate_batch_cost_usd(model_id, total_prompt, total_candidates, total_thoughts)
    return {
        "batch_id": batch_id,
        "ok_pages": ok_pages,
        "error_pages": len(error_pages),
        "missing_chunks": len(missing_chunks),
        "prompt_tokens": total_prompt,
        "candidates_tokens": total_candidates,
        "thoughts_tokens": total_thoughts,
        "cost_usd": round(cost_usd, 4),
        "errors": error_pages[:20],
    }


def _refresh_and_download_translate_batches(
    client: Any,
    manifest: dict[str, Any],
    manifest_path: pathlib.Path,
    batch_dir: pathlib.Path,
    trans_dir: pathlib.Path,
    chunks_by_key: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    downloaded_now: list[dict[str, Any]] = []
    state_summary: dict[str, int] = {}

    for b in manifest.get("batches") or []:
        if b.get("downloaded"):
            st = normalize_job_state(b.get("state") or "JOB_STATE_SUCCEEDED")
            state_summary[st] = state_summary.get(st, 0) + 1
            continue

        job = client.batches.get(name=b["job_name"])
        st = normalize_job_state(job.state)
        b["state"] = st
        b["last_checked_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        state_summary[st] = state_summary.get(st, 0) + 1

        if st == "JOB_STATE_SUCCEEDED":
            raw_bytes = client.files.download(file=job.dest.file_name)
            raw_out = batch_dir / "outputs" / f"{b['batch_id']}.jsonl"
            raw_out.parent.mkdir(parents=True, exist_ok=True)
            raw_out.write_bytes(raw_bytes)

            sub_chunks = {ck: chunks_by_key[ck] for ck in b["chunk_keys"] if ck in chunks_by_key}
            res = parse_translate_output_jsonl(
                raw_bytes,
                sub_chunks,
                trans_dir,
                model_id=b["model"],
                prompt_ver=b["prompt_version"],
                glossary_ver=b["glossary_version"],
                batch_id=b["batch_id"],
                job_name=b["job_name"],
            )
            b["downloaded"] = True
            b["downloaded_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            b["result"] = res
            downloaded_now.append(res)
            print(
                f"[trans:done] {b['batch_id']}：成功 {res['ok_pages']} 頁、失敗 {res['error_pages']} 頁、實支 USD {res['cost_usd']:.4f}",
                flush=True,
            )
        elif st in TERMINAL_JOB_STATES:
            b["error"] = str(getattr(job, "error", "") or st)
            print(f"[trans:term] {b['batch_id']} 結束狀態：{st}", flush=True)

        save_manifest(manifest_path, manifest)

    return {"state_summary": state_summary, "downloaded_now": downloaded_now}


def run_translate_pipeline(
    data_root: pathlib.Path,
    *,
    env_path: pathlib.Path = REPO_ROOT / ".env",
    model_id: str = DEFAULT_MODEL,
    ocr_run_name: str | None = None,
    translate_run_name: str | None = None,
    glossary_seed: pathlib.Path | None = REPO_ROOT / "src" / "glossary_seed.json",
    thinking_level: str = "LOW",
    max_pages_per_chunk: int = 20,
    max_blocks_per_chunk: int = 220,
    max_chars_per_chunk: int = 45_000,
    max_requests_per_batch: int = 80,
    max_est_tokens_per_batch: int = 600_000,
    max_enqueued_tokens: int = 2_200_000,
    max_active_jobs: int = 3,
    max_batches: int | None = None,
    retry_failed: bool = False,
    only_failed: bool = False,
    force: bool = False,
    submit: bool = False,
    poll: bool = False,
    wait: bool = False,
    poll_interval: int = 20,
    dry_run: bool = False,
    twd_rate: float = 32.5,
) -> dict[str, Any]:
    """執行或預覽 R2 階段三長文件分段翻譯 Batch 流水線。"""
    data_root = data_root.resolve()
    db_path = data_root / "db" / "archive.sqlite"
    ocr_name = ocr_run_name or default_ocr_run_name(model_id)
    trans_name = translate_run_name or default_translate_run_name(model_id)
    ocr_dir = data_root / "raw_runs" / ocr_name
    trans_dir = data_root / "raw_runs" / trans_name
    batch_dir = data_root / "raw_runs" / f"{trans_name}_batch"
    manifest_path = batch_dir / "manifest.json"

    glossary_text = load_merged_glossary_text(db_path, glossary_seed)
    sys_prompt = build_system_prompt(glossary_text)
    prompt_ver = hashlib.sha256(sys_prompt.encode("utf-8")).hexdigest()
    glossary_ver = hashlib.sha256(glossary_text.encode("utf-8")).hexdigest()

    docs, counts = load_documents_for_translation(db_path, ocr_dir, trans_dir)
    all_chunks = build_translation_chunks(
        docs,
        max_pages_per_chunk=max_pages_per_chunk,
        max_blocks_per_chunk=max_blocks_per_chunk,
        max_chars_per_chunk=max_chars_per_chunk,
    )
    chunks_by_key = {ch["chunk_key"]: ch for ch in all_chunks}
    manifest = load_manifest(manifest_path)
    in_flight_keys, active_jobs, enqueued_tokens = active_in_flight_chunk_keys(manifest)

    selected_chunks: list[dict[str, Any]] = []
    for ch in all_chunks:
        if ch["chunk_key"] in in_flight_keys and not force:
            continue
        st = "pending" if force else ch["state"]
        if only_failed:
            if st == "failed":
                selected_chunks.append(ch)
        elif st == "pending" or (retry_failed and st == "failed"):
            selected_chunks.append(ch)

    planned = plan_translate_batches(
        selected_chunks,
        max_requests_per_batch=max_requests_per_batch,
        max_est_tokens_per_batch=max_est_tokens_per_batch,
    )
    if max_batches is not None:
        planned = planned[:max_batches]

    est_in = sum(b["est_input_tokens"] for b in planned)
    est_out = sum(b["est_output_tokens"] for b in planned)
    est_usd = estimate_batch_cost_usd(model_id, est_in, est_out, 0)
    split_docs = sum(1 for d in docs if sum(1 for c in all_chunks if c["document_id"] == d["document_id"]) > 1)

    preview: dict[str, Any] = {
        "dry_run": dry_run or (not submit and not poll),
        "model": model_id,
        "ocr_run_name": ocr_name,
        "translate_run_name": trans_name,
        "counts": counts,
        "total_chunks": len(all_chunks),
        "multi_part_docs": split_docs,
        "active_jobs": active_jobs,
        "enqueued_tokens": enqueued_tokens,
        "planned_batches": [
            {
                "index": i + 1,
                "chunk_count": b["chunk_count"],
                "page_count": b["page_count"],
                "block_count": b["block_count"],
                "est_input_tokens": b["est_input_tokens"],
                "est_output_tokens": b["est_output_tokens"],
            }
            for i, b in enumerate(planned)
        ],
        "planned_pages_total": sum(b["page_count"] for b in planned),
        "est_cost_usd": round(est_usd, 2),
        "est_cost_twd": round(est_usd * twd_rate, 1),
    }

    if dry_run or (not submit and not poll):
        return preview

    blank_written = write_blank_page_translations(
        docs, trans_dir, model_id=model_id, prompt_ver=prompt_ver, glossary_ver=glossary_ver
    )
    client = _make_client(env_path)
    from google.genai import types

    poll_res = _refresh_and_download_translate_batches(
        client, manifest, manifest_path, batch_dir, trans_dir, chunks_by_key
    )

    submitted_now: list[dict[str, Any]] = []
    if submit and planned:
        seq = len(manifest.get("batches") or [])
        idx = 0
        while idx < len(planned):
            _, cur_active, cur_enq = active_in_flight_chunk_keys(manifest)
            bplan = planned[idx]
            need_tok = int(bplan["est_input_tokens"])
            if cur_active >= max_active_jobs or (cur_active > 0 and cur_enq + need_tok > max_enqueued_tokens):
                if not wait:
                    print(
                        f"[trans:throttle] 已達排隊上限（活躍 {cur_active}/{max_active_jobs} 批、約 {cur_enq:,} tokens）；"
                        f"剩餘 {len(planned) - idx} 批待下次送出（或加 --wait）。",
                        flush=True,
                    )
                    break
                time.sleep(poll_interval)
                _refresh_and_download_translate_batches(
                    client, manifest, manifest_path, batch_dir, trans_dir, chunks_by_key
                )
                continue

            seq += 1
            batch_id = f"trans_b{seq:03d}"
            jsonl_path = batch_dir / "requests" / f"{batch_id}.jsonl"
            build_translate_batch_jsonl(bplan["chunks"], glossary_text, jsonl_path, thinking_level=thinking_level)
            size_kb = round(jsonl_path.stat().st_size / 1024, 1)
            print(
                f"[trans:upload] {batch_id}：{bplan['chunk_count']} 段（{bplan['page_count']} 頁，{size_kb} KB）上傳 Files API...",
                flush=True,
            )
            uploaded = client.files.upload(
                file=str(jsonl_path),
                config=types.UploadFileConfig(display_name=f"nara-{batch_id}", mime_type="jsonl"),
            )
            job = client.batches.create(
                model=model_id,
                src=uploaded.name,
                config=types.CreateBatchJobConfig(display_name=f"nara-{batch_id}-{model_slug(model_id)}"),
            )
            entry = {
                "batch_id": batch_id,
                "model": model_id,
                "thinking_level": thinking_level,
                "prompt_version": prompt_ver,
                "glossary_version": glossary_ver,
                "job_name": job.name,
                "src_file": uploaded.name,
                "request_jsonl": str(jsonl_path.relative_to(data_root).as_posix()),
                "chunk_count": bplan["chunk_count"],
                "page_count": bplan["page_count"],
                "chunk_keys": [c["chunk_key"] for c in bplan["chunks"]],
                "est_input_tokens": need_tok,
                "state": normalize_job_state(job.state),
                "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "downloaded": False,
            }
            manifest.setdefault("batches", []).append(entry)
            save_manifest(manifest_path, manifest)
            submitted_now.append({"batch_id": batch_id, "job_name": job.name, "page_count": bplan["page_count"]})
            print(f"[trans:submitted] {batch_id} → {job.name} ({job.state})", flush=True)
            idx += 1

    if poll and wait:
        while True:
            _, cur_active, _ = active_in_flight_chunk_keys(manifest)
            if cur_active == 0:
                break
            print(f"[trans:poll] 尚有 {cur_active} 批翻譯執行中，{poll_interval} 秒後再查...", flush=True)
            time.sleep(poll_interval)
            poll_res = _refresh_and_download_translate_batches(
                client, manifest, manifest_path, batch_dir, trans_dir, chunks_by_key
            )

    preview["dry_run"] = False
    preview["blank_pages_written"] = blank_written
    preview["submitted_now"] = submitted_now
    preview["poll"] = poll_res
    return preview


def main() -> None:
    parser = argparse.ArgumentParser(description="R2 階段三：正式分批長文件翻譯 Batch 流水線（鎖定 gemini-3.8-flash）")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    parser.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--ocr-run", default=None)
    parser.add_argument("--translate-run", default=None)
    parser.add_argument("--glossary-seed", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")
    parser.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    parser.add_argument("--max-pages-per-chunk", type=int, default=20)
    parser.add_argument("--max-blocks-per-chunk", type=int, default=220)
    parser.add_argument("--max-chars-per-chunk", type=int, default=45_000)
    parser.add_argument("--max-requests-per-batch", type=int, default=80)
    parser.add_argument("--max-est-tokens-per-batch", type=int, default=600_000)
    parser.add_argument("--max-enqueued-tokens", type=int, default=2_200_000)
    parser.add_argument("--max-active-jobs", type=int, default=3)
    parser.add_argument("--max-batches", type=int, default=None)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--only-failed", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--poll", action="store_true")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--poll-interval", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    res = run_translate_pipeline(
        args.data_root,
        env_path=args.env_file,
        model_id=args.model,
        ocr_run_name=args.ocr_run,
        translate_run_name=args.translate_run,
        glossary_seed=args.glossary_seed,
        thinking_level=args.thinking_level,
        max_pages_per_chunk=args.max_pages_per_chunk,
        max_blocks_per_chunk=args.max_blocks_per_chunk,
        max_chars_per_chunk=args.max_chars_per_chunk,
        max_requests_per_batch=args.max_requests_per_batch,
        max_est_tokens_per_batch=args.max_est_tokens_per_batch,
        max_enqueued_tokens=args.max_enqueued_tokens,
        max_active_jobs=args.max_active_jobs,
        max_batches=args.max_batches,
        retry_failed=args.retry_failed,
        only_failed=args.only_failed,
        force=args.force,
        submit=args.submit,
        poll=args.poll,
        wait=args.wait,
        poll_interval=args.poll_interval,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
