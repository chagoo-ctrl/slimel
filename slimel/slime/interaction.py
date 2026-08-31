"""膜交互：出入迟滞、凹陷/顶出、眼珠目标、wake 尾迹、涟漪、交互粒子。"""
import math
import random
from PySide6.QtCore import QPointF

from .physics import clamp
from .states import IDLE, DRAG, HANG, FLY, STICK, FALL, MENU
from .shapes import build_body_path


def _shape_normalized_dist(ctx, imx, imy):
    """鼠标位置相对于当前身体形状的归一化距离（<1 在内部）。
    圆形用欧氏距离/R；MENU 超椭圆用 |dx/a|^n+|dy/b|^n 度量，a/b/n 随 morph 插值。
    MENU 时中心必须用 menu.shape_center()（含屏幕避让偏移），与 shapes.build_combined_body_path 一致。"""
    if ctx.state == MENU and hasattr(ctx, 'menu') and ctx.menu is not None:
        morph = ctx.menu.open_amount
        if morph > 0.001:
            mcx, mcy = ctx.menu.shape_center(ctx)
            dx, dy = imx - mcx, imy - mcy
            hw, hh, _ = ctx.menu.target_size(ctx)
            n_exp = 2.0 + (ctx.cfg.menu_squircle_n - 2.0) * morph
            a = ctx.R + (hw - ctx.R) * morph
            b = ctx.R + (hh - ctx.R) * morph
            return (abs(dx / a) ** n_exp + abs(dy / b) ** n_exp) ** (1.0 / n_exp)
    dx, dy = imx - ctx.cx, imy - ctx.cy
    return math.hypot(dx, dy) / ctx.R


def compute_membrane(ctx):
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
            if ctx.state == MENU and hasattr(ctx, 'menu') and ctx.menu is not None:
                ex, ey = ctx.menu.eye_position(ctx)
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


def update_wake(ctx):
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


def update_ripples(ctx):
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


def check_membrane_crossing(ctx):
    """指针穿入/穿出膜时发射粒子和涟漪。"""
    if ctx.state in (IDLE, DRAG, MENU):
        if ctx._prev_inside is not None and ctx._inside != ctx._prev_inside:
            lm = ctx.mouse_local_pos()
            ix, iy = lm.x() / ctx.S, lm.y() / ctx.S
            ctx.particles.emit(ix, iy, ctx.cfg.crossing_particle_count,
                                 ctx.cfg.crossing_particle_speed)
            ctx.add_ripple(ix, iy)
        ctx._prev_inside = ctx._inside


def emit_interaction_particles(ctx):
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


def _eye_target_for_state(ctx, state, stick_side, body_cx, body_cy):
    """计算指定状态下的眼睛基准目标位置和旋转（不含菜单 morph 插值）。"""
    cfg = ctx.cfg
    S = ctx.S
    if state == STICK and stick_side:
        side_map = {
            'left': (1, 0, 90), 'right': (-1, 0, -90),
            'top': (0, 1, 180), 'bottom': (0, -1, 0),
            'tl': (1, 1, 135), 'tr': (-1, 1, -135),
            'br': (-1, -1, -45), 'bl': (1, -1, 45),
        }
        ox, oy, rot = side_map[stick_side]
        ol = math.hypot(ox, oy)
        return (body_cx + ox / ol * cfg.eye_stick_offset,
                body_cy + oy / ol * cfg.eye_stick_offset,
                float(rot))
    return body_cx, body_cy - cfg.eye_y_offset_screen / S, 0.0


def update_eye_base(ctx):
    """平滑眼睛基准位置和旋转（状态切换时不瞬移）。
    只负责基准位置/旋转的 lerp，不做限位——限位在 finalize_eyes 中逐眼处理。
    菜单关闭过程中，眼睛目标从菜单位置平滑插值到开菜单前的状态位置。"""
    cfg = ctx.cfg
    S = ctx.S
    if ctx.state == MENU and hasattr(ctx, 'menu') and ctx.menu is not None:
        # 菜单位置（自身已含 morph 插值）
        m_x, m_y = ctx.menu.eye_position(ctx)
        m_rot = 0.0
        if ctx.menu.closing:
            # 关闭中：向快照状态的眼睛位置过渡
            snap = getattr(ctx, '_menu_snapshot', {})
            saved_state = snap.get('state', IDLE)
            saved_side = snap.get('stick_side')
            t_x, t_y, t_rot = _eye_target_for_state(
                ctx, saved_state, saved_side, ctx.cx, ctx.cy)
            w = 1.0 - ctx.menu.open_amount  # 0=全开, 1=全关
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
    k = min(1.0, (cfg.menu_anim_speed if ctx.state == MENU else cfg.eye_pos_smooth) * ds)
    ctx._eye_bx += (tx - ctx._eye_bx) * k
    ctx._eye_by += (ty - ctx._eye_by) * k
    dr = trot - ctx._eye_rot
    while dr > 180: dr -= 360
    while dr < -180: dr += 360
    ctx._eye_rot += dr * min(1.0, cfg.eye_rot_smooth * ds)


def finalize_eyes(ctx):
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


def _clamp_point_in_path(cfg, path, cx, cy, px, py, margin):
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

