#!/usr/bin/env python3
"""AUD2-1 回归：表单请求不挂死 worker 线程。

覆盖：
1. worker 线程等待表单 → 超时返回 None 并标记 abandoned；
2. 已放弃（abandoned）的请求不再弹出；
3. 同一时刻只处理一个请求：在途时新请求排队，不覆盖当前 req；
4. 排队超过 MAX_PENDING_FORMS 立即失败（不无限堆积）；
5. release_all_pending 放行排队中与当前在途的请求（退出兜底）；
6. 表单收尾（_resolve_form）后自动弹出下一个排队请求。
"""

import os
import sys
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime.panels import form_controller as fc
from slime.panels.form_controller import FormController


class _FakeHost(QObject):
    """最小宿主：只提供 cfg 表单开关、Qt thread() 与信号。"""

    scriptTablePrompt = Signal(object)

    def __init__(self, form_in_slime=False):
        super().__init__()
        self.cfg = SimpleNamespace(ui=SimpleNamespace(layout=SimpleNamespace(form_in_slime=form_in_slime)))


class _FakeForm:
    focus = None
    error = ""


def _collector():
    got = []
    lock = threading.Lock()

    def put(req):
        with lock:
            got.append(req)

    def wait_one(timeout=2.0):
        end = time.time() + timeout
        while time.time() < end:
            with lock:
                if got:
                    return got[0]
            time.sleep(0.005)
        return None

    return got, put, wait_one


def _noop_dialog(calls):
    def handler(req):
        calls.append(req)
        req.result = [{"a": "ok"}]
        req.event.set()

    return handler


def test_worker_timeout_marks_abandoned():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    _, put, wait_one = _collector()
    host.scriptTablePrompt.connect(put, Qt.ConnectionType.DirectConnection)
    old_timeout = fc.FORM_WAIT_TIMEOUT
    fc.FORM_WAIT_TIMEOUT = 0.05
    try:
        out = {}

        def work():
            out["res"] = ctrl.request_table("t", [("a", "A", "str")], [{"a": "x"}])

        th = threading.Thread(target=work)
        th.start()
        req = wait_one()
        assert req is not None, "worker 未发出表单请求"
        th.join(2.0)
        assert not th.is_alive(), "worker 线程未在超时后退出"
        assert out["res"] is None
        assert req.abandoned is True
        # 超时路径不负责 set event（发起方已自行返回）；只要求标记到位
        assert req.event.is_set() is False
    finally:
        fc.FORM_WAIT_TIMEOUT = old_timeout


def test_abandoned_request_not_prompted():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    calls = []
    ctrl._show_native_table_dialog = _noop_dialog(calls)
    req = SimpleNamespace(title="old", columns=[], rows=[], event=threading.Event(), result="stale", abandoned=True)
    ctrl.on_table_prompt(req)
    assert calls == [], "abandoned 请求不应再弹窗"
    assert req.result is None
    assert req.event.is_set()


def test_single_inflight_and_queue_fifo():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    calls = []
    ctrl._show_native_table_dialog = _noop_dialog(calls)

    assert fc.MAX_PENDING_FORMS >= 2
    req1 = SimpleNamespace(title="r1", columns=[], rows=[], event=threading.Event(), result=None, abandoned=False)
    req2 = SimpleNamespace(title="r2", columns=[], rows=[], event=threading.Event(), result=None, abandoned=False)

    # 模拟有表单在途：新请求应排队而不是覆盖/立即弹
    ctrl._prompt_active = True
    ctrl.on_table_prompt(req1)
    ctrl.on_table_prompt(req2)
    assert calls == [], "在途期间不应弹出排队请求"
    assert len(ctrl._pending) == 2

    # 在途请求结束 → 按 FIFO 依次弹出（假弹窗同步完成，于是连续处理完两条）
    ctrl._prompt_active = False
    ctrl._pump_pending()
    assert calls == [req1, req2], "应按 FIFO 依次弹出排队请求"
    assert req1.event.is_set() and req2.event.is_set()
    assert req1.result == [{"a": "ok"}] and req2.result == [{"a": "ok"}]


def test_queue_overflow_fails_fast():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    ctrl._show_native_table_dialog = _noop_dialog([])
    ctrl._prompt_active = True
    reqs = [
        SimpleNamespace(title=f"q{i}", columns=[], rows=[], event=threading.Event(), result=None, abandoned=False)
        for i in range(fc.MAX_PENDING_FORMS + 1)
    ]
    for req in reqs:
        ctrl.on_table_prompt(req)
    overflow = reqs[-1]
    assert len(ctrl._pending) == fc.MAX_PENDING_FORMS
    assert overflow.event.is_set() and overflow.result is None, "超限请求应立即失败并放行"


def test_release_all_pending_unblocks_worker():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    _, put, wait_one = _collector()
    host.scriptTablePrompt.connect(put, Qt.ConnectionType.DirectConnection)
    out = {}

    def work():
        out["res"] = ctrl.request_table("t", [("a", "A", "str")], [{"a": "x"}])

    th = threading.Thread(target=work)
    th.start()
    req = wait_one()
    assert req is not None
    ctrl._prompt_active = True
    ctrl.on_table_prompt(req)  # 排队等待在途结束
    assert req.event.is_set() is False
    ctrl.release_all_pending()
    th.join(2.0)
    assert not th.is_alive(), "release_all_pending 后 worker 应被放行"
    assert out["res"] is None
    assert len(ctrl._pending) == 0, "队列应被清空"


def test_resolve_form_pumps_next_pending():
    host = _FakeHost(form_in_slime=False)
    ctrl = FormController(host, _FakeForm())
    calls = []
    ctrl._show_native_table_dialog = _noop_dialog(calls)

    cur = SimpleNamespace(title="cur", columns=[], rows=[], event=threading.Event(), result=None, abandoned=False)
    nxt = SimpleNamespace(title="nxt", columns=[], rows=[], event=threading.Event(), result=None, abandoned=False)
    ctrl.req = cur
    ctrl.opened_without_menu = False
    ctrl._prompt_active = True
    ctrl._pending.append(nxt)

    ctrl._resolve_form([{"a": "1"}])
    assert cur.event.is_set() and cur.result == [{"a": "1"}]
    assert calls == [nxt], "收尾后应自动弹出下一个排队请求"
