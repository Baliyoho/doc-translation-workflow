#!/usr/bin/env python3
"""R3 端對端測試：涵蓋資料庫遷移、彈性標籤防覆蓋、docs_md 匯出、CLI 與薄後端 REST API。"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from db import add_manual_tag, attach_auto_tag, attach_folder_path, connect, rebuild_all_fts, remove_manual_tag, search_blocks, set_folder_tag_parent
from export_md import export_docs_md, html_table_to_markdown
from server import create_server


def _seed_sample_data_root(root: pathlib.Path) -> pathlib.Path:
    """建立最小自包含測試用 DATA_ROOT（不依賴 pilot_data，CI 與任何機器皆可跑）。"""
    (root / "cache").mkdir(parents=True, exist_ok=True)
    # 寫入最小合法 WebP 標頭檔作靜態串流測試
    (root / "cache" / "page_0001.webp").write_bytes(b"RIFF\x14\x00\x00\x00WEBPVP8 \x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00")
    db_path = root / "db" / "archive.sqlite"
    conn = connect(db_path)
    conn.execute(
        """
        INSERT INTO documents (id, title, collection, source_rel_path, group_key, page_count)
        VALUES (1, '1958 SAJM First Meeting', 'NARA', 'NARA/SAJM/1958 SAJM First Meeting', '', 1)
        """
    )
    attach_folder_path(conn, 1, ["NARA", "SAJM"], source="folder")
    conn.execute(
        """
        INSERT INTO pages (id, document_id, page_index, media_rel_path, cache_rel_path, sha256, width, height, rotation, ocr_status, translate_status, model_name)
        VALUES (1, 1, 1, 'NARA/SAJM/1958 SAJM First Meeting/p1.jpg', 'cache/page_0001.webp', 'abc123', 1000, 1400, 0, 'ocr_done', 'translate_done', 'gemini-3.8-flash')
        """
    )
    conn.execute(
        """
        INSERT INTO blocks (id, page_id, reading_order, block_type, ymin, xmin, ymax, xmax, text_en, text_zh)
        VALUES
          (1, 1, 1, 'doc_title', 30, 100, 80, 900, 'Sino-American Joint Meeting on CUSA Aid', '中美高層財經會報美援專案'),
          (2, 1, 2, 'text', 120, 100, 260, 900, 'Mr. K. Y. Yin discussed sugar export policy with ICA.', '尹仲容與美國國際合作總署討論糖業出口政策。'),
          (3, 1, 3, 'table', 300, 100, 480, 900, '<table><tr><th>Item</th><th>Amount</th></tr><tr><td>Sugar</td><td>100</td></tr></table>', '<table><tr><th>項目</th><th>金額</th></tr><tr><td>糖業</td><td>100</td></tr></table>')
        """
    )
    conn.execute(
        "INSERT INTO glossary (term_en, term_zh, category, notes) VALUES ('CUSA', '美援運用委員會', 'institution', 'Council for United States Aid')"
    )
    rebuild_all_fts(conn)
    conn.commit()
    conn.close()
    export_docs_md(db_path, root / "docs_md")
    return db_path


class TestR3ViewerAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmpdir.name)
        self.db_path = _seed_sample_data_root(self.root)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_html_table_to_markdown(self) -> None:
        md = html_table_to_markdown(
            '<table><tr><th colspan="2">標題</th></tr><tr><td>A</td><td>B</td></tr></table>'
        )
        self.assertIn("| 標題 |  |", md)
        self.assertIn("| A | B |", md)

    def test_tag_removal_not_overwritten_by_rescan(self) -> None:
        conn = connect(self.db_path)
        nara_id = conn.execute("SELECT id FROM tags WHERE name='NARA' AND kind='folder'").fetchone()["id"]
        self.assertTrue(remove_manual_tag(conn, 1, "SAJM", kind="folder"))
        # 模擬再次掃描資料夾：已被人工移除的資料夾標籤絕不可復活
        attach_auto_tag(conn, 1, "SAJM", source="folder", parent_id=nara_id)
        row = conn.execute(
            """
            SELECT dt.removed, dt.source, t.kind, t.parent_id
            FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE dt.document_id = 1 AND t.name = 'SAJM' AND t.kind = 'folder'
            """
        ).fetchone()
        self.assertEqual(row["removed"], 1)
        self.assertEqual(row["parent_id"], nara_id)
        # 同名可獨立建立正式標籤，互不衝突
        add_manual_tag(conn, 1, "SAJM", kind="curated")
        cur_row = conn.execute(
            """
            SELECT dt.removed, dt.source, t.kind
            FROM document_tags dt
            JOIN tags t ON t.id = dt.tag_id
            WHERE dt.document_id = 1 AND t.name = 'SAJM' AND t.kind = 'curated'
            """
        ).fetchone()
        self.assertEqual(cur_row["removed"], 0)
        self.assertEqual(cur_row["kind"], "curated")
        # 復原資料夾標籤亦獨立運作且保留原 parent_id
        sajm_id = conn.execute("SELECT id FROM tags WHERE name='SAJM' AND kind='folder'").fetchone()["id"]
        add_manual_tag(conn, 1, "SAJM", kind="folder", tag_id=sajm_id)
        row2 = conn.execute(
            """
            SELECT dt.removed, dt.source
            FROM document_tags dt
            WHERE dt.document_id = 1 AND dt.tag_id = ?
            """,
            (sajm_id,),
        ).fetchone()
        self.assertEqual(row2["removed"], 0)
        self.assertEqual(row2["source"], "manual")
        # 防循環檢查：不可把上層 NARA 掛到子資料夾 SAJM 底下
        with self.assertRaises(ValueError):
            set_folder_tag_parent(conn, nara_id, sajm_id)
        conn.close()

    def test_fts5_bilingual_search(self) -> None:
        conn = connect(self.db_path)
        zh_hits = search_blocks(conn, "尹仲容")
        self.assertEqual(len(zh_hits), 1)
        self.assertEqual(zh_hits[0]["block_id"], 2)

        en_hits = search_blocks(conn, "CUSA")
        self.assertEqual(len(en_hits), 1)
        self.assertEqual(en_hits[0]["block_id"], 1)

        tbl_hits = search_blocks(conn, "糖業")
        self.assertGreaterEqual(len(tbl_hits), 1)
        conn.close()

    def test_docs_md_exported_with_frontmatter_and_table(self) -> None:
        index_md = (self.root / "docs_md" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("D0001", index_md)
        zh_files = list((self.root / "docs_md" / "zh").glob("D0001-*.md"))
        self.assertEqual(len(zh_files), 1)
        zh_text = zh_files[0].read_text(encoding="utf-8")
        self.assertIn("doc_id: D0001", zh_text)
        self.assertIn("## Page 1 (p1.jpg) {#p0001}", zh_text)
        self.assertIn("| 項目 | 金額 |", zh_text)

    def test_cli_search_and_tag_commands(self) -> None:
        def run_cli(*args: str) -> dict | list:
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(SRC_DIR / "archive_cli.py"), "--data-root", str(self.root), "--json", *args],
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(proc.stdout)

        stats = run_cli("stats")
        self.assertEqual(stats["documents"], 1)
        self.assertEqual(stats["blocks"], 3)

        hits = run_cli("search", "美援")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["doc_code"], "D0001")

        run_cli("tag", "add", "D0001", "重點史料")
        docs = run_cli("docs", "--tag", "重點史料", "--tag-kind", "curated")
        self.assertEqual(len(docs), 1)
        self.assertIn("重點史料", docs[0]["curated_tags"])
        sajm_entry = [t for t in docs[0]["folder_tags"] if t["name"] == "SAJM"][0]
        self.assertEqual(sajm_entry["level"], 2)
        self.assertEqual(sajm_entry["path"], "NARA / SAJM")
        # 將 SAJM 升至頂層 L1
        run_cli("tag", "set-parent", str(sajm_entry["id"]), "root")
        docs2 = run_cli("docs", "--tag", "重點史料", "--tag-kind", "curated")
        sajm_after = [t for t in docs2[0]["folder_tags"] if t["name"] == "SAJM"][0]
        self.assertEqual(sajm_after["level"], 1)
        self.assertIsNone(sajm_after["parent_id"])
        # 驗證 docs_md frontmatter 同時區分 tags 與 folder_tags
        zh_file = list((self.root / "docs_md" / "zh").glob("D0001-*.md"))[0]
        zh_md = zh_file.read_text(encoding="utf-8")
        self.assertIn("重點史料", zh_md)
        self.assertIn("folder_tags:", zh_md)

    def test_http_server_endpoints_and_security(self) -> None:
        httpd = create_server(self.root, host="127.0.0.1", port=0)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"

        def req_json(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            r = Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
            with urlopen(r) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))

        try:
            # 靜態首頁與圖片串流
            with urlopen(base + "/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("史料雙語閱讀器", resp.read().decode("utf-8"))

            with urlopen(base + "/cache/page_0001.webp") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "image/webp")

            # 路徑穿越阻擋
            with self.assertRaises(HTTPError) as ctx:
                urlopen(base + "/cache/../../.env")
            self.assertIn(ctx.exception.code, (400, 403, 404))
            ctx.exception.close()

            # API 查詢
            st, stats = req_json("GET", "/api/stats")
            self.assertEqual(st, 200)
            self.assertEqual(stats["documents"], 1)

            st, search = req_json("GET", "/api/search?" + urlencode({"q": "尹仲容"}))
            self.assertEqual(st, 200)
            self.assertEqual(search["count"], 1)

            # 人工修訂區塊譯文 → 立即進入 FTS5 與 docs_md，還原後消失
            st, patch_res = req_json("PATCH", "/api/blocks/2", {"text_zh_edited": "尹仲容副主委與美方商討砂糖外銷。"})
            self.assertEqual(st, 200)
            self.assertTrue(patch_res["is_edited"])

            _, s2 = req_json("GET", "/api/search?" + urlencode({"q": "砂糖外銷"}))
            self.assertEqual(s2["count"], 1)

            zh_file = list((self.root / "docs_md" / "zh").glob("D0001-*.md"))[0]
            self.assertIn("砂糖外銷", zh_file.read_text(encoding="utf-8"))

            st, rev = req_json("PATCH", "/api/blocks/2", {"text_zh_edited": None})
            self.assertEqual(st, 200)
            self.assertFalse(rev["is_edited"])

            # 正式歸類標籤新增、查詢與移除
            st, t_add = req_json("POST", "/api/documents/1/tags", {"name": "糖業專題", "kind": "curated"})
            self.assertEqual(st, 200)
            self.assertTrue(t_add["ok"])
            self.assertEqual(t_add["tag"]["kind"], "curated")

            st, t_list = req_json("GET", "/api/tags")
            self.assertEqual(st, 200)
            self.assertTrue(any(t["name"] == "糖業專題" for t in t_list["curated"]))
            self.assertTrue(any(t["name"] == "SAJM" for t in t_list["folder"]))

            st, t_rm = req_json("DELETE", "/api/documents/1/tags?" + urlencode({"name": "糖業專題", "kind": "curated"}))
            self.assertEqual(st, 200)
            self.assertTrue(t_rm["removed"])

            # 調整資料夾標籤父子從屬（將 SAJM 升至頂層 L1，再掛回 NARA 底下變 L2）
            sajm_tag = [t for t in t_list["folder"] if t["name"] == "SAJM"][0]
            nara_tag = [t for t in t_list["folder"] if t["name"] == "NARA"][0]
            self.assertEqual(sajm_tag["parent_id"], nara_tag["id"])
            self.assertEqual(sajm_tag["level"], 2)

            st, up_res = req_json("PATCH", f"/api/tags/{sajm_tag['id']}", {"parent_id": None})
            self.assertEqual(st, 200)
            self.assertEqual(up_res["tag"]["level"], 1)
            self.assertIsNone(up_res["tag"]["parent_id"])

            st, back_res = req_json("PATCH", f"/api/tags/{sajm_tag['id']}", {"parent_id": nara_tag["id"]})
            self.assertEqual(st, 200)
            self.assertEqual(back_res["tag"]["level"], 2)
            self.assertEqual(back_res["tag"]["path"], "NARA / SAJM")
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
