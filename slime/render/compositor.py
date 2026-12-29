"""大身体渲染合成器（R8，renderer 退为薄门面后的真身）。

职责只剩三件事：
1. 内部低分辨率画布（IW×IH）与窗口物理尺寸放大结果的 QPixmap 生命周期；
2. 按 pipeline.BODY_LAYERS 跑一遍身体各层；
3. 最近邻（FastTransformation 等价）放大 blit 到物理窗口，再叠加 overlay 面板。

缓冲复用（AUD2-7）：``self._buf``（IW×IH 内部画布）与 ``self._scaled``（窗口
尺寸输出）在稳态下跨帧复用，仅当 ctx.IW/IH 或窗口宽高发生变化时才重建；每帧
只 ``fill(transparent)`` 重绘，不再每帧新建 QPixmap。QPixmap 必须在
QGuiApplication 之后构造，故两块缓冲都在 ``render_frame`` 内懒创建。

具体「画什么」全部在 render/layers/ 与 pipeline.BODY_LAYERS，本模块不含任何
单层绘制逻辑。外部入口签名不变：SlimeRenderer(cfg).render_frame(ctx, painter)。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from .overlay import paint_active_overlay
from .pipeline import paint_body_layers

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter as _QPainter

    from slime_ball import SlimeBall

    from ..config import SlimeConfig


class SlimeRenderer:
    """整帧合成器：内部画布生命周期 + 跑管线 + 最近邻 blit + 面板叠加。"""

    def __init__(self, cfg: "SlimeConfig") -> None:
        # 保留 cfg 以维持原构造签名；各层统一从 ctx.cfg 读参数（同一对象）
        self.cfg = cfg
        # 可复用缓冲：懒创建（QPixmap 在 QGuiApplication 前不可构造）
        self._buf: QPixmap | None = None
        self._scaled: QPixmap | None = None

    def _ensure_buf(self, iw: int, ih: int) -> QPixmap:
        """返回 IW×IH 内部画布；尺寸不符（含首次）才重建。"""
        buf = self._buf
        if buf is None or buf.width() != iw or buf.height() != ih:
            buf = QPixmap(iw, ih)
            self._buf = buf
        return buf

    def _ensure_scaled(self, w: int, h: int) -> QPixmap:
        """返回窗口物理尺寸输出缓冲；尺寸不符（含首次）才重建。"""
        scaled = self._scaled
        if scaled is None or scaled.width() != w or scaled.height() != h:
            scaled = QPixmap(w, h)
            self._scaled = scaled
        return scaled

    def render_frame(self, ctx: "SlimeBall", screen_painter: "_QPainter") -> None:
        """在内部低分辨率画布上按 BODY_LAYERS 画完整一帧，放大 blit 到屏幕，
        最后叠加屏幕分辨率的活动面板。screen_painter 是主窗口已 begin 的
        QPainter（生命周期由主窗口 paintEvent 管理）；本方法只负责绘制内容。
        绘制顺序见 pipeline.BODY_LAYERS（DEV §10.2 唯一来源）。
        """
        iw, ih = int(ctx.IW), int(ctx.IH)
        w, h = int(ctx.width()), int(ctx.height())

        buf = self._ensure_buf(iw, ih)
        buf.fill(Qt.GlobalColor.transparent)
        p = QPainter(buf)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        try:
            paint_body_layers(p, ctx)
        finally:
            p.end()

        # 最近邻放大到物理窗口（像素风）：复用输出缓冲，显式关闭平滑变换，
        # 与旧实现 pix.scaled(..., FastTransformation) 的最近邻语义一致
        scaled = self._ensure_scaled(w, h)
        scaled.fill(Qt.GlobalColor.transparent)
        sp = QPainter(scaled)
        sp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        sp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        try:
            sp.drawPixmap(0, 0, w, h, buf)
        finally:
            sp.end()
        screen_painter.drawPixmap(0, 0, scaled)
        # 面板文字（屏幕分辨率，抗锯齿清晰可读）：活动面板自绘
        paint_active_overlay(screen_painter, ctx)
