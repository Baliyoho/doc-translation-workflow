#!/usr/bin/env python3
"""74 頁 Gemini Batch API（5 折）整份文件上下文歷史語境繁體中文翻譯實測（R1b：方案 B 3.8-flash vs 方案 C helium）。"""
from __future__ import annotations

import argparse
import hashlib
import collections
import html
import json
import pathlib
import re
import sqlite3
import time
from typing import Any

from google import genai
from google.genai import types

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

DEFAULT_MODELS = [
    "gemini-3.8-flash",
    "gemini-helium",
]

# 官方付費標準單價（USD / 1M tokens，2026-12）；Batch API 自動乘以 0.5
STANDARD_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),  # 2026-12-31 前半價促銷
    "gemini-helium": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
}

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

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def model_slug(model_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", model_id.lower()).strip("_")


def strip_html_text(text: str) -> str:
    if "<" not in text:
        return text
    s = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    s = re.sub(r"</t[dh]>", "\t", s, flags=re.IGNORECASE)
    s = _HTML_TAG_RE.sub("", s)
    return html.unescape(s).strip()


def load_api_key(env_path: pathlib.Path) -> str:
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("GEMINI_API_KEY="):
            val = s.split("=", 1)[1].strip().strip('"').strip("'")
            if val:
                return val
    raise ValueError(".env 中未設定 GEMINI_API_KEY")


def load_glossary_text(glossary_path: pathlib.Path) -> str:
    items = json.loads(glossary_path.read_text(encoding="utf-8"))
    lines = []
    for it in items:
        note = f"（{it['notes']}）" if it.get("notes") else ""
        lines.append(f"- {it['term_en']} → {it['term_zh']}{note}")
    return "\n".join(lines)


def build_system_prompt(glossary_text: str) -> str:
    return f"""你是專精於 1910–1960 年代冷戰台美關係、美國國務院外交電報與財經史料的專業繁體中文歷史翻譯專家。

任務：你將收到「一整份歷史檔案」的所有頁面與文字區塊（每個區塊帶有唯一 `uid`、`block_type` 與英文 OCR 原文）。請充分利用**整份文件的跨頁上下文**（例如第 1 頁出現的人名全稱、機構縮寫與事件背景，沿用到後續頁面的簡稱與發言人），將每個區塊精準翻譯為自然、嚴謹、符合**台灣繁體中文**與歷史公文／財經史學慣用語的譯文。

規則：
1. 嚴格逐一對應：輸入有多少個 `uid`，輸出 `translations` 陣列就必須包含完全相同數量與名稱的 `uid`，絕不可遺漏、不可合併、不可增刪。
2. 語言風格：一律使用**台灣繁體中文**與中華民國／冷戰史料慣用語（例：「資訊」非「信息」、「計畫」非「項目」、「會計年度」、「新台幣」、「公函／電報」、「美援會」）；保持原文語氣（外交公文、會議逐字稿、手寫便箋各依其語氣翻譯），不可任意刪減或腦補不存在的事實。
3. 輕度修復明顯 OCR 小錯字：若英文原文因油印模糊出現顯而易見的單字拼寫殘缺，請依整份文件上下文自然翻出正確語意。
4. 表格區塊（`block_type == "table"` 且原文含 `<table>`）：**必須維持完全相同的 HTML `<table><tr><td>...</td></tr></table>` 結構與欄位數**，僅將儲存格內的英文譯為繁體中文；數字、百分比、金額、年份、檔號原樣保留。
5. 戳記與檔號（`seal`、`header`、`footer`）：簡潔準確翻譯（如 `DECLASSIFIED Authority NND 907710` → `已解密／解密文號 NND 907710`），公文電報編號、檔號（如 `893.00/10-2458`、`Desp. No. 196`）與日期準確保留。
6. 人名處理：歷史知名華人依史實姓名譯出（如尹仲容、李國鼎、嚴家淦、楊繼曾、蔣中正）；外國官員或罕見人名於該文件首次出現時譯名並加註原名（如「葉格（Joseph A. Yager）」），後續再出現可簡稱「葉格」或「詹姆士先生」。

核心歷史專有名詞對照表（Glossary，請優先遵循）：
{glossary_text}"""


def load_documents_with_ocr(db_path: pathlib.Path, ocr_dir: pathlib.Path) -> list[dict]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    docs = []
    for d in conn.execute("SELECT * FROM documents ORDER BY id").fetchall():
        d_tags = [
            r["name"]
            for r in conn.execute(
                "SELECT t.name FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=? ORDER BY t.name",
                (d["id"],),
            ).fetchall()
        ]
        pages = []
        translatable_blocks = []
        for p in conn.execute("SELECT * FROM pages WHERE document_id=? ORDER BY page_index", (d["id"],)).fetchall():
            pid = p["id"]
            raw = (ocr_dir / f"page_{pid:04d}.json").read_bytes()
            ocr_rec = json.loads(raw)
            if ocr_rec.get("sha256", p["sha256"]) != p["sha256"]:
                raise ValueError(f"OCR 來源影像不符 {pid}")
            p_blks = ocr_rec.get("blocks") or []
            pages.append(
                {
                    "page_id": pid,
                    "sha256": p["sha256"],
                    "ocr_sha256": hashlib.sha256(raw).hexdigest(),
                    "page_index": p["page_index"],
                    "file": pathlib.Path(p["media_rel_path"]).name,
                    "img": p["cache_rel_path"],
                    "rot": p["rotation"],
                    "dup": bool(p["duplicate_flag"]),
                    "blocks": p_blks,
                }
            )
            for b in p_blks:
                txt = (b.get("text") or "").strip()
                if txt and b.get("block_type") != "image":
                    uid = f"p{pid:04d}_b{b['id']:04d}"
                    translatable_blocks.append(
                        {
                            "uid": uid,
                            "page_index": p["page_index"],
                            "block_type": b["block_type"],
                            "text_en": txt,
                        }
                    )
        docs.append(
            {
                "document_id": d["id"],
                "title": d["title"],
                "tags": d_tags,
                "pages": pages,
                "translatable_blocks": translatable_blocks,
            }
        )
    conn.close()
    return docs


def build_translate_jsonl(
    docs: list[dict],
    glossary_text: str,
    jsonl_path: pathlib.Path,
    thinking_level: str,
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
    with open(jsonl_path, "w", encoding="utf-8") as fp:
        for doc in docs:
            user_payload = {
                "document_title": doc["title"],
                "document_tags": doc["tags"],
                "total_pages": len(doc["pages"]),
                "blocks": doc["translatable_blocks"],
            }
            user_text = (
                "請依整份文件上下文，將以下 JSON 中每一個 block 的 `text_en` 譯為台灣繁體中文 `text_zh`，"
                "並嚴格回傳所有 `uid` 對應的譯文：\n\n"
                + json.dumps(user_payload, ensure_ascii=False)
            )
            line_obj = {
                "key": f"doc_{doc['document_id']:02d}",
                "request": {
                    "systemInstruction": {"parts": [{"text": sys_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_text}]}],
                    "generationConfig": gen_cfg,
                },
            }
            fp.write(json.dumps(line_obj, ensure_ascii=False) + "\n")
    return jsonl_path


def estimate_batch_cost(model_id: str, prompt_tokens: int, output_tokens: int, thought_tokens: int) -> float:
    in_p, out_p = STANDARD_PRICING_PER_1M.get(model_id, (1.50, 7.50))
    return 0.5 * ((prompt_tokens / 1_000_000) * in_p + ((output_tokens + thought_tokens) / 1_000_000) * out_p)


def submit_translate_batches(
    client: genai.Client,
    docs: list[dict],
    glossary_text: str,
    data_root: pathlib.Path,
    models: list[str],
    thinking_level: str,
) -> dict:
    batch_dir = data_root / "raw_runs" / "gemini_translate_batch"
    batch_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = batch_dir / f"requests_{len(docs)}docs_{thinking_level.lower()}.jsonl"
    build_translate_jsonl(docs, glossary_text, jsonl_path, thinking_level)
    size_kb = jsonl_path.stat().st_size / 1024
    print(f"已產生整份文件翻譯 Batch JSONL：{jsonl_path}（{len(docs)} 份文件，{size_kb:.1f} KB）", flush=True)

    uploaded = client.files.upload(
        file=str(jsonl_path),
        config=types.UploadFileConfig(display_name=f"nara-translate-{len(docs)}docs", mime_type="jsonl"),
    )
    print(f"Files API 上傳完成：{uploaded.name} (state={uploaded.state})", flush=True)

    jobs_meta_path = batch_dir / "jobs.json"
    meta = json.loads(jobs_meta_path.read_text(encoding="utf-8")) if jobs_meta_path.exists() else {"jobs": {}}

    for mid in models:
        print(f"送出翻譯 Batch Job → {mid} ...", flush=True)
        job = client.batches.create(
            model=mid,
            src=uploaded.name,
            config=types.CreateBatchJobConfig(display_name=f"nara-trans-{len(docs)}d-{model_slug(mid)}"),
        )
        print(f"  建立成功：{job.name} (state={job.state})", flush=True)
        meta["jobs"][mid] = {
            "model": mid,
            "page_sources": {
                str(p["page_id"]): {"sha256": p["sha256"], "ocr_sha256": p["ocr_sha256"]}
                for doc in docs for p in doc["pages"]
            },
            "prompt_version": hashlib.sha256(build_system_prompt(glossary_text).encode()).hexdigest(),
            "glossary_version": hashlib.sha256(glossary_text.encode()).hexdigest(),
            "slug": model_slug(mid),
            "job_name": job.name,
            "src_file": uploaded.name,
            "thinking_level": thinking_level,
            "doc_count": len(docs),
            "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "state": str(job.state),
        }
        jobs_meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def parse_and_save_translate_result(
    client: genai.Client,
    job: Any,
    model_id: str,
    docs: list[dict],
    data_root: pathlib.Path,
    job_info: dict | None = None,
) -> dict:
    slug = model_slug(model_id)
    out_dir = data_root / "raw_runs" / f"translate_{slug}"
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_bytes = client.files.download(file=job.dest.file_name)
    (out_dir / "batch_output.jsonl").write_bytes(raw_bytes)

    docs_by_key = {f"doc_{d['document_id']:02d}": d for d in docs}
    zh_map: dict[str, str] = {}
    total_prompt = 0
    total_candidates = 0
    total_thoughts = 0
    ok_docs = 0
    error_docs = []
    expected_uids = sum(len(d["translatable_blocks"]) for d in docs)

    for line in raw_bytes.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        key = item.get("key", "")
        doc = docs_by_key.get(key)
        if not doc:
            continue
        if item.get("error"):
            error_docs.append({"doc_id": doc["document_id"], "title": doc["title"], "error": item["error"]})
            continue

        resp = item.get("response") or {}
        usage = resp.get("usageMetadata") or {}
        pt = int(usage.get("promptTokenCount") or 0)
        ct = int(usage.get("candidatesTokenCount") or 0)
        tt = int(usage.get("thoughtsTokenCount") or 0)
        total_prompt += pt
        total_candidates += ct
        total_thoughts += tt

        cands = resp.get("candidates") or []
        finish_reason = str(cands[0].get("finishReason") or "") if cands else ""
        parts = ((cands[0].get("content") or {}).get("parts")) if cands else []
        raw_text = "".join(str(x.get("text") or "") for x in (parts or []) if not x.get("thought"))

        parse_err = None
        doc_trans = {}
        try:
            obj = json.loads(raw_text)
            for row in obj.get("translations") or []:
                uid = str(row.get("uid") or "")
                tzh = str(row.get("text_zh") or "")
                if uid:
                    doc_trans[uid] = tzh
                    zh_map[uid] = tzh
            ok_docs += 1
        except Exception as exc:
            parse_err = f"{type(exc).__name__}: {exc}"
            error_docs.append({"doc_id": doc["document_id"], "title": doc["title"], "error": parse_err, "finish": finish_reason})

        doc_expected = [b["uid"] for b in doc["translatable_blocks"]]
        missing = [u for u in doc_expected if u not in doc_trans]
        doc_rec = {
            "document_id": doc["document_id"],
            "title": doc["title"],
            "model": model_id,
            "finish_reason": finish_reason,
            "parse_error": parse_err,
            "usage": {"prompt_tokens": pt, "candidates_tokens": ct, "thoughts_tokens": tt},
            "expected_blocks": len(doc_expected),
            "translated_blocks": len(doc_expected) - len(missing),
            "missing_uids": missing,
            "translations": doc_trans,
        }
        (out_dir / f"doc_{doc['document_id']:02d}.json").write_text(json.dumps(doc_rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 落地逐頁翻譯結果（與 OCR 區塊一一對應）
    matched_uids = 0
    total_zh_chars = 0
    for doc in docs:
        for p in doc["pages"]:
            pid = p["page_id"]
            p_trans = {}
            for b in p["blocks"]:
                uid = f"p{pid:04d}_b{b['id']:04d}"
                if uid in zh_map:
                    p_trans[str(b["id"])] = zh_map[uid]
                    matched_uids += 1
                    total_zh_chars += len(strip_html_text(zh_map[uid]))
            (out_dir / f"page_{pid:04d}.json").write_text(
                json.dumps({"page_id": pid, "document_id": doc["document_id"], "model": model_id,
                            **(job_info or {}).get("page_sources", {}).get(str(pid), {}),
                            "prompt_version": (job_info or {}).get("prompt_version"),
                            "glossary_version": (job_info or {}).get("glossary_version"),
                            "translations": p_trans}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    cost_74p = estimate_batch_cost(model_id, total_prompt, total_candidates, total_thoughts)
    proj_6464p = cost_74p * (6464 / 74)
    # 讀入 3.8-flash OCR 實付費用以便計算「OCR + 翻譯」合計
    ocr_sum_path = data_root / "raw_runs" / "gemini_gemini_3_8_flash" / "summary.json"
    ocr_74p = json.loads(ocr_sum_path.read_text(encoding="utf-8")).get("batch_cost_usd_74p", 0.2428) if ocr_sum_path.exists() else 0.2428
    ocr_6464p = ocr_74p * (6464 / 74)

    summary = {
        "model": model_id,
        "slug": slug,
        "job_name": job.name,
        "doc_count": len(docs),
        "ok_docs": ok_docs,
        "error_docs": error_docs,
        "expected_blocks": expected_uids,
        "translated_blocks": matched_uids,
        "coverage_pct": round(matched_uids * 100 / max(1, expected_uids), 2),
        "total_zh_chars": total_zh_chars,
        "prompt_tokens": total_prompt,
        "candidates_tokens": total_candidates,
        "thoughts_tokens": total_thoughts,
        "translate_cost_usd_74p": round(cost_74p, 4),
        "projected_translate_cost_usd_6464p": round(proj_6464p, 2),
        "combined_with_38flash_ocr_usd_74p": round(cost_74p + ocr_74p, 4),
        "projected_combined_usd_6464p": round(proj_6464p + ocr_6464p, 2),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def poll_translate_batches(
    client: genai.Client,
    docs: list[dict],
    data_root: pathlib.Path,
    models: list[str],
    poll_interval: int,
    wait: bool,
) -> dict[str, dict]:
    batch_dir = data_root / "raw_runs" / "gemini_translate_batch"
    jobs_meta_path = batch_dir / "jobs.json"
    meta = json.loads(jobs_meta_path.read_text(encoding="utf-8"))
    done_states = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
    summaries: dict[str, dict] = {}

    while True:
        pending = []
        for mid in models:
            jinfo = meta["jobs"].get(mid)
            if not jinfo or mid in summaries:
                continue
            job = client.batches.get(name=jinfo["job_name"])
            state = str(job.state).split(".")[-1]
            jinfo["state"] = state
            print(f"[{time.strftime('%H:%M:%S')}] translate/{mid:<18} {state}", flush=True)
            if state == "JOB_STATE_SUCCEEDED":
                s = parse_and_save_translate_result(client, job, mid, docs, data_root, jinfo)
                summaries[mid] = s
                jinfo["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                print(
                    f"  ✅ {mid} 完成：{s['ok_docs']}/{s['doc_count']} 份文件, "
                    f"覆蓋 {s['translated_blocks']}/{s['expected_blocks']} 塊 ({s['coverage_pct']}%), "
                    f"中文字 {s['total_zh_chars']:,}, tokens(in={s['prompt_tokens']:,}, out={s['candidates_tokens']:,}, think={s['thoughts_tokens']:,}), "
                    f"翻譯實付=${s['translate_cost_usd_74p']:.4f} (6464頁翻譯=${s['projected_translate_cost_usd_6464p']:.2f}｜含3.8-flash OCR=${s['projected_combined_usd_6464p']:.2f})",
                    flush=True,
                )
            elif state in done_states:
                err = str(getattr(job, "error", None))
                jinfo["error"] = err
                summaries[mid] = {"model": mid, "state": state, "error": err}
                print(f"  ❌ {mid} 結束於 {state}: {err}", flush=True)
            else:
                pending.append(mid)

        jobs_meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not pending or not wait:
            break
        time.sleep(poll_interval)
    return summaries


def build_translate_compare_html(db_path: pathlib.Path, ocr_dir: pathlib.Path, data_root: pathlib.Path) -> pathlib.Path:
    """產出方案 B（3.8-flash）vs 方案 C（helium）中文動態疊層並陳對照預覽頁。"""
    docs = load_documents_with_ocr(db_path, ocr_dir)
    dir_b = data_root / "raw_runs" / "translate_gemini_3_8_flash"
    dir_c = data_root / "raw_runs" / "translate_gemini_helium"

    sum_b = json.loads((dir_b / "summary.json").read_text(encoding="utf-8")) if (dir_b / "summary.json").exists() else {}
    sum_c = json.loads((dir_c / "summary.json").read_text(encoding="utf-8")) if (dir_c / "summary.json").exists() else {}

    all_tags: set[str] = set()
    docs_out = []
    for d in docs:
        all_tags.update(d["tags"])
        pages_out = []
        for p in d["pages"]:
            pid = p["page_id"]
            tb = json.loads((dir_b / f"page_{pid:04d}.json").read_text(encoding="utf-8")).get("translations", {}) if (dir_b / f"page_{pid:04d}.json").exists() else {}
            tc = json.loads((dir_c / f"page_{pid:04d}.json").read_text(encoding="utf-8")).get("translations", {}) if (dir_c / f"page_{pid:04d}.json").exists() else {}
            blks_out = []
            for b in p["blocks"]:
                bid = str(b["id"])
                zb = tb.get(bid, "")
                zc = tc.get(bid, "")
                blks_out.append(
                    {
                        "id": b["id"],
                        "o": b["reading_order"],
                        "t": b["block_type"],
                        "b": b["bbox"],
                        "en": b["text"],
                        "en_plain": b.get("plain_text", b["text"]),
                        "zb": zb,
                        "zb_plain": strip_html_text(zb),
                        "zc": zc,
                        "zc_plain": strip_html_text(zc),
                        "html": bool(b.get("is_html")) or ("<table" in zb.lower()) or ("<table" in zc.lower()),
                    }
                )
            pages_out.append(
                {
                    "id": pid,
                    "idx": p["page_index"],
                    "file": p["file"],
                    "img": p["img"],
                    "rot": p["rot"],
                    "dup": p["dup"],
                    "blocks": blks_out,
                }
            )
        docs_out.append({"id": d["document_id"], "title": d["title"], "tags": d["tags"], "pages": pages_out})

    payload = json.dumps(
        {"tags": sorted(all_tags), "summary": {"B": sum_b, "C": sum_c}, "docs": docs_out},
        ensure_ascii=False,
    ).replace("</script>", "<\\/script>")

    html_doc = f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>中文動態疊層並陳對照（方案 B: 3.8-flash vs 方案 C: helium｜74 頁實測）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", sans-serif; display: flex; height: 100vh; background: #111318; color: #e6e8ec; overflow: hidden; }}
  aside {{ width: 255px; min-width: 230px; border-right: 1px solid #262b35; display: flex; flex-direction: column; background: #171a21; }}
  .pad {{ padding: 10px; border-bottom: 1px solid #262b35; }}
  .brand {{ font-weight: 700; font-size: 13px; margin-bottom: 6px; color: #f8fafc; }}
  input[type=search] {{ width: 100%; padding: 7px 9px; border-radius: 6px; border: 1px solid #353c4a; background: #0e1014; color: #fff; font-size: 12px; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px; max-height: 86px; overflow: auto; }}
  .tag {{ font-size: 10.5px; padding: 2px 7px; border-radius: 99px; background: #232834; color: #b8c0cf; cursor: pointer; }}
  .tag.active {{ background: #2563eb; color: #fff; }}
  .doc-list {{ flex: 1; overflow: auto; padding: 7px; }}
  .doc-item {{ padding: 7px 8px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; font-size: 12px; border: 1px solid transparent; }}
  .doc-item:hover {{ background: #212633; }}
  .doc-item.active {{ background: #1e2f52; border-color: #3b82f6; }}
  .doc-meta {{ font-size: 10.5px; color: #8c95a6; margin-top: 2px; }}
  .search-hit {{ padding: 6px 8px; border-radius: 6px; background: #1d222e; margin-bottom: 5px; cursor: pointer; font-size: 11px; border-left: 3px solid #f59e0b; }}
  .search-hit:hover {{ background: #283041; }}

  main {{ flex: 1; display: flex; flex-direction: column; min-width: 0; }}
  header {{ padding: 8px 12px; border-bottom: 1px solid #262b35; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: #171a21; font-size: 12px; }}
  button {{ padding: 5px 9px; border-radius: 6px; border: 1px solid #353c4a; background: #232834; color: #e6e8ec; cursor: pointer; font-size: 12px; }}
  button.primary {{ background: #2563eb; border-color: #3b82f6; color: #fff; }}
  button:hover {{ filter: brightness(1.12); }}
  .badge {{ display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 99px; font-size: 11px; font-weight: 600; }}
  .badge.b {{ background: rgba(245, 158, 11, 0.16); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.4); }}
  .badge.c {{ background: rgba(167, 139, 250, 0.16); color: #c4b5fd; border: 1px solid rgba(167, 139, 250, 0.4); }}
  .badge.en {{ background: rgba(56, 189, 248, 0.16); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.4); }}

  .stage {{ flex: 1; overflow: auto; padding: 10px; display: grid; grid-template-columns: 1fr 1fr; gap: 10px; align-items: start; }}
  .pane {{ display: flex; flex-direction: column; align-items: center; min-width: 0; background: #161920; border: 1px solid #262b35; border-radius: 8px; padding: 8px; }}
  .pane-head {{ width: 100%; display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; font-size: 12px; gap: 6px; }}
  .page-wrap {{ position: relative; display: inline-block; max-width: 100%; background: #000; box-shadow: 0 6px 24px rgba(0,0,0,.45); cursor: pointer; }}
  .page-wrap img {{ display: block; max-height: calc(100vh - 148px); width: auto; max-width: 100%; user-select: none; }}
  .overlay {{ position: absolute; inset: 0; pointer-events: none; }}
  .overlay.interactive {{ pointer-events: auto; }}

  .blk {{ position: absolute; border: 1px solid rgba(56, 189, 248, 0.65); background: rgba(15, 23, 42, 0.10); overflow: hidden; transition: border-color .1s; }}
  .blk.filled {{ background: rgba(251, 248, 239, 0.94); border: 1px solid rgba(180, 150, 90, 0.45); color: #18181b; padding: 2px 4px; line-height: 1.24; white-space: pre-wrap; overflow: auto; }}
  .blk.filled.t-seal {{ background: rgba(254, 242, 242, 0.92); border-color: rgba(239, 68, 68, 0.5); color: #991b1b; font-weight: 600; }}
  .blk.filled.t-title {{ font-weight: 700; color: #111827; }}
  .blk.filled.t-table {{ background: rgba(255, 255, 255, 0.96); padding: 2px; }}
  .blk.filled.t-table table {{ border-collapse: collapse; width: 100%; font-size: 9px; line-height: 1.15; }}
  .blk.filled.t-table td, .blk.filled.t-table th {{ border: 1px solid #94a3b8; padding: 1px 3px; }}
  .blk.t-img {{ border: 1px dashed rgba(148, 163, 184, 0.55); background: transparent !important; }}
  .blk.hit {{ border: 2.5px solid #2563eb !important; box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.35); z-index: 6; }}
  .blk:hover {{ border: 2px solid #f59e0b; z-index: 7; }}

  .inspector {{ width: 390px; min-width: 320px; border-left: 1px solid #262b35; background: #171a21; display: flex; flex-direction: column; overflow: hidden; }}
  .tabs {{ display: flex; border-bottom: 1px solid #262b35; }}
  .tab {{ flex: 1; padding: 9px 6px; text-align: center; font-size: 12px; cursor: pointer; color: #94a3b8; border-bottom: 2px solid transparent; }}
  .tab.active {{ color: #fff; font-weight: 600; border-bottom-color: #3b82f6; background: #1d222e; }}
  .insp-body {{ flex: 1; overflow: auto; padding: 10px; font-size: 12px; line-height: 1.55; }}
  .card {{ background: #11141b; border: 1px solid #262b35; border-radius: 7px; padding: 9px; margin-bottom: 10px; }}
  .card-title {{ font-weight: 700; font-size: 12px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }}
  .pill {{ display: inline-block; padding: 1px 6px; border-radius: 4px; background: #232834; font-size: 10.5px; margin-right: 4px; color: #cbd5e1; }}
  .txtbox {{ white-space: pre-wrap; word-break: break-word; font-size: 12.5px; background: #0b0d12; padding: 8px 9px; border-radius: 5px; color: #f1f5f9; border: 1px solid #1f2430; max-height: 240px; overflow: auto; }}
  .txtbox.en {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; color: #94a3b8; }}
  .tbl-preview {{ overflow: auto; background: #fff; color: #111; padding: 6px; border-radius: 5px; font-size: 11px; max-height: 240px; }}
  .tbl-preview table {{ border-collapse: collapse; width: 100%; }}
  .tbl-preview td, .tbl-preview th {{ border: 1px solid #999; padding: 3px 5px; text-align: left; vertical-align: top; }}
  table.stat {{ width: 100%; border-collapse: collapse; font-size: 11.5px; }}
  table.stat th, table.stat td {{ border-bottom: 1px solid #262b35; padding: 5px 4px; text-align: left; }}
  table.stat th {{ color: #94a3b8; font-weight: 600; }}
</style>
</head>
<body>
<aside>
  <div class="pad">
    <div class="brand">中文動態疊層：方案 B vs C</div>
    <input id="q" type="search" placeholder="中英文全文檢索（尹仲容 / 美援 / 公論報 / Sugar）..." />
    <div id="tags" class="tags"></div>
  </div>
  <div id="list" class="doc-list"></div>
</aside>
<main>
  <header>
    <button id="prev">← 上一頁</button>
    <span id="pageInfo"></span>
    <button id="next">下一頁 →</button>
    <span style="flex:1"></span>
    <button id="modeBtn" class="primary">模式：中文動態疊層（空白鍵切原圖）</button>
    <button id="viewBtn">視圖：方案 B vs 方案 C</button>
  </header>
  <div id="stage" class="stage"></div>
</main>
<div class="inspector">
  <div class="tabs">
    <div class="tab active" data-tab="block">逐塊譯文比對</div>
    <div class="tab" data-tab="full">整頁譯文對照</div>
    <div class="tab" data-tab="stats">74 頁翻譯總表與費用</div>
  </div>
  <div id="inspBody" class="insp-body"></div>
</div>
<script>
const DATA = {payload};
let activeTag = null;
let curDocIdx = 0;
let curPageIdx = 0;
let displayMode = "zh"; // zh | box | orig
let viewPair = "BC"; // BC | origB | origC
let activeTab = "block";
let selBlockId = null;
let searchQuery = "";

const tagsEl = document.getElementById("tags");
const listEl = document.getElementById("list");
const stageEl = document.getElementById("stage");
const pageInfoEl = document.getElementById("pageInfo");
const inspBodyEl = document.getElementById("inspBody");

function esc(s) {{
  return String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
}}

function autoFontSize(textLen, boxH, boxW) {{
  // 依框面積與中文字數估計舒適閱讀字級（px）
  const area = Math.max(100, boxH * boxW);
  const density = Math.sqrt(area / Math.max(8, textLen));
  const px = Math.max(8.5, Math.min(13.5, density * 0.24));
  return px.toFixed(1) + "px";
}}

function renderTags() {{
  tagsEl.innerHTML = "";
  const allBtn = document.createElement("span");
  allBtn.className = "tag" + (!activeTag ? " active" : "");
  allBtn.textContent = "全部 (" + DATA.docs.length + ")";
  allBtn.onclick = () => {{ activeTag = null; renderTags(); renderList(); }};
  tagsEl.appendChild(allBtn);
  for (const t of DATA.tags) {{
    const el = document.createElement("span");
    el.className = "tag" + (activeTag === t ? " active" : "");
    el.textContent = t.length > 15 ? t.slice(0, 15) + "…" : t;
    el.title = t;
    el.onclick = () => {{ activeTag = (activeTag === t ? null : t); renderTags(); renderList(); }};
    tagsEl.appendChild(el);
  }}
}}

function renderList() {{
  listEl.innerHTML = "";
  const q = searchQuery.trim().toLowerCase();
  if (q.length >= 2) {{
    let count = 0;
    DATA.docs.forEach((d, di) => {{
      d.pages.forEach((p, pi) => {{
        const hit = p.blocks.find(b =>
          (b.zc_plain || "").toLowerCase().includes(q) ||
          (b.zb_plain || "").toLowerCase().includes(q) ||
          (b.en_plain || "").toLowerCase().includes(q)
        );
        if (hit && count < 80) {{
          count++;
          const div = document.createElement("div");
          div.className = "search-hit";
          const sn = (hit.zc_plain || hit.zb_plain || hit.en_plain).slice(0, 85);
          div.innerHTML = `<div style="font-weight:600;margin-bottom:2px;">${{esc(d.title)}} · p.${{p.idx}}</div><div style="color:#b8c0cf">${{esc(sn)}}</div>`;
          div.onclick = () => {{ curDocIdx = di; curPageIdx = pi; selBlockId = hit.id; activeTab = "block"; syncTabs(); renderPage(); }};
          listEl.appendChild(div);
        }}
      }});
    }});
    if (count === 0) listEl.innerHTML = '<div style="padding:12px;color:#8c95a6;font-size:12px;">找不到符合內容</div>';
    return;
  }}
  DATA.docs.forEach((d, di) => {{
    if (activeTag && !d.tags.includes(activeTag)) return;
    const div = document.createElement("div");
    div.className = "doc-item" + (di === curDocIdx ? " active" : "");
    div.innerHTML = `<div>${{esc(d.title)}}</div><div class="doc-meta">${{d.pages.length}} 頁 · ${{esc(d.tags.slice(0,2).join(" / "))}}</div>`;
    div.onclick = () => {{ curDocIdx = di; curPageIdx = 0; selBlockId = null; renderList(); renderPage(); }};
    listEl.appendChild(div);
  }});
}}

function buildPane(page, mode) {{
  // mode: "orig" | "B" | "C"
  const pane = document.createElement("div");
  pane.className = "pane";
  const head = document.createElement("div");
  head.className = "pane-head";
  if (mode === "orig") {{
    head.innerHTML = `<div><span class="badge en">英文原圖</span></div><span style="color:#94a3b8;">點擊任意處開關疊層</span>`;
  }} else if (mode === "B") {{
    head.innerHTML = `<div><span class="badge b">方案 B：gemini-3.8-flash 譯文</span></div><span style="color:#94a3b8;">底稿：3.8-flash OCR</span>`;
  }} else {{
    head.innerHTML = `<div><span class="badge c">方案 C：gemini-helium 譯文</span></div><span style="color:#94a3b8;">底稿：3.8-flash OCR</span>`;
  }}
  pane.appendChild(head);

  const wrap = document.createElement("div");
  wrap.className = "page-wrap";
  const img = document.createElement("img");
  img.src = page.img;
  wrap.appendChild(img);

  if (mode !== "orig" && displayMode !== "orig") {{
    const ov = document.createElement("div");
    ov.className = "overlay interactive";
    for (const b of page.blocks) {{
      const [y1, x1, y2, x2] = b.b;
      const box = document.createElement("div");
      const zh = mode === "B" ? b.zb : b.zc;
      const zhPlain = mode === "B" ? b.zb_plain : b.zc_plain;
      const isImg = b.t === "image" || !zh;
      let cls = "blk";
      if (displayMode === "zh" && !isImg) cls += " filled";
      if (isImg) cls += " t-img";
      if (b.t === "seal") cls += " t-seal";
      if (b.t === "doc_title" || b.t === "paragraph_title") cls += " t-title";
      if (b.html) cls += " t-table";
      if (b.id === selBlockId) cls += " hit";
      box.className = cls;
      box.style.top = (y1 / 10) + "%";
      box.style.left = (x1 / 10) + "%";
      box.style.height = Math.max(1.0, (y2 - y1) / 10) + "%";
      box.style.width = Math.max(1.0, (x2 - x1) / 10) + "%";
      if (displayMode === "zh" && !isImg) {{
        if (b.html && zh.toLowerCase().includes("<table")) {{
          box.innerHTML = zh;
        }} else {{
          box.style.fontSize = autoFontSize(zhPlain.length, y2 - y1, x2 - x1);
          box.textContent = zh;
        }}
      }}
      box.title = `#${{b.o}} [${{b.t}}] ${{zhPlain.slice(0, 60)}}`;
      box.onclick = (e) => {{
        e.stopPropagation();
        selBlockId = b.id;
        activeTab = "block";
        syncTabs();
        renderPage();
      }};
      ov.appendChild(box);
    }}
    wrap.appendChild(ov);
  }}
  wrap.onclick = () => {{
    displayMode = displayMode === "zh" ? "orig" : "zh";
    renderPage();
  }};
  pane.appendChild(wrap);
  return pane;
}}

function renderTextOrTable(txt, isHtml, isEn) {{
  if (isHtml && (txt || "").toLowerCase().includes("<table")) {{
    return `<div class="tbl-preview">${{txt}}</div>`;
  }}
  return `<div class="txtbox${{isEn ? " en" : ""}}">${{esc(txt || "（無文字）")}}</div>`;
}}

function renderInspector(page) {{
  if (activeTab === "stats") {{
    const sb = DATA.summary.B || {{}};
    const sc = DATA.summary.C || {{}};
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title">74 頁翻譯實測與 6,464 頁推估（Batch 5 折）</div>
        <table class="stat">
          <tr><th>指標</th><th>方案 B (3.8-flash)</th><th>方案 C (helium)</th></tr>
          <tr><td>成功文件數</td><td>${{sb.ok_docs ?? "-"}} / ${{sb.doc_count ?? "-"}}</td><td>${{sc.ok_docs ?? "-"}} / ${{sc.doc_count ?? "-"}}</td></tr>
          <tr><td>區塊覆蓋率</td><td>${{sb.translated_blocks ?? "-"}}/${{sb.expected_blocks ?? "-"}} (${{sb.coverage_pct ?? "-"}}%)</td><td>${{sc.translated_blocks ?? "-"}}/${{sc.expected_blocks ?? "-"}} (${{sc.coverage_pct ?? "-"}}%)</td></tr>
          <tr><td>譯文總字數</td><td>${{(sb.total_zh_chars || 0).toLocaleString()}}</td><td>${{(sc.total_zh_chars || 0).toLocaleString()}}</td></tr>
          <tr><td>Input tokens</td><td>${{(sb.prompt_tokens || 0).toLocaleString()}}</td><td>${{(sc.prompt_tokens || 0).toLocaleString()}}</td></tr>
          <tr><td>Output tokens</td><td>${{(sb.candidates_tokens || 0).toLocaleString()}}</td><td>${{(sc.candidates_tokens || 0).toLocaleString()}}</td></tr>
          <tr><td>Thinking tokens</td><td>${{(sb.thoughts_tokens || 0).toLocaleString()}}</td><td>${{(sc.thoughts_tokens || 0).toLocaleString()}}</td></tr>
          <tr><td>74 頁純翻譯實付</td><td><b>$${{(sb.translate_cost_usd_74p || 0).toFixed(4)}}</b></td><td><b>$${{(sc.translate_cost_usd_74p || 0).toFixed(4)}}</b></td></tr>
          <tr><td>6,464 頁純翻譯推估</td><td><b>$${{(sb.projected_translate_cost_usd_6464p || 0).toFixed(2)}}</b></td><td><b>$${{(sc.projected_translate_cost_usd_6464p || 0).toFixed(2)}}</b></td></tr>
          <tr><td>6,464 頁合計<br><span style="font-size:10px;color:#94a3b8;">(含 3.8-flash OCR)</span></td><td><b style="color:#fcd34d">$${{(sb.projected_combined_usd_6464p || 0).toFixed(2)}}</b></td><td><b style="color:#c4b5fd">$${{(sc.projected_combined_usd_6464p || 0).toFixed(2)}}</b></td></tr>
        </table>
      </div>`;
    return;
  }}

  if (activeTab === "full") {{
    const bTxt = page.blocks.filter(b => b.zb_plain).map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.zb_plain}}`).join("\\n\\n");
    const cTxt = page.blocks.filter(b => b.zc_plain).map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.zc_plain}}`).join("\\n\\n");
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title"><span>方案 B：gemini-3.8-flash 整頁譯文</span><span class="badge b">3.8-flash</span></div>
        <div class="txtbox" style="max-height:36vh;">${{esc(bTxt)}}</div>
      </div>
      <div class="card">
        <div class="card-title"><span>方案 C：gemini-helium 整頁譯文</span><span class="badge c">helium</span></div>
        <div class="txtbox" style="max-height:36vh;">${{esc(cTxt)}}</div>
      </div>`;
    return;
  }}

  const b = page.blocks.find(x => x.id === selBlockId) || page.blocks.find(x => x.zc || x.zb);
  if (!b) {{
    inspBodyEl.innerHTML = `<div class="card" style="color:#94a3b8;">本頁無文字區塊。</div>`;
    return;
  }}
  inspBodyEl.innerHTML = `
    <div style="margin-bottom:8px;"><span class="pill">#${{b.o}}</span><span class="pill">${{esc(b.t)}}</span><span class="pill">bbox [${{b.b.join(",")}}]</span></div>
    <div class="card">
      <div class="card-title"><span>方案 B 譯文</span><span class="badge b">gemini-3.8-flash</span></div>
      ${{renderTextOrTable(b.zb, b.html, false)}}
    </div>
    <div class="card">
      <div class="card-title"><span>方案 C 譯文</span><span class="badge c">gemini-helium</span></div>
      ${{renderTextOrTable(b.zc, b.html, false)}}
    </div>
    <div class="card">
      <div class="card-title"><span>英文 OCR 原文</span><span class="badge en">3.8-flash OCR</span></div>
      ${{renderTextOrTable(b.en, b.html, true)}}
    </div>`;
}}

function syncTabs() {{
  document.querySelectorAll(".tab").forEach(el => el.classList.toggle("active", el.dataset.tab === activeTab));
}}

function renderPage() {{
  const doc = DATA.docs[curDocIdx];
  const page = doc.pages[curPageIdx];
  pageInfoEl.innerHTML = `<b>${{esc(doc.title)}}</b> · 第 ${{page.idx}}/${{doc.pages.length}} 頁（<code>${{esc(page.file)}}</code>）`;
  stageEl.innerHTML = "";
  if (viewPair === "BC") {{
    stageEl.appendChild(buildPane(page, "B"));
    stageEl.appendChild(buildPane(page, "C"));
  }} else if (viewPair === "origB") {{
    stageEl.appendChild(buildPane(page, "orig"));
    stageEl.appendChild(buildPane(page, "B"));
  }} else {{
    stageEl.appendChild(buildPane(page, "orig"));
    stageEl.appendChild(buildPane(page, "C"));
  }}
  document.getElementById("modeBtn").textContent =
    displayMode === "zh" ? "模式：中文動態疊層（空白鍵切原圖）" : (displayMode === "box" ? "模式：透明框線" : "模式：純英文原圖（空白鍵回中文）");
  document.getElementById("viewBtn").textContent =
    viewPair === "BC" ? "視圖：方案 B vs 方案 C" : (viewPair === "origB" ? "視圖：原圖 vs 方案 B" : "視圖：原圖 vs 方案 C");
  renderInspector(page);
}}

document.querySelectorAll(".tab").forEach(el => {{
  el.onclick = () => {{ activeTab = el.dataset.tab; syncTabs(); renderInspector(DATA.docs[curDocIdx].pages[curPageIdx]); }};
}});
document.getElementById("prev").onclick = () => {{
  selBlockId = null;
  if (curPageIdx > 0) {{ curPageIdx--; renderPage(); }}
  else if (curDocIdx > 0) {{ curDocIdx--; curPageIdx = DATA.docs[curDocIdx].pages.length - 1; renderList(); renderPage(); }}
}};
document.getElementById("next").onclick = () => {{
  selBlockId = null;
  const doc = DATA.docs[curDocIdx];
  if (curPageIdx < doc.pages.length - 1) {{ curPageIdx++; renderPage(); }}
  else if (curDocIdx < DATA.docs.length - 1) {{ curDocIdx++; curPageIdx = 0; renderList(); renderPage(); }}
}};
document.getElementById("modeBtn").onclick = () => {{
  displayMode = displayMode === "zh" ? "box" : (displayMode === "box" ? "orig" : "zh");
  renderPage();
}};
document.getElementById("viewBtn").onclick = () => {{
  viewPair = viewPair === "BC" ? "origB" : (viewPair === "origB" ? "origC" : "BC");
  renderPage();
}};
document.getElementById("q").oninput = (e) => {{ searchQuery = e.target.value; renderList(); }};
window.addEventListener("keydown", (e) => {{
  if (document.activeElement.tagName === "INPUT") return;
  if (e.key === "ArrowLeft") document.getElementById("prev").click();
  if (e.key === "ArrowRight") document.getElementById("next").click();
  if (e.key === " ") {{ e.preventDefault(); displayMode = displayMode === "zh" ? "orig" : "zh"; renderPage(); }}
}});

renderTags();
renderList();
renderPage();
</script>
</body>
</html>
"""
    out_path = data_root / "translate_compare.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="R1b：Gemini Batch API 整份文件上下文歷史語境翻譯實測（方案 B vs C）")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--ocr-dir", type=pathlib.Path, default=REPO_ROOT / "pilot_data" / "raw_runs" / "gemini_gemini_3_8_flash")
    parser.add_argument("--glossary", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")
    parser.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--poll", action="store_true")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--poll-interval", type=int, default=15)
    parser.add_argument("--build-compare", action="store_true")
    args = parser.parse_args()

    db_path = args.data_root / "db" / "archive.sqlite"
    docs = load_documents_with_ocr(db_path, args.ocr_dir)
    glossary_text = load_glossary_text(args.glossary)

    if args.submit or args.poll:
        api_key = load_api_key(args.env_file)
        client = genai.Client(api_key=api_key)
        if args.submit:
            submit_translate_batches(client, docs, glossary_text, args.data_root, args.models, args.thinking_level)
        if args.poll:
            poll_translate_batches(client, docs, args.data_root, args.models, args.poll_interval, args.wait)

    if args.build_compare:
        out_html = build_translate_compare_html(db_path, args.ocr_dir, args.data_root)
        print(f"\n中文動態疊層並陳預覽頁已產出：{out_html} ({out_html.stat().st_size / 1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    main()
