#!/usr/bin/env python3
"""阶段一：脚本宿主 UI 协调层 ScriptMenuHost 的离屏回归。

逐帧对拍只覆盖帧循环，覆盖不到菜单构建与 pip 安装状态机；本测试用假
ScriptManager + 假 PipInstaller 离线锁死以下行为（搬迁自 slime_ball，要求
条目文案与页面栈逐字不变）：
  1. 脚本菜单分类（缺依赖 / 硬失败 / brain / 熔断 tripped / custom_menu / 普通
     tool）与「刷新脚本列表 / 打开脚本目录」两个尾项，且连续构建幂等；
  2. 动作子页 enabled/disabled、toggle/action 后 replace_root 保持当前页面；
  3. 缺依赖确认页 -> 只读安装中页（pip 输出按 busy_max_lines 滚动截断）->
     成功 / 失败 / 取消三类结果页；
  4. 成功结果页绑定 receiver 的单次定时器停留后弹回「脚本」页；reload_one 返回
     None / 仍缺依赖 / 仍异常三个边缘结果页文案；
  5. 同一时间只允许一个安装任务；open_script_dir 跨平台分派不炸。

运行：python test_script_host.py
"""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime import SlimeConfig
from slime.ui.menu.view import SlimeMenu
import slime.script_host as sh
from slime.script_host import ScriptMenuHost, open_script_dir

errors = []


def check(name, cond):
    print(f"  {'OK' if cond else 'FAIL'}  {name}")
    if not cond:
        errors.append(name)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------
class FakeInst:
    """最小 ScriptInstance：仅 host 会读到的字段。"""

    def __init__(self, sid, name, **kw):
        self.script_id = sid
        self.name = name
        self.type = kw.get("type", "tool")
        self.broken = kw.get("broken", False)
        self.tripped = kw.get("tripped", False)
        self.missing_deps = list(kw.get("missing_deps", []))
        self.dependencies = list(kw.get("dependencies", []))
        self.last_error = kw.get("last_error", "")
        self.enabled = True
        self.running_actions = set()
        self.permissions = {}
        self.description = ""

    def menu_label(self):
        return self.name

    def claims_danger(self):
        return False


class FakeMgr:
    def __init__(self, menu_items, insts):
        self._menu_items = menu_items
        self.insts = insts
        self.action_items = []
        self.calls = []
        self.reload_one_result = None
        self.run_result = True
        self.script_dir = Path(tempfile.mkdtemp(prefix="slime_scripts_"))

    def _rec(self, name, *a, **k):
        self.calls.append((name, a, k))

    def get_menu_items(self):
        return self._menu_items

    def get_script(self, sid):
        return self.insts.get(sid)

    def get_action_menu(self, sid, ctx):
        self._rec("get_action_menu", sid)
        return self.action_items

    def run_tool(self, sid, ctx):
        self._rec("run_tool", sid)
        return self.run_result

    def toggle_brain(self, sid, ctx):
        self._rec("toggle_brain", sid)

    def invoke_action(self, sid, aid, ctx):
        self._rec("invoke_action", sid, aid)

    def reload_all(self, ctx=None):
        self._rec("reload_all")

    def reload_one(self, sid, ctx=None):
        self._rec("reload_one", sid)
        return self.reload_one_result


class FakeCtx:
    def __init__(self, cfg, menu, mgr):
        self.cfg = cfg
        self.menu = menu
        self.script_mgr = mgr
        self.busy_calls = []
        self.reload_click_count = 0

    def set_busy(self, flag):
        self.busy_calls.append(flag)

    def _reload_scripts(self):
        # 主窗口薄壳替身：被点一次记一次（真实薄壳会 host.reload + _build_menu）
        self.reload_click_count += 1


class FakePip:
    """替身 PipInstaller：line/finished 用 MagicMock 承接 connect，
    测试通过 host 自存的 _line_slot/_finished_slot 手动驱动（等价信号发射）。"""

    made = []

    def __init__(self, requirements, index_url="", parent=None):
        self.requirements = list(requirements)
        self.index_url = index_url
        self.parent = parent
        self._running = True
        self.cancel_called = False
        self.started = False
        self.line = MagicMock()
        self.finished = MagicMock()
        FakePip.made.append(self)

    def is_running(self):
        return self._running

    def start(self):
        self.started = True

    def cancel(self):
        self.cancel_called = True
        self._running = False


class _FakeSignal:
    """替身信号：承接 connect，记录回调供测试手动触发。"""

    def __init__(self):
        self.cb = None

    def connect(self, cb):
        self.cb = cb

    def emit(self):
        if self.cb is not None:
            self.cb()


class FakeTimer:
    """替身 QTimer：记录实例、start 时长与回调（替代旧 singleShot 接缝，AUD2-8）。"""

    instances = []

    def __init__(self, parent=None):
        self.parent = parent
        self.ms = None
        self.single = None
        self.timeout = _FakeSignal()
        FakeTimer.instances.append(self)

    def setSingleShot(self, v):
        self.single = v

    def start(self, ms):
        self.ms = ms

    def stop(self):
        pass

    def fire(self):
        self.timeout.emit()


# ---------------------------------------------------------------------------
# 装配
# ---------------------------------------------------------------------------
cfg = SlimeConfig()
menu = SlimeMenu(cfg)

insts = {
    "s_missing": FakeInst("s_missing", "缺依赖库", broken=True, missing_deps=["requests"], dependencies=["requests"]),
    "s_broken": FakeInst("s_broken", "坏脚本", broken=True, last_error="导入炸了"),
    "s_brain": FakeInst("s_brain", "大脑", type="brain"),
    "s_trip": FakeInst("s_trip", "熔断工具", tripped=True),
    "s_custom": FakeInst("s_custom", "自定义工具"),
    "s_tool": FakeInst("s_tool", "普通工具"),
}
menu_items = [
    {
        "script_id": "s_missing",
        "label": "缺依赖库",
        "broken": True,
        "tripped": False,
        "type": "tool",
        "missing_deps": ["requests"],
        "custom_menu": False,
    },
    {
        "script_id": "s_broken",
        "label": "坏脚本",
        "broken": True,
        "tripped": False,
        "type": "tool",
        "missing_deps": [],
        "custom_menu": False,
    },
    {
        "script_id": "s_brain",
        "label": "大脑",
        "broken": False,
        "tripped": False,
        "type": "brain",
        "missing_deps": [],
        "custom_menu": False,
    },
    {
        "script_id": "s_trip",
        "label": "熔断工具",
        "broken": False,
        "tripped": True,
        "type": "tool",
        "missing_deps": [],
        "custom_menu": False,
    },
    {
        "script_id": "s_custom",
        "label": "自定义工具",
        "broken": False,
        "tripped": False,
        "type": "tool",
        "missing_deps": [],
        "custom_menu": True,
    },
    {
        "script_id": "s_tool",
        "label": "普通工具",
        "broken": False,
        "tripped": False,
        "type": "tool",
        "missing_deps": [],
        "custom_menu": False,
    },
]
mgr = FakeMgr(menu_items, insts)
ctx = FakeCtx(cfg, menu, mgr)


def root_items():
    """模拟主窗口 _root_menu_items：设置 + 脚本 + 退出。"""
    return [
        ("设置", ("submenu", [("文字效果", None)])),
        ("脚本", ("submenu", host.build_script_menu(ctx))),
        ("退出", None),
    ]


host = ScriptMenuHost(cfg, root_items)


def build_and_open_script_page():
    """复刻 _build_menu + 点开「脚本」子菜单，使页面栈停在 [脚本]。"""
    menu.clear()
    for label, payload in root_items():
        if isinstance(payload, tuple) and payload[0] == "submenu":
            menu.add_submenu(label, payload[1])
        else:
            menu.add_item(label, payload)
    script_node = next(n for n in menu.model.root if n.label == "脚本")
    menu.model.enter_submenu(script_node)


def titles():
    return [t for t, _ in menu.model.stack]


def labels():
    return [n.label for n in menu.model.visible_nodes()]


# ---------------------------------------------------------------------------
# 1. 菜单分类 + 尾项 + 幂等
# ---------------------------------------------------------------------------
print("[test_menu_classification]")
items = host.build_script_menu(ctx)
item_labels = [lab for lab, _ in items]
check(
    "条目标签序列（6 脚本 + 2 尾项）",
    item_labels
    == ["缺依赖库", "坏脚本", "大脑", "熔断工具", "自定义工具", "普通工具", "— 刷新脚本列表", "— 打开脚本目录"],
)
check(
    "custom_menu 载荷为子页元组",
    isinstance(items[4][1], tuple) and items[4][1][0] == "submenu" and isinstance(items[4][1][1], list),
)
check("其余脚本项载荷为可点击回调", all(callable(cb) for i, (_, cb) in enumerate(items[:6]) if i != 4))
# 尾项接线
items[-2][1]()
check("「刷新脚本列表」绑主窗口薄壳", ctx.reload_click_count == 1)
check("「打开脚本目录」是无参回调", callable(items[-1][1]))
# 幂等：再构建一次，标签序列与子页结构一致
items2 = host.build_script_menu(ctx)
check("连续构建标签序列一致", [l for l, _ in items2] == item_labels)
check("连续构建 custom 子页结构一致", [a[0] for a in items2[4][1][1]] == [a[0] for a in items[4][1][1]])

# ---------------------------------------------------------------------------
# 2. 动作子页 + toggle/action 保持页面刷新
# ---------------------------------------------------------------------------
print("[test_action_and_toggle]")
mgr.action_items = [
    {"id": "a1", "label": "动作一", "enabled": True},
    {"id": "a2", "label": "动作二（运行中）", "enabled": False},
]
build_and_open_script_page()
acts = host.build_action_items(ctx, "s_custom")
check("动作子页标签", [l for l, _ in acts] == ["动作一", "动作二（运行中）"])
check("启用项可点 / 禁用项为 None", callable(acts[0][1]) and acts[1][1] is None)
ret = acts[0][1]()
check("动作回调返回 True（保持页面）", ret is True)
check(
    "invoke_action 已调用",
    (
        "invoke_action",
        ("s_custom", "a1"),
    )
    in [(c[0], c[1]) for c in mgr.calls],
)
check("动作后页面栈仍停在脚本页", titles() == ["脚本"])
# brain toggle
brain_cb = next(cb for lab, cb in host.build_script_menu(ctx) if lab == "大脑")
check("toggle 返回 True", brain_cb() is True)
check("toggle_brain 已调用", any(c[0] == "toggle_brain" for c in mgr.calls))
check("toggle 后页面栈仍停在脚本页", titles() == ["脚本"])

# ---------------------------------------------------------------------------
# 3. 缺依赖确认页 / 硬失败不跳页
# ---------------------------------------------------------------------------
print("[test_install_confirm]")
build_and_open_script_page()
ret = host.open_install_confirm(ctx, "s_missing")
check("open_install_confirm 返回 True", ret is True)
check("确认页标题栈", titles() == ["脚本", "安装依赖·缺依赖库"])
conf = labels()
check("确认页文案", conf == ["缺少运行库：requests", "将调用 pip 安装上述依赖", "", "✓ 是，开始安装", "✗ 否，返回"])
build_and_open_script_page()
host.open_install_confirm(ctx, "s_broken")
check("硬失败（无缺依赖）不跳页", titles() == ["脚本"])

# ---------------------------------------------------------------------------
# 4. 安装成功全流程（输出滚动 + 结果页 + 自动返回）
# ---------------------------------------------------------------------------
print("[test_install_success]")
orig_pip = sh.PipInstaller
orig_timer = sh.QTimer
sh.PipInstaller = FakePip
FakeTimer.instances = []
sh.QTimer = FakeTimer
try:
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    ret = host.start_install(ctx, "s_missing")
    pip = FakePip.made[-1]
    check("start_install 返回 True", ret is True)
    check("PipInstaller 依赖串", pip.requirements == ["requests"])
    check("installer 已 start", pip.started)
    check("忙碌态开启", ctx.busy_calls[-1] is True and menu.busy is True)
    check("安装中页标题", titles() == ["脚本", "安装依赖"])
    check("安装中初始文案", labels() == ["正在安装：requests", "启动 pip…"])
    # 7 行输出，busy_max_lines=6，应只保留最后 6 行（连同标题共 7 行）
    for t in [
        "Collecting requests",
        "Downloading",
        "Building",
        "Installing 1",
        "Installing 2",
        "Installing 3",
        "Installing 4",
    ]:
        host._line_slot(t)
    page = labels()
    check("输出按 6 行截断（含标题共 7 行）", len(page) == 7)
    check(
        "标题在首行且最早输出被截掉",
        page[0] == "正在安装…" and "Collecting requests" not in page and page[-1] == "Installing 4",
    )
    # 成功结束：reload_one 返回健康实例
    mgr.reload_one_result = FakeInst("s_missing", "缺依赖库")
    calls_before = len(mgr.calls)
    host._finished_slot(True, "安装完成：requests")
    check("成功触发 reload_one", any(c[0] == "reload_one" for c in mgr.calls[calls_before:]))
    check("忙碌态关闭", ctx.busy_calls[-1] is False and menu.busy is False)
    check("成功结果页标题栈", titles() == ["脚本", "安装结果"])
    check("成功结果页文案", labels() == ["✓ 安装完成，脚本已加载"])
    check("登记一次 1.5s 自动返回", len(FakeTimer.instances) == 1 and FakeTimer.instances[0].ms == 1500)
    check("定时器为单次模式", FakeTimer.instances[0].single is True)
    FakeTimer.instances[0].fire()
    check("自动返回弹回脚本页", titles() == ["脚本"])
finally:
    sh.PipInstaller = orig_pip
    sh.QTimer = orig_timer

# ---------------------------------------------------------------------------
# 5. 安装失败（含 tail 三行 + 手动返回项）
# ---------------------------------------------------------------------------
print("[test_install_failure]")
sh.PipInstaller = FakePip
try:
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    for t in ["out1", "out2", "out3", "out4"]:
        host._line_slot(t)
    reload_calls = [c for c in mgr.calls if c[0] == "reload_one"]
    host._finished_slot(False, "pip 退出码 1（依赖可能未装全）")
    check("失败不 reload_one", [c for c in mgr.calls if c[0] == "reload_one"] == reload_calls)
    check("失败结果页标题栈", titles() == ["脚本", "安装结果"])
    fl = labels()
    check("失败首行文案", fl[0] == "✗ pip 退出码 1（依赖可能未装全）")
    check("失败页带最后 3 行 tail", fl[1:4] == ["out2", "out3", "out4"])
    check("失败页末项手动返回", fl[-1] == "← 返回")
finally:
    sh.PipInstaller = orig_pip

# ---------------------------------------------------------------------------
# 6. 取消安装（右键 cancel -> worker 发「已取消」）
# ---------------------------------------------------------------------------
print("[test_install_cancel]")
sh.PipInstaller = FakePip
try:
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    pip = FakePip.made[-1]
    host.cancel_install(ctx)
    check("cancel 调 installer.cancel", pip.cancel_called)
    host._finished_slot(False, "已取消安装")
    check("取消结果首行", labels()[0] == "✗ 已取消安装")
    check("取消结果末项返回", labels()[-1] == "← 返回")
finally:
    sh.PipInstaller = orig_pip

# ---------------------------------------------------------------------------
# 7. 成功但 reload_one 的三种边缘结果
# ---------------------------------------------------------------------------
print("[test_install_edge_results]")
sh.PipInstaller = FakePip
sh.QTimer = FakeTimer  # 边缘页不关心自动返回
try:
    # 7a 脚本目录已被移除 -> None
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    mgr.reload_one_result = None
    host._finished_slot(True, "安装完成")
    nl = labels()
    check("None 结果页", "⚠ 依赖已装，但未找到该脚本" in nl and "可「刷新脚本列表」" in nl and nl[-1] == "← 返回")
    # 7b 仍缺依赖
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    mgr.reload_one_result = FakeInst("s_missing", "缺依赖库", broken=True, missing_deps=["numpy"])
    host._finished_slot(True, "安装完成")
    check("仍缺依赖结果页", labels()[0] == "✗ 仍缺少：numpy" and "请检查 pip 输出后刷新" in labels())
    # 7c 已装但脚本仍异常
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    mgr.reload_one_result = FakeInst("s_missing", "缺依赖库", broken=True, last_error="运行期 boom")
    host._finished_slot(True, "安装完成")
    el = labels()
    check("仍异常结果页", "⚠ 已安装但脚本仍异常" in el and "运行期 boom" in el and el[-1] == "← 返回")
finally:
    sh.PipInstaller = orig_pip
    sh.QTimer = orig_timer

# ---------------------------------------------------------------------------
# 8. 同一时间只允许一个安装任务
# ---------------------------------------------------------------------------
print("[test_install_single_flight]")
sh.PipInstaller = FakePip
try:
    FakePip.made = []
    build_and_open_script_page()
    host.open_install_confirm(ctx, "s_missing")
    host.start_install(ctx, "s_missing")
    first = FakePip.made[-1]
    ret = host.start_install(ctx, "s_tool")  # 安装中再次触发
    check("安装中再次 start 返回 True 且不新建", ret is True and len(FakePip.made) == 1 and FakePip.made[-1] is first)
    check("在装 sid 未被替换", host._install_sid == "s_missing")
finally:
    sh.PipInstaller = orig_pip

# ---------------------------------------------------------------------------
# 9. open_script_dir 跨平台分派（Linux 走 xdg-open）
# ---------------------------------------------------------------------------
print("[test_open_script_dir]")
fake_sub = MagicMock()
orig_sub = sh.subprocess
sh.subprocess = fake_sub
try:
    open_script_dir(mgr.script_dir)
    if sys.platform.startswith("win"):
        check("Windows 分派不抛错", True)
    elif sys.platform == "darwin":
        check("macOS 调 open", fake_sub.Popen.call_args[0][0] == ["open", str(mgr.script_dir)])
    else:
        check("Linux 调 xdg-open", fake_sub.Popen.call_args[0][0] == ["xdg-open", str(mgr.script_dir)])
finally:
    sh.subprocess = orig_sub


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def test_script_host():
    assert not errors, errors
