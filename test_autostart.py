#!/usr/bin/env python3
"""脚本「随主程序自启动」回归测试。

不启动真实悬浮球窗口，分层锁死：
1. 声明解析：缺省/空表/hook/action/entry/brain 无入口/非法 delay/未知键；
2. 状态持久化：默认值、保存重载、损坏文件自愈备份；
3. 脚本引擎：get_autostart_items 数据契约、invoke_autostart 三种入口、
   停止、自定义自启菜单/动作、防重入、加载失败脚本仍保留异常条目；
4. 自启动宿主：勾选切换（开=拉起/关=停止）、本次启动、停止、菜单文案、
   退出收尾、QTimer 延迟调度、接入「设置」子菜单。

运行：
    cd slimel
    QT_QPA_PLATFORM=offscreen python test_autostart.py
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from slime import SlimeConfig
from slime.script import ScriptManager, clear_script_registry
from slime.script.autostart_decl import parse_autostart_decl
from slime.autostart import AutostartHost, AutostartStateStore
from slime.ui.menu.builder import build_settings_submenu

logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")

PASS = 0
FAIL = 0


def check(name: str, cond: bool, extra: object = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name} {extra}")


def make_script(base: Path, sid: str, toml: str, code: str) -> None:
    d = base / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(textwrap.dedent(toml), encoding="utf-8")
    (d / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")


def wait_until(predicate, timeout: float = 2.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _parse(raw, script_type="tool", **caps):
    """带全部能力开关默认值的解析调用，单测只覆盖关心的键。"""
    base = dict(
        has_on_autostart=False,
        has_on_autostart_stop=False,
        has_on_autostart_menu=False,
        has_on_autostart_action=False,
        has_on_action=False,
        has_entry=True,
    )
    base.update(caps)
    return parse_autostart_decl("s", raw, script_type, **base)


# ---------------------------------------------------------------------------
# 1. 声明解析
# ---------------------------------------------------------------------------
def test_decl_parse() -> None:
    print("\n[1] 声明解析")
    check("完全没有 autostart 表 → None", _parse(None) is None)
    check("非表 → 带 error 的占位", _parse("x")["error"] != "")

    d = _parse({})
    check("空表 + run → entry", d["start_kind"] == "entry", d)
    check("空表默认不勾选", d["enabled"] is False)
    check("空表无停止能力", d["stop_kind"] == "")

    d = _parse({}, has_on_autostart=True)
    check("实现 on_autostart → hook 优先", d["start_kind"] == "hook", d)

    d = _parse({"action": "start", "stop_action": "stop"}, has_on_action=True, has_entry=False)
    check("action+on_action → action", d["start_kind"] == "action" and d["stop_kind"] == "action", d)

    d = _parse({"action": "start"}, has_on_action=False)
    check("声明 action 但无 on_action → 回退 entry", d["start_kind"] == "entry")
    check("回退时留下告警", any("on_action" in w for w in d["warnings"]), d["warnings"])

    d = _parse({}, script_type="brain", has_entry=True)
    check("brain 无 on_autostart → 无入口", d["start_kind"] == "" and "on_autostart" in d["error"], d)

    d = _parse({"enabled": "yes", "delay": "soon", "unknown": 1})
    check("enabled 非布尔按 false", d["enabled"] is False)
    check("delay 非数字回退全局", d["delay"] is None)
    check("未知键/坏类型均有告警", len(d["warnings"]) >= 3, d["warnings"])

    d = _parse({"delay": -3})
    check("负 delay 钳到 0", d["delay"] == 0.0)
    d = _parse({"delay": 1e9})
    check("超大 delay 钳到 60 秒", d["delay"] == 60.0 and any("钳位" in w for w in d["warnings"]), d)

    d = _parse({"delay": True})
    check("布尔 delay 视为非法", d["delay"] is None)
    d = _parse({"delay": float("inf")})
    check("无限 delay 视为非法", d["delay"] is None)

    d = _parse({"enabled": True, "delay": 1.5})
    check("合法 enabled/delay 原样保留", d["enabled"] is True and d["delay"] == 1.5)

    d = _parse({}, has_on_autostart_stop=True)
    check("on_autostart_stop → stop hook", d["stop_kind"] == "hook")


# ---------------------------------------------------------------------------
# 2. 状态持久化
# ---------------------------------------------------------------------------
def test_state_store() -> None:
    print("\n[2] 勾选状态持久化")
    tmp = Path(tempfile.mkdtemp())
    path = tmp / "_autostart.json"
    store = AutostartStateStore(path)
    check("缺失文件默认关", store.is_enabled("a") is False)
    check("缺失文件可用脚本默认值", store.is_enabled("a", True) is True)

    store.set_enabled("a", True)
    store.set_enabled("b", False)
    store.save()
    check("状态文件已生成", path.exists())
    data = json.loads(path.read_text(encoding="utf-8"))
    check("文件含 version/enabled", data.get("version") == 1 and data["enabled"]["a"] is True)

    reloaded = AutostartStateStore(path)
    check("重新加载保留 a=True", reloaded.is_enabled("a") is True)
    check("重新加载保留 b=False", reloaded.is_enabled("b", True) is False)

    path.write_text("{bad json", encoding="utf-8")
    healed = AutostartStateStore(path)
    check("损坏文件回退为空表", healed.is_enabled("a", False) is False)
    check("损坏文件已备份 .bak", path.with_suffix(".json.bak").exists())

    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# 3. 脚本引擎集成
# ---------------------------------------------------------------------------
def test_manager_integration() -> None:
    print("\n[3] 脚本引擎：注册表 / 三种入口 / 自定义菜单")
    clear_script_registry()
    tmp = Path(tempfile.mkdtemp())
    scripts, cfg = tmp / "scripts", tmp / "cfg"
    gate = threading.Event()
    gate.set()

    make_script(
        scripts,
        "svc",
        """
        [project]
        name = "svc"
        version = "1.0"
        [tool.slimel.script]
        id = "svc"
        name = "服务"
        type = "tool"
        [tool.slimel.script.autostart]
        enabled = true
        action = "start"
        stop_action = "stop"
        delay = 0.05
        """,
        """
        EVENTS = []
        GATE = None
        def get_menu(ctx):
            return [{"id": "start", "label": "启动服务"}]
        def on_action(ctx, aid):
            EVENTS.append(aid)
            if GATE is not None:
                GATE.wait(timeout=3)
        def get_autostart_menu(ctx):
            return [{"id": "status", "label": "查看状态"}]
        def on_autostart_action(ctx, aid):
            EVENTS.append("auto:" + aid)
        """,
    )

    make_script(
        scripts,
        "hook",
        """
        [project]
        name = "hook"
        version = "1.0"
        [tool.slimel.script]
        id = "hook"
        name = "钩子"
        type = "tool"
        [tool.slimel.script.autostart]
        """,
        """
        EVENTS = []
        def run(ctx): EVENTS.append("run")
        def on_autostart(ctx): EVENTS.append("hook")
        def on_autostart_stop(ctx): EVENTS.append("stop")
        """,
    )

    make_script(
        scripts,
        "entry",
        """
        [project]
        name = "entry"
        version = "1.0"
        [tool.slimel.script]
        id = "entry"
        name = "入口"
        type = "tool"
        [tool.slimel.script.autostart]
        enabled = true
        """,
        """
        EVENTS = []
        def run(ctx): EVENTS.append("entry")
        """,
    )

    make_script(
        scripts,
        "brain",
        """
        [project]
        name = "brain"
        version = "1.0"
        [tool.slimel.script]
        id = "brain"
        name = "大脑"
        type = "brain"
        [tool.slimel.script.autostart]
        """,
        """
        def update(ctx, dt): pass
        """,
    )

    make_script(
        scripts,
        "badimport",
        """
        [project]
        name = "badimport"
        version = "1.0"
        [tool.slimel.script]
        id = "badimport"
        name = "坏脚本"
        type = "tool"
        [tool.slimel.script.autostart]
        enabled = true
        """,
        "raise RuntimeError('boom')\n",
    )

    mgr = ScriptManager(SlimeConfig(), scripts, cfg)
    try:
        ids = mgr.load_all()
        check("五个脚本都被扫描", len(ids) == 5, ids)
        items = {i["script_id"]: i for i in mgr.get_autostart_items()}
        check("五个声明都进入自启表", set(items) == set(ids), set(items))
        check(
            "svc 解析为 action",
            items["svc"]["start_kind"] == "action" and items["svc"]["stop_kind"] == "action",
            items["svc"],
        )
        check("hook 解析为 hook", items["hook"]["start_kind"] == "hook", items["hook"])
        check("entry 解析为 entry", items["entry"]["start_kind"] == "entry", items["entry"])
        check("entry 出厂默认勾选", items["entry"]["default_enabled"] is True)
        check("brain 标记自启异常", items["brain"]["error"] != "", items["brain"])
        check("badimport 条目保留且 broken", items["badimport"]["broken"] is True, items["badimport"])

        check("启动 svc 提交成功", mgr.invoke_autostart("svc", None, "start"))
        svc = mgr.get_script("svc")
        check("on_action 收到 start", wait_until(lambda: "start" in svc.module.EVENTS), svc.module.EVENTS)

        done_events = []
        check("自启动支持完成回调", mgr.invoke_autostart("svc", None, "start", on_done=done_events.append))
        check("完成回调收到成功", wait_until(lambda: done_events == [True]), done_events)

        gate.clear()
        svc.module.GATE = gate
        mgr.invoke_autostart("svc", None, "start")
        time.sleep(0.1)
        check("启动中再次触发被拒", mgr.invoke_autostart("svc", None, "start") is False)
        check("任务页同一动作也被自启占用", mgr.invoke_action("svc", "start", None) is False)
        running_item = {i["script_id"]: i for i in mgr.get_autostart_items()}["svc"]
        check("运行阶段标记为 start", running_item.get("running_phase") == "start", running_item)
        check("任务页停止可提交（等待生命周期锁）", mgr.invoke_action("svc", "stop", None) is True)
        time.sleep(0.1)
        check("启动未结束时停止不执行", "stop" not in svc.module.EVENTS, svc.module.EVENTS)
        gate.set()
        check("启动结束后停止执行", wait_until(lambda: "stop" in svc.module.EVENTS), svc.module.EVENTS)
        check("动作结束运行集合清空", wait_until(lambda: not svc.running_actions), svc.running_actions)

        gate.clear()
        check("停止 svc 提交成功", mgr.invoke_autostart("svc", None, "stop"))
        time.sleep(0.1)
        stop_item = {i["script_id"]: i for i in mgr.get_autostart_items()}["svc"]
        check("运行阶段标记为 stop", stop_item.get("running_phase") == "stop", stop_item)
        gate.set()
        check("on_action 收到 stop", wait_until(lambda: "stop" in svc.module.EVENTS), svc.module.EVENTS)

        check("hook 启动", mgr.invoke_autostart("hook", None, "start"))
        hook = mgr.get_script("hook")
        check("on_autostart 被调用", wait_until(lambda: "hook" in hook.module.EVENTS))
        check("hook 同步停止", mgr.run_autostart_blocking("hook", None, "stop"))
        check("on_autostart_stop 被调用", hook.module.EVENTS.count("stop") == 1, hook.module.EVENTS)

        check("entry 启动", mgr.invoke_autostart("entry", None, "start"))
        entry = mgr.get_script("entry")
        check("run 被调用", wait_until(lambda: "entry" in entry.module.EVENTS))

        acts = mgr.get_autostart_menu("svc", None)
        check("自定义自启菜单返回 status", [a["id"] for a in acts] == ["status"], acts)
        check("有 on_autostart_action 时动作可用", acts[0]["enabled"] is True)
        check("自定义动作提交", mgr.invoke_autostart_action("svc", "status", None))
        check("on_autostart_action 被调用", wait_until(lambda: "auto:status" in svc.module.EVENTS), svc.module.EVENTS)

        # 刷新/卸载前自动停止，避免旧监听占端口
        before_stop = hook.module.EVENTS.count("stop")
        mgr.unload_script("hook", reclaim_id=False, ctx=object())
        check("卸载前调用一次停止钩子", hook.module.EVENTS.count("stop") == before_stop + 1, hook.module.EVENTS)
    finally:
        mgr.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
        clear_script_registry()


# ---------------------------------------------------------------------------
# 4. 宿主：菜单 / 勾选 / 本次启动 / 退出
# ---------------------------------------------------------------------------
class FakeMgr:
    def __init__(self) -> None:
        self.calls: list = []
        self.reject_next_start = False
        self.defer_done = False
        self.pending_done: list = []
        self.items = [
            {
                "script_id": "svc",
                "name": "服务",
                "type": "tool",
                "broken": False,
                "tripped": False,
                "enabled": True,
                "error": "",
                "default_enabled": False,
                "delay": 0.05,
                "start_kind": "action",
                "stop_kind": "action",
                "action": "start",
                "stop_action": "stop",
                "has_menu": True,
                "has_action": True,
                "running": False,
                "running_phase": "",
            },
            {
                "script_id": "dead",
                "name": "坏脚本",
                "type": "tool",
                "broken": True,
                "tripped": False,
                "enabled": False,
                "error": "导入失败",
                "default_enabled": True,
                "delay": None,
                "start_kind": "",
                "stop_kind": "",
                "action": "",
                "stop_action": "",
                "has_menu": False,
                "has_action": False,
                "running": False,
                "running_phase": "",
            },
        ]

    def get_autostart_items(self):
        return [dict(item) for item in self.items]

    def invoke_autostart(self, sid, ctx, phase, on_done=None):
        self.calls.append((sid, phase))
        if self.reject_next_start:
            self.reject_next_start = False
            if on_done is not None:
                on_done(False)
            return False
        if on_done is not None:
            if self.defer_done:
                self.pending_done.append((phase, on_done))
            else:
                on_done(True)
        return True

    def invoke_autostart_action(self, sid, aid, ctx):
        self.calls.append((sid, aid))
        return True

    def get_autostart_menu(self, sid, ctx):
        return [{"id": "status", "label": "状态", "enabled": True}]

    def get_script(self, sid):
        return None

    def run_autostart_blocking(self, sid, ctx, phase):
        self.calls.append((sid, "blocking-" + phase))
        return True


class FakeLoader:
    def __init__(self) -> None:
        self.reload_calls = 0

    def reload_scripts(self, ctx):
        self.reload_calls += 1
        return []


class FakeCtx:
    def __init__(self, mgr: FakeMgr, loader: FakeLoader | None = None) -> None:
        self.script_mgr = mgr
        self.refreshes = 0
        if loader is not None:
            self.script_host = loader

    def request_script_menu_refresh(self) -> None:
        self.refreshes += 1


def _labels(host: AutostartHost, ctx: FakeCtx) -> list:
    return [label for label, _ in host.build_menu(ctx)]


def _find(host: AutostartHost, ctx: FakeCtx, prefix: str):
    for label, payload in host.build_menu(ctx):
        if label.startswith(prefix):
            return label, payload
    return None, None


def test_host() -> None:
    print("\n[4] 自启动宿主")
    tmp = Path(tempfile.mkdtemp())
    cfg = SlimeConfig()
    cfg.autostart_delay_seconds = 0.05
    mgr = FakeMgr()
    ctx = FakeCtx(mgr)
    host = AutostartHost(cfg, tmp)

    labels = _labels(host, ctx)
    check(
        "菜单含本体/脚本分段/勾选/本次启动/异常/刷新",
        any(x.startswith("— Slime 本体（系统级）") for x in labels)
        and any(x.startswith("— 脚本（随 Slime 启动）") for x in labels)
        and any(x.startswith("○ 自动启动：服务") for x in labels)
        and any(x.startswith("▶ 本次启动：服务") for x in labels)
        and any(x.startswith("[异常] 坏脚本") for x in labels)
        and any("刷新自启动列表" in x for x in labels),
        labels,
    )

    label, callback = _find(host, ctx, "○ 自动启动：服务")
    check("勾选行可点击", callable(callback), label)
    check("切换回调保持菜单打开", callback() is True)
    check("开启后调用 start", ("svc", "start") in mgr.calls, mgr.calls)
    check("开启后持久化为 true", host.is_enabled(ctx, "svc") is True)
    check("开启后标记本次已启动", host.is_started("svc") is True)
    check(
        "开启后菜单变 ✓/■",
        any(x.startswith("✓ 自动启动：服务") for x in _labels(host, ctx))
        and any(x.startswith("■ 停止：服务") for x in _labels(host, ctx)),
        _labels(host, ctx),
    )

    label, callback = _find(host, ctx, "■ 停止：服务")
    check("停止回调保持菜单打开", callback() is True)
    check("停止调用 stop", ("svc", "stop") in mgr.calls, mgr.calls)
    check("停止后清掉本次标记", host.is_started("svc") is False)

    # 手动停止不改持久化开关；先关掉「自动启动」，再验证「本次启动」不落盘
    label, callback = _find(host, ctx, "✓ 自动启动：服务")
    callback()
    check("关闭自动启动后持久化为 false", host.is_enabled(ctx, "svc") is False)
    label, callback = _find(host, ctx, "▶ 本次启动：服务")
    callback()
    check("本次启动只拉起不持久化", host.is_started("svc") is True and host.is_enabled(ctx, "svc") is False)
    host.stop(ctx, "svc")

    # 自定义菜单子页
    label, payload = _find(host, ctx, "▤ 服务")
    check("自定义菜单是子菜单", isinstance(payload, tuple) and payload[0] == "submenu", payload)
    check("子页含脚本动作", [x[0] for x in payload[1]] == ["状态"], payload)

    # 启动仍在进行时点停止：不误清本次标记，等启动结束后可再停
    host.start_once(ctx, "svc")
    mgr.reject_next_start = True
    label, callback = _find(host, ctx, "■ 停止：服务")
    callback()
    check("停止被启动占用时保留已启动标记", host.is_started("svc") is True)
    host.stop(ctx, "svc")
    check("启动结束后可再次停止", host.is_started("svc") is False)

    # 脚本重载后内存态同步（真实引擎在 unload 时已停服务）
    host.start_once(ctx, "svc")
    host.reset_after_reload(ctx, "svc")
    check("单脚本重载清掉已启动标记", host.is_started("svc") is False)
    host.start_once(ctx, "svc")
    host.reset_after_reload(ctx)
    check("全量刷新清掉所有已启动标记", host.is_started("svc") is False)

    # 退出：只停本次拉起的，坏了/没拉起的不碰
    host.start_once(ctx, "svc")
    host.shutdown(ctx)
    check("退出时同步停止", ("svc", "blocking-stop") in mgr.calls)
    check("退出后清掉本次标记", host.is_started("svc") is False)

    # 关闭退出停止开关后不再调用
    cfg.autostart_stop_on_exit = False
    mgr.calls.clear()
    host.start_once(ctx, "svc")
    host.shutdown(ctx)
    check("关掉退出停止后不调用 stop", mgr.calls == [("svc", "start")], mgr.calls)

    shutil.rmtree(tmp, ignore_errors=True)


def test_schedule_and_settings_menu() -> None:
    print("\n[5] 延迟调度 / 设置子菜单接入")
    tmp = Path(tempfile.mkdtemp())
    cfg = SlimeConfig()
    cfg.autostart_delay_seconds = 0.03
    mgr = FakeMgr()
    ctx = FakeCtx(mgr)
    host = AutostartHost(cfg, tmp)
    host.state.set_enabled("svc", True)
    host.state.save()

    host.schedule_startup(ctx)
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(250, loop.quit)
    loop.exec()
    check("延迟到点自动拉起", ("svc", "start") in mgr.calls, mgr.calls)
    check("延迟拉起标记已启动", host.is_started("svc") is True)

    class FakeHost:
        def __init__(self) -> None:
            self.cfg = SlimeConfig()
            self.script_mgr = mgr
            self.autostart = host

        def _start_demo(self) -> None:
            pass

        def _toggle_wander(self) -> None:
            pass

        def _cycle_text_theme(self) -> None:
            pass

        def _toggle_menu_bold(self) -> None:
            pass

    settings = build_settings_submenu(FakeHost())
    entry = next((p for label, p in settings if label == "开机自启动"), None)
    check("设置页含「开机自启动」子菜单", isinstance(entry, tuple) and entry[0] == "submenu", entry)
    check(
        "子页复用自启菜单条目",
        any(label.startswith("✓ 自动启动：服务") for label, _ in entry[1]),
        entry[1] if entry else None,
    )

    host.shutdown(ctx)
    shutil.rmtree(tmp, ignore_errors=True)


def _pump(ms: int) -> None:
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_timer_lifecycle() -> None:
    print("\n[6] 定时器生命周期 / 完成回调 / 刷新")
    tmp = Path(tempfile.mkdtemp())
    cfg = SlimeConfig()
    cfg.autostart_delay_seconds = 0.05

    # 延迟窗口内取消勾选：到点不能启动
    mgr = FakeMgr()
    ctx = FakeCtx(mgr)
    host = AutostartHost(cfg, tmp)
    host.state.set_enabled("svc", True)
    host.schedule_startup(ctx)
    host.state.set_enabled("svc", False)
    _pump(220)
    check("延迟内取消后不启动", ("svc", "start") not in mgr.calls, mgr.calls)
    check("延迟内取消后无已启动标记", host.is_started("svc") is False)
    host.shutdown(ctx)

    # 关闭后旧定时器不能触发
    mgr2 = FakeMgr()
    ctx2 = FakeCtx(mgr2)
    host2 = AutostartHost(cfg, tmp)
    host2.state.set_enabled("svc", True)
    host2.schedule_startup(ctx2)
    host2.shutdown(ctx2)
    _pump(220)
    check("shutdown 后定时器不触发", ("svc", "start") not in mgr2.calls, mgr2.calls)

    # 超大 delay 不崩、且被钳位
    mgr3 = FakeMgr()
    mgr3.items[0]["delay"] = 1e9
    ctx3 = FakeCtx(mgr3)
    host3 = AutostartHost(cfg, tmp)
    host3.state.set_enabled("svc", True)
    try:
        host3.schedule_startup(ctx3)
        no_overflow = True
    except Exception as exc:  # noqa: BLE001
        no_overflow = False
        print("     超大 delay 异常：", exc)
    check("超大 delay 不抛异常", no_overflow)
    check("超大 delay 被钳到 60 秒", host3._delay_seconds(mgr3.items[0]) == 60.0)
    host3.shutdown(ctx3)

    # start 未完成时 stop 不能提前清标记；完成回调才清
    mgr4 = FakeMgr()
    ctx4 = FakeCtx(mgr4)
    host4 = AutostartHost(cfg, tmp)
    host4.state.set_enabled("svc", True)
    host4.start_once(ctx4, "svc")
    check("启动完成标记已置位", host4.is_started("svc") is True)
    mgr4.defer_done = True
    host4.stop(ctx4, "svc")
    check("停止提交后仍保留启动标记", host4.is_started("svc") is True)
    mgr4.items[0]["running"] = True
    mgr4.items[0]["running_phase"] = "stop"
    labels = _labels(host4, ctx4)
    check("停止运行中显示「正在停止」", any(x.startswith("⏳ 正在停止：服务") for x in labels), labels)
    phase, callback = mgr4.pending_done.pop(0)
    callback(True)
    check("停止完成回调清掉标记", host4.is_started("svc") is False)
    host4.shutdown(ctx4)

    # 启动动作尚未结束时请求停止：先排队，启动完成后才提交 stop
    mgr7 = FakeMgr()
    ctx7 = FakeCtx(mgr7)
    host7 = AutostartHost(cfg, tmp)
    host7.state.set_enabled("svc", True)
    mgr7.defer_done = True
    host7.start_once(ctx7, "svc")
    host7.stop(ctx7, "svc")
    check("启动中停止只排队不并发", mgr7.calls == [("svc", "start")], mgr7.calls)
    start_cb = mgr7.pending_done.pop(0)[1]
    start_cb(True)
    check("启动完成后自动提交停止", ("svc", "stop") in mgr7.calls, mgr7.calls)
    stop_cb = mgr7.pending_done.pop(0)[1]
    stop_cb(True)
    check("排队停止完成后清标记", host7.is_started("svc") is False)
    host7.shutdown(ctx7)

    # 任务页手动执行 stop_action 时清掉自启记账
    mgr8 = FakeMgr()
    ctx8 = FakeCtx(mgr8)
    host8 = AutostartHost(cfg, tmp)
    host8.state.set_enabled("svc", True)
    host8.start_once(ctx8, "svc")
    host8.note_external_action(ctx8, "svc", "stop")
    check("任务页手动停止清掉自启记账", host8.is_started("svc") is False)
    host8.shutdown(ctx8)

    # 刷新应重扫脚本目录，而不是只重建菜单
    loader = FakeLoader()
    mgr5 = FakeMgr()
    ctx5 = FakeCtx(mgr5, loader)
    host5 = AutostartHost(cfg, tmp)
    host5.refresh(ctx5)
    check("刷新自启动列表会重扫脚本", loader.reload_calls == 1, loader.reload_calls)
    host5.shutdown(ctx5)

    # 只有启动、没有停止入口的脚本，重载后不自动排队
    mgr6 = FakeMgr()
    mgr6.items[0]["stop_kind"] = ""
    mgr6.items[0]["stop_action"] = ""
    ctx6 = FakeCtx(mgr6)
    host6 = AutostartHost(cfg, tmp)
    host6.state.set_enabled("svc", True)
    host6.reset_after_reload(ctx6, "svc")
    check("无停止入口重载后不重新排队", "svc" not in host6._timers, host6._timers)
    host6.shutdown(ctx6)

    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_decl_parse()
    test_state_store()
    test_manager_integration()
    test_host()
    test_schedule_and_settings_menu()
    test_timer_lifecycle()
    print(f"\n===== 自启动回归：{PASS} 通过 / {FAIL} 失败 =====")
    sys.exit(0 if FAIL == 0 else 1)
