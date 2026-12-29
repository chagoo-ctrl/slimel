"""PERF-3 光标倒影缩放缓存回归测试。

验证 ``_scaled_cursor`` 按 (源 pm 身份, 目标尺寸, blur) 复用缩放结果：
- 未命中时计算并返回新缓存；
- 命中（同 pm 身份 + 同 key）时复用同一 QPixmap，不重算；
- blur / pm 身份变化时缓存失效并重算。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])

from PySide6.QtGui import QPixmap

from slime.render.layers.cursor_mirror import _scaled_cursor


def _make_pm(w: int = 20, h: int = 12) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill()
    return pm


def test_miss_computes():
    pm = _make_pm()
    draw, cache = _scaled_cursor(pm, 10.0, 6.0, 0.0, None)
    assert draw.width() == 10 and draw.height() == 6
    assert cache is not None and cache[0] is pm
    assert cache[1] == (10, 6, 0.0)
    assert cache[2] is draw


def test_hit_reuses():
    pm = _make_pm()
    draw1, cache1 = _scaled_cursor(pm, 10.0, 6.0, 0.0, None)
    draw2, cache2 = _scaled_cursor(pm, 10.0, 6.0, 0.0, cache1)
    assert draw2 is draw1  # 命中复用同一 QPixmap
    assert cache2 is cache1


def test_miss_on_blur_change():
    pm = _make_pm()
    draw1, cache1 = _scaled_cursor(pm, 10.0, 6.0, 0.0, None)
    draw2, cache2 = _scaled_cursor(pm, 10.0, 6.0, 0.5, cache1)
    assert draw2 is not draw1
    assert cache2[1] == (10, 6, 0.5)


def test_miss_on_pm_identity_change():
    pm1 = _make_pm()
    pm2 = _make_pm()  # 同尺寸但不同实例（身份不同）
    draw1, cache1 = _scaled_cursor(pm1, 10.0, 6.0, 0.0, None)
    draw2, cache2 = _scaled_cursor(pm2, 10.0, 6.0, 0.0, cache1)
    assert draw2 is not draw1
    assert cache2[0] is pm2
