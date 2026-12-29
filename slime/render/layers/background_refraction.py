"""背景折射层（R3，自 SlimeRenderer.draw_background_refraction 原样搬迁）。

把透镜扭曲后的屏幕背景画在球内（clip body path）；扭曲已在 lens.distort
按实时轮廓完成，本层只贴图。仅在抓到屏幕帧（ctx._bg_pix 非空）时启用。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QPainter

from ...behavior.body.path import build_body_path

if TYPE_CHECKING:
    from slime_ball import SlimeBall


class BackgroundRefractionLayer:
    """真背景折射（有抓屏帧才画）。"""

    name = "background_refraction"

    def enabled(self, ctx: "SlimeBall") -> bool:
        return bool(getattr(ctx.cfg, "refract_enabled", True) and ctx._bg_pix is not None)

    def paint(self, p: QPainter, ctx: "SlimeBall") -> None:
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        p.drawImage(ctx._bg_ox, ctx._bg_oy, ctx._bg_pix)
        p.restore()
