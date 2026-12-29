"""DEP-1 版本号单一事实源回归测试。

覆盖：
- ``core_version`` 从 slime-version.json 读取、缺失/损坏时回退；
- ``UpdateEngine._user_agent`` 的 UA 随 slime-version.json 动态取值（不再硬编码）。
"""

from __future__ import annotations

import json

from slime.update.engine import UpdateEngine
from slime.update.state import core_version


def test_core_version_reads_json(tmp_path):
    (tmp_path / "slime-version.json").write_text(json.dumps({"version": "0.2.1"}), encoding="utf-8")
    assert core_version(tmp_path) == "0.2.1"


def test_core_version_fallback_on_missing(tmp_path):
    assert core_version(tmp_path) == "0.0.0"


def test_core_version_fallback_on_broken(tmp_path):
    (tmp_path / "slime-version.json").write_text("{broken", encoding="utf-8")
    assert core_version(tmp_path) == "0.0.0"


def test_user_agent_dynamic(tmp_path):
    (tmp_path / "slime-version.json").write_text(json.dumps({"version": "0.2.1"}), encoding="utf-8")
    eng = UpdateEngine(tmp_path, "https://example.com/manifest.json")
    assert eng._user_agent() == "Slimel-Updater/0.2.1"
