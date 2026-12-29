"""帧来源协调：真背景采集、系统光标降频抓取、本帧缓存释放（阶段 1.3 外迁）。

这三件事都发生在主循环每帧、且只读写 ctx 上的帧来源/缓存字段，与绘制本身
解耦：主窗口在物理更新后调 :func:`prepare_background` / :func:`fetch_cursor_pixmap`，
渲染结束（含异常路径）调 :func:`end_frame_caches` 无条件释放三级缓存。
Layer2：依赖 shapes（轮廓/缓存）、lens（背景扭曲）、cursor_capture（光标）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, Qt

from ..behavior.body.path import build_body_path, end_body_path_cache
from .cursor_capture import get_system_cursor
from .lens import distort as lens_distort
from .lens import end_edge_table_cache

if TYPE_CHECKING:
    from slime_ball import SlimeBall


def end_frame_caches(ctx: "SlimeBall") -> None:
    """释放本帧三级缓存（body path / edge table / grad dist）。
    grad_dist 缓存带 key 校验，陈旧 key 不会被复用，但仍置 None 以释放内存。"""
    end_body_path_cache(ctx)
    end_edge_table_cache(ctx)
    ctx._grad_dist_cache = None


def fetch_cursor_pixmap(ctx: "SlimeBall", now: float) -> None:
    """降频抓取系统光标图案（Windows），非 Windows 保持 None。"""
    if now - ctx._last_cursor_fetch < ctx.cfg.mirror_cursor_interval_ms / 1000.0:
        return
    ctx._last_cursor_fetch = now
    result = get_system_cursor()
    if result is not None:
        ctx._cursor_pm, hsx, hsy = result
        ctx._cursor_hs = (hsx, hsy)


def prepare_background(ctx: "SlimeBall") -> None:
    """从抓屏缓存裁剪球后区域，缩放到内部画布坐标并做球面透镜扭曲。"""
    ctx._bg_pix = None
    # 折射总开关关闭时直接返回：不裁剪、不扭曲，也不因为残留帧误画。
    if not getattr(ctx.cfg, "refract_enabled", True):
        return
    frame, geo = ctx.capture.latest()
    if frame is None or geo is None:
        return
    path = build_body_path(ctx)
    br = path.boundingRect()
    m = ctx.R * ctx.cfg.refract_bg_margin
    # 内部坐标 -> 屏幕全局坐标
    gx = int(ctx.x() + (br.x() - m) * ctx.S)
    gy = int(ctx.y() + (br.y() - m) * ctx.S)
    gw = int((br.width() + 2 * m) * ctx.S)
    gh = int((br.height() + 2 * m) * ctx.S)
    sample = ctx.capture.sample_global(QRect(gx, gy, gw, gh))
    if sample is None or sample.isNull():
        return
    iw = max(1, int(sample.width() / ctx.S))
    ih = max(1, int(sample.height() / ctx.S))
    raw = sample.scaled(iw, ih, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    ctx._bg_ox = br.x() - m
    ctx._bg_oy = br.y() - m
    # 按实时轮廓做球面透镜扭曲（圆/椭球/水滴锥尖/膜变形/粘墙自适应）
    ctx._bg_pix = lens_distort(raw, ctx._bg_ox, ctx._bg_oy, ctx, ctx.cfg)
