"""RenderLayer 协议：大身体渲染管线中一个可组合的绘制层（R1）。

每层只回答两件事：
- ``enabled(ctx)``：本帧是否需要绘制（如背景折射只在抓到屏幕帧时启用）；
- ``paint(painter, ctx)``：在内部低分辨率画布上画本层内容。

约定（架构护栏看守）：
- 层是**无状态/弱状态**的绘制单元，不持有 ctx、不做动画时钟，所需一切从 ctx/cfg 读；
- 层与层之间**禁止横向 import**（顺序由 ``pipeline.BODY_LAYERS`` 唯一编排），
  也不得反向 import pipeline/compositor；共享件放 ``render/gradient.py`` 等同级工具模块；
- 层只依赖比它低的层（states/shapes/lens/gfx），依赖方向同 Layer2。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter

    from slime_ball import SlimeBall


class RenderLayer(Protocol):
    """大身体绘制层协议。name 用于调试/日志；enabled 决定本帧是否跳过。"""

    name: str

    def enabled(self, ctx: "SlimeBall") -> bool:
        """本帧是否绘制该层；默认恒 True 的层可直接返回 True。"""
        ...

    def paint(self, painter: "QPainter", ctx: "SlimeBall") -> None:
        """在内部画布上绘制本层（painter 已 begin，生命周期由 compositor 管）。"""
        ...
