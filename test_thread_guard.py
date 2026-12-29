#!/usr/bin/env python3
"""AUD2-4 / AUD1-7 回归：动作线程守卫与 GuardedCtx 透明包装。

覆盖：
1. 主线程 / 普通未标记线程：守卫直接放行；
2. 标记为动作 worker 后：assert_main_thread 抛 ThreadAccessError（含入口名与
   call_on_main 提示），清除标记后恢复放行；
3. GuardedCtx：menu 变更类方法过守卫、其余属性透传；set_busy 过守卫；
   request_table / request_script_menu_refresh 作为允许的 worker 接缝不拦截；
   属性写回透明转发到真实 ctx。
"""

import threading

from slime.script.thread_guard import (
    GuardedCtx,
    ThreadAccessError,
    assert_main_thread,
    clear_action_worker,
    is_action_worker,
    mark_action_worker,
)


def test_main_thread_is_not_worker():
    assert is_action_worker() is False
    # 主线程调用任意入口都应放行
    assert_main_thread("ctx.set_busy")


def test_plain_unmarked_thread_passes_guard():
    """普通其它线程（非动作 worker）不能被误伤。"""
    result = {}

    def runner():
        try:
            assert_main_thread("ctx.menu.goto_page")
            result["ok"] = True
        except ThreadAccessError as exc:
            result["ok"] = False
            result["exc"] = str(exc)

    t = threading.Thread(target=runner)
    t.start()
    t.join()
    assert result["ok"] is True


def test_worker_thread_triggers_guard():
    result = {}

    def runner():
        mark_action_worker()
        try:
            assert is_action_worker() is True
            try:
                assert_main_thread("ctx.set_busy")
                result["raised"] = False
            except ThreadAccessError as exc:
                result["raised"] = True
                result["msg"] = str(exc)
            finally:
                clear_action_worker()
            assert is_action_worker() is False
            # 清除后放行
            assert_main_thread("ctx.set_busy")
            result["cleared_ok"] = True
        except Exception as exc:  # pragma: no cover - 记录失败
            result["raised"] = False
            result["exc"] = repr(exc)

    t = threading.Thread(target=runner)
    t.start()
    t.join()
    assert result.get("raised") is True, result
    assert "ctx.set_busy" in result["msg"]
    assert "call_on_main" in result["msg"]
    assert result.get("cleared_ok") is True


class _FakeMenu:
    def __init__(self):
        self.popped = False
        self.raw_read = 0

    def goto_page(self, title, items, add_back=True):
        self.popped = True

    def visible_nodes(self):
        self.raw_read += 1
        return []


class _RealCtx:
    def __init__(self):
        self.cfg = "cfg-obj"
        self.menu = _FakeMenu()
        self.busy = None
        self.table_called = False
        self.refresh_called = False
        self.extra = {}

    def set_busy(self, flag):
        self.busy = flag

    def request_table(self, *a, **k):
        self.table_called = True
        return []

    def request_script_menu_refresh(self):
        self.refresh_called = True


def _run_in_worker(fn):
    """在标记为动作 worker 的线程里执行 fn，返回 fn 的结果/异常。"""
    box = {}

    def runner():
        mark_action_worker()
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - 测试记录异常
            box["exc"] = exc
        finally:
            clear_action_worker()

    t = threading.Thread(target=runner)
    t.start()
    t.join()
    return box


def test_guarded_ctx_passes_through_allowed_paths():
    real = _RealCtx()
    guarded = GuardedCtx(real)

    # 普通属性透传
    assert guarded.cfg == "cfg-obj"
    # 允许的 worker 接缝不拦截
    box = _run_in_worker(lambda: guarded.request_table("t", [], []))
    assert "exc" not in box, box.get("exc")
    assert real.table_called is True
    box = _run_in_worker(lambda: guarded.request_script_menu_refresh())
    assert "exc" not in box, box.get("exc")
    assert real.refresh_called is True


def test_guarded_ctx_guards_set_busy_and_menu():
    real = _RealCtx()
    guarded = GuardedCtx(real)

    # worker 线程调 set_busy → ThreadAccessError，真实方法未执行
    box = _run_in_worker(lambda: guarded.set_busy(True))
    assert isinstance(box.get("exc"), ThreadAccessError)
    assert real.busy is None

    # worker 线程调 menu 变更类方法 → ThreadAccessError
    box = _run_in_worker(lambda: guarded.menu.goto_page("x", []))
    assert isinstance(box.get("exc"), ThreadAccessError)
    assert real.menu.popped is False

    # menu 读路径不过守卫
    box = _run_in_worker(lambda: guarded.menu.visible_nodes())
    assert "exc" not in box, box.get("exc")
    assert real.menu.raw_read == 1

    # 主线程（包装后）调用 set_busy / menu 放行
    guarded.set_busy(False)
    assert real.busy is False
    guarded.menu.goto_page("y", [])
    assert real.menu.popped is True


def test_guarded_ctx_setattr_forwards():
    real = _RealCtx()
    guarded = GuardedCtx(real)
    guarded.extra["k"] = 1
    assert real.extra == {"k": 1}
    guarded.cfg = "new-cfg"
    assert real.cfg == "new-cfg"
