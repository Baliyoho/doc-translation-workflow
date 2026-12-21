#!/usr/bin/env python3
"""R2 階段一：全量正式入庫（方案 3-2）＋ macOS Vision 自動轉正 ＋ 轉正 WebP 快取（支援斷點續跑）。

特色：
- `source/` 嚴格唯讀不動；所有產物寫入獨立的 `--data-root`（建議 `data/nara_full`）。
- 支援斷點續跑：已有 WebP 快取且來源 `sha256` 一致的頁面自動跳過，並定期批次提交 SQLite。
- 單頁壞圖不中斷全量流程：錯誤寫入 `pages.error_message` 與 `raw_runs/prepare_errors.json`。
- 跨平台可測：macOS 預設走 `src/vision_ocr.swift` 四方向轉正；測試或非 macOS 環境可指定 `--rotation-mode none`。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import platform
import subprocess
import sys
import time
from contextlib import closing
from typing import Any

from PIL import Image

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import connect
from ingest import ingest_directory

REPO_ROOT = _SRC_DIR.parent


def ensure_vision_binary(bin_path: pathlib.Path | None = None) -> pathlib.Path:
    """編譯（或沿用已編譯之）`src/vision_ocr.swift` 執行檔（限 macOS）。"""
    if platform.system() != "Darwin":
        raise RuntimeError("macOS Vision 自動轉正僅支援在 macOS 上執行；離線測試請改用 --rotation-mode none")
    target = bin_path or (REPO_ROOT / "tmp" / "vision_ocr")
    src_path = REPO_ROOT / "src" / "vision_ocr.swift"
    if not target.exists() or src_path.stat().st_mtime > target.stat().st_mtime:
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["swiftc", "-O", str(src_path), "-o", str(target)], check=True)
    return target


def make_webp_preview(
    src_path: pathlib.Path,
    dst_path: pathlib.Path,
    rotation_cw: int,
    *,
    max_dim: int = 1800,
    quality: int = 80,
) -> tuple[int, int, int]:
    """依順時針旋轉角度轉正並輸出輕量 WebP 閱讀圖（不修改原圖，不套用 EXIF 以與 Swift 原始像素一致）。"""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst_path.with_suffix(".webp.tmp")
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        rot = ((rotation_cw % 360) + 360) % 360
        if rot == 90:
            im = im.transpose(Image.Transpose.ROTATE_270)
        elif rot == 180:
            im = im.transpose(Image.Transpose.ROTATE_180)
        elif rot == 270:
            im = im.transpose(Image.Transpose.ROTATE_90)
        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        w, h = im.size
        im.save(tmp_path, format="WEBP", quality=quality, method=4)
    tmp_path.replace(dst_path)
    return w, h, dst_path.stat().st_size


def _is_page_prepared(page: dict[str, Any], data_root: pathlib.Path, orient_dir: pathlib.Path) -> bool:
    cache_rel = str(page.get("cache_rel_path") or "").strip()
    if not cache_rel:
        return False
    cache_path = data_root / cache_rel
    if not cache_path.is_file() or cache_path.stat().st_size <= 0:
        return False
    orient_file = orient_dir / f"page_{page['id']:04d}.json"
    if orient_file.is_file():
        try:
            meta = json.loads(orient_file.read_text(encoding="utf-8"))
            if meta.get("sha256") and meta.get("sha256") != page["sha256"]:
                return False
        except Exception:
            return False
    return True


def _prepare_single_page(
    page: dict[str, Any],
    *,
    media_root: pathlib.Path,
    data_root: pathlib.Path,
    orient_dir: pathlib.Path,
    rotation_mode: str,
    vision_bin: pathlib.Path | None,
    max_dim: int,
    quality: int,
) -> dict[str, Any]:
    pid = int(page["id"])
    src_path = media_root / page["media_rel_path"]
    if not src_path.is_file():
        return {"page_id": pid, "ok": False, "error": f"找不到原圖：{src_path}"}

    t0 = time.monotonic()
    try:
        orient_meta: dict[str, Any]
        if rotation_mode == "vision":
            assert vision_bin is not None
            out = subprocess.check_output([str(vision_bin), str(src_path)], text=True, timeout=120)
            vdata = json.loads(out)
            rot_cw = int(vdata.get("rotation_cw", 0))
            avg_conf = vdata.get("avg_confidence")
            orient_meta = {
                "page_id": pid,
                "page_uid": page.get("page_uid", ""),
                "sha256": page["sha256"],
                "rotation_mode": "vision",
                "rotation_cw": rot_cw,
                "raw_width": vdata.get("raw_width"),
                "raw_height": vdata.get("raw_height"),
                "rotated_width": vdata.get("rotated_width"),
                "rotated_height": vdata.get("rotated_height"),
                "orientation_scores": vdata.get("orientation_scores") or {},
                "line_count": vdata.get("line_count", 0),
                "char_count": vdata.get("char_count", 0),
                "avg_confidence": avg_conf,
                "elapsed_ms": vdata.get("elapsed_ms", 0),
            }
        else:
            rot_cw = 0
            avg_conf = None
            orient_meta = {
                "page_id": pid,
                "page_uid": page.get("page_uid", ""),
                "sha256": page["sha256"],
                "rotation_mode": "none",
                "rotation_cw": 0,
            }

        cache_rel = f"cache/page_{pid:04d}.webp"
        cw, ch, csize = make_webp_preview(
            src_path,
            data_root / cache_rel,
            rot_cw,
            max_dim=max_dim,
            quality=quality,
        )
        orient_meta["cache_rel_path"] = cache_rel
        orient_meta["cache_width"] = cw
        orient_meta["cache_height"] = ch
        orient_meta["cache_bytes"] = csize
        orient_meta["total_ms"] = int((time.monotonic() - t0) * 1000)

        orient_dir.mkdir(parents=True, exist_ok=True)
        (orient_dir / f"page_{pid:04d}.json").write_text(
            json.dumps(orient_meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return {
            "page_id": pid,
            "ok": True,
            "rotation_cw": rot_cw,
            "cache_rel_path": cache_rel,
            "width": cw,
            "height": ch,
            "cache_bytes": csize,
            "avg_confidence": avg_conf,
        }
    except Exception as exc:
        return {"page_id": pid, "ok": False, "error": f"{type(exc).__name__}: {exc}"}


def prepare_dataset(
    media_root: pathlib.Path,
    data_root: pathlib.Path,
    *,
    rotation_mode: str = "vision",
    workers: int = 4,
    max_dim: int = 1800,
    quality: int = 80,
    limit: int | None = None,
    force: bool = False,
    skip_ingest: bool = False,
    dry_run: bool = False,
    profile_path: pathlib.Path | None = None,
    enable_prefix_split: bool | None = None,
    commit_every: int = 50,
    verbose: bool = True,
) -> dict[str, Any]:
    """執行階段一：入庫（方案 3-2）＋轉正＋WebP 快取（具斷點續跑）。"""
    media_root = media_root.resolve()
    data_root = data_root.resolve()
    db_path = data_root / "db" / "archive.sqlite"
    orient_dir = data_root / "raw_runs" / "vision_orient"

    ingest_stats: dict[str, Any] = {}
    if not skip_ingest:
        if dry_run and not db_path.exists():
            # dry_run 且尚未建庫：僅估算磁碟圖檔數量，不寫檔
            from ingest import IMAGE_EXTS

            img_cnt = sum(
                1 for p in media_root.rglob("*") if p.is_file() and p.name != ".DS_Store" and p.suffix.lower() in IMAGE_EXTS
            )
            return {
                "dry_run": True,
                "db_exists": False,
                "media_images_found": img_cnt,
                "rotation_mode": rotation_mode,
                "note": "資料庫尚未建立；正式執行將依方案 3-2 入庫並為所有圖檔產出轉正 WebP 快取。",
            }
        if not dry_run:
            ingest_stats = ingest_directory(
                media_root,
                db_path,
                enable_prefix_split=enable_prefix_split,
                profile_path=profile_path,
            )

    with closing(connect(db_path)) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, page_uid, document_id, page_index, media_rel_path, cache_rel_path, sha256, rotation FROM pages ORDER BY id"
            ).fetchall()
        ]

    already_done = 0
    todo: list[dict[str, Any]] = []
    for p in rows:
        if not force and _is_page_prepared(p, data_root, orient_dir):
            already_done += 1
        else:
            todo.append(p)
    if limit is not None:
        todo = todo[:limit]

    if dry_run:
        return {
            "dry_run": True,
            "db_exists": True,
            "total_pages": len(rows),
            "already_prepared": already_done,
            "todo_pages": len(todo),
            "rotation_mode": rotation_mode,
            "estimated_minutes_mac_vision": round((len(todo) * 0.16) / 60.0, 1) if rotation_mode == "vision" else 0.0,
        }

    vision_bin = ensure_vision_binary() if (rotation_mode == "vision" and todo) else None
    t_start = time.monotonic()
    ok_count = 0
    errors: list[dict[str, Any]] = []
    total_cache_bytes = 0
    rot_counts: dict[int, int] = {0: 0, 90: 0, 180: 0, 270: 0}

    with closing(connect(db_path)) as conn:
        pending_updates = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [
                pool.submit(
                    _prepare_single_page,
                    p,
                    media_root=media_root,
                    data_root=data_root,
                    orient_dir=orient_dir,
                    rotation_mode=rotation_mode,
                    vision_bin=vision_bin,
                    max_dim=max_dim,
                    quality=quality,
                )
                for p in todo
            ]
            for idx, fut in enumerate(concurrent.futures.as_completed(futs), start=1):
                res = fut.result()
                if res["ok"]:
                    ok_count += 1
                    rot = int(res["rotation_cw"])
                    rot_counts[rot] = rot_counts.get(rot, 0) + 1
                    total_cache_bytes += int(res["cache_bytes"])
                    conn.execute(
                        """
                        UPDATE pages
                        SET cache_rel_path = ?,
                            rotation = ?,
                            avg_confidence = COALESCE(?, avg_confidence),
                            error_message = '',
                            updated_at = datetime('now')
                        WHERE id = ?
                        """,
                        (res["cache_rel_path"], rot, res["avg_confidence"], res["page_id"]),
                    )
                else:
                    errors.append({"page_id": res["page_id"], "error": res["error"]})
                    conn.execute(
                        "UPDATE pages SET error_message = ?, updated_at = datetime('now') WHERE id = ?",
                        (res["error"][:500], res["page_id"]),
                    )
                pending_updates += 1
                if pending_updates >= commit_every:
                    conn.commit()
                    pending_updates = 0
                if verbose and (idx % 100 == 0 or idx == len(todo)):
                    elapsed = time.monotonic() - t_start
                    rate = idx / elapsed if elapsed > 0 else 0.0
                    print(
                        f"[prepare] {idx}/{len(todo)}（成功 {ok_count}、失敗 {len(errors)}，{rate:.1f} 頁/秒）",
                        flush=True,
                    )
        if pending_updates:
            conn.commit()

    if errors:
        err_path = data_root / "raw_runs" / "prepare_errors.json"
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(json.dumps(errors, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ingest": ingest_stats,
        "total_pages": len(rows),
        "already_prepared": already_done,
        "processed_ok": ok_count,
        "failed": len(errors),
        "rotation_counts": rot_counts,
        "cache_mb_written": round(total_cache_bytes / (1024 * 1024), 2),
        "elapsed_sec": round(time.monotonic() - t_start, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="R2 階段一：全量入庫（方案 3-2）＋轉正 WebP 快取（斷點續跑）")
    parser.add_argument("--media-root", type=pathlib.Path, default=REPO_ROOT / "source")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    parser.add_argument(
        "--rotation-mode",
        choices=["vision", "none"],
        default="vision" if platform.system() == "Darwin" else "none",
        help="macOS 預設使用 Vision 四方向自動轉正；非 macOS 或離線測試可用 none",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-dim", type=int, default=1800)
    parser.add_argument("--quality", type=int, default=80)
    parser.add_argument("--limit", type=int, default=None, help="僅處理前 N 頁（試跑／除錯用）")
    parser.add_argument("--force", action="store_true", help="忽略既有快取，全部重新轉正")
    parser.add_argument("--skip-ingest", action="store_true", help="跳過重掃媒體目錄，只補跑尚未轉正頁面")
    parser.add_argument("--dry-run", action="store_true", help="僅檢視待處理頁數與預估時間，不寫檔")
    parser.add_argument("--profile", type=pathlib.Path, default=None, help="外部典藏設定 JSON")
    parser.add_argument("--no-prefix-split", action="store_true", help="停用日期前綴切分")
    args = parser.parse_args()

    res = prepare_dataset(
        args.media_root,
        args.data_root,
        rotation_mode=args.rotation_mode,
        workers=args.workers,
        max_dim=args.max_dim,
        quality=args.quality,
        limit=args.limit,
        force=args.force,
        skip_ingest=args.skip_ingest,
        dry_run=args.dry_run,
        profile_path=args.profile,
        enable_prefix_split=False if args.no_prefix_split else None,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
