"""大身体渲染合成器（R8，renderer 退为薄门面后的真身）。

职责只剩三件事：
1. 内部低分辨率画布（IW×IH）的 QPixmap/QPainter 生命周期；
2. 按 pipeline.BODY_LAYERS 跑一遍身体各层；
3. 最近邻（FastTransformation）放大 blit 到物理窗口，再叠加 overlay 面板。

具体「画什么」全部在 render/layers/ 与 pipeline.BODY_LAYERS，本模块不含任何
单层绘制逻辑。外部入口签名不变：SlimeRenderer(cfg).render_frame(ctx, painter)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from .pipeline import paint_body_layers
from .overlay import paint_active_overlay

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter as _QPainter
    from .config import SlimeConfig
    from slime_ball import SlimeBall


class SlimeRenderer:
    """整帧合成器：内部画布生命周期 + 跑管线 + 最近邻 blit + 面板叠加。"""

    def __init__(self, cfg: "SlimeConfig") -> None:
        # 保留 cfg 以维持原构造签名；各层统一从 ctx.cfg 读参数（同一对象）
        self.cfg = cfg

    def render_frame(self, ctx: "SlimeBall", screen_painter: "_QPainter") -> None:
        """在内部低分辨率画布上按 BODY_LAYERS 画完整一帧，放大 blit 到屏幕，
        最后叠加屏幕分辨率的活动面板。screen_painter 是主窗口已 begin 的
        QPainter（生命周期由主窗口 paintEvent 管理）；本方法只负责绘制内容。
        绘制顺序见 pipeline.BODY_LAYERS（DEV §10.2 唯一来源）。
        """
        pix = QPixmap(ctx.IW, ctx.IH)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, False)
        try:
            paint_body_layers(p, ctx)
        finally:
            p.end()
        # 最近邻放大到物理窗口（像素风），由外部 screen_painter blit
        scaled = pix.scaled(ctx.width(), ctx.height(),
                            Qt.IgnoreAspectRatio, Qt.FastTransformation)
        screen_painter.drawPixmap(0, 0, scaled)
        # 面板文字（屏幕分辨率，抗锯齿清晰可读）：活动面板自绘
        paint_active_overlay(screen_painter, ctx)
