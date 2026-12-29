"""HTTPS 下载：.part、大小上限、重试、边下边算 sha256。"""

from __future__ import annotations

import hashlib
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


class DownloadError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or code)


def with_token(url: str, token: str | None) -> str:
    if not token:
        return url
    parts = urlsplit(url)
    query = parts.query
    token = token.strip()
    if query:
        query = f"{query}&{token}"
    else:
        query = token
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


_DEFAULT_UA = "Slimel-Updater/0.0.0"


def _open(url: str, timeout: float, ua: str = _DEFAULT_UA):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - URL 已由清单白名单校验


def download_file(
    url: str,
    dest: str | Path,
    *,
    max_bytes: int,
    timeout: float = 15.0,
    retries: int = 3,
    token: str | None = None,
    ua: str = _DEFAULT_UA,
) -> tuple[str, int]:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    target = with_token(url, token)
    last_exc: Exception | None = None
    for attempt in range(retries):
        part = dest.with_suffix(dest.suffix + ".part")
        h = hashlib.sha256()
        size = 0
        try:
            if part.exists():
                part.unlink()
            with _open(target, timeout, ua) as resp, open(part, "wb") as out:
                length = resp.headers.get("Content-Length")
                if length and int(length) > max_bytes:
                    raise DownloadError("TOO_LARGE", f"文件超过上限：{length} > {max_bytes}")
                while True:
                    chunk = resp.read(1024 * 128)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise DownloadError("TOO_LARGE", f"文件超过上限：{max_bytes}")
                    h.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            os.replace(part, dest)
            return h.hexdigest(), size
        except DownloadError:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            if attempt + 1 < retries:
                time.sleep(2**attempt)
    raise DownloadError("NETWORK", f"下载失败：{last_exc}")
