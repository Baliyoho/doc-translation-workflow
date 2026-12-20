#!/usr/bin/env python3
"""NARA 層級分類標籤推斷、入庫與 API 回傳測試。"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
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

                # 檢視單件 GET /api/documents/{id} 的八格 nara 物件
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/documents/1") as resp:
                    doc1 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(doc1["nara"]["rg"], "RG 469")
                self.assertEqual(doc1["nara"]["entry"], "UD 409")
                self.assertEqual(doc1["nara"]["box"], "231")
                self.assertEqual(doc1["nara"]["verification_status"], "inferred")

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/documents/2") as resp:
                    doc2 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(doc2["nara"]["rg"], "")
                self.assertEqual(doc2["nara"]["verification_status"], "")

                # PATCH /api/documents/2/nara：從未分類填入八格（含網址 NAID 與新舊箱號），驗證自動同步左樹
                patch_payload = {
                    "rg": "59",
                    "rg_name": "General Records of the Department of State",
                    "series_naid": "https://catalog.archives.gov/id/2363845",
                    "series_code": "CF",
                    "series_name": "Central Files (1958–1963)",
                    "file_unit_naid": "220915323",
                    "file_unit_title": "1C.6 Weekly Meetings, Heads of US Agencies, 1960",
                    "entry": "A1 3118A, A1 3118B",
                    "box": "Box 26 [Old Box 12]",
                    "folder_title": "1C.6 Weekly Meetings",
                    "doc_date": "1960-03-15",
                    "agency_file_no": "793.00/3-1560",
                    "declass_authority": "NND 969000",
                    "verification_status": "verified",
                }
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/documents/2/nara",
                    data=json.dumps(patch_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urllib.request.urlopen(req) as resp:
                    patched = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(patched["ok"])
                self.assertEqual(patched["nara"]["rg"], "RG 59")
                self.assertEqual(patched["nara"]["series_naid"], "2363845")
                self.assertEqual(patched["nara"]["file_unit_naid"], "220915323")
                self.assertEqual(patched["nara"]["box"], "Box 26 [Old Box 12]")
                self.assertEqual(patched["nara"]["verification_status"], "verified")
                self.assertEqual(patched["nara_path"][0], "RG 59｜國務院一般檔案 (Dept. of State)")
                self.assertEqual(patched["nara_path"][2], "Box 26")

                # 左欄 /api/tags 立即多出 RG 59 三層節點
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags") as resp:
                    tags_after = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(tags_after["nara"]), 6)

                # 無效 NAID 回 400
                bad_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/documents/2/nara",
                    data=json.dumps({"series_naid": "not-a-naid"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    urllib.request.urlopen(bad_req)
                self.assertEqual(ctx_err.exception.code, 400)

                # 重跑自動分類不得覆蓋已核實（verified）的八格資料
                populate_nara_tags(db_path, reset_auto=True)
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/documents/2") as resp:
                    doc2_after_rescan = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(doc2_after_rescan["nara"]["series_naid"], "2363845")
                self.assertEqual(doc2_after_rescan["nara"]["verification_status"], "verified")

                # 清空八格會自動清除該文件左樹 NARA 標籤與孤立節點
                clear_payload = {k: "" for k in patch_payload}
                clear_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/documents/2/nara",
                    data=json.dumps(clear_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urllib.request.urlopen(clear_req) as resp:
                    cleared = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(cleared["nara_path"], [])
                self.assertEqual(cleared["nara"]["verification_status"], "")
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags") as resp:
                    tags_cleared = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(tags_cleared["nara"]), 3)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
