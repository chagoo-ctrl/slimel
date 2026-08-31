"""纯数学/物理工具函数，不依赖 QWidget。

物理单位与帧率缩放
------------------
弹簧/重力/阻尼系数均按基准帧时间 REF_DT = 1/60s（约 16.7ms）调参。
运行时传入 dt_scale = 实际帧间隔 / REF_DT，使手感在帧率波动时保持一致：
- spring 的力积分与位置积分均乘 dt_scale；
- 指数阻尼（v *= c）应写为 v *= c ** dt_scale（由调用方处理）；
- lerp 系数 t 按帧调参时，运行时用 t * dt_scale（clamp 到 1）。
dt_scale = 1（60fps）时所有公式退化为原始按帧形式，手感不变。
"""
import math
from PySide6.QtGui import QPainterPath

TWO_PI = 2.0 * math.pi

# 基准帧间隔（秒）：所有按帧调参的系数以此为 1.0 缩放
REF_DT = 1.0 / 60.0


def angle_diff(a, b):
    """a-b 归一化到 (-pi, pi]。"""
    d = a - b
    while d > math.pi:
        d -= TWO_PI
    while d <= -math.pi:
        d += TWO_PI
    return d


def lerp_angle(a, b, t, dt_scale=1.0):
    """沿最短弧向 b 插值。t 为按帧系数，dt_scale 缩放每帧插值量。"""
    return a + angle_diff(b, a) * min(1.0, t * dt_scale)


def spring(cur, vel, target, k, d, dt_scale=1.0):
    """临界/欠阻尼弹簧（半隐式欧拉），按 dt_scale 缩放到基准帧率。

    基准形式（dt_scale=1）：vel += (target-cur)*k - vel*d; cur += vel。
    dt_scale > 1 时拆成 ceil(dt_scale) 个等长子步，每步 s=dt_scale/n ≤ 1，
    保证半隐式欧拉在卡顿（max_dt→dt_scale≈3）时不发散——系数按 ds=1 调参，
    子步后数值与逐帧积分等价。
    """
    if dt_scale <= 0.0:
        return cur, vel
    n = max(1, math.ceil(dt_scale))
    s = dt_scale / n
    for _ in range(n):
        vel += ((target - cur) * k - vel * d) * s
        cur += vel * s
    return cur, vel


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def smooth_path(pts):
    """过点列做二次贝塞尔平滑闭合路径（中点控制点）。"""
    path = QPainterPath()
    n = len(pts)
    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        m1 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        m2 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        if i == 0:
            path.moveTo(m1[0], m1[1])
        path.quadTo(p1[0], p1[1], m2[0], m2[1])
    path.closeSubpath()
    return path
