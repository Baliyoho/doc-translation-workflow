#!/usr/bin/env python3
"""極輕量薄後端 Web 服務（Python 標準庫，零外部相依）。

提供：
- REST API（查 SQLite + FTS5、人工修訂區塊譯文、彈性標籤增刪改併、重建 docs_md）
- MediaStorage 圖片串流（/cache/* 與 /media/*）
- 瀏覽器動態疊層輕量殼前端（src/web/）
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import pathlib
import re
import secrets
import sys
import threading
import time
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

_SRC_DIR = pathlib.Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db import (
    add_manual_tag,
    compute_folder_tag_tree,
    compute_nara_tag_tree,
    connect,
    merge_tags,
    rebuild_page_fts,
    remove_manual_tag,
    rename_tag,
    search_blocks,
    set_folder_tag_parent,
)
from export_md import doc_filename, export_docs_md
from nara_classify import normalize_nara_record, update_document_nara_metadata
from storage import LocalMediaStorage, MediaStorage, PrefixUrlMediaStorage

REPO_ROOT = _SRC_DIR.parent
WEB_DIR = _SRC_DIR / "web"


class AppContext:
    def __init__(
        self,
        data_root: pathlib.Path,
        media_root: pathlib.Path | None = None,
        storage: MediaStorage | None = None,
        read_only: bool = False,
        auth_user: str | None = None,
        auth_pass: str | None = None,
    ) -> None:
        self.data_root = data_root.resolve()
        self.db_path = self.data_root / "db" / "archive.sqlite"
        self.docs_md_dir = self.data_root / "docs_md"
        self.write_lock = threading.Lock()
        self.read_only = bool(read_only)
        self.auth_pass = (auth_pass or "").strip() or None
        self.auth_user = ((auth_user or "").strip() or "reader") if self.auth_pass else None
        self.session_secret = secrets.token_bytes(32)
        self.session_ttl_sec = 7 * 86400
        if storage is not None:
            self.storage = storage
        else:
            cache_url = os.environ.get("CACHE_BASE_URL", "").strip()
            media_url = os.environ.get("MEDIA_BASE_URL", "").strip()
            if cache_url and media_url:
                self.storage = PrefixUrlMediaStorage(cache_url, media_url)
            else:
                self.storage = LocalMediaStorage(self.data_root, media_root=media_root)

    def verify_credentials(self, user: str, pwd: str) -> bool:
        if not self.auth_pass:
            return True
        return secrets.compare_digest(user, self.auth_user or "") and secrets.compare_digest(pwd, self.auth_pass)

    def issue_session_token(self, user: str) -> str:
        exp = int(time.time()) + self.session_ttl_sec
        payload = f"{user}|{exp}"
        sig = hmac.new(self.session_secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return base64.urlsafe_b64encode(f"{payload}|{sig}".encode("utf-8")).decode("ascii")

    def verify_session_token(self, token: str) -> bool:
        if not self.auth_pass or not token:
            return False
        try:
            raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
            user, exp_s, sig = raw.rsplit("|", 2)
            if int(exp_s) < int(time.time()):
                return False
            if not secrets.compare_digest(user, self.auth_user or ""):
                return False
            expected = hmac.new(self.session_secret, f"{user}|{exp_s}".encode("utf-8"), hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, expected)
        except Exception:
            return False

    def db(self):
        conn = connect(self.db_path)
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def maybe_sync_md(self, doc_ids: list[int] | None = None) -> dict[str, int] | None:
        if not self.docs_md_dir.exists():
            return None
        return export_docs_md(self.db_path, self.docs_md_dir, doc_ids=doc_ids)


def make_handler(ctx: AppContext):
    class ArchiveHandler(BaseHTTPRequestHandler):
        server_version = "DocTranslationThinServer/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            # 保持精簡日誌輸出
            sys.stderr.write(f"[server] {self.address_string()} - {format % args}\n")

        def _send_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Robots-Tag", "noindex, nofollow")

        def _send_html(self, html_text: str, status: int = 200, extra_headers: list[tuple[str, str]] | None = None) -> None:
            body = html_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            for k, v in (extra_headers or []):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _render_login_page(self, error_msg: str = "") -> str:
            err_html = f'<div class="err">{error_msg}</div>' if error_msg else ""
            ro_badge = '<span class="badge">唯讀瀏覽模式</span>' if ctx.read_only else ""
            return f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>登入 — NARA 檔案雙語閱讀器</title>
<script>try {{ const t = localStorage.getItem("dtw_theme"); if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; }} catch {{}}</script>
<style>
  :root {{ color-scheme: light dark; --line: light-dark(#c3cdca,#3e4c49); --text: light-dark(#17211f,#e4eae8); --muted: light-dark(#5f6d6a,#90a09c); --accent: light-dark(#1f5550,#8fbdb5); --danger: light-dark(#a43a32,#e0958d); }}
  :root[data-theme=light] {{ color-scheme: light; }}
  :root[data-theme=dark] {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: light-dark(#e9eceb,#111716); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif; }}
  .card {{ width: min(380px, 92vw); background: light-dark(#fff,#18201f); border: 1px solid light-dark(#dbe1df,#2a3533); padding: 36px 32px 32px; }}
  h1 {{ margin: 0 0 8px; font-family: "Songti TC", "Noto Serif TC", "Source Han Serif TC", "PMingLiU", serif; font-size: 24px; font-weight: 700; }}
  .sub {{ font-size: 13px; line-height: 1.6; color: var(--muted); margin-bottom: 20px; }}
  .badge {{ white-space: nowrap; }}
  .badge::before {{ content: "· "; }}
  label {{ display: block; font-size: 13px; color: var(--muted); margin: 14px 0 6px; }}
  input {{ width: 100%; padding: 10px 12px; border-radius: 3px; border: 1px solid var(--line); background: light-dark(#fff,#1d2726); color: var(--text); font-size: 16px; }}
  input:focus {{ outline: none; border-color: var(--accent); }}
  button {{ width: 100%; margin-top: 22px; padding: 11px 14px; border: 0; border-radius: 3px; background: var(--accent); color: light-dark(#fff,#10201e); font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; }}
  button:hover {{ background: light-dark(#17433f,#a9cfc8); }}
  button:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .err {{ margin: 10px 0 4px; font-size: 13px; color: var(--danger); }}
</style>
</head>
<body>
  <form class="card" method="POST" action="/login">
    <h1>NARA 檔案雙語閱讀器</h1>
    <div class="sub">請輸入帳號密碼以瀏覽檔案 {ro_badge}</div>
    {err_html}
    <label for="u">帳號</label>
    <input id="u" name="username" type="text" autocomplete="username" required autofocus>
    <label for="p">密碼</label>
    <input id="p" name="password" type="password" autocomplete="current-password" required>
    <button type="submit">登入</button>
  </form>
</body>
</html>"""

        def _is_authenticated(self) -> bool:
            if not ctx.auth_pass:
                return True
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Basic "):
                try:
                    raw = base64.b64decode(auth[6:].strip()).decode("utf-8")
                    if ":" in raw:
                        user, pwd = raw.split(":", 1)
                        if ctx.verify_credentials(user, pwd):
                            return True
                except Exception:
                    pass
            cookie_hdr = self.headers.get("Cookie", "")
            if cookie_hdr:
                jar = SimpleCookie()
                try:
                    jar.load(cookie_hdr)
                    m = jar.get("dtw_session")
                    if m is not None and ctx.verify_session_token(m.value):
                        return True
                except Exception:
                    pass
            return False

        def _check_auth(self, *, allow_html_redirect: bool = False) -> bool:
            if self._is_authenticated():
                return True
            if allow_html_redirect:
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", "/login")
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                return False
            body = json.dumps({"error": "需要登入驗證"}, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Basic realm="NARA Archive Reader", charset="UTF-8"')
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(body)
            return False

        def _reject_if_read_only(self) -> bool:
            if not ctx.read_only:
                return False
            self._send_error_json(403, "目前為唯讀模式，已停用編輯與寫入功能")
            return True

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _send_error_json(self, status: int, message: str) -> None:
            self._send_json({"error": message}, status=status)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            if length > 2 * 1024 * 1024:
                raise ValueError("請求內容過大")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON 請求主體必須為物件")
            return data

        def _serve_file(self, path: pathlib.Path, content_type: str | None = None, cache_sec: int = 0) -> None:
            if not path.is_file():
                self._send_error_json(404, "檔案不存在")
                return
            data = path.read_bytes()
            ctype = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if cache_sec > 0:
                self.send_header("Cache-Control", f"private, max-age={cache_sec}" if ctx.auth_pass else f"public, max-age={cache_sec}")
            else:
                self.send_header("Cache-Control", "no-cache")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)

        def _serve_media_obj(self, obj) -> None:
            if obj is None:
                self._send_error_json(404, "找不到媒體檔案")
                return
            if obj.redirect_url:
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", obj.redirect_url)
                self.end_headers()
                return
            if obj.local_path is not None:
                self._serve_file(obj.local_path, content_type=obj.content_type, cache_sec=86400)
                return
            self._send_error_json(404, "無法解析媒體路徑")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/login":
                if not ctx.auth_pass or self._is_authenticated():
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/")
                    self._send_security_headers()
                    self.end_headers()
                    return
                self._send_html(self._render_login_page())
                return

            if path == "/logout":
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", "/login" if ctx.auth_pass else "/")
                self.send_header("Set-Cookie", "dtw_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
                self._send_security_headers()
                self.end_headers()
                return

            if not self._check_auth(allow_html_redirect=not path.startswith("/api/")):
                return

            try:
                if path == "/" or path == "/index.html":
                    self._serve_file(WEB_DIR / "index.html", "text/html")
                    return

                if path.startswith("/static/"):
                    rel = unquote(path[len("/static/") :]).lstrip("/")
                    base = WEB_DIR.resolve()
                    target = (base / rel).resolve()
                    try:
                        target.relative_to(base)
                    except ValueError:
                        self._send_error_json(403, "禁止存取")
                        return
                    self._serve_file(target)
                    return

                if path.startswith("/cache/"):
                    rel = unquote(path[1:])  # 保留 cache/... 相對路徑
                    self._serve_media_obj(ctx.storage.resolve_cache(rel))
                    return

                if path.startswith("/media/"):
                    rel = unquote(path[len("/media/") :])
                    self._serve_media_obj(ctx.storage.resolve_media(rel))
                    return

                if path == "/api/health":
                    conn = ctx.db()
                    docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                    pages = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
                    conn.close()
                    self._send_json({"status": "ok", "documents": docs, "pages": pages, "read_only": ctx.read_only})
                    return

                if path == "/api/stats":
                    conn = ctx.db()
                    data = {
                        "data_root": "" if ctx.read_only else str(ctx.data_root),
                        "read_only": ctx.read_only,
                        "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                        "pages": conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
                        "ocr_done_pages": conn.execute("SELECT COUNT(*) FROM pages WHERE ocr_status='ocr_done'").fetchone()[0],
                        "translate_done_pages": conn.execute("SELECT COUNT(*) FROM pages WHERE translate_status='translate_done'").fetchone()[0],
                        "blocks": conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0],
                        "edited_blocks": conn.execute("SELECT COUNT(*) FROM blocks WHERE text_zh_edited IS NOT NULL AND text_zh_edited != ''").fetchone()[0],
                        "active_tags": conn.execute("SELECT COUNT(DISTINCT tag_id) FROM document_tags WHERE removed=0").fetchone()[0],
                        "glossary_terms": conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0],
                        "docs_md_exists": (ctx.docs_md_dir / "INDEX.md").exists(),
                    }
                    conn.close()
                    self._send_json(data)
                    return

                if path == "/api/tags":
                    conn = ctx.db()
                    folder_tree = compute_folder_tag_tree(conn)
                    nara_tree = compute_nara_tag_tree(conn)
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT t.id, t.name, t.kind, t.parent_id,
                                   COUNT(CASE WHEN dt.removed = 0 THEN 1 END) AS doc_count
                            FROM tags t
                            LEFT JOIN document_tags dt ON dt.tag_id = t.id
                            GROUP BY t.id
                            HAVING doc_count > 0
                            """
                        ).fetchall()
                    ]
                    conn.close()
                    for r in rows:
                        tree_src = folder_tree if r["kind"] == "folder" else (nara_tree if r["kind"] == "nara" else None)
                        if tree_src is not None and r["id"] in tree_src:
                            info = tree_src[r["id"]]
                            r["level"] = info["level"]
                            r["parent_name"] = info["parent_name"]
                            r["ancestor_ids"] = info["ancestor_ids"]
                            r["path_parts"] = info["path_parts"]
                            r["path"] = info["path"]
                        else:
                            r["level"] = 0
                            r["parent_name"] = None
                            r["ancestor_ids"] = []
                            r["path_parts"] = [r["name"]]
                            r["path"] = r["name"]
                    curated = sorted(
                        [r for r in rows if r["kind"] == "curated"],
                        key=lambda x: (-x["doc_count"], x["name"]),
                    )
                    folder = sorted(
                        [r for r in rows if r["kind"] == "folder"],
                        key=lambda x: (x["path"], x["id"]),
                    )
                    nara = sorted(
                        [r for r in rows if r["kind"] == "nara"],
                        key=lambda x: (x["path"], x["id"]),
                    )
                    self._send_json({"tags": curated + folder + nara, "curated": curated, "folder": folder, "nara": nara})
                    return

                if path == "/api/documents":
                    tag = (qs.get("tag", [""])[0] or "").strip()
                    tag_kind = (qs.get("tag_kind", [""])[0] or "").strip()
                    tag_id_raw = (qs.get("tag_id", [""])[0] or "").strip()
                    tag_id = int(tag_id_raw) if tag_id_raw.isdigit() else None
                    q = (qs.get("q", [""])[0] or "").strip()
                    collection = (qs.get("collection", [""])[0] or "").strip()
                    conn = ctx.db()
                    folder_tree = compute_folder_tag_tree(conn)
                    nara_tree = compute_nara_tag_tree(conn)
                    where: list[str] = []
                    params: list[Any] = []
                    if tag_id is not None:
                        where.append(
                            """
                            EXISTS (
                                SELECT 1 FROM document_tags dt
                                WHERE dt.document_id = d.id AND dt.removed = 0 AND dt.tag_id = ?
                            )
                            """
                        )
                        params.append(tag_id)
                    elif tag:
                        if tag_kind in ("curated", "folder", "nara"):
                            where.append(
                                """
                                EXISTS (
                                    SELECT 1 FROM document_tags dt
                                    JOIN tags t ON t.id = dt.tag_id
                                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ? AND t.kind = ?
                                )
                                """
                            )
                            params.extend([tag, tag_kind])
                        else:
                            where.append(
                                """
                                EXISTS (
                                    SELECT 1 FROM document_tags dt
                                    JOIN tags t ON t.id = dt.tag_id
                                    WHERE dt.document_id = d.id AND dt.removed = 0 AND t.name = ?
                                )
                                """
                            )
                            params.append(tag)
                    if collection:
                        where.append("d.collection = ?")
                        params.append(collection)
                    if q:
                        where.append("(d.title LIKE ? OR d.source_rel_path LIKE ?)")
                        params.extend([f"%{q}%", f"%{q}%"])

                    sql = f"""
                        SELECT d.id, d.title, d.collection, d.source_rel_path, d.group_key, d.page_count
                        FROM documents d
                        {('WHERE ' + ' AND '.join(where)) if where else ''}
                        ORDER BY d.id ASC
                    """
                    docs = [dict(r) for r in conn.execute(sql, params).fetchall()]
                    tag_map: dict[int, list[dict[str, Any]]] = {d["id"]: [] for d in docs}
                    for r in conn.execute(
                        """
                        SELECT dt.document_id, t.id AS tag_id, t.name, t.kind, t.parent_id, dt.source, dt.level
                        FROM document_tags dt
                        JOIN tags t ON t.id = dt.tag_id
                        WHERE dt.removed = 0
                        ORDER BY CASE t.kind WHEN 'curated' THEN 0 ELSE 1 END, dt.level ASC, t.name ASC
                        """
                    ).fetchall():
                        if r["document_id"] in tag_map:
                            tid = int(r["tag_id"])
                            tree_src = folder_tree if r["kind"] == "folder" else (nara_tree if r["kind"] == "nara" else None)
                            if tree_src is not None and tid in tree_src:
                                info = tree_src[tid]
                                entry = {
                                    "id": tid,
                                    "name": r["name"],
                                    "kind": r["kind"],
                                    "parent_id": info["parent_id"],
                                    "parent_name": info["parent_name"],
                                    "level": info["level"],
                                    "ancestor_ids": info["ancestor_ids"],
                                    "path_parts": info["path_parts"],
                                    "path": info["path"],
                                    "source": r["source"],
                                }
                            else:
                                entry = {
                                    "id": tid,
                                    "name": r["name"],
                                    "kind": r["kind"],
                                    "parent_id": None,
                                    "parent_name": None,
                                    "level": 0,
                                    "ancestor_ids": [],
                                    "path_parts": [r["name"]],
                                    "path": r["name"],
                                    "source": r["source"],
                                }
                            tag_map[r["document_id"]].append(entry)
                    conn.close()
                    for d in docs:
                        fname = doc_filename(d["id"], d["title"])
                        d_tags = tag_map.get(d["id"], [])
                        d["doc_code"] = f"D{d['id']:04d}"
                        d["tags"] = d_tags
                        d["curated_tags"] = [t["name"] for t in d_tags if t["kind"] == "curated"]
                        d["folder_tags"] = [t["name"] for t in d_tags if t["kind"] == "folder"]
                        d["nara_tags"] = [t["name"] for t in d_tags if t["kind"] == "nara"]
                        d["zh_md"] = f"docs_md/zh/{fname}"
                        d["en_md"] = f"docs_md/en/{fname}"
                    self._send_json({"documents": docs})
                    return

                m_doc = re.fullmatch(r"/api/documents/(\d+)", path)
                if m_doc:
                    did = int(m_doc.group(1))
                    conn = ctx.db()
                    folder_tree = compute_folder_tag_tree(conn)
                    nara_tree = compute_nara_tag_tree(conn)
                    row = conn.execute(
                        "SELECT id, title, collection, source_rel_path, group_key, page_count, metadata_json FROM documents WHERE id = ?",
                        (did,),
                    ).fetchone()
                    if row is None:
                        conn.close()
                        self._send_error_json(404, f"找不到文件 {did}")
                        return
                    doc = dict(row)
                    fname = doc_filename(did, doc["title"])
                    doc["doc_code"] = f"D{did:04d}"
                    doc["zh_md"] = f"docs_md/zh/{fname}"
                    doc["en_md"] = f"docs_md/en/{fname}"
                    doc_tags = []
                    for r in conn.execute(
                        """
                        SELECT t.id, t.name, t.kind, t.parent_id, dt.source, dt.level, dt.removed, dt.updated_at
                        FROM document_tags dt
                        JOIN tags t ON t.id = dt.tag_id
                        WHERE dt.document_id = ?
                        ORDER BY CASE t.kind WHEN 'curated' THEN 0 ELSE 1 END, dt.removed ASC, dt.level ASC, t.name ASC
                        """,
                        (did,),
                    ).fetchall():
                        item = dict(r)
                        tree_src = folder_tree if item["kind"] == "folder" else (nara_tree if item["kind"] == "nara" else None)
                        if tree_src is not None and item["id"] in tree_src:
                            info = tree_src[item["id"]]
                            item["level"] = info["level"]
                            item["parent_id"] = info["parent_id"]
                            item["parent_name"] = info["parent_name"]
                            item["ancestor_ids"] = info["ancestor_ids"]
                            item["path_parts"] = info["path_parts"]
                            item["path"] = info["path"]
                        else:
                            item["parent_name"] = None
                            item["ancestor_ids"] = []
                            item["path_parts"] = [item["name"]]
                            item["path"] = item["name"]
                        doc_tags.append(item)
                    doc["tags"] = doc_tags
                    try:
                        meta_obj = json.loads(doc.get("metadata_json") or "{}")
                        if not isinstance(meta_obj, dict):
                            meta_obj = {}
                    except json.JSONDecodeError:
                        meta_obj = {}
                    doc["nara"] = normalize_nara_record(
                        meta_obj.get("nara"),
                        [t for t in doc_tags if t["kind"] == "nara"],
                    )
                    doc["pages"] = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT id, page_index, media_rel_path, cache_rel_path,
                                   width, height, rotation, duplicate_flag,
                                   ocr_status, translate_status, model_name
                            FROM pages
                            WHERE document_id = ?
                            ORDER BY page_index ASC
                            """,
                            (did,),
                        ).fetchall()
                    ]
                    conn.close()
                    self._send_json(doc)
                    return

                m_page = re.fullmatch(r"/api/pages/(\d+)", path)
                if m_page:
                    pid = int(m_page.group(1))
                    conn = ctx.db()
                    prow = conn.execute(
                        """
                        SELECT p.id, p.document_id, p.page_index, p.media_rel_path, p.cache_rel_path,
                               p.width, p.height, p.rotation, p.duplicate_flag,
                               p.ocr_status, p.translate_status, p.model_name,
                               d.title AS doc_title
                        FROM pages p
                        JOIN documents d ON d.id = p.document_id
                        WHERE p.id = ?
                        """,
                        (pid,),
                    ).fetchone()
                    if prow is None:
                        conn.close()
                        self._send_error_json(404, f"找不到頁面 {pid}")
                        return
                    page = dict(prow)
                    page["file_name"] = pathlib.PurePosixPath(page["media_rel_path"]).name
                    page["image_url"] = (
                        f"/{page['cache_rel_path'].lstrip('/')}"
                        if page["cache_rel_path"]
                        else f"/media/{page['media_rel_path'].lstrip('/')}"
                    )
                    blocks = []
                    for b in conn.execute(
                        """
                        SELECT id, page_id, reading_order, block_type,
                               ymin, xmin, ymax, xmax,
                               text_en, text_zh, text_zh_edited, confidence
                        FROM blocks
                        WHERE page_id = ?
                        ORDER BY reading_order ASC, id ASC
                        """,
                        (pid,),
                    ).fetchall():
                        eff_zh = b["text_zh_edited"] if (b["text_zh_edited"] is not None and b["text_zh_edited"] != "") else b["text_zh"]
                        blocks.append(
                            {
                                "id": b["id"],
                                "reading_order": b["reading_order"],
                                "block_type": b["block_type"],
                                "bbox": [b["ymin"], b["xmin"], b["ymax"], b["xmax"]],
                                "text_en": b["text_en"],
                                "text_zh": b["text_zh"],
                                "text_zh_edited": b["text_zh_edited"],
                                "effective_zh": eff_zh,
                                "is_edited": bool(b["text_zh_edited"]),
                                "is_html": "<table" in (b["text_en"] or "").lower() or "<table" in (eff_zh or "").lower(),
                            }
                        )
                    page["blocks"] = blocks
                    conn.close()
                    self._send_json(page)
                    return

                if path == "/api/search":
                    q = (qs.get("q", [""])[0] or "").strip()
                    tag = (qs.get("tag", [""])[0] or "").strip() or None
                    tag_kind = (qs.get("tag_kind", [""])[0] or "").strip() or None
                    tag_id_raw = (qs.get("tag_id", [""])[0] or "").strip()
                    tag_id = int(tag_id_raw) if tag_id_raw.isdigit() else None
                    lang = (qs.get("lang", ["all"])[0] or "all").strip()
                    if lang not in ("all", "zh", "en"):
                        lang = "all"
                    doc_id_raw = (qs.get("doc_id", [""])[0] or "").strip()
                    doc_id = int(doc_id_raw) if doc_id_raw.isdigit() else None
                    try:
                        limit = max(1, min(200, int(qs.get("limit", ["60"])[0])))
                    except ValueError:
                        limit = 60
                    conn = ctx.db()
                    hits = search_blocks(
                        conn, q, tag=tag, tag_kind=tag_kind, tag_id=tag_id, doc_id=doc_id, lang=lang, limit=limit
                    )
                    conn.close()
                    self._send_json({"query": q, "count": len(hits), "hits": hits})
                    return

                self._send_error_json(404, f"未知路徑：{path}")
            except Exception as exc:
                self._send_error_json(500, str(exc))

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/login" and ctx.auth_pass:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(min(length, 8192)).decode("utf-8", errors="replace") if length > 0 else ""
                form = parse_qs(raw)
                user = (form.get("username", [""])[0] or "").strip()
                pwd = form.get("password", [""])[0] or ""
                if ctx.verify_credentials(user, pwd):
                    tok = ctx.issue_session_token(user)
                    is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                    cookie = f"dtw_session={tok}; Path=/; Max-Age={ctx.session_ttl_sec}; HttpOnly; SameSite=Lax"
                    if is_https:
                        cookie += "; Secure"
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/")
                    self.send_header("Set-Cookie", cookie)
                    self.send_header("Cache-Control", "no-store")
                    self._send_security_headers()
                    self.end_headers()
                    return
                self._send_html(self._render_login_page("帳號或密碼錯誤，請再試一次。"), status=401)
                return

            if not self._check_auth():
                return
            if self._reject_if_read_only():
                return

            try:
                body = self._read_json_body()

                m_add_tag = re.fullmatch(r"/api/documents/(\d+)/tags", path)
                if m_add_tag:
                    did = int(m_add_tag.group(1))
                    name = str(body.get("name", "")).strip()
                    kind = str(body.get("kind", "curated") or "curated").strip()
                    raw_pid = body.get("parent_id")
                    parent_id = int(raw_pid) if (raw_pid is not None and str(raw_pid).strip() != "") else None
                    raw_tid = body.get("tag_id")
                    tag_id = int(raw_tid) if (raw_tid is not None and str(raw_tid).strip() != "") else None
                    if not name and tag_id is None:
                        self._send_error_json(400, "缺少標籤名稱 name 或 tag_id")
                        return
                    with ctx.write_lock:
                        conn = ctx.db()
                        exists = conn.execute("SELECT 1 FROM documents WHERE id = ?", (did,)).fetchone()
                        if exists is None:
                            conn.close()
                            self._send_error_json(404, f"找不到文件 {did}")
                            return
                        res = add_manual_tag(conn, did, name, kind=kind, parent_id=parent_id, tag_id=tag_id)
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md(doc_ids=[did])
                    self._send_json({"ok": True, "tag": res, "docs_md_sync": sync_info})
                    return

                if path == "/api/tags/rename":
                    old_name = str(body.get("old_name", "")).strip()
                    new_name = str(body.get("new_name", "")).strip()
                    kind = str(body.get("kind", "curated") or "curated").strip()
                    raw_tid = body.get("tag_id")
                    tag_id = int(raw_tid) if (raw_tid is not None and str(raw_tid).strip() != "") else None
                    with ctx.write_lock:
                        conn = ctx.db()
                        res = rename_tag(conn, old_name, new_name, kind=kind, tag_id=tag_id)
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md()
                    self._send_json({"ok": True, "result": res, "docs_md_sync": sync_info})
                    return

                if path == "/api/tags/merge":
                    src_name = str(body.get("src_name", "")).strip()
                    dst_name = str(body.get("dst_name", "")).strip()
                    kind = str(body.get("kind", "curated") or "curated").strip()
                    with ctx.write_lock:
                        conn = ctx.db()
                        res = merge_tags(conn, src_name, dst_name, kind=kind)
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md()
                    self._send_json({"ok": True, "result": res, "docs_md_sync": sync_info})
                    return

                if path == "/api/export-md":
                    with ctx.write_lock:
                        res = export_docs_md(ctx.db_path, ctx.docs_md_dir)
                    self._send_json({"ok": True, "result": res})
                    return

                self._send_error_json(404, f"未知路徑：{path}")
            except ValueError as exc:
                self._send_error_json(400, str(exc))
            except Exception as exc:
                self._send_error_json(500, str(exc))

        def do_PATCH(self) -> None:
            if not self._check_auth():
                return
            if self._reject_if_read_only():
                return
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
                m_doc_nara = re.fullmatch(r"/api/documents/(\d+)/nara", path)
                if m_doc_nara:
                    did = int(m_doc_nara.group(1))
                    with ctx.write_lock:
                        conn = ctx.db()
                        try:
                            res = update_document_nara_metadata(conn, did, body)
                            conn.commit()
                        except KeyError as exc:
                            conn.rollback()
                            self._send_error_json(404, str(exc))
                            return
                        except Exception:
                            conn.rollback()
                            raise
                        finally:
                            conn.close()
                        sync_info = ctx.maybe_sync_md(doc_ids=[did])
                    self._send_json(
                        {
                            "ok": True,
                            "document_id": did,
                            "nara": res["nara"],
                            "nara_path": res["nara_path"],
                            "docs_md_sync": sync_info,
                        }
                    )
                    return

                m_tag_patch = re.fullmatch(r"/api/tags/(\d+)", path)
                if m_tag_patch:
                    tid = int(m_tag_patch.group(1))
                    if "parent_id" not in body:
                        self._send_error_json(400, "缺少欄位 parent_id")
                        return
                    raw_pid = body["parent_id"]
                    new_pid = None if (raw_pid is None or str(raw_pid).strip() in ("", "0", "root", "none")) else int(raw_pid)
                    with ctx.write_lock:
                        conn = ctx.db()
                        res = set_folder_tag_parent(conn, tid, new_pid)
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md()
                    self._send_json({"ok": True, "tag": res, "docs_md_sync": sync_info})
                    return

                m_blk = re.fullmatch(r"/api/blocks/(\d+)", path)
                if m_blk:
                    bid = int(m_blk.group(1))
                    if "text_zh_edited" not in body:
                        self._send_error_json(400, "缺少欄位 text_zh_edited")
                        return
                    raw_val = body["text_zh_edited"]
                    new_val = None if (raw_val is None or str(raw_val).strip() == "") else str(raw_val)

                    with ctx.write_lock:
                        conn = ctx.db()
                        row = conn.execute(
                            """
                            SELECT b.id, b.page_id, p.document_id, b.text_zh
                            FROM blocks b
                            JOIN pages p ON p.id = b.page_id
                            WHERE b.id = ?
                            """,
                            (bid,),
                        ).fetchone()
                        if row is None:
                            conn.close()
                            self._send_error_json(404, f"找不到區塊 {bid}")
                            return
                        conn.execute(
                            "UPDATE blocks SET text_zh_edited = ? WHERE id = ?",
                            (new_val, bid),
                        )
                        rebuild_page_fts(conn, row["page_id"])
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md(doc_ids=[row["document_id"]])

                    eff = new_val if new_val is not None else row["text_zh"]
                    self._send_json(
                        {
                            "ok": True,
                            "block_id": bid,
                            "text_zh_edited": new_val,
                            "effective_zh": eff,
                            "is_edited": new_val is not None,
                            "docs_md_sync": sync_info,
                        }
                    )
                    return

                self._send_error_json(404, f"未知路徑：{path}")
            except ValueError as exc:
                self._send_error_json(400, str(exc))
            except Exception as exc:
                self._send_error_json(500, str(exc))

        def do_DELETE(self) -> None:
            if not self._check_auth():
                return
            if self._reject_if_read_only():
                return
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                m_rm_q = re.fullmatch(r"/api/documents/(\d+)/tags", path)
                m_rm_p = re.fullmatch(r"/api/documents/(\d+)/tags/(.+)", path)
                if m_rm_q or m_rm_p:
                    did = int((m_rm_q or m_rm_p).group(1))
                    name = (qs.get("name", [""])[0] if m_rm_q else unquote(m_rm_p.group(2))).strip()
                    kind = (qs.get("kind", [""])[0] or "").strip() or None
                    tid_raw = (qs.get("tag_id", [""])[0] or "").strip() if m_rm_q else ""
                    tag_id = int(tid_raw) if tid_raw.isdigit() else None
                    if not name and tag_id is None:
                        self._send_error_json(400, "缺少要移除的標籤名稱或 tag_id")
                        return
                    with ctx.write_lock:
                        conn = ctx.db()
                        ok = remove_manual_tag(conn, did, name, kind=kind, tag_id=tag_id)
                        conn.commit()
                        conn.close()
                        sync_info = ctx.maybe_sync_md(doc_ids=[did]) if ok else None
                    self._send_json({"ok": True, "removed": ok, "name": name, "tag_id": tag_id, "kind": kind, "docs_md_sync": sync_info})
                    return

                self._send_error_json(404, f"未知路徑：{path}")
            except Exception as exc:
                self._send_error_json(500, str(exc))

        def do_PUT(self) -> None:
            if not self._check_auth():
                return
            if self._reject_if_read_only():
                return
            self._send_error_json(405, "不支援 PUT 方法")

    return ArchiveHandler


def create_server(
    data_root: pathlib.Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    media_root: pathlib.Path | None = None,
    read_only: bool = False,
    auth_user: str | None = None,
    auth_pass: str | None = None,
) -> ThreadingHTTPServer:
    ctx = AppContext(
        data_root=data_root,
        media_root=media_root,
        read_only=read_only,
        auth_user=auth_user,
        auth_pass=auth_pass,
    )
    return ThreadingHTTPServer((host, port), make_handler(ctx))


def main() -> None:
    parser = argparse.ArgumentParser(description="薄後端動態疊層輕量殼 Web 服務")
    parser.add_argument("--data-root", type=pathlib.Path, default=REPO_ROOT / "pilot_data")
    parser.add_argument("--media-root", type=pathlib.Path, default=None, help="唯讀原始圖檔根目錄（預設 DATA_ROOT/media）")
    parser.add_argument("--host", default="127.0.0.1", help="監聽位址（NAS Docker 可設 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="監聽埠號（預設 8765）")
    parser.add_argument("--read-only", action="store_true", help="唯讀模式：停用所有編輯與寫入 API（也可設環境變數 ARCHIVE_READ_ONLY=1）")
    parser.add_argument("--auth-user", default=None, help="HTTP Basic Auth 帳號（預設 reader 或環境變數 ARCHIVE_AUTH_USER）")
    parser.add_argument("--auth-pass", default=None, help="HTTP Basic Auth 密碼（建議改由環境變數 ARCHIVE_AUTH_PASS 傳入）")
    args = parser.parse_args()

    db_path = args.data_root / "db" / "archive.sqlite"
    if not db_path.exists():
        print(f"錯誤：找不到資料庫 {db_path}", file=sys.stderr)
        raise SystemExit(1)

    read_only = args.read_only or os.environ.get("ARCHIVE_READ_ONLY", "").strip().lower() in ("1", "true", "yes")
    auth_user = args.auth_user if args.auth_user is not None else os.environ.get("ARCHIVE_AUTH_USER")
    auth_pass = args.auth_pass if args.auth_pass is not None else os.environ.get("ARCHIVE_AUTH_PASS")

    httpd = create_server(
        args.data_root,
        host=args.host,
        port=args.port,
        media_root=args.media_root,
        read_only=read_only,
        auth_user=auth_user,
        auth_pass=auth_pass,
    )
    flags = []
    if read_only:
        flags.append("READ_ONLY")
    if auth_pass:
        flags.append(f"BASIC_AUTH(user={(auth_user or 'reader').strip() or 'reader'})")
    mode_txt = f" [{' + '.join(flags)}]" if flags else ""
    print(f"文檔翻譯輕量殼已啟動：http://{args.host}:{args.port}/{mode_txt}  (DATA_ROOT={args.data_root.resolve()})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在關閉服務...", flush=True)
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
