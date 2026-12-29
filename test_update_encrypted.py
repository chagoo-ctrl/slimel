"""加密包安装测试：与服务器 crypto_tool.py 的 SLIMEENC1 格式互通。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from slime.update.engine import UpdateEngine

MAGIC = b"SLIMEENC1"


def _encrypt(data: bytes, password: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000).derive(password.encode())
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


class _Resp:
    def __init__(self, data):
        self.data = data
        self.headers = {"Content-Length": str(len(data))}

    def read(self, n=-1):
        if n is None or n < 0:
            out, self.data = self.data, b""
            return out
        out, self.data = self.data[:n], self.data[n:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Host:
    def status(self):
        return {"core_running": False}

    def stop_core(self, timeout=20.0):
        return True

    def start_core(self):
        return True

    def wait_core_ready(self, timeout=30.0):
        return True

    def unload_script(self, sid, timeout=15.0):
        return True

    def load_script(self, sid, timeout=30.0):
        return True


def main() -> int:
    failures = []

    def check(name, ok, detail=""):
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    tmp = Path(tempfile.mkdtemp())
    root = tmp / "install"
    (root / "slime").mkdir(parents=True)
    (root / "slime" / "__init__.py").write_text("OLD", encoding="utf-8")
    (root / "slime_ball.py").write_text("OLD", encoding="utf-8")
    (root / "slime-version.json").write_text('{"version":"0.1.32"}', encoding="utf-8")

    plain = tmp / "core.zip"
    with zipfile.ZipFile(plain, "w") as zf:
        zf.writestr("slime_v0.1.33/slime/__init__.py", "NEW")
        zf.writestr("slime_v0.1.33/slime_ball.py", "NEW")
        zf.writestr("slime_v0.1.33/slime-version.json", '{"version":"0.1.33"}')
    plain_bytes = plain.read_bytes()
    enc_bytes = _encrypt(plain_bytes, "test-pass")
    manifest = {
        "schema": 1,
        "channel": "stable",
        "generated_at": "2026-12-10T00:00:00+08:00",
        "core": {
            "id": "core",
            "version": "0.1.33",
            "url": "https://sagehuang.com/software/slime/slime_versions/slime-0.1.33.zip.enc",
            "sha256": hashlib.sha256(enc_bytes).hexdigest(),
            "size": len(enc_bytes),
            "plain_sha256": hashlib.sha256(plain_bytes).hexdigest(),
            "plain_size": len(plain_bytes),
            "encrypted": True,
            "package_format": "aes-gcm-v1",
            "restart": "core",
        },
        "scripts": [],
    }
    manifest_bytes = json.dumps(manifest).encode()

    def fake(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        return _Resp(manifest_bytes if "manifest.json" in url else enc_bytes)

    engine = UpdateEngine(
        root,
        "https://sagehuang.com/software/slime/update/manifest.json",
        password="test-pass",
        host=_Host(),
        current_version="0.1.32",
    )
    with patch.object(urllib.request, "urlopen", side_effect=fake):
        result = engine.install(engine.check())
    check("加密包安装成功", result.get("ok") is True, result)
    check("版本 0.1.33", json.loads((root / "slime-version.json").read_text())["version"] == "0.1.33")
    check("明文替换", (root / "slime_ball.py").read_text() == "NEW")

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n===== 加密包测试：%d 通过 / %d 失败 =====" % (3 - len(failures), len(failures)))
    assert not failures, failures
    return 0


def test_test_update_encrypted():
    main()
