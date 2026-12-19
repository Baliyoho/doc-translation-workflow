#!/usr/bin/env python3
"""SQLite + FTS5 資料庫模組（對應 docs/workflow-design.md）。"""
from __future__ import annotations

import html
import pathlib
import re
import sqlite3
from typing import Any

VALID_TAG_KINDS = ("curated", "folder")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS documents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,
    collection      TEXT NOT NULL,
    source_rel_path TEXT NOT NULL,
    group_key       TEXT NOT NULL DEFAULT '',
    page_count      INTEGER NOT NULL DEFAULT 0,
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(collection, source_rel_path, group_key)
);

CREATE TABLE IF NOT EXISTS tags (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'curated' CHECK (kind IN ('curated', 'folder')),
    UNIQUE(name, kind)
);

CREATE TABLE IF NOT EXISTS document_tags (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source      TEXT NOT NULL DEFAULT 'folder',
    removed     INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (document_id, tag_id)
);

CREATE TABLE IF NOT EXISTS pages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id      INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_index       INTEGER NOT NULL,
    media_rel_path   TEXT NOT NULL UNIQUE,
    cache_rel_path   TEXT NOT NULL DEFAULT '',
    sha256           TEXT NOT NULL,
    width            INTEGER NOT NULL DEFAULT 0,
    height           INTEGER NOT NULL DEFAULT 0,
    rotation         INTEGER NOT NULL DEFAULT 0,
    duplicate_flag   INTEGER NOT NULL DEFAULT 0,
    ocr_status       TEXT NOT NULL DEFAULT 'pending',
    translate_status TEXT NOT NULL DEFAULT 'pending',
    model_name       TEXT NOT NULL DEFAULT '',
    prompt_version   TEXT NOT NULL DEFAULT '',
    avg_confidence   REAL,
    error_message    TEXT NOT NULL DEFAULT '',
    updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_pages_doc ON pages(document_id, page_index);
CREATE INDEX IF NOT EXISTS idx_pages_status ON pages(ocr_status, translate_status);

CREATE TABLE IF NOT EXISTS blocks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id         INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    reading_order   INTEGER NOT NULL,
    block_type      TEXT NOT NULL DEFAULT 'paragraph',
    ymin            INTEGER NOT NULL,
    xmin            INTEGER NOT NULL,
    ymax            INTEGER NOT NULL,
    xmax            INTEGER NOT NULL,
    text_en         TEXT NOT NULL DEFAULT '',
    text_zh         TEXT NOT NULL DEFAULT '',
    text_zh_edited  TEXT,
    confidence      REAL
);

CREATE INDEX IF NOT EXISTS idx_blocks_page ON blocks(page_id, reading_order);

-- FTS5 全文索引：英文保留原始詞彙，中文於寫入時補 bigram 欄位以支援 2 字詞毫秒檢索
CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
    block_id UNINDEXED,
    page_id UNINDEXED,
    document_id UNINDEXED,
    text_en,
    text_zh_tokens,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS glossary (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    term_en  TEXT NOT NULL UNIQUE,
    term_zh  TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    notes    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    stage          TEXT NOT NULL,
    model_name     TEXT NOT NULL,
    prompt_version TEXT NOT NULL DEFAULT '',
    started_at     TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at    TEXT,
    page_count     INTEGER NOT NULL DEFAULT 0,
    notes          TEXT NOT NULL DEFAULT ''
);
"""

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WORD_SPLIT_RE = re.compile(r"[^\w\u4e00-\u9fff\u3400-\u4dbf]+", re.UNICODE)


def _validate_kind(kind: str) -> str:
    k = kind.strip().lower()
    if k not in VALID_TAG_KINDS:
        raise ValueError(f"無效的標籤類別：{kind}（僅支援 curated／folder）")
    return k


def strip_html_text(text: str | None) -> str:
    """移除表格 HTML 標籤，保留可讀文字以供 FTS5 索引與摘要顯示。"""
    if not text:
        return ""
    if "<" not in text:
        return text
    s = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    s = re.sub(r"</t[dh]>", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = _HTML_TAG_RE.sub("", s)
    return html.unescape(s).strip()


def cjk_bigram_tokenize(text: str) -> str:
    """將中文轉為空白分隔的單字＋二字元（bigram），同時保留英文單詞，供 FTS5 精準檢索。"""
    plain = strip_html_text(text)
    if not plain:
        return ""
    tokens: list[str] = []
    for part in re.split(r"([\u4e00-\u9fff\u3400-\u4dbf]+)", plain):
        if not part:
            continue
        if _CJK_RE.match(part[0]):
            if len(part) == 1:
                tokens.append(part)
            else:
                for i in range(len(part) - 1):
                    tokens.append(part[i : i + 2])
                if len(part) <= 8:
                    tokens.append(part)
        else:
            cleaned = part.strip()
            if cleaned:
                tokens.append(cleaned)
    return " ".join(tokens)


def migrate_schema(conn: sqlite3.Connection) -> None:
    """冪等升級既有資料庫結構（補齊 document_tags 來源／防覆蓋欄位，與 tags.kind 雙軌分類）。"""
    changed = False

    dt_cols = {r["name"] for r in conn.execute("PRAGMA table_info(document_tags)").fetchall()}
    if "source" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN source TEXT NOT NULL DEFAULT 'folder'")
        changed = True
    if "removed" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
        changed = True
    added_level = False
    if "level" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN level INTEGER NOT NULL DEFAULT 0")
        added_level = True
        changed = True
    if "updated_at" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE document_tags SET updated_at = datetime('now') WHERE updated_at = ''")
        changed = True

    # 升級 tags 表：加入 kind ('folder' 原資料夾標籤 / 'curated' 正式歸類標籤) 並改為 UNIQUE(name, kind)
    tag_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tags)").fetchall()}
    if "kind" not in tag_cols:
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.execute(
                """
                CREATE TABLE tags_new (
                    id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'curated' CHECK (kind IN ('curated', 'folder')),
                    UNIQUE(name, kind)
                )
                """
            )
            # 依 document_tags.source 判別既有標籤類別：來自 folder 的標為 'folder'，其餘標為 'curated'
            conn.execute(
                """
                INSERT INTO tags_new (id, name, kind)
                SELECT t.id, t.name,
                       CASE
                           WHEN EXISTS (
                               SELECT 1 FROM document_tags dt
                               WHERE dt.tag_id = t.id AND dt.source = 'folder'
                           ) THEN 'folder'
                           ELSE 'curated'
                       END
                FROM tags t
                """
            )
            conn.execute("DROP TABLE tags")
            conn.execute("ALTER TABLE tags_new RENAME TO tags")
            conn.commit()
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
        changed = True

    conn.execute("CREATE INDEX IF NOT EXISTS idx_tags_kind ON tags(kind, name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_doc_tags_active ON document_tags(document_id, removed)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_doc_tags_tag ON document_tags(tag_id, removed)")

    # 若剛新增 level 欄位，或尚有未設層級（level=0）的資料夾標籤，依原資料夾路徑回填完整 L1..LN 層級
    unleveled_folder = conn.execute(
        """
        SELECT COUNT(*) FROM document_tags dt
        JOIN tags t ON t.id = dt.tag_id
        WHERE t.kind = 'folder' AND dt.level <= 0
        """
    ).fetchone()[0]
    if added_level or unleveled_folder > 0:
        _backfill_folder_tag_levels(conn)
        changed = True

    if changed:
        conn.commit()


def _backfill_folder_tag_levels(conn: sqlite3.Connection) -> None:
    """將既有文件的資料夾標籤依 source_rel_path 補齊 L1..LN 層級（含頂層 collection 資料夾）。"""
    docs = conn.execute(
        "SELECT id, source_rel_path, group_key FROM documents ORDER BY id"
    ).fetchall()
    for d in docs:
        parts = [p for p in (d["source_rel_path"] or "").split("/") if p]
        folder_parts = parts if d["group_key"] else parts[:-1]
        if not folder_parts:
            continue
        pos_map = {name: idx for idx, name in enumerate(folder_parts, start=1)}

        # 補齊原本未入標籤表的頂層資料夾（如 parts[0]）與對應層級
        for lvl, seg in enumerate(folder_parts, start=1):
            conn.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES (?, 'folder')", (seg,))
            tid = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = 'folder'", (seg,)).fetchone()["id"]
            existing = conn.execute(
                "SELECT level, removed FROM document_tags WHERE document_id = ? AND tag_id = ?",
                (d["id"], tid),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
                    VALUES (?, ?, 'folder', 0, ?, datetime('now'))
                    """,
                    (d["id"], tid, lvl),
                )
            elif existing["level"] <= 0:
                conn.execute(
                    "UPDATE document_tags SET level = ? WHERE document_id = ? AND tag_id = ?",
                    (lvl, d["id"], tid),
                )

        # 其餘不在原路徑中但 level=0 的手動資料夾標籤，順排補到尾端層級
        extra = conn.execute(
            """
            SELECT dt.tag_id, t.name
            FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE dt.document_id = ? AND t.kind = 'folder' AND dt.level <= 0
            ORDER BY t.name
            """,
            (d["id"],),
        ).fetchall()
        next_lvl = len(folder_parts) + 1
        for r in extra:
            lvl = pos_map.get(r["name"], next_lvl)
            if r["name"] not in pos_map:
                next_lvl += 1
            conn.execute(
                "UPDATE document_tags SET level = ? WHERE document_id = ? AND tag_id = ?",
                (lvl, d["id"], r["tag_id"]),
            )


def connect(db_path: pathlib.Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    migrate_schema(conn)
    return conn


def ensure_tag(conn: sqlite3.Connection, name: str, *, kind: str = "curated") -> int:
    clean = name.strip()
    if not clean:
        raise ValueError("標籤名稱不可為空")
    k = _validate_kind(kind)
    conn.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES (?, ?)", (clean, k))
    return conn.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (clean, k)).fetchone()["id"]


def _next_folder_level(conn: sqlite3.Connection, document_id: int) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(dt.level), 0) AS max_lvl
        FROM document_tags dt
        JOIN tags t ON t.id = dt.tag_id
        WHERE dt.document_id = ? AND dt.removed = 0 AND t.kind = 'folder'
        """,
        (document_id,),
    ).fetchone()
    return int(row["max_lvl"]) + 1


def attach_auto_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    *,
    source: str = "folder",
    kind: str | None = None,
    level: int | None = None,
) -> None:
    """寫入自動標籤（source='folder' 歸入資料夾標籤並記層級；source='rule' 預設歸入正式標籤）；已人工移除或人工調層級者不覆蓋。"""
    eff_kind = _validate_kind(kind or ("folder" if source == "folder" else "curated"))
    eff_level = max(1, int(level)) if (eff_kind == "folder" and level is not None) else (
        _next_folder_level(conn, document_id) if eff_kind == "folder" else 0
    )
    tid = ensure_tag(conn, tag_name, kind=eff_kind)
    row = conn.execute(
        "SELECT source, removed, level FROM document_tags WHERE document_id = ? AND tag_id = ?",
        (document_id, tid),
    ).fetchone()
    if row is None:
        conn.execute(
            """
            INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
            VALUES (?, ?, ?, 0, ?, datetime('now'))
            """,
            (document_id, tid, source, eff_level),
        )
    elif row["removed"] == 0 and row["source"] != "manual":
        if row["source"] != source or row["level"] != eff_level:
            conn.execute(
                """
                UPDATE document_tags
                SET source = ?, level = ?, updated_at = datetime('now')
                WHERE document_id = ? AND tag_id = ?
                """,
                (source, eff_level, document_id, tid),
            )


def add_manual_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    *,
    kind: str = "curated",
    level: int | None = None,
) -> dict[str, Any]:
    """人工新增或復原文件標籤（正式標籤 level=0；資料夾標籤未指定 level 時保留原層級或接在最後一層）。"""
    k = _validate_kind(kind)
    tid = ensure_tag(conn, tag_name, kind=k)
    existing = conn.execute(
        "SELECT level FROM document_tags WHERE document_id = ? AND tag_id = ?",
        (document_id, tid),
    ).fetchone()
    if k == "folder":
        if level is not None:
            eff_level = max(1, int(level))
        elif existing is not None and int(existing["level"]) > 0:
            eff_level = int(existing["level"])
        else:
            eff_level = _next_folder_level(conn, document_id)
    else:
        eff_level = 0

    conn.execute(
        """
        INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
        VALUES (?, ?, 'manual', 0, ?, datetime('now'))
        ON CONFLICT(document_id, tag_id) DO UPDATE SET
            source = 'manual',
            removed = 0,
            level = excluded.level,
            updated_at = datetime('now')
        """,
        (document_id, tid, eff_level),
    )
    return {"tag_id": tid, "name": tag_name.strip(), "kind": k, "level": eff_level, "source": "manual"}


def set_folder_tag_level(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    level: int,
) -> dict[str, Any]:
    """更新單份文件某個資料夾標籤的層級（1 起算），標記為 manual 以防重掃覆蓋。"""
    eff_level = max(1, int(level))
    clean = tag_name.strip()
    row = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = 'folder'", (clean,)).fetchone()
    if row is None:
        raise ValueError(f"找不到資料夾標籤：{clean}")
    tid = row["id"]
    existing = conn.execute(
        "SELECT removed FROM document_tags WHERE document_id = ? AND tag_id = ?",
        (document_id, tid),
    ).fetchone()
    if existing is None:
        raise ValueError(f"文件 D{document_id:04d} 未套用資料夾標籤：{clean}")
    conn.execute(
        """
        UPDATE document_tags
        SET level = ?, source = 'manual', updated_at = datetime('now')
        WHERE document_id = ? AND tag_id = ?
        """,
        (eff_level, document_id, tid),
    )
    return {"document_id": document_id, "name": clean, "kind": "folder", "level": eff_level}


def remove_manual_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    *,
    kind: str | None = None,
) -> bool:
    """人工移除文件標籤：標記 removed=1（防重掃還原）；未指定 kind 時依序比對 curated 與 folder。"""
    clean = tag_name.strip()
    kinds_to_try = [_validate_kind(kind)] if kind else ["curated", "folder"]
    for k in kinds_to_try:
        row = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (clean, k)).fetchone()
        if row is None:
            continue
        tid = row["id"]
        existing = conn.execute(
            "SELECT source, removed FROM document_tags WHERE document_id = ? AND tag_id = ?",
            (document_id, tid),
        ).fetchone()
        if existing is None or existing["removed"] == 1:
            continue
        conn.execute(
            """
            UPDATE document_tags
            SET removed = 1, source = 'manual', updated_at = datetime('now')
            WHERE document_id = ? AND tag_id = ?
            """,
            (document_id, tid),
        )
        return True
    return False


def rename_tag(
    conn: sqlite3.Connection,
    old_name: str,
    new_name: str,
    *,
    kind: str = "curated",
) -> dict[str, Any]:
    """同類別內全域改名標籤；若目標名稱於同類別已存在則自動合併。"""
    k = _validate_kind(kind)
    old_clean = old_name.strip()
    new_clean = new_name.strip()
    if not old_clean or not new_clean:
        raise ValueError("原標籤與新標籤名稱不可為空")
    if old_clean == new_clean:
        return {"action": "noop", "name": new_clean, "kind": k}
    old_row = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (old_clean, k)).fetchone()
    if old_row is None:
        raise ValueError(f"找不到 {k} 類別標籤：{old_clean}")
    new_row = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (new_clean, k)).fetchone()
    if new_row is not None:
        return merge_tags(conn, old_clean, new_clean, kind=k)
    conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new_clean, old_row["id"]))
    return {"action": "renamed", "old_name": old_clean, "new_name": new_clean, "kind": k}


def merge_tags(
    conn: sqlite3.Connection,
    src_name: str,
    dst_name: str,
    *,
    kind: str = "curated",
) -> dict[str, Any]:
    """將同類別內 src_name 標籤合併至 dst_name，再刪除 src_name。"""
    k = _validate_kind(kind)
    src_clean = src_name.strip()
    dst_clean = dst_name.strip()
    if not src_clean or not dst_clean or src_clean == dst_clean:
        raise ValueError("來源與目標標籤必須為兩個不同的非空名稱")
    src_row = conn.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (src_clean, k)).fetchone()
    if src_row is None:
        raise ValueError(f"找不到 {k} 類別來源標籤：{src_clean}")
    dst_id = ensure_tag(conn, dst_clean, kind=k)
    src_id = src_row["id"]

    rows = conn.execute(
        "SELECT document_id, source, removed, level FROM document_tags WHERE tag_id = ?",
        (src_id,),
    ).fetchall()
    moved = 0
    for r in rows:
        existing = conn.execute(
            "SELECT source, removed, level FROM document_tags WHERE document_id = ? AND tag_id = ?",
            (r["document_id"], dst_id),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                """,
                (r["document_id"], dst_id, r["source"], r["removed"], r["level"]),
            )
            moved += 1
        elif existing["removed"] == 1 and r["removed"] == 0:
            eff_lvl = existing["level"] if existing["level"] > 0 else r["level"]
            conn.execute(
                """
                UPDATE document_tags
                SET removed = 0, source = 'manual', level = ?, updated_at = datetime('now')
                WHERE document_id = ? AND tag_id = ?
                """,
                (eff_lvl, r["document_id"], dst_id),
            )
            moved += 1

    conn.execute("DELETE FROM tags WHERE id = ?", (src_id,))
    return {"action": "merged", "src_name": src_clean, "dst_name": dst_clean, "kind": k, "affected_docs": moved}


def rebuild_page_fts(conn: sqlite3.Connection, page_id: int) -> None:
    """重建單頁在 blocks_fts 中的索引列。"""
    conn.execute("DELETE FROM blocks_fts WHERE page_id = ?", (page_id,))
    rows = conn.execute(
        """
        SELECT b.id, b.page_id, p.document_id, b.text_en,
               COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) AS zh_eff
        FROM blocks b
        JOIN pages p ON p.id = b.page_id
        WHERE b.page_id = ?
        """,
        (page_id,),
    ).fetchall()
    conn.executemany(
        """
        INSERT INTO blocks_fts (block_id, page_id, document_id, text_en, text_zh_tokens)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (
                r["id"],
                r["page_id"],
                r["document_id"],
                strip_html_text(r["text_en"]),
                cjk_bigram_tokenize(r["zh_eff"]),
            )
            for r in rows
        ],
    )


def rebuild_all_fts(conn: sqlite3.Connection) -> int:
    """全量重建 blocks_fts 全文檢索表，回傳索引區塊數。"""
    conn.execute("DELETE FROM blocks_fts")
    rows = conn.execute(
        """
        SELECT b.id, b.page_id, p.document_id, b.text_en,
               COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) AS zh_eff
        FROM blocks b
        JOIN pages p ON p.id = b.page_id
        """
    ).fetchall()
    conn.executemany(
        """
        INSERT INTO blocks_fts (block_id, page_id, document_id, text_en, text_zh_tokens)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (
                r["id"],
                r["page_id"],
                r["document_id"],
                strip_html_text(r["text_en"]),
                cjk_bigram_tokenize(r["zh_eff"]),
            )
            for r in rows
        ],
    )
    return len(rows)


def _fts_quote(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


def build_fts_query(raw_query: str, lang: str = "all") -> str:
    """將使用者自然查詢詞轉成安全的 FTS5 MATCH 查詢（支援中英混合與 2+ 字 CJK）。"""
    q = raw_query.strip()
    if not q:
        return ""

    parts = [p for p in _WORD_SPLIT_RE.split(q) if p]
    if not parts:
        return ""

    clauses: list[str] = []
    for part in parts:
        has_cjk = bool(_CJK_RE.search(part))
        if has_cjk:
            cjk_tokens: list[str] = []
            for seg in re.split(r"([\u4e00-\u9fff\u3400-\u4dbf]+)", part):
                if not seg:
                    continue
                if _CJK_RE.match(seg[0]):
                    if len(seg) == 1:
                        cjk_tokens.append(_fts_quote(seg))
                    else:
                        for i in range(len(seg) - 1):
                            cjk_tokens.append(_fts_quote(seg[i : i + 2]))
                else:
                    cjk_tokens.append(_fts_quote(seg))
            if not cjk_tokens:
                continue
            expr = " AND ".join(cjk_tokens)
            clauses.append(f"text_zh_tokens:({expr})")
        else:
            tok = _fts_quote(part)
            if lang == "en":
                clauses.append(f"text_en:{tok}*")
            elif lang == "zh":
                clauses.append(f"text_zh_tokens:{tok}*")
            else:
                clauses.append(f"(text_en:{tok}* OR text_zh_tokens:{tok}*)")

    return " AND ".join(clauses)


def search_blocks(
    conn: sqlite3.Connection,
    query: str,
    *,
    tag: str | None = None,
    tag_kind: str | None = None,
    doc_id: int | None = None,
    lang: str = "all",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """使用 SQLite FTS5 執行中英文全文檢索；支援依標籤與標籤類別（curated／folder）篩選。"""
    q = query.strip()
    if not q:
        return []

    fts_expr = build_fts_query(q, lang=lang)
    where_extra: list[str] = []
    params: list[Any] = []

    if doc_id is not None:
        where_extra.append("p.document_id = ?")
        params.append(doc_id)
    if tag:
        if tag_kind and tag_kind in VALID_TAG_KINDS:
            where_extra.append(
                """
                EXISTS (
                    SELECT 1 FROM document_tags dt
                    JOIN tags t ON t.id = dt.tag_id
                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ? AND t.kind = ?
                )
                """
            )
            params.extend([tag, tag_kind])
        else:
            where_extra.append(
                """
                EXISTS (
                    SELECT 1 FROM document_tags dt
                    JOIN tags t ON t.id = dt.tag_id
                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ?
                )
                """
            )
            params.append(tag)

    rows: list[sqlite3.Row] = []
    if fts_expr:
        sql = f"""
            SELECT
                b.id AS block_id,
                b.page_id,
                p.document_id,
                d.title AS doc_title,
                d.source_rel_path,
                p.page_index,
                p.media_rel_path,
                b.reading_order,
                b.block_type,
                b.ymin, b.xmin, b.ymax, b.xmax,
                b.text_en,
                b.text_zh,
                b.text_zh_edited,
                COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) AS effective_zh,
                bm25(blocks_fts) AS rank
            FROM blocks_fts
            JOIN blocks b ON b.id = blocks_fts.block_id
            JOIN pages p ON p.id = b.page_id
            JOIN documents d ON d.id = p.document_id
            WHERE blocks_fts MATCH ?
            {("AND " + " AND ".join(where_extra)) if where_extra else ""}
            ORDER BY rank ASC, p.document_id ASC, p.page_index ASC, b.reading_order ASC
            LIMIT ?
        """
        try:
            rows = conn.execute(sql, [fts_expr, *params, max(limit * 3, 100)]).fetchall()
        except sqlite3.OperationalError:
            rows = []

    if not rows:
        like_pat = f"%{q}%"
        like_cond = (
            "(b.text_en LIKE ?)"
            if lang == "en"
            else "(COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) LIKE ?)"
            if lang == "zh"
            else "(b.text_en LIKE ? OR COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) LIKE ?)"
        )
        like_params = [like_pat] if lang in ("en", "zh") else [like_pat, like_pat]
        sql = f"""
            SELECT
                b.id AS block_id,
                b.page_id,
                p.document_id,
                d.title AS doc_title,
                d.source_rel_path,
                p.page_index,
                p.media_rel_path,
                b.reading_order,
                b.block_type,
                b.ymin, b.xmin, b.ymax, b.xmax,
                b.text_en,
                b.text_zh,
                b.text_zh_edited,
                COALESCE(NULLIF(b.text_zh_edited, ''), b.text_zh) AS effective_zh,
                0.0 AS rank
            FROM blocks b
            JOIN pages p ON p.id = b.page_id
            JOIN documents d ON d.id = p.document_id
            WHERE {like_cond}
            {("AND " + " AND ".join(where_extra)) if where_extra else ""}
            ORDER BY p.document_id ASC, p.page_index ASC, b.reading_order ASC
            LIMIT ?
        """
        rows = conn.execute(sql, [*like_params, *params, limit]).fetchall()

    q_lower = q.lower()
    exact_hits: list[dict[str, Any]] = []
    fuzzy_hits: list[dict[str, Any]] = []
    for r in rows:
        en_plain = strip_html_text(r["text_en"])
        zh_plain = strip_html_text(r["effective_zh"])
        item = {
            "block_id": r["block_id"],
            "page_id": r["page_id"],
            "document_id": r["document_id"],
            "doc_title": r["doc_title"],
            "source_rel_path": r["source_rel_path"],
            "page_index": r["page_index"],
            "media_rel_path": r["media_rel_path"],
            "reading_order": r["reading_order"],
            "block_type": r["block_type"],
            "bbox": [r["ymin"], r["xmin"], r["ymax"], r["xmax"]],
            "text_en": en_plain,
            "text_zh": zh_plain,
            "is_edited": bool(r["text_zh_edited"]),
        }
        if q_lower in zh_plain.lower() or q_lower in en_plain.lower():
            exact_hits.append(item)
        else:
            fuzzy_hits.append(item)

    return (exact_hits + fuzzy_hits)[:limit]
