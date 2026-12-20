#!/usr/bin/env python3
"""由 SQLite 零成本匯出 Agent 友善純文字衍生層（DATA_ROOT/docs_md/）。

輸出結構（對應 docs/workflow-design.md）：
  <DATA_ROOT>/docs_md/
  ├── INDEX.md      # 全部文件總目錄（doc_id、標題、tags、頁數、原路徑、檔名）
  ├── glossary.md   # 現行歷史專有名詞對照表
  ├── en/           # 每份邏輯文件純英文 OCR Markdown（D0001-<slug>.md）
  └── zh/           # 每份邏輯文件純繁中譯文 Markdown（優先採人工修訂版）
"""
from __future__ import annotations

import argparse
import html
import pathlib
import re
import sqlite3
from html.parser import HTMLParser
from typing import Any

from db import compute_folder_tag_tree, compute_nara_tag_tree, connect

_SLUG_BAD_RE = re.compile(r"[^\w\u4e00-\u9fff\u3400-\u4dbf-]+", re.UNICODE)
_MULTI_DASH_RE = re.compile(r"-{2,}")


def doc_filename(doc_id: int, title: str) -> str:
    """產出不綁定標籤的穩定檔名：D0001-<slug>.md。"""
    slug = _SLUG_BAD_RE.sub("-", title.strip())
    slug = _MULTI_DASH_RE.sub("-", slug).strip("-_")
    if len(slug) > 48:
        slug = slug[:48].rstrip("-_")
    if not slug:
        slug = "document"
    return f"D{doc_id:04d}-{slug}.md"


def _yaml_escape(val: str) -> str:
    """產出安全單行 YAML 雙引號字串。"""
    s = val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{s}"'


class _HTMLTableParser(HTMLParser):
    """將 OCR／翻譯產出的緊湊 HTML <table> 轉為二維儲存格陣列（支援 colspan/rowspan）。"""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._in_cell = False
        self._cell_buf: list[str] = []
        self._cur_row: list[tuple[str, int, int]] = []
        self._cur_colspan = 1
        self._cur_rowspan = 1
        self._raw_rows: list[list[tuple[str, int, int]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._cur_row = []
        elif t in ("td", "th"):
            self._in_cell = True
            self._cell_buf = []
            amap = {k.lower(): (v or "") for k, v in attrs}
            try:
                self._cur_colspan = max(1, int(amap.get("colspan", "1") or "1"))
            except ValueError:
                self._cur_colspan = 1
            try:
                self._cur_rowspan = max(1, int(amap.get("rowspan", "1") or "1"))
            except ValueError:
                self._cur_rowspan = 1
        elif t == "br" and self._in_cell:
            self._cell_buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell:
            txt = " ".join(html.unescape("".join(self._cell_buf)).split())
            self._cur_row.append((txt, self._cur_colspan, self._cur_rowspan))
            self._in_cell = False
            self._cell_buf = []
        elif t == "tr" and self._cur_row:
            self._raw_rows.append(self._cur_row)
            self._cur_row = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_buf.append(data)

    def to_grid(self) -> list[list[str]]:
        if not self._raw_rows:
            return []
        grid: list[list[str]] = []
        spans: dict[tuple[int, int], str] = {}
        for r_idx, raw_row in enumerate(self._raw_rows):
            row: list[str] = []
            c_idx = 0
            for text, colspan, rowspan in raw_row:
                while (r_idx, c_idx) in spans:
                    row.append(spans.pop((r_idx, c_idx)))
                    c_idx += 1
                row.append(text)
                for dc in range(1, colspan):
                    row.append("")
                for dr in range(1, rowspan):
                    for dc in range(colspan):
                        spans[(r_idx + dr, c_idx + dc)] = ""
                c_idx += colspan
            while (r_idx, c_idx) in spans:
                row.append(spans.pop((r_idx, c_idx)))
                c_idx += 1
            grid.append(row)
        max_cols = max((len(r) for r in grid), default=0)
        for r in grid:
            while len(r) < max_cols:
                r.append("")
        return grid


def html_table_to_markdown(text: str) -> str:
    """若文字內含 <table>，轉為標準 GFM Markdown 表格；否則原樣回傳。"""
    if "<table" not in text.lower():
        return text.strip()
    parser = _HTMLTableParser()
    parser.feed(text)
    grid = parser.to_grid()
    if not grid or not grid[0]:
        return re.sub(r"<[^>]+>", " ", text).strip()

    def esc_cell(c: str) -> str:
        return c.replace("|", "\\|").replace("\n", " ").strip()

    header = "| " + " | ".join(esc_cell(c) for c in grid[0]) + " |"
    sep = "| " + " | ".join("---" for _ in grid[0]) + " |"
    body = ["| " + " | ".join(esc_cell(c) for c in r) + " |" for r in grid[1:]]
    return "\n".join([header, sep, *body])


def _format_block(block_type: str, text: str) -> str:
    raw = text.strip()
    if not raw:
        return ""
    if "<table" in raw.lower():
        return html_table_to_markdown(raw)
    if block_type == "doc_title":
        return f"### {raw}"
    if block_type in ("paragraph_title", "heading"):
        return f"#### {raw}"
    if block_type in ("seal", "stamp"):
        return f"> **[戳記／機密標記]** {raw.replace(chr(10), ' / ')}"
    if block_type == "margin_note":
        return f"> *[邊註]* {raw.replace(chr(10), ' / ')}"
    if block_type in ("header", "footer", "footnote"):
        return f"> *{raw.replace(chr(10), ' / ')}*"
    return raw


def _render_doc_markdown(
    doc: dict[str, Any],
    curated_tags: list[str],
    folder_tags: list[str],
    nara_tags: list[str],
    pages: list[dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    lang: str,
) -> str:
    code = f"D{doc['id']:04d}"
    lines = [
        "---",
        f"doc_id: {code}",
        f"archive_uid: {doc['archive_uid']}",
        f"document_uid: {doc['document_uid']}",
        f"db_id: {doc['id']}",
        f"title: {_yaml_escape(doc['title'])}",
        f"collection: {_yaml_escape(doc['collection'])}",
        f"source_rel_path: {_yaml_escape(doc['source_rel_path'])}",
        f"page_count: {doc['page_count']}",
        f"lang: {lang}",
    ]
    if curated_tags:
        lines.append("tags:")
        for t in curated_tags:
            lines.append(f"  - {_yaml_escape(t)}")
    else:
        lines.append("tags: []")
    if folder_tags:
        lines.append("folder_tags:")
        for t in folder_tags:
            lines.append(f"  - {_yaml_escape(t)}")
    else:
        lines.append("folder_tags: []")
    if nara_tags:
        lines.append("nara_tags:")
        for t in nara_tags:
            lines.append(f"  - {_yaml_escape(t)}")
    else:
        lines.append("nara_tags: []")
    lines.append("---")
    lines.append("")
    lines.append(f"# {code} {doc['title']}")
    lines.append("")

    for p in pages:
        fname = pathlib.PurePosixPath(p["media_rel_path"]).name
        lines.append(f"## Page {p['page_index']} ({fname}) {{#p{p['id']:04d}}}")
        lines.append("")
        p_blocks = blocks_by_page.get(p["id"], [])
        rendered_any = False
        for b in p_blocks:
            if b["block_type"] == "image":
                continue
            txt = b["text_en"] if lang == "en" else (b["text_zh_edited"] or b["text_zh"])
            formatted = _format_block(b["block_type"], txt or "")
            if formatted:
                lines.append(formatted)
                lines.append("")
                rendered_any = True
        if not rendered_any:
            lines.append("*(本頁無文字內容)*")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_docs_md(db_path: pathlib.Path, out_dir: pathlib.Path, *, doc_ids: list[int] | None = None) -> dict[str, int]:
    """由 SQLite 重建 docs_md/（可指定 doc_ids 局部更新，同時刷新 INDEX.md 與 glossary.md）。"""
    conn = connect(db_path)
    en_dir = out_dir / "en"
    zh_dir = out_dir / "zh"
    en_dir.mkdir(parents=True, exist_ok=True)
    zh_dir.mkdir(parents=True, exist_ok=True)

    docs = [
        dict(r)
        for r in conn.execute(
            "SELECT id, document_uid, (SELECT archive_uid FROM archive) AS archive_uid, title, collection, source_rel_path, group_key, page_count FROM documents ORDER BY id"
        ).fetchall()
    ]

    folder_tree = compute_folder_tag_tree(conn)
    nara_tree = compute_nara_tag_tree(conn)
    curated_map: dict[int, list[str]] = {d["id"]: [] for d in docs}
    folder_map: dict[int, list[str]] = {d["id"]: [] for d in docs}
    nara_map: dict[int, list[str]] = {d["id"]: [] for d in docs}
    for r in conn.execute(
        """
        SELECT dt.document_id, t.id AS tag_id, t.name, t.kind, dt.level
        FROM document_tags dt
        JOIN tags t ON t.id = dt.tag_id
        WHERE dt.removed = 0
        ORDER BY dt.document_id, t.kind, dt.level ASC, t.name ASC
        """
    ).fetchall():
        if r["document_id"] in curated_map:
            if r["kind"] == "curated":
                curated_map[r["document_id"]].append(r["name"])
            elif r["kind"] == "folder":
                info = folder_tree.get(int(r["tag_id"]))
                folder_map[r["document_id"]].append(info["path"] if info else r["name"])
            elif r["kind"] == "nara":
                info = nara_tree.get(int(r["tag_id"]))
                nara_map[r["document_id"]].append(info["path"] if info else r["name"])

    target_set = set(doc_ids) if doc_ids is not None else {d["id"] for d in docs}
    written_docs = 0
    valid_filenames: set[str] = set()

    index_lines = [
        "# 文件總目錄（INDEX）",
        "",
        "本目錄由 `db/archive.sqlite` 自動衍生，供檢索與 AI Agent 快速導覽；標籤區分「正式歸類標籤」與「原資料夾標籤」，調整後可秒速重建且檔名不綁定標籤。",
        "",
        "| Doc ID | 標題 | 頁數 | 正式歸類標籤 | 原資料夾標籤 | 原路徑 | 英文檔 | 繁中檔 |",
        "|---|---|---:|---|---|---|---|---|",
    ]

    for doc in docs:
        did = doc["id"]
        fname = doc_filename(did, doc["title"])
        valid_filenames.add(fname)
        c_tags = curated_map.get(did, [])
        f_tags = folder_map.get(did, [])
        n_tags = nara_map.get(did, [])
        c_str = ", ".join(t.replace("|", "\\|") for t in c_tags) if c_tags else "—"
        f_str = ", ".join(t.replace("|", "\\|") for t in f_tags) if f_tags else "—"
        title_esc = doc["title"].replace("|", "\\|")
        path_esc = doc["source_rel_path"].replace("|", "\\|")
        index_lines.append(
            f"| `D{did:04d}` | {title_esc} | {doc['page_count']} | {c_str} | {f_str} | `{path_esc}` | [en/{fname}](en/{fname}) | [zh/{fname}](zh/{fname}) |"
        )

        if did not in target_set:
            continue

        pages = [
            dict(r)
            for r in conn.execute(
                "SELECT id, page_index, media_rel_path FROM pages WHERE document_id = ? ORDER BY page_index",
                (did,),
            ).fetchall()
        ]
        blocks_by_page: dict[int, list[dict[str, Any]]] = {}
        if pages:
            placeholders = ",".join("?" for _ in pages)
            for b in conn.execute(
                f"""
                SELECT page_id, reading_order, block_type, text_en, text_zh, text_zh_edited
                FROM blocks
                WHERE page_id IN ({placeholders})
                ORDER BY page_id, reading_order, id
                """,
                [p["id"] for p in pages],
            ).fetchall():
                blocks_by_page.setdefault(b["page_id"], []).append(dict(b))

        (en_dir / fname).write_text(_render_doc_markdown(doc, c_tags, f_tags, n_tags, pages, blocks_by_page, "en"), encoding="utf-8")
        (zh_dir / fname).write_text(_render_doc_markdown(doc, c_tags, f_tags, n_tags, pages, blocks_by_page, "zh"), encoding="utf-8")
        written_docs += 1

    # 全量重建時清理已失效的舊檔名
    if doc_ids is None:
        for folder in (en_dir, zh_dir):
            for existing in folder.glob("*.md"):
                if existing.name not in valid_filenames:
                    existing.unlink()

    (out_dir / "INDEX.md").write_text("\n".join(index_lines) + "\n", encoding="utf-8")

    # 匯出 glossary.md
    gloss_rows = conn.execute(
        "SELECT term_en, term_zh, category, notes FROM glossary ORDER BY category, term_en COLLATE NOCASE"
    ).fetchall()
    gloss_lines = [
        "# 歷史專有名詞對照表（Glossary）",
        "",
        "| 英文原文 | 標準繁中譯名 | 分類 | 備註 |",
        "|---|---|---|---|",
    ]
    for g in gloss_rows:
        gloss_lines.append(
            f"| `{g['term_en'].replace('|', '\\|')}` | {g['term_zh'].replace('|', '\\|')} | {g['category']} | {g['notes'].replace('|', '\\|')} |"
        )
    if not gloss_rows:
        gloss_lines.append("| *(尚無詞條)* | — | — | — |")
    (out_dir / "glossary.md").write_text("\n".join(gloss_lines) + "\n", encoding="utf-8")

    conn.close()
    return {
        "total_documents": len(docs),
        "written_documents": written_docs,
        "glossary_terms": len(gloss_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="從 archive.sqlite 零成本匯出 docs_md/")
    parser.add_argument("--data-root", type=pathlib.Path, default=pathlib.Path("pilot_data"))
    parser.add_argument("--db", type=pathlib.Path, default=None)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    args = parser.parse_args()

    db_path = args.db or (args.data_root / "db" / "archive.sqlite")
    out_dir = args.out or (args.data_root / "docs_md")
    res = export_docs_md(db_path, out_dir)
    print(f"已匯出 docs_md 至 {out_dir}：{res}")


if __name__ == "__main__":
    main()
