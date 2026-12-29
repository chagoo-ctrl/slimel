"""behavior.body：身体形变与轮廓构造（Layer2）。

    deform.py  9 个 _deform_* 纯形变函数（原 shapes/deform.py）
    path.py    轮廓构建入口 build_body_path 等 + 帧缓存 + 水滴/组合轮廓
               （原 shapes/path.py，函数体与调用顺序保持不变）

纯几何工具仍在 Layer1 的 slime.shapes.geometry / slime.shapes.boolean，
本包向下依赖它们，方向合法。
"""

from __future__ import annotations

from .deform import (
    _deform_busy_wave,
    _deform_membrane,
    _deform_menu_morph,
    _deform_poly,
    _deform_squash,
    _deform_stretch,
    _deform_wake,
    _deform_wander_shape,
    _deform_wander_waves,
)
from .path import (
    _build_body_path,
    begin_body_path_cache,
    build_body_path,
    build_combined_body_path,
    build_teardrop_path,
    end_body_path_cache,
)

__all__ = [
    "build_body_path",
    "build_teardrop_path",
    "build_combined_body_path",
    "begin_body_path_cache",
    "end_body_path_cache",
    "_build_body_path",
    "_deform_wake",
    "_deform_wander_shape",
    "_deform_stretch",
    "_deform_squash",
    "_deform_menu_morph",
    "_deform_poly",
    "_deform_membrane",
    "_deform_wander_waves",
    "_deform_busy_wave",
]
