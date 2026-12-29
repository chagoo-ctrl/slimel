"""更新链路补充覆盖：BackupManager 备份/恢复/裁剪 + UpdateService 只读菜单数据与开关。

只做本地临时目录操作，不发网络请求、不弹对话框。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from slime.update.backup import BackupError, BackupManager
from slime.update.engine import Plan
from slime.update.schedule import Schedule
from slime.update.service import UpdateService
from slime.update.state import atomic_write_json


def _make_core_tree(root: Path) -> None:
    (root / "slime").mkdir(parents=True)
    (root / "slime" / "__init__.py").write_text("# core\n", encoding="utf-8")
    (root / "slime_ball.py").write_text("# ball\n", encoding="utf-8")
    (root / "slime-version.json").write_text(json.dumps({"version": "0.1.34"}), encoding="utf-8")
    sdir = root / "slime" / "script" / "scripts" / "demo_script"
    sdir.mkdir(parents=True)
    (sdir / "__init__.py").write_text("# script\n", encoding="utf-8")


def test_backup_core_creates_snapshot_and_index(tmp_path):
    _make_core_tree(tmp_path)
    mgr = BackupManager(tmp_path, keep_core=5, keep_scripts=10)
    dest = mgr.backup_core("0.1.34")
    assert (dest / "slime" / "__init__.py").is_file()
    assert (dest / "slime_ball.py").is_file()
    assert (dest / "slime-version.json").is_file()
    idx = json.loads(mgr.index_path.read_text(encoding="utf-8"))
    assert idx["items"][-1]["component"] == "core"
    assert mgr.latest("core") == dest
    assert mgr.latest("script") is None


def test_backup_core_missing_source_raises(tmp_path):
    mgr = BackupManager(tmp_path)
    try:
        mgr.backup_core("0.1.34")
    except BackupError:
        pass
    else:
        raise AssertionError("缺少 slime/ 应抛 BackupError")


def test_backup_core_same_stamp_suffix_and_prune(tmp_path, monkeypatch):
    _make_core_tree(tmp_path)
    mgr = BackupManager(tmp_path, keep_core=2)
    # 固定时间戳制造目录重名，验证 -2 后缀去重；created_at 仍取真实时间以区分新旧
    monkeypatch.setattr(mgr, "_stamp", lambda: "20260101-000000")
    first = mgr.backup_core("0.1.34")
    second = mgr.backup_core("0.1.34")
    assert first.name.endswith("20260101-000000")
    assert second.name.endswith("20260101-000000-2")
    time.sleep(0.01)
    third = mgr.backup_core("0.1.34")
    assert third.name.endswith("20260101-000000-3")
    # keep_core=2：最老的一份目录应被裁剪
    assert not first.exists()
    assert second.exists() and third.exists()


def test_backup_script_and_restore(tmp_path):
    _make_core_tree(tmp_path)
    mgr = BackupManager(tmp_path)
    dest = mgr.backup_script("demo_script", "1.0")
    assert (dest / "demo_script" / "__init__.py").is_file()
    # 删除脚本目录后用 restore_script 恢复
    live = tmp_path / "slime" / "script" / "scripts" / "demo_script"
    import shutil

    shutil.rmtree(live)
    mgr.restore_script("demo_script", dest)
    assert (live / "__init__.py").is_file()
    # 缺失脚本备份抛错
    try:
        mgr.backup_script("not_exist", "1.0")
    except BackupError:
        pass
    else:
        raise AssertionError("缺失脚本应抛 BackupError")


def test_restore_core_and_missing_errors(tmp_path):
    src_root = tmp_path / "src"
    _make_core_tree(src_root)
    backup_dir = BackupManager(src_root).backup_core("0.1.34")
    target = tmp_path / "target"
    target.mkdir()
    (target / "slime").mkdir()
    (target / "slime" / "old.py").write_text("old", encoding="utf-8")
    mgr = BackupManager(target)
    mgr.restore_core(backup_dir)
    assert not (target / "slime" / "old.py").exists()
    assert (target / "slime" / "__init__.py").is_file()
    assert (target / "slime_ball.py").is_file()
    bad = tmp_path / "bad_backup"
    bad.mkdir()
    try:
        mgr.restore_core(bad)
    except BackupError:
        pass
    else:
        raise AssertionError("缺少 slime/ 的备份应抛 BackupError")
    try:
        mgr.restore_script("demo_script", bad)
    except BackupError:
        pass
    else:
        raise AssertionError("缺少脚本目录的备份应抛 BackupError")


# ---------------------------------------------------------------- UpdateService


class _FakeHost:
    version = "0.1.34"
    script_mgr = None

    def __init__(self):
        self.refreshed = 0

    def _refresh_menu_keep_page(self):
        self.refreshed += 1


class _FakeMgr:
    def __init__(self, inst):
        self._inst = inst

    def get_script(self, script_id):
        return self._inst


def _make_service(tmp_path: Path, host=None) -> UpdateService:
    host = host or _FakeHost()
    svc = UpdateService(host)
    svc.root = Path(tmp_path)
    svc.schedule = Schedule.load(tmp_path)
    return svc


def test_service_version_and_menu_texts(tmp_path):
    host = _FakeHost()
    svc = _make_service(tmp_path, host)
    try:
        # local_version：优先读 root/slime-version.json，缺失回退 host.version
        assert svc.local_version == "0.1.34"
        (tmp_path / "slime-version.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")
        assert svc.local_version == "9.9.9"
        # lpf_version_text：无 script_mgr → 未安装；有实例 → 版本
        assert svc.lpf_version_text == "未安装"
        svc.host.script_mgr = _FakeMgr(None)
        assert svc.lpf_version_text == "未安装"
        svc.host.script_mgr = _FakeMgr(SimpleNamespace(version="1.2.3"))
        assert svc.lpf_version_text == "1.2.3"
        # available_text / available
        assert svc.available is False
        assert svc.available_text == "无可用更新"
        core = SimpleNamespace(id="core", version="2.0.0")
        script = SimpleNamespace(id="demo", version="1.0.0")
        svc._plan = Plan(run_id="r1", manifest=SimpleNamespace(), local_core="0.1.34", core=core, scripts=(script,))
        assert svc.available is True
        assert svc.available_text == "主程序 2.0.0、demo 1.0.0"
        svc._plan = Plan(run_id="r2", manifest=SimpleNamespace(), local_core="0.1.34")
        assert svc.available is False
        assert svc.available_text == "无可用更新"
        # status_snapshot 键完整
        snap = svc.status_snapshot()
        for key in ("local_version", "lpf_version", "available", "available_text", "auto_enabled", "next_check"):
            assert key in snap
    finally:
        svc.shutdown()


def test_service_last_result_text(tmp_path):
    svc = _make_service(tmp_path)
    try:
        atomic_write_json(tmp_path / "update-result.json", {"state": "failed", "error": "DL_404"})
        assert svc.last_result_text == "failed（DL_404）"
        atomic_write_json(tmp_path / "update-result.json", {"state": "up_to_date"})
        assert svc.last_result_text == "up_to_date"
    finally:
        svc.shutdown()


def test_service_toggle_auto_and_tick(tmp_path):
    host = _FakeHost()
    svc = _make_service(tmp_path, host)
    calls: list[int] = []
    try:
        before = svc.auto_enabled
        svc.toggle_auto()
        assert svc.auto_enabled is (not before)
        assert host.refreshed >= 1
        # 落盘：schedule 文件被写出
        assert (tmp_path / "update-schedule.json").is_file()
        # _tick：日程未到期不检查
        svc.check_now = lambda: calls.append(1)
        svc.schedule.auto_enabled = False
        svc._tick()
        assert calls == []
        # 到期则触发一次检查
        svc.schedule.auto_enabled = True
        svc.schedule.defer_until = ""
        svc.schedule.next_check = "2000-01-01T00:00:00"
        svc._tick()
        assert calls == [1]
        # due() 抛异常被吞并记日志，不炸定时器
        svc.schedule.due = lambda at=None: (_ for _ in ()).throw(RuntimeError("boom"))
        svc._tick()
        assert calls == [1]
    finally:
        svc.shutdown()
