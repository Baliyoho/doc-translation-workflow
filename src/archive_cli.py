#!/usr/bin/env python3
"""歷史檔案檢索與彈性標籤管理 CLI（供終端使用者與 AI Agent 零相依直查 SQLite FTS5 並跳讀 docs_md/）。"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

# 確保可直接以 python3 src/archive_cli.py 執行
_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import (
    add_manual_tag,
    compute_folder_tag_tree,
    connect,
    merge_tags,
    remove_manual_tag,
    rename_tag,
    search_blocks,
    set_folder_tag_parent,
    strip_html_text,
)
from export_md import doc_filename, export_docs_md

REPO_ROOT = _SRC_DIR.parent
_DOC_REF_RE = re.compile(r"^[Dd]?0*(\d+)$")


def parse_doc_id(ref: str) -> int:
    m = _DOC_REF_RE.match(ref.strip())
    if not m:
        raise ValueError(f"無效的文件編號：{ref}（請輸入數字或 D0001 格式）")
    return int(m.group(1))


def _print_output(data: Any, as_json: bool, formatter) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        formatter(data)


def cmd_stats(args: argparse.Namespace) -> int:
    db_path = args.data_root / "db" / "archive.sqlite"
    conn = connect(db_path)
    docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    pages = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
    ocr_done = conn.execute("SELECT COUNT(*) FROM pages WHERE ocr_status = 'ocr_done'").fetchone()[0]
    trans_done = conn.execute("SELECT COUNT(*) FROM pages WHERE translate_status = 'translate_done'").fetchone()[0]
    blocks = conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]
    edited = conn.execute(
        "SELECT COUNT(*) FROM blocks WHERE text_zh_edited IS NOT NULL AND text_zh_edited != ''"
    ).fetchone()[0]
    curated_tags = conn.execute(
        """
        SELECT COUNT(DISTINCT dt.tag_id)
        FROM document_tags dt JOIN tags t ON t.id = dt.tag_id
        WHERE dt.removed = 0 AND t.kind = 'curated'
        """
    ).fetchone()[0]
    folder_tags = conn.execute(
        """
        SELECT COUNT(DISTINCT dt.tag_id)
        FROM document_tags dt JOIN tags t ON t.id = dt.tag_id
        WHERE dt.removed = 0 AND t.kind = 'folder'
        """
    ).fetchone()[0]
    glossary = conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0]
    conn.close()

    md_dir = args.data_root / "docs_md"
    data = {
        "data_root": str(args.data_root),
        "documents": docs,
        "pages": pages,
        "ocr_done_pages": ocr_done,
        "translate_done_pages": trans_done,
        "blocks": blocks,
        "edited_blocks": edited,
        "active_tags": curated_tags + folder_tags,
        "curated_tags": curated_tags,
        "folder_tags": folder_tags,
        "glossary_terms": glossary,
        "docs_md_exists": (md_dir / "INDEX.md").exists(),
        "docs_md_dir": str(md_dir),
    }

    def fmt(d: dict[str, Any]) -> None:
        print(f"資料目錄：{d['data_root']}")
        print(f"文件數　：{d['documents']} 份（{d['pages']} 頁；OCR 完成 {d['ocr_done_pages']}、翻譯完成 {d['translate_done_pages']}）")
        print(f"文字區塊：{d['blocks']} 塊（人工修訂 {d['edited_blocks']} 塊）")
        print(f"啟用標籤：正式歸類 {d['curated_tags']} 個、原資料夾 {d['folder_tags']} 個；專有名詞：{d['glossary_terms']} 筆")
        print(f"docs_md ：{'已匯出' if d['docs_md_exists'] else '尚未匯出'}（{d['docs_md_dir']}）")

    _print_output(data, args.json, fmt)
    return 0


def cmd_tags(args: argparse.Namespace) -> int:
    conn = connect(args.data_root / "db" / "archive.sqlite")
    folder_tree = compute_folder_tag_tree(conn)
    where = []
    params: list[Any] = []
    if args.kind != "all":
        where.append("t.kind = ?")
        params.append(args.kind)
    sql = f"""
        SELECT t.id, t.name, t.kind, t.parent_id,
               COUNT(CASE WHEN dt.removed = 0 THEN 1 END) AS doc_count
        FROM tags t
        LEFT JOIN document_tags dt ON dt.tag_id = t.id
        {('WHERE ' + ' AND '.join(where)) if where else ''}
        GROUP BY t.id
    """
    if not args.all:
        sql += " HAVING doc_count > 0"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()

    for r in rows:
        if r["kind"] == "folder" and r["id"] in folder_tree:
            info = folder_tree[r["id"]]
            r["level"] = info["level"]
            r["parent_name"] = info["parent_name"]
            r["path"] = info["path"]
        else:
            r["level"] = 0
            r["parent_name"] = None
            r["path"] = r["name"]

    rows.sort(
        key=lambda r: (
            0 if r["kind"] == "curated" else 1,
            r["path"] if r["kind"] == "folder" else "",
            -r["doc_count"],
            r["name"],
        )
    )

    def fmt(items: list[dict[str, Any]]) -> None:
        if not items:
            print("（無標籤）")
            return
        curated = [r for r in items if r["kind"] == "curated"]
        folder = [r for r in items if r["kind"] == "folder"]
        if curated:
            print("【正式標籤】")
            for r in curated:
                print(f"  [{r['doc_count']:>3} 份] #{r['id']} {r['name']}")
        if folder:
            if curated:
                print()
            print("【資料夾標籤（父子階層）】")
            for r in folder:
                indent = "  " * (r["level"] - 1)
                prefix = "└ " if r["level"] > 1 else ""
                print(f"  {indent}{prefix}L{r['level']} {r['name']}  (#{r['id']}, {r['doc_count']} 份)")

    _print_output(rows, args.json, fmt)
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    conn = connect(args.data_root / "db" / "archive.sqlite")
    where = []
    params: list[Any] = []
    if args.tag:
        if args.tag_kind != "all":
            where.append(
                """
                EXISTS (
                    SELECT 1 FROM document_tags dt
                    JOIN tags t ON t.id = dt.tag_id
                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ? AND t.kind = ?
                )
                """
            )
            params.extend([args.tag, args.tag_kind])
        else:
            where.append(
                """
                EXISTS (
                    SELECT 1 FROM document_tags dt
                    JOIN tags t ON t.id = dt.tag_id
                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ?
                )
                """
            )
            params.append(args.tag)
    if args.collection:
        where.append("d.collection = ?")
        params.append(args.collection)

    sql = f"""
        SELECT d.id, d.title, d.collection, d.source_rel_path, d.page_count
        FROM documents d
        {('WHERE ' + ' AND '.join(where)) if where else ''}
        ORDER BY d.id ASC
        LIMIT ?
    """
    params.append(args.limit)
    docs = [dict(r) for r in conn.execute(sql, params).fetchall()]

    folder_tree = compute_folder_tag_tree(conn)
    for d in docs:
        trows = conn.execute(
            """
            SELECT t.id, t.name, t.kind, t.parent_id, dt.source, dt.level
            FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE dt.document_id = ? AND dt.removed = 0
            ORDER BY CASE t.kind WHEN 'curated' THEN 0 ELSE 1 END, dt.level ASC, t.name ASC
            """,
            (d["id"],),
        ).fetchall()
        fname = doc_filename(d["id"], d["title"])
        d["doc_code"] = f"D{d['id']:04d}"
        d["curated_tags"] = [r["name"] for r in trows if r["kind"] == "curated"]
        d["folder_tags"] = [
            {
                "id": r["id"],
                "name": r["name"],
                "parent_id": r["parent_id"],
                "level": folder_tree[r["id"]]["level"] if r["id"] in folder_tree else r["level"],
                "path": folder_tree[r["id"]]["path"] if r["id"] in folder_tree else r["name"],
            }
            for r in trows
            if r["kind"] == "folder"
        ]
        d["tags"] = d["curated_tags"] + [r["name"] for r in trows if r["kind"] == "folder"]
        d["en_md"] = f"docs_md/en/{fname}"
        d["zh_md"] = f"docs_md/zh/{fname}"
    conn.close()

    def fmt(items: list[dict[str, Any]]) -> None:
        if not items:
            print("（查無符合條件的文件）")
            return
        for d in items:
            c_s = " / ".join(d["curated_tags"]) if d["curated_tags"] else "（無）"
            f_s = " > ".join(f"L{t['level']}:{t['name']}" for t in d["folder_tags"]) if d["folder_tags"] else "（無）"
            print(f"{d['doc_code']}  ({d['page_count']}頁)  {d['title']}")
            print(f"       正式標籤　：{c_s}")
            print(f"       資料夾標籤：{f_s}")
            print(f"       檔案　　　：{d['zh_md']}  |  {d['en_md']}")

    _print_output(docs, args.json, fmt)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    conn = connect(args.data_root / "db" / "archive.sqlite")
    doc_id = parse_doc_id(args.doc) if args.doc else None
    hits = search_blocks(
        conn,
        args.query,
        tag=args.tag,
        tag_kind=None if args.tag_kind == "all" else args.tag_kind,
        doc_id=doc_id,
        lang=args.lang,
        limit=args.limit,
    )
    conn.close()

    for h in hits:
        fname = doc_filename(h["document_id"], h["doc_title"])
        h["doc_code"] = f"D{h['document_id']:04d}"
        h["anchor"] = f"#p{h['page_id']:04d}"
        h["zh_md"] = f"docs_md/zh/{fname}"
        h["en_md"] = f"docs_md/en/{fname}"

    def fmt(items: list[dict[str, Any]]) -> None:
        if not items:
            print(f"查無符合「{args.query}」的內容。")
            return
        print(f"共找到 {len(items)} 筆命中（查詢：{args.query}）：\n")
        for i, h in enumerate(items, 1):
            zh_sn = h["text_zh"].replace("\n", " ")[:120]
            en_sn = h["text_en"].replace("\n", " ")[:120]
            print(f"[{i}] {h['doc_code']} {h['doc_title']} · Page {h['page_index']} ({h['anchor']}, block #{h['reading_order']})")
            print(f"    路徑：{h['zh_md']}{h['anchor']}")
            if zh_sn:
                print(f"    中文：{zh_sn}")
            if en_sn:
                print(f"    英文：{en_sn}")

    _print_output(hits, args.json, fmt)
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    did = parse_doc_id(args.doc_ref)
    conn = connect(args.data_root / "db" / "archive.sqlite")
    doc = conn.execute(
        "SELECT id, document_uid, (SELECT archive_uid FROM archive) AS archive_uid, title, collection, source_rel_path, page_count FROM documents WHERE id = ?",
        (did,),
    ).fetchone()
    if doc is None:
        conn.close()
        print(f"找不到文件 D{did:04d}", file=sys.stderr)
        return 1

    tags = [
        dict(r)
        for r in conn.execute(
            """
            SELECT t.name, t.kind, dt.source
            FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE dt.document_id = ? AND dt.removed = 0
            ORDER BY CASE t.kind WHEN 'curated' THEN 0 ELSE 1 END, t.name
            """,
            (did,),
        ).fetchall()
    ]

    page_sql = "SELECT id, page_uid, page_index, media_rel_path, cache_rel_path, rotation FROM pages WHERE document_id = ?"
    page_params: list[Any] = [did]
    if args.page is not None:
        page_sql += " AND page_index = ?"
        page_params.append(args.page)
    page_sql += " ORDER BY page_index ASC"
    pages = [dict(r) for r in conn.execute(page_sql, page_params).fetchall()]

    for p in pages:
        p["blocks"] = [
            {
                "id": b["id"],
                "block_uid": b["block_uid"],
                "reading_order": b["reading_order"],
                "block_type": b["block_type"],
                "text_en": strip_html_text(b["text_en"]),
                "text_zh": strip_html_text(b["text_zh_edited"] or b["text_zh"]),
                "is_edited": bool(b["text_zh_edited"]),
            }
            for b in conn.execute(
                """
                SELECT id, block_uid, reading_order, block_type, text_en, text_zh, text_zh_edited
                FROM blocks
                WHERE page_id = ?
                ORDER BY reading_order ASC, id ASC
                """,
                (p["id"],),
            ).fetchall()
        ]
    conn.close()

    result = {
        "doc_code": f"D{doc['id']:04d}",
        "id": doc["id"],
        "document_uid": doc["document_uid"],
        "archive_uid": doc["archive_uid"],
        "title": doc["title"],
        "collection": doc["collection"],
        "source_rel_path": doc["source_rel_path"],
        "page_count": doc["page_count"],
        "tags": tags,
        "pages": pages,
    }

    def fmt(d: dict[str, Any]) -> None:
        print(f"# {d['doc_code']} {d['title']} ({d['page_count']} 頁)")
        tag_str = ", ".join(f"{t['name']}({t['kind']}/{t['source']})" for t in d["tags"]) or "無"
        print(f"標籤：{tag_str}")
        print(f"原路徑：{d['source_rel_path']}\n")
        for p in d["pages"]:
            fname = pathlib.PurePosixPath(p["media_rel_path"]).name
            print(f"## Page {p['page_index']} ({fname}) {{#p{p['id']:04d}}}")
            for b in p["blocks"]:
                if b["block_type"] == "image":
                    continue
                if args.lang == "zh":
                    if b["text_zh"]:
                        print(b["text_zh"])
                        print()
                elif args.lang == "en":
                    if b["text_en"]:
                        print(b["text_en"])
                        print()
                else:
                    print(f"[#{b['reading_order']} {b['block_type']}]")
                    if b["text_zh"]:
                        print(f"  ZH: {b['text_zh']}")
                    if b["text_en"]:
                        print(f"  EN: {b['text_en']}")
                    print()

    _print_output(result, args.json, fmt)
    return 0


def cmd_tag(args: argparse.Namespace) -> int:
    db_path = args.data_root / "db" / "archive.sqlite"
    conn = connect(db_path)

    if args.tag_cmd == "list":
        did = parse_doc_id(args.doc_ref)
        folder_tree = compute_folder_tag_tree(conn)
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.id, t.name, t.kind, t.parent_id, dt.source, dt.level, dt.removed, dt.updated_at
                FROM document_tags dt
                JOIN tags t ON t.id = dt.tag_id
                WHERE dt.document_id = ?
                ORDER BY CASE t.kind WHEN 'curated' THEN 0 ELSE 1 END, dt.removed ASC, dt.level ASC, t.name ASC
                """,
                (did,),
            ).fetchall()
        ]
        conn.close()
        for r in rows:
            if r["kind"] == "folder" and r["id"] in folder_tree:
                r["level"] = folder_tree[r["id"]]["level"]
                r["parent_name"] = folder_tree[r["id"]]["parent_name"]
                r["path"] = folder_tree[r["id"]]["path"]
            else:
                r["parent_name"] = None
                r["path"] = r["name"]

        def fmt_list(items: list[dict[str, Any]]) -> None:
            print(f"D{did:04d} 標籤狀態：")
            for r in items:
                status = "已移除" if r["removed"] else "啟用"
                if r["kind"] == "curated":
                    print(f"  - [正式] #{r['id']} {r['name']}  ({r['source']} / {status})")
                else:
                    p_txt = f" ← {r['parent_name']}" if r["parent_name"] else "（頂層）"
                    print(f"  - [資料夾 L{r['level']}] #{r['id']} {r['name']}{p_txt}  ({r['source']} / {status})")

        _print_output(rows, args.json, fmt_list)
        return 0

    sync_doc_ids: list[int] | None = None
    if args.tag_cmd == "add":
        did = parse_doc_id(args.doc_ref)
        res = add_manual_tag(conn, did, args.tag_name, kind=args.kind, parent_id=args.parent_id)
        sync_doc_ids = [did]
    elif args.tag_cmd == "set-parent":
        new_pid = None if str(args.parent_id).lower() in ("none", "root", "0", "") else int(args.parent_id)
        res = set_folder_tag_parent(conn, args.tag_id, new_pid)
        sync_doc_ids = None
    elif args.tag_cmd == "remove":
        did = parse_doc_id(args.doc_ref)
        ok = remove_manual_tag(conn, did, args.tag_name, kind=args.kind)
        res = {"document_id": did, "tag": args.tag_name, "kind": args.kind, "removed": ok}
        sync_doc_ids = [did]
    elif args.tag_cmd == "rename":
        res = rename_tag(conn, args.old_name, args.new_name, kind=args.kind)
    elif args.tag_cmd == "merge":
        res = merge_tags(conn, args.src_name, args.dst_name, kind=args.kind)
    else:
        conn.close()
        return 2

    conn.commit()
    conn.close()

    if not args.no_sync_md and (args.data_root / "docs_md").exists():
        res["docs_md_sync"] = export_docs_md(db_path, args.data_root / "docs_md", doc_ids=sync_doc_ids)

    _print_output(res, args.json, lambda d: print(json.dumps(d, ensure_ascii=False, indent=2)))
    return 0


def cmd_glossary(args: argparse.Namespace) -> int:
    conn = connect(args.data_root / "db" / "archive.sqlite")
    if args.query:
        pat = f"%{args.query.strip()}%"
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT term_en, term_zh, category, notes
                FROM glossary
                WHERE term_en LIKE ? OR term_zh LIKE ? OR notes LIKE ?
                ORDER BY category, term_en COLLATE NOCASE
                """,
                (pat, pat, pat),
            ).fetchall()
        ]
    else:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT term_en, term_zh, category, notes FROM glossary ORDER BY category, term_en COLLATE NOCASE"
            ).fetchall()
        ]
    conn.close()

    def fmt(items: list[dict[str, Any]]) -> None:
        for g in items:
            print(f"  {g['term_en']:<28} → {g['term_zh']}  [{g['category']}]")

    _print_output(rows, args.json, fmt)
    return 0


def cmd_export_md(args: argparse.Namespace) -> int:
    db_path = args.data_root / "db" / "archive.sqlite"
    out_dir = args.data_root / "docs_md"
    res = export_docs_md(db_path, out_dir)
    res["out_dir"] = str(out_dir)
    _print_output(res, args.json, lambda d: print(f"已同步 docs_md：{d}"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    root_common = argparse.ArgumentParser(add_help=False)
    root_common.add_argument(
        "--data-root",
        type=pathlib.Path,
        default=REPO_ROOT / "pilot_data",
        help="DATA_ROOT 資料包目錄（預設 pilot_data）",
    )
    root_common.add_argument("--json", action="store_true", help="輸出 JSON 格式（供 Agent 程式解析）")

    # 子命令繼承時設 default=SUPPRESS，避免覆寫放在子命令前的全域參數
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--data-root",
        type=pathlib.Path,
        default=argparse.SUPPRESS,
        help="DATA_ROOT 資料包目錄（預設 pilot_data）",
    )
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="輸出 JSON 格式（供 Agent 程式解析）")

    parser = argparse.ArgumentParser(
        description="歷史檔案檢索與彈性標籤管理 CLI",
        parents=[root_common],
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stats = sub.add_parser("stats", parents=[common], help="顯示資料庫與 docs_md 總覽統計")
    p_stats.set_defaults(func=cmd_stats)

    p_tags = sub.add_parser("tags", parents=[common], help="列出所有標籤與文件數（分正式歸類與原資料夾兩類）")
    p_tags.add_argument("--kind", choices=["all", "curated", "folder"], default="all")
    p_tags.add_argument("--all", action="store_true", help="包含目前 0 份文件的空標籤")
    p_tags.set_defaults(func=cmd_tags)

    p_docs = sub.add_parser("docs", parents=[common], help="列出文件清單（支援標籤篩選）")
    p_docs.add_argument("--tag", default=None)
    p_docs.add_argument("--tag-kind", choices=["all", "curated", "folder"], default="all")
    p_docs.add_argument("--collection", default=None)
    p_docs.add_argument("--limit", type=int, default=100)
    p_docs.set_defaults(func=cmd_docs)

    p_search = sub.add_parser("search", parents=[common], help="SQLite FTS5 中英文全文檢索")
    p_search.add_argument("query", help="檢索關鍵字（中文或英文）")
    p_search.add_argument("--tag", default=None)
    p_search.add_argument("--tag-kind", choices=["all", "curated", "folder"], default="all")
    p_search.add_argument("--doc", default=None, help="限定文件編號（如 1 或 D0001）")
    p_search.add_argument("--lang", choices=["all", "zh", "en"], default="all")
    p_search.add_argument("--limit", type=int, default=30)
    p_search.set_defaults(func=cmd_search)

    p_show = sub.add_parser("show", parents=[common], help="檢視單份文件或單頁內容")
    p_show.add_argument("doc_ref", help="文件編號（如 1 或 D0001）")
    p_show.add_argument("--page", type=int, default=None, help="指定頁碼（1 起算）")
    p_show.add_argument("--lang", choices=["zh", "en", "both"], default="zh")
    p_show.set_defaults(func=cmd_show)

    p_tag = sub.add_parser("tag", parents=[common], help="管理文件標籤（預設操作正式歸類標籤 curated）")
    tag_sub = p_tag.add_subparsers(dest="tag_cmd", required=True)

    pt_list = tag_sub.add_parser("list", parents=[common], help="檢視文件標籤與類別")
    pt_list.add_argument("doc_ref")
    pt_list.set_defaults(func=cmd_tag)

    pt_add = tag_sub.add_parser("add", parents=[common], help="新增文件標籤（預設正式標籤 curated）")
    pt_add.add_argument("doc_ref")
    pt_add.add_argument("tag_name")
    pt_add.add_argument("--kind", choices=["curated", "folder"], default="curated")
    pt_add.add_argument("--parent-id", type=int, default=None, help="上層資料夾標籤 ID（僅 kind=folder 適用；省略為頂層 L1）")
    pt_add.add_argument("--no-sync-md", action="store_true")
    pt_add.set_defaults(func=cmd_tag)

    pt_par = tag_sub.add_parser("set-parent", parents=[common], help="調整資料夾標籤的上層父節點（傳 root 表示升為 L1）")
    pt_par.add_argument("tag_id", type=int)
    pt_par.add_argument("parent_id", help="新的上層資料夾標籤 ID，或輸入 root 升為頂層 L1")
    pt_par.add_argument("--no-sync-md", action="store_true")
    pt_par.set_defaults(func=cmd_tag)

    pt_rm = tag_sub.add_parser("remove", parents=[common], help="移除文件標籤（防重掃還原）")
    pt_rm.add_argument("doc_ref")
    pt_rm.add_argument("tag_name")
    pt_rm.add_argument("--kind", choices=["curated", "folder"], default=None)
    pt_rm.add_argument("--no-sync-md", action="store_true")
    pt_rm.set_defaults(func=cmd_tag)

    pt_ren = tag_sub.add_parser("rename", parents=[common], help="同類別內全域改名標籤（預設正式歸類）")
    pt_ren.add_argument("old_name")
    pt_ren.add_argument("new_name")
    pt_ren.add_argument("--kind", choices=["curated", "folder"], default="curated")
    pt_ren.add_argument("--no-sync-md", action="store_true")
    pt_ren.set_defaults(func=cmd_tag)

    pt_mrg = tag_sub.add_parser("merge", parents=[common], help="同類別內合併兩個標籤（預設正式歸類）")
    pt_mrg.add_argument("src_name")
    pt_mrg.add_argument("dst_name")
    pt_mrg.add_argument("--kind", choices=["curated", "folder"], default="curated")
    pt_mrg.add_argument("--no-sync-md", action="store_true")
    pt_mrg.set_defaults(func=cmd_tag)

    p_gloss = sub.add_parser("glossary", parents=[common], help="查詢歷史專有名詞表")
    p_gloss.add_argument("query", nargs="?", default=None)
    p_gloss.set_defaults(func=cmd_glossary)

    p_exp = sub.add_parser("export-md", parents=[common], help="由 SQLite 重建 docs_md/")
    p_exp.set_defaults(func=cmd_export_md)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
