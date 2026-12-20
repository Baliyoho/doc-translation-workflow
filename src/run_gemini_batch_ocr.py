#!/usr/bin/env python3
"""74 頁 Gemini Batch API（5 折）僅抓框＋英文 OCR 實測（支援多模型並行送批、斷點輪詢、費用精算與 5 引擎並陳預覽）。"""
from __future__ import annotations

import argparse
import hashlib
import base64
import collections
import html
import json
import pathlib
import re
import sqlite3
import sys
import time
from typing import Any

from google import genai
from google.genai import types

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

DEFAULT_MODELS = [
    "gemini-3.8-flash",
    "gemini-helium",
    "gemini-4-neon",
]

# 官方付費標準單價（USD / 1M tokens，2026-12）；Batch API 自動乘以 0.5
STANDARD_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),  # 2026-12-31 前半價促銷（2027-01-01 起 $1.50 / $7.50）
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-helium": (1.50, 7.50),
    "gemini-4-helium": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}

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
    if not env_path.exists():
        raise FileNotFoundError(f"找不到 {env_path}")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("GEMINI_API_KEY="):
            val = s.split("=", 1)[1].strip().strip('"').strip("'")
            if val:
                return val
    raise ValueError(".env 中未設定 GEMINI_API_KEY")


def load_pages(db_path: pathlib.Path, limit: int | None = None) -> list[dict]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT p.id, p.sha256, p.document_id, p.page_index, p.media_rel_path, p.cache_rel_path, p.rotation, d.title AS doc_title
            FROM pages p
            JOIN documents d ON d.id = p.document_id
            ORDER BY p.id
            """
        ).fetchall()
    ]
    conn.close()
    return rows[:limit] if limit is not None else rows


def build_batch_jsonl(pages: list[dict], data_root: pathlib.Path, jsonl_path: pathlib.Path, thinking_level: str) -> pathlib.Path:
    """產出符合 Gemini Batch API REST JSON Schema 的 JSONL 檔（內嵌轉正 WebP base64）。"""
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    gen_cfg = {
        "temperature": 0.0,
        "maxOutputTokens": 16384,
        "mediaResolution": "MEDIA_RESOLUTION_HIGH",
        "thinkingConfig": {
            "thinkingLevel": thinking_level.upper(),
        },
        "responseMimeType": "application/json",
        "responseSchema": RESPONSE_SCHEMA,
    }
    with open(jsonl_path, "w", encoding="utf-8") as fp:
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
                                {
                                    "inlineData": {
                                        "mimeType": "image/webp",
                                        "data": b64,
                                    }
                                },
                                {"text": OCR_PROMPT},
                            ],
                        }
                    ],
                    "generationConfig": gen_cfg,
                },
            }
            fp.write(json.dumps(line_obj, ensure_ascii=False) + "\n")
    return jsonl_path


def estimate_batch_cost(model_id: str, prompt_tokens: int, output_tokens: int, thought_tokens: int) -> float:
    in_p, out_p = STANDARD_PRICING_PER_1M.get(model_id, (1.50, 7.50))
    # Batch API 5 折；thinking tokens 計入輸出計費
    return 0.5 * ((prompt_tokens / 1_000_000) * in_p + ((output_tokens + thought_tokens) / 1_000_000) * out_p)


def submit_batches(
    client: genai.Client,
    pages: list[dict],
    data_root: pathlib.Path,
    models: list[str],
    thinking_level: str,
) -> dict:
    batch_dir = data_root / "raw_runs" / "gemini_batch"
    batch_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = batch_dir / f"requests_{len(pages)}pages_{thinking_level.lower()}.jsonl"
    build_batch_jsonl(pages, data_root, jsonl_path, thinking_level)
    size_mb = jsonl_path.stat().st_size / (1024 * 1024)
    print(f"已產生 Batch JSONL：{jsonl_path}（{len(pages)} 頁，{size_mb:.1f} MB）", flush=True)

    print("上傳 JSONL 至 Gemini Files API...", flush=True)
    uploaded = client.files.upload(
        file=str(jsonl_path),
        config=types.UploadFileConfig(
            display_name=f"nara-pilot-{len(pages)}p-ocr",
            mime_type="jsonl",
        ),
    )
    print(f"Files API 上傳完成：{uploaded.name} (state={uploaded.state})", flush=True)

    jobs_meta_path = batch_dir / "jobs.json"
    existing_jobs = json.loads(jobs_meta_path.read_text(encoding="utf-8")) if jobs_meta_path.exists() else {"jobs": {}}

    for mid in models:
        print(f"送出 Batch Job → {mid} ...", flush=True)
        job = client.batches.create(
            model=mid,
            src=uploaded.name,
            config=types.CreateBatchJobConfig(display_name=f"nara-ocr-{len(pages)}p-{model_slug(mid)}"),
        )
        print(f"  建立成功：{job.name} (state={job.state})", flush=True)
        existing_jobs["jobs"][mid] = {
            "model": mid,
            "page_sources": {str(p["id"]): {"sha256": p["sha256"]} for p in pages},
            "prompt_version": hashlib.sha256(OCR_PROMPT.encode()).hexdigest(),
            "slug": model_slug(mid),
            "job_name": job.name,
            "src_file": uploaded.name,
            "thinking_level": thinking_level,
            "page_count": len(pages),
            "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "state": str(job.state),
        }
        jobs_meta_path.write_text(json.dumps(existing_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return existing_jobs


def parse_and_save_batch_result(
    client: genai.Client,
    job: Any,
    model_id: str,
    pages_by_key: dict[str, dict],
    data_root: pathlib.Path,
    job_info: dict | None = None,
) -> dict:
    slug = model_slug(model_id)
    out_dir = data_root / "raw_runs" / f"gemini_{slug}"
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_bytes = client.files.download(file=job.dest.file_name)
    raw_jsonl_path = out_dir / "batch_output.jsonl"
    raw_jsonl_path.write_bytes(raw_bytes)

    total_prompt = 0
    total_candidates = 0
    total_thoughts = 0
    total_blocks = 0
    total_chars = 0
    ok_pages = 0
    error_pages = []
    label_totals: collections.Counter = collections.Counter()

    for line in raw_bytes.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        key = item.get("key", "")
        pinfo = pages_by_key.get(key)
        if not pinfo:
            continue
        pid = pinfo["id"]

        if item.get("error"):
            error_pages.append({"page_id": pid, "key": key, "error": item["error"]})
            (out_dir / f"page_{pid:04d}.json").write_text(
                json.dumps({"page_id": pid, "model": model_id, "error": item["error"], "blocks": []}, ensure_ascii=False, indent=2) + "\n",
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
        raw_text = ""
        finish_reason = ""
        if cands:
            finish_reason = str(cands[0].get("finishReason") or "")
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            raw_text = "".join(str(pt_obj.get("text") or "") for pt_obj in parts if not pt_obj.get("thought"))

        parsed_blocks = []
        parse_err = None
        try:
            obj = json.loads(raw_text)
            raw_blocks = obj.get("blocks") or []
            for idx, b in enumerate(raw_blocks, start=1):
                box = b.get("box_2d") or [0, 0, 0, 0]
                if not isinstance(box, list) or len(box) != 4:
                    continue
                ymin, xmin, ymax, xmax = [max(0, min(1000, int(round(float(v))))) for v in box]
                if ymax <= ymin:
                    ymax = min(1000, ymin + 1)
                if xmax <= xmin:
                    xmax = min(1000, xmin + 1)
                btype = str(b.get("block_type") or "text")
                txt = str(b.get("text") or "")
                plain = strip_html_text(txt)
                order = b.get("reading_order")
                parsed_blocks.append(
                    {
                        "id": idx,
                        "reading_order": int(order) if isinstance(order, (int, float)) else idx,
                        "block_type": btype,
                        "bbox": [ymin, xmin, ymax, xmax],
                        "text": txt,
                        "plain_text": plain,
                        "is_html": btype == "table" and "<table" in txt.lower(),
                    }
                )
                label_totals[btype] += 1
        except Exception as exc:
            parse_err = f"{type(exc).__name__}: {exc}"
            error_pages.append({"page_id": pid, "key": key, "error": parse_err, "finish_reason": finish_reason})

        char_count = sum(len(b["plain_text"]) for b in parsed_blocks)
        if not parse_err:
            ok_pages += 1
        total_blocks += len(parsed_blocks)
        total_chars += char_count

        rec = {
            "page_id": pid,
            "document_id": pinfo["document_id"],
            "doc_title": pinfo["doc_title"],
            "page_index": pinfo["page_index"],
            "cache_rel_path": pinfo["cache_rel_path"],
            "model": model_id,
            **(job_info or {}).get("page_sources", {}).get(str(pid), {}),
            "prompt_version": (job_info or {}).get("prompt_version"),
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
            "raw_text": raw_text if parse_err else "",
        }
        (out_dir / f"page_{pid:04d}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    cost_batch_usd = estimate_batch_cost(model_id, total_prompt, total_candidates, total_thoughts)
    proj_6464_usd = cost_batch_usd * (6464 / max(1, ok_pages + len(error_pages)))
    summary = {
        "model": model_id,
        "slug": slug,
        "job_name": job.name,
        "page_count": ok_pages + len(error_pages),
        "ok_pages": ok_pages,
        "error_pages": error_pages,
        "total_blocks": total_blocks,
        "avg_blocks_per_page": round(total_blocks / max(1, ok_pages), 1),
        "total_chars": total_chars,
        "prompt_tokens": total_prompt,
        "candidates_tokens": total_candidates,
        "thoughts_tokens": total_thoughts,
        "batch_cost_usd_74p": round(cost_batch_usd, 4),
        "projected_batch_cost_usd_6464p": round(proj_6464_usd, 2),
        "label_totals": dict(label_totals.most_common()),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def poll_batches(
    client: genai.Client,
    pages: list[dict],
    data_root: pathlib.Path,
    models: list[str],
    poll_interval: int,
    wait: bool,
) -> dict[str, dict]:
    batch_dir = data_root / "raw_runs" / "gemini_batch"
    jobs_meta_path = batch_dir / "jobs.json"
    meta = json.loads(jobs_meta_path.read_text(encoding="utf-8"))
    pages_by_key = {f"page_{p['id']:04d}": p for p in pages}

    done_states = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
    summaries: dict[str, dict] = {}

    while True:
        pending = []
        for mid in models:
            jinfo = meta["jobs"].get(mid)
            if not jinfo:
                continue
            if mid in summaries:
                continue
            job = client.batches.get(name=jinfo["job_name"])
            state = str(job.state).split(".")[-1]
            jinfo["state"] = state
            stats = getattr(job, "batch_stats", None)
            stat_str = ""
            if stats:
                stat_str = f" (req={getattr(stats, 'request_count', '?')}, ok={getattr(stats, 'successful_request_count', '?')}, fail={getattr(stats, 'failed_request_count', '?')})"
            print(f"[{time.strftime('%H:%M:%S')}] {mid:<20} {state}{stat_str}", flush=True)

            if state == "JOB_STATE_SUCCEEDED":
                summary = parse_and_save_batch_result(client, job, mid, pages_by_key, data_root, jinfo)
                summaries[mid] = summary
                jinfo["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                print(
                    f"  ✅ {mid} 下載解析完成：{summary['ok_pages']}/{summary['page_count']} 頁成功, "
                    f"{summary['total_blocks']} 塊, {summary['total_chars']:,} 字, "
                    f"tokens(in={summary['prompt_tokens']:,}, out={summary['candidates_tokens']:,}, think={summary['thoughts_tokens']:,}), "
                    f"Batch 實付估算=${summary['batch_cost_usd_74p']:.4f} (推算6464頁=${summary['projected_batch_cost_usd_6464p']:.2f})",
                    flush=True,
                )
            elif state in done_states:
                err = getattr(job, "error", None)
                jinfo["error"] = str(err)
                summaries[mid] = {"model": mid, "state": state, "error": str(err)}
                print(f"  ❌ {mid} 結束於 {state}: {err}", flush=True)
            else:
                pending.append(mid)

        jobs_meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not pending or not wait:
            break
        time.sleep(poll_interval)

    return summaries


def build_multi_engine_compare_html(db_path: pathlib.Path, data_root: pathlib.Path) -> pathlib.Path:
    """產出支援所有已跑完引擎（Vision / PaddleOCR-VL-1.8 / Gemini 3 檔）自由左右並陳比對的互動預覽頁。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    # 動態偵測所有可用引擎
    engines: list[dict] = [
        {"key": "vision", "label": "macOS Vision", "color": "#38bdf8", "dir": None},
    ]
    paddle_dir = data_root / "raw_runs" / "paddleocr_vl_18"
    if paddle_dir.exists() and (paddle_dir / "page_0001.json").exists():
        engines.append({"key": "paddle", "label": "PaddleOCR-VL-1.8 (MLX BF16)", "color": "#34d399", "dir": paddle_dir})

    gemini_candidates = [
        ("gemini_3_8_flash", "Gemini 3.8 Flash (Batch)", "#f59e0b"),
        ("gemini_helium", "Gemini Helium (Batch)", "#a78bfa"),
        ("gemini_4_neon", "Gemini 4 Neon (Batch)", "#f472b6"),
        ("gemini_3_5_flash_lite", "Gemini 3.5 Flash-Lite (Batch)", "#22d3ee"),
    ]
    for gslug, glabel, gcolor in gemini_candidates:
        gdir = data_root / "raw_runs" / f"gemini_{gslug}"
        if gdir.exists() and (gdir / "page_0001.json").exists():
            engines.append({"key": gslug, "label": glabel, "color": gcolor, "dir": gdir})

    vision_dir = data_root / "raw_runs" / "vision_ocr"
    engine_stats: dict[str, dict] = {}
    for e in engines:
        engine_stats[e["key"]] = {
            "key": e["key"],
            "label": e["label"],
            "color": e["color"],
            "pages": 0,
            "blocks": 0,
            "chars": 0,
            "labels": collections.Counter(),
            "extra": {},
        }
        if e["dir"] and (e["dir"] / "summary.json").exists():
            engine_stats[e["key"]]["extra"] = json.loads((e["dir"] / "summary.json").read_text(encoding="utf-8"))

    docs = []
    all_tags: set[str] = set()

    for d in conn.execute("SELECT * FROM documents ORDER BY id").fetchall():
        d_tags = [
            r["name"]
            for r in conn.execute(
                "SELECT t.name FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=? ORDER BY t.name",
                (d["id"],),
            ).fetchall()
        ]
        all_tags.update(d_tags)
        pages_out = []
        for p in conn.execute("SELECT * FROM pages WHERE document_id=? ORDER BY page_index", (d["id"],)).fetchall():
            pid = p["id"]
            eng_data: dict[str, dict] = {}

            # 1. Vision
            v_blks = [
                {
                    "id": b["id"],
                    "o": b["reading_order"],
                    "t": b["block_type"],
                    "b": [b["ymin"], b["xmin"], b["ymax"], b["xmax"]],
                    "txt": b["text_en"],
                    "plain": b["text_en"],
                    "c": b["confidence"],
                    "html": False,
                }
                for b in conn.execute("SELECT * FROM blocks WHERE page_id=? ORDER BY reading_order", (pid,)).fetchall()
            ]
            v_ms = 0
            vf = vision_dir / f"page_{pid:04d}.json"
            if vf.exists():
                v_ms = int(json.loads(vf.read_text(encoding="utf-8")).get("elapsed_ms", 0))
            v_chars = sum(len(b["txt"]) for b in v_blks)
            eng_data["vision"] = {"blocks": v_blks, "chars": v_chars, "meta": f"conf {p['avg_confidence']} · {v_ms/1000:.2f}s"}
            engine_stats["vision"]["pages"] += 1
            engine_stats["vision"]["blocks"] += len(v_blks)
            engine_stats["vision"]["chars"] += v_chars

            # 2. Paddle + Gemini engines
            for e in engines[1:]:
                pf = e["dir"] / f"page_{pid:04d}.json"
                if not pf.exists():
                    eng_data[e["key"]] = {"blocks": [], "chars": 0, "meta": "無資料"}
                    continue
                rec = json.loads(pf.read_text(encoding="utf-8"))
                blks = []
                for b in rec.get("blocks", []):
                    blks.append(
                        {
                            "id": b["id"],
                            "o": b["reading_order"],
                            "t": b["block_type"],
                            "b": b["bbox"],
                            "txt": b["text"],
                            "plain": b.get("plain_text", b["text"]),
                            "html": bool(b.get("is_html")),
                        }
                    )
                    engine_stats[e["key"]]["labels"][b["block_type"]] += 1
                chars = int(rec.get("char_count", sum(len(x["plain"]) for x in blks)))
                if e["key"] == "paddle":
                    meta_s = f"{rec.get('elapsed_ms', 0)/1000:.2f}s"
                else:
                    u = rec.get("usage") or {}
                    err = rec.get("error") or rec.get("parse_error")
                    meta_s = f"⚠️ {str(err)[:40]}" if err else f"in {u.get('prompt_tokens',0)} / out {u.get('candidates_tokens',0)} / think {u.get('thoughts_tokens',0)}"
                eng_data[e["key"]] = {"blocks": blks, "chars": chars, "meta": meta_s}
                engine_stats[e["key"]]["pages"] += 1
                engine_stats[e["key"]]["blocks"] += len(blks)
                engine_stats[e["key"]]["chars"] += chars

            pages_out.append(
                {
                    "id": pid,
                    "idx": p["page_index"],
                    "file": pathlib.Path(p["media_rel_path"]).name,
                    "img": p["cache_rel_path"],
                    "rot": p["rotation"],
                    "dup": bool(p["duplicate_flag"]),
                    "engines": eng_data,
                }
            )
        docs.append({"id": d["id"], "title": d["title"], "tags": d_tags, "pages": pages_out})
    conn.close()

    summary_list = []
    for e in engines:
        st = engine_stats[e["key"]]
        ex = st["extra"]
        summary_list.append(
            {
                "key": st["key"],
                "label": st["label"],
                "color": st["color"],
                "pages": st["pages"],
                "blocks": st["blocks"],
                "avg_blocks": round(st["blocks"] / max(1, st["pages"]), 1),
                "chars": st["chars"],
                "labels": dict(st["labels"].most_common()),
                "cost_74p": ex.get("batch_cost_usd_74p"),
                "cost_6464p": ex.get("projected_batch_cost_usd_6464p"),
                "prompt_tokens": ex.get("prompt_tokens"),
                "candidates_tokens": ex.get("candidates_tokens"),
                "thoughts_tokens": ex.get("thoughts_tokens"),
                "avg_sec": ex.get("avg_sec_per_page"),
                "errors": len(ex.get("error_pages") or []),
            }
        )

    default_left = "paddle" if any(e["key"] == "paddle" for e in engines) else "vision"
    default_right = next((e["key"] for e in engines if e["key"].startswith("gemini_")), "vision")
    payload = json.dumps(
        {
            "tags": sorted(all_tags),
            "engines": [{"key": e["key"], "label": e["label"], "color": e["color"]} for e in engines],
            "defaultLeft": default_left,
            "defaultRight": default_right,
            "summary": summary_list,
            "docs": docs,
        },
        ensure_ascii=False,
    ).replace("</script>", "<\\/script>")

    html_doc = f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>多引擎 OCR 與抓框並陳對照（74 頁實測：Vision / PaddleOCR-VL-1.8 / Gemini 3 檔）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", sans-serif; display: flex; height: 100vh; background: #111318; color: #e6e8ec; overflow: hidden; }}
  aside {{ width: 255px; min-width: 230px; border-right: 1px solid #262b35; display: flex; flex-direction: column; background: #171a21; }}
  .pad {{ padding: 10px; border-bottom: 1px solid #262b35; }}
  .brand {{ font-weight: 700; font-size: 13px; margin-bottom: 6px; color: #f8fafc; }}
  input[type=search], select {{ padding: 6px 8px; border-radius: 6px; border: 1px solid #353c4a; background: #0e1014; color: #fff; font-size: 12px; }}
  input[type=search] {{ width: 100%; }}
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
  .badge {{ display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 99px; font-size: 11px; font-weight: 600; background: #232834; border: 1px solid #3b4252; }}

  .stage {{ flex: 1; overflow: auto; padding: 10px; display: grid; grid-template-columns: 1fr 1fr; gap: 10px; align-items: start; }}
  .pane {{ display: flex; flex-direction: column; align-items: center; min-width: 0; background: #161920; border: 1px solid #262b35; border-radius: 8px; padding: 8px; }}
  .pane-head {{ width: 100%; display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; font-size: 11.5px; gap: 6px; flex-wrap: wrap; }}
  .page-wrap {{ position: relative; display: inline-block; max-width: 100%; background: #000; box-shadow: 0 6px 24px rgba(0,0,0,.45); cursor: pointer; }}
  .page-wrap img {{ display: block; max-height: calc(100vh - 148px); width: auto; max-width: 100%; user-select: none; }}
  .overlay {{ position: absolute; inset: 0; pointer-events: none; }}
  .overlay.interactive {{ pointer-events: auto; }}

  .blk {{ position: absolute; border: 1.5px solid rgba(52, 211, 153, 0.85); background: rgba(16, 185, 129, 0.10); overflow: hidden; transition: background .1s; }}
  .blk.t-table {{ border-color: rgba(192, 132, 252, 0.92); background: rgba(168, 85, 247, 0.14); }}
  .blk.t-title {{ border-color: rgba(251, 191, 36, 0.92); background: rgba(245, 158, 11, 0.14); }}
  .blk.t-meta {{ border-color: rgba(148, 163, 184, 0.78); background: rgba(148, 163, 184, 0.10); }}
  .blk.t-seal {{ border-color: rgba(248, 113, 113, 0.92); background: rgba(239, 68, 68, 0.14); }}
  .blk.t-note {{ border-color: rgba(56, 189, 248, 0.92); background: rgba(14, 165, 233, 0.14); }}
  .blk.t-img {{ border: 1.5px dashed rgba(148, 163, 184, 0.7); background: rgba(148, 163, 184, 0.06); }}
  .blk.v-base {{ border-color: rgba(56, 189, 248, 0.8); background: rgba(15, 23, 42, 0.12); }}

  .blk.filled {{ background: rgba(250, 246, 232, 0.95) !important; border-color: rgba(160, 120, 45, 0.65); color: #161616; padding: 2px 3px; font-size: clamp(7.5px, 0.62vw, 11px); line-height: 1.18; white-space: pre-wrap; }}
  .blk.t-img.filled {{ background: rgba(30, 41, 59, 0.35) !important; color: #cbd5e1; }}
  .blk.hit {{ border: 2.5px solid #f59e0b !important; background: rgba(245, 158, 11, 0.32) !important; z-index: 6; }}
  .blk.matched {{ border: 2.5px solid #f43f5e !important; background: rgba(244, 63, 94, 0.25) !important; z-index: 5; }}
  .blk:hover {{ border-color: #fde047; background: rgba(250, 204, 21, 0.24); z-index: 7; }}

  .inspector {{ width: 380px; min-width: 310px; border-left: 1px solid #262b35; background: #171a21; display: flex; flex-direction: column; overflow: hidden; }}
  .tabs {{ display: flex; border-bottom: 1px solid #262b35; }}
  .tab {{ flex: 1; padding: 9px 6px; text-align: center; font-size: 12px; cursor: pointer; color: #94a3b8; border-bottom: 2px solid transparent; }}
  .tab.active {{ color: #fff; font-weight: 600; border-bottom-color: #3b82f6; background: #1d222e; }}
  .insp-body {{ flex: 1; overflow: auto; padding: 10px; font-size: 12px; line-height: 1.5; }}
  .card {{ background: #11141b; border: 1px solid #262b35; border-radius: 7px; padding: 9px; margin-bottom: 10px; }}
  .card-title {{ font-weight: 700; font-size: 12px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
  .pill {{ display: inline-block; padding: 1px 6px; border-radius: 4px; background: #232834; font-size: 10.5px; margin-right: 4px; color: #cbd5e1; }}
  .mono {{ white-space: pre-wrap; word-break: break-word; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; background: #0b0d12; padding: 8px; border-radius: 5px; color: #e2e8f0; border: 1px solid #1f2430; max-height: 280px; overflow: auto; }}
  .tbl-preview {{ overflow: auto; background: #fff; color: #111; padding: 6px; border-radius: 5px; font-size: 11px; max-height: 260px; }}
  .tbl-preview table {{ border-collapse: collapse; width: 100%; }}
  .tbl-preview td, .tbl-preview th {{ border: 1px solid #999; padding: 3px 5px; text-align: left; vertical-align: top; }}
  table.stat {{ width: 100%; border-collapse: collapse; font-size: 11px; }}
  table.stat th, table.stat td {{ border-bottom: 1px solid #262b35; padding: 5px 4px; text-align: left; }}
  table.stat th {{ color: #94a3b8; font-weight: 600; }}
</style>
</head>
<body>
<aside>
  <div class="pad">
    <div class="brand">多引擎 74 頁並陳對照</div>
    <input id="q" type="search" placeholder="全文檢索（左／右引擎同步搜）..." />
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
    <button id="overlayToggle" class="primary">疊層：開（空白鍵）</button>
    <button id="fillToggle">顯示：透明框線</button>
    <button id="swapBtn">⇄ 互換左右</button>
  </header>
  <div id="stage" class="stage"></div>
</main>
<div class="inspector">
  <div class="tabs">
    <div class="tab active" data-tab="block">區塊連動比對</div>
    <div class="tab" data-tab="full">整頁全文對照</div>
    <div class="tab" data-tab="stats">74 頁總表與費用</div>
  </div>
  <div id="inspBody" class="insp-body"></div>
</div>
<script>
const DATA = {payload};
const ENGINE_MAP = Object.fromEntries(DATA.engines.map(e => [e.key, e]));
let leftEngine = DATA.defaultLeft;
let rightEngine = DATA.defaultRight;
let activeTag = null;
let curDocIdx = 0;
let curPageIdx = 0;
let showOverlay = true;
let fillText = false;
let activeTab = "block";
let selSide = null; // "L" | "R"
let selBlock = null;
let matchedBlocks = [];
let searchQuery = "";

const tagsEl = document.getElementById("tags");
const listEl = document.getElementById("list");
const stageEl = document.getElementById("stage");
const pageInfoEl = document.getElementById("pageInfo");
const inspBodyEl = document.getElementById("inspBody");

function esc(s) {{
  return String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
}}

function typeClass(engKey, label) {{
  if (engKey === "vision") return "v-base";
  if (label === "table") return "t-table";
  if (label === "doc_title" || label === "paragraph_title" || label === "figure_title") return "t-title";
  if (label === "seal" || label === "stamp") return "t-seal";
  if (label === "margin_note") return "t-note";
  if (label === "image" || label === "chart" || label === "header_image") return "t-img";
  if (label === "header" || label === "footer" || label === "number" || label === "footnote" || label === "vision_footnote" || label === "aside_text") return "t-meta";
  return "";
}}

function overlapScore(a, b) {{
  const y1 = Math.max(a[0], b[0]), x1 = Math.max(a[1], b[1]);
  const y2 = Math.min(a[2], b[2]), x2 = Math.min(a[3], b[3]);
  if (y2 <= y1 || x2 <= x1) return 0;
  const inter = (y2 - y1) * (x2 - x1);
  const areaA = Math.max(1, (a[2] - a[0]) * (a[3] - a[1]));
  const areaB = Math.max(1, (b[2] - b[0]) * (b[3] - b[1]));
  return inter / Math.min(areaA, areaB);
}}

function findBestMatches(targetBox, candidates) {{
  return candidates
    .map(c => ({{ blk: c, score: overlapScore(targetBox, c.b) }}))
    .filter(x => x.score > 0.12)
    .sort((a, b) => b.score - a.score);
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
        const lHit = (p.engines[leftEngine]?.blocks || []).find(b => (b.plain || b.txt || "").toLowerCase().includes(q));
        const rHit = (p.engines[rightEngine]?.blocks || []).find(b => (b.plain || b.txt || "").toLowerCase().includes(q));
        if ((lHit || rHit) && count < 80) {{
          count++;
          const div = document.createElement("div");
          div.className = "search-hit";
          const snippet = (rHit || lHit).plain || (rHit || lHit).txt;
          div.innerHTML = `<div style="font-weight:600;margin-bottom:2px;">${{esc(d.title)}} · p.${{p.idx}} ${{lHit ? "[左]" : ""}} ${{rHit ? "[右]" : ""}}</div><div style="color:#b8c0cf">${{esc(snippet.slice(0, 95))}}</div>`;
          div.onclick = () => {{
            curDocIdx = di; curPageIdx = pi; showOverlay = true;
            if (rHit) {{ selSide = "R"; selBlock = rHit; matchedBlocks = findBestMatches(rHit.b, p.engines[leftEngine]?.blocks || []); }}
            else {{ selSide = "L"; selBlock = lHit; matchedBlocks = findBestMatches(lHit.b, p.engines[rightEngine]?.blocks || []); }}
            activeTab = "block"; syncTabs(); renderPage();
          }};
          listEl.appendChild(div);
        }}
      }});
    }});
    if (count === 0) listEl.innerHTML = '<div style="padding:12px;color:#8c95a6;font-size:12px;">找不到符合文字</div>';
    return;
  }}
  DATA.docs.forEach((d, di) => {{
    if (activeTag && !d.tags.includes(activeTag)) return;
    const div = document.createElement("div");
    div.className = "doc-item" + (di === curDocIdx ? " active" : "");
    div.innerHTML = `<div>${{esc(d.title)}}</div><div class="doc-meta">${{d.pages.length}} 頁 · ${{esc(d.tags.slice(0,2).join(" / "))}}</div>`;
    div.onclick = () => {{ curDocIdx = di; curPageIdx = 0; selSide = null; selBlock = null; matchedBlocks = []; renderList(); renderPage(); }};
    listEl.appendChild(div);
  }});
}}

function buildPane(page, side, engKey) {{
  const eng = ENGINE_MAP[engKey];
  const pdata = page.engines[engKey] || {{ blocks: [], chars: 0, meta: "" }};
  const oppKey = side === "L" ? rightEngine : leftEngine;
  const pane = document.createElement("div");
  pane.className = "pane";

  const head = document.createElement("div");
  head.className = "pane-head";
  const sel = document.createElement("select");
  sel.style.borderColor = eng.color;
  for (const e of DATA.engines) {{
    const opt = document.createElement("option");
    opt.value = e.key;
    opt.textContent = (side === "L" ? "左欄：" : "右欄：") + e.label;
    if (e.key === engKey) opt.selected = true;
    sel.appendChild(opt);
  }}
  sel.onchange = () => {{
    if (side === "L") leftEngine = sel.value;
    else rightEngine = sel.value;
    selSide = null; selBlock = null; matchedBlocks = [];
    renderPage();
  }};
  const statsSpan = document.createElement("span");
  statsSpan.style.color = "#cbd5e1";
  statsSpan.textContent = `${{pdata.blocks.length}} 塊 · ${{pdata.chars}} 字 · ${{pdata.meta}}`;
  head.appendChild(sel);
  head.appendChild(statsSpan);
  pane.appendChild(head);

  const wrap = document.createElement("div");
  wrap.className = "page-wrap";
  const img = document.createElement("img");
  img.src = page.img;
  wrap.appendChild(img);

  if (showOverlay) {{
    const ov = document.createElement("div");
    ov.className = "overlay interactive";
    const matchedIds = new Set((matchedBlocks || []).map(x => x.blk.id));
    for (const b of pdata.blocks) {{
      const [y1, x1, y2, x2] = b.b;
      const box = document.createElement("div");
      let cls = "blk " + typeClass(engKey, b.t);
      if (fillText) cls += " filled";
      if (selSide === side && selBlock && selBlock.id === b.id) cls += " hit";
      else if (selSide && selSide !== side && matchedIds.has(b.id)) cls += " matched";
      box.className = cls;
      box.style.top = (y1 / 10) + "%";
      box.style.left = (x1 / 10) + "%";
      box.style.height = Math.max(0.8, (y2 - y1) / 10) + "%";
      box.style.width = Math.max(0.8, (x2 - x1) / 10) + "%";
      if (fillText) box.textContent = b.plain || b.txt || (b.t === "image" ? "[IMAGE]" : "");
      box.title = `#${{b.o}} [${{b.t}}] ${{(b.plain || b.txt).slice(0, 60)}}`;
      box.onclick = (e) => {{
        e.stopPropagation();
        selSide = side;
        selBlock = b;
        matchedBlocks = findBestMatches(b.b, (page.engines[oppKey]?.blocks || []));
        activeTab = "block";
        syncTabs();
        renderPage();
      }};
      ov.appendChild(box);
    }}
    wrap.appendChild(ov);
  }}
  wrap.onclick = () => {{ showOverlay = !showOverlay; renderPage(); }};
  pane.appendChild(wrap);
  return pane;
}}

function renderBlockCard(title, engKey, b) {{
  const eng = ENGINE_MAP[engKey];
  let body = "";
  if (b.html) {{
    body = `<div style="font-size:11px;color:#c4b5fd;margin-bottom:4px;">HTML 表格渲染：</div>
            <div class="tbl-preview">${{b.txt}}</div>
            <details style="margin-top:6px;"><summary style="cursor:pointer;color:#94a3b8;font-size:11px;">查看原始 HTML</summary><div class="mono" style="margin-top:4px;">${{esc(b.txt)}}</div></details>`;
  }} else {{
    body = `<div class="mono">${{esc(b.txt || (b.t === "image" ? "（非文字影像／簽名）" : "（空）"))}}</div>`;
  }}
  return `<div class="card">
    <div class="card-title"><span>${{title}}</span><span class="badge" style="color:${{eng.color}};border-color:${{eng.color}}55">${{esc(eng.label)}}</span></div>
    <div style="margin-bottom:6px;"><span class="pill">#${{b.o}}</span><span class="pill">${{esc(b.t)}}</span><span class="pill">bbox [${{b.b.join(",")}}]</span></div>
    ${{body}}
  </div>`;
}}

function renderInspector(page) {{
  if (activeTab === "stats") {{
    const rows = DATA.summary.map(s => `
      <tr>
        <td><b style="color:${{s.color}}">${{esc(s.label)}}</b></td>
        <td>${{s.blocks}} (${{s.avg_blocks}}/p)</td>
        <td>${{s.chars.toLocaleString()}}</td>
        <td>${{s.cost_74p != null ? "$" + s.cost_74p.toFixed(3) : (s.avg_sec != null ? s.avg_sec + "s/p (本機)" : "免費")}}</td>
        <td>${{s.cost_6464p != null ? "$" + s.cost_6464p.toFixed(1) : "$0"}}</td>
      </tr>`).join("");
    const tokRows = DATA.summary.filter(s => s.prompt_tokens != null).map(s => `
      <tr>
        <td style="color:${{s.color}}">${{esc(s.label)}}</td>
        <td>${{s.prompt_tokens.toLocaleString()}}</td>
        <td>${{s.candidates_tokens.toLocaleString()}}</td>
        <td>${{s.thoughts_tokens.toLocaleString()}}</td>
        <td>${{s.errors}}</td>
      </tr>`).join("");
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title">74 頁全引擎對比總表（Batch 5 折計價）</div>
        <table class="stat">
          <tr><th>引擎</th><th>區塊</th><th>字元</th><th>74 頁</th><th>6,464 頁推估</th></tr>
          ${{rows}}
        </table>
      </div>
      ${{tokRows ? `<div class="card"><div class="card-title">Gemini Token 明細（74 頁合計）</div><table class="stat"><tr><th>模型</th><th>Input</th><th>Output</th><th>Thinking</th><th>失敗頁</th></tr>${{tokRows}}</table></div>` : ""}}`;
    return;
  }}

  if (activeTab === "full") {{
    const lData = page.engines[leftEngine] || {{ blocks: [], chars: 0 }};
    const rData = page.engines[rightEngine] || {{ blocks: [], chars: 0 }};
    const lTxt = lData.blocks.map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.plain || b.txt}}`).join("\\n\\n");
    const rTxt = rData.blocks.map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.plain || b.txt}}`).join("\\n\\n");
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title"><span>左欄：${{esc(ENGINE_MAP[leftEngine].label)}}</span><span class="pill">${{lData.blocks.length}} 塊 · ${{lData.chars}} 字</span></div>
        <div class="mono" style="max-height:36vh;">${{esc(lTxt)}}</div>
      </div>
      <div class="card">
        <div class="card-title"><span>右欄：${{esc(ENGINE_MAP[rightEngine].label)}}</span><span class="pill">${{rData.blocks.length}} 塊 · ${{rData.chars}} 字</span></div>
        <div class="mono" style="max-height:36vh;">${{esc(rTxt)}}</div>
      </div>`;
    return;
  }}

  if (!selBlock) {{
    inspBodyEl.innerHTML = `
      <div class="card" style="color:#94a3b8;">
        <div style="font-weight:600;color:#e2e8f0;margin-bottom:6px;">多引擎對照說明</div>
        <div>1. 左欄與右欄上方皆可自由下拉切換任一引擎（Vision / PaddleOCR-VL-1.8 / Gemini 3.8 Flash / Helium / 4 Neon）。</div>
        <div style="margin-top:6px;">2. 點擊圖上任一區塊，對面自動以<b style="color:#f43f5e;">紅框</b>標示空間重疊區塊，並於此處並排比對原文與表格渲染。</div>
        <div style="margin-top:6px;">3. 切到「74 頁總表與費用」可查看各引擎總區塊數、字元數、實際 Token 與 Batch 5 折費用。</div>
      </div>`;
    return;
  }}

  const curEng = selSide === "L" ? leftEngine : rightEngine;
  const oppEng = selSide === "L" ? rightEngine : leftEngine;
  const parts = [renderBlockCard(selSide === "L" ? "目前選取（左欄）" : "目前選取（右欄）", curEng, selBlock)];
  if (matchedBlocks.length) {{
    parts.push(`<div style="font-size:11px;color:#94a3b8;margin:4px 0 6px;">對面 ${{esc(ENGINE_MAP[oppEng].label)}} 重疊區塊（共 ${{matchedBlocks.length}} 個）：</div>`);
    for (const m of matchedBlocks.slice(0, 6)) {{
      parts.push(renderBlockCard(`重疊 ${{Math.round(m.score*100)}}%`, oppEng, m.blk));
    }}
  }} else {{
    parts.push(`<div class="card" style="color:#94a3b8;">對面引擎在此區域無重疊區塊。</div>`);
  }}
  inspBodyEl.innerHTML = parts.join("");
}}

function syncTabs() {{
  document.querySelectorAll(".tab").forEach(el => el.classList.toggle("active", el.dataset.tab === activeTab));
}}

function renderPage() {{
  const doc = DATA.docs[curDocIdx];
  const page = doc.pages[curPageIdx];
  pageInfoEl.innerHTML = `<b>${{esc(doc.title)}}</b> · 第 ${{page.idx}}/${{doc.pages.length}} 頁（<code>${{esc(page.file)}}</code>｜轉正 ${{page.rot}}°${{page.dup ? "｜⚠️重複檔名" : ""}}）`;
  stageEl.innerHTML = "";
  stageEl.appendChild(buildPane(page, "L", leftEngine));
  stageEl.appendChild(buildPane(page, "R", rightEngine));
  document.getElementById("overlayToggle").textContent = "疊層：" + (showOverlay ? "開（空白鍵）" : "關（空白鍵）");
  document.getElementById("fillToggle").textContent = "顯示：" + (fillText ? "模擬覆蓋文字" : "透明框線");
  renderInspector(page);
}}

document.querySelectorAll(".tab").forEach(el => {{
  el.onclick = () => {{ activeTab = el.dataset.tab; syncTabs(); renderInspector(DATA.docs[curDocIdx].pages[curPageIdx]); }};
}});
document.getElementById("prev").onclick = () => {{
  selSide = null; selBlock = null; matchedBlocks = [];
  if (curPageIdx > 0) {{ curPageIdx--; renderPage(); }}
  else if (curDocIdx > 0) {{ curDocIdx--; curPageIdx = DATA.docs[curDocIdx].pages.length - 1; renderList(); renderPage(); }}
}};
document.getElementById("next").onclick = () => {{
  selSide = null; selBlock = null; matchedBlocks = [];
  const doc = DATA.docs[curDocIdx];
  if (curPageIdx < doc.pages.length - 1) {{ curPageIdx++; renderPage(); }}
  else if (curDocIdx < DATA.docs.length - 1) {{ curDocIdx++; curPageIdx = 0; renderList(); renderPage(); }}
}};
document.getElementById("overlayToggle").onclick = () => {{ showOverlay = !showOverlay; renderPage(); }};
document.getElementById("fillToggle").onclick = () => {{ fillText = !fillText; showOverlay = true; renderPage(); }};
document.getElementById("swapBtn").onclick = () => {{ const t = leftEngine; leftEngine = rightEngine; rightEngine = t; selSide = null; selBlock = null; matchedBlocks = []; renderPage(); }};
document.getElementById("q").oninput = (e) => {{ searchQuery = e.target.value; renderList(); }};
window.addEventListener("keydown", (e) => {{
  if (document.activeElement.tagName === "INPUT") return;
  if (e.key === "ArrowLeft") document.getElementById("prev").click();
  if (e.key === "ArrowRight") document.getElementById("next").click();
  if (e.key === " ") {{ e.preventDefault(); showOverlay = !showOverlay; renderPage(); }}
}});

renderTags();
renderList();
renderPage();
</script>
</body>
</html>
"""
    out_path = data_root / "compare.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini Batch API（5 折）74 頁抓框＋英文 OCR 實測")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--submit", action="store_true", help="產生 JSONL 並送出 Batch Jobs")
    parser.add_argument("--poll", action="store_true", help="查詢並下載已送出的 Batch Jobs")
    parser.add_argument("--wait", action="store_true", help="搭配 --poll 持續輪詢直到全部完成")
    parser.add_argument("--poll-interval", type=int, default=20)
    parser.add_argument("--build-compare", action="store_true", help="重建多引擎並陳對照預覽頁 pilot_data/compare.html")
    args = parser.parse_args()

    db_path = args.data_root / "db" / "archive.sqlite"
    pages = load_pages(db_path, limit=args.limit)

    if args.submit or args.poll:
        api_key = load_api_key(args.env_file)
        client = genai.Client(api_key=api_key)
        if args.submit:
            submit_batches(client, pages, args.data_root, args.models, args.thinking_level)
        if args.poll:
            poll_batches(client, pages, args.data_root, args.models, args.poll_interval, args.wait)

    if args.build_compare:
        out_html = build_multi_engine_compare_html(db_path, args.data_root)
        print(f"\n多引擎並陳對照預覽頁已更新：{out_html} ({out_html.stat().st_size / 1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    main()
