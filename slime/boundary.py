"""屏幕圆角矩形边界约束（纯几何）。
四条直边完全贴合屏幕边缘（球心在 x=0/y=0 等，球一半嵌入屏外）；
四角为半径 R 的四分之一圆弧，圆角圆心在 (R,R) 等位置，与直边切线连续，
角落处球心沿圆弧滑动，粘滞时沿对角线压扁。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Tuple

if TYPE_CHECKING:
    from PySide6.QtCore import QRect

# 粘墙方向 → 眼睛偏移方向（单位向量）与旋转角（度）
# 与 side 字符串同源，新增角落方向只需在此处加一项（P1-4）
_EYE_OFFSET_MAP = {
    "left": (1, 0, 90),
    "right": (-1, 0, -90),
    "top": (0, 1, 180),
    "bottom": (0, -1, 0),
    "tl": (1, 1, 135),
    "tr": (-1, 1, -135),
    "br": (-1, -1, -45),
    "bl": (1, -1, 45),
}


def eye_offset_for_side(side: str, offset_dist: float) -> Tuple[float, float, float]:
    """根据粘墙方向字符串返回眼睛基准偏移 (dx, dy, rotation_deg)。
    offset_dist 为眼睛距身体中心的偏移量（内部像素）。
    方向指向墙内（与法线相反），使眼睛看向墙的方向。"""
    ox, oy, rot = _EYE_OFFSET_MAP.get(side, (0, -1, 0))
    ol = math.hypot(ox, oy)
    if ol < 1e-9:
        return 0.0, 0.0, float(rot)
    return ox / ol * offset_dist, oy / ol * offset_dist, float(rot)


@dataclass
class Hit:
    """约束结果：球心应在的位置 (x,y)、指向屏幕外的单位法线、边标识。"""

    x: float
    y: float
    nx: float
    ny: float
    side: str  # left/right/top/bottom/tl/tr/bl/br


class ScreenBoundary:
    def __init__(self, geometry: "QRect", radius_screen: float) -> None:
        self.g = geometry
        self.R = float(radius_screen)

    def update_geometry(self, geometry: "QRect") -> None:
        self.g = geometry

    def constrain(self, cx: float, cy: float) -> Optional[Hit]:
        """把球心屏幕坐标 (cx,cy) 约束到圆角矩形边界上。
        返回 Hit；若球心在内部（未越界）返回 None。
        """
        g = self.g
        gw = float(g.width())
        gh = float(g.height())
        R = self.R
        diag = -0.70710678  # -1/sqrt(2)
        # 左上角：圆角圆心 (R,R)，半径 R
        if cx <= R and cy <= R:
            return self._corner(cx - R, cy - R, R, R, R, "tl", diag, diag)
        # 右上角：圆角圆心 (gw-R, R)
        if cx >= gw - R and cy <= R:
            return self._corner(cx - (gw - R), cy - R, gw - R, R, R, "tr", -diag, diag)
        # 左下角：圆角圆心 (R, gh-R)
        if cx <= R and cy >= gh - R:
            return self._corner(cx - R, cy - (gh - R), R, gh - R, R, "bl", diag, -diag)
        # 右下角：圆角圆心 (gw-R, gh-R)
        if cx >= gw - R and cy >= gh - R:
            return self._corner(cx - (gw - R), cy - (gh - R), gw - R, gh - R, R, "br", -diag, -diag)
        # 直边：贴合屏幕边缘
        if cx <= 0.0:
            return Hit(0.0, cy, -1.0, 0.0, "left")
        if cx >= gw:
            return Hit(gw, cy, 1.0, 0.0, "right")
        if cy <= 0.0:
            return Hit(cx, 0.0, 0.0, -1.0, "top")
        if cy >= gh:
            return Hit(cx, gh, 0.0, 1.0, "bottom")
        return None

    @staticmethod
    def _corner(
        dx: float, dy: float, ax: float, ay: float, R: float, side: str, nx0: float, ny0: float
    ) -> Optional[Hit]:
        """把相对圆角圆心的位移 (dx,dy) 约束到半径 R 的四分之一圆弧上。"""
        d = math.hypot(dx, dy)
        if d < R:
            return None  # 在圆角内部，合法
        if d < 0.001:
            return Hit(ax + nx0 * R, ay + ny0 * R, nx0, ny0, side)
        return Hit(ax + dx / d * R, ay + dy / d * R, dx / d, dy / d, side)
