"""哈希、AES-GCM 解密、zip 安全解压。"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path, PurePosixPath

from .manifest import Component

_ALLOWED_SUFFIXES = {
    ".py",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".png",
    ".ico",
    ".dll",
    ".pyd",
    ".exe",
    ".bat",
    ".ps1",
    ".sh",
    ".cfg",
    ".ini",
    ".yml",
    ".yaml",
    ".gitkeep",
    ".gitignore",
}
_MAGIC = b"SLIMEENC1"
_SALT_LEN = 16
_NONCE_LEN = 12
_ITERATIONS = 600_000


class VerifyError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or code)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_hash(path: str | Path, expected: str, field_name: str = "sha256") -> None:
    actual = sha256_file(path)
    if actual.lower() != str(expected).lower():
        raise VerifyError("HASH_MISMATCH", f"{field_name} 不一致：{actual} != {expected}")


def decrypt_package(src: str | Path, dst: str | Path, password: str) -> None:
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except ImportError as exc:
        raise VerifyError("CRYPTO_MISSING", "缺少 cryptography，无法解密更新包") from exc
    blob = Path(src).read_bytes()
    if len(blob) < len(_MAGIC) + _SALT_LEN + _NONCE_LEN or blob[: len(_MAGIC)] != _MAGIC:
        raise VerifyError("DECRYPT_FAILED", "密文格式无效")
    off = len(_MAGIC)
    salt = blob[off : off + _SALT_LEN]
    off += _SALT_LEN
    nonce = blob[off : off + _NONCE_LEN]
    off += _NONCE_LEN
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=_ITERATIONS)
    key = kdf.derive(password.encode("utf-8"))
    try:
        data = AESGCM(key).decrypt(nonce, blob[off:], _MAGIC)
    except Exception as exc:  # noqa: BLE001
        raise VerifyError("DECRYPT_FAILED", "解密失败：密码错误或文件被篡改") from exc
    Path(dst).write_bytes(data)


def verify_component(component: Component, path: str | Path) -> None:
    size = Path(path).stat().st_size
    if size != component.size:
        raise VerifyError("SIZE_MISMATCH", f"下载大小不一致：{size} != {component.size}")
    verify_hash(path, component.sha256, "sha256")


def prepare_zip(
    component: Component, downloaded: str | Path, zip_path: str | Path, password: str | None = None
) -> Path:
    downloaded = Path(downloaded)
    zip_path = Path(zip_path)
    verify_component(component, downloaded)
    if component.encrypted:
        if not password:
            raise VerifyError("PASSWORD_MISSING", "缺少包密码")
        decrypt_package(downloaded, zip_path, password)
    else:
        zip_path.write_bytes(downloaded.read_bytes())
    if component.plain_sha256:
        verify_hash(zip_path, component.plain_sha256, "plain_sha256")
    if component.plain_size and zip_path.stat().st_size != component.plain_size:
        raise VerifyError("SIZE_MISMATCH", "明文大小不一致")
    return zip_path


def _safe_name(name: str) -> PurePosixPath:
    if "\\" in name or ":" in name:
        raise VerifyError("ZIP_SLIP", f"非法 zip 路径：{name!r}")
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or (p.drive if hasattr(p, "drive") else ""):
        raise VerifyError("ZIP_SLIP", f"非法 zip 路径：{name!r}")
    return p


def safe_extract_zip(
    zip_path: str | Path, dest: str | Path, max_files: int = 5000, max_total_size: int = 200 * 1024 * 1024
) -> Path:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        zf_ctx = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise VerifyError("ZIP_INVALID", f"zip 无法打开：{exc}") from exc
    with zf_ctx as zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise VerifyError("ZIP_TOO_MANY", "zip 文件数过多")
        for info in infos:
            p = _safe_name(info.filename)
            if info.is_dir():
                continue
            suffix = p.suffix.lower()
            if suffix not in _ALLOWED_SUFFIXES and p.name not in (".gitignore", ".gitkeep"):
                raise VerifyError("ZIP_SUFFIX", f"不允许的文件类型：{p}")
            total += info.file_size
            if total > max_total_size:
                raise VerifyError("ZIP_TOO_LARGE", "zip 解压后体积超限")
            target = dest.joinpath(*p.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1024 * 128)
                    if not chunk:
                        break
                    out.write(chunk)
    return dest
