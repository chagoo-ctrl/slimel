"""AUD2-13：AutostartHost.shutdown 退出 stop 钩子超时预算回归测试。

不依赖真实 Qt 事件循环；脚本引擎为假对象，钩子可休眠 / 抛错。
要点：慢钩子在预算内未完成时记 warning 并继续退出；快钩子全部被调用；
``autostart_stop_on_exit=False`` 时不调用；钩子异常不向退出链路抛。
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime import SlimeConfig
from slime.autostart.host import STOP_BUDGET_SECONDS, AutostartHost


class _FakeMgr:
    def __init__(
        self,
        slow: set[str] | None = None,
        sleep: float = 1.0,
        fail: set[str] | None = None,
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.slow = slow or set()
        self.fail = fail or set()
        self._sleep = sleep
        self.items = [
            {"script_id": "svc-a", "stop_kind": "hook"},
            {"script_id": "svc-b", "stop_kind": "hook"},
            {"script_id": "entry", "stop_kind": ""},
        ]

    def get_autostart_items(self):
        return [dict(i) for i in self.items]

    def run_autostart_blocking(self, sid, ctx, phase):
        self.calls.append((sid, phase))
        if sid in self.fail:
            raise RuntimeError(f"{sid} boom")
        if sid in self.slow:
            time.sleep(self._sleep)
        return True


class _FakeCtx:
    def __init__(self, mgr: _FakeMgr) -> None:
        self.script_mgr = mgr


def _make_host(tmp_path: Path) -> AutostartHost:
    return AutostartHost(SlimeConfig(), tmp_path)


def test_default_budget_constant_is_five_seconds():
    assert STOP_BUDGET_SECONDS == 5.0


def test_shutdown_fast_hooks_all_called_within_budget(tmp_path):
    mgr = _FakeMgr()
    ctx = _FakeCtx(mgr)
    host = _make_host(tmp_path)
    host._started.update({"svc-a", "svc-b", "entry"})

    start = time.monotonic()
    host.shutdown(ctx, budget=0.5)
    elapsed = time.monotonic() - start

    assert elapsed < 1.0
    assert ("svc-a", "stop") in mgr.calls
    assert ("svc-b", "stop") in mgr.calls
    assert ("entry", "stop") not in mgr.calls


def test_shutdown_slow_hook_times_out_within_budget(tmp_path, caplog):
    mgr = _FakeMgr(slow={"svc-a"}, sleep=1.0)
    ctx = _FakeCtx(mgr)
    host = _make_host(tmp_path)
    host._started.update({"svc-a", "svc-b"})

    start = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="slime.autostart.host"):
        host.shutdown(ctx, budget=0.2)
    elapsed = time.monotonic() - start

    assert elapsed < 1.0, f"退出被慢钩子拖住：{elapsed:.2f}s"
    assert ("svc-a", "stop") in mgr.calls
    assert ("svc-b", "stop") in mgr.calls
    assert any("svc-a" in r.message and "超时" in r.message for r in caplog.records)


def test_shutdown_skips_when_stop_on_exit_disabled(tmp_path):
    mgr = _FakeMgr()
    ctx = _FakeCtx(mgr)
    host = _make_host(tmp_path)
    host.cfg.autostart_stop_on_exit = False
    host._started.update({"svc-a", "svc-b"})

    host.shutdown(ctx, budget=0.5)

    assert mgr.calls == []


def test_shutdown_hook_exception_does_not_propagate(tmp_path):
    mgr = _FakeMgr(fail={"svc-a"})
    ctx = _FakeCtx(mgr)
    host = _make_host(tmp_path)
    host._started.update({"svc-a", "svc-b"})

    host.shutdown(ctx, budget=0.5)

    assert ("svc-a", "stop") in mgr.calls
    assert ("svc-b", "stop") in mgr.calls
