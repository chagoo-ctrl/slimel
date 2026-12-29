"""像素粒子系统：发射、更新、绘制。"""

from __future__ import annotations

import math
import random
from typing import Any, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor


class ParticleSystem:
    """粒子结构：[x, y, vx, vy, life, max_life, color_idx, size]（内部坐标）。

    color_idx 是 self.colors 的索引而非 QColor 引用，绘制时复用预构造的
    QColor 对象（setAlpha 后立即使用，单线程顺序绘制安全），避免每粒子
    QColor(col) 拷贝带来的 GC 压力。
    """

    def __init__(
        self,
        colors: Sequence[Any],
        drag: float = 0.90,
        min_speed_ratio: float = 0.35,
        life_min: int = 16,
        life_max: int = 34,
        alpha_max: int = 235,
        sizes: Sequence[int] = (1, 1, 1, 2),
    ) -> None:
        self.colors = colors
        self.drag = drag
        self.min_speed_ratio = min_speed_ratio
        self.life_min = life_min
        self.life_max = life_max
        self.alpha_max = alpha_max
        self.sizes = sizes
        self.items: list = []
        # 预构造可复用 QColor（draw 中 setAlpha 后立即 drawRect，不跨帧持有）
        self._brushes = [QColor(c) for c in colors]

    def emit(
        self, x: float, y: float, count: int, speed: float, spread: float = 6.2831853, base_angle: float = 0.0
    ) -> None:
        """在 (x,y) 发射 count 个粒子，speed 为初速上限，spread 为角度散布。"""
        if not self.colors:
            return  # 颜色列表为空时静默跳过，避免 randrange(0) 崩溃
        n_colors = len(self.colors)
        for _ in range(count):
            a = base_angle + random.uniform(-spread / 2, spread / 2)
            s = random.uniform(speed * self.min_speed_ratio, speed)
            life = random.randint(self.life_min, self.life_max)
            ci = random.randrange(n_colors)
            size = random.choice(self.sizes)
            self.items.append(
                [
                    x,
                    y,
                    math.cos(a) * s,
                    math.sin(a) * s,
                    life,
                    life,
                    ci,
                    size,
                ]
            )

    def update(self, dt_scale: float = 1.0) -> None:
        """按 dt_scale（实际帧间隔/基准帧）更新粒子。

        位置/速度积分乘 dt_scale；指数阻尼 drag^dt_scale；寿命按 dt_scale 递减，
        使粒子在不同帧率下行为一致。
        """
        drag = self.drag**dt_scale
        alive = []
        for pt in self.items:
            pt[0] += pt[2] * dt_scale
            pt[1] += pt[3] * dt_scale
            pt[2] *= drag
            pt[3] *= drag
            pt[4] -= dt_scale
            if pt[4] > 0:
                alive.append(pt)
        self.items = alive

    def draw(self, p: Any) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for x, y, vx, vy, life, max_life, ci, size in self.items:
            a = int(self.alpha_max * (life / max_life))
            c = self._brushes[ci]
            c.setAlpha(a)
            p.setBrush(c)
            p.drawRect(int(round(x)), int(round(y)), size, size)
