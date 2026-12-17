#!/usr/bin/env python3
"""Slime 本体「开机启动」回归测试（纯 stdlib，不需要真实 Windows 注册表）。

覆盖：
1. 启动命令生成：源码 / pythonw 选择、路径绝对化、含空格路径的 Windows 引号；
2. 状态机：未登记 / 已登记 / 路径失效 / 脏类型 / 读写异常 / 非 Windows；
3. 幂等：重复 enable、重复 disable、toggle 开→关→开；
4. 修复：路径失效时 toggle 重写 Run 值；
5. 菜单接入：本体开关文案、点击切换、失败/失效/不支持的降级文案。

运行：
    cd slimel
    python test_bootstart.py
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
logging.getLogger("slime.autostart.boot").setLevel(logging.CRITICAL)  # 异常分支会打 ERROR 日志

from slime import SlimeConfig
from slime.autostart import AutostartHost, SystemBootManager
from slime.autostart.boot import (RUN_KEY, VALUE_NAME, build_launch_command,
                                  STATUS_DISABLED, STATUS_ENABLED,
                                  STATUS_ERROR, STATUS_STALE,
                                  STATUS_UNSUPPORTED)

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


class FakeKey:
    def __init__(self, path: str) -> None:
        self.path = path


class FakeRegistry:
    """winreg 的最小内存替身（只实现 boot.py 用到的 API）。"""

    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002
    KEY_WOW64_64KEY = 0x0100
    REG_SZ = 1
    REG_BINARY = 3

    def __init__(self) -> None:
        self.values: dict[str, dict[str, tuple[object, int]]] = {}
        self.fail_open: Exception | None = None
        self.fail_create: Exception | None = None
        self.fail_set: Exception | None = None
        self.fail_delete: Exception | None = None
        self.closed = 0

    def OpenKey(self, root, path, reserved=0, access=0):
        if self.fail_open is not None:
            raise self.fail_open
        if path not in self.values:
            raise FileNotFoundError(path)
        return FakeKey(path)

    def CreateKeyEx(self, root, path, reserved=0, access=0):
        if self.fail_create is not None:
            raise self.fail_create
        self.values.setdefault(path, {})
        return FakeKey(path)

    def QueryValueEx(self, key: FakeKey, name: str):
        table = self.values.get(key.path, {})
        if name not in table:
            raise FileNotFoundError(name)
        return table[name]

    def SetValueEx(self, key: FakeKey, name, reserved, vtype, value):
        if self.fail_set is not None:
            raise self.fail_set
        self.values.setdefault(key.path, {})[name] = (value, vtype)

    def DeleteValue(self, key: FakeKey, name: str):
        if self.fail_delete is not None:
            raise self.fail_delete
        table = self.values.get(key.path, {})
        if name not in table:
            raise FileNotFoundError(name)
        del table[name]

    def CloseKey(self, key: FakeKey) -> None:
        self.closed += 1


CMD = [r"C:\Program Files\Python\pythonw.exe", r"C:\my code\slime_ball.py"]
CMD_LINE = r'"C:\Program Files\Python\pythonw.exe" "C:\my code\slime_ball.py"'


def make_manager(reg: FakeRegistry, platform: str = "win32") -> SystemBootManager:
    return SystemBootManager(registry=reg, command_builder=lambda: list(CMD),
                             platform=platform)


# ---------------------------------------------------------------------------
# 1. 命令行生成
# ---------------------------------------------------------------------------
def test_command_builder() -> None:
    print("\n[1] 启动命令生成")
    parts = build_launch_command()
    check("返回解释器 + 脚本两个参数", len(parts) == 2, parts)
    check("解释器是绝对路径", Path(parts[0]).is_absolute(), parts)
    check("入口指向 slime_ball.py", Path(parts[1]).name == "slime_ball.py", parts)
    check("入口文件真实存在", Path(parts[1]).is_file(), parts)

    mgr = make_manager(FakeRegistry())
    check("含空格路径按 Windows 规则加引号", mgr.command_line() == CMD_LINE,
          mgr.command_line())


# ---------------------------------------------------------------------------
# 2. 状态机与注册表读写
# ---------------------------------------------------------------------------
def test_status_and_toggle() -> None:
    print("\n[2] 状态机 / 读写 / 幂等")
    reg = FakeRegistry()
    mgr = make_manager(reg)

    check("初始未登记 → disabled", mgr.status() == STATUS_DISABLED, mgr.status())
    check("enable 成功", mgr.enable() is True, mgr.last_error)
    check("写入 Run 键", RUN_KEY in reg.values, reg.values)
    check("值名固定为 Slimel",
          reg.values[RUN_KEY].get(VALUE_NAME) == (CMD_LINE, reg.REG_SZ),
          reg.values[RUN_KEY])
    check("写入后 → enabled", mgr.status() == STATUS_ENABLED, mgr.status())
    check("重复 enable 幂等", mgr.enable() is True and mgr.status() == STATUS_ENABLED)

    check("disable 成功", mgr.disable() is True, mgr.last_error)
    check("删除后 → disabled", mgr.status() == STATUS_DISABLED, mgr.status())
    check("重复 disable 幂等", mgr.disable() is True)
    check("键不存在也视为已关闭", make_manager(FakeRegistry()).disable() is True)

    check("toggle 开", mgr.toggle() == STATUS_ENABLED, mgr.status())
    check("toggle 关", mgr.toggle() == STATUS_DISABLED, mgr.status())


def test_stale_and_repair() -> None:
    print("\n[3] 路径失效 / 修复 / 脏数据")
    reg = FakeRegistry()
    reg.values[RUN_KEY] = {
        VALUE_NAME: (r'"C:\old\pythonw.exe" "C:\old\slime_ball.py"', reg.REG_SZ)}
    mgr = make_manager(reg)
    check("指向旧路径 → stale", mgr.status() == STATUS_STALE, mgr.status())
    check("失效时 toggle 重写为当前命令", mgr.toggle() == STATUS_ENABLED, mgr.status())
    check("Run 值已修复",
          reg.values[RUN_KEY][VALUE_NAME][0] == CMD_LINE,
          reg.values[RUN_KEY])

    reg.values[RUN_KEY][VALUE_NAME] = ("", reg.REG_SZ)
    check("空串 → stale", mgr.status() == STATUS_STALE, mgr.status())

    reg.values[RUN_KEY][VALUE_NAME] = (b"\x02\x00", reg.REG_BINARY)
    check("非 REG_SZ → stale 而不是崩溃", mgr.status() == STATUS_STALE, mgr.status())


def test_errors() -> None:
    print("\n[4] 异常边界")
    reg = FakeRegistry()
    reg.fail_open = PermissionError("拒绝访问")
    mgr = make_manager(reg)
    check("读失败 → error", mgr.status() == STATUS_ERROR, mgr.status())
    check("读失败写进 last_error", "读取注册表失败" in mgr.last_error, mgr.last_error)
    check("error 状态 toggle 不改注册表", mgr.toggle() == STATUS_ERROR, mgr.status())

    reg = FakeRegistry()
    reg.fail_set = PermissionError("拒绝写入")
    mgr = make_manager(reg)
    check("写失败 enable 返回 False", mgr.enable() is False)
    check("写失败写进 last_error", "写入注册表失败" in mgr.last_error, mgr.last_error)

    reg = FakeRegistry()
    reg.fail_delete = PermissionError("拒绝删除")
    mgr = make_manager(reg)
    mgr.enable()
    check("删失败 disable 返回 False", mgr.disable() is False)
    check("删失败写进 last_error", "删除注册表值失败" in mgr.last_error, mgr.last_error)

    linux = SystemBootManager(registry=FakeRegistry(), platform="linux")
    check("非 Windows → unsupported", linux.status() == STATUS_UNSUPPORTED,
          linux.status())
    check("非 Windows enable 返回 False", linux.enable() is False)
    check("非 Windows 给出原因", "不支持" in linux.last_error, linux.last_error)


# ---------------------------------------------------------------------------
# 4. 菜单接入
# ---------------------------------------------------------------------------
class FakeMgr:
    def get_autostart_items(self):
        return []


class FakeCtx:
    def __init__(self) -> None:
        self.script_mgr = FakeMgr()
        self.refreshes = 0

    def request_script_menu_refresh(self) -> None:
        self.refreshes += 1


def _labels(host: AutostartHost, ctx: FakeCtx) -> list[str]:
    return [label for label, _ in host.build_menu(ctx)]


def _find(host: AutostartHost, ctx: FakeCtx, prefix: str):
    for label, payload in host.build_menu(ctx):
        if label.startswith(prefix):
            return label, payload
    return None, None


def test_menu() -> None:
    print("\n[5] 菜单接入")
    tmp = Path(tempfile.mkdtemp())
    reg = FakeRegistry()
    boot = make_manager(reg)
    host = AutostartHost(SlimeConfig(), tmp, boot=boot)
    ctx = FakeCtx()

    labels = _labels(host, ctx)
    check("菜单首段是本体", labels[0] == "— Slime 本体（系统级）", labels)
    label, payload = _find(host, ctx, "○ 开机启动 Slime")
    check("未开启显示 ○", label is not None, labels)
    check("点击返回 True 保持菜单", callable(payload) and payload() is True)
    check("点击后实际开启", boot.status() == STATUS_ENABLED, boot.status())
    check("点击后请求刷新菜单", ctx.refreshes >= 1, ctx.refreshes)
    check("刷新后显示 ✓",
          any(l.startswith("✓ 开机启动 Slime") for l in _labels(host, ctx)),
          _labels(host, ctx))

    reg.values[RUN_KEY][VALUE_NAME] = ("old", reg.REG_SZ)
    label, payload = _find(host, ctx, "⚠ 开机启动路径已失效")
    check("失效显示修复项", label is not None, _labels(host, ctx))
    check("修复点击可用", callable(payload) and payload() is True)
    check("修复后恢复 enabled", boot.status() == STATUS_ENABLED, boot.status())

    bad = FakeRegistry()
    bad.fail_open = PermissionError("拒绝")
    host2 = AutostartHost(SlimeConfig(), tmp, boot=make_manager(bad))
    check("读失败显示不可用",
          any("开机启动不可用" in l for l in _labels(host2, ctx)),
          _labels(host2, ctx))

    linux_boot = SystemBootManager(registry=FakeRegistry(), platform="linux")
    host3 = AutostartHost(SlimeConfig(), tmp, boot=linux_boot)
    check("非 Windows 显示不支持",
          any("当前系统不支持开机启动" in l for l in _labels(host3, ctx)),
          _labels(host3, ctx))

    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_command_builder()
    test_status_and_toggle()
    test_stale_and_repair()
    test_errors()
    test_menu()
    print(f"\n===== 本体开机启动回归：{PASS} 通过 / {FAIL} 失败 =====")
    sys.exit(0 if FAIL == 0 else 1)
