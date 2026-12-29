"""PERF-1 跨帧边缘表缓存回归测试。

覆盖：
- MENU 状态不可跨帧缓存（返回 None 签名）
- 形状输入变化 → 签名变化（缓存失效）
- 平移不变性（整体位移不改变边缘表，签名应相等）
- 跨帧命中：签名不变时复用，不重复调用 _build_edge_table
- 跨帧失效：R 等形变输入变化时重建
"""

from types import SimpleNamespace

import numpy as np

import slime.vision.lens as lens
from slime.states import MENU


def _make_ctx(**overrides):
    base = dict(
        state=0,
        R=40.0,
        S=1.0,
        body_cx=100.0,
        body_cy=100.0,
        cx=100.0,
        cy=100.0,
        ax=120.0,
        ay=60.0,
        wake_amt=0.0,
        wake_angle=0.0,
        stretch_amt=0.0,
        stretch_dir=0.0,
        squash=0.0,
        stick_nx=0.0,
        stick_ny=0.0,
        deform=0.0,
        deform_angle=0.0,
        poly_sides=0,
        poly_morph=0.0,
        wander_shape=0.0,
        wander_dir_x=0.0,
        wander_dir_y=0.0,
        tentacles=None,
        extra_shapes=None,
        wander_waves=None,
        busy_wave_strength=0.0,
        busy_wave_phase=0.0,
        cfg=SimpleNamespace(edge_table_samples=720),
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_signature_none_for_menu():
    assert lens._edge_signature(_make_ctx(state=MENU)) is None


def test_signature_changes_with_shape_inputs():
    a = _make_ctx()
    b = _make_ctx(R=50.0)
    assert lens._edge_signature(a) != lens._edge_signature(b)


def test_signature_translation_invariant():
    a = _make_ctx(body_cx=100.0, body_cy=100.0, cx=100.0, cy=100.0, ax=120.0, ay=60.0)
    b = _make_ctx(body_cx=200.0, body_cy=300.0, cx=200.0, cy=300.0, ax=220.0, ay=260.0)
    assert lens._edge_signature(a) == lens._edge_signature(b)


def test_cross_frame_cache_hit(monkeypatch):
    ctx = _make_ctx()
    calls = {"n": 0}
    table = (np.array([0.0, 1.0]), np.array([40.0, 40.0]))

    def fake_build(c, n=0):
        calls["n"] += 1
        return table

    monkeypatch.setattr(lens, "_build_edge_table", fake_build)
    first = lens.begin_edge_table_cache(ctx)
    second = lens.begin_edge_table_cache(ctx)
    assert calls["n"] == 1  # 第二次命中跨帧缓存
    assert first[0] is second[0] and first[1] is second[1]


def test_cross_frame_cache_miss_on_change(monkeypatch):
    ctx = _make_ctx()
    calls = {"n": 0}

    def fake_build(c, n=0):
        calls["n"] += 1
        return (np.array([0.0]), np.array([c.R]))

    monkeypatch.setattr(lens, "_build_edge_table", fake_build)
    lens.begin_edge_table_cache(ctx)
    ctx.R = 50.0
    lens.begin_edge_table_cache(ctx)
    assert calls["n"] == 2  # R 变化 → 签名变化 → 重建
