"""LegacyFields：ctx 旧字段名 → 状态容器的兼容委托面（阶段 4 过渡层）。

状态容器化（阶段 4）把散在 SlimeBall 上的字段收编进 FrameCache / EyeState /
MembraneState / …，但外部主体模块仍按旧名 ``ctx.px``、``ctx._eye_bx`` 等访问。
本 mixin 以静态声明的 property 把旧名委托到对应容器，**外部模块零改动**；这些
property 必须逐名静态写出，以便 tools/ctx_contract 的架构护栏识别为「已声明」。

SlimeBall 以多继承混入本类（class SlimeBall(LegacyFields, QWidget)），容器实例
self.frames/self.eyes/self.membrane 由 SlimeBall 自己在 __init__ 创建。
待未来外部模块直连容器后，本类可整体删除。
"""

from __future__ import annotations


def _prop(container: str, attr: str):
    """生成一个「读/写 self.<container>.<attr>」的 property。"""
    return property(
        lambda self: getattr(getattr(self, container), attr),
        lambda self, value: setattr(getattr(self, container), attr, value),
    )


class LegacyFields:
    """旧 ctx 字段名兼容委托（按容器分组，名字=外部历史访问名）。"""

    # —— FrameCache（self.frames）——
    _body_path_cache = _prop("frames", "body_path")
    _edge_table_cache = _prop("frames", "edge_table")
    _xframe_edge = _prop("frames", "xframe_edge")
    _grad_dist_cache = _prop("frames", "grad_dist")
    _bg_pix = _prop("frames", "bg_pix")
    _bg_ox = _prop("frames", "bg_ox")
    _bg_oy = _prop("frames", "bg_oy")
    _cursor_pm = _prop("frames", "cursor_pm")
    _cursor_hs = _prop("frames", "cursor_hs")
    _cursor_mirror_cache = _prop("frames", "cursor_mirror")

    # —— EyeState（self.eyes）——
    _eye_bx = _prop("eyes", "bx")
    _eye_by = _prop("eyes", "by")
    _eye_rot = _prop("eyes", "rot")
    _eye_lx = _prop("eyes", "lx")
    _eye_ly = _prop("eyes", "ly")
    _eye_rx = _prop("eyes", "rx")
    _eye_ry = _prop("eyes", "ry")

    # —— MembraneState（self.membrane）——
    px = _prop("membrane", "px")
    py = _prop("membrane", "py")
    px_v = _prop("membrane", "px_v")
    py_v = _prop("membrane", "py_v")
    deform = _prop("membrane", "deform")
    deform_v = _prop("membrane", "deform_v")
    deform_angle = _prop("membrane", "deform_angle")
    wake_x = _prop("membrane", "wake_x")
    wake_y = _prop("membrane", "wake_y")
    wake_amt = _prop("membrane", "wake_amt")
    wake_angle = _prop("membrane", "wake_angle")
    prev_im = _prop("membrane", "prev_im")
    _first = _prop("membrane", "first")
    _prev_inside = _prop("membrane", "prev_inside")
    _inside = _prop("membrane", "inside")
    _tpx = _prop("membrane", "tpx")
    _tpy = _prop("membrane", "tpy")
    _tdeform = _prop("membrane", "tdeform")
    _tangle = _prop("membrane", "tangle")
    ripples = _prop("membrane", "ripples")

    # —— IntentFields（self.intent）——
    expression = _prop("intent", "expression")
    desired_vx = _prop("intent", "desired_vx")
    desired_vy = _prop("intent", "desired_vy")
    poly_sides = _prop("intent", "poly_sides")
    poly_morph = _prop("intent", "poly_morph")
    tentacles = _prop("intent", "tentacles")
    extra_shapes = _prop("intent", "extra_shapes")
    wander_shape = _prop("intent", "wander_shape")
    wander_dir_x = _prop("intent", "wander_dir_x")
    wander_dir_y = _prop("intent", "wander_dir_y")
    wander_waves = _prop("intent", "wander_waves")
    busy_wave_target = _prop("intent", "busy_wave_target")
    busy_wave_strength = _prop("intent", "busy_wave_strength")
    busy_wave_phase = _prop("intent", "busy_wave_phase")

    # —— KinematicState（self.kin）——
    state = _prop("kin", "state")
    _prev_state = _prop("kin", "prev_state")
    _menu_snapshot = _prop("kin", "menu_snapshot")
    press_time = _prop("kin", "press_time")
    dragging = _prop("kin", "dragging")
    drag_offset = _prop("kin", "drag_offset")
    stick_grace = _prop("kin", "stick_grace")
    engine_time = _prop("kin", "engine_time")
    bx = _prop("kin", "bx")
    by = _prop("kin", "by")
    bx_v = _prop("kin", "bx_v")
    by_v = _prop("kin", "by_v")
    ax = _prop("kin", "ax")
    ay = _prop("kin", "ay")
    ax_v = _prop("kin", "ax_v")
    ay_v = _prop("kin", "ay_v")
    fly_vx = _prop("kin", "fly_vx")
    fly_vy = _prop("kin", "fly_vy")
    fall_vy = _prop("kin", "fall_vy")
    fall_ground_y = _prop("kin", "fall_ground_y")
    fall_screen_width = _prop("kin", "fall_screen_width")
    stretch_amt = _prop("kin", "stretch_amt")
    stretch_dir = _prop("kin", "stretch_dir")
    squash = _prop("kin", "squash")
    squash_v = _prop("kin", "squash_v")
    stick_side = _prop("kin", "stick_side")
    stick_nx = _prop("kin", "stick_nx")
    stick_ny = _prop("kin", "stick_ny")
    mouse_vx = _prop("kin", "mouse_vx")
    mouse_vy = _prop("kin", "mouse_vy")
