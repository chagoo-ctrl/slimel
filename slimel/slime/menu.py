"""史莱姆本体变形菜单：圆形→圆角方形平滑形变，文字直接画在身体上。

视觉设计
--------
- MENU 状态下本体从圆形平滑变形为圆角矩形（shapes.py 按 menu_morph 插值顶点）。
- 眼睛移到上方居中，仍可跟踪指针。
- 面板无额外底色，直接使用身体的屏幕折射（lens）。
- 菜单项为纯文字：未选中暗色、选中亮色（无背景条）。
- 圆角矩形大小随菜单项数量自适应。

交互
----
- 右键切换开关；左键点击菜单项触发回调，点击外部关闭。
- 开/关有 0→1 的 morph 动画。
"""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QFont, QFontMetrics, QColor


class SlimeMenu:
    def __init__(self, cfg):
        self.cfg = cfg
        self.items = []          # 根页面 [(label, callback), ...]
        self.open_amount = 0.0   # 0=圆形, 1=完全展开为圆角矩形
        self.closing = False
        self.hover_index = -1
        # 子菜单页面栈：空列表=根页面，非空时栈顶为当前子页面 items
        self._page_stack = []
        # 系统默认字体（未来可替换为自定义字体）
        self._font = QFont()
        self._font.setPixelSize(int(cfg.menu_font_size_screen))
        self._fm = QFontMetrics(self._font)

    # ---------- 菜单项管理 ----------
    def add_item(self, label, callback):
        self.items.append((label, callback))

    def add_submenu(self, label, sub_items):
        """添加子菜单项。sub_items 是 [(label, callback), ...]。
        点击后进入子页面，子页面自动追加「← 返回」项。"""
        self.items.append((label, ('submenu', list(sub_items))))

    def clear(self):
        self.items.clear()
        self._page_stack.clear()

    def _visible_items(self):
        """当前页面显示的 items（根页面或子菜单页面）。"""
        if self._page_stack:
            return self._page_stack[-1]
        return self.items

    # ---------- 开关 ----------
    def open(self):
        self.closing = False

    def close(self):
        self.closing = True

    def is_active(self):
        return self.open_amount > 0.001

    def toggle(self):
        if self.is_active() and not self.closing:
            self.close()
        else:
            self.open()

    # ---------- 每帧更新 ----------
    def update(self, ctx, dt):
        ds = ctx.dt_scale
        speed = min(1.0, self.cfg.menu_anim_speed * ds)
        if self.closing:
            self.open_amount += (0.0 - self.open_amount) * speed
            if self.open_amount < self.cfg.menu_close_threshold:
                self.open_amount = 0.0
                self.closing = False
                self._page_stack.clear()  # 关闭后回到根页面
                # 直接恢复开菜单前的完整状态（粘滞/压扁等），避免先变回IDLE再吸附
                snap = getattr(ctx, '_menu_snapshot', {})
                if snap:
                    ctx.state = snap.get('state', ctx._prev_state)
                    ctx.stick_side = snap.get('stick_side')
                    ctx.stick_nx = snap.get('stick_nx', 0.0)
                    ctx.stick_ny = snap.get('stick_ny', 0.0)
                    ctx.squash = snap.get('squash', 0.0)
                    ctx.squash_v = snap.get('squash_v', 0.0)
                    ctx.stretch_amt = snap.get('stretch_amt', 0.0)
                else:
                    ctx.state = ctx._prev_state
        else:
            self.open_amount += (1.0 - self.open_amount) * speed
        # 悬停检测
        if self.open_amount > self.cfg.menu_hover_open_threshold:
            mx = (ctx._cursor_pos.x() - ctx.x()) / ctx.S
            my = (ctx._cursor_pos.y() - ctx.y()) / ctx.S
            self.hover_index = self._hit_test(ctx, mx, my)
        else:
            self.hover_index = -1

    # ---------- 目标尺寸计算（内部坐标） ----------
    def target_size(self, ctx):
        """返回圆角矩形目标 (half_w, half_h, corner_r)，内部坐标。"""
        S = ctx.S
        pad = self.cfg.menu_padding_screen / S
        item_h = self.cfg.menu_item_height_screen / S
        eye_dx = self.cfg.eye_dx_screen / S
        min_hw = self.cfg.menu_min_width_screen / S * 0.5
        max_text_w = 0
        for label, _ in self._visible_items():
            w = self._fm.horizontalAdvance(label) / S
            max_text_w = max(max_text_w, w)
        # 宽度：文字+padding，至少 min_width，至少容下双眼
        hw = max(max_text_w * 0.5 + pad, eye_dx + pad, min_hw)
        # 高度：眼睛区 + 菜单项 + 上下 padding
        hh = (item_h * self.cfg.menu_height_item_factor
               + len(self._visible_items()) * item_h * 0.5
               + pad * self.cfg.menu_height_pad_factor)
        return hw, hh, 0.0

    # ---------- 屏幕边缘避让 ----------
    def screen_offset(self, ctx):
        """菜单展开时为避免超出屏幕边缘，整体向屏幕内偏移 (ox, oy)（内部坐标）。
        偏移量随 open_amount 缩放：关闭时为 0，完全展开时达到目标偏移。
        距屏幕边缘保留 menu_screen_edge_margin（9012）的余量。"""
        S = ctx.S
        hw, hh, _ = self.target_size(ctx)
        margin = self.cfg.menu_screen_edge_margin
        # 球心在屏幕逻辑坐标中的位置
        sx = ctx.x() + ctx.cx * S
        sy = ctx.y() + ctx.cy * S
        sg = ctx.screen_geo
        ox_s = 0.0
        oy_s = 0.0
        if sx - hw * S < sg.left() + margin:
            ox_s = sg.left() + margin - (sx - hw * S)
        elif sx + hw * S > sg.right() - margin:
            ox_s = sg.right() - margin - (sx + hw * S)
        if sy - hh * S < sg.top() + margin:
            oy_s = sg.top() + margin - (sy - hh * S)
        elif sy + hh * S > sg.bottom() - margin:
            oy_s = sg.bottom() - margin - (sy + hh * S)
        return ox_s / S * self.open_amount, oy_s / S * self.open_amount

    def shape_center(self, ctx):
        """菜单形状的实际中心（内部坐标）= 球心 + 屏幕避让偏移。"""
        ox, oy = self.screen_offset(ctx)
        return ctx.cx + ox, ctx.cy + oy

    # ---------- 命中检测 ----------
    def _hit_test(self, ctx, mx, my):
        hw, hh, _ = self.target_size(ctx)
        cx, cy = self.shape_center(ctx)
        if abs(mx - cx) > hw or abs(my - cy) > hh:
            return -1
        S = ctx.S
        item_h = self.cfg.menu_item_height_screen / S
        eye_area = item_h * self.cfg.menu_eye_area_ratio
        top = cy - hh + eye_area
        rel_y = my - top
        if rel_y < 0:
            return -1
        idx = int(rel_y // item_h)
        if 0 <= idx < len(self._visible_items()):
            return idx
        return -1

    def hit_test_screen(self, ctx, sx, sy):
        mx = (sx - ctx.x()) / ctx.S
        my = (sy - ctx.y()) / ctx.S
        return self._hit_test(ctx, mx, my)

    # ---------- 点击处理 ----------
    def handle_click(self, ctx, gpos):
        if not self.is_active():
            return False
        idx = self.hit_test_screen(ctx, gpos.x(), gpos.y())
        if idx >= 0:
            visible = self._visible_items()
            label, cb = visible[idx]
            if isinstance(cb, tuple) and cb[0] == 'submenu':
                # 进入子菜单：追加「← 返回」项后压栈
                sub = list(cb[1]) + [('← 返回', ('back',))]
                self._page_stack.append(sub)
                self.hover_index = -1
                return True
            if isinstance(cb, tuple) and cb[0] == 'back':
                self._page_stack.pop()
                self.hover_index = -1
                return True
            self.close()
            if cb:
                cb()
            return True
        self.close()
        return True

    # ---------- 眼睛位置（内部坐标） ----------
    def eye_position(self, ctx):
        """返回眼睛基准位置 (ex, ey)，随 morph 从常态位置平滑插值到菜单位置。"""
        hw, hh, _ = self.target_size(ctx)
        sx, sy = self.shape_center(ctx)
        normal_y = ctx.body_cy - ctx.cfg.eye_y_offset_screen / ctx.S
        menu_y = sy - hh * self.cfg.menu_eye_y_ratio
        ey = normal_y + (menu_y - normal_y) * self.open_amount
        return sx, ey

    # ---------- 文字渲染（屏幕分辨率 painter） ----------
    def draw_text(self, painter, ctx):
        if self.open_amount <= 0.01:
            return
        amt = self.open_amount
        painter.save()
        painter.setFont(self._font)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        S = ctx.S
        pad = self.cfg.menu_padding_screen
        item_h = self.cfg.menu_item_height_screen
        hw, hh, _ = self.target_size(ctx)
        sx, sy = self.shape_center(ctx)
        # 文字从眼睛下方开始（眼睛在 hh*0.55 上方，留一个 item 高度给眼睛区）
        eye_area_s = item_h * self.cfg.menu_eye_area_ratio
        top_s = (sy - hh) * S + eye_area_s

        for i, (label, _) in enumerate(self._visible_items()):
            r = QRectF((sx - hw) * S, top_s + i * item_h,
                       hw * 2 * S, item_h)
            hovered = (i == self.hover_index)
            if hovered:
                hr, hg, hb = self.cfg.menu_text_color_hover
                text_color = QColor(hr, hg, hb, int(self.cfg.menu_text_alpha_hover * amt))
            else:
                nr, ng, nb = self.cfg.menu_text_color_normal
                text_color = QColor(nr, ng, nb, int(self.cfg.menu_text_alpha_normal * amt))
            painter.setPen(text_color)
            painter.drawText(r, Qt.AlignCenter, label)

        painter.restore()
