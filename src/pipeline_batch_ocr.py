#!/usr/bin/env python3
"""R2 階段二：正式分批 Gemini Batch API 英文 OCR 流水線（鎖定 gemini-3.8-flash、自動切批、3M Token 節流、斷點續跑、XY-cut 校正）。

特點：
- 預設鎖定單一模型 `gemini-3.8-flash`（Batch 5 折），避免誤送多個評測模型。
- 依單批頁數上限、JSONL 體積上限（遠低於 Files API 2 GB 限制）與估計 token 上限自動切批。
- 內建 Tier 1 佇列節流（預設同時排隊不超過 2.2M enqueued tokens／3 個批次，低於官方 3M 上限）。
- 支援斷點續跑：自動跳過已完成且 `sha256` 相符的頁面，並提供 `--retry-failed`／`--only-failed` 抽離重試失敗頁。
- 下載結果後自動執行 `reading_order.sort_blocks_xy_cut()` 校正多欄閱讀順序並去除重複區塊，保存含完整溯源之 `raw_runs/<ocr-run>/page_XXXX.json`。
- `google.genai` 採延遲載入，因此 `--dry-run`、分批規劃、解析與單元測試於未安裝 SDK 的 Windows 也可執行。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import pathlib
import re
import sys
import time
from contextlib import closing
from typing import Any

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import connect, strip_html_text
from reading_order import sort_blocks_xy_cut

REPO_ROOT = _SRC_DIR.parent
DEFAULT_MODEL = "gemini-3.8-flash"

# 2026-12 官方付費標準單價（USD / 1M tokens）；Batch API 自動乘以 0.5
STANDARD_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),  # 2026-12-31 前半價促銷（2027-01-01 起 1.50 / 7.50）
    "gemini-helium": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
}

# 依 74 頁實測：每頁約 1,500 輸入 tokens（圖 ~1,100 + prompt ~400）、約 1,500 輸出 tokens
EST_OCR_INPUT_TOKENS_PER_PAGE = 1500
EST_OCR_OUTPUT_TOKENS_PER_PAGE = 1500

TERMINAL_JOB_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}


def normalize_job_state(state: Any) -> str:
    """將 google-genai JobState enum 或字串正規化為 `JOB_STATE_*`（去除 `JobState.` 前綴）。"""
    if state is None:
        return ""
    val = getattr(state, "value", None)
    s = str(val if isinstance(val, str) and val else state).strip()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    return s

OCR_PROMPT = """You are a precise historical document layout parser and verbatim OCR engine for 1910s-1960s archival scans (typewritten diplomatic dispatches, memos, statistical tables, reports, handwritten notes, and stamps).

Task:
1. Detect every distinct visual layout block on this already-upright page in natural reading order (top-to-bottom, column-by-column for multi-column pages).
2. For each block, return:
   - `reading_order`: 1-based integer reading order.
   - `block_type`: one of `doc_title`, `paragraph_title`, `text`, `table`, `header`, `footer`, `footnote`, `seal`, `margin_note`, `image`.
   - `box_2d`: tight 2D bounding box `[ymin, xmin, ymax, xmax]` normalized to integers `0..1000`.
   - `text`: exact verbatim OCR transcription of the text inside that box.
3. Rules:
   - Do NOT translate, paraphrase, modernize, or summarize. Transcribe verbatim in the original language (mostly English; preserve original spelling, abbreviations, dates, numbers, and handwritten annotations).
   - Keep coherent paragraphs together as single `text` blocks (do not split every single line into a separate block).
   - For tabular data (`table`), transcribe the entire table as clean compact HTML (`<table><tr><td>...</td></tr></table>`).
   - For non-text figures, emblems, or illegible handwritten signatures (`image`), set `text` to `""`.
   - Include declassification/security stamps (`seal`), headers/page numbers (`header`/`footer`), and handwritten marginalia (`margin_note`).
   - If the page is blank or has no readable text, return `{"blocks": []}`."""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "blocks": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "reading_order": {"type": "INTEGER"},
                    "block_type": {
                        "type": "STRING",
                        "enum": [
                            "doc_title",
                            "paragraph_title",
                            "text",
                            "table",
                            "header",
                            "footer",
                            "footnote",
                            "seal",
                            "margin_note",
                            "image",
                        ],
                    },
                    "box_2d": {
                        "type": "ARRAY",
                        "items": {"type": "INTEGER"},
                    },
                    "text": {"type": "STRING"},
                },
                "required": ["reading_order", "block_type", "box_2d", "text"],
            },
        }
    },
    "required": ["blocks"],
}


def model_slug(model_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", model_id.lower()).strip("_")


def default_ocr_run_name(model_id: str = DEFAULT_MODEL) -> str:
    return f"gemini_{model_slug(model_id)}"


def prompt_sha256(prompt_text: str = OCR_PROMPT) -> str:
    return hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()


def load_api_key(env_path: pathlib.Path) -> str:
    if not env_path.exists():
        raise FileNotFoundError(f"找不到 {env_path}")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("GEMINI_API_KEY="):
            val = s.split("=", 1)[1].strip().strip('"').strip("'")
            if val:
                return val
    raise ValueError(f"{env_path} 中未設定 GEMINI_API_KEY")


def _make_client(env_path: pathlib.Path):
    from google import genai  # 延遲載入，讓離線測試與 dry-run 不相依 SDK

    return genai.Client(api_key=load_api_key(env_path))


def estimate_batch_cost_usd(
    model_id: str,
    prompt_tokens: int,
    output_tokens: int,
    thought_tokens: int = 0,
) -> float:
    in_p, out_p = STANDARD_PRICING_PER_1M.get(model_id, (0.75, 3.75))
    return 0.5 * ((prompt_tokens / 1_000_000) * in_p + ((output_tokens + thought_tokens) / 1_000_000) * out_p)


def load_all_pages(db_path: pathlib.Path) -> list[dict[str, Any]]:
    with closing(connect(db_path)) as conn:
        return [
            dict(r)
            for r in conn.execute(
                """
                SELECT p.id, p.page_uid, p.document_id, p.page_index,
                       p.media_rel_path, p.cache_rel_path, p.sha256, p.rotation,
                       d.title AS doc_title
                FROM pages p
                JOIN documents d ON d.id = p.document_id
                ORDER BY p.id ASC
                """
            ).fetchall()
        ]


def inspect_ocr_page_state(page: dict[str, Any], out_dir: pathlib.Path) -> str:
    """回傳單頁在 raw_runs 中的狀態：`done`、`failed` 或 `pending`。"""
    fpath = out_dir / f"page_{page['id']:04d}.json"
    if not fpath.is_file():
        return "pending"
    try:
        rec = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception:
        return "failed"
    if rec.get("sha256") and rec.get("sha256") != page["sha256"]:
        return "pending"
    if rec.get("error") or rec.get("parse_error"):
        return "failed"
    if str(rec.get("finish_reason") or "").upper() == "MAX_TOKENS":
        return "failed"
    return "done"


def load_manifest(manifest_path: pathlib.Path) -> dict[str, Any]:
    if manifest_path.is_file():
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    return {"stage": "ocr", "batches": []}


def save_manifest(manifest_path: pathlib.Path, manifest: dict[str, Any]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(manifest_path)


def active_in_flight_page_ids(manifest: dict[str, Any]) -> tuple[set[int], int, int]:
    """回傳 `(排隊或執行中的 page_id 集合, 活躍批次數, 估計排隊 token 數)`。"""
    in_flight: set[int] = set()
    active_jobs = 0
    enqueued_tokens = 0
    for b in manifest.get("batches") or []:
        st = normalize_job_state(b.get("state"))
        if st not in TERMINAL_JOB_STATES and not b.get("downloaded"):
            active_jobs += 1
            enqueued_tokens += int(b.get("est_input_tokens") or len(b.get("page_ids") or []) * EST_OCR_INPUT_TOKENS_PER_PAGE)
            for pid in b.get("page_ids") or []:
                in_flight.add(int(pid))
    return in_flight, active_jobs, enqueued_tokens


def select_ocr_candidates(
    pages: list[dict[str, Any]],
    data_root: pathlib.Path,
    out_dir: pathlib.Path,
    manifest: dict[str, Any],
    *,
    retry_failed: bool = False,
    only_failed: bool = False,
    force: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    """分類所有頁面狀態並挑選本次待送批次的頁面清單。"""
    in_flight_ids, active_jobs, enqueued_tokens = active_in_flight_page_ids(manifest)
    counts = {"total": len(pages), "missing_cache": 0, "done": 0, "failed": 0, "in_flight": 0, "pending": 0}
    selected: list[dict[str, Any]] = []

    for p in pages:
        cache_rel = str(p.get("cache_rel_path") or "").strip()
        cache_path = (data_root / cache_rel) if cache_rel else None
        if not cache_path or not cache_path.is_file():
            counts["missing_cache"] += 1
            continue

        pid = int(p["id"])
        if pid in in_flight_ids and not force:
            counts["in_flight"] += 1
            continue

        st = "pending" if force else inspect_ocr_page_state(p, out_dir)
        counts[st] += 1

        if only_failed:
            if st == "failed":
                selected.append(p)
        elif st == "pending" or (retry_failed and st == "failed"):
            selected.append(p)

    if limit is not None:
        selected = selected[:limit]

    return {
        "counts": counts,
        "active_jobs": active_jobs,
        "enqueued_tokens": enqueued_tokens,
        "selected": selected,
    }


def plan_ocr_batches(
    pages: list[dict[str, Any]],
    data_root: pathlib.Path,
    *,
    max_pages_per_batch: int = 350,
    max_jsonl_mb: float = 180.0,
    max_est_tokens_per_batch: int = 600_000,
) -> list[dict[str, Any]]:
    """依頁數、JSONL 體積與估計輸入 token 上限將待辦頁切分為多個安全批次。"""
    max_bytes = int(max_jsonl_mb * 1024 * 1024)
    batches: list[dict[str, Any]] = []
    cur_pages: list[dict[str, Any]] = []
    cur_bytes = 0
    cur_tokens = 0

    for p in pages:
        img_bytes = (data_root / p["cache_rel_path"]).stat().st_size
        # base64 約膨脹 4/3 倍，加上 prompt／schema JSON 包裝約 3 KB
        est_line_bytes = int(img_bytes * 1.35) + 3200
        est_tokens = EST_OCR_INPUT_TOKENS_PER_PAGE

        would_exceed = cur_pages and (
            len(cur_pages) >= max_pages_per_batch
            or (cur_bytes + est_line_bytes) > max_bytes
            or (cur_tokens + est_tokens) > max_est_tokens_per_batch
        )
        if would_exceed:
            batches.append(
                {
                    "pages": cur_pages,
                    "page_count": len(cur_pages),
                    "est_jsonl_mb": round(cur_bytes / (1024 * 1024), 2),
                    "est_input_tokens": cur_tokens,
                }
            )
            cur_pages = []
            cur_bytes = 0
            cur_tokens = 0

        cur_pages.append(p)
        cur_bytes += est_line_bytes
        cur_tokens += est_tokens

    if cur_pages:
        batches.append(
            {
                "pages": cur_pages,
                "page_count": len(cur_pages),
                "est_jsonl_mb": round(cur_bytes / (1024 * 1024), 2),
                "est_input_tokens": cur_tokens,
            }
        )
    return batches


def build_ocr_batch_jsonl(
    pages: list[dict[str, Any]],
    data_root: pathlib.Path,
    jsonl_path: pathlib.Path,
    *,
    thinking_level: str = "LOW",
) -> pathlib.Path:
    """產出單批 Gemini Batch API REST JSONL 檔（內嵌轉正 WebP base64）。"""
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    gen_cfg = {
        "temperature": 0.0,
        "maxOutputTokens": 16384,
        "mediaResolution": "MEDIA_RESOLUTION_HIGH",
        "thinkingConfig": {"thinkingLevel": thinking_level.upper()},
        "responseMimeType": "application/json",
        "responseSchema": RESPONSE_SCHEMA,
    }
    tmp_path = jsonl_path.with_suffix(".jsonl.tmp")
    with open(tmp_path, "w", encoding="utf-8") as fp:
        for p in pages:
            img_path = data_root / p["cache_rel_path"]
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
            line_obj = {
                "key": f"page_{p['id']:04d}",
                "request": {
                    "contents": [
                        {
                            "role": "user",
                            "parts": [
                                {"inlineData": {"mimeType": "image/webp", "data": b64}},
                                {"text": OCR_PROMPT},
                            ],
                        }
                    ],
                    "generationConfig": gen_cfg,
                },
            }
            fp.write(json.dumps(line_obj, ensure_ascii=False) + "\n")
    tmp_path.replace(jsonl_path)
    return jsonl_path


def parse_ocr_output_jsonl(
    raw_bytes: bytes,
    pages_by_key: dict[str, dict[str, Any]],
    out_dir: pathlib.Path,
    *,
    model_id: str,
    prompt_ver: str,
    batch_id: str,
    job_name: str,
    apply_xy_cut: bool = True,
) -> dict[str, Any]:
    """解析單批 Batch 回傳 JSONL，套用 XY-cut 閱讀順序校正並寫入每頁不可變底稿 JSON。"""
    out_dir.mkdir(parents=True, exist_ok=True)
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
        key = str(item.get("key") or "")
        pinfo = pages_by_key.get(key)
        if not pinfo:
            continue
        seen_keys.add(key)
        pid = int(pinfo["id"])
        page_out = out_dir / f"page_{pid:04d}.json"

        if item.get("error"):
            err = item["error"]
            error_pages.append({"page_id": pid, "key": key, "error": err})
            page_out.write_text(
                json.dumps(
                    {
                        "page_id": pid,
                        "page_uid": pinfo.get("page_uid", ""),
                        "document_id": pinfo["document_id"],
                        "sha256": pinfo["sha256"],
                        "model": model_id,
                        "prompt_version": prompt_ver,
                        "batch_id": batch_id,
                        "job_name": job_name,
                        "error": err,
                        "blocks": [],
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
        pt = int(usage.get("promptTokenCount") or 0)
        ct = int(usage.get("candidatesTokenCount") or 0)
        tt = int(usage.get("thoughtsTokenCount") or 0)
        total_prompt += pt
        total_candidates += ct
        total_thoughts += tt

        cands = resp.get("candidates") or []
        finish_reason = ""
        raw_text = ""
        if cands:
            finish_reason = str(cands[0].get("finishReason") or "")
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            raw_text = "".join(str(x.get("text") or "") for x in parts if not x.get("thought"))

        parsed_blocks: list[dict[str, Any]] = []
        parse_err: str | None = None
        try:
            obj = json.loads(raw_text)
            raw_blocks = obj.get("blocks") or []
            for idx, b in enumerate(raw_blocks, start=1):
                box = b.get("box_2d") or [0, 0, 0, 0]
                if not isinstance(box, list) or len(box) != 4:
                    continue
                btype = str(b.get("block_type") or "text")
                txt = str(b.get("text") or "")
                plain = strip_html_text(txt)
                order = b.get("reading_order")
                parsed_blocks.append(
                    {
                        "id": idx,
                        "reading_order": int(order) if isinstance(order, (int, float)) else idx,
                        "block_type": btype,
                        "bbox": box,
                        "text": txt,
                        "plain_text": plain,
                        "is_html": "<table" in txt.lower(),
                    }
                )
        except Exception as exc:
            parse_err = f"{type(exc).__name__}: {exc}"

        raw_block_count = len(parsed_blocks)
        if not parse_err and parsed_blocks:
            if apply_xy_cut:
                parsed_blocks = sort_blocks_xy_cut(parsed_blocks, deduplicate=True)
            # 重新給定與校正後閱讀順序一致的連續 1-based id，方便後續翻譯 uid 對應與檢閱
            for new_id, b in enumerate(parsed_blocks, start=1):
                b["id"] = new_id
                b["reading_order"] = new_id

        dedup_removed = max(0, raw_block_count - len(parsed_blocks))
        char_count = sum(len(b.get("plain_text") or "") for b in parsed_blocks)
        if parse_err or finish_reason.upper() == "MAX_TOKENS":
            error_pages.append(
                {"page_id": pid, "key": key, "parse_error": parse_err, "finish_reason": finish_reason}
            )
        else:
            ok_pages += 1

        rec = {
            "page_id": pid,
            "page_uid": pinfo.get("page_uid", ""),
            "document_id": pinfo["document_id"],
            "doc_title": pinfo.get("doc_title", ""),
            "page_index": pinfo["page_index"],
            "sha256": pinfo["sha256"],
            "cache_rel_path": pinfo["cache_rel_path"],
            "model": model_id,
            "prompt_version": prompt_ver,
            "batch_id": batch_id,
            "job_name": job_name,
            "xy_cut_applied": apply_xy_cut,
            "dedup_removed": dedup_removed,
            "finish_reason": finish_reason,
            "parse_error": parse_err,
            "usage": {
                "prompt_tokens": pt,
                "candidates_tokens": ct,
                "thoughts_tokens": tt,
            },
            "block_count": len(parsed_blocks),
            "char_count": char_count,
            "blocks": parsed_blocks,
        }
        page_out.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 記錄回應中完全遺漏的頁（罕見），讓重試機制能抓回來
    missing_keys = sorted(set(pages_by_key.keys()) - seen_keys)
    for key in missing_keys:
        pinfo = pages_by_key[key]
        pid = int(pinfo["id"])
        error_pages.append({"page_id": pid, "key": key, "error": "missing_in_batch_output"})

    cost_usd = estimate_batch_cost_usd(model_id, total_prompt, total_candidates, total_thoughts)
    return {
        "batch_id": batch_id,
        "ok_pages": ok_pages,
        "error_pages": len(error_pages),
        "missing_pages": len(missing_keys),
        "prompt_tokens": total_prompt,
        "candidates_tokens": total_candidates,
        "thoughts_tokens": total_thoughts,
        "cost_usd": round(cost_usd, 4),
        "errors": error_pages[:20],
    }


def _refresh_and_download_batches(
    client: Any,
    manifest: dict[str, Any],
    manifest_path: pathlib.Path,
    batch_dir: pathlib.Path,
    out_dir: pathlib.Path,
    pages_by_key: dict[str, dict[str, Any]],
    *,
    apply_xy_cut: bool = True,
) -> dict[str, Any]:
    """查詢所有尚未下載的批次狀態；已完成者自動下載並套用 XY-cut 解析落地。"""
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

            batch_pages_by_key = {f"page_{int(pid):04d}": pages_by_key[f"page_{int(pid):04d}"] for pid in b["page_ids"] if f"page_{int(pid):04d}" in pages_by_key}
            res = parse_ocr_output_jsonl(
                raw_bytes,
                batch_pages_by_key,
                out_dir,
                model_id=b["model"],
                prompt_ver=b["prompt_version"],
                batch_id=b["batch_id"],
                job_name=b["job_name"],
                apply_xy_cut=apply_xy_cut,
            )
            b["downloaded"] = True
            b["downloaded_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            b["result"] = res
            downloaded_now.append(res)
            print(
                f"[ocr:done] {b['batch_id']}：成功 {res['ok_pages']} 頁、失敗 {res['error_pages']} 頁、實支 USD {res['cost_usd']:.4f}",
                flush=True,
            )
        elif st in TERMINAL_JOB_STATES:
            b["error"] = str(getattr(job, "error", "") or st)
            print(f"[ocr:term] {b['batch_id']} 結束狀態：{st}", flush=True)

        save_manifest(manifest_path, manifest)

    return {"state_summary": state_summary, "downloaded_now": downloaded_now}


def run_ocr_pipeline(
    data_root: pathlib.Path,
    *,
    env_path: pathlib.Path = REPO_ROOT / ".env",
    model_id: str = DEFAULT_MODEL,
    ocr_run_name: str | None = None,
    thinking_level: str = "LOW",
    max_pages_per_batch: int = 350,
    max_jsonl_mb: float = 180.0,
    max_est_tokens_per_batch: int = 600_000,
    max_enqueued_tokens: int = 2_200_000,
    max_active_jobs: int = 3,
    max_batches: int | None = None,
    limit: int | None = None,
    retry_failed: bool = False,
    only_failed: bool = False,
    force: bool = False,
    apply_xy_cut: bool = True,
    submit: bool = False,
    poll: bool = False,
    wait: bool = False,
    poll_interval: int = 30,
    dry_run: bool = False,
    twd_rate: float = 32.5,
) -> dict[str, Any]:
    """執行或預覽 R2 階段二 OCR Batch 流水線。"""
    data_root = data_root.resolve()
    db_path = data_root / "db" / "archive.sqlite"
    run_name = ocr_run_name or default_ocr_run_name(model_id)
    out_dir = data_root / "raw_runs" / run_name
    batch_dir = data_root / "raw_runs" / f"{run_name}_batch"
    manifest_path = batch_dir / "manifest.json"

    pages = load_all_pages(db_path)
    pages_by_key = {f"page_{p['id']:04d}": p for p in pages}
    manifest = load_manifest(manifest_path)

    sel = select_ocr_candidates(
        pages,
        data_root,
        out_dir,
        manifest,
        retry_failed=retry_failed,
        only_failed=only_failed,
        force=force,
        limit=limit,
    )
    planned = plan_ocr_batches(
        sel["selected"],
        data_root,
        max_pages_per_batch=max_pages_per_batch,
        max_jsonl_mb=max_jsonl_mb,
        max_est_tokens_per_batch=max_est_tokens_per_batch,
    )
    if max_batches is not None:
        planned = planned[:max_batches]

    planned_pages = sum(b["page_count"] for b in planned)
    est_in_tok = planned_pages * EST_OCR_INPUT_TOKENS_PER_PAGE
    est_out_tok = planned_pages * EST_OCR_OUTPUT_TOKENS_PER_PAGE
    est_usd = estimate_batch_cost_usd(model_id, est_in_tok, est_out_tok, 0)

    preview = {
        "dry_run": dry_run or (not submit and not poll),
        "model": model_id,
        "ocr_run_name": run_name,
        "counts": sel["counts"],
        "active_jobs": sel["active_jobs"],
        "enqueued_tokens": sel["enqueued_tokens"],
        "planned_batches": [
            {
                "index": i + 1,
                "page_count": b["page_count"],
                "first_page_id": b["pages"][0]["id"],
                "last_page_id": b["pages"][-1]["id"],
                "est_jsonl_mb": b["est_jsonl_mb"],
                "est_input_tokens": b["est_input_tokens"],
            }
            for i, b in enumerate(planned)
        ],
        "planned_pages_total": planned_pages,
        "est_cost_usd": round(est_usd, 2),
        "est_cost_twd": round(est_usd * twd_rate, 1),
    }

    if dry_run or (not submit and not poll):
        return preview

    client = _make_client(env_path)
    from google.genai import types

    poll_res: dict[str, Any] = {}
    if poll or submit:
        # 送新批前先刷新既有任務，釋放已完成批次佔用的 enqueued tokens
        poll_res = _refresh_and_download_batches(
            client, manifest, manifest_path, batch_dir, out_dir, pages_by_key, apply_xy_cut=apply_xy_cut
        )

    submitted_now: list[dict[str, Any]] = []
    if submit and planned:
        pver = prompt_sha256(OCR_PROMPT)
        existing_seq = len(manifest.get("batches") or [])
        idx = 0
        while idx < len(planned):
            _, cur_active, cur_enq = active_in_flight_page_ids(manifest)
            bplan = planned[idx]
            need_tok = int(bplan["est_input_tokens"])
            if cur_active >= max_active_jobs or (cur_active > 0 and cur_enq + need_tok > max_enqueued_tokens):
                if not wait:
                    print(
                        f"[ocr:throttle] 已達排隊上限（活躍 {cur_active}/{max_active_jobs} 批、約 {cur_enq:,} tokens）；"
                        f"剩餘 {len(planned) - idx} 批待下次送出（或加上 --wait 自動接續）。",
                        flush=True,
                    )
                    break
                print(
                    f"[ocr:wait] 佇列滿載（活躍 {cur_active} 批、約 {cur_enq:,} tokens），{poll_interval} 秒後再檢查...",
                    flush=True,
                )
                time.sleep(poll_interval)
                _refresh_and_download_batches(
                    client, manifest, manifest_path, batch_dir, out_dir, pages_by_key, apply_xy_cut=apply_xy_cut
                )
                continue

            existing_seq += 1
            batch_id = f"ocr_b{existing_seq:03d}"
            jsonl_path = batch_dir / "requests" / f"{batch_id}.jsonl"
            build_ocr_batch_jsonl(bplan["pages"], data_root, jsonl_path, thinking_level=thinking_level)
            actual_mb = round(jsonl_path.stat().st_size / (1024 * 1024), 2)
            print(f"[ocr:upload] {batch_id}：{bplan['page_count']} 頁（{actual_mb} MB）上傳 Files API...", flush=True)
            uploaded = client.files.upload(
                file=str(jsonl_path),
                config=types.UploadFileConfig(display_name=f"nara-{batch_id}-{bplan['page_count']}p", mime_type="jsonl"),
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
                "prompt_version": pver,
                "job_name": job.name,
                "src_file": uploaded.name,
                "request_jsonl": str(jsonl_path.relative_to(data_root).as_posix()),
                "page_count": bplan["page_count"],
                "page_ids": [int(p["id"]) for p in bplan["pages"]],
                "jsonl_mb": actual_mb,
                "est_input_tokens": need_tok,
                "state": normalize_job_state(job.state),
                "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "downloaded": False,
            }
            manifest.setdefault("batches", []).append(entry)
            save_manifest(manifest_path, manifest)
            submitted_now.append({"batch_id": batch_id, "job_name": job.name, "page_count": bplan["page_count"]})
            print(f"[ocr:submitted] {batch_id} → {job.name} ({job.state})", flush=True)
            idx += 1

    if poll and wait:
        while True:
            _, cur_active, _ = active_in_flight_page_ids(manifest)
            if cur_active == 0:
                break
            print(f"[ocr:poll] 尚有 {cur_active} 批執行中，{poll_interval} 秒後再查...", flush=True)
            time.sleep(poll_interval)
            poll_res = _refresh_and_download_batches(
                client, manifest, manifest_path, batch_dir, out_dir, pages_by_key, apply_xy_cut=apply_xy_cut
            )

    preview["dry_run"] = False
    preview["submitted_now"] = submitted_now
    preview["poll"] = poll_res
    return preview


def main() -> None:
    parser = argparse.ArgumentParser(description="R2 階段二：正式分批 Gemini OCR Batch 流水線（鎖定 gemini-3.8-flash）")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    parser.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="預設鎖定 gemini-3.8-flash")
    parser.add_argument("--ocr-run", default=None, help="覆蓋底稿輸出目錄名（預設 gemini_gemini_3_8_flash）")
    parser.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    parser.add_argument("--max-pages-per-batch", type=int, default=350)
    parser.add_argument("--max-jsonl-mb", type=float, default=180.0)
    parser.add_argument("--max-est-tokens-per-batch", type=int, default=600_000)
    parser.add_argument("--max-enqueued-tokens", type=int, default=2_200_000, help="Tier 1 上限為 3M，保留安全餘裕")
    parser.add_argument("--max-active-jobs", type=int, default=3)
    parser.add_argument("--max-batches", type=int, default=None, help="本次最多送出 N 批（例：先設 1 批試水溫）")
    parser.add_argument("--limit", type=int, default=None, help="最多選取前 N 頁")
    parser.add_argument("--retry-failed", action="store_true", help="將失敗頁一併納入重試")
    parser.add_argument("--only-failed", action="store_true", help="只重試先前失敗的頁")
    parser.add_argument("--force", action="store_true", help="忽略已完成紀錄全部重送")
    parser.add_argument("--no-xy-cut", action="store_true", help="停用 XY-cut 閱讀順序校正")
    parser.add_argument("--submit", action="store_true", help="實際上傳 JSONL 並送出 Batch Job（會產生 API 費用）")
    parser.add_argument("--poll", action="store_true", help="查詢並下載已送出批次結果")
    parser.add_argument("--wait", action="store_true", help="持續等待直到佇列清空／全批完成")
    parser.add_argument("--poll-interval", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true", help="僅檢視分批計畫與費用預估，不呼叫 API")
    args = parser.parse_args()

    res = run_ocr_pipeline(
        args.data_root,
        env_path=args.env_file,
        model_id=args.model,
        ocr_run_name=args.ocr_run,
        thinking_level=args.thinking_level,
        max_pages_per_batch=args.max_pages_per_batch,
        max_jsonl_mb=args.max_jsonl_mb,
        max_est_tokens_per_batch=args.max_est_tokens_per_batch,
        max_enqueued_tokens=args.max_enqueued_tokens,
        max_active_jobs=args.max_active_jobs,
        max_batches=args.max_batches,
        limit=args.limit,
        retry_failed=args.retry_failed,
        only_failed=args.only_failed,
        force=args.force,
        apply_xy_cut=not args.no_xy_cut,
        submit=args.submit,
        poll=args.poll,
        wait=args.wait,
        poll_interval=args.poll_interval,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
