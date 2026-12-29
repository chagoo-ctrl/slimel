"""AUD1-3：版本号三处一致 + ``_read_version`` 回退回归测试。

三处事实源：``pyproject.toml [project].version``、``slime-version.json``、
``slime.__version__`` 必须相等；``_read_version`` 对缺失 / 损坏 / 缺字段
JSON 返回回退值且不抛异常。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

try:  # Python 3.11+ 标准库；3.10 回退第三方 tomli（pyproject 已声明环境标记依赖）
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 仅在 Python 3.10 走这里
    import tomli as tomllib  # type: ignore[no-redef]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = Path(__file__).resolve().parent


def test_version_sources_consistent():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    py_version = pyproject["project"]["version"]
    json_version = json.loads((ROOT / "slime-version.json").read_text(encoding="utf-8"))["version"]

    import slime

    assert slime.__version__ == json_version == py_version


def test_read_version_reads_value(tmp_path):
    from slime import _read_version

    p = tmp_path / "slime-version.json"
    p.write_text(json.dumps({"version": "0.2.0"}), encoding="utf-8")
    assert _read_version(p) == "0.2.0"


def test_read_version_fallback_missing(tmp_path):
    from slime import _read_version

    assert _read_version(tmp_path / "slime-version.json") == "0.0.0"


def test_read_version_fallback_broken(tmp_path):
    from slime import _read_version

    p = tmp_path / "slime-version.json"
    p.write_text("{broken json", encoding="utf-8")
    assert _read_version(p) == "0.0.0"


def test_read_version_fallback_missing_field(tmp_path):
    from slime import _read_version

    p = tmp_path / "slime-version.json"
    p.write_text(json.dumps({"installed_at": "2026-12-14"}), encoding="utf-8")
    assert _read_version(p) == "0.0.0"
