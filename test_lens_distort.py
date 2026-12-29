"""PERF-2 透镜扭曲缓冲复用回归测试。

验证 ``distort`` 改为「直接写新 QImage 缓冲、免每帧整图 .copy()」后：
- 返回的 QImage 自持数据，尺寸 / 格式正确；
- 球内像素被采样填充、球外保持透明（不再依赖 numpy 数组保活）。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])

import slime.vision.lens as lens


def test_distort_output_owned_and_masked(monkeypatch):
    # 圆形边缘表：绕 (10,10) 半径 5，角度单调，替代 build_body_path 的完整形状
    angs = np.linspace(-np.pi, np.pi, 64, endpoint=False)
    rads = np.full(angs.shape, 5.0)
    monkeypatch.setattr(lens, "_edge_table", lambda ctx, n=0: (angs, rads))

    ctx = SimpleNamespace(body_cx=10.0, body_cy=10.0, R=5.0)
    cfg = SimpleNamespace(refract_lens_strength=0.5)

    bg = QPixmap(20, 20)
    bg.fill(Qt.GlobalColor.white)
    out = lens.distort(bg, 0.0, 0.0, ctx, cfg)

    assert out.width() == 20 and out.height() == 20
    assert out.format() == QImage.Format.Format_ARGB32
    # 球内（中心）：白色不透明
    center = out.pixelColor(10, 10)
    assert (center.red(), center.green(), center.blue(), center.alpha()) == (255, 255, 255, 255)
    # 球外（角落，距中心 12.7 > 5）：保持透明
    corner = out.pixelColor(1, 1)
    assert corner.alpha() == 0
