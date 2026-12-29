"""MembraneState：膜交互/瞳孔弹簧/wake 尾迹/涟漪（阶段 4.3，第 3 簇，中低风险）。

收拢 interaction 独写的一批字段：瞳孔位移 px/py(+速度)、膜形变 deform(+速度/
角度)、四个弹簧目标量 _t*、wake 尾迹、出入迟滞 _inside/_prev_inside、首帧标志
_first、上一帧内部位置 prev_im、涟漪列表 ripples。SlimeBall 持有一个实例，旧
``ctx.px`` 等名字经类级 property 兼容，外部（interaction/eye/shapes/renderer/
states.reset_kinematics）零改动。Layer0 纯数据。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from PySide6.QtCore import QPointF


@dataclass
class MembraneState:
    """膜/瞳孔/wake/涟漪状态（内部坐标）。"""

    # —— 瞳孔当前位移与速度（_smooth_springs 写，finalize_eyes 读）——
    px: float = 0.0
    py: float = 0.0
    px_v: float = 0.0
    py_v: float = 0.0
    # —— 膜形变（正=凸起，负=凹陷）与速度/方向 ——
    deform: float = 0.0
    deform_v: float = 0.0
    deform_angle: float = 0.0
    # —— 弹簧目标量（compute_membrane 写，_smooth_springs 读）——
    tpx: float = 0.0
    tpy: float = 0.0
    tdeform: float = 0.0
    tangle: float = 0.0
    # —— wake 尾迹 ——
    wake_x: float = 0.0
    wake_y: float = 0.0
    wake_amt: float = 0.0
    wake_angle: float = 0.0
    # —— 出入迟滞 / 首帧 / 上一帧内部位置 ——
    inside: bool = False
    prev_inside: bool | None = None
    first: bool = True
    prev_im: "QPointF | None" = None
    # —— 涟漪 [x, y, r, alpha] ——
    ripples: List[list] = field(default_factory=list)

    def initialize(self, cx: float, cy: float, qpointf) -> None:
        """初始化到静止：prev_im 落在球心，其余归零。qpointf 为 QPointF 构造器。"""
        self.px = self.py = 0.0
        self.px_v = self.py_v = 0.0
        self.deform = self.deform_v = self.deform_angle = 0.0
        self.wake_x = self.wake_y = self.wake_amt = self.wake_angle = 0.0
        self.prev_im = qpointf(cx, cy)
        self.first = True
        self.prev_inside = None
        self.inside = False
        self.tpx = self.tpy = self.tdeform = self.tangle = 0.0
        self.ripples = []
