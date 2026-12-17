"""脚本「随主程序自启动」声明解析（脚本引擎侧，零 Qt、零内部依赖）。

脚本在 ``pyproject.toml`` 中用一张可选表登记自启需求::

    [tool.slimel.script.autostart]
    enabled = true          # 首次登记时的默认值（用户菜单里的选择优先）
    action = "start"        # 可选：走 on_action(ctx, "start")
    stop_action = "stop"    # 可选：走 on_action(ctx, "stop")
    delay = 2.0             # 可选：本脚本的延迟秒数，缺省用主程序全局值

本模块只把原始 TOML 表**规整 + 校验 + 解析出入口种类**，不执行、不持久化、
不碰菜单。真正的调度归 :mod:`slime.autostart`（Layer2），调用归
:meth:`slime.script.manager.ScriptManager.invoke_autostart`。

入口解析优先级（启动）：
1. ``on_autostart(ctx)`` 钩子；
2. ``action`` + ``on_action(ctx, action_id)``；
3. tool 型入口函数（默认 ``run``）。

停止优先级：
1. ``on_autostart_stop(ctx)`` 钩子；
2. ``stop_action`` + ``on_action``；
3. 无停止能力（保持运行，主程序退出时随进程结束）。

``brain`` 型不在入口回退里「自动启用」：brain 的启用状态本来就由脚本菜单
持久化，自启动只负责服务类脚本；brain 若确有启动期动作，实现 ``on_autostart``
即可，语义由作者自己定义。
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional

# 合法入口种类（供 manager / 菜单层判断，不要散落魔法字符串）
START_HOOK = "hook"
START_ACTION = "action"
START_ENTRY = "entry"
STOP_HOOK = "hook"
STOP_ACTION = "action"

# 声明表允许的键；未知键只告警，不阻断
_KNOWN_KEYS = ("enabled", "action", "stop_action", "delay")
# 延迟上限与主配置 autostart_delay_seconds 的 0~60 秒保持一致
MAX_DELAY_SECONDS = 60.0


def parse_autostart_decl(
    script_id: str,
    raw: Any,
    script_type: str,
    *,
    has_on_autostart: bool,
    has_on_autostart_stop: bool,
    has_on_autostart_menu: bool,
    has_on_autostart_action: bool,
    has_on_action: bool,
    has_entry: bool,
) -> Optional[dict]:
    """把 ``[tool.slimel.script.autostart]`` 原始表解析为运行期规格。

    返回 ``None`` 表示脚本**没有登记**自启（不显示在自启菜单、不参与调度）。
    返回 dict 时字段:

    ``enabled``        首次登记默认是否勾选（bool）
    ``action``         启动动作 id（可能为空串）
    ``stop_action``    停止动作 id（可能为空串）
    ``delay``          本脚本延迟秒数（0~60，超出钳位）；None=跟随主程序全局配置
    ``start_kind``     hook/action/entry；空串=无可用入口
    ``stop_kind``      hook/action；空串=无停止能力
    ``has_menu``       脚本是否提供 get_autostart_menu
    ``has_action``     脚本是否提供 on_autostart_action
    ``error``          入口不可用时的中文原因（空串=正常）
    ``warnings``       非致命声明问题（未知键/类型不对等），供 manager 打日志
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        # 不是 TOML 表：按「未登记」处理，由 manager 告警，脚本其余功能不受影响
        return {
            "enabled": False,
            "action": "",
            "stop_action": "",
            "delay": None,
            "start_kind": "",
            "stop_kind": "",
            "has_menu": False,
            "has_action": False,
            "error": "autostart 段不是 TOML 表",
            "warnings": [],
        }

    warnings: list[str] = []
    for key in raw:
        if key not in _KNOWN_KEYS:
            warnings.append(f"未知键 {key!r} 已忽略")

    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        warnings.append(f"enabled={enabled!r} 不是布尔值，按 false 处理")
        enabled = False

    action = raw.get("action", "")
    if not isinstance(action, str):
        warnings.append(f"action={action!r} 不是字符串，已忽略")
        action = ""
    action = action.strip()

    stop_action = raw.get("stop_action", "")
    if not isinstance(stop_action, str):
        warnings.append(f"stop_action={stop_action!r} 不是字符串，已忽略")
        stop_action = ""
    stop_action = stop_action.strip()

    delay = raw.get("delay", None)
    if delay is not None:
        try:
            if isinstance(delay, bool):
                raise TypeError("bool 不是延迟秒数")
            delay = float(delay)
            if not math.isfinite(delay):
                raise ValueError("延迟必须是有限数字")
        except (TypeError, ValueError):
            warnings.append(f"delay={delay!r} 不是有效秒数，改为跟随全局延迟")
            delay = None
        else:
            if delay < 0:
                warnings.append(f"delay={delay} 为负，按 0 处理")
                delay = 0.0
            elif delay > MAX_DELAY_SECONDS:
                warnings.append(
                    f"delay={delay} 超过 {MAX_DELAY_SECONDS:g} 秒，已钳位")
                delay = MAX_DELAY_SECONDS

    # ---- 启动入口解析（按优先级）----
    start_kind = ""
    if has_on_autostart:
        start_kind = START_HOOK
    elif action and has_on_action:
        start_kind = START_ACTION
    elif script_type == "tool" and has_entry:
        start_kind = START_ENTRY
    if action and not has_on_action:
        warnings.append(f"声明了 action={action!r} 但脚本未实现 on_action，已忽略")

    # ---- 停止入口解析（按优先级）----
    stop_kind = ""
    if has_on_autostart_stop:
        stop_kind = STOP_HOOK
    elif stop_action and has_on_action:
        stop_kind = STOP_ACTION
    if stop_action and not has_on_action:
        warnings.append(f"声明了 stop_action={stop_action!r} 但脚本未实现 on_action，已忽略")

    error = ""
    if not start_kind:
        error = ("没有可用的启动入口（实现 on_autostart，或声明 action+on_action，"
                 "tool 型也可提供 run）")

    return {
        "enabled": enabled,
        "action": action,
        "stop_action": stop_action,
        "delay": delay,
        "start_kind": start_kind,
        "stop_kind": stop_kind,
        "has_menu": bool(has_on_autostart_menu),
        "has_action": bool(has_on_autostart_action),
        "error": error,
        "warnings": warnings,
    }
