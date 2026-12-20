#!/usr/bin/env python3
"""SQLite + FTS5 資料庫模組（對應 docs/workflow-design.md）。"""
from __future__ import annotations

import html
import pathlib
import re
import sqlite3
from typing import Any

import portability

VALID_TAG_KINDS = ("curated", "folder", "nara")
HIERARCHICAL_TAG_KINDS = ("folder", "nara")

SCHEMA_SQL = """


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
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'curated' CHECK (kind IN ('curated', 'folder', 'nara')),
    parent_id INTEGER REFERENCES tags(id) ON DELETE SET NULL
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
        raise ValueError(f"無效的標籤類別：{kind}（僅支援 curated／folder／nara）")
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


def compute_tag_tree(conn: sqlite3.Connection, kind: str) -> dict[int, dict[str, Any]]:
    """計算指定階層類別標籤（folder／nara）的 level（1 起算）、parent_name、ancestor_ids 與完整路徑字串。"""
    k = _validate_kind(kind)
    rows = conn.execute(
        "SELECT id, name, parent_id FROM tags WHERE kind = ? ORDER BY id",
        (k,),
    ).fetchall()
    by_id: dict[int, dict[str, Any]] = {
        int(r["id"]): {
            "id": int(r["id"]),
            "name": str(r["name"]),
            "parent_id": int(r["parent_id"]) if r["parent_id"] is not None else None,
        }
        for r in rows
    }

    memo: dict[int, dict[str, Any]] = {}

    def resolve(tid: int, visiting: set[int]) -> dict[str, Any]:
        if tid in memo:
            return memo[tid]
        node = by_id[tid]
        pid = node["parent_id"]
        if pid is None or pid not in by_id or pid in visiting:
            info = {
                "id": tid,
                "name": node["name"],
                "parent_id": None,
                "parent_name": None,
                "level": 1,
                "ancestor_ids": [],
                "path_parts": [node["name"]],
                "path": node["name"],
            }
        else:
            visiting.add(tid)
            pinfo = resolve(pid, visiting)
            visiting.remove(tid)
            info = {
                "id": tid,
                "name": node["name"],
                "parent_id": pid,
                "parent_name": pinfo["name"],
                "level": pinfo["level"] + 1,
                "ancestor_ids": [*pinfo["ancestor_ids"], pid],
                "path_parts": [*pinfo["path_parts"], node["name"]],
                "path": f"{pinfo['path']} / {node['name']}",
            }
        memo[tid] = info
        return info

    for tid in by_id:
        resolve(tid, set())
    return memo


def compute_folder_tag_tree(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    """計算所有資料夾標籤的 level（1 起算）、parent_name、ancestor_ids 與完整路徑字串。"""
    return compute_tag_tree(conn, "folder")


def compute_nara_tag_tree(conn: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    """計算所有 NARA 分類標籤的 level（1=RG、2=Series、3=Box…）、parent_name、ancestor_ids 與完整路徑。"""
    return compute_tag_tree(conn, "nara")


def sync_tag_levels(conn: sqlite3.Connection, kind: str) -> None:
    """依 tags.parent_id 同步指定階層類別標籤在 document_tags 中的 level 快取欄。"""
    tree = compute_tag_tree(conn, kind)
    for tid, info in tree.items():
        conn.execute(
            "UPDATE document_tags SET level = ? WHERE tag_id = ? AND level != ?",
            (info["level"], tid, info["level"]),
        )


def sync_folder_tag_levels(conn: sqlite3.Connection) -> None:
    """依 tags.parent_id 同步所有資料夾標籤在 document_tags 中的 level 快取欄。"""
    sync_tag_levels(conn, "folder")


def _backfill_folder_tag_parents(conn: sqlite3.Connection) -> None:
    """依既有文件 source_rel_path（含頂層 collection）建立並回填資料夾標籤的 parent_id 樹與 level。"""
    docs = conn.execute(
        "SELECT id, source_rel_path, group_key FROM documents ORDER BY id"
    ).fetchall()
    for d in docs:
        parts = [p for p in (d["source_rel_path"] or "").split("/") if p]
        folder_parts = parts if d["group_key"] else parts[:-1]
        if not folder_parts:
            continue

        parent_id: int | None = None
        for lvl, seg in enumerate(folder_parts, start=1):
            # 優先尋找同 parent_id 的資料夾標籤；若尚未建立父子鏈，承接同名的無父節點舊標籤
            row = conn.execute(
                "SELECT id FROM tags WHERE kind = 'folder' AND name = ? AND COALESCE(parent_id, 0) = ?",
                (seg, parent_id or 0),
            ).fetchone()
            if row is not None:
                tid = int(row["id"])
            else:
                orphan = None
                if parent_id is not None:
                    orphan = conn.execute(
                        """
                        SELECT t.id FROM tags t
                        JOIN document_tags dt ON dt.tag_id = t.id
                        WHERE t.kind = 'folder' AND t.name = ? AND t.parent_id IS NULL AND dt.document_id = ?
                        LIMIT 1
                        """,
                        (seg, d["id"]),
                    ).fetchone()
                if orphan is not None:
                    tid = int(orphan["id"])
                    conn.execute("UPDATE tags SET parent_id = ? WHERE id = ?", (parent_id, tid))
                else:
                    cur = conn.execute(
                        "INSERT INTO tags (name, kind, parent_id) VALUES (?, 'folder', ?)",
                        (seg, parent_id),
                    )
                    tid = int(cur.lastrowid)

            existing = conn.execute(
                "SELECT removed, level FROM document_tags WHERE document_id = ? AND tag_id = ?",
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
            elif int(existing["level"]) != lvl:
                conn.execute(
                    "UPDATE document_tags SET level = ? WHERE document_id = ? AND tag_id = ?",
                    (lvl, d["id"], tid),
                )
            parent_id = tid

    sync_folder_tag_levels(conn)


def migrate_schema(conn: sqlite3.Connection) -> None:
    """冪等升級既有資料庫結構（document_tags 來源／防覆蓋／層級，與 tags.kind ＋ tags.parent_id 父子樹）。"""

    dt_cols = {r["name"] for r in conn.execute("PRAGMA table_info(document_tags)").fetchall()}
    if "source" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN source TEXT NOT NULL DEFAULT 'folder'")
    if "removed" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
    if "level" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN level INTEGER NOT NULL DEFAULT 0")
    if "updated_at" not in dt_cols:
        conn.execute("ALTER TABLE document_tags ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE document_tags SET updated_at = datetime('now') WHERE updated_at = ''")

    tag_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tags)").fetchall()}
    tags_sql_row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tags'").fetchone()
    tags_sql = str(tags_sql_row["sql"]) if tags_sql_row and tags_sql_row["sql"] else ""
    need_rebuild_tags = False
    added_parent = False
    if "kind" not in tag_cols or "parent_id" not in tag_cols or "'nara'" not in tags_sql:
        need_rebuild_tags = True
        added_parent = "parent_id" not in tag_cols

    if need_rebuild_tags:
        conn.execute(
            """
            CREATE TABLE tags_new (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                name      TEXT NOT NULL,
                kind      TEXT NOT NULL DEFAULT 'curated' CHECK (kind IN ('curated', 'folder', 'nara')),
                parent_id INTEGER REFERENCES tags_new(id) ON DELETE SET NULL
            )
            """
        )
        if "kind" in tag_cols and "parent_id" in tag_cols:
            conn.execute(
                """
                INSERT INTO tags_new (id, name, kind, parent_id)
                SELECT id, name, kind, parent_id FROM tags
                """
            )
        elif "kind" in tag_cols:
            conn.execute(
                """
                INSERT INTO tags_new (id, name, kind, parent_id)
                SELECT id, name, kind, NULL FROM tags
                """
            )
        else:
            conn.execute(
                """
                INSERT INTO tags_new (id, name, kind, parent_id)
                SELECT t.id, t.name,
                       CASE
                           WHEN EXISTS (
                               SELECT 1 FROM document_tags dt
                               WHERE dt.tag_id = t.id AND dt.source = 'folder'
                           ) THEN 'folder'
                           ELSE 'curated'
                       END,
                       NULL
                FROM tags t
                """
            )
        conn.execute("DROP TABLE tags")
        conn.execute("ALTER TABLE tags_new RENAME TO tags")

    # 以表達式唯一索引確保同類別、同父節點下名稱唯一（不同父資料夾底下可允許同名子資料夾）
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_unique_path ON tags(kind, COALESCE(parent_id, 0), name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tags_kind ON tags(kind, name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tags_parent ON tags(parent_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_doc_tags_active ON document_tags(document_id, removed)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_doc_tags_tag ON document_tags(tag_id, removed)")

    if added_parent:
        _backfill_folder_tag_parents(conn)
    else:
        # 確保 level 快取欄一致
        unleveled = conn.execute(
            """
            SELECT COUNT(*) FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE t.kind = 'folder' AND dt.level <= 0
            """
        ).fetchone()[0]
        if unleveled > 0:
            sync_folder_tag_levels(conn)


def connect(db_path: pathlib.Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == portability.VERSION:
            return conn
        if version != 0:
            raise ValueError(f"不支援資料庫版本 {version}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables:
            if not {"documents", "pages", "blocks"} <= tables:
                raise ValueError("無法辨識典藏資料庫")
            portability.backup(conn, db_path, "pre-v1")
        # Old tag migrations rebuild a referenced table. Check all FKs before commit.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_SQL)
        # Another opener may have upgraded the same v0 database while we waited.
        if conn.execute("PRAGMA user_version").fetchone()[0] == portability.VERSION:
            conn.rollback()
            conn.execute("PRAGMA foreign_keys=ON")
            return conn
        migrate_schema(conn)
        portability.install_v1(conn)
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
        return conn
    except Exception:
        conn.rollback()
        conn.close()
        raise


def ensure_tag(
    conn: sqlite3.Connection,
    name: str,
    *,
    kind: str = "curated",
    parent_id: int | None = None,
) -> int:
    clean = name.strip()
    if not clean:
        raise ValueError("標籤名稱不可為空")
    k = _validate_kind(kind)
    pid = int(parent_id) if (k in HIERARCHICAL_TAG_KINDS and parent_id is not None) else None
    if pid is not None:
        prow = conn.execute("SELECT id, kind FROM tags WHERE id = ?", (pid,)).fetchone()
        if prow is None or prow["kind"] != k:
            raise ValueError(f"無效的上層 {k} 標籤 ID：{pid}")
    row = conn.execute(
        "SELECT id FROM tags WHERE kind = ? AND COALESCE(parent_id, 0) = ? AND name = ?",
        (k, pid or 0, clean),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO tags (name, kind, parent_id) VALUES (?, ?, ?)",
        (clean, k, pid),
    )
    return int(cur.lastrowid)


def _find_folder_tag_id(conn: sqlite3.Connection, name: str, parent_id: int | None = None) -> int | None:
    clean = name.strip()
    if parent_id is not None:
        r = conn.execute(
            "SELECT id FROM tags WHERE kind = 'folder' AND COALESCE(parent_id, 0) = ? AND name = ?",
            (int(parent_id), clean),
        ).fetchone()
        return int(r["id"]) if r else None
    r = conn.execute(
        "SELECT id FROM tags WHERE kind = 'folder' AND name = ? ORDER BY COALESCE(parent_id, 0) ASC, id ASC LIMIT 1",
        (clean,),
    ).fetchone()
    return int(r["id"]) if r else None


def _ensure_ancestors_attached(
    conn: sqlite3.Connection,
    document_id: int,
    tag_id: int,
    *,
    kind: str = "folder",
    source: str,
) -> None:
    """套用某個階層標籤（folder／nara）時，自動補齊其整條上層父鏈，確保樹狀瀏覽與篩選一致。"""
    tree = compute_tag_tree(conn, kind)
    info = tree.get(tag_id)
    if not info:
        return
    for anc_id in info["ancestor_ids"]:
        anc_lvl = tree[anc_id]["level"]
        if source == "manual":
            conn.execute(
                """
                INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
                VALUES (?, ?, 'manual', 0, ?, datetime('now'))
                ON CONFLICT(document_id, tag_id) DO UPDATE SET
                    removed = 0,
                    level = excluded.level,
                    updated_at = datetime('now')
                """,
                (document_id, anc_id, anc_lvl),
            )
        else:
            row = conn.execute(
                "SELECT removed FROM document_tags WHERE document_id = ? AND tag_id = ?",
                (document_id, anc_id),
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO document_tags (document_id, tag_id, source, removed, level, updated_at)
                    VALUES (?, ?, ?, 0, ?, datetime('now'))
                    """,
                    (document_id, anc_id, source, anc_lvl),
                )


def attach_auto_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    *,
    source: str = "folder",
    kind: str | None = None,
    parent_id: int | None = None,
    level: int | None = None,
) -> int:
    """寫入自動標籤（folder／nara 建立父子鏈；其餘歸入正式標籤）；已人工移除或調整者不覆蓋。"""
    default_kind = "folder" if source == "folder" else ("nara" if source == "nara" else "curated")
    eff_kind = _validate_kind(kind or default_kind)
    is_hier = eff_kind in HIERARCHICAL_TAG_KINDS
    tid = ensure_tag(conn, tag_name, kind=eff_kind, parent_id=parent_id if is_hier else None)
    if is_hier:
        tree = compute_tag_tree(conn, eff_kind)
        eff_level = tree[tid]["level"] if tid in tree else max(1, int(level or 1))
    else:
        eff_level = 0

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
    return tid


def attach_hierarchical_path(
    conn: sqlite3.Connection,
    document_id: int,
    parts: list[str],
    *,
    kind: str = "folder",
    source: str | None = None,
) -> list[int]:
    """依序寫入一整條父子階層標籤鏈（L1 → L2 → … → LN），回傳各層 tag_id。"""
    eff_kind = _validate_kind(kind)
    if eff_kind not in HIERARCHICAL_TAG_KINDS:
        raise ValueError(f"類別 {eff_kind} 不支援階層路徑")
    eff_source = source or eff_kind
    ids: list[int] = []
    parent_id: int | None = None
    for lvl, seg in enumerate(parts, start=1):
        tid = attach_auto_tag(conn, document_id, seg, source=eff_source, kind=eff_kind, parent_id=parent_id, level=lvl)
        ids.append(tid)
        parent_id = tid
    return ids


def attach_folder_path(conn: sqlite3.Connection, document_id: int, folder_parts: list[str], *, source: str = "folder") -> list[int]:
    """依序寫入一整條父子資料夾標籤鏈（L1 → L2 → … → LN），回傳各層 tag_id。"""
    return attach_hierarchical_path(conn, document_id, folder_parts, kind="folder", source=source)


def add_manual_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str,
    *,
    kind: str = "curated",
    parent_id: int | None = None,
    tag_id: int | None = None,
) -> dict[str, Any]:
    """人工新增或復原文件標籤；階層標籤（folder／nara）可指定 parent_id 或直接傳既有 tag_id，並自動補齊上層父鏈。"""
    k = _validate_kind(kind)
    is_hier = k in HIERARCHICAL_TAG_KINDS
    if tag_id is not None:
        row = conn.execute("SELECT id, name, kind, parent_id FROM tags WHERE id = ?", (int(tag_id),)).fetchone()
        if row is None or row["kind"] != k:
            raise ValueError(f"找不到指定的標籤 ID：{tag_id}")
        tid = int(row["id"])
        clean_name = str(row["name"])
    else:
        clean_name = tag_name.strip()
        tid = ensure_tag(conn, clean_name, kind=k, parent_id=parent_id if is_hier else None)

    if is_hier:
        tree = compute_tag_tree(conn, k)
        info = tree[tid]
        eff_level = info["level"]
        _ensure_ancestors_attached(conn, document_id, tid, kind=k, source="manual")
    else:
        eff_level = 0
        info = None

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
    return {
        "tag_id": tid,
        "name": clean_name,
        "kind": k,
        "level": eff_level,
        "parent_id": info["parent_id"] if info else None,
        "path": info["path"] if info else clean_name,
        "source": "manual",
    }


def set_folder_tag_parent(
    conn: sqlite3.Connection,
    tag_id: int,
    new_parent_id: int | None,
) -> dict[str, Any]:
    """更改某個資料夾標籤的上層父資料夾（parent_id；None 表示升至頂層 L1），含防循環檢查並自動同步子樹層級與文件祖先鏈。"""
    tid = int(tag_id)
    row = conn.execute("SELECT id, name, kind, parent_id FROM tags WHERE id = ?", (tid,)).fetchone()
    if row is None or row["kind"] != "folder":
        raise ValueError(f"找不到資料夾標籤 ID：{tid}")

    pid = int(new_parent_id) if new_parent_id is not None else None
    if pid is not None:
        if pid == tid:
            raise ValueError("資料夾標籤不可設為自己的上層")
        prow = conn.execute("SELECT id, kind FROM tags WHERE id = ?", (pid,)).fetchone()
        if prow is None or prow["kind"] != "folder":
            raise ValueError(f"找不到上層資料夾標籤 ID：{pid}")
        tree = compute_folder_tag_tree(conn)
        if tid in tree.get(pid, {}).get("ancestor_ids", []):
            raise ValueError("不可將資料夾移到自己的子資料夾底下（會造成循環）")

    # 檢查目標上層下是否已有同名資料夾標籤；若存在則改走合併
    dup = conn.execute(
        "SELECT id FROM tags WHERE kind = 'folder' AND COALESCE(parent_id, 0) = ? AND name = ? AND id != ?",
        (pid or 0, row["name"], tid),
    ).fetchone()
    if dup is not None:
        raise ValueError(f"目標上層底下已存在同名資料夾標籤「{row['name']}」，請改用合併功能")

    conn.execute("UPDATE tags SET parent_id = ? WHERE id = ?", (pid, tid))
    sync_folder_tag_levels(conn)

    # 對所有已套用此標籤（含其子孫）的文件，補齊新上層祖先鏈
    tree = compute_folder_tag_tree(conn)
    subtree_ids = [t for t, info in tree.items() if t == tid or tid in info["ancestor_ids"]]
    placeholders = ",".join("?" for _ in subtree_ids)
    affected_docs = [
        int(r["document_id"])
        for r in conn.execute(
            f"SELECT DISTINCT document_id FROM document_tags WHERE removed = 0 AND tag_id IN ({placeholders})",
            subtree_ids,
        ).fetchall()
    ]
    for doc_id in affected_docs:
        _ensure_ancestors_attached(conn, doc_id, tid, source="manual")

    updated = tree[tid]
    return {
        "tag_id": tid,
        "name": updated["name"],
        "parent_id": updated["parent_id"],
        "parent_name": updated["parent_name"],
        "level": updated["level"],
        "path": updated["path"],
        "affected_docs": affected_docs,
    }


def remove_manual_tag(
    conn: sqlite3.Connection,
    document_id: int,
    tag_name: str = "",
    *,
    kind: str | None = None,
    tag_id: int | None = None,
) -> bool:
    """人工移除文件標籤（標記 removed=1 防重掃還原）；若移除資料夾標籤，一併移除該文件上其子資料夾標籤以維持樹結構一致。"""
    target_ids: list[int] = []
    if tag_id is not None:
        r = conn.execute("SELECT id, kind FROM tags WHERE id = ?", (int(tag_id),)).fetchone()
        if r is not None:
            target_ids.append(int(r["id"]))
            resolved_kind = str(r["kind"])
        else:
            return False
    else:
        clean = tag_name.strip()
        kinds_to_try = [_validate_kind(kind)] if kind else ["curated", "folder", "nara"]
        resolved_kind = ""
        for k in kinds_to_try:
            rows = conn.execute(
                """
                SELECT t.id FROM tags t
                JOIN document_tags dt ON dt.tag_id = t.id
                WHERE dt.document_id = ? AND dt.removed = 0 AND t.kind = ? AND t.name = ?
                """,
                (document_id, k, clean),
            ).fetchall()
            if rows:
                target_ids = [int(r["id"]) for r in rows]
                resolved_kind = k
                break
        if not target_ids:
            return False

    ids_to_remove = set(target_ids)
    if resolved_kind in HIERARCHICAL_TAG_KINDS:
        tree = compute_tag_tree(conn, resolved_kind)
        for tid, info in tree.items():
            if any(t in info["ancestor_ids"] for t in target_ids):
                ids_to_remove.add(tid)

    changed = False
    for tid in ids_to_remove:
        existing = conn.execute(
            "SELECT removed FROM document_tags WHERE document_id = ? AND tag_id = ?",
            (document_id, tid),
        ).fetchone()
        if existing is not None and existing["removed"] == 0:
            conn.execute(
                """
                UPDATE document_tags
                SET removed = 1, source = 'manual', updated_at = datetime('now')
                WHERE document_id = ? AND tag_id = ?
                """,
                (document_id, tid),
            )
            changed = True
    return changed


def rename_tag(
    conn: sqlite3.Connection,
    old_name: str,
    new_name: str,
    *,
    kind: str = "curated",
    tag_id: int | None = None,
) -> dict[str, Any]:
    """同類別內全域改名標籤；若同父節點下目標名稱已存在則自動合併。"""
    k = _validate_kind(kind)
    new_clean = new_name.strip()
    if not new_clean:
        raise ValueError("新標籤名稱不可為空")

    if tag_id is not None:
        old_row = conn.execute("SELECT id, name, parent_id FROM tags WHERE id = ? AND kind = ?", (int(tag_id), k)).fetchone()
    else:
        old_clean = old_name.strip()
        if not old_clean:
            raise ValueError("原標籤名稱不可為空")
        old_row = conn.execute(
            "SELECT id, name, parent_id FROM tags WHERE name = ? AND kind = ? ORDER BY COALESCE(parent_id, 0) ASC, id ASC LIMIT 1",
            (old_clean, k),
        ).fetchone()

    if old_row is None:
        raise ValueError(f"找不到 {k} 類別標籤：{old_name or tag_id}")
    old_id = int(old_row["id"])
    old_actual = str(old_row["name"])
    pid = old_row["parent_id"]
    if old_actual == new_clean:
        return {"action": "noop", "tag_id": old_id, "name": new_clean, "kind": k}

    dup = conn.execute(
        "SELECT id FROM tags WHERE kind = ? AND COALESCE(parent_id, 0) = ? AND name = ? AND id != ?",
        (k, pid or 0, new_clean, old_id),
    ).fetchone()
    if dup is not None:
        return merge_tags(conn, old_actual, new_clean, kind=k, src_tag_id=old_id, dst_tag_id=int(dup["id"]))

    conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new_clean, old_id))
    return {"action": "renamed", "tag_id": old_id, "old_name": old_actual, "new_name": new_clean, "kind": k}


def merge_tags(
    conn: sqlite3.Connection,
    src_name: str,
    dst_name: str,
    *,
    kind: str = "curated",
    src_tag_id: int | None = None,
    dst_tag_id: int | None = None,
) -> dict[str, Any]:
    """將同類別內 src 標籤合併至 dst（若為資料夾標籤亦把 src 的子資料夾轉掛至 dst），再刪除 src。"""
    k = _validate_kind(kind)
    if src_tag_id is not None:
        src_row = conn.execute("SELECT id, name FROM tags WHERE id = ? AND kind = ?", (int(src_tag_id), k)).fetchone()
    else:
        src_row = conn.execute(
            "SELECT id, name FROM tags WHERE name = ? AND kind = ? ORDER BY id ASC LIMIT 1",
            (src_name.strip(), k),
        ).fetchone()
    if src_row is None:
        raise ValueError(f"找不到 {k} 類別來源標籤：{src_name or src_tag_id}")
    src_id = int(src_row["id"])
    src_actual = str(src_row["name"])

    if dst_tag_id is not None:
        dst_row = conn.execute("SELECT id, name FROM tags WHERE id = ? AND kind = ?", (int(dst_tag_id), k)).fetchone()
        if dst_row is None:
            raise ValueError(f"找不到目標標籤 ID：{dst_tag_id}")
        dst_id = int(dst_row["id"])
        dst_actual = str(dst_row["name"])
    else:
        dst_actual = dst_name.strip()
        if not dst_actual:
            raise ValueError("目標標籤名稱不可為空")
        dst_id = ensure_tag(conn, dst_actual, kind=k)

    if src_id == dst_id:
        raise ValueError("來源與目標標籤不可相同")

    if k in HIERARCHICAL_TAG_KINDS:
        tree = compute_tag_tree(conn, k)
        if src_id in tree.get(dst_id, {}).get("ancestor_ids", []):
            raise ValueError("不可將上層分類合併進自己的子分類")
        # 將 src 底下的子節點轉掛至 dst
        children = conn.execute("SELECT id, name FROM tags WHERE kind = ? AND parent_id = ?", (k, src_id)).fetchall()
        for ch in children:
            conflict = conn.execute(
                "SELECT id FROM tags WHERE kind = ? AND COALESCE(parent_id, 0) = ? AND name = ?",
                (k, dst_id, ch["name"]),
            ).fetchone()
            if conflict is None:
                conn.execute("UPDATE tags SET parent_id = ? WHERE id = ?", (dst_id, ch["id"]))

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
    if k in HIERARCHICAL_TAG_KINDS:
        sync_tag_levels(conn, k)
    return {"action": "merged", "src_name": src_actual, "dst_name": dst_actual, "kind": k, "affected_docs": moved}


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
    tag_id: int | None = None,
    doc_id: int | None = None,
    lang: str = "all",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """使用 SQLite FTS5 執行中英文全文檢索；支援依標籤 ID 或名稱＋類別篩選。"""
    q = query.strip()
    if not q:
        return []

    fts_expr = build_fts_query(q, lang=lang)
    where_extra: list[str] = []
    params: list[Any] = []

    if doc_id is not None:
        where_extra.append("p.document_id = ?")
        params.append(doc_id)
    if tag_id is not None:
        where_extra.append(
            """
            EXISTS (
                SELECT 1 FROM document_tags dt
                WHERE dt.document_id = d.id AND dt.removed = 0 AND dt.tag_id = ?
            )
            """
        )
        params.append(int(tag_id))
    elif tag:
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
