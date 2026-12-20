#!/usr/bin/env python3
"""NARA 層級分類標籤推斷、入庫與 API 回傳測試。"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from db import compute_nara_tag_tree, connect
from nara_classify import infer_nara_classification, populate_nara_tags
from server import create_server


class TestNaraClassification(unittest.TestCase):
    def test_infer_rules_and_priority(self) -> None:
        # 1. 單件括號優先於父資料夾括號，且自動排除 2019 拍攝年份
        c1 = infer_nara_classification(
            "01-19580925(RG469CTSF BOX231 2019)",
            "202306-NARA檔案整理/1.中美高層財經會報(RG59SAJM BOX1)/01-19580925(RG469CTSF BOX231 2019)",
            "DECLASSIFIED Authority NND 917807\n793.00(W)/3-3056",
        )
        self.assertEqual(c1.rg_num, "469")
        self.assertEqual(c1.series_code, "CTSF")
        self.assertEqual(c1.box, "231")
        self.assertEqual(c1.entry, "UD 409")
        self.assertEqual(c1.agency_file_no, "793.00(W)/3-3056")
        self.assertEqual(c1.declass_authority, "NND 917807")
        self.assertEqual(len(c1.tag_path()), 3)
        self.assertEqual(c1.tag_path()[2], "Box 231")

        # 2. 相鄰雙箱號（BOX263 264 -> Box 263–264）
        c2 = infer_nara_classification(
            "196102-說明執行小組會報(RG469CTSF BOX263 264)",
            "col/196102-說明執行小組會報(RG469CTSF BOX263 264)",
        )
        self.assertEqual(c2.box, "263–264")
        self.assertEqual(c2.tag_path()[2], "Box 263–264")

        # 3. 單件無括號時往父資料夾回溯（區間箱號 BOX1-5 -> Box 1–5）
        c3 = infer_nara_classification(
            "1939",
            "col/9.FTZ委員會年報(RG489FTZBAR BOX1-5)/1939",
        )
        self.assertEqual(c3.rg_num, "489")
        self.assertEqual(c3.series_code, "FTZBAR")
        self.assertEqual(c3.box, "1–5")
        self.assertEqual(len(c3.tag_path()), 3)

        # 4. 缺 Box 時只建到 L2 Series（L3 保持空白）
        c4 = infer_nara_classification(
            "1967經濟發展趨勢半年報下半年(RG59SFOROCA)",
            "col/1967經濟發展趨勢半年報下半年(RG59SFOROCA)",
        )
        self.assertEqual(c4.rg_num, "59")
        self.assertEqual(c4.series_code, "SFOROCA")
        self.assertEqual(c4.box, "")
        self.assertEqual(len(c4.tag_path()), 2)

        # 5. 完全無法推斷時保持空白
        c5 = infer_nara_classification("未知會議紀錄", "misc/未知會議紀錄")
        self.assertEqual(c5.tag_path(), [])
        self.assertEqual(c5.to_metadata(), {})

    def test_populate_db_and_server_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_root = pathlib.Path(tmp) / "data"
            db_path = data_root / "db" / "archive.sqlite"
            conn = connect(db_path)
            conn.execute(
                """
                INSERT INTO documents (title, collection, source_rel_path, page_count)
                VALUES
                    ('01-19580925(RG469CTSF BOX231 2019)', 'col', 'col/01-19580925(RG469CTSF BOX231 2019)', 1),
                    ('無編號文件', 'col', 'col/無編號文件', 1)
                """
            )
            conn.commit()
            conn.close()

            res = populate_nara_tags(db_path)
            self.assertEqual(res["total"], 2)
            self.assertEqual(res["classified"], 1)
            self.assertEqual(res["unclassified"], 1)

            conn = connect(db_path)
            tree = compute_nara_tag_tree(conn)
            self.assertEqual(len(tree), 3)
            levels = sorted(info["level"] for info in tree.values())
            self.assertEqual(levels, [1, 2, 3])
            conn.close()

            httpd = create_server(data_root, host="127.0.0.1", port=0)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags") as resp:
                    tags_data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(tags_data["nara"]), 3)
                self.assertEqual([x["level"] for x in tags_data["nara"]], [1, 2, 3])

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/documents") as resp:
                    docs_data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(docs_data["documents"][0]["nara_tags"]), 3)
                self.assertEqual(docs_data["documents"][1]["nara_tags"], [])
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
