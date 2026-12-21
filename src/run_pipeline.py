#!/usr/bin/env python3
"""R2 正式標準流水線統一入口（方案 B：轉正 → 分批 Gemini 3.8 Flash OCR → 分段翻譯 → 入庫＋NARA 歸類＋docs_md 同步）。

常用指令範例：
  1. 檢視進度與預估費用（零費用）：
     python -X utf8 src/run_pipeline.py status --data-root data/nara_full
  2. 階段一（Mac mini 上執行全量入庫與 Vision 轉正 WebP，零 API 費用）：
     python -X utf8 src/run_pipeline.py prepare --media-root source --data-root data/nara_full --workers 4
  3. 階段二（預覽分批計畫與費用，預設 dry-run 不呼叫 API）：
     python -X utf8 src/run_pipeline.py ocr --data-root data/nara_full --dry-run
     # 先送第 1 批試水溫：
     python -X utf8 src/run_pipeline.py ocr --data-root data/nara_full --submit --max-batches 1
     # 輪詢下載結果：
     python -X utf8 src/run_pipeline.py ocr --data-root data/nara_full --poll --wait
  4. 階段三（長文件自動切段翻譯，先 dry-run 檢查）：
     python -X utf8 src/run_pipeline.py translate --data-root data/nara_full --dry-run
  5. 回填入庫、NARA 自動歸類並同步 docs_md/（零 API 費用）：
     python -X utf8 src/run_pipeline.py import --data-root data/nara_full
"""
from __future__ import annotations

import argparse
import json
import pathlib
import platform
import sys
from contextlib import closing
from typing import Any

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import connect
from export_md import export_docs_md
from import_raw_runs import import_raw_runs
from nara_classify import populate_nara_tags
from pipeline_batch_ocr import (
    DEFAULT_MODEL,
    default_ocr_run_name,
    run_ocr_pipeline,
)
from pipeline_batch_translate import (
    default_translate_run_name,
    run_translate_pipeline,
)
from pipeline_prepare import prepare_dataset

REPO_ROOT = _SRC_DIR.parent


def pipeline_status(
    data_root: pathlib.Path,
    *,
    model_id: str = DEFAULT_MODEL,
    ocr_run_name: str | None = None,
    translate_run_name: str | None = None,
    glossary_seed: pathlib.Path | None = REPO_ROOT / "src" / "glossary_seed.json",
    twd_rate: float = 32.5,
) -> dict[str, Any]:
    """彙整指定資料目錄的各階段完成度與預估剩餘費用（完全離線、零 API 呼叫）。"""
    data_root = data_root.resolve()
    db_path = data_root / "db" / "archive.sqlite"
    if not db_path.is_file():
        return {"data_root": str(data_root), "db_exists": False}

    with closing(connect(db_path)) as conn:
        db_stats = {
            "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            "pages": conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
            "pages_with_cache": conn.execute("SELECT COUNT(*) FROM pages WHERE cache_rel_path != ''").fetchone()[0],
            "pages_with_error": conn.execute("SELECT COUNT(*) FROM pages WHERE error_message != ''").fetchone()[0],
            "db_ocr_done": conn.execute("SELECT COUNT(*) FROM pages WHERE ocr_status = 'ocr_done'").fetchone()[0],
            "db_translate_done": conn.execute("SELECT COUNT(*) FROM pages WHERE translate_status = 'translate_done'").fetchone()[0],
            "blocks": conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0],
            "edited_blocks": conn.execute("SELECT COUNT(*) FROM blocks WHERE text_zh_edited IS NOT NULL AND text_zh_edited != ''").fetchone()[0],
            "nara_tagged_docs": conn.execute(
                """
                SELECT COUNT(DISTINCT dt.document_id)
                FROM document_tags dt
                JOIN tags t ON t.id = dt.tag_id
                WHERE dt.removed = 0 AND t.kind = 'nara'
                """
            ).fetchone()[0],
            "glossary_terms": conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0],
        }

    ocr_preview = run_ocr_pipeline(
        data_root,
        model_id=model_id,
        ocr_run_name=ocr_run_name,
        dry_run=True,
        twd_rate=twd_rate,
    )
    trans_preview = run_translate_pipeline(
        data_root,
        model_id=model_id,
        ocr_run_name=ocr_run_name,
        translate_run_name=translate_run_name,
        glossary_seed=glossary_seed,
        dry_run=True,
        twd_rate=twd_rate,
    )

    return {
        "data_root": str(data_root),
        "db_exists": True,
        "db": db_stats,
        "stage2_ocr": {
            "run_name": ocr_preview["ocr_run_name"],
            "counts": ocr_preview["counts"],
            "active_jobs": ocr_preview["active_jobs"],
            "planned_batches": len(ocr_preview["planned_batches"]),
            "est_remaining_usd": ocr_preview["est_cost_usd"],
            "est_remaining_twd": ocr_preview["est_cost_twd"],
        },
        "stage3_translate": {
            "run_name": trans_preview["translate_run_name"],
            "counts": trans_preview["counts"],
            "total_chunks": trans_preview["total_chunks"],
            "multi_part_docs": trans_preview["multi_part_docs"],
            "active_jobs": trans_preview["active_jobs"],
            "planned_batches": len(trans_preview["planned_batches"]),
            "est_remaining_usd": trans_preview["est_cost_usd"],
            "est_remaining_twd": trans_preview["est_cost_twd"],
        },
        "docs_md_ready": (data_root / "docs_md" / "INDEX.md").is_file(),
    }


def import_and_sync(
    data_root: pathlib.Path,
    *,
    model_id: str = DEFAULT_MODEL,
    ocr_run_name: str | None = None,
    translate_run_name: str | None = None,
    glossary_seed: pathlib.Path | None = REPO_ROOT / "src" / "glossary_seed.json",
    run_nara_classify: bool = True,
    do_export_md: bool = True,
) -> dict[str, Any]:
    """將 raw_runs/ 底稿回填至 SQLite、自動推斷 NARA 分類（保護人工／已核實紀錄）並同步匯出 docs_md/。"""
    data_root = data_root.resolve()
    db_path = data_root / "db" / "archive.sqlite"
    ocr_name = ocr_run_name or default_ocr_run_name(model_id)
    trans_name = translate_run_name or default_translate_run_name(model_id)

    imp_res = import_raw_runs(
        data_root,
        ocr_run_name=ocr_name,
        translate_run_name=trans_name,
        glossary_seed=glossary_seed,
        do_export_md=False,
    )
    nara_res: dict[str, Any] = {}
    if run_nara_classify:
        nara_res = populate_nara_tags(db_path, docs_md_dir=None, reset_auto=False)
        # 避免回傳過長明細，保留統計摘要
        nara_res = {k: v for k, v in nara_res.items() if k != "details"}

    md_res: dict[str, Any] = {}
    if do_export_md:
        md_res = export_docs_md(db_path, data_root / "docs_md")

    return {
        "import": imp_res,
        "nara_classify": nara_res,
        "docs_md": md_res,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="R2 正式文檔翻譯流水線 CLI（方案 B）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # status
    p_st = sub.add_parser("status", help="檢視各階段進度與預估剩餘費用（離線零費用）")
    p_st.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    p_st.add_argument("--model", default=DEFAULT_MODEL)
    p_st.add_argument("--ocr-run", default=None)
    p_st.add_argument("--translate-run", default=None)
    p_st.add_argument("--glossary-seed", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")

    # prepare
    p_pr = sub.add_parser("prepare", help="階段一：方案 3-2 入庫 ＋ 轉正 WebP 快取（支援斷點續跑）")
    p_pr.add_argument("--media-root", type=pathlib.Path, default=REPO_ROOT / "source")
    p_pr.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    p_pr.add_argument("--rotation-mode", choices=["vision", "none"], default="vision" if platform.system() == "Darwin" else "none")
    p_pr.add_argument("--workers", type=int, default=4)
    p_pr.add_argument("--max-dim", type=int, default=1800)
    p_pr.add_argument("--quality", type=int, default=80)
    p_pr.add_argument("--limit", type=int, default=None)
    p_pr.add_argument("--force", action="store_true")
    p_pr.add_argument("--skip-ingest", action="store_true")
    p_pr.add_argument("--dry-run", action="store_true")
    p_pr.add_argument("--profile", type=pathlib.Path, default=None)
    p_pr.add_argument("--no-prefix-split", action="store_true")

    # ocr
    p_ocr = sub.add_parser("ocr", help="階段二：分批 Gemini 3.8 Flash OCR Batch（預設 dry-run）")
    p_ocr.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    p_ocr.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    p_ocr.add_argument("--model", default=DEFAULT_MODEL)
    p_ocr.add_argument("--ocr-run", default=None)
    p_ocr.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    p_ocr.add_argument("--max-pages-per-batch", type=int, default=350)
    p_ocr.add_argument("--max-jsonl-mb", type=float, default=180.0)
    p_ocr.add_argument("--max-est-tokens-per-batch", type=int, default=600_000)
    p_ocr.add_argument("--max-enqueued-tokens", type=int, default=2_200_000)
    p_ocr.add_argument("--max-active-jobs", type=int, default=3)
    p_ocr.add_argument("--max-batches", type=int, default=None)
    p_ocr.add_argument("--limit", type=int, default=None)
    p_ocr.add_argument("--retry-failed", action="store_true")
    p_ocr.add_argument("--only-failed", action="store_true")
    p_ocr.add_argument("--force", action="store_true")
    p_ocr.add_argument("--no-xy-cut", action="store_true")
    p_ocr.add_argument("--submit", action="store_true")
    p_ocr.add_argument("--poll", action="store_true")
    p_ocr.add_argument("--wait", action="store_true")
    p_ocr.add_argument("--poll-interval", type=int, default=30)
    p_ocr.add_argument("--dry-run", action="store_true")

    # translate
    p_tr = sub.add_parser("translate", help="階段三：長文件自動切段翻譯 Batch（預設 dry-run）")
    p_tr.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    p_tr.add_argument("--env-file", type=pathlib.Path, default=REPO_ROOT / ".env")
    p_tr.add_argument("--model", default=DEFAULT_MODEL)
    p_tr.add_argument("--ocr-run", default=None)
    p_tr.add_argument("--translate-run", default=None)
    p_tr.add_argument("--glossary-seed", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")
    p_tr.add_argument("--thinking-level", default="LOW", choices=["MINIMAL", "LOW", "MEDIUM", "HIGH"])
    p_tr.add_argument("--max-pages-per-chunk", type=int, default=20)
    p_tr.add_argument("--max-blocks-per-chunk", type=int, default=220)
    p_tr.add_argument("--max-chars-per-chunk", type=int, default=45_000)
    p_tr.add_argument("--max-requests-per-batch", type=int, default=80)
    p_tr.add_argument("--max-est-tokens-per-batch", type=int, default=600_000)
    p_tr.add_argument("--max-enqueued-tokens", type=int, default=2_200_000)
    p_tr.add_argument("--max-active-jobs", type=int, default=3)
    p_tr.add_argument("--max-batches", type=int, default=None)
    p_tr.add_argument("--retry-failed", action="store_true")
    p_tr.add_argument("--only-failed", action="store_true")
    p_tr.add_argument("--force", action="store_true")
    p_tr.add_argument("--submit", action="store_true")
    p_tr.add_argument("--poll", action="store_true")
    p_tr.add_argument("--wait", action="store_true")
    p_tr.add_argument("--poll-interval", type=int, default=20)
    p_tr.add_argument("--dry-run", action="store_true")

    # import
    p_imp = sub.add_parser("import", help="回填 raw_runs 至 SQLite、推斷 NARA 分類並同步 docs_md/")
    p_imp.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "data" / "nara_full")
    p_imp.add_argument("--model", default=DEFAULT_MODEL)
    p_imp.add_argument("--ocr-run", default=None)
    p_imp.add_argument("--translate-run", default=None)
    p_imp.add_argument("--glossary-seed", type=pathlib.Path, default=REPO_ROOT / "src" / "glossary_seed.json")
    p_imp.add_argument("--skip-nara", action="store_true")
    p_imp.add_argument("--no-export-md", action="store_true")

    args = parser.parse_args()
    if args.cmd == "status":
        res = pipeline_status(
            args.data_root,
            model_id=args.model,
            ocr_run_name=args.ocr_run,
            translate_run_name=args.translate_run,
            glossary_seed=args.glossary_seed,
        )
    elif args.cmd == "prepare":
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
    elif args.cmd == "ocr":
        res = run_ocr_pipeline(
            args.data_root,
            env_path=args.env_file,
            model_id=args.model,
            ocr_run_name=args.ocr_run,
            thinking_level=args.thinking_level,
            max_pages_per_batch=args.max_pages_per_batch,
            max_jsonl_mb=args.max_jsonl_mb,
            max_est_tokens_per_batch=args.max_est_tokens_per_batch,
            max_enqueued_tokens=args.max_enqueued_tokens,
            max_active_jobs=args.max_active_jobs,
            max_batches=args.max_batches,
            limit=args.limit,
            retry_failed=args.retry_failed,
            only_failed=args.only_failed,
            force=args.force,
            apply_xy_cut=not args.no_xy_cut,
            submit=args.submit,
            poll=args.poll,
            wait=args.wait,
            poll_interval=args.poll_interval,
            dry_run=args.dry_run,
        )
    elif args.cmd == "translate":
        res = run_translate_pipeline(
            args.data_root,
            env_path=args.env_file,
            model_id=args.model,
            ocr_run_name=args.ocr_run,
            translate_run_name=args.translate_run,
            glossary_seed=args.glossary_seed,
            thinking_level=args.thinking_level,
            max_pages_per_chunk=args.max_pages_per_chunk,
            max_blocks_per_chunk=args.max_blocks_per_chunk,
            max_chars_per_chunk=args.max_chars_per_chunk,
            max_requests_per_batch=args.max_requests_per_batch,
            max_est_tokens_per_batch=args.max_est_tokens_per_batch,
            max_enqueued_tokens=args.max_enqueued_tokens,
            max_active_jobs=args.max_active_jobs,
            max_batches=args.max_batches,
            retry_failed=args.retry_failed,
            only_failed=args.only_failed,
            force=args.force,
            submit=args.submit,
            poll=args.poll,
            wait=args.wait,
            poll_interval=args.poll_interval,
            dry_run=args.dry_run,
        )
    else:
        res = import_and_sync(
            args.data_root,
            model_id=args.model,
            ocr_run_name=args.ocr_run,
            translate_run_name=args.translate_run,
            glossary_seed=args.glossary_seed,
            run_nara_classify=not args.skip_nara,
            do_export_md=not args.no_export_md,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
