"""Archive identity, migration and provenance for SQLite archives."""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import uuid
from contextlib import closing

VERSION = 1
ENTITIES = {"documents": "document", "pages": "page", "blocks": "block",
            "tags": "tag", "glossary": "glossary", "runs": "run"}
# Native SQL keeps inserts working from ordinary SQLite clients.
UUID_SQL = """lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' ||
    substr(hex(randomblob(2)),2) || '-' || substr('89ab',1+(random() & 3),1) ||
    substr(hex(randomblob(2)),2) || '-' || hex(randomblob(6)))"""


def backup(conn, path, reason):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"{path.name}.{reason}.{uuid.uuid4().hex}.sqlite"
    with closing(sqlite3.connect(target)) as dest:
        conn.backup(dest)
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("備份完整性檢查失敗")
    print(f"SQLite 備份：{target}", file=sys.stderr)
    return target


def validate_relative(value):
    path = pathlib.PureWindowsPath(value)
    if not value or path.anchor or ".." in path.parts or "\\" in value:
        raise ValueError(f"需要可攜式相對路徑：{value!r}")
    return value


def install_v1(conn):
    conn.execute("""CREATE TABLE archive (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        archive_uid TEXT NOT NULL UNIQUE,
        profile_json TEXT NOT NULL DEFAULT '{}')""")
    conn.execute("INSERT INTO archive(singleton,archive_uid) VALUES(1,?)", (str(uuid.uuid4()),))
    conn.execute("""CREATE TRIGGER archive_identity BEFORE UPDATE OF archive_uid ON archive
        BEGIN SELECT RAISE(ABORT,'immutable archive_uid'); END""")
    for table, name in ENTITIES.items():
        col = name + "_uid"
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
        conn.execute(f"UPDATE {table} SET {col}={UUID_SQL}")
        conn.execute(f"CREATE UNIQUE INDEX idx_{col} ON {table}({col})")
        conn.execute(f"""CREATE TRIGGER assign_{col} AFTER INSERT ON {table}
            WHEN NEW.{col} IS NULL BEGIN
            UPDATE {table} SET {col}={UUID_SQL} WHERE id=NEW.id; END""")
        conn.execute(f"""CREATE TRIGGER guard_{col} BEFORE UPDATE OF {col} ON {table}
            WHEN OLD.{col} IS NOT NULL AND OLD.{col} IS NOT NEW.{col}
            BEGIN SELECT RAISE(ABORT,'immutable {col}'); END""")
    for row in conn.execute("SELECT source_rel_path FROM documents"):
        validate_relative(row[0])
    for media, cache in conn.execute("SELECT media_rel_path,cache_rel_path FROM pages"):
        validate_relative(media)
        if cache:
            validate_relative(cache)
    conn.execute("""CREATE TRIGGER protect_image BEFORE UPDATE OF sha256 ON pages
        WHEN OLD.sha256 <> NEW.sha256
        BEGIN SELECT RAISE(ABORT,'same path, different image SHA-256'); END""")
    conn.execute("""CREATE TABLE page_runs (
        page_id INTEGER NOT NULL REFERENCES pages(id),
        run_id INTEGER NOT NULL REFERENCES runs(id),
        provenance_json TEXT NOT NULL,
        PRIMARY KEY(page_id,run_id))""")
    conn.execute("ALTER TABLE blocks ADD COLUMN run_id INTEGER REFERENCES runs(id)")
    conn.execute("""CREATE TABLE edit_history (
        id INTEGER PRIMARY KEY, block_uid TEXT NOT NULL, previous TEXT, revised TEXT,
        changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    conn.execute("""CREATE TRIGGER record_edit AFTER UPDATE OF text_zh_edited ON blocks
        WHEN OLD.text_zh_edited IS NOT NEW.text_zh_edited BEGIN
        INSERT INTO edit_history(block_uid,previous,revised)
        VALUES(OLD.block_uid,OLD.text_zh_edited,NEW.text_zh_edited); END""")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("資料庫外鍵檢查失敗")
    conn.execute(f"PRAGMA user_version={VERSION}")


def configure(conn, profile_path):
    """Bind project-specific settings once, independent of machine and data root."""
    profile = json.loads(conn.execute("SELECT profile_json FROM archive").fetchone()[0])
    if profile_path is None:
        return profile
    supplied = json.loads(profile_path.read_text(encoding="utf-8"))
    allowed = {"collection", "source", "source_language", "target_language", "prefix_split"}
    if not isinstance(supplied, dict) or supplied.keys() - allowed:
        raise ValueError("未知的典藏設定")
    for key, value in supplied.items():
        if key == "prefix_split":
            if not isinstance(value, bool):
                raise ValueError(key)
        elif not isinstance(value, str) or not value.strip():
            raise ValueError(key)
    if not profile and "collection" in supplied and conn.execute(
        "SELECT 1 FROM documents WHERE collection<>? LIMIT 1", (supplied["collection"],)
    ).fetchone():
        raise ValueError("設定與既有典藏集合不符")
    if profile and profile != supplied:
        raise ValueError("典藏設定不符，請確認資料庫來源")
    conn.execute("UPDATE archive SET profile_json=?", (json.dumps(supplied, ensure_ascii=False),))
    return supplied
