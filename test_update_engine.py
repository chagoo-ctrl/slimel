"""更新引擎端到端（假 HTTP + 临时安装根）。"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from slime.update.engine import UpdateEngine


class _Resp:
    def __init__(self, data: bytes):
        self._data = data
        self.headers = {"Content-Length": str(len(data))}

    def read(self, n=-1):
        if n is None or n < 0:
            out, self._data = self._data, b""
            return out
        out, self._data = self._data[:n], self._data[n:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Host:
    def __init__(self):
        self.calls = []
        self.running = True

    def status(self):
        return {"core_running": self.running, "node_id": "node-1"}

    def stop_core(self, timeout):
        self.calls.append("stop")
        self.running = False
        return True

    def start_core(self):
        self.calls.append("start")
        self.running = True
        return True

    def wait_core_ready(self, timeout):
        return True

    def unload_script(self, sid, timeout):
        self.calls.append(("unload", sid))
        return True

    def load_script(self, sid, timeout):
        self.calls.append(("load", sid))
        return True

    def restart_core(self, timeout=30.0):
        return self.stop_core(timeout) and self.start_core() and self.wait_core_ready(timeout)


def _build_zip(path: Path, files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text)


def main() -> int:
    failures = []

    def check(name, ok, detail=""):
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    tmp = Path(tempfile.mkdtemp())
    root = tmp / "install"
    root.mkdir()
    (root / "slime").mkdir()
    (root / "slime" / "__init__.py").write_text("OLD", encoding="utf-8")
    (root / "slime_ball.py").write_text("OLD", encoding="utf-8")
    (root / "slime-version.json").write_text('{"version":"0.1.32"}', encoding="utf-8")
    scripts = root / "slime" / "script" / "scripts" / "lan_printer_fabric"
    scripts.mkdir(parents=True)
    (scripts / "__init__.py").write_text("OLD", encoding="utf-8")
    (scripts / "pyproject.toml").write_text('[project]\nversion = "1.11"\n', encoding="utf-8")
    (scripts / "user.txt").write_text("KEEP", encoding="utf-8")

    pkg = tmp / "core.zip"
    _build_zip(
        pkg,
        {
            "slime_v0.1.33/slime/__init__.py": "NEW",
            "slime_v0.1.33/slime_ball.py": "NEW",
            "slime_v0.1.33/slime-version.json": '{"version":"0.1.33"}',
        },
    )
    raw = pkg.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    manifest = {
        "schema": 1,
        "channel": "stable",
        "generated_at": "2026-12-10T00:00:00+08:00",
        "core": {
            "id": "core",
            "version": "0.1.33",
            "url": "https://sagehuang.com/software/slime/slime_versions/slime-0.1.33.zip",
            "sha256": sha,
            "size": len(raw),
            "plain_sha256": sha,
            "plain_size": len(raw),
            "encrypted": False,
            "package_format": "zip",
            "restart": "core",
        },
        "scripts": [],
    }
    manifest_raw = json.dumps(manifest).encode()

    def fake_urlopen(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "manifest.json" in url:
            return _Resp(manifest_raw)
        return _Resp(raw)

    host = _Host()
    engine = UpdateEngine(
        root, "https://sagehuang.com/software/slime/update/manifest.json", host=host, current_version="0.1.32"
    )
    with patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
        plan = engine.check()
        check("检测到 core 更新", plan.available and plan.core is not None, plan.to_result())
        result = engine.install(plan)

    check("安装结果 ok", result.get("ok") is True, result)
    check("core 已替换", (root / "slime" / "__init__.py").read_text(encoding="utf-8") == "NEW")
    check("入口已替换", (root / "slime_ball.py").read_text(encoding="utf-8") == "NEW")
    check("版本已写", json.loads((root / "slime-version.json").read_text())["version"] == "0.1.33")
    check("用户脚本保留", (scripts / "user.txt").read_text(encoding="utf-8") == "KEEP")
    check("脚本版本保留", "1.11" in (scripts / "pyproject.toml").read_text(encoding="utf-8"))
    check("停止再启动", host.calls == ["stop", "start"], host.calls)
    check("备份索引存在", (root / "backup" / "index.json").exists())

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n===== 更新引擎测试：%d 通过 / %d 失败 =====" % (8 - len(failures), len(failures)))
    assert not failures, failures
    return 0


def test_test_update_engine():
    main()
