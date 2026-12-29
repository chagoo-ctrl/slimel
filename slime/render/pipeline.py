"""大身体渲染管线编排（R1）：BODY_LAYERS 是绘制顺序的唯一真相源。

顺序严格沿用重构前 renderer.render_frame 的硬编码序列（DEV §10.2）：
  glow → background_refraction(有抓屏时) → body → refraction → glass_edge
       → specular → cursor_mirror → ripples → particles → face
随后由 compositor 做最近邻放大 blit，再由 overlay 叠加屏幕分辨率面板。
要增/删/换一个身体视觉层，只改本列表与对应层文件，不碰渲染器。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List

from .layer import RenderLayer
from .layers import (
    BackgroundRefractionLayer,
    BodyLayer,
    CursorMirrorLayer,
    FaceLayer,
    GlassEdgeLayer,
    GlowLayer,
    ParticlesLayer,
    RefractionLayer,
    RipplesLayer,
    SpecularLayer,
)

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter

    from slime_ball import SlimeBall

# 顺序唯一来源（实例无状态，模块级共享一份即可）
BODY_LAYERS: List[RenderLayer] = [
    GlowLayer(),
    BackgroundRefractionLayer(),
    BodyLayer(),
    RefractionLayer(),
    GlassEdgeLayer(),
    SpecularLayer(),
    CursorMirrorLayer(),
    RipplesLayer(),
    ParticlesLayer(),
    FaceLayer(),
]


def paint_body_layers(painter: "QPainter", ctx: "SlimeBall") -> None:
    """按 BODY_LAYERS 顺序在内部画布上逐层绘制（跳过 enabled=False 的层）。"""
    for layer in BODY_LAYERS:
        if layer.enabled(ctx):
            layer.paint(painter, ctx)
