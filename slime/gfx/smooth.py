"""点列 → 平滑闭合路径（Layer0，只依赖 QtGui）。

F2 从 ``slime/physics.py`` 迁入：smooth_path 本质是 QPainterPath 几何而非
数值物理，归到 gfx 更合适。阶段六（0.1.28）起 physics 不再 re-export，
消费者统一 ``from slime.gfx.smooth import smooth_path``（shapes.boolean、
behavior.body.path）。
"""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtGui import QPainterPath


def smooth_path(pts: List[Tuple[float, float]]) -> QPainterPath:
    """过点列做二次贝塞尔平滑闭合路径（中点控制点）。"""
    path = QPainterPath()
    n = len(pts)
    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        m1 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        m2 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        if i == 0:
            path.moveTo(m1[0], m1[1])
        path.quadTo(p1[0], p1[1], m2[0], m2[1])
    path.closeSubpath()
    return path
