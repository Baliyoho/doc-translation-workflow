#!/usr/bin/env python3
"""從既有的 raw_runs/ 原始 JSON 底稿零 API 費用回填 SQLite（blocks、glossary、blocks_fts）並匯出 docs_md/。"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
from contextlib import closing
from typing import Any

from db import connect, rebuild_all_fts
from export_md import export_docs_md
from portability import backup, validate_relative

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_glossary_seed(conn, seed_path: pathlib.Path) -> int:
    if not seed_path.exists():
        return 0
    items = json.loads(seed_path.read_text(encoding="utf-8"))
    count = 0
    for item in items:
        inserted = conn.execute(
            """
            INSERT INTO glossary (term_en, term_zh, category, notes)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(term_en) DO NOTHING
            """,
            (
                item["term_en"].strip(),
                item["term_zh"].strip(),
                item.get("category", "").strip(),
                item.get("notes", "").strip(),
            ),
        )
        count += inserted.rowcount
    return count


def import_raw_runs(
    data_root: pathlib.Path,
    *,
    ocr_run_name: str = "gemini_gemini_3_8_flash",
    translate_run_name: str = "translate_gemini_3_8_flash",
    glossary_seed: pathlib.Path | None = REPO_ROOT / "src" / "glossary_seed.json",
    do_export_md: bool = True,
) -> dict[str, Any]:
    db_path = data_root / "db" / "archive.sqlite"
    ocr_dir = data_root / "raw_runs" / ocr_run_name
    trans_dir = data_root / "raw_runs" / translate_run_name

    if not db_path.exists():
        raise FileNotFoundError(f"找不到資料庫：{db_path}")
    if not ocr_dir.is_dir():
        raise FileNotFoundError(f"找不到 OCR 底稿目錄：{ocr_dir}")

    for name, folder in ((ocr_run_name, ocr_dir), (translate_run_name, trans_dir)):
        validate_relative(name)
        folder.resolve().relative_to((data_root / "raw_runs").resolve())
    with closing(connect(db_path)) as conn, conn:
        backup(conn, db_path, "pre-import")
        stats = _import(conn, ocr_dir, trans_dir, glossary_seed)
    stats["docs_md"] = export_docs_md(db_path, data_root / "docs_md") if do_export_md else {}
    return stats


def _read_source(path, page):
    raw = path.read_bytes()
    data = json.loads(raw)
    for key in ("page_id", "document_id", "page_uid", "sha256"):
        expected = page["id" if key == "page_id" else key]
        if key in data and data[key] != expected:
            raise ValueError(f"{path.name} 來源不符 {key}")
    if data.get("parse_error") or data.get("error"):
        raise ValueError(f"{path.name} 底稿解析失敗")
    return data, {
        "file": path.name,
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        **{k: data.get(k) for k in ("model", "prompt_version", "glossary_version")},
    }


def _import(conn, ocr_dir, trans_dir, glossary_seed):
    seed_hash = (hashlib.sha256(glossary_seed.read_bytes()).hexdigest()
                 if glossary_seed and glossary_seed.exists() else None)
    run_id = conn.execute(
        "INSERT INTO runs(stage,model_name,notes) VALUES ('import_raw_runs',?,?)",
        (ocr_dir.name, json.dumps({"ocr": ocr_dir.name, "translation": trans_dir.name,
                                  "import_seed_sha256": seed_hash})),
    ).lastrowid
    preserved = 0
    pages = [dict(r) for r in conn.execute("SELECT id, document_id, page_uid, sha256 FROM pages ORDER BY id").fetchall()]
    imported_pages = 0
    translated_pages = 0
    total_blocks = 0
    translated_blocks = 0

    for p in pages:
        pid = p["id"]
        ocr_file = ocr_dir / f"page_{pid:04d}.json"
        if not ocr_file.exists():
            continue
        ocr_data, source = _read_source(ocr_file, p)
        provenance = {"ocr": source}
        blocks = ocr_data.get("blocks", [])
        model_name = ocr_data.get("model", ocr_dir.name)

        trans_map: dict[str, str] = {}
        trans_file = trans_dir / f"page_{pid:04d}.json"
        has_trans = trans_file.exists()
        if has_trans:
            trans_data, provenance["translation"] = _read_source(trans_file, p)
            trans_map = {str(k): str(v) for k, v in (trans_data.get("translations") or {}).items()}

            if trans_data.get("ocr_sha256", source["raw_sha256"]) != source["raw_sha256"]:
                raise ValueError(f"第 {pid} 頁譯文與 OCR 底稿版本不符")
        conn.execute("INSERT INTO page_runs VALUES(?,?,?)", (pid, run_id, json.dumps(provenance)))
        # Order is mutable. Match only unique, exact source regions on this page.
        existing = {}
        for row in conn.execute("SELECT * FROM blocks WHERE page_id=?", (pid,)):
            key = tuple(row[k] for k in ("block_type", "ymin", "xmin", "ymax", "xmax", "text_en"))
            if key in existing:
                raise ValueError(f"第 {pid} 頁既有區塊無法唯一辨識")
            existing[key] = row
        seen = set()
        page_trans_count = 0
        block_ids = set()
        for idx, b in enumerate(blocks, start=1):
            order = int(b.get("reading_order") or idx)
            bid_key = str(b.get("id", order))
            if bid_key in block_ids:
                raise ValueError(f"第 {pid} 頁底稿區塊編號重複")
            block_ids.add(bid_key)
            bbox = b.get("bbox") or b.get("box_2d") or [0, 0, 0, 0]
            ymin, xmin, ymax, xmax = (int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3]))
            btype = str(b.get("block_type") or "text")
            text_en = str(b.get("text") or "")
            text_zh = trans_map.get(bid_key, "")
            if text_zh:
                page_trans_count += 1
            key = (btype, ymin, xmin, ymax, xmax, text_en)
            if key in seen:
                raise ValueError(f"第 {pid} 頁底稿區塊重複")
            seen.add(key)
            old = existing.pop(key, None)
            if old is None:
                conn.execute("""
                    INSERT INTO blocks(page_id,reading_order,block_type,ymin,xmin,ymax,xmax,
                                       text_en,text_zh,run_id) VALUES(?,?,?,?,?,?,?,?,?,?)
                """, (pid, order, *key, text_zh, run_id))
            else:
                if old["text_zh"] and not text_zh:
                    raise ValueError(f"第 {pid} 頁缺少既有譯文的對應資料")
                preserved += int(old["text_zh_edited"] is not None)
                conn.execute("UPDATE blocks SET reading_order=?,text_zh=?,run_id=? WHERE id=?",
                             (order, text_zh, run_id, old["id"]))
        if trans_map.keys() - block_ids:
            raise ValueError(f"第 {pid} 頁譯文有未知區塊")
        if existing:
            raise ValueError(f"第 {pid} 頁區塊已變更，請人工核對後再匯入")

        t_status = "translate_done" if has_trans else "pending"
        conn.execute(
            """
            UPDATE pages
            SET ocr_status = 'ocr_done',
                translate_status = ?,
                model_name = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (t_status, model_name, pid),
        )
        imported_pages += 1
        if has_trans:
            translated_pages += 1
        total_blocks += len(blocks)
        translated_blocks += page_trans_count

    glossary_count = load_glossary_seed(conn, glossary_seed) if glossary_seed else 0
    fts_rows = rebuild_all_fts(conn)
    conn.execute("UPDATE runs SET finished_at=datetime('now'),page_count=? WHERE id=?",
                 (imported_pages, run_id))
    return {
        "imported_pages": imported_pages,
        "translated_pages": translated_pages,
        "total_blocks": total_blocks,
        "translated_blocks": translated_blocks,
        "preserved_edits": preserved,
        "glossary_added": glossary_count,
        "glossary_terms": conn.execute("SELECT count(*) FROM glossary").fetchone()[0],
        "fts_rows": fts_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="從既有 raw_runs/ 零成本重建 archive.sqlite 與 docs_md/")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--ocr-run", default="gemini_gemini_3_8_flash")
    parser.add_argument("--translate-run", default="translate_gemini_3_8_flash")
    parser.add_argument("--glossary-seed", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")
    parser.add_argument("--no-export-md", action="store_true")
    args = parser.parse_args()

    res = import_raw_runs(
        args.data_root,
        ocr_run_name=args.ocr_run,
        translate_run_name=args.translate_run,
        glossary_seed=args.glossary_seed,
        do_export_md=not args.no_export_md,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
