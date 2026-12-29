"""动作线程守卫与受限 ctx 包装（AUD2-4 / AUD1-7）。

线程模型（与 SCRIPT_GUIDE「线程模型」章节一致）
--------------------------------------------
- ``on_action`` / ``on_autostart_action`` / 自启 hook/action 等脚本回调由
  :class:`ScriptManager` 的动作线程池执行；``on_message`` 在本地消息总线的
  HTTP 工作线程执行；这些后台线程**禁止直接触碰菜单 / 表单 / 任何 Qt UI**。
- 只有经动作线程池提交的 worker 线程会被 :func:`mark_action_worker` 标记；
  主线程与普通其它线程不受守卫影响（避免误伤测试与既有路径）。
- 主线程专属 UI 入口在入口处调 :func:`assert_main_thread`：在动作 worker 线程
  调用时抛出 :class:`ThreadAccessError`（明确提示改用 ``ctx.call_on_main``），
  而不是让跨线程碰 Qt 变成随机崩溃。
- ``request_table`` / ``request_input``（信号排队 + Event 阻塞的同步请求-应答）
  与 ``request_script_menu_refresh``（信号接缝）是 worker 线程允许的路径，
  不经守卫拦截。

本模块纯标准库，不依赖 Qt / 主窗口类型。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_MARK = "slimel_action_worker"
_local = threading.local()


class ThreadAccessError(RuntimeError):
    """脚本动作 worker 线程尝试调用主线程专属 UI 入口。"""


def mark_action_worker() -> None:
    """把当前线程标记为脚本动作 worker（仅动作线程池的任务入口调用）。"""
    setattr(_local, _MARK, True)


def clear_action_worker() -> None:
    """清除当前线程的动作 worker 标记（任务 finally 中调用）。"""
    setattr(_local, _MARK, False)


def is_action_worker() -> bool:
    """当前线程是否为脚本动作 worker。"""
    return bool(getattr(_local, _MARK, False))


def is_main_thread() -> bool:
    """当前是否为主线程（跑 QApplication 事件循环的线程）。"""
    return threading.current_thread() is threading.main_thread()


def assert_main_thread(api_name: str) -> None:
    """动作 worker 线程调用主线程专属入口时抛 :class:`ThreadAccessError`。

    主线程与普通其它线程直接放行。``api_name`` 用于在异常消息与日志中指明
    被越线调用的入口（如 ``ctx.set_busy`` / ``ctx.menu.goto_page``）。
    """
    if is_action_worker():
        msg = (
            f"线程守卫：{api_name} 属于主线程专属入口，当前处于脚本动作 worker 线程；"
            "请勿在后台线程直接触碰菜单 / 表单 / 任何 UI，需要主线程执行的逻辑请改用 "
            "ctx.call_on_main(fn) 投递到主线程"
        )
        logger.error(msg)
        raise ThreadAccessError(msg)


# 菜单对象上要求主线程执行的变更类方法（读路径与内部方法不经包装拦截）
_MENU_GUARDED_METHODS = frozenset(
    {
        "add_item",
        "add_submenu",
        "clear",
        "replace_root",
        "goto_page",
        "replace_page",
        "pop_page",
        "set_busy",
        "open",
        "close",
        "toggle",
        "hard_reset",
    }
)


class _GuardedMenu:
    """菜单对象代理：变更类方法在动作 worker 线程调用时先过线程守卫。"""

    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._real, name)
        if name in _MENU_GUARDED_METHODS and callable(attr):

            def _guarded(*args: Any, **kwargs: Any) -> Any:
                assert_main_thread(f"ctx.menu.{name}")
                return attr(*args, **kwargs)

            return _guarded
        return attr


class GuardedCtx:
    """传给脚本后台回调的 ctx 透明包装：仅对主线程专属 UI 入口加守卫。

    其余属性 / 方法原样转发；``menu`` 属性返回 :class:`_GuardedMenu` 代理，
    ``set_busy`` 走守卫。``request_table`` / ``request_input`` /
    ``request_script_menu_refresh`` 是 worker 允许的接缝，不拦截。
    """

    def __init__(self, real: Any) -> None:
        object.__setattr__(self, "_real", real)

    def __getattr__(self, name: str) -> Any:
        if name == "menu":
            return _GuardedMenu(getattr(self._real, "menu"))
        if name == "set_busy":

            def _guarded_set_busy(flag: Any) -> Any:
                assert_main_thread("ctx.set_busy")
                return self._real.set_busy(flag)

            return _guarded_set_busy
        return getattr(self._real, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._real, name, value)
