"""AUD2-7 合成器缓冲复用回归测试。

验证 ``SlimeRenderer`` 的两块可复用缓冲（内部画布 ``_buf`` 与窗口尺寸输出
``_scaled``）：
- 稳态连续两帧复用同一对象，不重建；
- IW/IH 或窗口宽高变化时按新尺寸重建，另一块缓冲保持复用；
- 新缓存算法与旧「每帧新建 QPixmap + scaled(FastTransformation)」算法逐像素一致
  （覆盖身体层与菜单叠加两种情况）；
- 稳态下第二帧不再构造 QPixmap（首帧 2 块、次帧 0 块）。
"""

from __future__ import annotations

import hashlib
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

from slime.render.compositor import SlimeRenderer
from slime.render.overlay import paint_active_overlay
from slime.render.pipeline import paint_body_layers
from slime_ball import SlimeBall


# ---------- 真实窗口（身体层 / 叠加层像素比对用） ----------

_BALL = SlimeBall()
_BALL.show()
_BALL.timer.stop()
_APP.processEvents()
for _ in range(5):
    _BALL.grab()
    _APP.processEvents()


def _new_image(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(0)
    return img


def _render_old(ctx: SlimeBall) -> QImage:
    """旧实现：每帧新建内部画布 + scaled(FastTransformation) 放大结果。"""
    img = _new_image(ctx.width(), ctx.height())
    pix = QPixmap(ctx.IW, ctx.IH)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    paint_body_layers(p, ctx)
    p.end()
    scaled = pix.scaled(
        ctx.width(),
        ctx.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    sp = QPainter(img)
    sp.drawPixmap(0, 0, scaled)
    paint_active_overlay(sp, ctx)
    sp.end()
    return img


def _render_new(ctx: SlimeBall) -> QImage:
    """新实现：复用缓冲的 SlimeRenderer.render_frame。"""
    img = _new_image(ctx.width(), ctx.height())
    renderer = SlimeRenderer(ctx.cfg)
    sp = QPainter(img)
    renderer.render_frame(ctx, sp)
    sp.end()
    return img


def _image_hash(img: QImage) -> str:
    return hashlib.sha256(img.constBits().tobytes()).hexdigest()


# ---------- 轻量假 ctx（隔离缓冲生命周期，不跑真实图层） ----------


class _FakeCtx:
    def __init__(self, iw: int, ih: int, w: int, h: int) -> None:
        self.IW = iw
        self.IH = ih
        self._w = w
        self._h = h

    def width(self) -> int:
        return self._w

    def height(self) -> int:
        return self._h


def _render_frame(renderer: SlimeRenderer, ctx: _FakeCtx) -> None:
    img = _new_image(ctx.width(), ctx.height())
    sp = QPainter(img)
    renderer.render_frame(ctx, sp)
    sp.end()


def test_buffers_reused_across_frames() -> None:
    """稳态连续两帧：_buf / _scaled 身份不变，无尺寸重建。"""
    _BALL.state = "IDLE"
    _BALL.grab()
    _APP.processEvents()

    renderer = _BALL.renderer
    buf1, scaled1 = renderer._buf, renderer._scaled
    assert buf1 is not None and scaled1 is not None
    assert (buf1.width(), buf1.height()) == (_BALL.IW, _BALL.IH)
    assert (scaled1.width(), scaled1.height()) == (_BALL.width(), _BALL.height())

    _BALL.grab()
    _APP.processEvents()
    assert renderer._buf is buf1
    assert renderer._scaled is scaled1


def test_buffers_rebuilt_on_geometry_change(monkeypatch) -> None:
    """IW/IH 与窗口宽高分别变化时按需重建；未变的一块保持复用。"""
    import slime.render.compositor as comp

    monkeypatch.setattr(comp, "paint_body_layers", lambda p, ctx: None)
    monkeypatch.setattr(comp, "paint_active_overlay", lambda p, ctx: None)

    renderer = comp.SlimeRenderer(None)
    ctx1 = _FakeCtx(650, 650, 1300, 1300)
    _render_frame(renderer, ctx1)
    buf1, scaled1 = renderer._buf, renderer._scaled
    assert (buf1.width(), buf1.height()) == (650, 650)
    assert (scaled1.width(), scaled1.height()) == (1300, 1300)

    # 同尺寸第二帧：两块都复用
    _render_frame(renderer, ctx1)
    assert renderer._buf is buf1 and renderer._scaled is scaled1

    # 仅内部画布尺寸变化：buf 重建，scaled 复用
    ctx2 = _FakeCtx(325, 325, 1300, 1300)
    _render_frame(renderer, ctx2)
    assert renderer._buf is not buf1
    assert (renderer._buf.width(), renderer._buf.height()) == (325, 325)
    assert renderer._scaled is scaled1

    # 仅窗口尺寸变化：scaled 重建，buf 复用
    ctx3 = _FakeCtx(325, 325, 650, 650)
    _render_frame(renderer, ctx3)
    assert renderer._buf is not None
    assert (renderer._buf.width(), renderer._buf.height()) == (325, 325)
    assert renderer._scaled is not scaled1
    assert (renderer._scaled.width(), renderer._scaled.height()) == (650, 650)


def test_pixels_match_old_algorithm_body() -> None:
    """IDLE 身体层：新旧算法逐像素（哈希）完全一致。"""
    _BALL.state = "IDLE"
    _BALL.grab()
    _APP.processEvents()
    assert _image_hash(_render_old(_BALL)) == _image_hash(_render_new(_BALL))


def test_pixels_match_old_algorithm_overlay() -> None:
    """MENU 叠加层：新旧算法逐像素（哈希）完全一致。"""
    _BALL.state = "MENU"
    _BALL.menu.open_amount = 1.0
    _BALL.menu.closing = False
    _BALL.menu._closing = False
    _BALL.grab()
    _APP.processEvents()
    # 确保本帧确实走到菜单叠加层，而非空 overlay
    assert _BALL.menu.overlay_active(_BALL)
    assert _image_hash(_render_old(_BALL)) == _image_hash(_render_new(_BALL))
    _BALL.state = "IDLE"


def test_steady_state_no_qpixmap_construction(monkeypatch) -> None:
    """首帧构造 2 块缓冲；稳态第二帧新增 QPixmap 构造为 0。"""
    import slime.render.compositor as comp

    constructed = 0

    class CountedPixmap(QPixmap):
        def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
            nonlocal constructed
            constructed += 1
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(comp, "QPixmap", CountedPixmap)
    monkeypatch.setattr(comp, "paint_body_layers", lambda p, ctx: None)
    monkeypatch.setattr(comp, "paint_active_overlay", lambda p, ctx: None)

    renderer = comp.SlimeRenderer(None)
    ctx = _FakeCtx(650, 650, 1300, 1300)

    _render_frame(renderer, ctx)
    first = constructed
    _render_frame(renderer, ctx)
    second = constructed - first

    assert first == 2, f"首帧应构造 2 块缓冲，实际 {first}"
    assert second == 0, f"稳态次帧不应新建 QPixmap，实际 {second}"
