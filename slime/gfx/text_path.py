"""文字 → QPainterPath（Layer0，只依赖 QtCore/QtGui）。

F3 合并两份历史实现：``menu._centered_text_path``（只居中）与
``form_view._text_path``（支持左对齐内缩）。统一为：
- :func:`aligned_text_path`：按对齐标志构造文字路径；
- :func:`centered_text_path`：水平+垂直居中的便捷封装。

关键不变量（v0.1.16 起）：用 ``QFontMetrics.tightBoundingRect`` 相对基线
原点返回的字形包围盒反推基线，使文字几何中心与 ``rect.center()`` 完全重合
（等价于旧 ``drawText(AlignCenter)``，不产生位移）。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainterPath

# 左对齐时相对矩形左边的内缩（屏幕像素），沿用 form_view 的历史值 3.0
DEFAULT_LEFT_INSET = 3.0


def aligned_text_path(
    text: str,
    font: QFont,
    metrics: QFontMetrics,
    rect: QRectF,
    align: int = Qt.AlignmentFlag.AlignCenter,
    left_inset: float = DEFAULT_LEFT_INSET,
) -> QPainterPath:
    """在 ``rect`` 内构造文字路径。

    - 垂直方向始终居中（tightBoundingRect 反推基线）；
    - 水平方向：``align`` 含 ``Qt.AlignmentFlag.AlignLeft`` 时从 ``rect.left()+left_inset``
      起笔，否则水平居中。
    """
    br = metrics.tightBoundingRect(text)
    if align & Qt.AlignmentFlag.AlignLeft:
        x = rect.left() + left_inset
    else:
        x = rect.center().x() - (br.left() + br.right()) / 2
    y = rect.center().y() - (br.top() + br.bottom()) / 2
    path = QPainterPath()
    path.addText(x, y, font, text)
    return path


def centered_text_path(text: str, font: QFont, metrics: QFontMetrics, rect: QRectF) -> QPainterPath:
    """在 ``rect`` 内水平垂直居中的文字路径（菜单用）。"""
    return aligned_text_path(text, font, metrics, rect, Qt.AlignmentFlag.AlignCenter)
