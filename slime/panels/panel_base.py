"""面板公共几何基类（阶段 2.4，收敛 P-6 后半）。

SlimeMenu 与 FormView 的 display_size 读取、屏幕边缘避让、形状中心、眼睛
基准位置公式逐字相同，历史上各抄一份（FormView 自承「与 SlimeMenu 一致」）。
此处上提到 :class:`PanelBase`，两个面板继承复用；仍有差异的部分（开/合动画、
目标尺寸、尺寸缓动的吸附阈值、悬停/绘制）留在各自子类。

子类需提供：cfg、open_amount、closing、_disp_hw/_disp_hh，以及
target_size(ctx)；本基类实现 :class:`PanelProtocol` 的共享几何部分。
Layer0：只依赖 typing。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Tuple

if TYPE_CHECKING:
    from slime_ball import SlimeBall

from .panel_protocol import PanelProtocol

# 开合度低于此值即判定为「完全关闭」并归零（内部算法阈值，不对用户开放；原 config 12003）。
CLOSE_EPSILON = 0.001


class PanelBase(PanelProtocol):
    """菜单/表单共享的几何实现（内部坐标，绘制时由调用方乘 ctx.S）。"""

    # 子类 __init__ 必须初始化这两个显示尺寸缓存
    _disp_hw: "float | None"
    _disp_hh: "float | None"

    def display_size(self, ctx: "SlimeBall") -> Tuple[float, float, float]:
        """平滑后的显示尺寸 (half_w, half_h, corner_r=0)，内部坐标。

        轮廓/眼睛/文字/命中/膜变形一律用它而非 target_size：target_size 是
        当前页「目标」、切页会突变；display_size 在 update 中逐帧缓动，保证
        框体在页面间、圆↔矩形间连续顺滑。update 尚未跑过时回退目标值。"""
        if self._disp_hw is None or self._disp_hh is None:
            return self.target_size(ctx)
        return self._disp_hw, self._disp_hh, 0.0

    def screen_offset(self, ctx: "SlimeBall") -> Tuple[float, float]:
        """面板展开时为避免超出屏幕边缘，整体向屏内偏移 (ox, oy)（内部坐标）。
        偏移量随 open_amount 缩放：关闭时为 0，完全展开时达到目标偏移，
        距屏幕边缘保留 screen_edge_margin余量。"""
        S = ctx.S
        hw, hh, _ = self.display_size(ctx)
        margin = self.cfg.ui.layout.screen_edge_margin
        sx = ctx.x() + ctx.cx * S
        sy = ctx.y() + ctx.cy * S
        sg = ctx.screen_geo
        ox_s = oy_s = 0.0
        if sx - hw * S < sg.left() + margin:
            ox_s = sg.left() + margin - (sx - hw * S)
        elif sx + hw * S > sg.right() - margin:
            ox_s = sg.right() - margin - (sx + hw * S)
        if sy - hh * S < sg.top() + margin:
            oy_s = sg.top() + margin - (sy - hh * S)
        elif sy + hh * S > sg.bottom() - margin:
            oy_s = sg.bottom() - margin - (sy + hh * S)
        return ox_s / S * self.open_amount, oy_s / S * self.open_amount

    def shape_center(self, ctx: "SlimeBall") -> Tuple[float, float]:
        """面板形状实际中心（内部坐标）= 球心 + 屏幕避让偏移。"""
        ox, oy = self.screen_offset(ctx)
        return ctx.cx + ox, ctx.cy + oy

    def eye_position(self, ctx: "SlimeBall") -> Tuple[float, float]:
        """眼睛基准位置 (ex, ey)，随 open_amount 从常态位置平滑插值到面板顶部
        眼睛区。眼睛以「矩形顶边 + 固定眼睛区高度 × eye_y_ratio」定位，
        与菜单项数/矩形高度解耦（旧公式 sy-hh*ratio 会随 hh 把眼睛往下推）。"""
        S = ctx.S
        _hw, hh, _ = self.display_size(ctx)
        sx, sy = self.shape_center(ctx)
        normal_y = ctx.body_cy - self.cfg.eye_y_offset_screen / S
        item_h = self.cfg.ui.layout.item_height_screen / S
        eye_area = item_h * self.cfg.ui.layout.eye_area_ratio
        menu_y = (sy - hh) + eye_area * self.cfg.ui.layout.eye_y_ratio
        ey = normal_y + (menu_y - normal_y) * self.open_amount
        return sx, ey
