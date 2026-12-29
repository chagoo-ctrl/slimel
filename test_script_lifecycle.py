#!/usr/bin/env python3
"""AUD2-4 / AUD2-8 / AUD2-11 回归：主线程投递、卸载排空、安装结果定时器守卫。

覆盖：
1. AUD2-11：卸载前等待在飞动作结束，再跑 on_disable；超时路径在预算内返回并告警；
   自动作 worker 线程卸载跳过等待（不自等死锁）；
2. AUD2-4：worker 线程经 invoke_action 调 ctx.set_busy / ctx.menu 变更入口抛
   ThreadAccessError；
3. AUD2-4：真实 SlimeBall.call_on_main —— 主线程同步执行，后台线程排队到主线程；
   回调抛异常不崩宿主；
4. AUD2-8：安装结果停留定时器绑定 receiver；hold 期间翻页后回调不误 pop。
"""

import logging
import os
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime import SlimeConfig
from slime.script.manager import ACTION_DRAIN_TIMEOUT, ScriptManager
from slime.script_host import ScriptMenuHost
from slime.ui.menu.view import SlimeMenu


# ---------------------------------------------------------------------------
# 脚本构造辅助
# ---------------------------------------------------------------------------
def _make_script(root: Path, sid: str, code: str) -> Path:
    d = root / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(
        textwrap.dedent(
            f"""
            [tool.slimel.script]
            id = "{sid}"
            name = "{sid}"
            type = "tool"
            """
        ),
        encoding="utf-8",
    )
    (d / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return d


def _new_manager(scripts: Path, cfg_dir: Path) -> ScriptManager:
    return ScriptManager(SlimeConfig(), scripts, cfg_dir, allow_third_party=True)


def _plain_ctx():
    return SimpleNamespace(request_script_menu_refresh=lambda: None)


# ---------------------------------------------------------------------------
# AUD2-11：卸载等待在飞动作排空
# ---------------------------------------------------------------------------
def test_unload_waits_for_running_action_before_disable():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts, cfg_dir = tmp / "scripts", tmp / "cfg"
        _make_script(
            scripts,
            "waiter",
            """
            import threading
            STARTED = threading.Event()
            RELEASE = threading.Event()
            DISABLED = []

            def get_menu(ctx):
                return [{"id": "wait", "label": "等待"}]

            def on_action(ctx, aid):
                STARTED.set()
                RELEASE.wait(timeout=5)

            def on_disable(ctx):
                DISABLED.append(True)
            """,
        )
        mgr = _new_manager(scripts, cfg_dir)
        mgr.load_all(ctx=None)
        ctx = _plain_ctx()
        assert mgr.invoke_action("waiter", "wait", ctx) is True

        mod = mgr.get_script("waiter").module
        assert mod.STARTED.wait(2.0) is True

        t = threading.Thread(target=lambda: mgr.unload_script("waiter", ctx=ctx))
        t.start()
        time.sleep(0.15)
        # 动作未结束前：on_disable 还没跑（仍在排空等待）
        assert mod.DISABLED == [], "卸载不应抢在在飞动作结束前跑 on_disable"

        mod.RELEASE.set()
        t.join(2.0)
        assert t.is_alive() is False
        assert mod.DISABLED == [True]
        assert mgr.get_script("waiter") is None
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


def test_drain_timeout_returns_within_budget_and_warns():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts, cfg_dir = tmp / "scripts", tmp / "cfg"
        _make_script(
            scripts,
            "slow",
            """
            import time
            DISABLED = []

            def on_action(ctx, aid):
                time.sleep(0.3)

            def on_disable(ctx):
                DISABLED.append(True)
            """,
        )
        mgr = _new_manager(scripts, cfg_dir)
        mgr.load_all(ctx=None)
        ctx = _plain_ctx()
        assert mgr.invoke_action("slow", "go", ctx) is True

        # 等待动作确实进入运行集合
        inst = mgr.get_script("slow")
        for _ in range(50):
            with mgr._actions_lock:
                if inst.running_actions:
                    break
            time.sleep(0.02)
        assert inst.running_actions

        records = []

        class _ListHandler(logging.Handler):
            def emit(self, record):
                records.append(record)

        handler = _ListHandler()
        logger = logging.getLogger("slime.script.manager")
        logger.addHandler(handler)
        try:
            start = time.monotonic()
            mgr.unload_script("slow", ctx=ctx, drain_timeout=0.05)
            elapsed = time.monotonic() - start
        finally:
            logger.removeHandler(handler)

        # 超时上限内返回，没有卡死主线程
        assert elapsed < 0.25, f"排空等待耗时 {elapsed:.3f}s"
        assert any("超时" in r.getMessage() for r in records), [r.getMessage() for r in records]
        assert mgr.get_script("slow") is None
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


def test_reload_one_also_waits_for_running_action():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts, cfg_dir = tmp / "scripts", tmp / "cfg"
        _make_script(
            scripts,
            "waiter2",
            """
            import threading
            STARTED = threading.Event()
            RELEASE = threading.Event()
            DISABLED = []

            def get_menu(ctx):
                return [{"id": "wait", "label": "等待"}]

            def on_action(ctx, aid):
                STARTED.set()
                RELEASE.wait(timeout=5)

            def on_disable(ctx):
                DISABLED.append(True)
            """,
        )
        mgr = _new_manager(scripts, cfg_dir)
        mgr.load_all(ctx=None)
        ctx = _plain_ctx()
        assert mgr.invoke_action("waiter2", "wait", ctx) is True
        mod = mgr.get_script("waiter2").module
        assert mod.STARTED.wait(2.0) is True

        t = threading.Thread(target=lambda: mgr.reload_one("waiter2", ctx=ctx))
        t.start()
        time.sleep(0.15)
        assert mod.DISABLED == [], "reload 不应抢在在飞动作结束前跑 on_disable"
        mod.RELEASE.set()
        t.join(2.0)
        assert t.is_alive() is False
        assert mod.DISABLED == [True]
        # reload 后脚本仍在册
        assert mgr.get_script("waiter2") is not None
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


def test_self_worker_unload_skips_drain_without_deadlock():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts, cfg_dir = tmp / "scripts", tmp / "cfg"
        _make_script(
            scripts,
            "selfunload",
            """
            def on_action(ctx, aid):
                # 在动作线程里要求卸载自己：不能自等排空（死锁）
                ctx.mgr.unload_script("selfunload", ctx=ctx)
            """,
        )
        mgr = _new_manager(scripts, cfg_dir)
        mgr.load_all(ctx=None)
        ctx = _plain_ctx()
        ctx.mgr = mgr
        assert mgr.invoke_action("selfunload", "go", ctx) is True

        inst = mgr.get_script("selfunload")
        for _ in range(50):
            if inst is None:
                break
            time.sleep(0.05)
        assert mgr.get_script("selfunload") is None
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# AUD2-4：worker 线程越线调 UI 入口抛 ThreadAccessError
# ---------------------------------------------------------------------------
def test_worker_thread_ui_entry_raises_thread_access_error():
    tmp = Path(tempfile.mkdtemp())
    try:
        scripts, cfg_dir = tmp / "scripts", tmp / "cfg"
        _make_script(
            scripts,
            "violator",
            """
            ERRORS = []

            def get_menu(ctx):
                return [{"id": "busy", "label": "忙碌"}, {"id": "page", "label": "翻页"}]

            def on_action(ctx, aid):
                try:
                    if aid == "busy":
                        ctx.set_busy(True)
                    else:
                        ctx.menu.goto_page("x", [])
                except Exception as exc:
                    ERRORS.append(type(exc).__name__)
            """,
        )
        mgr = _new_manager(scripts, cfg_dir)
        mgr.load_all(ctx=None)

        class _FakeMenu:
            def goto_page(self, title, items, add_back=True):
                raise AssertionError("worker 线程不应到达真实菜单方法")

        ctx = SimpleNamespace(menu=_FakeMenu(), request_script_menu_refresh=lambda: None)
        assert mgr.invoke_action("violator", "busy", ctx) is True
        assert mgr.invoke_action("violator", "page", ctx) is True

        inst = mgr.get_script("violator")
        for _ in range(50):
            if not inst.running_actions:
                break
            time.sleep(0.05)
        assert inst.running_actions == set()
        assert "ThreadAccessError" in inst.module.ERRORS, inst.module.ERRORS
        assert inst.module.ERRORS.count("ThreadAccessError") == 2
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# AUD2-4：SlimeBall.call_on_main 主线程同步 / 后台线程排队
# ---------------------------------------------------------------------------
def test_call_on_main_runs_on_main_thread():
    from slime_ball import SlimeBall

    w = SlimeBall()
    w.timer.stop()
    try:
        # 主线程调用：同步执行
        ran = []
        w.call_on_main(lambda: ran.append(threading.current_thread() is threading.main_thread()))
        assert ran == [True]

        # 后台线程调用：信号排队到主线程执行
        ran2 = []

        def worker():
            w.call_on_main(lambda: ran2.append(threading.current_thread() is threading.main_thread()))

        th = threading.Thread(target=worker)
        th.start()
        th.join(2.0)

        deadline = time.monotonic() + 2.0
        while not ran2 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert ran2 == [True], "回调应在主线程执行"

        # 回调抛异常：只记日志，不向调用方传播
        def boom():
            raise RuntimeError("boom")

        w.call_on_main(boom)
        app.processEvents()
    finally:
        w.shutdown()


# ---------------------------------------------------------------------------
# AUD2-8：安装结果停留定时器 + 栈顶校验
# ---------------------------------------------------------------------------
def test_host_hold_timer_is_bound_and_pop_guarded():
    cfg = SlimeConfig()
    menu = SlimeMenu(cfg)
    host = ScriptMenuHost(cfg, lambda: [])
    ctx = SimpleNamespace(menu=menu)

    # 模拟栈：脚本 / 安装结果
    menu.clear()
    menu.goto_page("脚本", [("x", None)], add_back=False)
    menu.goto_page("安装结果", [("ok", None)], add_back=False)

    host._schedule_back_to_script(ctx, 1500)
    assert isinstance(host._hold_timer, QTimer)
    assert host._hold_timer.isSingleShot()
    assert host._hold_timer.parent() is None  # FakeCtx 非 QObject，无父对象

    # 正常停留后回调：pop 回脚本页
    host.back_to_script_page(ctx)
    assert [t for t, _ in menu.model.stack] == ["脚本"]

    # hold 期间用户翻到别的页：回调不误 pop
    menu.goto_page("安装结果", [("ok", None)], add_back=False)
    menu.goto_page("其他页", [("z", None)], add_back=False)
    host.back_to_script_page(ctx)
    assert [t for t, _ in menu.model.stack] == ["脚本", "安装结果", "其他页"]


def test_action_drain_timeout_constant_present():
    assert ACTION_DRAIN_TIMEOUT > 0
