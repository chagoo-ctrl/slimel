"""眼睛系统：基准位置平滑、最终位置钳制、状态目标计算。
从 interaction.py 拆出（P1-4），与膜交互/wake/涟漪/粒子解耦。
眼睛位置依赖 build_body_path（帧缓存），在 _smooth_springs 之后、渲染之前调用。
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Optional, Tuple
from PySide6.QtCore import QPointF
from ..states import IDLE, STICK, MENU
from .body.path import build_body_path
from ..boundary import eye_offset_for_side

if TYPE_CHECKING:
    from PySide6.QtGui import QPainterPath
    from slime_ball import SlimeBall
    from ..config import SlimeConfig


def _eye_target_for_state(ctx: "SlimeBall", state: str, stick_side: Optional[str],
                          body_cx: float, body_cy: float) -> Tuple[float, float, float]:
    """计算指定状态下的眼睛基准目标位置和旋转（不含菜单 morph 插值）。
    STICK 时使用 boundary.eye_offset_for_side，与边界方向定义同源（P1-4）。"""
    cfg = ctx.cfg
    S = ctx.S
    if state == STICK and stick_side:
        ox, oy, rot = eye_offset_for_side(stick_side, cfg.eye_stick_offset)
        return body_cx + ox, body_cy + oy, float(rot)
    return body_cx, body_cy - cfg.eye_y_offset_screen / S, 0.0


def update_eye_base(ctx: "SlimeBall") -> None:
    """平滑眼睛基准位置和旋转（状态切换时不瞬移）。
    只负责基准位置/旋转的 lerp，不做限位——限位在 finalize_eyes 中逐眼处理。
    菜单关闭过程中，眼睛目标从菜单位置平滑插值到开菜单前的状态位置。"""
    cfg = ctx.cfg
    S = ctx.S
    if ctx.state == MENU and hasattr(ctx, 'active_panel'):
        panel = ctx.active_panel()
        # 面板位置（自身已含 morph 插值；菜单或表单共用）
        m_x, m_y = panel.eye_position(ctx)
        m_rot = 0.0
        if panel.closing:
            # 关闭中：向快照状态的眼睛位置过渡
            snap = getattr(ctx, '_menu_snapshot', {})
            saved_state = snap.get('state', IDLE)
            saved_side = snap.get('stick_side')
            t_x, t_y, t_rot = _eye_target_for_state(
                ctx, saved_state, saved_side, ctx.cx, ctx.cy)
            w = 1.0 - panel.open_amount  # 0=全开, 1=全关
            tx = m_x + (t_x - m_x) * w
            ty = m_y + (t_y - m_y) * w
            # 旋转角度沿最短方向插值
            dr_t = t_rot - m_rot
            while dr_t > 180: dr_t -= 360
            while dr_t < -180: dr_t += 360
            trot = m_rot + dr_t * w
        else:
            tx, ty, trot = m_x, m_y, m_rot
    else:
        tx, ty, trot = _eye_target_for_state(
            ctx, ctx.state, ctx.stick_side, ctx.body_cx, ctx.body_cy)
    ds = ctx.dt_scale
    k = min(1.0, (cfg.ui.layout.open_anim_speed if ctx.state == MENU else cfg.eye_pos_smooth) * ds)
    ctx._eye_bx += (tx - ctx._eye_bx) * k
    ctx._eye_by += (ty - ctx._eye_by) * k
    dr = trot - ctx._eye_rot
    while dr > 180: dr -= 360
    while dr < -180: dr += 360
    ctx._eye_rot += dr * min(1.0, cfg.eye_rot_smooth * ds)


def finalize_eyes(ctx: "SlimeBall") -> None:
    """计算左右眼最终位置（基准+旋转+瞳孔偏移），逐眼独立钳制在 body path 内。
    在所有弹簧平滑（px/py）完成后调用，结果存入 _eye_lx/_ly/_rx/_ry 供绘制。"""
    cfg = ctx.cfg
    S = ctx.S
    eye_dx = cfg.eye_dx_screen / S
    eye_r = cfg.eye_r_screen / S
    eye_r_y = eye_r + cfg.eye_r_y_extra_screen / S
    margin = max(eye_r, eye_r_y)  # 眼睛中心距边缘至少半个长轴，保证整只椭圆在体内
    # 旋转后的左右偏移
    rot_rad = math.radians(ctx._eye_rot)
    cr, sr = math.cos(rot_rad), math.sin(rot_rad)
    pi = cfg.eye_pupil_influence
    lx = ctx._eye_bx + (-eye_dx * cr) + ctx.px * pi
    ly = ctx._eye_by + (-eye_dx * sr) + ctx.py * pi
    rx = ctx._eye_bx + ( eye_dx * cr) + ctx.px * pi
    ry = ctx._eye_by + ( eye_dx * sr) + ctx.py * pi
    path = build_body_path(ctx)
    ctx._eye_lx, ctx._eye_ly = _clamp_point_in_path(
        cfg, path, ctx.body_cx, ctx.body_cy, lx, ly, margin)
    ctx._eye_rx, ctx._eye_ry = _clamp_point_in_path(
        cfg, path, ctx.body_cx, ctx.body_cy, rx, ry, margin)


def _clamp_point_in_path(cfg: "SlimeConfig", path: "QPainterPath", cx: float, cy: float,
                        px: float, py: float, margin: float) -> Tuple[float, float]:
    """如果点在 path 外或距边缘不足 margin，沿中心→点方向缩回到安全位置。"""
    if path.contains(QPointF(px, py)):
        # 已在内部，检查距边缘是否足够（沿径向往外探 margin）
        dx, dy = px - cx, py - cy
        d = math.hypot(dx, dy)
        if d < 0.5:
            return px, py
        nx, ny = dx / d, dy / d
        if path.contains(QPointF(px + nx * margin, py + ny * margin)):
            return px, py
        # 边缘太近，沿径向缩回
        tx, ty = px, py
        for _ in range(cfg.eye_clamp_iterations_inside):
            tx -= nx * 0.5
            ty -= ny * 0.5
            if path.contains(QPointF(tx + nx * margin, ty + ny * margin)):
                return tx, ty
        return tx, ty
    # 在外部：二分查找中心→点射线上的边界，再缩回 margin
    dx, dy = px - cx, py - cy
    d = math.hypot(dx, dy)
    if d < 0.5:
        return cx, cy
    nx, ny = dx / d, dy / d
    lo, hi = 0.0, d
    for _ in range(cfg.eye_clamp_iterations_outside):
        mid = (lo + hi) * 0.5
        if path.contains(QPointF(cx + nx * mid, cy + ny * mid)):
            lo = mid
        else:
            hi = mid
    t = max(0.0, (lo - margin) / d)
    return cx + dx * t, cy + dy * t
