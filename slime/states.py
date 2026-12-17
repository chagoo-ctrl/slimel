"""状态机：状态常量 + 每个状态一个 update 函数 + 分发表。
新增状态步骤：
1. 在下方加常量；
2. 写 update_xxx(ctx, gpos)；
3. 注册到 STATE_UPDATERS。
ctx 为 SlimeBall（鸭子类型），gpos 为全局鼠标 QPoint。

帧率缩放：所有 updater 通过 ctx.dt_scale（实际帧间隔/REF_DT）缩放物理
积分，使手感在 60fps 以外的帧率下保持一致（DEV.md §5.3）。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint

from .physics import spring
from .containers.menu_snapshot import capture as _capture_menu_snapshot

if TYPE_CHECKING:
    from slime_ball import SlimeBall

# ---------- 状态常量 ----------
IDLE = 'idle'
DRAG = 'drag'
HANG = 'hang'
FLY = 'fly'
STICK = 'stick'
# RELEASE 为预留状态：松手后尖端弹簧收回的过渡动画。当前 HANG 松手直接
# 进入 FLY/FALL（两者各自包含尖端收回逻辑），故无入口。保留常量、updater、
# 配置项（2012-2014）供未来启用；编号永不复用（DEV.md §7.3）。
RELEASE = 'release'
FALL = 'fall'
MENU = 'menu'



def reset_kinematics(ctx: "SlimeBall") -> None:
    """统一物理复位（阶段 2.2，收敛 P-5）：质心/尖端收回球心、清零全部速度/
    飞行下坠/挤压拉伸/膜形变；不碰 state（状态迁移归状态机）。demo 每帧调用以
    保持物理静止，从而只写意图字段、不再逐字段越界改物理。"""
    ctx.bx = ctx.by = ctx.cx
    ctx.bx_v = ctx.by_v = 0.0
    ctx.ax = ctx.ay = ctx.cx
    ctx.ax_v = ctx.ay_v = 0.0
    ctx.fly_vx = ctx.fly_vy = 0.0
    ctx.fall_vy = 0.0
    ctx.squash = ctx.squash_v = 0.0
    ctx.stretch_amt = 0.0
    ctx.wake_amt = ctx.deform = ctx._tdeform = 0.0


# ---------- 用户意图 → 状态迁移统一入口（阶段 2.3，收敛 P-7）----------
# 鼠标事件只表达「用户想做什么」并调用下列入口，不再直接 self.state=...；
# 每个入口同时完成该迁移伴随的物理量设置。
def begin_drag(ctx: "SlimeBall", gp: QPoint) -> None:
    """左键抓起（当前在 IDLE/STICK/FLY/RELEASE/FALL）：进入 DRAG。"""
    was_stick = ctx.state == STICK
    ctx.state = DRAG
    ctx.drag_offset = gp - ctx.frameGeometry().topLeft()
    ctx.squash = 0.0
    ctx.squash_v = 0.0
    ctx.ax, ctx.ay = ctx.cx, ctx.cy
    ctx.stretch_amt = 0.0
    ctx.stick_grace = was_stick


def open_menu(ctx: "SlimeBall") -> None:
    """右键打开菜单：存运动快照后进 MENU（拖动/悬挂态不调用）。"""
    ctx._prev_state = ctx.state
    ctx._menu_snapshot = _capture_menu_snapshot(ctx)
    ctx.state = MENU
    ctx.menu.open()


def release_hang(ctx: "SlimeBall", speed: float, bx_screen: float, by_screen: float) -> None:
    """悬挂态松手：高速甩出 FLY，低速下坠 FALL（窗口平移到质心、尖端收回）。"""
    ctx.move(int(bx_screen - ctx.cx * ctx.S),
             int(by_screen - ctx.cy * ctx.S))
    ctx.ax = 2 * ctx.cx - ctx.bx
    ctx.ay = 2 * ctx.cy - ctx.by
    ctx.ax_v = ctx.ay_v = 0.0
    ctx.bx = float(ctx.cx)
    ctx.by = float(ctx.cy)
    ctx.bx_v = ctx.by_v = 0.0
    if speed > ctx.cfg.fly_threshold:
        ctx.state = FLY
        ctx.fly_vx = ctx.mouse_vx * ctx.cfg.fly_speed_mul
        ctx.fly_vy = ctx.mouse_vy * ctx.cfg.fly_speed_mul
    else:
        ctx.state = FALL
        ctx.fall_vy = 0.0
        ctx.squash = 0.0
        ctx.stick_nx = 0.0
        ctx.stick_ny = 1.0
        ctx.fall_screen_width = ctx.screen_geo.width()
        ctx.fall_ground_y = by_screen + ctx.cfg.fall_drop_dist * ctx.R * ctx.S


def release_drag(ctx: "SlimeBall") -> None:
    """拖动中松手（未达长按）：回到 IDLE。"""
    ctx.state = IDLE


def update_state(ctx: "SlimeBall", gpos: QPoint) -> None:
    """状态机主入口：先处理 DRAG 的跨状态转换，再分发给当前状态。"""
    _check_drag_transitions(ctx, gpos)
    updater = STATE_UPDATERS.get(ctx.state, _update_idle)
    updater(ctx, gpos)


# ---------- DRAG 转换 ----------
def _check_drag_transitions(ctx: "SlimeBall", gpos: QPoint) -> None:
    if ctx.state == DRAG and ctx.dragging:
        if ctx.engine_time - ctx.press_time >= ctx.cfg.hang_ms:
            # 长按 → 悬挂
            ctx.state = HANG
            ctx.bx, ctx.by = float(ctx.cx), float(ctx.cy)
            ctx.bx_v = ctx.by_v = 0.0
        elif not ctx.stick_grace:
            # 拖动时球心碰到屏幕圆角矩形边界就自动粘滞
            cx_s = ctx.x() + ctx.cx * ctx.S
            cy_s = ctx.y() + ctx.cy * ctx.S
            hit = ctx.boundary.constrain(cx_s, cy_s)
            if hit:
                ctx.stick_at(hit.x, hit.y, hit.nx, hit.ny, hit.side)
                ctx.dragging = False
    # 撕下保护：球心离所有边缘足够远后才重新允许吸附
    if ctx.state == DRAG and ctx.stick_grace:
        cx_s = ctx.x() + ctx.cx * ctx.S
        cy_s = ctx.y() + ctx.cy * ctx.S
        gw = ctx.screen_geo.width()
        gh = ctx.screen_geo.height()  # 屏幕底边
        if min(cx_s, gw - cx_s, cy_s, gh - cy_s) > ctx.cfg.stick_grace_dist:
            ctx.stick_grace = False


# ---------- 各状态 ----------
def _update_idle(ctx: "SlimeBall", gpos: QPoint) -> None:
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy


def _update_drag(ctx: "SlimeBall", gpos: QPoint) -> None:
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy


def _update_hang(ctx: "SlimeBall", gpos: QPoint) -> None:
    # 窗口中心跟随指针，尖端锚定在窗口中心(=指针)
    ctx.ax, ctx.ay = ctx.cx, ctx.cy
    ctx.move(gpos.x() - int(ctx.cx * ctx.S),
             gpos.y() - int(ctx.cy * ctx.S))
    # 水滴质心：水平软弹簧(甩得起来) + 垂直弹簧+重力下垂
    # dt_scale>1 时子步积分，防止卡顿帧半隐式欧拉发散（系数按 ds=1 调参）
    ds_full = ctx.dt_scale
    n = max(1, math.ceil(ds_full))
    ds = ds_full / n
    ix = ctx.mouse_vx / ctx.S
    iy = ctx.mouse_vy / ctx.S
    for _ in range(n):
        ctx.bx_v += ((ctx.cx - ctx.bx) * ctx.cfg.hang_kx
                     - ctx.bx_v * ctx.cfg.hang_dx - ix * ctx.cfg.hang_impulse) * ds
        ctx.by_v += ((ctx.cy - ctx.by) * ctx.cfg.hang_ky
                     - ctx.by_v * ctx.cfg.hang_dy + ctx.cfg.gravity
                     - iy * ctx.cfg.hang_impulse) * ds
        ctx.bx += ctx.bx_v * ds
        ctx.by += ctx.by_v * ds
    # 弹簧最长长度限制：钳制水滴质心(bx/by)到锚点(cx/cy=鼠标)的距离
    # 不超过 hang_max_length * R。大范围快速甩动时质心惯性可能偏离过远，
    # 导致水滴形状被拉得过长。钳制后超出方向的速度分量由下一帧弹簧自然消化。
    max_len = ctx.cfg.hang_max_length * ctx.R
    dx = ctx.bx - ctx.cx
    dy = ctx.by - ctx.cy
    dist = math.hypot(dx, dy)
    if dist > max_len and dist > 1e-6:
        scale = max_len / dist
        ctx.bx = ctx.cx + dx * scale
        ctx.by = ctx.cy + dy * scale
    ctx.body_cx, ctx.body_cy = ctx.bx, ctx.by


def _update_release(ctx: "SlimeBall", gpos: QPoint) -> None:
    # 松手后尖端弹簧收回圆心，窗口不动，圆身留在质心原位
    ds = ctx.dt_scale
    ctx.ax, ctx.ax_v = spring(
        ctx.ax, ctx.ax_v, ctx.cx, ctx.cfg.release_k, ctx.cfg.release_d, ds)
    ctx.ay, ctx.ay_v = spring(
        ctx.ay, ctx.ay_v, ctx.cy, ctx.cfg.release_k, ctx.cfg.release_d, ds)
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy
    if math.hypot(ctx.ax - ctx.cx, ctx.ay - ctx.cy) < ctx.cfg.release_done:
        ctx.ax, ctx.ay = ctx.cx, ctx.cy
        ctx.state = IDLE


def _update_fly(ctx: "SlimeBall", gpos: QPoint) -> None:
    ds = ctx.dt_scale
    # 指数阻尼按 dt_scale 缩放：damping^dt_scale 在 dt_scale=1 时不变
    damp = ctx.cfg.fly_damping ** ds
    ctx.fly_vx *= damp
    ctx.fly_vy *= damp
    ctx.move(int(ctx.x() + ctx.fly_vx * ds), int(ctx.y() + ctx.fly_vy * ds))
    spd = math.hypot(ctx.fly_vx, ctx.fly_vy)
    target_stretch = min(spd / ctx.cfg.fly_stretch_div, ctx.cfg.fly_stretch_max)
    ctx.stretch_amt += (target_stretch - ctx.stretch_amt) * min(
        1.0, ctx.cfg.fly_stretch_lerp * ds)
    if spd > 0.5:
        ctx.stretch_dir = math.atan2(ctx.fly_vy, ctx.fly_vx)
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy
    # 撞边检测：球心碰到圆角矩形边界 → 粘滞（含四角圆角）
    cx_s = ctx.x() + ctx.cx * ctx.S
    cy_s = ctx.y() + ctx.cy * ctx.S
    hit = ctx.boundary.constrain(cx_s, cy_s)
    if hit:
        ctx.stick_at(hit.x, hit.y, hit.nx, hit.ny, hit.side)
    elif spd < ctx.cfg.fly_stop_spd and not getattr(ctx, 'wander_active', False):
        # 漫游模式下低速不停 IDLE，由 WanderController 重新加速
        ctx.state = IDLE
        ctx.stretch_amt = 0.0


def _update_fall(ctx: "SlimeBall", gpos: QPoint) -> None:
    """松手后下坠：重力下落 + 尖端收回 + 撞底压扁回弹。"""
    ds = ctx.dt_scale
    # 尖端用近临界阻尼弹簧收回圆心（不超调、不翻转，避免白边震荡）
    ctx.ax, ctx.ax_v = spring(
        ctx.ax, ctx.ax_v, ctx.cx, ctx.cfg.fall_tip_k, ctx.cfg.fall_tip_d, ds)
    ctx.ay, ctx.ay_v = spring(
        ctx.ay, ctx.ay_v, ctx.cy, ctx.cfg.fall_tip_k, ctx.cfg.fall_tip_d, ds)
    # 安全钳位：尖端冲过圆心则直接吸附，杜绝方向翻转
    if (ctx.ax - ctx.cx) ** 2 + (ctx.ay - ctx.cy) ** 2 < 1.0:
        ctx.ax, ctx.ay = ctx.cx, ctx.cy
        ctx.ax_v = ctx.ay_v = 0.0
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy
    # 压扁回弹到 0（钳位 >=0，不允许过冲到竖直拉长）
    ctx.squash, ctx.squash_v = spring(
        ctx.squash, ctx.squash_v, 0.0,
        ctx.cfg.fall_squash_k, ctx.cfg.fall_squash_d, ds)
    if ctx.squash < 0.0:
        ctx.squash = 0.0
        ctx.squash_v = 0.0
    # 重力下坠（屏幕像素/帧²，按 dt_scale 缩放到任意帧率）
    ctx.fall_vy += ctx.cfg.fall_gravity * ds
    # 水平安全钳位：FALL 不设水平速度，但松手时窗口可能靠边，
    # 钳住球心 x 到屏幕内，避免下坠过程中窗口水平越界（虚拟地面不查左右墙）。
    # 使用进入 FALL 时缓存的屏幕宽度，防跨屏时 gw 突变。
    cx_s = ctx.x() + ctx.cx * ctx.S
    gw = getattr(ctx, 'fall_screen_width', 0) or ctx.screen_geo.width()
    if cx_s < 0:
        ctx.move(int(-ctx.cx * ctx.S), ctx.y())
    elif cx_s > gw:
        ctx.move(int(gw - ctx.cx * ctx.S), ctx.y())
    ctx.move(ctx.x(), int(ctx.y() + ctx.fall_vy * ds))
    # 撞底检测：球心碰到虚拟地面
    cy_s = ctx.y() + ctx.cy * ctx.S
    gh = ctx.fall_ground_y  # 虚拟地面（松手质心下方 fall_drop_dist*R）
    if cy_s >= gh:
        ctx.move(ctx.x(), int(gh - ctx.cy * ctx.S))
        impact_v = abs(ctx.fall_vy)
        if impact_v > ctx.cfg.fall_stop_speed:
            # 反弹：速度反向 + 衰减，触发压扁（压扁量用撞底前速度，否则偏小 fall_bounce 倍）
            ctx.fall_vy = -ctx.fall_vy * ctx.cfg.fall_bounce
            ctx.squash = min(1.0, impact_v / ctx.cfg.fall_squash_vref)
            ctx.squash_v = 0.0
            ctx.particles.emit(ctx.cx, ctx.cy + ctx.R,
                               ctx.cfg.fall_particle_count,
                               ctx.cfg.fall_particle_speed,
                               spread=2.4, base_angle=0.0)
        else:
            # 速度够小，落地停止
            ctx.fall_vy = 0.0
            ctx.squash = 0.0
            ctx.state = IDLE


def _update_menu(ctx: "SlimeBall", gpos: QPoint) -> None:
    """菜单/表单打开时：本体变形为圆角矩形，身体静止。
    关闭过程中压扁/拉长向快照值平滑回归，避免切回 STICK 时突然弹压。"""
    panel = ctx.active_panel()
    ctx.body_cx, ctx.body_cy = panel.shape_center(ctx)
    ctx.ax, ctx.ay = ctx.cx, ctx.cy
    ctx.ax_v = ctx.ay_v = 0.0
    snap = getattr(ctx, '_menu_snapshot', {})
    ds = ctx.dt_scale
    if panel.closing and snap:
        # 关闭中：压扁/拉长向开菜单前的值平滑过渡
        target_squash = snap.get('squash', 0.0)
        target_stretch = snap.get('stretch_amt', 0.0)
        k = min(1.0, ctx.cfg.ui.layout.open_anim_speed * ds)
        ctx.squash += (target_squash - ctx.squash) * k
        ctx.stretch_amt += (target_stretch - ctx.stretch_amt) * k
    else:
        ctx.squash = 0.0
        ctx.stretch_amt = 0.0
    if panel is not None:
        panel.update(ctx, ctx.dt)


def _update_stick(ctx: "SlimeBall", gpos: QPoint) -> None:
    # 压扁冲击回弹到轻微残留（粘墙感）
    ds = ctx.dt_scale
    ctx.squash, ctx.squash_v = spring(
        ctx.squash, ctx.squash_v,
        ctx.cfg.stick_squash_target, ctx.cfg.stick_k, ctx.cfg.stick_d, ds)
    ctx.body_cx, ctx.body_cy = ctx.cx, ctx.cy


STATE_UPDATERS = {
    IDLE: _update_idle,
    DRAG: _update_drag,
    HANG: _update_hang,
    FLY: _update_fly,
    STICK: _update_stick,
    RELEASE: _update_release,  # 已封存（v0.1.19 阶段5.2 决策）：updater 保留但无任何入口
    FALL: _update_fall,
    MENU: _update_menu,
}
