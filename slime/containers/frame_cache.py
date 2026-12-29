"""FrameCache：每帧级缓存与帧来源（阶段 4.1，ctx 状态容器化第 1 簇，风险最低）。

收拢原来散在 SlimeBall 上的 8 个「每帧刷新、渲染结束即释放」字段：
- body_path / edge_table / grad_dist：形状与透镜的帧内计算缓存；
- bg_pix/bg_ox/bg_oy：透镜扭曲后的背景图及其内部坐标；
- cursor_pm/cursor_hs：系统光标倒影位图与热点。

SlimeBall 持有一个实例，并以 @property 兼容旧的 ``ctx._body_path_cache`` 等
名字，外部模块（shapes/lens/renderer/frame_sources）零改动。Layer0 纯数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional, Tuple

if TYPE_CHECKING:
    from PySide6.QtGui import QImage, QPainterPath, QPixmap


@dataclass
class FrameCache:
    """一帧之内有效、帧末由 end_frame_caches 清空的缓存集合。"""

    # ---- 形状/透镜计算缓存（物理更新后 begin，渲染后 end）----
    body_path: "Optional[QPainterPath]" = None
    edge_table: Optional[Tuple[Any, Any]] = None
    # 跨帧边缘表缓存（PERF-1）：(形状签名, angles, radii)，签名不变时跨帧复用；
    # 不在 end_frame_caches 释放，直到签名变化才被覆盖。
    xframe_edge: Optional[Tuple[Any, Any, Any]] = None
    grad_dist: Optional[Tuple[Any, Any]] = None
    # ---- 透镜背景（prepare_background 写，renderer 读）----
    bg_pix: "Optional[QImage]" = None
    bg_ox: float = 0.0
    bg_oy: float = 0.0
    # ---- 系统光标倒影（fetch_cursor_pixmap 写，renderer 读）----
    cursor_pm: "Optional[QPixmap]" = None
    cursor_hs: Tuple[int, int] = (0, 0)
    # 跨帧光标倒影缩放缓存（PERF-3）：(源 pm, (iw, ih, blur), 缩放后 QPixmap)，
    # 鼠标不动时按身份+尺寸+模糊复用，不在 end_frame_caches 释放。
    cursor_mirror: Optional[Tuple[Any, Any, Any]] = None
