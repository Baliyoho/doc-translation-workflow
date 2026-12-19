#!/usr/bin/env python3
"""SQLite + FTS5 資料庫模組（對應 docs/workflow-design.md）。"""
from __future__ import annotations

import pathlib
import re
import sqlite3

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
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS document_tags (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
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


def cjk_bigram_tokenize(text: str) -> str:
    """將中文轉為空白分隔的單字＋二字元（bigram），同時保留英文單詞，供 FTS5 精準檢索。"""
    if not text:
        return ""
    tokens: list[str] = []
    # 保留非 CJK 片段（英文／數字）
    for part in re.split(r"([\u4e00-\u9fff\u3400-\u4dbf]+)", text):
        if not part:
            continue
        if _CJK_RE.match(part[0]):
            if len(part) == 1:
                tokens.append(part)
            else:
                for i in range(len(part) - 1):
                    tokens.append(part[i : i + 2])
                # 同時保留整段連續詞以利精準片語比對
                if len(part) <= 8:
                    tokens.append(part)
        else:
            cleaned = part.strip()
            if cleaned:
                tokens.append(cleaned)
    return " ".join(tokens)


def connect(db_path: pathlib.Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


def rebuild_page_fts(conn: sqlite3.Connection, page_id: int) -> None:
    """重建單頁在 blocks_fts 中的索引列。"""
    conn.execute("DELETE FROM blocks_fts WHERE page_id = ?", (page_id,))
    rows = conn.execute(
        """
        SELECT b.id, b.page_id, p.document_id, b.text_en,
               COALESCE(b.text_zh_edited, b.text_zh) AS zh_eff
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
        [(r["id"], r["page_id"], r["document_id"], r["text_en"], cjk_bigram_tokenize(r["zh_eff"])) for r in rows],
    )
