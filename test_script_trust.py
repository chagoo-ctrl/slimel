#!/usr/bin/env python3
"""AUD1-1 回归：脚本信任边界（默认只加载内置脚本，第三方脚本不导入）。"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime.config import SlimeConfig
from slime.script.manager import BUILTIN_SCRIPT_IDS, ScriptManager


def _make_script(root: Path, script_id: str, sentinel: Path):
    d = root / script_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(
        f"""
[tool.slimel.script]
id = "{script_id}"
name = "{script_id}"
type = "tool"
slot_size = 10
""",
        encoding="utf-8",
    )
    # 导入期副作用：用来证明被拦下的脚本连 exec_module 都没跑
    (d / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\ndef run(ctx):\n    return True\n",
        encoding="utf-8",
    )
    return d


def test_config_defaults_off():
    assert SlimeConfig().allow_third_party_scripts is False


def test_third_party_blocked_and_not_executed():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts = tmp / "scripts"
        sentinel = tmp / "sentinel.txt"
        _make_script(scripts, "ext_tool", sentinel)
        mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg", allow_third_party=False)
        ids = mgr.load_all()
        assert ids == [], "第三方脚本不应被加载"
        assert not sentinel.exists(), "被拦脚本的模块代码不应被执行"
        assert [sid for sid, _ in mgr.blocked_scripts] == ["ext_tool"]
        assert mgr.get_menu_items() == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_third_party_allowed_when_enabled():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts = tmp / "scripts"
        sentinel = tmp / "sentinel.txt"
        _make_script(scripts, "ext_tool", sentinel)
        mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg", allow_third_party=True)
        ids = mgr.load_all()
        assert ids == ["ext_tool"], f"开启后应加载：{ids}"
        assert sentinel.exists(), "开启后模块应被导入"
        assert mgr.blocked_scripts == []
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_builtin_id_not_blocked():
    tmp = Path(tempfile.mkdtemp())
    try:
        builtin_id = sorted(BUILTIN_SCRIPT_IDS)[0]
        scripts = tmp / "scripts"
        sentinel = tmp / "sentinel.txt"
        _make_script(scripts, builtin_id, sentinel)
        mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg", allow_third_party=False)
        ids = mgr.load_all()
        assert ids == [builtin_id], f"内置脚本不应被信任边界拦下：{ids}"
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_ball_wires_flag_and_menu_hint():
    """主程序默认把信任边界接上，并在脚本菜单里提示被禁用的第三方脚本。"""
    from slime_ball import SlimeBall

    w = SlimeBall()
    w.timer.stop()
    try:
        assert w.script_mgr.allow_third_party is False
        w.script_mgr.blocked_scripts = [("ext_tool", "/tmp/ext_tool")]
        labels = [label for label, _cb in w.script_host.build_script_menu(w)]
        assert any("第三方脚本已禁用" in s for s in labels), labels
    finally:
        w.shutdown()
