#!/usr/bin/env python3
"""74 頁零費用本機實測（R1a）：入庫（方案 3-2）→ macOS Vision 轉正與抓框 → 轉正 WebP 快取 → 段落合併入庫 → 互動式 HTML 預覽頁。"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import pathlib
import statistics
import subprocess
import sys
import time

from PIL import Image

from db import connect, rebuild_page_fts
from ingest import ingest_directory

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def ensure_vision_binary() -> pathlib.Path:
    bin_path = REPO_ROOT / "tmp" / "vision_ocr"
    src_path = REPO_ROOT / "src" / "vision_ocr.swift"
    if not bin_path.exists() or src_path.stat().st_mtime > bin_path.stat().st_mtime:
        bin_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["swiftc", "-O", str(src_path), "-o", str(bin_path)], check=True)
    return bin_path


def group_lines_into_blocks(lines: list[dict]) -> list[dict]:
    """將 Vision 逐行辨識結果依欄位與垂直間距合併為段落區塊，避免跨欄誤併。"""
    if not lines:
        return []

    # 先估計中位行高
    heights = [max(4, l["bbox"][2] - l["bbox"][0]) for l in lines]
    med_h = statistics.median(heights) if heights else 14

    # 依 Vision 原生順序或空間順序掃描，嘗試將相鄰且水平重疊、垂直間距合理、左緣接近的行合為一段
    # 注意：macOS Vision 對多欄文件已自動按欄序輸出，因此沿其順序做安全合併能保留多欄閱讀順序！
    blocks: list[dict] = []
    for l in lines:
        ymin, xmin, ymax, xmax = l["bbox"]
        lh = max(4, ymax - ymin)
        lw = max(1, xmax - xmin)
        text = l["text"]
        conf = float(l["confidence"])

        merged = False
        if blocks:
            prev = blocks[-1]
            pymin, pxmin, pymax, pxmax = prev["bbox"]
            last_ymin, last_xmin, last_ymax, last_xmax = prev["_last_bbox"]
            last_h = max(4, last_ymax - last_ymin)

            # 判斷是否屬於同一欄的下一行
            v_gap = ymin - last_ymax
            overlap_x = min(xmax, pxmax) - max(xmin, pxmin)
            min_w = min(lw, max(1, pxmax - pxmin))
            x_overlap_ratio = overlap_x / min_w if min_w > 0 else 0.0
            left_shift = abs(xmin - pxmin)
            same_row = abs(ymin - last_ymin) <= max(6, int(0.45 * min(lh, last_h)))

            # 避免把左右兩個表格欄位合在同一塊；只合併「垂直緊鄰的下一行」
            max_v_gap = max(10, int(med_h * 1.15))
            if (
                not same_row
                and -int(med_h * 0.35) <= v_gap <= max_v_gap
                and x_overlap_ratio >= 0.35
                and left_shift <= 85
                and abs(lh - last_h) <= max(8, int(med_h * 0.7))
                and len(prev["_lines"]) < 14
            ):
                prev["bbox"] = [
                    min(pymin, ymin),
                    min(pxmin, xmin),
                    max(pymax, ymax),
                    max(pxmax, xmax),
                ]
                prev["_last_bbox"] = [ymin, xmin, ymax, xmax]
                prev["_lines"].append(text)
                prev["_confs"].append(conf)
                merged = True

        if not merged:
            blocks.append(
                {
                    "bbox": [ymin, xmin, ymax, xmax],
                    "_last_bbox": [ymin, xmin, ymax, xmax],
                    "_lines": [text],
                    "_confs": [conf],
                }
            )

    result = []
    for idx, b in enumerate(blocks, start=1):
        # 處理英文行尾連字號斷字（如 "colon-\nial"）
        joined_parts: list[str] = []
        for ln in b["_lines"]:
            if joined_parts and joined_parts[-1].endswith("-") and len(joined_parts[-1]) > 1 and ln and ln[0].islower():
                joined_parts[-1] = joined_parts[-1][:-1] + ln
            else:
                joined_parts.append(ln)
        text_en = " ".join(joined_parts)
        avg_c = sum(b["_confs"]) / len(b["_confs"])
        ymin, xmin, ymax, xmax = b["bbox"]
        # 簡單啟發式標記區塊類型
        btype = "paragraph"
        upper = text_en.upper()
        if "DECLASSIFIED" in upper or "CONFIDENTIAL" in upper or "SECRET" in upper:
            if len(text_en) <= 60:
                btype = "stamp"
        elif ymin <= 70 and len(text_en) <= 80:
            btype = "header"
        elif ymin >= 880 and len(text_en) <= 80:
            btype = "footer"

        result.append(
            {
                "reading_order": idx,
                "block_type": btype,
                "bbox": [ymin, xmin, ymax, xmax],
                "text_en": text_en,
                "confidence": round(avg_c, 4),
                "line_count": len(b["_lines"]),
            }
        )
    return result


def make_webp_preview(src_path: pathlib.Path, dst_path: pathlib.Path, rotation_cw: int, max_dim: int = 1800) -> tuple[int, int, int]:
    """依偵測出的順時針旋轉角度轉正並輸出輕量 WebP 閱讀圖（不修改原圖）。"""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        # PIL rotate() 正角度為逆時針，故順時針 deg 等於 rotate(-deg, expand=True)
        rot = ((rotation_cw % 360) + 360) % 360
        if rot == 90:
            im = im.transpose(Image.Transpose.ROTATE_270)
        elif rot == 180:
            im = im.transpose(Image.Transpose.ROTATE_180)
        elif rot == 270:
            im = im.transpose(Image.Transpose.ROTATE_90)
        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        w, h = im.size
        im.save(dst_path, format="WEBP", quality=80, method=4)
    return w, h, dst_path.stat().st_size


def process_one_page(
    bin_path: pathlib.Path,
    media_root: pathlib.Path,
    data_root: pathlib.Path,
    page_row: dict,
) -> dict:
    page_id = page_row["id"]
    src_path = media_root / page_row["media_rel_path"]
    raw_json_path = data_root / "raw_runs" / "vision_ocr" / f"page_{page_id:04d}.json"
    raw_json_path.parent.mkdir(parents=True, exist_ok=True)

    out = subprocess.check_output([str(bin_path), str(src_path)], text=True)
    ocr_data = json.loads(out)
    raw_json_path.write_text(json.dumps(ocr_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    cache_rel = f"cache/page_{page_id:04d}.webp"
    cw, ch, csize = make_webp_preview(src_path, data_root / cache_rel, ocr_data["rotation_cw"])
    blocks = group_lines_into_blocks(ocr_data["lines"])

    return {
        "page_id": page_id,
        "rotation_cw": ocr_data["rotation_cw"],
        "cache_rel": cache_rel,
        "cache_size": csize,
        "raw_size": src_path.stat().st_size,
        "line_count": ocr_data["line_count"],
        "char_count": ocr_data["char_count"],
        "avg_confidence": ocr_data["avg_confidence"],
        "elapsed_ms": ocr_data["elapsed_ms"],
        "blocks": blocks,
    }


def generate_html_viewer(db_path: pathlib.Path, data_root: pathlib.Path) -> pathlib.Path:
    """產出可直接在瀏覽器開啟的互動式本機輕量殼預覽（檢驗 74 頁轉正、標籤瀏覽、全文檢索與動態疊層框線）。"""
    conn = connect(db_path)
    docs = []
    all_tags = set()
    for d in conn.execute("SELECT * FROM documents ORDER BY id").fetchall():
        d_tags = [
            r["name"]
            for r in conn.execute(
                "SELECT t.name FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=? ORDER BY t.name",
                (d["id"],),
            ).fetchall()
        ]
        all_tags.update(d_tags)
        pages = []
        for p in conn.execute("SELECT * FROM pages WHERE document_id=? ORDER BY page_index", (d["id"],)).fetchall():
            blks = [
                {
                    "id": b["id"],
                    "o": b["reading_order"],
                    "t": b["block_type"],
                    "b": [b["ymin"], b["xmin"], b["ymax"], b["xmax"]],
                    "en": b["text_en"],
                    "c": b["confidence"],
                }
                for b in conn.execute(
                    "SELECT * FROM blocks WHERE page_id=? ORDER BY reading_order", (p["id"],)
                ).fetchall()
            ]
            pages.append(
                {
                    "id": p["id"],
                    "idx": p["page_index"],
                    "file": pathlib.Path(p["media_rel_path"]).name,
                    "img": p["cache_rel_path"],
                    "rot": p["rotation"],
                    "dup": bool(p["duplicate_flag"]),
                    "conf": p["avg_confidence"],
                    "blocks": blks,
                }
            )
        docs.append(
            {
                "id": d["id"],
                "title": d["title"],
                "tags": d_tags,
                "src": d["source_rel_path"],
                "pages": pages,
            }
        )
    conn.close()

    payload = json.dumps({"tags": sorted(all_tags), "docs": docs}, ensure_ascii=False)
    html = f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>74 頁本機實測預覽（macOS Vision 轉正與動態疊層框線）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", sans-serif; display: flex; height: 100vh; background: #14161a; color: #e6e8ec; }}
  aside {{ width: 320px; border-right: 1px solid #2b2f38; display: flex; flex-direction: column; background: #1a1d24; }}
  .pad {{ padding: 12px; border-bottom: 1px solid #2b2f38; }}
  input[type=search] {{ width: 100%; padding: 8px 10px; border-radius: 6px; border: 1px solid #3a404d; background: #0f1115; color: #fff; font-size: 13px; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; max-height: 120px; overflow: auto; }}
  .tag {{ font-size: 11px; padding: 3px 8px; border-radius: 99px; background: #262b36; color: #b8c0cf; cursor: pointer; border: 1px solid transparent; }}
  .tag.active {{ background: #2b5ce6; color: #fff; }}
  .doc-list {{ flex: 1; overflow: auto; padding: 8px; }}
  .doc-item {{ padding: 8px 10px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; font-size: 13px; border: 1px solid transparent; }}
  .doc-item:hover {{ background: #232833; }}
  .doc-item.active {{ background: #243456; border-color: #4c7ef3; }}
  .doc-meta {{ font-size: 11px; color: #8c95a6; margin-top: 2px; }}
  main {{ flex: 1; display: flex; flex-direction: column; min-width: 0; }}
  header {{ padding: 10px 16px; border-bottom: 1px solid #2b2f38; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; background: #1a1d24; font-size: 13px; }}
  button {{ padding: 6px 11px; border-radius: 6px; border: 1px solid #3a404d; background: #252a35; color: #e6e8ec; cursor: pointer; font-size: 12px; }}
  button.primary {{ background: #2b5ce6; border-color: #4c7ef3; color: #fff; }}
  button:hover {{ filter: brightness(1.12); }}
  .stage {{ flex: 1; overflow: auto; padding: 16px; display: flex; gap: 16px; justify-content: center; align-items: flex-start; }}
  .page-wrap {{ position: relative; display: inline-block; max-width: 100%; box-shadow: 0 8px 30px rgba(0,0,0,.5); background: #000; cursor: pointer; }}
  .page-wrap img {{ display: block; max-height: calc(100vh - 110px); width: auto; max-width: 100%; user-select: none; }}
  .overlay {{ position: absolute; inset: 0; pointer-events: none; }}
  .overlay.interactive {{ pointer-events: auto; }}
  .blk {{ position: absolute; border: 1.5px solid rgba(56, 189, 248, 0.78); background: rgba(15, 23, 42, 0.14); transition: background .12s; overflow: hidden; }}
  .blk.filled {{ background: rgba(250, 246, 232, 0.94); border-color: rgba(180, 140, 60, 0.55); color: #1b1b1b; padding: 2px 3px; font-size: clamp(8px, 0.72vw, 12px); line-height: 1.2; }}
  .blk.hit {{ border: 2.5px solid #f59e0b !important; background: rgba(245, 158, 11, 0.35) !important; z-index: 5; }}
  .blk.low {{ border-color: rgba(244, 63, 94, 0.9); }}
  .blk:hover {{ border-color: #facc15; background: rgba(250, 204, 21, 0.25); z-index: 6; }}
  .inspector {{ width: 320px; border-left: 1px solid #2b2f38; background: #1a1d24; padding: 12px; overflow: auto; font-size: 12px; line-height: 1.55; }}
  .pill {{ display: inline-block; padding: 2px 6px; border-radius: 4px; background: #262b36; font-size: 11px; margin-right: 4px; }}
  .search-hit {{ padding: 7px 9px; border-radius: 6px; background: #202530; margin-bottom: 6px; cursor: pointer; font-size: 12px; border-left: 3px solid #f59e0b; }}
  .search-hit:hover {{ background: #2a3140; }}
</style>
</head>
<body>
<aside>
  <div class="pad">
    <div style="font-weight:600;margin-bottom:6px;">74 頁本機實測殼（Vision OCR）</div>
    <input id="q" type="search" placeholder="全文檢索英文（如 Kung Lung Pao / Sugar / Chiang）..." />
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
    <button id="modeToggle" class="primary">模式：單頁點切（框線）</button>
    <button id="fillToggle">覆蓋文字：框線</button>
    <button id="sideToggle">並排對照：關</button>
  </header>
  <div id="stage" class="stage"></div>
</main>
<div class="inspector">
  <div style="font-weight:600;margin-bottom:8px;">區塊檢視器（點擊或移到框上）</div>
  <div id="blkInfo" style="color:#9aa3b5;">點擊圖片上的任意區塊可查看座標、信心度與 OCR 原文；點擊單頁背景可快速開關疊層。</div>
</div>
<script>
const DATA = {payload};
let activeTag = null;
let curDocIdx = 0;
let curPageIdx = 0;
let showOverlay = true;
let fillText = false;
let sideBySide = false;
let highlightBlockId = null;
let searchQuery = "";

const tagsEl = document.getElementById("tags");
const listEl = document.getElementById("list");
const stageEl = document.getElementById("stage");
const pageInfoEl = document.getElementById("pageInfo");
const blkInfoEl = document.getElementById("blkInfo");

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
    el.textContent = t.length > 18 ? t.slice(0, 18) + "…" : t;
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
        p.blocks.forEach((b) => {{
          if (b.en.toLowerCase().includes(q) && count < 80) {{
            count++;
            const div = document.createElement("div");
            div.className = "search-hit";
            div.innerHTML = `<div style="font-weight:600">${{d.title}} · p.${{p.idx}}</div><div style="color:#b8c0cf;margin-top:2px">${{b.en.slice(0, 110)}}</div>`;
            div.onclick = () => {{ curDocIdx = di; curPageIdx = pi; highlightBlockId = b.id; showOverlay = true; renderPage(); }};
            listEl.appendChild(div);
          }}
        }});
      }});
    }});
    if (count === 0) listEl.innerHTML = '<div style="padding:12px;color:#8c95a6;font-size:12px;">找不到符合文字</div>';
    return;
  }}
  DATA.docs.forEach((d, di) => {{
    if (activeTag && !d.tags.includes(activeTag)) return;
    const div = document.createElement("div");
    div.className = "doc-item" + (di === curDocIdx ? " active" : "");
    div.innerHTML = `<div>${{d.title}}</div><div class="doc-meta">${{d.pages.length}} 頁 · ${{d.tags.slice(0,2).join(" / ")}}</div>`;
    div.onclick = () => {{ curDocIdx = di; curPageIdx = 0; highlightBlockId = null; renderList(); renderPage(); }};
    listEl.appendChild(div);
  }});
}}

function buildPageCard(page, withOverlay) {{
  const wrap = document.createElement("div");
  wrap.className = "page-wrap";
  const img = document.createElement("img");
  img.src = page.img;
  wrap.appendChild(img);
  if (withOverlay) {{
    const ov = document.createElement("div");
    ov.className = "overlay interactive";
    for (const b of page.blocks) {{
      const [y1, x1, y2, x2] = b.b;
      const box = document.createElement("div");
      box.className = "blk" + (fillText ? " filled" : "") + (b.c < 0.85 ? " low" : "") + (b.id === highlightBlockId ? " hit" : "");
      box.style.top = (y1 / 10) + "%";
      box.style.left = (x1 / 10) + "%";
      box.style.height = Math.max(0.8, (y2 - y1) / 10) + "%";
      box.style.width = Math.max(0.8, (x2 - x1) / 10) + "%";
      if (fillText) box.textContent = b.en;
      box.onclick = (e) => {{
        e.stopPropagation();
        highlightBlockId = b.id;
        blkInfoEl.innerHTML = `
          <div style="margin-bottom:6px;"><span class="pill">#${{b.o}}</span><span class="pill">${{b.t}}</span><span class="pill">conf ${{b.c}}</span></div>
          <div style="color:#8c95a6;margin-bottom:8px;">bbox: [${{b.b.join(", ")}}]</div>
          <div style="white-space:pre-wrap;color:#eef2ff;background:#0f1115;padding:10px;border-radius:6px;">${{b.en}}</div>`;
        renderPage();
      }};
      ov.appendChild(box);
    }}
    wrap.appendChild(ov);
  }}
  if (!sideBySide) {{
    wrap.onclick = () => {{ showOverlay = !showOverlay; renderPage(); }};
  }}
  return wrap;
}}

function renderPage() {{
  const doc = DATA.docs[curDocIdx];
  const page = doc.pages[curPageIdx];
  pageInfoEl.innerHTML = `<b>${{doc.title}}</b> · 第 ${{page.idx}}/${{doc.pages.length}} 頁（<code>${{page.file}}</code>｜轉正 ${{page.rot}}°｜${{page.blocks.length}} 區塊｜conf ${{page.conf}}${{page.dup ? "｜⚠️重複檔名" : ""}}）`;
  stageEl.innerHTML = "";
  if (sideBySide) {{
    stageEl.appendChild(buildPageCard(page, false));
    stageEl.appendChild(buildPageCard(page, true));
  }} else {{
    stageEl.appendChild(buildPageCard(page, showOverlay));
  }}
  document.getElementById("modeToggle").textContent = "疊層：" + (showOverlay ? "開（點圖切換）" : "關（點圖切換）");
  document.getElementById("fillToggle").textContent = "顯示：" + (fillText ? "模擬覆蓋文字" : "透明框線");
  document.getElementById("sideToggle").textContent = "並排對照：" + (sideBySide ? "開" : "關");
}}

document.getElementById("prev").onclick = () => {{
  if (curPageIdx > 0) {{ curPageIdx--; renderPage(); }}
  else if (curDocIdx > 0) {{ curDocIdx--; curPageIdx = DATA.docs[curDocIdx].pages.length - 1; renderList(); renderPage(); }}
}};
document.getElementById("next").onclick = () => {{
  const doc = DATA.docs[curDocIdx];
  if (curPageIdx < doc.pages.length - 1) {{ curPageIdx++; renderPage(); }}
  else if (curDocIdx < DATA.docs.length - 1) {{ curDocIdx++; curPageIdx = 0; renderList(); renderPage(); }}
}};
document.getElementById("modeToggle").onclick = () => {{ showOverlay = !showOverlay; renderPage(); }};
document.getElementById("fillToggle").onclick = () => {{ fillText = !fillText; showOverlay = true; renderPage(); }};
document.getElementById("sideToggle").onclick = () => {{ sideBySide = !sideBySide; renderPage(); }};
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
    out_path = data_root / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="R1a：74 頁零費用本機實測（入庫＋Vision 轉正抓框＋HTML 預覽）")
    parser.add_argument("--media-root", type=pathlib.Path, default=REPO_ROOT / "test_samples" / "raw")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--preview-only", action="store_true", help="只從既有 SQLite 重生 index.html，不重跑 OCR")
    args = parser.parse_args()

    t_start = time.time()
    db_path = args.data_root / "db" / "archive.sqlite"
    if args.preview_only:
        preview_path = generate_html_viewer(db_path, args.data_root)
        print(f"已重生互動預覽頁：{preview_path}")
        return
    if db_path.exists():
        raise FileExistsError("試跑需要新的 --data-root，避免覆寫已有典藏")

    print("=== 1. 方案 3-2 入庫掃描 ===")
    ingest_stats = ingest_directory(args.media_root, db_path, enable_prefix_split=True)
    for k, v in ingest_stats.items():
        print(f"  {k}: {v}")

    print("\n=== 2. 編譯並執行 macOS Vision 自動轉正＋抓框＋WebP 快取 ===")
    bin_path = ensure_vision_binary()
    conn = connect(db_path)
    run_id = conn.execute(
        "INSERT INTO runs (stage, model_name, prompt_version, notes) VALUES (?, ?, ?, ?)",
        ("vision_ocr_pilot", "apple-vision-accurate", "v1", "vision_ocr"),
    ).lastrowid
    pages = [dict(r) for r in conn.execute("SELECT id, document_id, page_index, media_rel_path FROM pages ORDER BY id").fetchall()]
    conn.commit()

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(process_one_page, bin_path, args.media_root, args.data_root, p) for p in pages]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda r: r["page_id"])
    total_raw_bytes = 0
    total_cache_bytes = 0
    total_blocks = 0
    total_lines = 0
    rot_counts = collections.Counter()
    low_conf_pages = []

    for r in results:
        pid = r["page_id"]
        total_raw_bytes += r["raw_size"]
        total_cache_bytes += r["cache_size"]
        total_blocks += len(r["blocks"])
        total_lines += r["line_count"]
        rot_counts[r["rotation_cw"]] += 1
        if r["avg_confidence"] < 0.90:
            low_conf_pages.append((pid, r["avg_confidence"]))

        conn.execute("INSERT INTO page_runs VALUES(?,?,?)", (pid, run_id, '{"stage":"vision_ocr"}'))
        conn.executemany(
            """
            INSERT INTO blocks (page_id, reading_order, block_type, ymin, xmin, ymax, xmax, text_en, confidence, run_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    pid,
                    b["reading_order"],
                    b["block_type"],
                    b["bbox"][0],
                    b["bbox"][1],
                    b["bbox"][2],
                    b["bbox"][3],
                    b["text_en"],
                    b["confidence"], run_id,
                )
                for b in r["blocks"]
            ],
        )
        conn.execute(
            """
            UPDATE pages
            SET cache_rel_path = ?, rotation = ?, ocr_status = 'ocr_done',
                model_name = 'apple-vision-accurate', avg_confidence = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (r["cache_rel"], r["rotation_cw"], r["avg_confidence"], pid),
        )
        rebuild_page_fts(conn, pid)

    conn.execute(
        "UPDATE runs SET finished_at = datetime('now'), page_count = ? WHERE id = ?",
        (len(results), run_id),
    )
    conn.commit()

    print(f"  處理頁數：{len(results)} 頁（總耗時 {time.time() - t_start:.1f} 秒，平均 {(time.time() - t_start)/len(results):.2f} 秒/頁）")
    print(f"  偵測旋轉分佈（順時針度數）：{dict(sorted(rot_counts.items()))}")
    print(f"  辨識行數：{total_lines} 行 → 合併為 {total_blocks} 個區塊（平均 {total_blocks/len(results):.1f} 塊/頁）")
    print(f"  平均信心度：{sum(r['avg_confidence'] for r in results)/len(results):.4f}；信心度 < 0.90 頁數：{len(low_conf_pages)}")
    print(
        f"  快取壓縮：{total_raw_bytes/(1024*1024):.1f} MB 原圖 → {total_cache_bytes/(1024*1024):.1f} MB 轉正 WebP "
        f"（節省 {(1 - total_cache_bytes/total_raw_bytes)*100:.1f}%）"
    )

    print("\n=== 3. 邏輯文件清單（驗證方案 3-2 切分與 tags） ===")
    for d in conn.execute("SELECT id, title, page_count FROM documents ORDER BY id").fetchall():
        d_tags = [
            row["name"]
            for row in conn.execute(
                "SELECT t.name FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=? ORDER BY t.name",
                (d["id"],),
            ).fetchall()
        ]
        print(f"  D{d['id']:02d} ({d['page_count']:2d}p) {d['title']}  tags={d_tags}")

    print("\n=== 4. FTS5 全文檢索驗證 ===")
    for kw in ("Shambarger", "Kung Lung Pao", "Chiang", "Sugar", "Free Ports"):
        t_q = time.perf_counter()
        hits = conn.execute(
            """
            SELECT d.title, p.page_index, b.text_en
            FROM blocks_fts f
            JOIN blocks b ON b.id = f.block_id
            JOIN pages p ON p.id = f.page_id
            JOIN documents d ON d.id = f.document_id
            WHERE blocks_fts MATCH ?
            LIMIT 3
            """,
            (f'"{kw}"',),
        ).fetchall()
        ms = (time.perf_counter() - t_q) * 1000
        print(f"  查詢 {kw!r}: {len(hits)} 筆以上命中（{ms:.2f} ms）" + (f" → 例：{hits[0]['title']} p.{hits[0]['page_index']}" if hits else ""))

    conn.close()

    preview_path = generate_html_viewer(db_path, args.data_root)
    db_kb = db_path.stat().st_size / 1024
    print(f"\n=== 5. 產出完成 ===")
    print(f"  SQLite DB: {db_path} ({db_kb:.1f} KB)")
    print(f"  互動預覽頁: {preview_path}")


if __name__ == "__main__":
    main()
