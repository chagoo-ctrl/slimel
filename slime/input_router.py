"""输入路由（Layer2）：把鼠标三兄弟事件的「判定 + 状态迁移」从组合根 slime_ball 收编。

Qt 事件壳（mousePressEvent / mouseMoveEvent / mouseReleaseEvent）仍留主窗口，只做
三件事：取 globalPosition → 调本模块路由 → 执行必须落在 QWidget 的副作用
（e.ignore / QWidget.move / add_ripple / particles.emit）。

边界（见「继续黑盒化整合计划」阶段二）：
- 不碰 QtWidgets、不长期持有 ctx；运动状态（dragging/press_time/drag_offset/
  mouse_vx/vy/bx/by）一律经 ctx 读写，不持副本、不另建状态。
- MouseVelocityTracker 只持「上一帧鼠标位置」这组采样量，算出的速度仍按原
  _update_mouse_velocity 逐行写回 ctx.mouse_vx/vy。
- 状态迁移统一走 states 入口（begin_drag/open_menu/release_hang/release_drag），
  本模块不重写状态语义；behavior.on_user_interact 的调用顺序保持原样。
- 命中判定的异常限流计数（_hit_body_error_count/_hit_body_last_log）仍挂 ctx
  （实例级、非运动状态，留主窗口初始化），本模块经 ctx 读写，不做模块级全局。
- keyPressEvent/wheelEvent/eventFilter 已委托 FormController、_update_screen_geo
  属多屏几何切换，均不在本模块。
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Optional, Tuple

from PySide6.QtCore import QPointF, Qt

from .behavior.body.path import build_body_path
from .physics import REF_DT
from .states import DRAG, FALL, FLY, HANG, IDLE, MENU, RELEASE, STICK, begin_drag, open_menu, release_drag, release_hang

if TYPE_CHECKING:
    from PySide6.QtCore import QEvent, QPoint

    from slime_ball import SlimeBall

_logger = logging.getLogger(__name__)


class PressAction(str, Enum):
    """一次鼠标按下的路由结果（主窗口薄壳据此补 Qt 副作用）。"""

    FORM_PRESS = "form_press"  # 表单打开时左键：交 FormController.press
    FORM_CANCEL = "form_cancel"  # 表单打开时右键命中：FormController.cancel
    MENU_CLICK = "menu_click"  # 菜单激活时左键命中：menu.handle_click
    MENU_CLOSE = "menu_close"  # 菜单激活时右键命中、非忙碌：menu.close
    INSTALL_CANCEL = "install_cancel"  # 菜单激活时右键命中、安装忙碌：取消安装
    GRAB = "grab"  # 非菜单态左键命中身体：抓起（主窗口补涟漪/粒子）
    OPEN_MENU = "open_menu"  # 非菜单态右键命中身体、且非拖动/悬挂：开菜单
    IGNORE = "ignore"  # 点在透明区：主窗口 e.ignore() 穿透给下层
    NONE = "none"  # 不消费（其它按键 / 拖动悬挂中的右键），保持默认


@dataclass
class PressResult:
    """route_press 的结果。grab_local 仅 GRAB 时给出身体命中的内部坐标。"""

    action: PressAction
    grab_local: Optional[Tuple[float, float]] = None


def hit_body(ctx: "SlimeBall", gpos: "QPoint") -> bool:
    """全局点击位置是否落在当前身体轮廓内（MENU 时为超椭圆菜单形状）。
    1300×1300 透明窗口远大于球，身体外的透明区域必须放行事件，否则会挡住下层窗口。
    注意：build_body_path 用内部坐标（IW×IH），窗口像素坐标需除以 S。
    轮廓构造异常时放行事件（返回 False）并限流记录日志，避免整个窗口吞掉鼠标
    事件挡住下层窗口——异常应被暴露而非掩盖，但高频异常不应刷屏。"""
    lm = ctx.mapFromGlobal(gpos)
    try:
        # 命中检测在帧间发生，显式禁用缓存，避免读到上一帧残留路径
        return build_body_path(ctx, use_cache=False).contains(QPointF(lm.x() / ctx.S, lm.y() / ctx.S))
    except Exception as ex:
        ctx._hit_body_error_count += 1
        now = time.time()
        # 限流：每 5 秒最多输出一次，附带累计计数
        if now - ctx._hit_body_last_log > 5.0:
            _logger.warning(
                "_hit_body build_body_path raised %s (累计 %d 次): %s",
                type(ex).__name__,
                ctx._hit_body_error_count,
                ex,
                exc_info=True,
            )
            ctx._hit_body_last_log = now
        return False


class MouseVelocityTracker:
    """指数平滑鼠标速度，归一化到 60fps 等效像素/帧。

    原始 dvx 是实际帧间隔内的屏幕位移，高刷屏上每帧位移约为 60fps 的一半，
    直接平滑会导致 HANG 冲量/FLY 阈值随帧率变化。除以 dt 得像素/秒后乘
    REF_DT，得到「60fps 等效像素/帧」，使 fly_threshold 等阈值帧率无关。

    只持上一帧全局位置这组采样量；速度写回 ctx.mouse_vx/vy（写路径与原
    slime_ball._update_mouse_velocity 逐行对齐）。
    """

    def __init__(self, prev_gpos: "QPoint") -> None:
        self.prev_gpos = prev_gpos

    def update(self, ctx: "SlimeBall", gpos: "QPoint") -> None:
        dvx = gpos.x() - self.prev_gpos.x()
        dvy = gpos.y() - self.prev_gpos.y()
        self.prev_gpos = gpos
        # 归一化到基准帧率（dt 很小时避免除零）
        f = REF_DT / max(ctx.dt, 0.001)
        dvx *= f  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        dvy *= f  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        s = ctx.cfg.mouse_vel_smooth
        ctx.mouse_vx = ctx.mouse_vx * (1 - s) + dvx * s
        ctx.mouse_vy = ctx.mouse_vy * (1 - s) + dvy * s


def route_press(ctx: "SlimeBall", button: "QEvent", gpos: "QPoint") -> PressResult:
    """路由一次鼠标按下（原 mousePressEvent 的判定与状态迁移，逐分支对齐）。

    表单/菜单/状态迁移等非 QWidget 副作用在此经 ctx 完成；命中身体左键抓起时的
    涟漪与粒子发射属渲染副作用，交还主窗口（通过 grab_local 给出内部坐标）。
    """
    if button == Qt.MouseButton.LeftButton:
        # 球内表单打开时：左键交给表单（编辑格/确认/取消），不触发拖动
        if ctx.form_controller.req is not None:
            ctx.form_controller.press(gpos)
            return PressResult(PressAction.FORM_PRESS)
        # 菜单打开时，左键在菜单形状内交给菜单处理；形状外穿透
        if ctx.state == MENU and ctx.menu.is_active():
            if hit_body(ctx, gpos):
                ctx.menu.handle_click(ctx, gpos)
                return PressResult(PressAction.MENU_CLICK)
            return PressResult(PressAction.IGNORE)
        # 非菜单态：只有点在身体上才响应，透明区域放行给下层窗口
        if not hit_body(ctx, gpos):
            return PressResult(PressAction.IGNORE)
        # 用户交互时停止演示和漫游（互斥仲裁收进 BehaviorHost）
        ctx.behavior.on_user_interact(ctx)
        ctx.dragging = True
        ctx.press_time = ctx.engine_time
        if ctx.state in (IDLE, STICK, FLY, RELEASE, FALL):
            begin_drag(ctx, gpos)  # 用户意图：抓起（统一迁移入口，P-7）
        lm = ctx.mapFromGlobal(gpos)
        return PressResult(PressAction.GRAB, (lm.x() / ctx.S, lm.y() / ctx.S))

    if button == Qt.MouseButton.RightButton:
        # 球内表单打开时：右键=取消表单（等价点「✗取消」）
        if ctx.form_controller.req is not None:
            if hit_body(ctx, gpos):
                ctx.form_controller.cancel()
                return PressResult(PressAction.FORM_CANCEL)
            return PressResult(PressAction.IGNORE)
        if ctx.menu.is_active():
            # 菜单打开时右键：在形状内关闭，形状外穿透
            if hit_body(ctx, gpos):
                if ctx.menu.busy:
                    # 安装中：右键=取消安装（不关闭菜单，结束后进入结果页）
                    ctx.script_host.cancel_install(ctx)
                    return PressResult(PressAction.INSTALL_CANCEL)
                ctx.menu.close()
                return PressResult(PressAction.MENU_CLOSE)
            return PressResult(PressAction.IGNORE)
        if ctx.state not in (DRAG, HANG):
            # 右键也必须点在身体上才弹菜单；拖动/悬挂中不弹菜单
            if not hit_body(ctx, gpos):
                return PressResult(PressAction.IGNORE)
            open_menu(ctx)  # 用户意图：打开菜单（统一迁移入口，P-7）
            return PressResult(PressAction.OPEN_MENU)
        # 拖动/悬挂中的右键：原实现不动作（不 ignore，事件保持默认接受）
        return PressResult(PressAction.NONE)

    # 其它按键：原实现不处理
    return PressResult(PressAction.NONE)


def route_move(ctx: "SlimeBall", gpos: "QPoint") -> "Optional[QPoint]":
    """路由鼠标移动：仅短按拖动阶段直接移窗，返回目标窗口左上角；否则 None。
    长按悬挂时的中心跟随在状态机里，不在这里。"""
    if ctx.dragging and ctx.state == DRAG:
        return gpos - ctx.drag_offset
    return None


def route_release(ctx: "SlimeBall", button: "QEvent") -> bool:
    """路由鼠标松手：仅左键消费。HANG 按速度高速甩出/低速落下，DRAG 回 IDLE。
    返回是否处理（非左键返回 False，且不改动 dragging，与原实现一致）。"""
    if button != Qt.MouseButton.LeftButton:
        return False
    ctx.dragging = False
    if ctx.state == HANG:
        # 用户意图：松手（高速甩/低速落由 release_hang 判定，统一迁移入口）
        speed = math.hypot(ctx.mouse_vx, ctx.mouse_vy)
        bx_screen = ctx.x() + ctx.bx * ctx.S
        by_screen = ctx.y() + ctx.by * ctx.S
        release_hang(ctx, speed, bx_screen, by_screen)
    elif ctx.state == DRAG:
        release_drag(ctx)  # 用户意图：未达长按松手，回 IDLE
    return True
