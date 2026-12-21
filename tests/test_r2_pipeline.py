#!/usr/bin/env python3
"""R2 正式流水線離線單元測試（零 API 呼叫、涵蓋 XY-cut、轉正續跑、OCR 分批解析重試、長文件分段翻譯與回填同步）。"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import closing

from PIL import Image

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from db import connect
from pipeline_batch_ocr import (
    OCR_PROMPT,
    build_ocr_batch_jsonl,
    default_ocr_run_name,
    load_all_pages,
    parse_ocr_output_jsonl,
    plan_ocr_batches,
    prompt_sha256,
    select_ocr_candidates,
)
from pipeline_batch_translate import (
    build_system_prompt,
    build_translate_batch_jsonl,
    build_translation_chunks,
    default_translate_run_name,
    load_documents_for_translation,
    load_merged_glossary_text,
    parse_translate_output_jsonl,
    plan_translate_batches,
    write_blank_page_translations,
)
from pipeline_prepare import prepare_dataset
from reading_order import deduplicate_blocks, sort_blocks_xy_cut
from run_pipeline import import_and_sync, pipeline_status


def _make_jpg(path: pathlib.Path, size: tuple[int, int] = (240, 320), color: tuple[int, int, int] = (240, 238, 230)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG", quality=85)


class TestR2PipelineOffline(unittest.TestCase):
    def test_xy_cut_four_column_spread_single_col_header_and_dedup(self) -> None:
        # 1. 模擬雙頁跨頁四欄印刷頁（含異常 reading_order=294 與右頁跨欄底部解密戳）
        four_col = [
            {"id": 1, "reading_order": 1, "block_type": "text", "bbox": [90, 70, 240, 230], "text": "C1-1"},
            {"id": 2, "reading_order": 12, "block_type": "text", "bbox": [90, 245, 240, 405], "text": "C2-1"},
            {"id": 3, "reading_order": 20, "block_type": "text", "bbox": [95, 580, 240, 740], "text": "C3-1"},
            {"id": 4, "reading_order": 28, "block_type": "text", "bbox": [95, 755, 240, 915], "text": "C4-1"},
            {"id": 5, "reading_order": 2, "block_type": "text", "bbox": [260, 70, 500, 230], "text": "C1-2"},
            {"id": 6, "reading_order": 294, "block_type": "text", "bbox": [260, 245, 500, 405], "text": "C2-2"},
            {"id": 7, "reading_order": 21, "block_type": "text", "bbox": [260, 580, 500, 740], "text": "C3-2"},
            {"id": 8, "reading_order": 29, "block_type": "text", "bbox": [260, 755, 500, 915], "text": "C4-2"},
            {"id": 9, "reading_order": 22, "block_type": "seal", "bbox": [910, 660, 980, 830], "text": "DECLASSIFIED"},
            # 完全重複區塊應被自動去重
            {"id": 10, "reading_order": 99, "block_type": "text", "bbox": [90, 70, 240, 230], "text": "C1-1"},
        ]
        deduped, removed = deduplicate_blocks(four_col)
        self.assertEqual(removed, 1)
        self.assertEqual(len(deduped), 9)

        ordered = sort_blocks_xy_cut(four_col)
        self.assertEqual(
            [b["text"] for b in ordered],
            ["C1-1", "C1-2", "C2-1", "C2-2", "C3-1", "C3-2", "C4-1", "C4-2", "DECLASSIFIED"],
        )
        self.assertEqual([b["reading_order"] for b in ordered], list(range(1, 10)))

        # 2. 模擬單欄外交電報頁（頂部居中頁碼 header ＋ 右上戳記 seal ＋ 內文段落）
        single_col = [
            {"id": 1, "reading_order": 1, "block_type": "header", "bbox": [33, 464, 43, 535], "text": "- 2 -"},
            {"id": 2, "reading_order": 2, "block_type": "seal", "bbox": [43, 638, 95, 882], "text": "CONFIDENTIAL"},
            {"id": 3, "reading_order": 3, "block_type": "paragraph_title", "bbox": [63, 151, 78, 255], "text": "I. Policy"},
            {"id": 4, "reading_order": 4, "block_type": "text", "bbox": [123, 212, 230, 900], "text": "Body paragraph."},
        ]
        ordered_single = sort_blocks_xy_cut(single_col)
        self.assertEqual(ordered_single[0]["text"], "- 2 -")
        self.assertEqual(ordered_single[-1]["text"], "Body paragraph.")

        # 3. 模擬逐列鍵值公文表頭（不應被誤切成左右兩直欄）
        kv_rows = [
            {"id": 1, "reading_order": 1, "block_type": "text", "bbox": [100, 80, 125, 220], "text": "TO:"},
            {"id": 2, "reading_order": 2, "block_type": "text", "bbox": [100, 300, 125, 800], "text": "K. Y. Yin"},
            {"id": 3, "reading_order": 3, "block_type": "text", "bbox": [160, 80, 185, 220], "text": "FROM:"},
            {"id": 4, "reading_order": 4, "block_type": "text", "bbox": [160, 300, 185, 800], "text": "Embassy"},
            {"id": 5, "reading_order": 5, "block_type": "text", "bbox": [220, 80, 245, 220], "text": "SUBJECT:"},
            {"id": 6, "reading_order": 6, "block_type": "text", "bbox": [220, 300, 245, 800], "text": "Sugar Quota"},
        ]
        ordered_kv = sort_blocks_xy_cut(kv_rows)
        self.assertEqual(
            [b["text"] for b in ordered_kv],
            ["TO:", "K. Y. Yin", "FROM:", "Embassy", "SUBJECT:", "Sugar Quota"],
        )

    def test_prepare_resume_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            media = root / "source"
            data_root = root / "data"
            for i in range(1, 5):
                _make_jpg(media / "RG469CTSF" / "01-19580925(RG469CTSF BOX231)" / f"p{i:02d}.jpg", color=(240 - i * 5, 235, 230))

            dry0 = prepare_dataset(media, data_root, rotation_mode="none", dry_run=True, verbose=False)
            self.assertTrue(dry0["dry_run"])
            self.assertFalse(dry0["db_exists"])
            self.assertEqual(dry0["media_images_found"], 4)

            r1 = prepare_dataset(media, data_root, rotation_mode="none", workers=2, verbose=False)
            self.assertEqual(r1["total_pages"], 4)
            self.assertEqual(r1["processed_ok"], 4)
            self.assertEqual(r1["failed"], 0)

            # 斷點續跑：第二輪不重複處理已完成頁
            r2 = prepare_dataset(media, data_root, rotation_mode="none", workers=2, verbose=False)
            self.assertEqual(r2["already_prepared"], 4)
            self.assertEqual(r2["processed_ok"], 0)

    def test_ocr_chunking_parse_retry_and_translate_long_doc_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            media = root / "source"
            data_root = root / "data"
            doc_dir = media / "1.SAJM" / "40-19621108(RG469CTSF BOX231)"
            # 建立 7 頁長文件（測試切段：設 max_pages_per_chunk=3 切成 3 段），第 7 頁模擬空白頁
            for i in range(1, 8):
                _make_jpg(doc_dir / f"page_{i:02d}.jpg", color=(250 - i * 3, 240, 230))

            prepare_dataset(media, data_root, rotation_mode="none", workers=2, verbose=False)
            db_path = data_root / "db" / "archive.sqlite"
            pages = load_all_pages(db_path)
            self.assertEqual(len(pages), 7)

            # --- 階段二 OCR 分批規劃與 JSONL 產生 ---
            ocr_run = default_ocr_run_name()
            ocr_dir = data_root / "raw_runs" / ocr_run
            manifest = {"stage": "ocr", "batches": []}
            sel = select_ocr_candidates(pages, data_root, ocr_dir, manifest)
            self.assertEqual(len(sel["selected"]), 7)

            batches = plan_ocr_batches(sel["selected"], data_root, max_pages_per_batch=3)
            self.assertEqual([b["page_count"] for b in batches], [3, 3, 1])

            req_jsonl = data_root / "raw_runs" / "test_ocr.jsonl"
            build_ocr_batch_jsonl(batches[0]["pages"], data_root, req_jsonl)
            req_lines = [json.loads(x) for x in req_jsonl.read_text(encoding="utf-8").splitlines() if x.strip()]
            self.assertEqual(len(req_lines), 3)
            self.assertEqual(req_lines[0]["key"], "page_0001")
            self.assertEqual(req_lines[0]["request"]["generationConfig"]["mediaResolution"], "MEDIA_RESOLUTION_HIGH")

            # 模擬 OCR 回傳：第 1 頁刻意給雙欄亂序，第 6 頁模擬 MAX_TOKENS 失敗，第 7 頁模擬空白頁
            pver = prompt_sha256(OCR_PROMPT)
            pages_by_key = {f"page_{p['id']:04d}": p for p in pages}
            out_lines = []
            for p in pages:
                pid = p["id"]
                if pid == 1:
                    blks = [
                        {"reading_order": 99, "block_type": "text", "box_2d": [100, 520, 400, 900], "text": "Right col paragraph about CUSA."},
                        {"reading_order": 1, "block_type": "text", "box_2d": [100, 80, 400, 480], "text": "Left col paragraph by K. Y. Yin."},
                    ]
                    finish = "STOP"
                elif pid == 6:
                    blks = [{"reading_order": 1, "block_type": "text", "box_2d": [100, 80, 200, 800], "text": "Truncated"}]
                    finish = "MAX_TOKENS"
                elif pid == 7:
                    blks = []
                    finish = "STOP"
                else:
                    blks = [
                        {"reading_order": 1, "block_type": "text", "box_2d": [100, 80, 220, 880], "text": f"Page {pid} text discussing CUSA aid."}
                    ]
                    finish = "STOP"
                out_lines.append(
                    json.dumps(
                        {
                            "key": f"page_{pid:04d}",
                            "response": {
                                "usageMetadata": {"promptTokenCount": 1400, "candidatesTokenCount": 500, "thoughtsTokenCount": 0},
                                "candidates": [{"finishReason": finish, "content": {"parts": [{"text": json.dumps({"blocks": blks})}]}}],
                            },
                        }
                    )
                )
            parse_res = parse_ocr_output_jsonl(
                "\n".join(out_lines).encode("utf-8"),
                pages_by_key,
                ocr_dir,
                model_id="gemini-3.8-flash",
                prompt_ver=pver,
                batch_id="ocr_b001",
                job_name="batches/test-1",
                apply_xy_cut=True,
            )
            self.assertEqual(parse_res["ok_pages"], 6)
            self.assertEqual(parse_res["error_pages"], 1)

            # 驗證第 1 頁已被 XY-cut 校正為左欄先於右欄
            p1_rec = json.loads((ocr_dir / "page_0001.json").read_text(encoding="utf-8"))
            self.assertEqual([b["text"] for b in p1_rec["blocks"]], ["Left col paragraph by K. Y. Yin.", "Right col paragraph about CUSA."])

            # 驗證斷點續跑與 --only-failed 只撈出第 6 頁
            sel_retry = select_ocr_candidates(pages, data_root, ocr_dir, manifest, only_failed=True)
            self.assertEqual([p["id"] for p in sel_retry["selected"]], [6])

            # 模擬第 6 頁重試成功
            retry_line = json.dumps(
                {
                    "key": "page_0006",
                    "response": {
                        "usageMetadata": {"promptTokenCount": 1400, "candidatesTokenCount": 500, "thoughtsTokenCount": 0},
                        "candidates": [
                            {
                                "finishReason": "STOP",
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "blocks": [
                                                        {
                                                            "reading_order": 1,
                                                            "block_type": "text",
                                                            "box_2d": [100, 80, 220, 880],
                                                            "text": "Page 6 recovered text.",
                                                        }
                                                    ]
                                                }
                                            )
                                        }
                                    ]
                                },
                            }
                        ],
                    },
                }
            )
            parse_ocr_output_jsonl(
                retry_line.encode("utf-8"),
                {"page_0006": pages_by_key["page_0006"]},
                ocr_dir,
                model_id="gemini-3.8-flash",
                prompt_ver=pver,
                batch_id="ocr_b002",
                job_name="batches/test-2",
                apply_xy_cut=True,
            )
            self.assertEqual(len(select_ocr_candidates(pages, data_root, ocr_dir, manifest, retry_failed=True)["selected"]), 0)

            # --- 階段三 長文件自動切段翻譯 ---
            trans_run = default_translate_run_name()
            trans_dir = data_root / "raw_runs" / trans_run
            glossary_text = load_merged_glossary_text(db_path, REPO_ROOT / "src" / "glossary_seed.json")
            self.assertIn("CUSA", glossary_text)
            sys_prompt = build_system_prompt(glossary_text)
            t_pver = prompt_sha256(sys_prompt)
            g_ver = prompt_sha256(glossary_text)

            docs, t_counts = load_documents_for_translation(db_path, ocr_dir, trans_dir)
            self.assertEqual(t_counts["blank_pages"], 1)
            self.assertEqual(t_counts["pending"], 6)

            blank_written = write_blank_page_translations(
                docs, trans_dir, model_id="gemini-3.8-flash", prompt_ver=t_pver, glossary_ver=g_ver
            )
            self.assertEqual(blank_written, 1)

            chunks = build_translation_chunks(docs, max_pages_per_chunk=3)
            self.assertEqual(len(chunks), 2)  # 6 個非空白頁切成 3+3 兩段
            self.assertEqual(chunks[0]["opening_context"], "")
            self.assertIn("Left col paragraph", chunks[1]["opening_context"])
            self.assertIn("Page 3", chunks[1]["preceding_context"])

            t_batches = plan_translate_batches(chunks, max_requests_per_batch=10)
            self.assertEqual(len(t_batches), 1)

            t_req_jsonl = data_root / "raw_runs" / "test_trans.jsonl"
            build_translate_batch_jsonl(chunks, glossary_text, t_req_jsonl)
            t_req_lines = [json.loads(x) for x in t_req_jsonl.read_text(encoding="utf-8").splitlines() if x.strip()]
            self.assertEqual([x["key"] for x in t_req_lines], ["doc_0001_p01", "doc_0001_p02"])

            # 模擬翻譯回傳 JSONL 並解析落地
            chunks_by_key = {c["chunk_key"]: c for c in chunks}
            t_out_lines = []
            for ch in chunks:
                translations = [{"uid": b["uid"], "text_zh": f"繁中譯文：{b['text_en']}"} for b in ch["blocks"]]
                t_out_lines.append(
                    json.dumps(
                        {
                            "key": ch["chunk_key"],
                            "response": {
                                "usageMetadata": {"promptTokenCount": 2500, "candidatesTokenCount": 900, "thoughtsTokenCount": 0},
                                "candidates": [
                                    {
                                        "finishReason": "STOP",
                                        "content": {"parts": [{"text": json.dumps({"translations": translations}, ensure_ascii=False)}]},
                                    }
                                ],
                            },
                        },
                        ensure_ascii=False,
                    )
                )
            t_res = parse_translate_output_jsonl(
                "\n".join(t_out_lines).encode("utf-8"),
                chunks_by_key,
                trans_dir,
                model_id="gemini-3.8-flash",
                prompt_ver=t_pver,
                glossary_ver=g_ver,
                batch_id="trans_b001",
                job_name="batches/trans-1",
            )
            self.assertEqual(t_res["ok_pages"], 6)
            self.assertEqual(t_res["error_pages"], 0)

            # --- 階段四 回填入庫 ＋ NARA 歸類 ＋ docs_md 同步 ---
            sync_res = import_and_sync(data_root)
            self.assertEqual(sync_res["import"]["imported_pages"], 7)
            self.assertEqual(sync_res["import"]["translated_pages"], 7)
            self.assertGreaterEqual(sync_res["nara_classify"]["classified"], 1)
            self.assertTrue((data_root / "docs_md" / "INDEX.md").is_file())

            # 檢查 status 總覽回報全部完成、剩餘待送 0 批
            st = pipeline_status(data_root)
            self.assertEqual(st["db"]["db_ocr_done"], 7)
            self.assertEqual(st["db"]["db_translate_done"], 7)
            self.assertEqual(st["stage2_ocr"]["planned_batches"], 0)
            self.assertEqual(st["stage3_translate"]["planned_batches"], 0)
            self.assertTrue(st["docs_md_ready"])

            with closing(connect(db_path)) as conn:
                zh_texts = [r[0] for r in conn.execute("SELECT text_zh FROM blocks WHERE page_id = 1 ORDER BY reading_order").fetchall()]
                self.assertEqual(
                    zh_texts,
                    ["繁中譯文：Left col paragraph by K. Y. Yin.", "繁中譯文：Right col paragraph about CUSA."],
                )

    def test_normalize_job_state_handles_enum_prefix(self) -> None:
        from enum import Enum
        from pipeline_batch_ocr import active_in_flight_page_ids, normalize_job_state
        from pipeline_batch_translate import active_in_flight_chunk_keys

        class FakeState(Enum):
            JOB_STATE_SUCCEEDED = "JOB_STATE_SUCCEEDED"
            JOB_STATE_PENDING = "JOB_STATE_PENDING"

        self.assertEqual(normalize_job_state("JobState.JOB_STATE_SUCCEEDED"), "JOB_STATE_SUCCEEDED")
        self.assertEqual(normalize_job_state("JOB_STATE_FAILED"), "JOB_STATE_FAILED")
        self.assertEqual(normalize_job_state(FakeState.JOB_STATE_SUCCEEDED), "JOB_STATE_SUCCEEDED")
        self.assertEqual(normalize_job_state(FakeState.JOB_STATE_PENDING), "JOB_STATE_PENDING")

        ocr_manifest = {
            "batches": [
                {"state": "JobState.JOB_STATE_SUCCEEDED", "downloaded": False, "page_ids": [1, 2]},
                {"state": "JobState.JOB_STATE_RUNNING", "downloaded": False, "page_ids": [3]},
            ]
        }
        in_flight, active, _ = active_in_flight_page_ids(ocr_manifest)
        self.assertEqual(in_flight, {3})
        self.assertEqual(active, 1)

        trans_manifest = {
            "batches": [
                {"state": "JobState.JOB_STATE_SUCCEEDED", "downloaded": False, "chunk_keys": ["doc_1_p1"]},
                {"state": "JobState.JOB_STATE_PENDING", "downloaded": False, "chunk_keys": ["doc_2_p1"]},
            ]
        }
        t_in_flight, t_active, _ = active_in_flight_chunk_keys(trans_manifest)
        self.assertEqual(t_in_flight, {"doc_2_p1"})
        self.assertEqual(t_active, 1)


if __name__ == "__main__":
    unittest.main()
