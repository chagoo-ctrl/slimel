"""膜交互：出入迟滞、凹陷/顶出、wake 尾迹、涟漪、交互粒子。
眼睛逻辑已拆到 eye.py（P1-4）。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Tuple
import math
import random

from ..physics import clamp
from ..states import IDLE, DRAG, HANG, FLY, STICK, FALL, MENU

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def _shape_normalized_dist(ctx: "SlimeBall", imx: float, imy: float) -> float:
    """鼠标位置相对于当前身体形状的归一化距离（<1 在内部）。
    圆形用欧氏距离/R；MENU 超椭圆用 |dx/a|^n+|dy/b|^n 度量，a/b/n 随 morph 插值。
    MENU 时中心必须用 menu.shape_center()（含屏幕避让偏移），与 shapes.build_combined_body_path 一致。"""
    if ctx.state == MENU and hasattr(ctx, 'active_panel'):
        panel = ctx.active_panel()
        morph = panel.open_amount
        if morph > 0.001:
            mcx, mcy = panel.shape_center(ctx)
            dx, dy = imx - mcx, imy - mcy
            hw, hh, _ = panel.display_size(ctx)
            n_exp = 2.0 + (ctx.cfg.ui.theme.panel_squircle_n - 2.0) * morph
            a = ctx.R + (hw - ctx.R) * morph
            b = ctx.R + (hh - ctx.R) * morph
            return (abs(dx / a) ** n_exp + abs(dy / b) ** n_exp) ** (1.0 / n_exp)
    dx, dy = imx - ctx.cx, imy - ctx.cy
    return math.hypot(dx, dy) / ctx.R


def compute_membrane(ctx: "SlimeBall") -> None:
    """计算膜变形目标和瞳孔目标。

    输出字段（写入 ctx）：
        _tdeform  膜变形目标量（正=凸起，负=凹陷）
        _tangle   膜变形目标方向（弧度）
        _tpx/_tpy 瞳孔目标位移（内部坐标）
        _inside   指针当前是否在膜内（布尔）
        _prev_inside 上一帧膜内状态（迟滞用，非膜交互态重置为 None）

    状态分支：
        IDLE/DRAG/MENU — 有膜交互：指针在膜内凸起、膜外凹陷、瞳孔跟踪指针
        HANG — 无膜交互：瞳孔随鼠标速度晃动
        FLY  — 无膜交互：瞳孔顺飞行方向偏移
        FALL — 无膜交互：瞳孔朝下
        STICK — 无膜交互：瞳孔全方向跟随鼠标
        其他 — 无膜交互：瞳孔归零

    膜出入迟滞：入膜判定 nd<enter_ratio(0.9)，出膜 nd>exit_ratio(1.1)，
    用 _prev_inside 做迟滞，避免指针在边缘抖动时频繁触发穿膜粒子。
    """
    cfg = ctx.cfg
    if ctx.state in (IDLE, DRAG, MENU):
        lm = ctx.mouse_local_pos()
        imx, imy = lm.x() / ctx.S, lm.y() / ctx.S
        dx, dy = imx - ctx.cx, imy - ctx.cy
        dist = math.hypot(dx, dy)
        if dist > 0.5:
            ctx._tangle = math.atan2(dy, dx)
            # 瞳孔跟踪：MENU 从眼睛基准位置跟踪，其余从圆心
            if ctx.state == MENU and hasattr(ctx, 'active_panel'):
                ex, ey = ctx.active_panel().eye_position(ctx)
                pdx, pdy = imx - ex, imy - ey
                pdist = math.hypot(pdx, pdy)
                if pdist > 0.5:
                    off = min(pdist / ctx.pupil_dist, 1.0)
                    ctx._tpx = pdx / pdist * ctx.pupil_max * off
                    ctx._tpy = pdy / pdist * ctx.pupil_max * off
                else:
                    ctx._tpx = ctx._tpy = 0.0
            else:
                off = min(dist / ctx.pupil_dist, 1.0)
                ctx._tpx = math.cos(ctx._tangle) * ctx.pupil_max * off
                ctx._tpy = math.sin(ctx._tangle) * ctx.pupil_max * off
            # 薄膜出入判定（归一化距离，超椭圆/圆形通用）
            nd = _shape_normalized_dist(ctx, imx, imy)
            if ctx._prev_inside is None:
                inside = nd < cfg.enter_ratio
            elif ctx._prev_inside:
                inside = nd < cfg.exit_ratio
            else:
                inside = nd < cfg.enter_ratio
            ctx._inside = inside
            if inside:
                push = min(nd ** cfg.bump_exponent, cfg.bump_cap)
                ctx._tdeform = push * ctx.max_bump
            elif nd >= 1.0:
                press = max(0.0, 1.0 - (nd - 1.0) / (ctx.press_range / ctx.R))
                ctx._tdeform = -press * ctx.max_dent
            else:
                ctx._tdeform = 0.0
        else:
            ctx._tpx = ctx._tpy = 0.0
            ctx._tdeform = 0.0
            ctx._tangle = ctx.deform_angle
            ctx._inside = False
    else:
        ctx._tdeform = 0.0
        ctx._inside = False
        # 非膜交互态不更新 _prev_inside，回到 IDLE/DRAG/MENU 时按首次进入处理，
        # 避免状态切换后用陈旧的 _prev_inside 误发穿膜粒子/涟漪
        ctx._prev_inside = None
        if ctx.state == HANG:
            # 眼珠随鼠标速度晃动
            vf = cfg.hang_pupil_vel_factor
            ctx._tpx = clamp(ctx.mouse_vx / ctx.S * vf, -cfg.pupil_hang_max, cfg.pupil_hang_max)
            ctx._tpy = clamp(ctx.mouse_vy / ctx.S * vf, -cfg.pupil_hang_max, cfg.pupil_hang_max)
            ctx._tangle = ctx.deform_angle
        elif ctx.state == FLY:
            ctx._tpx = math.cos(ctx.stretch_dir) * cfg.fly_pupil_offset
            ctx._tpy = math.sin(ctx.stretch_dir) * cfg.fly_pupil_offset
            ctx._tangle = ctx.stretch_dir
        elif ctx.state == FALL:
            # 下坠时眼珠朝下
            ctx._tpx = 0.0
            ctx._tpy = cfg.fall_pupil_offset
            ctx._tangle = math.pi / 2
        elif ctx.state == STICK:
            # 眼珠全方向跟随鼠标
            lm = ctx.mouse_local_pos()
            dx = lm.x() / ctx.S - ctx.cx
            dy = lm.y() / ctx.S - ctx.cy
            dist = math.hypot(dx, dy)
            if dist > 0.5:
                ctx._tangle = math.atan2(dy, dx)
                off = min(dist / ctx.pupil_dist, 1.0)
                ctx._tpx = math.cos(ctx._tangle) * ctx.pupil_max * off
                ctx._tpy = math.sin(ctx._tangle) * ctx.pupil_max * off
            else:
                ctx._tpx = ctx._tpy = 0.0
        else:
            ctx._tpx = ctx._tpy = 0.0
            ctx._tangle = ctx.deform_angle


def update_wake(ctx: "SlimeBall") -> None:
    """鼠标在球内划过时的水面尾迹。"""
    cfg = ctx.cfg
    ds = ctx.dt_scale
    if ctx.state not in (IDLE, DRAG, MENU):
        # 指数衰减按 dt_scale 缩放
        ctx.wake_amt *= cfg.wake_decay ** ds
        return
    lm = ctx.mouse_local_pos()
    imx, imy = lm.x() / ctx.S, lm.y() / ctx.S
    if ctx._first:
        ctx.prev_im = type(ctx.prev_im)(imx, imy)
        ctx._first = False
    mvx = imx - ctx.prev_im.x()
    mvy = imy - ctx.prev_im.y()
    ctx.prev_im = type(ctx.prev_im)(imx, imy)
    ws = min(1.0, cfg.wake_pos_smooth * ds)
    ctx.wake_x = ctx.wake_x * (1.0 - ws) + mvx * ws
    ctx.wake_y = ctx.wake_y * (1.0 - ws) + mvy * ws
    wspd = math.hypot(ctx.wake_x, ctx.wake_y)
    ctx.wake_amt += (min(wspd * ctx.cfg.wake_factor, ctx.wake_cap)
                     - ctx.wake_amt) * min(1.0, ctx.cfg.wake_smooth * ds)
    if wspd > cfg.wake_speed_threshold:
        ctx.wake_angle = math.atan2(ctx.wake_y, ctx.wake_x)


def update_ripples(ctx: "SlimeBall") -> None:
    cfg = ctx.cfg
    ds = ctx.dt_scale
    grow = ctx.cfg.ripple_grow_screen / ctx.S * ds
    decay = ctx.cfg.ripple_alpha_decay * ds
    alive = []
    for r in ctx.ripples:
        r[2] += grow
        r[3] -= decay
        if r[3] > 0:
            alive.append(r)
    ctx.ripples = alive


def check_membrane_crossing(ctx: "SlimeBall") -> None:
    """指针穿入/穿出膜时发射粒子和涟漪。"""
    if ctx.state in (IDLE, DRAG, MENU):
        if ctx._prev_inside is not None and ctx._inside != ctx._prev_inside:
            lm = ctx.mouse_local_pos()
            ix, iy = lm.x() / ctx.S, lm.y() / ctx.S
            ctx.particles.emit(ix, iy, ctx.cfg.crossing_particle_count,
                                 ctx.cfg.crossing_particle_speed)
            ctx.add_ripple(ix, iy)
        ctx._prev_inside = ctx._inside


def emit_interaction_particles(ctx: "SlimeBall") -> None:
    """各状态下的环境粒子：膜尖溅出、拖动水花、悬挂滴水、飞行拖尾。"""
    cfg = ctx.cfg
    if ctx.state in (IDLE, DRAG, MENU):
        if ctx.deform > cfg.bump_particle_threshold and random.random() < cfg.bump_particle_prob:
            tip_r = ctx.R + ctx.deform * cfg.bump_tip_radius_mul
            tx = ctx.cx + math.cos(ctx.deform_angle) * tip_r
            ty = ctx.cy + math.sin(ctx.deform_angle) * tip_r
            ctx.particles.emit(tx, ty, cfg.bump_particle_count,
                               cfg.bump_particle_speed, spread=1.2,
                               base_angle=ctx.deform_angle)
        if ctx.state == DRAG and random.random() < cfg.drag_particle_prob:
            lm = ctx.mouse_local_pos()
            ctx.particles.emit(lm.x() / ctx.S, lm.y() / ctx.S, 1, 0.9)
    elif ctx.state == HANG:
        # 尖端偶尔滴水
        if random.random() < cfg.hang_drip_prob:
            ctx.particles.emit(ctx.bx + random.uniform(-1, 1), ctx.by + ctx.R,
                               1, cfg.hang_drip_speed, spread=0.6,
                               base_angle=math.pi / 2)
    elif ctx.state == FALL:
        # 下落时偶尔带出水滴
        if ctx.fall_vy > cfg.fall_drip_threshold and random.random() < cfg.fall_drip_prob:
            ctx.particles.emit(ctx.cx + random.uniform(-ctx.R * 0.6, ctx.R * 0.6),
                               ctx.cy + ctx.R * 0.8, 1, 0.5,
                               spread=0.8, base_angle=math.pi / 2)
    elif ctx.state == FLY:
        # 尾部拖尾
        if random.random() < cfg.fly_trail_prob:
            ba = ctx.stretch_dir + math.pi
            tx = ctx.cx + math.cos(ba) * ctx.R * 0.7
            ty = ctx.cy + math.sin(ba) * ctx.R * 0.7
            ctx.particles.emit(tx, ty, 1, cfg.fly_trail_speed,
                               spread=0.9, base_angle=ba)


