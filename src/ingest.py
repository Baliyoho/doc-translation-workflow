#!/usr/bin/env python3
"""方案 3-2 入庫掃描器：唯讀掃描媒體目錄，建立 Document、tags 與 pages。"""
from __future__ import annotations

import argparse
import collections
import hashlib
import pathlib
import re
import struct

from contextlib import closing
from portability import backup, configure, validate_relative
from db import attach_folder_path, connect

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
DATE_PREFIX_RE = re.compile(r"^(\d{4,8})[-_]")
DUP_NAME_RE = re.compile(r"\s*\(\d+\)(?=\.[^.]+$)", re.IGNORECASE)


def natural_sort_key(name: str) -> list[int | str]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", name)]


def image_dimensions(path: pathlib.Path) -> tuple[int, int]:
    """快速讀取 JPEG 寬高，非 JPEG 或解析失敗退回 Pillow。"""
    if path.suffix.lower() in (".jpg", ".jpeg"):
        with open(path, "rb") as fh:
            data = fh.read(65536)
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return w, h
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2 : i + 4])[0]
            i += 2 + length
    from PIL import Image

    with Image.open(path) as im:
        return im.size


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_tag(conn, name: str) -> int:
    conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
    return conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()["id"]


def ingest_directory(
    media_root: pathlib.Path,
    db_path: pathlib.Path,
    *,
    enable_prefix_split: bool | None = None,
    profile_path: pathlib.Path | None = None,
) -> dict:
    """唯讀掃描 media_root，依方案 3-2 寫入 documents / tags / pages。"""
    media_root = media_root.resolve()
    with closing(connect(db_path)) as conn, conn:
        if conn.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
            backup(conn, db_path, "pre-ingest")
        profile = configure(conn, profile_path)
        if enable_prefix_split is None:
            enable_prefix_split = profile.get("prefix_split", True)
        return _scan(conn, media_root, enable_prefix_split, profile)


def _scan(conn, media_root, enable_prefix_split, profile):

    leaf_map: dict[pathlib.Path, list[pathlib.Path]] = collections.defaultdict(list)
    for p in media_root.rglob("*"):
        if p.is_file() and p.name != ".DS_Store" and p.suffix.lower() in IMAGE_EXTS:
            leaf_map[p.parent].append(p)

    stats = {
        "leaf_folders": len(leaf_map),
        "documents": 0,
        "split_folders": 0,
        "pages": 0,
        "duplicate_flagged": 0,
        "tags": 0,
    }

    for folder in sorted(leaf_map, key=lambda d: natural_sort_key(d.relative_to(media_root).as_posix())):
        files = sorted(leaf_map[folder], key=lambda p: natural_sort_key(p.name))
        rel_dir = folder.relative_to(media_root)
        parts = rel_dir.parts
        collection = profile.get("collection") or (parts[0] if parts else media_root.name)
        if not parts:
            existing = conn.execute("SELECT collection FROM documents WHERE source_rel_path='.' LIMIT 1").fetchone()
            if existing:
                collection = existing[0]
        parent_tags = list(parts[:-1]) if len(parts) > 1 else []
        leaf_name = parts[-1] if parts else collection

        # 檢查是否為多日期前綴資料夾（方案 3-2）
        grouped: dict[str, list[pathlib.Path]] = collections.defaultdict(list)
        if enable_prefix_split:
            date_prefixes = set()
            for f in files:
                m = DATE_PREFIX_RE.match(f.name)
                if m:
                    date_prefixes.add(m.group(1))
            if len(date_prefixes) >= 2:
                stats["split_folders"] += 1
                for f in files:
                    m = DATE_PREFIX_RE.match(f.name)
                    key = m.group(1) if m else "__unprefixed__"
                    grouped[key].append(f)
            else:
                grouped[""] = files
        else:
            grouped[""] = files

        for group_key in sorted(grouped, key=lambda k: (k == "__unprefixed__", natural_sort_key(k))):
            g_files = grouped[group_key]
            if group_key == "":
                title = leaf_name
                doc_tags = parent_tags
            elif group_key == "__unprefixed__":
                title = f"{leaf_name} / 未分組"
                doc_tags = parent_tags + [leaf_name]
            else:
                title = f"{leaf_name} / {group_key}"
                doc_tags = parent_tags + [leaf_name]

            source_rel_path = rel_dir.as_posix()
            conn.execute(
                """
                INSERT INTO documents (title, collection, source_rel_path, group_key, page_count)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(collection, source_rel_path, group_key) DO UPDATE SET
                    title = excluded.title,
                    page_count = excluded.page_count,
                    updated_at = datetime('now')
                """,
                (title, collection, source_rel_path, group_key, len(g_files)),
            )
            doc_id = conn.execute(
                "SELECT id FROM documents WHERE collection=? AND source_rel_path=? AND group_key=?",
                (collection, source_rel_path, group_key),
            ).fetchone()["id"]
            stats["documents"] += 1

            attach_folder_path(conn, doc_id, doc_tags, source="folder")

            for idx, fpath in enumerate(g_files, start=1):
                rel_media = validate_relative(fpath.relative_to(media_root).as_posix())
                fpath.resolve().relative_to(media_root)
                w, h = image_dimensions(fpath)
                digest = sha256_file(fpath)
                dup = 1 if DUP_NAME_RE.search(fpath.name) else 0
                if dup:
                    stats["duplicate_flagged"] += 1
                conn.execute(
                    """
                    INSERT INTO pages (document_id, page_index, media_rel_path, sha256, width, height, duplicate_flag)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(media_rel_path) DO UPDATE SET
                        document_id = excluded.document_id,
                        page_index = excluded.page_index,
                        sha256 = excluded.sha256,
                        width = excluded.width,
                        height = excluded.height,
                        duplicate_flag = excluded.duplicate_flag,
                        updated_at = datetime('now')
                    """,
                    (doc_id, idx, rel_media, digest, w, h, dup),
                )
                stats["pages"] += 1

    stats["tags"] = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="方案 3-2 入庫掃描器（唯讀）")
    parser.add_argument("--media-root", required=True, type=pathlib.Path)
    parser.add_argument("--db", required=True, type=pathlib.Path)
    parser.add_argument("--no-prefix-split", action="store_true", help="關閉多日期前綴自動拆份（退回方案 3-1）")
    parser.add_argument("--profile", type=pathlib.Path)
    args = parser.parse_args()
    stats = ingest_directory(args.media_root, args.db, enable_prefix_split=False if args.no_prefix_split else None, profile_path=args.profile)
    for k, v in stats.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
