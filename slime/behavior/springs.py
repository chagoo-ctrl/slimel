"""膜/瞳孔弹簧平滑（原主窗口 SlimeBall._smooth_springs，D3 迁入 behavior）。

在 compute_membrane（写目标量 _tpx/_tpy/_tdeform/_tangle）之后、finalize_eyes
之前调用：把当前量向目标量做弹簧积分，并对膜变形角度做最短弧插值。
纯函数式：只读写 ctx 字段，不持有状态。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..physics import spring, lerp_angle

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def smooth_membrane_springs(ctx: "SlimeBall") -> None:
    """推进瞳孔位移（px/py）与膜变形（deform/deform_angle）一组弹簧一帧。"""
    c = ctx.cfg
    ds = ctx.dt_scale
    ctx.px, ctx.px_v = spring(ctx.px, ctx.px_v, ctx._tpx, c.mem_k, c.mem_d, ds)
    ctx.py, ctx.py_v = spring(ctx.py, ctx.py_v, ctx._tpy, c.mem_k, c.mem_d, ds)
    ctx.deform, ctx.deform_v = spring(
        ctx.deform, ctx.deform_v, ctx._tdeform, c.deform_k, c.deform_d, ds)
    ctx.deform_angle = lerp_angle(ctx.deform_angle, ctx._tangle,
                                  c.deform_angle_lerp, ds)
