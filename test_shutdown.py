#!/usr/bin/env python3
"""AUD2-2 / AUD2-3 回归：统一退出收尾（幂等）与脚本配置定期落盘。"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime_ball import SlimeBall

EXPECTED_ORDER = [
    "release_forms",
    "capture",
    "update",
    "control",
    "autostart",
    "flush",
    "script_mgr",
    "guard",
]


def _instrument(w):
    """把 shutdown 触达的每个出口包一层记录器（仍调用真身，保持行为）。"""
    calls = []

    def wrap(name, obj, attr):
        orig = getattr(obj, attr)

        def spy(*args, **kwargs):
            calls.append(name)
            return orig(*args, **kwargs)

        setattr(obj, attr, spy)

    wrap("release_forms", w.form_controller, "release_all_pending")
    wrap("capture", w.capture, "stop")
    wrap("update", w.update_service, "shutdown")
    wrap("control", w.control, "stop")
    wrap("autostart", w.autostart, "shutdown")
    wrap("flush", w.script_mgr, "flush_config")
    wrap("script_mgr", w.script_mgr, "shutdown")

    class _Guard:
        def release(self):
            calls.append("guard")

    w.guard = _Guard()
    return calls


def test_shutdown_is_idempotent_and_ordered():
    w = SlimeBall()
    w.timer.stop()
    calls = _instrument(w)

    w.shutdown()
    w.shutdown()  # 第二次调用必须是 no-op

    assert calls == EXPECTED_ORDER, f"退出收尾顺序/次数不对：{calls}"
    assert w._shutdown_done is True


def test_close_event_uses_unified_shutdown():
    w = SlimeBall()
    w.timer.stop()
    calls = _instrument(w)
    w.closeEvent(QCloseEvent())
    assert calls == EXPECTED_ORDER, f"closeEvent 未走统一收尾：{calls}"


def test_frame_flushes_script_config_without_close():
    """AUD2-3：不调 closeEvent，靠主循环一帧也能把脏配置落盘。"""
    w = SlimeBall()
    w.timer.stop()
    store = w.script_mgr.config_store
    sid = "__audit_flush_test__"
    path = store._path(sid)
    try:
        store.set(sid, "k", 123)
        store._last_flush = 0.0  # 跨过 1s 防抖，保证这一帧会写
        w._frame()
        assert path.exists(), "一帧后配置未落盘（主循环未 flush）"
        assert '"k": 123' in path.read_text(encoding="utf-8")
    finally:
        store._dirty.discard(sid)
        store._cache.pop(sid, None)
        if path.exists():
            path.unlink()
        w.shutdown()
