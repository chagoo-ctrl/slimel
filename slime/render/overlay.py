"""blit 之后的屏幕分辨率面板叠加（R7 迁出；C7 面板宿主化）。

内部画布最近邻放大 blit 到屏幕后，菜单/表单这类需要清晰可读文字的面板按
屏幕分辨率叠加。本模块是**叠加层宿主**：不再写死 ``if form else menu`` 的类型
分支，而是按登记优先级逐个询问参与者 :meth:`overlay_active`，第一个激活者用
:meth:`overlay_paint` 自绘后结束（协议见 ``panels.panel_protocol.OverlayParticipant``）。
未来史莱姆会话面板只需实现该协议并在 :func:`_participants` 登记，宿主无需改动。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Tuple

from PySide6.QtGui import QPainter

from ..states import MENU

if TYPE_CHECKING:
    from slime_ball import SlimeBall

    from ..panels.panel_protocol import OverlayParticipant


def _participants(ctx: "SlimeBall") -> Tuple["OverlayParticipant", ...]:
    """叠加层参与者，按优先级排序：表单激活时菜单本体被压到 0，故表单在前。"""
    return (ctx.form_controller, ctx.menu)


def paint_active_overlay(screen_painter: QPainter, ctx: "SlimeBall") -> None:
    """MENU 态下让第一个激活的叠加参与者自绘（屏幕分辨率）。"""
    if ctx.state != MENU:
        return
    for participant in _participants(ctx):
        if participant.overlay_active(ctx):
            participant.overlay_paint(screen_painter, ctx)
            return
