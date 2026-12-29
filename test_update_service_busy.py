"""AUD2-12：UpdateService ``_busy`` 竞态回归测试。

不发真实网络请求：``engine.check`` 被替换为阻塞 / 计数 / 抛错桩；host 为轻量假对象。
要点：忙线中 ``check_now`` 只提交一次；成功 / 失败槽（主线程）最先清 ``_busy``；
worker 线程不直接写 ``_busy``，失败后可再次检查。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from slime.update.schedule import Schedule
from slime.update.service import UpdateService


class _FakeHost:
    version = "0.1.34"
    script_mgr = None


def _make_service(tmp_path: Path) -> UpdateService:
    svc = UpdateService(_FakeHost())
    # 隔离测试写入：日程 / 结果落到临时目录，不碰真实安装根。
    svc.root = Path(tmp_path)
    svc.schedule = Schedule.load(tmp_path)
    return svc


def _pump(ms: int = 200) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_check_now_skips_when_busy_and_recovers(tmp_path):
    svc = _make_service(tmp_path)
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def fake_check():
        calls.append(1)
        started.set()
        release.wait(timeout=3)
        return None

    svc.engine.check = fake_check
    try:
        svc.check_now()
        assert started.wait(1.0), "首个检查未提交到 worker"
        assert svc._busy is True
        # 忙线中第二次 / 第三次检查必须被跳过，不再次提交
        svc.check_now()
        svc.check_now()
        time.sleep(0.05)
        assert len(calls) == 1, f"忙线中重复提交：{calls}"
        release.set()
        _pump()
        assert len(calls) == 1
        assert svc._busy is False, "成功槽未清忙"
        # 完成后可再次检查
        svc.check_now()
        _pump()
        assert len(calls) == 2
        assert svc._busy is False
    finally:
        svc.shutdown()


def test_busy_cleared_by_failure_slot(tmp_path):
    svc = _make_service(tmp_path)
    calls: list[int] = []
    svc.engine.check = lambda: calls.append(1) or None
    try:
        svc._busy = True
        svc._on_check_failed("X")
        assert svc._busy is False
        svc.check_now()
        _pump()
        assert len(calls) == 1
        assert svc._busy is False
    finally:
        svc.shutdown()


def test_busy_cleared_by_success_slot(tmp_path):
    svc = _make_service(tmp_path)
    calls: list[int] = []
    svc.engine.check = lambda: calls.append(1) or None
    try:
        svc._busy = True
        svc._on_check(None)
        assert svc._busy is False
        svc.check_now()
        _pump()
        assert len(calls) == 1
        assert svc._busy is False
    finally:
        svc.shutdown()


def test_worker_failure_emits_failed_and_recovers(tmp_path):
    svc = _make_service(tmp_path)
    calls: list[int] = []

    def boom():
        calls.append(1)
        raise RuntimeError("network down")

    svc.engine.check = boom
    try:
        svc.check_now()
        _pump(300)
        assert svc._busy is False, "失败槽未清忙"
        svc.check_now()
        _pump(300)
        assert len(calls) == 2
        assert svc._busy is False
    finally:
        svc.shutdown()
