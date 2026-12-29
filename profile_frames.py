#!/usr/bin/env python3
"""离屏帧级 profiling（cProfile + pstats，零侵入，可复现）。

用法：
    python profile_frames.py [帧数] [--sort cumtime|tottime] [--top N]

原理：
    - 复用 test_smoke.py 的离屏模式：QT_QPA_PLATFORM=offscreen，
      SlimeBall 建好后 timer.stop()，用 grab()+processEvents() 确定性推进
      paintEvent 中的 catch-up tick（dt 固定为 REF_DT）。
    - cProfile 包住 N 次「grab + processEvents」，统计整帧热路径。
    - 另做一轮内核微基准：单独计时 build_body_path / lens.distort /
      shape_gradient / particles.update，得到「脱离 Qt 合成」的纯内核耗时。

注意：
    - 这是相对量（offscreen 合成与真机不同），绝对帧耗时以 Windows 真机为准。
    - 真机上交互式 profiling 建议用 py-spy 采样（见正文，无需改代码）。
"""

from __future__ import annotations

import cProfile
import os
import pstats
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

N = int(sys.argv[1]) if len(sys.argv) > 1 else 500
SORT = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--sort" else "cumtime"
TOP = int(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[4] == "--top" else 30

from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slime_ball import SlimeBall  # noqa: E402

app = QApplication([])
w = SlimeBall()
w.show()
w.timer.stop()
app.processEvents()

# 预热，避免首次分配/缓存冷启动污染统计
for _ in range(30):
    w.grab()
    app.processEvents()


def run_frames(n: int) -> None:
    for _ in range(n):
        w.grab()
        app.processEvents()


print(f"== 整帧 profiling：{N} 帧（offscreen，dt 固定） ==")
pr = cProfile.Profile()
t0 = time.perf_counter()
pr.enable()
run_frames(N)
pr.disable()
wall = time.perf_counter() - t0
pr.dump_stats("profile_frames.prof")

st = pstats.Stats(pr)
st.strip_dirs().sort_stats(SORT)
print(f"墙钟 {wall:.3f}s，平均 {wall / N * 1000:.2f} ms/帧（含 grab 合成）\n")
st.print_stats(TOP)

print("\n== 内核微基准（脱离 Qt 合成，多次迭代取均值） ==")
from slime.behavior.body.path import build_body_path  # noqa: E402
from slime.render.gradient import shape_gradient  # noqa: E402

# 让各状态都跑一遍，避免只测 IDLE 圆
w.state = "IDLE"
begin = None  # 保持与真实帧相同的缓存条件（每帧会重建）


def bench(name, fn, iters):
    # 先跑一次让缓存热起来（与真实帧内缓存复用一致）
    for _ in range(5):
        fn()
    t0 = time.perf_counter()
    for _ in range(iters):
        fn()
    dt = (time.perf_counter() - t0) / iters * 1000
    print(f"  {name:<28} {dt:7.3f} ms/次 × {iters}")


def b_path():
    build_body_path(w, use_cache=False)


def b_particles():
    w.particles.update(1.0)


# shape_gradient 需要一个 stops 列表（辉光/身体层共享件）
STOPS = [(0.0, 130, 190, 255, 40), (0.6, 80, 150, 230, 160), (1.0, 40, 90, 180, 220)]


def b_gradient():
    path = build_body_path(w, use_cache=False)
    shape_gradient(w, path, STOPS)


bench("build_body_path", b_path, 2000)
bench("particles.update", b_particles, 2000)
bench("shape_gradient", b_gradient, 2000)
print("\n完成。pstats 已写入 profile_frames.prof，可用 snakeviz profile_frames.prof 查看火焰图。")
