"""「设置 → 开机自启动」子菜单组装（零 Qt、零绘制、零业务调用）。

菜单第一段是 **Slime 本体** 的系统级开机启动开关（写 Windows 登录项），
第二段才是逐脚本的「随主程序启动」勾选。

菜单内核只认 ``(label, payload)`` 旧元组与 ``('submenu', items)`` 标记：
- 叶子项的 payload 是**无参回调**；返回 ``True`` 让菜单停留在当前页；
- ``None`` 表示禁用/只读项（点击无反应、不关闭）；
- 回调里需要的 ctx / script_id 用默认参数在闭包构造时绑定。

本模块只读 ``ctx.script_mgr.get_autostart_items()`` 与宿主状态，不 import
脚本引擎、不 import 主窗口（TYPE_CHECKING 仅注解）。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, List, Tuple

from .boot import (STATUS_DISABLED, STATUS_ENABLED, STATUS_ERROR,
                   STATUS_STALE, STATUS_UNSUPPORTED)

if TYPE_CHECKING:
    from slime_ball import SlimeBall
    from .host import AutostartHost

# 菜单条目形态（与 script_host / ui.menu.builder 保持一致）
MenuItem = Tuple[str, object]


def _system_boot_item(host: "AutostartHost", ctx: "SlimeBall") -> MenuItem:
    """本体开机启动那一行：按注册表实际状态给文案，失效时点击即修复。"""
    status = host.system_boot_status()
    if status == STATUS_UNSUPPORTED:
        return ("（当前系统不支持开机启动）", None)
    if status == STATUS_ERROR:
        return ("⚠ 开机启动不可用（详见日志）", None)
    if status == STATUS_STALE:
        return ("⚠ 开机启动路径已失效，点此修复",
                lambda target=ctx: host.toggle_system_boot(target))
    mark = "✓" if status == STATUS_ENABLED else "○"
    return (f"{mark} 开机启动 Slime（登录后自动运行）",
            lambda target=ctx: host.toggle_system_boot(target))


def build_menu(host: "AutostartHost", ctx: "SlimeBall") -> List[MenuItem]:
    """构建自启动页：本体开关 + 每脚本两行（持久开关 + 本次启动/停止）。"""
    items: List[MenuItem] = [
        ("— Slime 本体（系统级）", None),
        _system_boot_item(host, ctx),
        ("— 脚本（随 Slime 启动）：点行切换", None),
    ]
    records = sorted(ctx.script_mgr.get_autostart_items(),
                     key=lambda item: str(item.get("name", "")))
    if not records:
        items.append(("（没有脚本声明自启动）", None))

    for item in records:
        sid = str(item["script_id"])
        name = str(item.get("name", sid))
        if item.get("broken"):
            items.append((f"[异常] {name}", None))
            continue
        if item.get("error"):
            items.append((f"[自启异常] {name}", None))
            continue

        mark = "✓" if host.is_enabled(ctx, sid) else "○"
        items.append((
            f"{mark} 自动启动：{name}",
            lambda target_ctx=ctx, target_sid=sid: host.toggle(target_ctx, target_sid),
        ))

        phase = item.get("running_phase", "")
        if phase == "stop":
            items.append((f"⏳ 正在停止：{name}", None))
        elif host.is_started(sid):
            if item.get("stop_kind"):
                items.append((
                    f"■ 停止：{name}",
                    lambda target_ctx=ctx, target_sid=sid: host.stop(
                        target_ctx, target_sid),
                ))
            else:
                items.append((f"✓ 已启动（本次）：{name}", None))
        elif item.get("running") or phase == "start":
            items.append((f"⏳ 正在启动：{name}", None))
        else:
            items.append((
                f"▶ 本次启动：{name}",
                lambda target_ctx=ctx, target_sid=sid: host.start_once(
                    target_ctx, target_sid),
            ))

        if item.get("has_menu"):
            items.append((
                f"▤ {name} · 自启菜单",
                ("submenu", host.build_script_menu(ctx, sid)),
            ))

    items.append(("— 刷新自启动列表",
                  lambda target_ctx=ctx: host.refresh(target_ctx)))
    return items


def build_script_menu(host: "AutostartHost", ctx: "SlimeBall",
                      script_id: str) -> List[MenuItem]:
    """构建脚本自带的 ``get_autostart_menu`` 动作子页。

    没有实现 ``on_autostart_action`` 时全部置灰（只读展示），避免点击无效果。
    """
    actions = ctx.script_mgr.get_autostart_menu(script_id, ctx)
    if not actions:
        return [("（脚本未提供自启菜单）", None)]
    items: List[MenuItem] = []
    for action in actions:
        action_id = str(action.get("id", ""))
        label = str(action.get("label", action_id))
        if not action_id:
            continue
        if action.get("enabled", True):
            callback = (lambda target_ctx=ctx, target_sid=script_id,
                               target_action=action_id:
                        host.run_script_action(target_ctx, target_sid, target_action))
        else:
            callback = None
        items.append((label, callback))
    return items or [("（脚本菜单为空）", None)]
