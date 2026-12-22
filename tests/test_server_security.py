#!/usr/bin/env python3
"""驗證 src/server.py 的唯讀模式、HTTP Basic Auth 與安全回應標頭。"""
from __future__ import annotations

import base64
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
import http.cookiejar

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from db import connect
from server import create_server


class ServerSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_root = pathlib.Path(self._tmp.name)
        conn = connect(self.data_root / "db" / "archive.sqlite")
        conn.close()
        self.httpd = create_server(
            self.data_root,
            host="127.0.0.1",
            port=0,
            read_only=True,
            auth_user="nara",
            auth_pass="s3cr3t-pass",
        )
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self._tmp.cleanup()

    def _auth_header(self, user: str, pwd: str) -> str:
        token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
        return f"Basic {token}"

    def test_requires_basic_auth(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            urlopen(f"{self.base_url}/api/health")
        self.assertEqual(ctx.exception.code, 401)
        self.assertIn("Basic", ctx.exception.headers.get("WWW-Authenticate", ""))

        req = Request(
            f"{self.base_url}/api/health",
            headers={"Authorization": self._auth_header("nara", "wrong")},
        )
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(req)
        self.assertEqual(ctx2.exception.code, 401)

    def test_authorized_read_and_security_headers(self) -> None:
        req = Request(
            f"{self.base_url}/api/stats",
            headers={"Authorization": self._auth_header("nara", "s3cr3t-pass")},
        )
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(resp.headers.get("X-Robots-Tag"), "noindex, nofollow")
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(payload["read_only"])
            self.assertEqual(payload["data_root"], "")

    def test_read_only_blocks_write_methods(self) -> None:
        headers = {
            "Authorization": self._auth_header("nara", "s3cr3t-pass"),
            "Content-Type": "application/json",
        }
        for method, path in [
            ("POST", "/api/export-md"),
            ("PATCH", "/api/blocks/1"),
            ("DELETE", "/api/documents/1/tags?name=test"),
            ("PUT", "/api/blocks/1"),
        ]:
            req = Request(f"{self.base_url}{path}", data=b"{}", headers=headers, method=method)
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req)
            self.assertEqual(ctx.exception.code, 403, f"{method} {path} 應回 403")

    def test_cookie_login_form_flow(self) -> None:
        jar = http.cookiejar.CookieJar()
        opener = build_opener(HTTPCookieProcessor(jar))
        # 未登入訪問首頁應導向 /login 並顯示登入表單
        with opener.open(f"{self.base_url}/") as resp:
            html = resp.read().decode("utf-8")
            self.assertIn("/login", resp.geturl())
            self.assertIn("NARA 檔案雙語閱讀器", html)

        # 提交正確帳密後應能存取 /api/stats（即使在 read_only 模式）
        data = urlencode({"username": "nara", "password": "s3cr3t-pass"}).encode("utf-8")
        req = Request(f"{self.base_url}/login", data=data, method="POST")
        with opener.open(req) as resp:
            self.assertEqual(resp.status, 200)
        with opener.open(f"{self.base_url}/api/stats") as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(payload["read_only"])


if __name__ == "__main__":
    unittest.main()
