#!/usr/bin/env python3
"""74 頁本機實測（R1c）：PaddleOCR-VL-1.8（PP-DocLayoutV4 + Apple MLX BF16）與 macOS Vision 並陳對照。"""
from __future__ import annotations

import argparse
import collections
import html
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MODEL_ID = "mlx-community/PaddleOCR-VL-1.8-bf16"
DEFAULT_PORT = 8118

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def strip_html_text(text: str) -> str:
    """將 HTML 表格標籤轉為可讀純文字（供統計字元數與檢索）。"""
    if "<" not in text:
        return text
    s = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    s = re.sub(r"</t[dh]>", "\t", s, flags=re.IGNORECASE)
    s = _HTML_TAG_RE.sub("", s)
    return html.unescape(s).strip()


def normalize_paddle_blocks(res_inner: dict) -> list[dict]:
    """將 PaddleOCR-VL-1.8 的 parsing_res_list 轉為專案統一 0–1000 [ymin, xmin, ymax, xmax] 座標格式。"""
    w = max(1, int(res_inner.get("width") or 1))
    h = max(1, int(res_inner.get("height") or 1))
    raw_blocks = res_inner.get("parsing_res_list") or []
    blocks: list[dict] = []

    for idx, b in enumerate(raw_blocks, start=1):
        bbox = b.get("block_bbox") or [0, 0, 0, 0]
        if len(bbox) != 4:
            continue
        x1, y1, x2, y2 = bbox
        ymin = max(0, min(1000, round(y1 * 1000 / h)))
        xmin = max(0, min(1000, round(x1 * 1000 / w)))
        ymax = max(0, min(1000, round(y2 * 1000 / h)))
        xmax = max(0, min(1000, round(x2 * 1000 / w)))
        if ymax <= ymin:
            ymax = min(1000, ymin + 1)
        if xmax <= xmin:
            xmax = min(1000, xmin + 1)

        label = str(b.get("block_label") or "text")
        content = str(b.get("block_content") or "")
        order = b.get("block_order")
        blocks.append(
            {
                "id": idx,
                "reading_order": order if isinstance(order, int) else idx,
                "raw_order": order,
                "block_type": label,
                "bbox": [ymin, xmin, ymax, xmax],
                "pixel_bbox": [round(float(x1), 1), round(float(y1), 1), round(float(x2), 1), round(float(y2), 1)],
                "text": content,
                "plain_text": strip_html_text(content),
                "is_html": label == "table" and "<table" in content.lower(),
            }
        )
    return blocks


def start_mlx_server(model_id: str, port: int, log_path: pathlib.Path) -> tuple[subprocess.Popen, object]:
    """啟動本地 mlx_vlm.server 並等待模型清單就緒。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_fp = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mlx_vlm.server",
            "--model",
            model_id,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--trust-remote-code",
        ],
        stdout=log_fp,
        stderr=subprocess.STDOUT,
    )
    t0 = time.time()
    while time.time() - t0 < 300:
        if proc.poll() is not None:
            log_fp.flush()
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
            raise RuntimeError(f"mlx_vlm.server exited early (code={proc.returncode}):\n{tail}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2) as r:
                if r.status == 200:
                    data = json.loads(r.read().decode("utf-8"))
                    if data.get("data"):
                        return proc, log_fp
        except Exception:
            pass
        time.sleep(1.0)
    proc.terminate()
    raise TimeoutError("mlx_vlm.server failed to load model within 300s")


def wait_server_ready(server_url: str, timeout: int = 30) -> None:
    """確認外部已啟動的 MLX server 可回應 /models。"""
    base = server_url.rstrip("/")
    models_url = f"{base}/models"
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(models_url, timeout=2) as r:
                if r.status == 200:
                    data = json.loads(r.read().decode("utf-8"))
                    if data.get("data"):
                        return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Server not ready at {models_url}")


def run_paddle_on_pages(
    db_path: pathlib.Path,
    data_root: pathlib.Path,
    model_id: str,
    port: int,
    server_url: str | None,
    concurrency: int,
    force: bool,
    limit: int | None,
) -> dict:
    """對 SQLite 中已轉正的頁面執行 PaddleOCR-VL-1.8 並逐頁存成 JSON。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    pages = [
        dict(r)
        for r in conn.execute(
            """
            SELECT p.id, p.document_id, p.page_index, p.media_rel_path, p.cache_rel_path, p.rotation, d.title AS doc_title
            FROM pages p
            JOIN documents d ON d.id = p.document_id
            ORDER BY p.id
            """
        ).fetchall()
    ]
    conn.close()

    if limit is not None:
        pages = pages[:limit]

    out_dir = data_root / "raw_runs" / "paddleocr_vl_18"
    out_dir.mkdir(parents=True, exist_ok=True)

    todo = []
    for p in pages:
        out_file = out_dir / f"page_{p['id']:04d}.json"
        if force or not out_file.exists():
            todo.append(p)

    print(f"總頁數：{len(pages)} 頁；本次待推論：{len(todo)} 頁（已快取：{len(pages) - len(todo)} 頁）", flush=True)

    srv_proc = None
    srv_log_fp = None
    t_run_start = time.time()

    try:
        if todo:
            if server_url:
                url = server_url
                wait_server_ready(url)
                print(f"使用既有 MLX server：{url}", flush=True)
            else:
                log_path = REPO_ROOT / "tmp" / "mlx_vlm_server_r1c.log"
                print(f"啟動 mlx_vlm.server（{model_id}，port={port}）...", flush=True)
                t_srv = time.time()
                srv_proc, srv_log_fp = start_mlx_server(model_id, port, log_path)
                url = f"http://127.0.0.1:{port}/v1"
                print(f"mlx_vlm.server 就緒（{time.time() - t_srv:.1f}s）", flush=True)

            os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
            from paddleocr import PaddleOCRVL

            t_init = time.time()
            pipeline = PaddleOCRVL(
                pipeline_version="v1.8",
                vl_rec_backend="mlx-vlm-server",
                vl_rec_server_url=url,
                vl_rec_api_model_name=model_id,
                vl_rec_max_concurrency=concurrency,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_layout_deform=False,
                use_seal_recognition=True,
                merge_layout_blocks=False,
            )
            print(f"PaddleOCR-VL-1.8 管線初始化完成（{time.time() - t_init:.1f}s）", flush=True)

            for i, p in enumerate(todo, start=1):
                pid = p["id"]
                img_path = data_root / p["cache_rel_path"]
                t_page = time.perf_counter()
                out_list = list(pipeline.predict(str(img_path)))
                elapsed_ms = round((time.perf_counter() - t_page) * 1000)

                res_json = out_list[0].json if out_list else {}
                inner = res_json.get("res", res_json)
                blocks = normalize_paddle_blocks(inner)
                char_count = sum(len(b["plain_text"]) for b in blocks)
                label_counts = dict(collections.Counter(b["block_type"] for b in blocks))

                record = {
                    "page_id": pid,
                    "document_id": p["document_id"],
                    "doc_title": p["doc_title"],
                    "page_index": p["page_index"],
                    "cache_rel_path": p["cache_rel_path"],
                    "width": inner.get("width"),
                    "height": inner.get("height"),
                    "pipeline_version": "v1.8",
                    "layout_model": "PP-DocLayoutV4",
                    "vlm_model": model_id,
                    "elapsed_ms": elapsed_ms,
                    "block_count": len(blocks),
                    "char_count": char_count,
                    "label_counts": label_counts,
                    "blocks": blocks,
                }
                out_file = out_dir / f"page_{pid:04d}.json"
                out_file.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

                if i == 1 or i % 5 == 0 or i == len(todo):
                    elapsed_total = time.time() - t_run_start
                    avg_s = elapsed_total / i
                    eta_s = avg_s * (len(todo) - i)
                    print(
                        f"  [{i:2d}/{len(todo)}] page_{pid:04d} ({pathlib.Path(p['media_rel_path']).name}) "
                        f"→ {len(blocks):2d} 塊, {char_count:4d} 字, {elapsed_ms/1000:.2f}s "
                        f"(平均 {avg_s:.2f}s/頁, 預估剩餘 {eta_s:.0f}s)",
                        flush=True,
                    )
    finally:
        if srv_proc is not None:
            srv_proc.terminate()
            try:
                srv_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                srv_proc.kill()
        if srv_log_fp is not None:
            srv_log_fp.close()

    # 彙整全量統計
    all_records = []
    label_totals: collections.Counter = collections.Counter()
    for p in pages:
        f = out_dir / f"page_{p['id']:04d}.json"
        if f.exists():
            rec = json.loads(f.read_text(encoding="utf-8"))
            all_records.append(rec)
            for k, v in (rec.get("label_counts") or {}).items():
                label_totals[k] += v

    total_ms = sum(r.get("elapsed_ms", 0) for r in all_records)
    total_blocks = sum(r.get("block_count", 0) for r in all_records)
    total_chars = sum(r.get("char_count", 0) for r in all_records)
    summary = {
        "pipeline_version": "v1.8",
        "layout_model": "PP-DocLayoutV4",
        "vlm_model": model_id,
        "page_count": len(all_records),
        "total_infer_sec": round(total_ms / 1000, 2),
        "avg_sec_per_page": round((total_ms / 1000) / max(1, len(all_records)), 2),
        "wall_sec_this_run": round(time.time() - t_run_start, 2),
        "total_blocks": total_blocks,
        "avg_blocks_per_page": round(total_blocks / max(1, len(all_records)), 1),
        "total_chars": total_chars,
        "label_totals": dict(label_totals.most_common()),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def generate_compare_html(db_path: pathlib.Path, data_root: pathlib.Path) -> pathlib.Path:
    """產出 macOS Vision 與 PaddleOCR-VL-1.8 並陳對照預覽頁（pilot_data/compare.html）。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    paddle_dir = data_root / "raw_runs" / "paddleocr_vl_18"
    vision_dir = data_root / "raw_runs" / "vision_ocr"

    docs = []
    all_tags: set[str] = set()
    vision_stats = {"blocks": 0, "chars": 0, "ms": 0, "pages": 0}
    paddle_stats = {"blocks": 0, "chars": 0, "ms": 0, "pages": 0, "labels": collections.Counter()}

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
            v_blks = [
                {
                    "id": b["id"],
                    "o": b["reading_order"],
                    "t": b["block_type"],
                    "b": [b["ymin"], b["xmin"], b["ymax"], b["xmax"]],
                    "txt": b["text_en"],
                    "c": b["confidence"],
                }
                for b in conn.execute("SELECT * FROM blocks WHERE page_id=? ORDER BY reading_order", (pid,)).fetchall()
            ]
            v_raw_file = vision_dir / f"page_{pid:04d}.json"
            v_ms = 0
            if v_raw_file.exists():
                v_raw = json.loads(v_raw_file.read_text(encoding="utf-8"))
                v_ms = int(v_raw.get("elapsed_ms", 0))
            v_chars = sum(len(b["txt"]) for b in v_blks)
            vision_stats["blocks"] += len(v_blks)
            vision_stats["chars"] += v_chars
            vision_stats["ms"] += v_ms
            vision_stats["pages"] += 1

            p_file = paddle_dir / f"page_{pid:04d}.json"
            p_blks = []
            p_ms = 0
            p_chars = 0
            if p_file.exists():
                p_rec = json.loads(p_file.read_text(encoding="utf-8"))
                p_ms = int(p_rec.get("elapsed_ms", 0))
                for pb in p_rec.get("blocks", []):
                    p_blks.append(
                        {
                            "id": pb["id"],
                            "o": pb["reading_order"],
                            "t": pb["block_type"],
                            "b": pb["bbox"],
                            "txt": pb["text"],
                            "plain": pb["plain_text"],
                            "html": bool(pb.get("is_html")),
                        }
                    )
                    paddle_stats["labels"][pb["block_type"]] += 1
                p_chars = int(p_rec.get("char_count", 0))
                paddle_stats["blocks"] += len(p_blks)
                paddle_stats["chars"] += p_chars
                paddle_stats["ms"] += p_ms
                paddle_stats["pages"] += 1

            pages_out.append(
                {
                    "id": pid,
                    "idx": p["page_index"],
                    "file": pathlib.Path(p["media_rel_path"]).name,
                    "img": p["cache_rel_path"],
                    "rot": p["rotation"],
                    "dup": bool(p["duplicate_flag"]),
                    "v_conf": p["avg_confidence"],
                    "v_ms": v_ms,
                    "v_chars": v_chars,
                    "v_blocks": v_blks,
                    "p_ms": p_ms,
                    "p_chars": p_chars,
                    "p_blocks": p_blks,
                }
            )
        docs.append(
            {
                "id": d["id"],
                "title": d["title"],
                "tags": d_tags,
                "src": d["source_rel_path"],
                "pages": pages_out,
            }
        )
    conn.close()

    summary_payload = {
        "vision": {
            "pages": vision_stats["pages"],
            "blocks": vision_stats["blocks"],
            "avg_blocks": round(vision_stats["blocks"] / max(1, vision_stats["pages"]), 1),
            "chars": vision_stats["chars"],
            "total_sec": round(vision_stats["ms"] / 1000, 1),
            "avg_sec": round((vision_stats["ms"] / 1000) / max(1, vision_stats["pages"]), 2),
        },
        "paddle": {
            "model": "PaddleOCR-VL-1.8 (PP-DocLayoutV4 + MLX BF16)",
            "pages": paddle_stats["pages"],
            "blocks": paddle_stats["blocks"],
            "avg_blocks": round(paddle_stats["blocks"] / max(1, paddle_stats["pages"]), 1),
            "chars": paddle_stats["chars"],
            "total_sec": round(paddle_stats["ms"] / 1000, 1),
            "avg_sec": round((paddle_stats["ms"] / 1000) / max(1, paddle_stats["pages"]), 2),
            "labels": dict(paddle_stats["labels"].most_common()),
        },
    }
    payload = json.dumps(
        {"tags": sorted(all_tags), "docs": docs, "summary": summary_payload},
        ensure_ascii=False,
    ).replace("</script>", "<\\/script>")

    html_doc = f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>macOS Vision vs PaddleOCR-VL-1.8 並陳對照（74 頁實測）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", sans-serif; display: flex; height: 100vh; background: #111318; color: #e6e8ec; overflow: hidden; }}
  aside {{ width: 270px; min-width: 240px; border-right: 1px solid #262b35; display: flex; flex-direction: column; background: #171a21; }}
  .pad {{ padding: 11px; border-bottom: 1px solid #262b35; }}
  .brand {{ font-weight: 700; font-size: 13px; margin-bottom: 6px; color: #f8fafc; }}
  input[type=search] {{ width: 100%; padding: 7px 9px; border-radius: 6px; border: 1px solid #353c4a; background: #0e1014; color: #fff; font-size: 12px; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; max-height: 92px; overflow: auto; }}
  .tag {{ font-size: 11px; padding: 2px 7px; border-radius: 99px; background: #232834; color: #b8c0cf; cursor: pointer; }}
  .tag.active {{ background: #2563eb; color: #fff; }}
  .doc-list {{ flex: 1; overflow: auto; padding: 7px; }}
  .doc-item {{ padding: 7px 9px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; font-size: 12px; border: 1px solid transparent; }}
  .doc-item:hover {{ background: #212633; }}
  .doc-item.active {{ background: #1e2f52; border-color: #3b82f6; }}
  .doc-meta {{ font-size: 11px; color: #8c95a6; margin-top: 2px; }}
  .search-hit {{ padding: 6px 8px; border-radius: 6px; background: #1d222e; margin-bottom: 5px; cursor: pointer; font-size: 11px; border-left: 3px solid #f59e0b; }}
  .search-hit:hover {{ background: #283041; }}

  main {{ flex: 1; display: flex; flex-direction: column; min-width: 0; }}
  header {{ padding: 8px 12px; border-bottom: 1px solid #262b35; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; background: #171a21; font-size: 12px; }}
  button {{ padding: 5px 10px; border-radius: 6px; border: 1px solid #353c4a; background: #232834; color: #e6e8ec; cursor: pointer; font-size: 12px; }}
  button.primary {{ background: #2563eb; border-color: #3b82f6; color: #fff; }}
  button.active {{ background: #0f766e; border-color: #14b8a6; color: #fff; }}
  button:hover {{ filter: brightness(1.12); }}
  .badge {{ display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 99px; font-size: 11px; font-weight: 600; }}
  .badge.v {{ background: rgba(56, 189, 248, 0.16); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.35); }}
  .badge.p {{ background: rgba(52, 211, 153, 0.16); color: #6ee7b7; border: 1px solid rgba(52, 211, 153, 0.35); }}

  .stage {{ flex: 1; overflow: auto; padding: 12px; display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }}
  .stage.single {{ grid-template-columns: 1fr; justify-items: center; }}
  .pane {{ display: flex; flex-direction: column; align-items: center; min-width: 0; background: #161920; border: 1px solid #262b35; border-radius: 8px; padding: 8px; }}
  .pane-head {{ width: 100%; display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; font-size: 12px; gap: 6px; flex-wrap: wrap; }}
  .pane-title {{ font-weight: 700; display: flex; align-items: center; gap: 6px; }}
  .page-wrap {{ position: relative; display: inline-block; max-width: 100%; background: #000; box-shadow: 0 6px 24px rgba(0,0,0,.45); cursor: pointer; }}
  .page-wrap img {{ display: block; max-height: calc(100vh - 140px); width: auto; max-width: 100%; user-select: none; }}
  .overlay {{ position: absolute; inset: 0; pointer-events: none; }}
  .overlay.interactive {{ pointer-events: auto; }}

  .blk {{ position: absolute; border: 1.5px solid rgba(56, 189, 248, 0.8); background: rgba(15, 23, 42, 0.12); overflow: hidden; transition: background .1s; }}
  .blk.v-low {{ border-color: rgba(244, 63, 94, 0.92); }}
  .blk.p-text {{ border-color: rgba(52, 211, 153, 0.85); background: rgba(16, 185, 129, 0.10); }}
  .blk.p-table {{ border-color: rgba(192, 132, 252, 0.92); background: rgba(168, 85, 247, 0.14); }}
  .blk.p-title {{ border-color: rgba(251, 191, 36, 0.92); background: rgba(245, 158, 11, 0.14); }}
  .blk.p-meta {{ border-color: rgba(148, 163, 184, 0.78); background: rgba(148, 163, 184, 0.10); }}
  .blk.p-seal {{ border-color: rgba(248, 113, 113, 0.92); background: rgba(239, 68, 68, 0.14); }}
  .blk.p-img {{ border: 1.5px dashed rgba(148, 163, 184, 0.7); background: rgba(148, 163, 184, 0.06); }}

  .blk.filled {{ background: rgba(250, 246, 232, 0.95) !important; border-color: rgba(160, 120, 45, 0.65); color: #161616; padding: 2px 3px; font-size: clamp(7.5px, 0.62vw, 11px); line-height: 1.18; white-space: pre-wrap; }}
  .blk.p-img.filled {{ background: rgba(30, 41, 59, 0.35) !important; color: #cbd5e1; }}
  .blk.hit {{ border: 2.5px solid #f59e0b !important; background: rgba(245, 158, 11, 0.32) !important; z-index: 6; }}
  .blk.matched {{ border: 2.5px solid #f43f5e !important; background: rgba(244, 63, 94, 0.25) !important; z-index: 5; }}
  .blk:hover {{ border-color: #fde047; background: rgba(250, 204, 21, 0.24); z-index: 7; }}

  .inspector {{ width: 370px; min-width: 310px; border-left: 1px solid #262b35; background: #171a21; display: flex; flex-direction: column; overflow: hidden; }}
  .tabs {{ display: flex; border-bottom: 1px solid #262b35; }}
  .tab {{ flex: 1; padding: 9px 6px; text-align: center; font-size: 12px; cursor: pointer; color: #94a3b8; border-bottom: 2px solid transparent; }}
  .tab.active {{ color: #fff; font-weight: 600; border-bottom-color: #3b82f6; background: #1d222e; }}
  .insp-body {{ flex: 1; overflow: auto; padding: 11px; font-size: 12px; line-height: 1.5; }}
  .card {{ background: #11141b; border: 1px solid #262b35; border-radius: 7px; padding: 9px; margin-bottom: 10px; }}
  .card-title {{ font-weight: 700; font-size: 12px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }}
  .pill {{ display: inline-block; padding: 1px 6px; border-radius: 4px; background: #232834; font-size: 10.5px; margin-right: 4px; color: #cbd5e1; }}
  .mono {{ white-space: pre-wrap; word-break: break-word; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; background: #0b0d12; padding: 8px; border-radius: 5px; color: #e2e8f0; border: 1px solid #1f2430; max-height: 300px; overflow: auto; }}
  .tbl-preview {{ overflow: auto; background: #fff; color: #111; padding: 6px; border-radius: 5px; font-size: 11px; max-height: 280px; }}
  .tbl-preview table {{ border-collapse: collapse; width: 100%; }}
  .tbl-preview td, .tbl-preview th {{ border: 1px solid #999; padding: 3px 5px; text-align: left; vertical-align: top; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 6px; font-size: 10.5px; color: #94a3b8; }}
  .dot {{ display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 3px; vertical-align: middle; }}
  table.stat {{ width: 100%; border-collapse: collapse; font-size: 11.5px; }}
  table.stat th, table.stat td {{ border-bottom: 1px solid #262b35; padding: 5px 4px; text-align: left; }}
  table.stat th {{ color: #94a3b8; font-weight: 600; }}
</style>
</head>
<body>
<aside>
  <div class="pad">
    <div class="brand">Vision vs PaddleOCR-VL-1.8</div>
    <input id="q" type="search" placeholder="全文檢索雙引擎（如 Sugar / Chiang / Taipei）..." />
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
    <button id="layoutToggle">視圖：左右並陳</button>
  </header>
  <div id="stage" class="stage"></div>
</main>
<div class="inspector">
  <div class="tabs">
    <div class="tab active" data-tab="block">區塊並排比對</div>
    <div class="tab" data-tab="full">整頁全文對照</div>
    <div class="tab" data-tab="stats">74 頁總表</div>
  </div>
  <div id="inspBody" class="insp-body"></div>
</div>
<script>
const DATA = {payload};
let activeTag = null;
let curDocIdx = 0;
let curPageIdx = 0;
let showOverlay = true;
let fillText = false;
let viewMode = "both"; // both | paddle | vision
let activeTab = "block"; // block | full | stats
let selSide = null; // "v" | "p"
let selBlock = null;
let matchedBlock = null;
let searchQuery = "";

const tagsEl = document.getElementById("tags");
const listEl = document.getElementById("list");
const stageEl = document.getElementById("stage");
const pageInfoEl = document.getElementById("pageInfo");
const inspBodyEl = document.getElementById("inspBody");

function esc(s) {{
  return String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
}}

function paddleClass(label) {{
  if (label === "table") return "p-table";
  if (label === "doc_title" || label === "paragraph_title" || label === "figure_title") return "p-title";
  if (label === "seal") return "p-seal";
  if (label === "image" || label === "chart") return "p-img";
  if (label === "header" || label === "footer" || label === "number" || label === "footnote" || label === "vision_footnote" || label === "aside_text") return "p-meta";
  return "p-text";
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
  const scored = candidates
    .map(c => ({{ blk: c, score: overlapScore(targetBox, c.b) }}))
    .filter(x => x.score > 0.12)
    .sort((a, b) => b.score - a.score);
  return scored;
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
    el.textContent = t.length > 16 ? t.slice(0, 16) + "…" : t;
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
        const pHit = p.p_blocks.find(b => (b.plain || b.txt || "").toLowerCase().includes(q));
        const vHit = p.v_blocks.find(b => (b.txt || "").toLowerCase().includes(q));
        if ((pHit || vHit) && count < 80) {{
          count++;
          const div = document.createElement("div");
          div.className = "search-hit";
          const badges = (vHit ? '<span class="badge v">Vision</span> ' : '') + (pHit ? '<span class="badge p">Paddle</span>' : '');
          const snippet = pHit ? (pHit.plain || pHit.txt) : vHit.txt;
          div.innerHTML = `<div style="font-weight:600;margin-bottom:2px;">${{esc(d.title)}} · p.${{p.idx}} ${{badges}}</div><div style="color:#b8c0cf">${{esc(snippet.slice(0, 95))}}</div>`;
          div.onclick = () => {{
            curDocIdx = di; curPageIdx = pi; showOverlay = true;
            if (pHit) {{ selSide = "p"; selBlock = pHit; matchedBlock = findBestMatches(pHit.b, p.v_blocks); }}
            else {{ selSide = "v"; selBlock = vHit; matchedBlock = findBestMatches(vHit.b, p.p_blocks); }}
            activeTab = "block"; syncTabs(); renderPage();
          }};
          listEl.appendChild(div);
        }}
      }});
    }});
    if (count === 0) listEl.innerHTML = '<div style="padding:12px;color:#8c95a6;font-size:12px;">雙引擎皆找不到符合文字</div>';
    return;
  }}
  DATA.docs.forEach((d, di) => {{
    if (activeTag && !d.tags.includes(activeTag)) return;
    const div = document.createElement("div");
    div.className = "doc-item" + (di === curDocIdx ? " active" : "");
    div.innerHTML = `<div>${{esc(d.title)}}</div><div class="doc-meta">${{d.pages.length}} 頁 · ${{esc(d.tags.slice(0,2).join(" / "))}}</div>`;
    div.onclick = () => {{ curDocIdx = di; curPageIdx = 0; selSide = null; selBlock = null; matchedBlock = null; renderList(); renderPage(); }};
    listEl.appendChild(div);
  }});
}}

function buildPane(page, side) {{
  const isPaddle = side === "p";
  const blocks = isPaddle ? page.p_blocks : page.v_blocks;
  const pane = document.createElement("div");
  pane.className = "pane";

  const head = document.createElement("div");
  head.className = "pane-head";
  if (isPaddle) {{
    head.innerHTML = `
      <div class="pane-title"><span class="badge p">PaddleOCR-VL-1.8</span><span>${{blocks.length}} 區塊 · ${{page.p_chars}} 字 · ${{(page.p_ms/1000).toFixed(2)}}s</span></div>
      <div class="legend">
        <span><i class="dot" style="background:#34d399"></i>text</span>
        <span><i class="dot" style="background:#c084fc"></i>table</span>
        <span><i class="dot" style="background:#fbbf24"></i>title</span>
        <span><i class="dot" style="background:#f87171"></i>seal</span>
        <span><i class="dot" style="background:#94a3b8"></i>header/footer</span>
      </div>`;
  }} else {{
    head.innerHTML = `
      <div class="pane-title"><span class="badge v">macOS Vision</span><span>${{blocks.length}} 區塊 · ${{page.v_chars}} 字 · conf ${{page.v_conf}} · ${{(page.v_ms/1000).toFixed(2)}}s</span></div>
      <div class="legend">
        <span><i class="dot" style="background:#38bdf8"></i>一般框</span>
        <span><i class="dot" style="background:#f43f5e"></i>低信心 (&lt;0.85)</span>
      </div>`;
  }}
  pane.appendChild(head);

  const wrap = document.createElement("div");
  wrap.className = "page-wrap";
  const img = document.createElement("img");
  img.src = page.img;
  wrap.appendChild(img);

  if (showOverlay) {{
    const ov = document.createElement("div");
    ov.className = "overlay interactive";
    const matchedIds = new Set((matchedBlock || []).map(x => x.blk.id));
    for (const b of blocks) {{
      const [y1, x1, y2, x2] = b.b;
      const box = document.createElement("div");
      let cls = "blk";
      if (isPaddle) cls += " " + paddleClass(b.t);
      else if (b.c < 0.85) cls += " v-low";
      if (fillText) cls += " filled";
      if (selSide === side && selBlock && selBlock.id === b.id) cls += " hit";
      else if (selSide && selSide !== side && matchedIds.has(b.id)) cls += " matched";
      box.className = cls;
      box.style.top = (y1 / 10) + "%";
      box.style.left = (x1 / 10) + "%";
      box.style.height = Math.max(0.8, (y2 - y1) / 10) + "%";
      box.style.width = Math.max(0.8, (x2 - x1) / 10) + "%";
      if (fillText) {{
        box.textContent = isPaddle ? (b.plain || b.txt || (b.t === "image" ? "[IMAGE]" : "")) : b.txt;
      }}
      box.title = isPaddle ? `#${{b.o}} [${{b.t}}] ${{(b.plain || b.txt).slice(0, 60)}}` : `#${{b.o}} [${{b.t}}] conf=${{b.c}} ${{b.txt.slice(0, 60)}}`;
      box.onclick = (e) => {{
        e.stopPropagation();
        selSide = side;
        selBlock = b;
        matchedBlock = findBestMatches(b.b, isPaddle ? page.v_blocks : page.p_blocks);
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

function renderBlockCard(title, badgeCls, b, isPaddle) {{
  let body = "";
  if (isPaddle && b.html) {{
    body = `<div style="font-size:11px;color:#c4b5fd;margin-bottom:4px;">偵測為 HTML 表格（自動渲染）：</div>
            <div class="tbl-preview">${{b.txt}}</div>
            <details style="margin-top:6px;"><summary style="cursor:pointer;color:#94a3b8;font-size:11px;">查看原始 HTML</summary><div class="mono" style="margin-top:4px;">${{esc(b.txt)}}</div></details>`;
  }} else {{
    const content = isPaddle ? (b.txt || (b.t === "image" ? "（非文字影像／簽名區塊）" : "（空）")) : b.txt;
    body = `<div class="mono">${{esc(content)}}</div>`;
  }}
  const meta = isPaddle
    ? `<span class="pill">#${{b.o}}</span><span class="pill">${{esc(b.t)}}</span><span class="pill">bbox [${{b.b.join(",")}}]</span>`
    : `<span class="pill">#${{b.o}}</span><span class="pill">${{esc(b.t)}}</span><span class="pill">conf ${{b.c}}</span><span class="pill">bbox [${{b.b.join(",")}}]</span>`;
  return `<div class="card"><div class="card-title"><span>${{title}}</span><span class="badge ${{badgeCls}}">${{isPaddle ? "PaddleOCR-VL-1.8" : "macOS Vision"}}</span></div><div style="margin-bottom:6px;">${{meta}}</div>${{body}}</div>`;
}}

function renderInspector(page) {{
  if (activeTab === "stats") {{
    const s = DATA.summary;
    const labelRows = Object.entries(s.paddle.labels).map(([k, v]) => `<tr><td><code>${{esc(k)}}</code></td><td>${{v}}</td></tr>`).join("");
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title">74 頁實測總體對比</div>
        <table class="stat">
          <tr><th>指標</th><th>macOS Vision</th><th>PaddleOCR-VL-1.8</th></tr>
          <tr><td>處理頁數</td><td>${{s.vision.pages}}</td><td>${{s.paddle.pages}}</td></tr>
          <tr><td>總區塊數</td><td>${{s.vision.blocks}} (${{s.vision.avg_blocks}}/頁)</td><td>${{s.paddle.blocks}} (${{s.paddle.avg_blocks}}/頁)</td></tr>
          <tr><td>辨識總字元</td><td>${{s.vision.chars.toLocaleString()}}</td><td>${{s.paddle.chars.toLocaleString()}}</td></tr>
          <tr><td>單頁平均耗時</td><td>${{s.vision.avg_sec}} s</td><td>${{s.paddle.avg_sec}} s</td></tr>
          <tr><td>推論總計時</td><td>${{s.vision.total_sec}} s (4執行緒並發)</td><td>${{s.paddle.total_sec}} s (單頁加總)</td></tr>
        </table>
      </div>
      <div class="card">
        <div class="card-title">PP-DocLayoutV4 語意區塊分佈</div>
        <table class="stat"><tr><th>語意標籤</th><th>總數</th></tr>${{labelRows}}</table>
      </div>`;
    return;
  }}

  if (activeTab === "full") {{
    const pText = page.p_blocks.map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.plain || b.txt}}`).join("\\n\\n");
    const vText = page.v_blocks.map(b => `[#${{b.o}} ${{b.t}}]\\n${{b.txt}}`).join("\\n\\n");
    inspBodyEl.innerHTML = `
      <div class="card">
        <div class="card-title"><span>PaddleOCR-VL-1.8 整頁輸出</span><span class="badge p">${{page.p_blocks.length}} 塊 · ${{page.p_chars}} 字</span></div>
        <div class="mono" style="max-height:36vh;">${{esc(pText)}}</div>
      </div>
      <div class="card">
        <div class="card-title"><span>macOS Vision 整頁輸出</span><span class="badge v">${{page.v_blocks.length}} 塊 · ${{page.v_chars}} 字</span></div>
        <div class="mono" style="max-height:36vh;">${{esc(vText)}}</div>
      </div>`;
    return;
  }}

  if (!selBlock) {{
    inspBodyEl.innerHTML = `
      <div class="card" style="color:#94a3b8;">
        <div style="font-weight:600;color:#e2e8f0;margin-bottom:6px;">操作提示</div>
        <div>1. 點擊左側（Vision）或右側（PaddleOCR-VL-1.8）圖上的任一區塊，會自動在對面以<b style="color:#f43f5e;">紅框</b>標出空間重疊區塊，並於此處上下並排顯示雙方文字。</div>
        <div style="margin-top:6px;">2. 按 <code>←</code> / <code>→</code> 翻頁，按 <code>空白鍵</code> 一鍵開關疊層，點「顯示：模擬覆蓋文字」可直接檢視覆蓋閱讀感。</div>
        <div style="margin-top:6px;">3. 切到上方「整頁全文對照」或「74 頁總表」可一次檢視整頁文字與總體統計。</div>
      </div>`;
    return;
  }}

  let htmlParts = [];
  if (selSide === "p") {{
    htmlParts.push(renderBlockCard("目前選取（右圖）", "p", selBlock, true));
    if (matchedBlock && matchedBlock.length) {{
      htmlParts.push(`<div style="font-size:11px;color:#94a3b8;margin:4px 0 6px;">對面 macOS Vision 重疊區塊（共 ${{matchedBlock.length}} 個）：</div>`);
      for (const m of matchedBlock.slice(0, 6)) {{
        htmlParts.push(renderBlockCard(`對應區塊（重疊 ${{Math.round(m.score*100)}}%）`, "v", m.blk, false));
      }}
    }} else {{
      htmlParts.push(`<div class="card" style="color:#94a3b8;">對面 macOS Vision 在此區域無重疊區塊。</div>`);
    }}
  }} else {{
    htmlParts.push(renderBlockCard("目前選取（左圖）", "v", selBlock, false));
    if (matchedBlock && matchedBlock.length) {{
      htmlParts.push(`<div style="font-size:11px;color:#94a3b8;margin:4px 0 6px;">對面 PaddleOCR-VL-1.8 重疊區塊（共 ${{matchedBlock.length}} 個）：</div>`);
      for (const m of matchedBlock.slice(0, 6)) {{
        htmlParts.push(renderBlockCard(`對應區塊（重疊 ${{Math.round(m.score*100)}}%）`, "p", m.blk, true));
      }}
    }} else {{
      htmlParts.push(`<div class="card" style="color:#94a3b8;">對面 PaddleOCR-VL-1.8 在此區域無重疊區塊。</div>`);
    }}
  }}
  inspBodyEl.innerHTML = htmlParts.join("");
}}

function syncTabs() {{
  document.querySelectorAll(".tab").forEach(el => {{
    el.classList.toggle("active", el.dataset.tab === activeTab);
  }});
}}

function renderPage() {{
  const doc = DATA.docs[curDocIdx];
  const page = doc.pages[curPageIdx];
  pageInfoEl.innerHTML = `<b>${{esc(doc.title)}}</b> · 第 ${{page.idx}}/${{doc.pages.length}} 頁（<code>${{esc(page.file)}}</code>｜轉正 ${{page.rot}}°${{page.dup ? "｜⚠️重複檔名" : ""}}）`;
  stageEl.innerHTML = "";
  stageEl.className = "stage" + (viewMode === "both" ? "" : " single");
  if (viewMode === "both" || viewMode === "vision") stageEl.appendChild(buildPane(page, "v"));
  if (viewMode === "both" || viewMode === "paddle") stageEl.appendChild(buildPane(page, "p"));

  document.getElementById("overlayToggle").textContent = "疊層：" + (showOverlay ? "開（空白鍵）" : "關（空白鍵）");
  document.getElementById("fillToggle").textContent = "顯示：" + (fillText ? "模擬覆蓋文字" : "透明框線");
  document.getElementById("layoutToggle").textContent =
    viewMode === "both" ? "視圖：左右並陳" : (viewMode === "paddle" ? "視圖：僅 PaddleOCR-VL-1.8" : "視圖：僅 macOS Vision");
  renderInspector(page);
}}

document.querySelectorAll(".tab").forEach(el => {{
  el.onclick = () => {{ activeTab = el.dataset.tab; syncTabs(); renderInspector(DATA.docs[curDocIdx].pages[curPageIdx]); }};
}});
document.getElementById("prev").onclick = () => {{
  selSide = null; selBlock = null; matchedBlock = null;
  if (curPageIdx > 0) {{ curPageIdx--; renderPage(); }}
  else if (curDocIdx > 0) {{ curDocIdx--; curPageIdx = DATA.docs[curDocIdx].pages.length - 1; renderList(); renderPage(); }}
}};
document.getElementById("next").onclick = () => {{
  selSide = null; selBlock = null; matchedBlock = null;
  const doc = DATA.docs[curDocIdx];
  if (curPageIdx < doc.pages.length - 1) {{ curPageIdx++; renderPage(); }}
  else if (curDocIdx < DATA.docs.length - 1) {{ curDocIdx++; curPageIdx = 0; renderList(); renderPage(); }}
}};
document.getElementById("overlayToggle").onclick = () => {{ showOverlay = !showOverlay; renderPage(); }};
document.getElementById("fillToggle").onclick = () => {{ fillText = !fillText; showOverlay = true; renderPage(); }};
document.getElementById("layoutToggle").onclick = () => {{
  viewMode = viewMode === "both" ? "paddle" : (viewMode === "paddle" ? "vision" : "both");
  renderPage();
}};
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
    parser = argparse.ArgumentParser(description="R1c：PaddleOCR-VL-1.8（MLX BF16）74 頁實測與 Vision 並陳預覽")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--model", default=DEFAULT_MODEL_ID)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--server-url", default=None, help="若已自行啟動 mlx_vlm.server，傳入 http://127.0.0.1:PORT/v1")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--force", action="store_true", help="忽略既有快取，強制重跑所有頁面")
    parser.add_argument("--limit", type=int, default=None, help="僅跑前 N 頁（除錯用）")
    parser.add_argument("--compare-only", action="store_true", help="僅從既有結果重生 pilot_data/compare.html")
    args = parser.parse_args()

    db_path = args.data_root / "db" / "archive.sqlite"
    if not db_path.exists():
        raise FileNotFoundError(f"找不到 {db_path}，請先執行 src/run_pilot_local.py")

    if not args.compare_only:
        summary = run_paddle_on_pages(
            db_path=db_path,
            data_root=args.data_root,
            model_id=args.model,
            port=args.port,
            server_url=args.server_url,
            concurrency=args.concurrency,
            force=args.force,
            limit=args.limit,
        )
        print("\n=== PaddleOCR-VL-1.8 實測統計 ===")
        for k, v in summary.items():
            print(f"  {k}: {v}")

    compare_path = generate_compare_html(db_path, args.data_root)
    print(f"\n並陳對照預覽頁已產出：{compare_path} ({compare_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
