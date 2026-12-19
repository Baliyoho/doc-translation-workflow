#!/usr/bin/env python3
"""從既有的 raw_runs/ 原始 JSON 底稿零 API 費用回填 SQLite（blocks、glossary、blocks_fts）並匯出 docs_md/。"""
from __future__ import annotations

import argparse
import json
import pathlib
from typing import Any

from db import connect, rebuild_all_fts
from export_md import export_docs_md

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_glossary_seed(conn, seed_path: pathlib.Path) -> int:
    if not seed_path.exists():
        return 0
    items = json.loads(seed_path.read_text(encoding="utf-8"))
    count = 0
    for item in items:
        conn.execute(
            """
            INSERT INTO glossary (term_en, term_zh, category, notes)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(term_en) DO UPDATE SET
                term_zh = excluded.term_zh,
                category = excluded.category,
                notes = excluded.notes
            """,
            (
                item["term_en"].strip(),
                item["term_zh"].strip(),
                item.get("category", "").strip(),
                item.get("notes", "").strip(),
            ),
        )
        count += 1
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

    conn = connect(db_path)

    # 先保留既有人工修訂（依 (page_id, reading_order) 對應），避免重建覆蓋人工校對
    preserved_edits: dict[tuple[int, int], str] = {}
    for r in conn.execute(
        "SELECT page_id, reading_order, text_zh_edited FROM blocks WHERE text_zh_edited IS NOT NULL AND text_zh_edited != ''"
    ).fetchall():
        preserved_edits[(r["page_id"], r["reading_order"])] = r["text_zh_edited"]

    pages = [dict(r) for r in conn.execute("SELECT id, document_id FROM pages ORDER BY id").fetchall()]
    imported_pages = 0
    translated_pages = 0
    total_blocks = 0
    translated_blocks = 0

    for p in pages:
        pid = p["id"]
        ocr_file = ocr_dir / f"page_{pid:04d}.json"
        if not ocr_file.exists():
            continue
        ocr_data = json.loads(ocr_file.read_text(encoding="utf-8"))
        blocks = ocr_data.get("blocks", [])
        model_name = ocr_data.get("model", ocr_run_name)

        trans_map: dict[str, str] = {}
        trans_file = trans_dir / f"page_{pid:04d}.json"
        has_trans = trans_file.exists()
        if has_trans:
            trans_data = json.loads(trans_file.read_text(encoding="utf-8"))
            trans_map = {str(k): str(v) for k, v in (trans_data.get("translations") or {}).items()}

        conn.execute("DELETE FROM blocks WHERE page_id = ?", (pid,))
        rows_to_insert = []
        page_trans_count = 0
        for idx, b in enumerate(blocks, start=1):
            order = int(b.get("reading_order") or idx)
            bid_key = str(b.get("id") or order)
            bbox = b.get("bbox") or b.get("box_2d") or [0, 0, 0, 0]
            ymin, xmin, ymax, xmax = (int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3]))
            btype = str(b.get("block_type") or "text")
            text_en = str(b.get("text") or "")
            text_zh = trans_map.get(bid_key, trans_map.get(str(order), ""))
            if text_zh:
                page_trans_count += 1
            edited = preserved_edits.get((pid, order))
            rows_to_insert.append(
                (pid, order, btype, ymin, xmin, ymax, xmax, text_en, text_zh, edited, None)
            )

        conn.executemany(
            """
            INSERT INTO blocks (
                page_id, reading_order, block_type,
                ymin, xmin, ymax, xmax,
                text_en, text_zh, text_zh_edited, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )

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
        total_blocks += len(rows_to_insert)
        translated_blocks += page_trans_count

    glossary_count = load_glossary_seed(conn, glossary_seed) if glossary_seed else 0
    fts_rows = rebuild_all_fts(conn)
    conn.execute(
        """
        INSERT INTO runs (stage, model_name, prompt_version, finished_at, page_count, notes)
        VALUES ('import_raw_runs', ?, 'plan-b-pilot', datetime('now'), ?, ?)
        """,
        (ocr_run_name, imported_pages, f"ocr={ocr_run_name}, translate={translate_run_name}"),
    )
    conn.commit()
    conn.close()

    md_stats = export_docs_md(db_path, data_root / "docs_md") if do_export_md else {}
    return {
        "imported_pages": imported_pages,
        "translated_pages": translated_pages,
        "total_blocks": total_blocks,
        "translated_blocks": translated_blocks,
        "preserved_edits": len(preserved_edits),
        "glossary_terms": glossary_count,
        "fts_rows": fts_rows,
        "docs_md": md_stats,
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
