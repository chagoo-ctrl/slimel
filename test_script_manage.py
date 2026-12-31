#!/usr/bin/env python3
"""0.2.3「设置 → 脚本管理」回归。

覆盖 ScriptManager 的禁用 / 启用 / 删除 / 全局开关、设置菜单入口，以及
ScriptMenuHost 的管理页构建与确认页 / 启停 / 删除回调（SM-1 ~ SM-4）。

运行：python test_script_manage.py  或  pytest test_script_manage.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime import SlimeConfig
from slime.config.persist import load_prefs, save_pref
from slime.script.manager import BUILTIN_SCRIPT_IDS, ScriptManager
from slime.script_host import ScriptMenuHost
from slime.ui.menu.builder import build_settings_submenu
from slime.ui.menu.view import SlimeMenu


def _make_script(
    root: Path, script_id: str, *, type_: str = "tool", sentinel: Path | None = None, deps: list | None = None
):
    """造一个最小可用脚本包；brain 提供 update，tool 提供 run。

    entry 留空走默认：tool→``<目录名>:run``、brain→``<目录名>:update``。
    """
    d = root / script_id
    d.mkdir(parents=True, exist_ok=True)
    dep_str = ""
    if deps:
        dep_str = "\n[project]\ndependencies = " + repr(deps)
    (d / "pyproject.toml").write_text(
        f"""
[tool.slimel.script]
id = "{script_id}"
name = "{script_id}"
type = "{type_}"
slot_size = 10
{dep_str}
""",
        encoding="utf-8",
    )
    if type_ == "brain":
        body = "def update(ctx):\n    return None\n"
    else:
        body = "def run(ctx):\n    return True\n"
    if sentinel is not None:
        body = f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n" + body
    (d / "__init__.py").write_text(body, encoding="utf-8")
    return d


def _mgr(tmp: Path, *, allow_third_party: bool = True) -> tuple[ScriptManager, Path]:
    scripts = tmp / "scripts"
    cfg_dir = tmp / "cfg"
    mgr = ScriptManager(SlimeConfig(), scripts, cfg_dir, allow_third_party=allow_third_party)
    return mgr, scripts


# ---------------------------------------------------------------------------
# SM-3 禁用 / 启用
# ---------------------------------------------------------------------------
def test_disable_and_enable_preserves_base_id():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        _make_script(scripts, "ext_tool")
        mgr.load_all()
        before = mgr.get_script("ext_tool").base_id
        assert before is not None

        assert mgr.disable_script("ext_tool") is True
        assert "ext_tool" not in mgr.scripts
        assert "ext_tool" in mgr.disabled_ids
        assert mgr.get_menu_items() == []
        manage = {r["script_id"]: r for r in mgr.get_manage_items()}
        assert manage["ext_tool"]["state"] == "disabled"

        # 重启（同 config_dir 新 manager）后仍是禁用
        mgr2 = ScriptManager(SlimeConfig(), scripts, tmp / "cfg", allow_third_party=True)
        mgr2.load_all()
        assert "ext_tool" not in mgr2.scripts
        assert "ext_tool" in mgr2.disabled_ids
        mgr2.shutdown()

        # 重新启用：能加载且 base_id 不漂
        assert mgr.enable_script("ext_tool") is True
        inst = mgr.get_script("ext_tool")
        assert inst is not None and inst.base_id == before
        assert mgr.get_menu_items()
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_disable_builtin_allowed():
    tmp = Path(tempfile.mkdtemp())
    try:
        builtin_id = sorted(BUILTIN_SCRIPT_IDS)[0]
        mgr, scripts = _mgr(tmp, allow_third_party=False)
        _make_script(scripts, builtin_id)
        mgr.load_all()
        assert mgr.disable_script(builtin_id) is True
        assert builtin_id not in mgr.scripts
        assert builtin_id in mgr.disabled_ids
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_global_off_and_disable_are_independent():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp, allow_third_party=True)
        _make_script(scripts, "ext_tool")
        mgr.load_all()
        # 关全局后第三方被卸载进 blocked，但不应混入 disabled
        mgr.set_allow_third_party(False)
        assert "ext_tool" not in mgr.scripts
        assert "ext_tool" not in mgr.disabled_ids
        assert [sid for sid, _ in mgr.blocked_scripts] == ["ext_tool"]
        # 再开回来仍可加载
        mgr.set_allow_third_party(True)
        assert "ext_tool" in mgr.scripts
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_disabled_json_corrupt_selfheals():
    tmp = Path(tempfile.mkdtemp())
    try:
        cfg_dir = tmp / "cfg"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "_disabled.json").write_text("{not json", encoding="utf-8")
        mgr = ScriptManager(SlimeConfig(), tmp / "scripts", cfg_dir, allow_third_party=True)
        assert mgr.disabled_ids == set()
        # 损坏文件应被备份重建，不阻断加载
        _make_script(tmp / "scripts", "ext_tool")
        assert mgr.load_all() == ["ext_tool"]
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_manage_items_broken_state():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        _make_script(scripts, "broken_tool", deps=["this_pkg_does_not_exist_xyz"])
        mgr.load_all()
        records = {r["script_id"]: r for r in mgr.get_manage_items()}
        assert records["broken_tool"]["state"] == "broken"
        assert records["broken_tool"]["can_delete"] is True
        assert "this_pkg_does_not_exist_xyz" in records["broken_tool"]["missing_deps"]
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# SM-4 删除
# ---------------------------------------------------------------------------
def test_delete_third_party_cleans_records():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        d = _make_script(scripts, "ext_tool")
        mgr.load_all()
        cfg_json = tmp / "cfg" / "ext_tool.json"
        assert cfg_json.exists()

        ok, reason = mgr.delete_script("ext_tool")
        assert ok is True, reason
        assert not d.exists()
        assert not cfg_json.exists()
        assert "ext_tool" not in mgr.scripts
        assert "ext_tool" not in mgr.disabled_ids
        assert mgr.allocator.get_base_id("ext_tool") is None
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_builtin_rejected():
    tmp = Path(tempfile.mkdtemp())
    try:
        builtin_id = sorted(BUILTIN_SCRIPT_IDS)[0]
        mgr, scripts = _mgr(tmp, allow_third_party=False)
        d = _make_script(scripts, builtin_id)
        mgr.load_all()
        ok, reason = mgr.delete_script(builtin_id)
        assert ok is False and "内置" in reason
        assert d.exists()
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_symlink_rejected():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        real_dir = tmp / "real_ext_tool"
        real_dir.mkdir(parents=True, exist_ok=True)
        (real_dir / "pyproject.toml").write_text(
            '[tool.slimel.script]\nid = "ext_tool"\nname = "ext_tool"\ntype = "tool"\nslot_size = 10\n',
            encoding="utf-8",
        )
        (real_dir / "__init__.py").write_text("def run(ctx):\n    return True\n", encoding="utf-8")
        link = scripts / "ext_tool"
        try:
            os.symlink(real_dir, link)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
            import pytest

            pytest.skip("当前环境不支持符号链接")
        mgr.load_all()
        assert "ext_tool" in mgr.scripts  # symlink 目录能被扫描加载
        ok, reason = mgr.delete_script("ext_tool")
        assert ok is False and "符号链接" in reason
        assert real_dir.exists() and link.exists()
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_outside_root_rejected():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        outside = tmp / "outside" / "evil"
        outside.mkdir(parents=True, exist_ok=True)
        mgr.disabled_scripts["evil"] = {"name": "evil", "type": "tool", "path": outside, "builtin": False}
        ok, reason = mgr.delete_script("evil")
        assert ok is False and "脚本根目录" in reason
        assert outside.exists()
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_rmtree_failure_keeps_records(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    orig_rmtree = shutil.rmtree
    try:
        mgr, scripts = _mgr(tmp)
        _make_script(scripts, "ext_tool")
        mgr.load_all()

        def boom(path, *a, **k):
            raise OSError("磁盘只读")

        monkeypatch.setattr(shutil, "rmtree", boom)
        ok, reason = mgr.delete_script("ext_tool")
        assert ok is False and "删除失败" in reason
        # 目录删不掉时记录应保留
        assert "ext_tool" not in mgr.disabled_ids
        mgr.shutdown()
    finally:
        orig_rmtree(tmp, ignore_errors=True)


def test_delete_disabled_script():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        d = _make_script(scripts, "ext_tool")
        mgr.load_all()
        mgr.disable_script("ext_tool")
        assert "ext_tool" not in mgr.scripts

        ok, reason = mgr.delete_script("ext_tool")
        assert ok is True, reason
        assert not d.exists()
        assert "ext_tool" not in mgr.disabled_ids
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# SM-1 设置菜单入口 + 管理页
# ---------------------------------------------------------------------------
class _FakeAutostart:
    def build_menu(self, host):
        return [("（无）", None)]

    def reset_after_reload(self, ctx, script_id=None):
        pass

    def forget(self, script_id):
        pass


class _Host:
    """有 script_host 的宿主：settings 菜单应包含「脚本管理」。"""

    def __init__(self, mgr, menu):
        self.cfg = SlimeConfig()
        self.script_mgr = mgr
        self.menu = menu
        self.autostart = _FakeAutostart()
        self.script_host = ScriptMenuHost(self.cfg, self._root_menu_items)

    def _start_demo(self):
        pass

    def _toggle_wander(self):
        pass

    def _cycle_text_theme(self):
        pass

    def _toggle_menu_bold(self):
        pass

    def _toggle_refract(self):
        return True

    def _root_menu_items(self):
        return [
            ("设置", ("submenu", build_settings_submenu(self))),
            ("脚本", ("submenu", self.script_host.build_script_menu(self))),
            ("退出", None),
        ]

    def _reload_scripts(self):
        self.script_mgr.reload_all(ctx=self)

    def _set_allow_third_party(self, enabled):
        self.cfg.allow_third_party_scripts = bool(enabled)
        self.script_mgr.set_allow_third_party(enabled, ctx=self)


def test_settings_menu_contains_manage_entry():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        _make_script(scripts, "ext_tool")
        mgr.load_all()
        menu = SlimeMenu(SlimeConfig())
        host = _Host(mgr, menu)

        items = build_settings_submenu(host)
        labels = [lab for lab, _ in items]
        assert "脚本管理" in labels
        entry = next(p for lab, p in items if lab == "脚本管理")
        assert isinstance(entry, tuple) and entry[0] == "submenu"
        # 位于「开机自启动」之后
        assert labels.index("脚本管理") > labels.index("开机自启动")
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_settings_menu_without_script_host_does_not_crash():
    class PlainHost:
        def __init__(self):
            self.cfg = SlimeConfig()
            self.autostart = _FakeAutostart()

        def _start_demo(self):
            pass

        def _toggle_wander(self):
            pass

        def _cycle_text_theme(self):
            pass

        def _toggle_menu_bold(self):
            pass

    items = build_settings_submenu(PlainHost())
    assert all(lab != "脚本管理" for lab, _ in items)


def test_manage_menu_and_toggle_flow():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp, allow_third_party=False)
        _make_script(scripts, "ext_tool")
        mgr.load_all()
        assert [sid for sid, _ in mgr.blocked_scripts] == ["ext_tool"]

        menu = SlimeMenu(SlimeConfig())
        host = _Host(mgr, menu)
        items = host.script_host.build_manage_menu(host)
        labels = [lab for lab, _ in items]
        assert any("允许第三方脚本：关" in s for s in labels)
        assert any("已拦截 1 个第三方脚本" in s for s in labels)

        # 打开确认页：不应触发 setter
        toggle = next(cb for lab, cb in items if "允许第三方脚本" in lab)
        assert toggle() is True
        assert menu.model.stack[-1][0] == "开启第三方脚本"
        assert host.cfg.allow_third_party_scripts is False

        # 「取消」= 返回（BACK 节点，无 callback，等价点击返回项），不触发 setter
        cancel = next(n for n in menu.model.visible_nodes() if n.label == "✗ 取消")
        assert cancel.kind.name == "BACK"
        menu.model.go_back()
        assert host.cfg.allow_third_party_scripts is False

        # 再次进入确认页并「确认开启」→ 触发 setter 并加载第三方
        host.script_host.open_allow_confirm(host)
        confirm = next(n for n in menu.model.visible_nodes() if n.label == "✓ 确认开启")
        confirm.callback()
        assert host.cfg.allow_third_party_scripts is True
        assert "ext_tool" in mgr.scripts

        # 关闭：直接生效，不弹确认
        host.script_host.toggle_allow_third_party(host)
        assert host.cfg.allow_third_party_scripts is False
        assert "ext_tool" not in mgr.scripts
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_manage_script_toggle_and_delete_flow():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp)
        d = _make_script(scripts, "ext_tool")
        mgr.load_all()

        menu = SlimeMenu(SlimeConfig())
        host = _Host(mgr, menu)

        # 禁用
        page = host.script_host.build_script_manage_items(host, "ext_tool")
        labels = [lab for lab, _ in page]
        assert any("状态：启用中" in s for s in labels)
        disable_cb = next(cb for lab, cb in page if lab == "○ 禁用脚本")
        assert disable_cb() is True
        assert "ext_tool" not in mgr.scripts

        # 启用
        page = host.script_host.build_script_manage_items(host, "ext_tool")
        assert any("状态：已禁用" in s for s in [lab for lab, _ in page])
        enable_cb = next(cb for lab, cb in page if lab == "✓ 启用脚本")
        assert enable_cb() is True
        assert "ext_tool" in mgr.scripts

        # 删除：确认页 → 确认删除 → 目录消失
        page = host.script_host.build_script_manage_items(host, "ext_tool")
        del_cb = next(cb for lab, cb in page if "删除脚本" in lab)
        assert del_cb() is True
        assert menu.model.stack[-1][0].startswith("删除脚本·")
        confirm = next(n for n in menu.model.visible_nodes() if n.label == "✓ 确认删除")
        confirm.callback()
        assert not d.exists()
        assert "ext_tool" not in mgr.scripts
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_script_menu_blocked_hint_points_to_manage():
    tmp = Path(tempfile.mkdtemp())
    try:
        mgr, scripts = _mgr(tmp, allow_third_party=False)
        _make_script(scripts, "ext_tool")
        mgr.load_all()
        menu = SlimeMenu(SlimeConfig())
        host = _Host(mgr, menu)
        labels = [lab for lab, _ in host.script_host.build_script_menu(host)]
        assert any("⚠ 第三方脚本已禁用" in s and "（设置→脚本管理）" in s for s in labels)
        mgr.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# SM-2 全局开关落盘（14012 persistable）
# ---------------------------------------------------------------------------
def test_save_pref_14012_persists():
    tmp = Path(tempfile.mkdtemp())
    try:
        prefs = tmp / "user_prefs.json"
        assert save_pref(prefs, "allow_third_party_scripts", True) is True
        assert load_prefs(prefs)["allow_third_party_scripts"] is True
        assert save_pref(prefs, "allow_third_party_scripts", False) is True
        assert load_prefs(prefs)["allow_third_party_scripts"] is False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_ball_set_allow_third_party_wires_cfg_and_mgr():
    from slime_ball import SlimeBall

    tmp = Path(tempfile.mkdtemp())
    try:
        # 显式 config：prefs_path=None，不读写项目根的 user_prefs.json
        cfg = SlimeConfig()
        w = SlimeBall(config=cfg)
        w.timer.stop()
        try:
            assert w.script_mgr.allow_third_party is False
            assert w._set_allow_third_party(True) is True
            assert cfg.allow_third_party_scripts is True
            assert w.script_mgr.allow_third_party is True
            assert w._set_allow_third_party(False) is True
            assert cfg.allow_third_party_scripts is False
            assert w.script_mgr.allow_third_party is False
        finally:
            w.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
