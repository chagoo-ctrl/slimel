"""粒子层（R5，适配 ctx.particles.draw 的薄包装）。

粒子系统本身在 Layer0 的 particles.py（自带状态与更新），本层只负责在管线
固定位置调用其绘制，保持与原 render_frame 中 ``ctx.particles.draw(p)`` 等价。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QPainter

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class ParticlesLayer:
    """把粒子系统绘制挂进 BODY_LAYERS 固定槽位。"""

    name = "particles"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return True

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        ctx.particles.draw(p)
