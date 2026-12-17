"""通用三段槽盒模型（C3，纯数据、零 Qt）。

菜单/未来会话的每一行都是 ``leading · label · trailing`` 三段：前导图元、文字、
尾随图元。本模块只做**内部坐标**下的几何计算（面板半宽半高、每行矩形、文字槽、
命中行号），屏幕像素 ↔ 内部坐标只在边界换算一次；绘制层拿到内部矩形后统一乘 S。

无图标时 leading/trailing 宽度为 0，文字槽等于整行，文字水平居中——与历史菜单
逐字一致；C8 可选图标主题只改 leading/trailing 宽度，布局公式不动。
Layer0：只依赖标准库。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple


@dataclass(frozen=True)
class Rect:
    """内部坐标矩形（半开区间），绘制时由调用方乘 S。"""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


def panel_half_size(
    *,
    item_h: float,
    pad: float,
    eye_dx: float,
    min_hw: float,
    height_item_factor: float,
    height_pad_factor: float,
    row_count: int,
    max_label_w: float,
) -> Tuple[float, float]:
    """面板目标半宽/半高（内部坐标），公式搬自 SlimeMenu.target_size。

    宽度取「最宽文字 + padding / 容下双眼 / 最小宽度」三者最大；高度 = 眼睛区 +
    各行半高累计 + 上下 padding。
    """
    hw = max(max_label_w * 0.5 + pad, eye_dx + pad, min_hw)
    hh = (item_h * height_item_factor
          + row_count * item_h * 0.5
          + pad * height_pad_factor)
    return hw, hh


@dataclass(frozen=True)
class Row:
    """一行的三段宽度（屏幕像素）：前导/文字/尾随；无图标时前后为 0。"""

    label: str
    leading_w: float = 0.0
    trailing_w: float = 0.0


class RowLattice:
    """给定面板中心/半尺寸与行高，计算每行内部矩形、文字槽与命中行号。"""

    def __init__(
        self,
        cx: float,
        cy: float,
        hw: float,
        hh: float,
        item_h: float,
        eye_area: float,
        row_count: int,
    ) -> None:
        self.cx = cx
        self.cy = cy
        self.hw = hw
        self.hh = hh
        self.item_h = item_h
        self.eye_area = eye_area
        self.row_count = row_count

    @property
    def top_y(self) -> float:
        """第一行顶部的内部 y（眼睛区下方）。"""
        return self.cy - self.hh + self.eye_area

    def row_rect(self, index: int) -> Rect:
        """第 index 行的整行内部矩形。"""
        y0 = self.top_y + index * self.item_h
        return Rect(self.cx - self.hw, y0, self.cx + self.hw, y0 + self.item_h)

    def label_slot(
        self,
        index: int,
        S: float,
        leading_w_screen: float = 0.0,
        trailing_w_screen: float = 0.0,
    ) -> Rect:
        """第 index 行的文字槽内部矩形（leading 在左、trailing 在右，其余给文字）。

        leading/trailing 宽度以屏幕像素给出，内部除一次 S；两者皆 0 时文字槽即整行，
        文字在整行内居中，等价历史「无图标 label 居中」。
        """
        whole = self.row_rect(index)
        lead = leading_w_screen / S
        trail = trailing_w_screen / S
        return Rect(whole.x0 + lead, whole.y0, whole.x1 - trail, whole.y1)

    def row_index_at(self, mx: float, my: float) -> int:
        """内部坐标点命中的行号；面板外/行间空隙返回 -1（公式搬自 _hit_test）。"""
        if abs(mx - self.cx) > self.hw or abs(my - self.cy) > self.hh:
            return -1
        rel_y = my - self.top_y
        if rel_y < 0:
            return -1
        idx = int(rel_y // self.item_h)
        if 0 <= idx < self.row_count:
            return idx
        return -1

    def row_rects(self) -> List[Rect]:
        """全部行矩形（调试/批量布局用）。"""
        return [self.row_rect(i) for i in range(self.row_count)]
