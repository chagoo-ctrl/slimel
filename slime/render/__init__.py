"""大身体渲染管线包（阶段 B）：层协议 + 显式顺序 + 合成器 + 面板叠加。

- layer.RenderLayer：单层协议（name/enabled/paint）；
- pipeline.BODY_LAYERS：绘制顺序唯一真相源；
- compositor.SlimeRenderer：薄合成器（外部入口不变）；
- overlay.paint_active_overlay：blit 后屏幕分辨率面板叠加；
- layers/：glow/body/glass/…/face 各层，方法体自旧 renderer 原样搬迁。
"""

from __future__ import annotations

from .compositor import SlimeRenderer
from .layers.face import (
    EXPR_HOLLOW,
    EXPR_NORMAL,
    EXPR_SQUEEZE,
    EYE_SQUEEZE_TILT_DEG,
    FaceLayer,
)
from .pipeline import BODY_LAYERS, paint_body_layers

__all__ = [
    "SlimeRenderer",
    "BODY_LAYERS",
    "paint_body_layers",
    "EXPR_NORMAL",
    "EXPR_SQUEEZE",
    "EXPR_HOLLOW",
    "EYE_SQUEEZE_TILT_DEG",
    "FaceLayer",
]
