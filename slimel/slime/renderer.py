"""绘制：辉光、身体、玻璃边缘/高光、涟漪、粒子、眼睛。像素风（内部低分辨率画布）。"""
import math
import numpy as np
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import (QColor, QPen, QPainter, QRadialGradient,
                             QPainterPath, QImage)
from .states import FLY, FALL
from .shapes import build_body_path
from .lens import _edge_table

# 眼睛表情常量（ctx.expression 取值）
EXPR_NORMAL = 'normal'    # 实心椭圆（默认）
EXPR_SQUEEZE = 'squeeze'  # 对角眯眼（∕ ╲，倾斜20°）
EXPR_HOLLOW = 'hollow'    # 空心椭圆（圆环）



def _estimate_edge_curvature(cx, cy, ang, edge_d, angs, rads, cfg):
    """估计 body path 在 ang 方向边缘处的曲率（1/曲率半径）。
    用边缘表查 ang±delta 处半径，三点外接圆公式计算曲率。
    三点共线（area≈0）时返回 0（直线边缘曲率为 0）。
    无 path.contains 调用，O(1) 边缘表查找。"""
    delta = cfg.curvature_delta
    d1 = float(np.interp(ang - delta, angs, rads, period=2.0 * math.pi))
    d2 = float(np.interp(ang + delta, angs, rads, period=2.0 * math.pi))
    p0x, p0y = cx + math.cos(ang) * edge_d, cy + math.sin(ang) * edge_d
    p1x = cx + math.cos(ang - delta) * d1
    p1y = cy + math.sin(ang - delta) * d1
    p2x = cx + math.cos(ang + delta) * d2
    p2y = cy + math.sin(ang + delta) * d2
    a = math.hypot(p2x - p1x, p2y - p1y)
    b = math.hypot(p2x - p0x, p2y - p0y)
    c = math.hypot(p0x - p1x, p0y - p1y)
    area = abs(
        p1x * (p0y - p2y) + p0x * (p2y - p1y) + p2x * (p1y - p0y)) * 0.5
    if area < 1e-4:
        return 0.0
    r_curve = a * b * c / (4.0 * area)
    return 1.0 / max(r_curve, cfg.curvature_min_radius)


class SlimeRenderer:
    def __init__(self, cfg):
        self.cfg = cfg

    # ---------- 形状感知渐变（共享） ----------
    def _shape_gradient(self, ctx, path, stops, boost=0):
        """沿 body path 建角度→边缘距离查找表，逐像素按 d=dist/edge_d 映射 stops。
        返回 QImage（RGBA8888），调用方负责 clip/drawImage。stops 中 alpha 可加 boost。

        距离场（mgrid/hypot/arctan2/interp）按帧缓存到 ctx._grad_dist_cache，
        glow 与 body 两次调用只算一次距离场、各自做颜色映射。
        QImage 返回前 .copy() 脱离 numpy 缓冲区，不依赖 self._grad_img
        保活引用（DEV.md §10.4）。
        """
        cx, cy = ctx.body_cx, ctx.body_cy
        br = path.boundingRect()
        x0 = int(br.left()) - 1
        y0 = int(br.top()) - 1
        w = int(br.width()) + 3
        h = int(br.height()) + 3
        if w < 2 or h < 2:
            return None, 0, 0, 0, 0
        # 帧缓存距离场：key = (x0, y0, w, h, cx, cy)，帧内不变
        cache_key = (x0, y0, w, h, cx, cy)
        dc = getattr(ctx, '_grad_dist_cache', None)
        if dc is not None and dc[0] == cache_key:
            d = dc[1]
        else:
            angs, rads = _edge_table(ctx)
            ys, xs = np.mgrid[0:h, 0:w]
            dx = (xs + x0 - cx).astype(np.float64)
            dy = (ys + y0 - cy).astype(np.float64)
            dists = np.hypot(dx, dy)
            ang = np.arctan2(dy, dx)
            edge_d = np.interp(ang, angs, rads, period=2.0 * math.pi)
            d = np.clip(np.where(edge_d > 0.01, dists / edge_d, 1.0), 0.0, 1.0)
            ctx._grad_dist_cache = (cache_key, d)
        img = np.zeros((h, w, 4), dtype=np.uint8)
        for i in range(len(stops) - 1):
            p0, r0, g0, b0, a0 = stops[i]
            p1, r1, g1, b1, a1 = stops[i + 1]
            mask = (d >= p0) & (d <= p1)
            if not mask.any():
                continue
            t = (d[mask] - p0) / max(p1 - p0, 1e-6)
            img[mask, 0] = (r0 + (r1 - r0) * t).astype(np.uint8)
            img[mask, 1] = (g0 + (g1 - g0) * t).astype(np.uint8)
            img[mask, 2] = (b0 + (b1 - b0) * t).astype(np.uint8)
            img[mask, 3] = np.clip(a0 + (a1 - a0) * t + boost * (1.0 - d[mask]),
                                   0, 255).astype(np.uint8)
        img[d > 1.0] = [0, 0, 0, 0]
        qimg = QImage(img.data, w, h, w * 4, QImage.Format_RGBA8888)
        # copy 脱离 numpy 缓冲区，QImage 自持数据，生命周期安全
        return qimg.copy(), x0, y0, w, h

    # ---------- 辉光 ----------
    def draw_glow(self, p, ctx):
        """辉光沿 body path 形状发光：边缘表逐像素渐变，任意形状边缘强度一致。"""
        cfg = self.cfg
        bump = min(max(ctx.deform, 0) / max(ctx.max_bump, 0.01), 1.0)
        dent = min(max(-ctx.deform, 0) / max(ctx.max_dent, 0.01), 1.0)
        boost = int(bump * cfg.glow_bump_boost - dent * cfg.glow_dent_boost)
        if ctx.state == FLY:
            boost += cfg.glow_fly_boost
        elif ctx.state == FALL:
            boost += int(ctx.squash * cfg.glow_fall_boost_mul)
        path = build_body_path(ctx)
        qimg, x0, y0, w, h = self._shape_gradient(ctx, path, cfg.glow_stops, boost)
        if qimg is None:
            return
        p.setPen(Qt.NoPen)
        p.save()
        p.setClipPath(path)
        p.drawImage(x0, y0, qimg)
        p.restore()

    # ---------- 身体 ----------
    def draw_body(self, p, ctx, alpha_mul: float = 1.0):
        """身体 = 单色平涂（body_fill_alpha）+ 形状感知渐变叠加。
        平涂保证所有状态统一底色；渐变提供中心亮边缘透的立体感，均跟随 body path。"""
        cfg = self.cfg
        path = build_body_path(ctx)
        p.setPen(Qt.NoPen)
        # 1. 单色平涂底色
        r, g, b = cfg.body_fill_color
        p.setBrush(QColor(r, g, b, int(cfg.body_fill_alpha * alpha_mul)))
        p.drawPath(path)
        # 2. 形状感知渐变叠加
        qimg, x0, y0, w, h = self._shape_gradient(ctx, path, cfg.body_stops)
        if qimg is not None:
            p.save()
            p.setClipPath(path)
            p.setOpacity(alpha_mul)
            p.drawImage(x0, y0, qimg)
            p.restore()

    # ---------- 真背景折射 ----------
    def draw_background_refraction(self, p, ctx):
        """把透镜扭曲后的屏幕背景画在球内（clip body path）。
        扭曲已在 lens.distort 中按实时轮廓完成，这里直接贴图。"""
        if ctx._bg_pix is None:
            return
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        p.drawImage(ctx._bg_ox, ctx._bg_oy, ctx._bg_pix)
        p.restore()

    # ---------- 伪折射 ----------
    def draw_refraction(self, p, ctx):
        """轮廓内侧亮带：粗白描边，clip 后只剩内侧一半（玻璃边缘聚光）。"""
        cfg = self.cfg
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        pen = QPen(QColor(255, 255, 255, cfg.refract_rim_alpha))
        pen.setWidthF(cfg.refract_rim_width)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()

    # ---------- 鼠标镜像倒影 ----------
    def draw_cursor_mirror(self, p, ctx):
        """把真实系统光标图案关于球面切线做镜像渲染，像水面/哈哈镜倒影。
        - 从鼠标位置到球心连线，在球面交点 M 处做切线镜像；
        - 透明度随鼠标到切线的距离衰减；
        - 根据 M 点边缘曲率做非均匀缩放（哈哈镜：曲率大处缩小更多）。
        """
        if ctx._cursor_pm is None:
            return
        cfg = self.cfg
        path = build_body_path(ctx)

        # 鼠标位置（内部坐标）
        mx = (ctx._cursor_pos.x() - ctx.x()) / ctx.S
        my = (ctx._cursor_pos.y() - ctx.y()) / ctx.S
        cx, cy = ctx.body_cx, ctx.body_cy
        dx, dy = mx - cx, my - cy
        dist = math.hypot(dx, dy)
        if dist < 0.5:
            return
        ang = math.atan2(dy, dx)
        nx, ny = dx / dist, dy / dist          # 法线（径向向外）
        tx, ty = -ny, nx                       # 切线

        # 射线求球面交点 M：用边缘表 O(1) 查找替代 20 次二分 path.contains
        # （edge_curvature 原来再调 2 次 ray_edge_distance，共 60 次 contains/帧）
        angs, rads = _edge_table(ctx)
        edge_d = float(np.interp(ang, angs, rads, period=2.0 * math.pi))
        if edge_d < 1.0:
            return
        m_x = cx + nx * edge_d
        m_y = cy + ny * edge_d

        # 鼠标到切线的法线距离（球外为正）
        v_n = (mx - m_x) * nx + (my - m_y) * ny
        if v_n <= 0:
            return  # 鼠标在球内或球后，不画倒影

        # 距离透明度衰减
        fade = cfg.mirror_max_dist * ctx.R
        alpha_mul = max(0.0, 1.0 - v_n / fade)
        if alpha_mul < 0.05:
            return

        # 凸面镜成像：曲率半径 R_c，像距 v=uR_c/(2u+R_c)，放大率 m=R_c/(2u+R_c)
        # 曲率大处（压扁/水滴尖）R_c 小 → 像更靠近表面、缩得更小（哈哈镜）
        curv = _estimate_edge_curvature(cx, cy, ang, edge_d, angs, rads, cfg)
        R_c = 1.0 / max(curv, 1e-4)
        u = v_n
        v = u * R_c / (2.0 * u + R_c)
        m = R_c / (2.0 * u + R_c)
        scale = max(cfg.mirror_min_scale, min(cfg.mirror_max_scale, m * cfg.mirror_scale_mul))

        # 镜像点 P' = M - v*N + m*v_t*T（凸面镜：像在面后 v 处，切向也按 m 缩小）
        v_t = (mx - m_x) * tx + (my - m_y) * ty
        px = m_x - v * nx + m * v_t * tx
        py = m_y - v * ny + m * v_t * ty

        # 光标图案缩放到内部坐标 + 柔光模糊（先缩小再双线性放大）
        pm = ctx._cursor_pm
        iw = pm.width() / ctx.S
        ih = pm.height() / ctx.S
        blur = cfg.mirror_blur
        if 0.0 < blur < 1.0:
            small = pm.scaled(
                max(1, int(iw * blur)), max(1, int(ih * blur)),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            draw_pm = small.scaled(
                iw, ih, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            draw_pm = pm.scaled(
                iw, ih, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        hs_x = ctx._cursor_hs[0] / ctx.S
        hs_y = ctx._cursor_hs[1] / ctx.S

        p.save()
        p.setClipPath(path)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.translate(px, py)
        # 变换链（后调用先作用于顶点）：
        # rotate(t)→scale(scale_t,-scale_n)→rotate(-t) = 关于切线镜像+缩放
        t_deg = math.degrees(ang) + 90.0
        p.rotate(t_deg)
        p.scale(scale, -scale)
        p.rotate(-t_deg)
        p.setOpacity(cfg.mirror_base_alpha * alpha_mul)
        p.drawPixmap(-hs_x, -hs_y, draw_pm)
        p.restore()

    # ---------- Liquid Glass 边缘光 ----------
    def draw_glass_edge(self, p, ctx):
        """沿实时身体轮廓画两层描边：外层宽淡冷光晕 + 内层窄亮白高光。
        描的是 build_body_path 的 path，水滴/压扁/拉长/膜变形时自动适配。"""
        cfg = self.cfg
        path = build_body_path(ctx)
        p.setBrush(Qt.NoBrush)
        # 外层：宽而淡，模拟玻璃厚度与边缘折射光晕
        cr, cg, cb = cfg.glass_edge_color
        pen_out = QPen(QColor(cr, cg, cb, cfg.glass_edge_alpha_out))
        pen_out.setWidthF(cfg.glass_edge_width_out)
        pen_out.setJoinStyle(Qt.RoundJoin)
        pen_out.setCapStyle(Qt.RoundCap)
        p.setPen(pen_out)
        p.drawPath(path)
        # 内层：窄而亮，边缘镜面高光
        ir, ig, ib = cfg.glass_edge_color_in
        pen_in = QPen(QColor(ir, ig, ib, cfg.glass_edge_alpha_in))
        pen_in.setWidthF(cfg.glass_edge_width_in)
        pen_in.setJoinStyle(Qt.RoundJoin)
        pen_in.setCapStyle(Qt.RoundCap)
        p.setPen(pen_in)
        p.drawPath(path)

    # ---------- Liquid Glass 镜面高光 ----------
    def draw_specular(self, p, ctx):
        """顶部环境光高光斑：白色径向渐变椭圆，clip 在身体轮廓内。
        位置在身体上半部；水滴状态落在质心上方（肩部），粘墙时被轮廓裁切。"""
        cfg = self.cfg
        path = build_body_path(ctx)
        p.save()
        p.setClipPath(path)
        sx = ctx.body_cx
        sy = ctx.body_cy - ctx.R * cfg.specular_y_offset
        rx = ctx.R * cfg.specular_rx_mul
        ry = ctx.R * cfg.specular_ry_mul
        grad = QRadialGradient(sx, sy, rx)
        a = cfg.specular_alpha
        grad.setColorAt(0.0, QColor(255, 255, 255, a))
        grad.setColorAt(cfg.specular_mid_stop,
                        QColor(255, 255, 255, int(a * cfg.specular_mid_alpha_ratio)))
        grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(sx, sy), rx, ry)
        p.restore()

    # ---------- 涟漪 ----------
    def draw_ripples(self, p, ctx):
        cfg = self.cfg
        p.save()
        p.setBrush(Qt.NoBrush)
        cr, cg, cb = cfg.ripple_color
        for x, y, r, a in ctx.ripples:
            pen = QPen(QColor(cr, cg, cb, int(a)))
            pen.setWidth(1)
            p.setPen(pen)
            p.drawEllipse(QPointF(x, y), r, r)
        p.restore()

    # ---------- 眼睛 ----------
    def draw_eyes(self, p, ctx):
        """按 ctx.expression 分发眼睛形状。
        位置（_eye_lx/ly、_eye_rx/ry）已由 finalize_eyes 算好并钳制在 body path
        内，这里只决定形状。normal/hollow 轴对齐、不随 _eye_rot 旋转（见 DEV §9.4）；
        squeeze 为对角倾斜 V 形，左右镜像各转 ±20°。
        """
        cfg = self.cfg
        eye_r = cfg.eye_r_screen / ctx.S
        eye_r_y = eye_r + cfg.eye_r_y_extra_screen / ctx.S
        color = QColor(cfg.eye_color)
        expr = getattr(ctx, 'expression', None) or EXPR_NORMAL
        if expr == EXPR_SQUEEZE:
            self._draw_eye_squeeze(p, ctx, eye_r, eye_r_y, color)
        elif expr == EXPR_HOLLOW:
            self._draw_eye_hollow(p, ctx, eye_r, eye_r_y, color)
        else:
            self._draw_eye_normal(p, ctx, eye_r, eye_r_y, color)

    def _draw_eye_normal(self, p, ctx, eye_r, eye_r_y, color):
        """默认实心椭圆。"""
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(ctx._eye_lx, ctx._eye_ly), eye_r, eye_r_y)
        p.drawEllipse(QPointF(ctx._eye_rx, ctx._eye_ry), eye_r, eye_r_y)

    def _draw_eye_squeeze(self, p, ctx, eye_r, eye_r_y, color):
        """对角眯眼：每只眼是两条线段在鼻侧汇合成尖的 V 形，整体倾斜 20°。
        左眼顺时针转 +20°、右眼逆时针转 -20°（镜像对称），外眼角上扬呈 ∕ ╲。
        用粗笔画折线（RoundCap/RoundJoin）得到圆润的角形。"""
        pen = QPen(color)
        pen.setWidthF(eye_r * ctx.cfg.eye_squeeze_stroke_ratio)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        tilt = 20.0  # 对角倾斜角（度）
        # 左眼 < ：尖在右（鼻侧），上下端向左张开；顺时针转 20°
        lx, ly = ctx._eye_lx, ctx._eye_ly
        p.save()
        p.translate(lx, ly)
        p.rotate(tilt)
        path_l = QPainterPath()
        path_l.moveTo(-eye_r, -eye_r_y)
        path_l.lineTo(eye_r, 0.0)
        path_l.lineTo(-eye_r, eye_r_y)
        p.drawPath(path_l)
        p.restore()
        # 右眼 > ：尖在左（鼻侧），上下端向右张开；逆时针转 20°（镜像）
        rx, ry = ctx._eye_rx, ctx._eye_ry
        p.save()
        p.translate(rx, ry)
        p.rotate(-tilt)
        path_r = QPainterPath()
        path_r.moveTo(eye_r, -eye_r_y)
        path_r.lineTo(-eye_r, 0.0)
        path_r.lineTo(eye_r, eye_r_y)
        p.drawPath(path_r)
        p.restore()

    def _draw_eye_hollow(self, p, ctx, eye_r, eye_r_y, color):
        """空心椭圆：外椭圆挖去内椭圆（内轴=外轴×eye_hollow_ratio），
        OddEvenFill 成圆环，内孔透明露出身体/折射。"""
        ratio = ctx.cfg.eye_hollow_ratio
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for ex, ey in ((ctx._eye_lx, ctx._eye_ly),
                       (ctx._eye_rx, ctx._eye_ry)):
            path = QPainterPath()
            path.addEllipse(QPointF(ex, ey), eye_r, eye_r_y)
            path.addEllipse(QPointF(ex, ey), eye_r * ratio, eye_r_y * ratio)
            p.drawPath(path)
