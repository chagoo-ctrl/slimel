"""屏幕圆角矩形边界约束（纯几何）。

四条直边完全贴合屏幕边缘（球心在 x=0/y=0 等，球一半嵌入屏外）；
四角为半径 R 的四分之一圆弧，圆角圆心在 (R,R) 等位置，与直边切线连续，
角落处球心沿圆弧滑动，粘滞时沿对角线压扁。
"""
import math
from dataclasses import dataclass


@dataclass
class Hit:
    """约束结果：球心应在的位置 (x,y)、指向屏幕外的单位法线、边标识。"""
    x: float
    y: float
    nx: float
    ny: float
    side: str  # left/right/top/bottom/tl/tr/bl/br


class ScreenBoundary:
    def __init__(self, geometry, radius_screen):
        self.g = geometry
        self.R = float(radius_screen)

    def update_geometry(self, geometry):
        self.g = geometry

    def constrain(self, cx, cy):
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
            return self._corner(cx - R, cy - R, R, R, R, 'tl', diag, diag)
        # 右上角：圆角圆心 (gw-R, R)
        if cx >= gw - R and cy <= R:
            return self._corner(cx - (gw - R), cy - R, gw - R, R, R, 'tr', -diag, diag)
        # 左下角：圆角圆心 (R, gh-R)
        if cx <= R and cy >= gh - R:
            return self._corner(cx - R, cy - (gh - R), R, gh - R, R, 'bl', diag, -diag)
        # 右下角：圆角圆心 (gw-R, gh-R)
        if cx >= gw - R and cy >= gh - R:
            return self._corner(cx - (gw - R), cy - (gh - R), gw - R, gh - R, R, 'br', -diag, -diag)
        # 直边：贴合屏幕边缘
        if cx <= 0.0:
            return Hit(0.0, cy, -1.0, 0.0, 'left')
        if cx >= gw:
            return Hit(gw, cy, 1.0, 0.0, 'right')
        if cy <= 0.0:
            return Hit(cx, 0.0, 0.0, -1.0, 'top')
        if cy >= gh:
            return Hit(cx, gh, 0.0, 1.0, 'bottom')
        return None

    @staticmethod
    def _corner(dx, dy, ax, ay, R, side, nx0, ny0):
        """把相对圆角圆心的位移 (dx,dy) 约束到半径 R 的四分之一圆弧上。"""
        d = math.hypot(dx, dy)
        if d < R:
            return None  # 在圆角内部，合法
        if d < 0.001:
            return Hit(ax + nx0 * R, ay + ny0 * R, nx0, ny0, side)
        return Hit(ax + dx / d * R, ay + dy / d * R, dx / d, dy / d, side)
