#!/usr/bin/env python3
"""媒體儲存抽象層（MediaStorage），預設本機／NAS 檔案系統，預留物件儲存擴充介面。"""
from __future__ import annotations

import mimetypes
import pathlib
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class MediaObject:
    """媒體讀取結果：本機路徑或遠端轉址 URL。"""

    local_path: pathlib.Path | None = None
    redirect_url: str | None = None
    content_type: str = "application/octet-stream"


class MediaStorage(Protocol):
    """媒體讀取介面：隔離本機磁碟、NAS 與未來雲端 R2／S3 實作。"""

    def resolve_cache(self, rel_path: str) -> MediaObject | None: ...

    def resolve_media(self, rel_path: str) -> MediaObject | None: ...


def _safe_join(root: pathlib.Path, rel_path: str) -> pathlib.Path | None:
    """安全拼接相對路徑，阻擋路徑穿越（..）與絕對路徑。"""
    clean = rel_path.lstrip("/")
    if not clean:
        return None
    base = root.resolve()
    candidate = (base / clean).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    return candidate


def _guess_mime(path: pathlib.Path) -> str:
    ext = path.suffix.lower()
    if ext == ".webp":
        return "image/webp"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext in (".tif", ".tiff"):
        return "image/tiff"
    mime, _ = mimetypes.guess_type(str(path))
    return mime or "application/octet-stream"


class LocalMediaStorage:
    """本機／NAS 檔案系統媒體讀取實作（對應方案 5-C／5-A）。"""

    def __init__(self, data_root: pathlib.Path, media_root: pathlib.Path | None = None) -> None:
        self.data_root = data_root.resolve()
        self.media_root = media_root.resolve() if media_root else (self.data_root / "media").resolve()

    def resolve_cache(self, rel_path: str) -> MediaObject | None:
        p = _safe_join(self.data_root, rel_path)
        if p is None or not p.is_file():
            return None
        return MediaObject(local_path=p, content_type=_guess_mime(p))

    def resolve_media(self, rel_path: str) -> MediaObject | None:
        for base in (self.media_root, self.data_root):
            p = _safe_join(base, rel_path)
            if p is not None and p.is_file():
                return MediaObject(local_path=p, content_type=_guess_mime(p))
        return None


class PrefixUrlMediaStorage:
    """物件儲存（R2／S3／CDN）URL 前綴讀取實作（預留方案 5-B 介面）。"""

    def __init__(self, cache_base_url: str, media_base_url: str) -> None:
        self.cache_base_url = cache_base_url.rstrip("/")
        self.media_base_url = media_base_url.rstrip("/")

    def resolve_cache(self, rel_path: str) -> MediaObject | None:
        clean = rel_path.lstrip("/")
        if not clean or ".." in pathlib.PurePosixPath(clean).parts:
            return None
        return MediaObject(redirect_url=f"{self.cache_base_url}/{clean}")

    def resolve_media(self, rel_path: str) -> MediaObject | None:
        clean = rel_path.lstrip("/")
        if not clean or ".." in pathlib.PurePosixPath(clean).parts:
            return None
        return MediaObject(redirect_url=f"{self.media_base_url}/{clean}")
