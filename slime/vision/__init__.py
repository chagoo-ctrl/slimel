"""视觉采样 / 折射子系统（Layer2）。

把围绕「背景抓屏 → 光标抓取 → 球面折射 → 本帧缓存协调」的四个模块聚成一包：

- capture.ScreenCapture：降频抓屏并缓存最新帧（QtGui only，不用 QtWidgets）；
- cursor_capture.get_system_cursor：Windows 系统光标位图抓取（非 Windows 返回
  None 的降级路径在函数内，ctypes/wintypes 为模块级导入、在各平台均可 import）；
- lens：numpy 球面折射 distort 与边缘表帧缓存（begin/end_edge_table_cache）；
- frame_sources：协调入口，对外暴露 prepare_background / fetch_cursor_pixmap /
  end_frame_caches，串起抓屏、光标、折射与本帧三级缓存的生命周期。

lens 依赖 behavior.body.path（同属 Layer2，方向合法）。本包为纯结构归并
（阶段三），不含任何算法改动。
"""

from .capture import ScreenCapture
from .cursor_capture import get_system_cursor
from .frame_sources import (
    end_frame_caches,
    fetch_cursor_pixmap,
    prepare_background,
)
from .lens import begin_edge_table_cache, distort, end_edge_table_cache

__all__ = [
    "ScreenCapture",
    "get_system_cursor",
    "distort",
    "begin_edge_table_cache",
    "end_edge_table_cache",
    "prepare_background",
    "fetch_cursor_pixmap",
    "end_frame_caches",
]
