"""球内表单控制器（阶段 1.2 从 slime_ball 外迁，只搬不改逻辑）。

职责（DEV §16 球内表单能力）：
- 脚本后台 worker 线程经 ``request_table / request_input`` 请求主线程弹表单，
  跨线程同步（Signal 排队 + ``threading.Event`` 阻塞；主线程同步调用走
  ``QEventLoop``，避免自死锁）；
- 球内表单（FormView）的打开 / 确认 / 取消 / 关闭动画收尾生命周期；
- 单个复用的 ``QLineEdit`` 覆盖层（创建、聚焦、提交、逐帧对齐焦点格）；
- 鼠标 / 键盘 / 滚轮 / eventFilter 命中分流；
- 原生 ``QDialog`` 兜底表格框（form_in_slime=False 或球内表单异常时）。

设计约束：
- 普通类（不继承 QObject），Qt Signal（scriptTablePrompt）仍留在主窗口，
  由主窗口 connect 到 :meth:`on_table_prompt`；
- QLineEdit 的 parent 是主窗口（host），事件过滤器也装在主窗口上，主窗口
  的 eventFilter 再委托回本控制器；
- 对脚本契约不变：``request_table(title, columns, rows) -> list[dict] | None``、
  ``request_input(title, fields) -> dict | None`` 的名字 / 入参 / 返回不变。
"""
from __future__ import annotations

import logging
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QEvent, QEventLoop, QThread
from PySide6.QtWidgets import (
    QLineEdit, QDialog, QVBoxLayout, QDialogButtonBox, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
)

from ..states import MENU
from ..containers import menu_snapshot

if TYPE_CHECKING:
    from PySide6.QtGui import QPainter
    from PySide6.QtCore import QEvent, QKeyEvent, QWheelEvent
    from PySide6.QtWidgets import QWidget, QLineEdit
    from slime_ball import SlimeBall
    from .form_view import FormView

_logger = logging.getLogger(__name__)


class ScriptTableDialog(QDialog):
    """脚本请求的通用「可编辑表格确认框」（只在主线程创建/执行）。

    columns 为 ``[(key, 表头, kind)]``；kind='str' 列只读，'int'/'float' 列可编辑，
    确认时按类型转型，非法输入弹提示并阻止关闭。
    """

    def __init__(self, req: Any, parent: Optional["QWidget"] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(req.title)
        self._columns = list(req.columns)
        n_cols = len(self._columns)
        self.table = QTableWidget(len(req.rows), n_cols, self)
        self.table.setHorizontalHeaderLabels([h for _, h, _ in self._columns])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QTableWidget.DoubleClicked | QTableWidget.SelectedClicked
            | QTableWidget.EditKeyPressed)
        for r, row in enumerate(req.rows):
            for c, (key, _h, kind) in enumerate(self._columns):
                v = row.get(key, "")
                item = QTableWidgetItem("" if v is None else str(v))
                if kind == "str":                       # 只读列
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确认")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("请核对，可编辑数值列后点确认："))
        layout.addWidget(self.table)
        layout.addWidget(buttons)
        self.setMinimumWidth(380)

    def read_values(self) -> List[Dict[str, Any]]:
        """读出表格为 list[dict]；数值列非法时抛 ValueError。"""
        out = []
        for r in range(self.table.rowCount()):
            row = {}
            for c, (key, header, kind) in enumerate(self._columns):
                txt = self.table.item(r, c).text().strip()
                if kind == "int":
                    try:
                        row[key] = int(float(txt))
                    except (TypeError, ValueError):
                        raise ValueError(f"第 {r + 1} 行「{header}」需为整数，当前：{txt}")
                elif kind == "float":
                    try:
                        row[key] = round(float(txt), 2)
                    except (TypeError, ValueError):
                        raise ValueError(f"第 {r + 1} 行「{header}」需为数字，当前：{txt}")
                else:
                    row[key] = txt
            out.append(row)
        return out

    def _validate_and_accept(self) -> None:
        try:
            self.read_values()
        except ValueError as exc:
            QMessageBox.warning(self, "输入有误", str(exc))
            return
        self.accept()


class FormController:
    """球内表单控制器：host 为 SlimeBall，form_view 为复用的 FormView。"""

    def __init__(self, host: "SlimeBall", form_view: "FormView") -> None:
        self.h = host
        self.form = form_view
        # ---- 表单运行期状态（原 SlimeBall._form_* 字段）----
        self.req = None                 # 当前请求（None=无表单）
        self.editor = None              # 单个复用的 QLineEdit 覆盖层
        self.editor_cell = None         # 输入框当前对应 (row, col)
        self.local_loop = None          # 主线程同步调用时的局部事件循环
        self.opened_without_menu = False  # 表单是否是唯一面板（关闭后需恢复原状态）
        self.closing_panel = False      # 唯一面板正在播放收回动画

    def is_panel_active(self) -> bool:
        """表单是否应作为 active_panel（请求在途或收回动画未结束）。"""
        return self.req is not None or self.closing_panel

    # ==================================================================
    # 冻结的脚本宿主契约：request_table / request_input（名字/入参/返回不变）
    # ==================================================================
    def request_table(self, title: str, columns: List[Tuple[str,str,str]], rows: List[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
        """供脚本后台 worker 线程调用：在主线程弹模态表格，阻塞等待用户确认。

        :param title: 对话框标题
        :param columns: [(key, 表头, kind)]，kind 为 'str'（只读）/'int'/'float'（可编辑）
        :param rows: list[dict]，每行至少含各 key
        :return: 用户点「确认」→ 编辑后的 list[dict]（数值列已转型）；点「取消」→ None。
        """
        h = self.h
        req = SimpleNamespace(title=str(title), columns=list(columns),
                              rows=list(rows), event=threading.Event(),
                              result=None, _sync=False)
        # 已在主线程（测试/直接调用）则同步执行，避免 emit+wait 自死锁
        if QThread.currentThread() is h.thread():
            req._sync = True
            self.on_table_prompt(req)
        else:
            h.scriptTablePrompt.emit(req)   # 排队到主线程
            req.event.wait()                # worker 线程阻塞直到表单关闭
        return req.result

    def request_input(self, title: str, fields: List[Tuple[str,str,str]]) -> Optional[Dict[str, Any]]:
        """供脚本调用的「一行式」自定义输入（球内表单，复用 request_table）。

        :param title: 面板标题
        :param fields: [(key, 标签, kind, 默认值?)]，kind 为
                       'text'(自由文本，支持中文)/'int'/'float'/'str'(只读)
        :return: 用户确认 → {key: 值}（数值列已转型）；取消 → None。
        """
        columns = [(k, label, kind) for k, label, kind, *_ in fields]
        row = {}
        for f in fields:
            key = f[0]
            row[key] = f[3] if len(f) > 3 else ""
        res = self.request_table(title, columns, [row])
        if res is None:
            return None
        return res[0]

    def on_table_prompt(self, req: Any) -> None:
        """主线程槽：按配置选择球内表单或系统弹窗（务必只在 GUI 线程调用）。"""
        h = self.h
        if not h.cfg.ui.layout.form_in_slime:
            self._show_native_table_dialog(req)
            return
        try:
            self.open_in_slime_form(req)
            # 主线程同步调用（测试/brain 直接调）：开局部事件循环等用户操作，
            # 与模态对话框等价；worker 线程走的是排队信号，此处立即返回，
            # worker 自己阻塞在 req.event 上，主循环照常驱动表单。
            if getattr(req, "_sync", False):
                loop = QEventLoop()
                self.local_loop = loop
                loop.exec()
                self.local_loop = None
        except Exception:
            _logger.error("球内表单打开异常，回退系统弹窗", exc_info=True)
            self._teardown_form()
            self._show_native_table_dialog(req)

    def _show_native_table_dialog(self, req: Any) -> Optional[List[Dict[str, Any]]]:
        """系统原生表格弹窗（form_in_slime=False 或球内表单异常时的兜底）。"""
        try:
            dlg = ScriptTableDialog(req, self.h)
            if dlg.exec() == QDialog.Accepted:
                req.result = dlg.read_values()
            else:
                req.result = None
        except Exception:
            _logger.error("脚本表格确认框异常", exc_info=True)
            req.result = None
        finally:
            req.event.set()

    # ==================================================================
    # 球内表单生命周期
    # ==================================================================
    def open_in_slime_form(self, req: Any) -> None:
        h = self.h
        self.commit_editor()
        self.form.set_form(req.title, req.columns, req.rows)
        # 若菜单本就打开（跨越任务页常见），表单盖在其上、关闭后回到菜单；
        # 否则自行存快照进入 MENU，关闭后恢复原状态。
        self.opened_without_menu = not (h.state == MENU and h.menu.is_active())
        if self.opened_without_menu:
            h._menu_snapshot = menu_snapshot.capture(h)
            h.state = MENU
            h.menu.open_amount = 0.0  # 菜单本体不显示，仅表单驱动变形
        self.req = req
        self._ensure_editor()
        self._focus_cell(self.form.focus)

    def _resolve_form(self, result: Optional[List[Dict[str, Any]]]) -> None:
        """用户确认/取消后的统一收尾：写结果、解阻塞、交还面板。
        结果与阻塞立即完成（worker 不再等）；视觉上若表单是唯一面板，
        则让 FormView 自身播放圆角矩形收回动画，结束后恢复进入前状态。"""
        h = self.h
        req = self.req
        self.commit_editor()
        without_menu = self.opened_without_menu
        if req is not None:
            req.result = result
            req.event.set()
        if self.local_loop is not None:
            self.local_loop.quit()
        if without_menu:
            # 保持 active_panel 仍为表单直到关闭动画结束（finish_close_if_done 收尾）
            self.req = None
            self.closing_panel = True
            if self.editor is not None:
                self.editor.hide()
            self.form.close()
        else:
            # 菜单仍在下层：立即交还菜单，尺寸由菜单自身缓动平滑过渡
            self._teardown_form()

    def finish_close_if_done(self) -> None:
        """表单唯一面板的关闭动画结束后：恢复进入 MENU 前的状态（主窗口 _tick 调用）。"""
        h = self.h
        if not self.closing_panel:
            return
        if self.form.closing or self.form.open_amount > 0.001:
            return
        self.closing_panel = False
        snap = h._menu_snapshot
        menu_snapshot.apply(h, snap)
        menu_snapshot.clear(h)
        self.form.focus = None
        self.form.error = ""

    def _teardown_form(self) -> None:
        """隐藏输入框、解绑请求（active_panel 随即切回菜单）。"""
        self.req = None
        self.editor_cell = None
        if self.editor is not None:
            self.editor.hide()
        self.form.focus = None
        self.form.error = ""

    def confirm(self) -> None:
        self.commit_editor()
        try:
            values = self.form.read_values()
        except ValueError as exc:
            # 非法值：面板内红字提示、聚焦到出错格让用户就地修正，不关闭
            self.form.error = str(exc)
            self._focus_cell(self.form.focus)
            return
        self._resolve_form(values)

    def cancel(self) -> None:
        self._resolve_form(None)

    def press(self, gp: Any) -> None:
        """表单激活时的左键分流：确认/取消/点选可编辑格，其余吞掉。"""
        h = self.h
        if not h._hit_body(gp):
            return
        lm = h.mapFromGlobal(gp)
        mx, my = lm.x() / h.S, lm.y() / h.S
        hit = self.form.hit_test(h, mx, my)
        if hit == "confirm":
            self.confirm()
        elif hit == "cancel":
            self.cancel()
        elif isinstance(hit, tuple) and hit[0] == "cell":
            _, r, c = hit
            self.commit_editor()
            if self.form.is_editable(r, c):
                self._focus_cell((r, c))
            else:
                self.form.focus = None
                if self.editor is not None:
                    self.editor.hide()

    # ==================================================================
    # 单个复用 QLineEdit 覆盖层
    # ==================================================================
    def _ensure_editor(self) -> "QLineEdit":
        if self.editor is not None:
            return self.editor
        ed = QLineEdit(self.h)   # parent 为主窗口（接缝③）
        ed.setFrame(False)
        ed.setAlignment(Qt.AlignCenter)
        ed.hide()
        ed.installEventFilter(self.h)  # 事件过滤器装主窗口，再委托回本控制器
        # 半透明底 + 与菜单一致的字号/字体，尽量与自绘面板融合
        ed.setStyleSheet(
            "QLineEdit{background:rgba(255,255,255,46);"
            "border:1px solid rgba(180,215,255,180);border-radius:3px;"
            "color:white;selection-background-color:rgba(120,170,255,160);}")
        self.editor = ed
        self.editor_cell = None
        return ed

    def _focus_cell(self, cell: Optional[Tuple[int,int]]) -> None:
        if cell is None:
            return
        self.form.focus = cell
        ed = self._ensure_editor()
        ed.setText(self.form.cell_text(*cell))
        ed.setFont(self.form._font)
        ed.selectAll()
        self.editor_cell = cell
        self.position_editor()
        ed.show()
        ed.setFocus(Qt.MouseFocusReason)

    def commit_editor(self) -> None:
        """把 QLineEdit 当前文本写回模型（失焦/跳转/确认前调用）。"""
        if self.editor is not None and self.editor_cell is not None:
            r, c = self.editor_cell
            self.form.set_cell_text(r, c, self.editor.text())

    def position_editor(self) -> None:
        """每帧把输入框对齐到焦点格（面板在缓动，位置需持续跟随）。"""
        if self.editor is None or self.req is None:
            if self.editor is not None:
                self.editor.hide()
            return
        cell = self.form.focus
        if cell is None or cell != self.editor_cell:
            self.editor.hide()
            return
        rect = self.form.editor_rect_screen(self.h)
        if rect is None:
            self.editor.hide()
            return
        self.editor.setGeometry(int(rect.x()), int(rect.y()),
                                int(rect.width()), int(rect.height()))
        self.editor.raise_()

    # ==================================================================
    # 主窗口事件钩子：返回 True 表示已消费（主窗口不再向 super 转发）
    # ==================================================================
    def on_key_press(self, e: "QKeyEvent") -> bool:
        """表单激活时的兜底快捷键（输入框已聚焦时由 event_filter 处理）：
        Enter=确认、Esc=取消，覆盖全只读表或输入框未聚焦的情况。"""
        if self.req is not None:
            if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.confirm()
                return True
            if e.key() == Qt.Key_Escape:
                self.cancel()
                return True
        return False

    def on_wheel(self, e: "QWheelEvent") -> bool:
        """表单激活时滚轮翻数据行；返回 True 表示消费。"""
        if self.req is None:
            return False
        dy = e.angleDelta().y()
        if dy:
            self.commit_editor()
            self.form.wheel(1 if dy > 0 else -1)
            # 焦点格滚出可视区时隐藏输入框（模型值已提交）
            if self.form.focus is not None:
                r = self.form.focus[0]
                if not (self.form.scroll <= r <
                        self.form.scroll + self.form._visible_count()):
                    self.editor.hide()
                else:
                    self.editor_cell = self.form.focus
                    self.position_editor()
        return True

    def event_filter(self, obj: object, ev: "QEvent") -> bool:
        """表单输入框键盘：Enter 确认 / Esc 取消 / Tab·↑↓ 在可编辑格间跳转。
        返回 True 表示拦截；返回 False 交主窗口继续走 super().eventFilter。"""
        if obj is self.editor and self.req is not None:
            if ev.type() == QEvent.KeyPress:
                key = ev.key()
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self.confirm()
                    return True
                if key == Qt.Key_Escape:
                    self.cancel()
                    return True
                if key in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Down, Qt.Key_Up):
                    direction = -1 if key in (Qt.Key_Backtab, Qt.Key_Up) else 1
                    self.commit_editor()
                    nxt = self.form.move_focus(direction)
                    self._focus_cell(nxt)
                    return True
            elif ev.type() == QEvent.FocusOut:
                # 失焦先把文本存回模型（不关闭面板，便于再点回继续编辑）
                self.commit_editor()
        return False

    def paint(self, painter: "QPainter") -> None:
        """绘制球内表单并逐帧对齐输入框（主窗口 paintEvent 委托）。"""
        self.form.paint(painter, self.h)
        self.position_editor()

    # ---------- C7：屏幕分辨率叠加层自绘参与者（OverlayParticipant）----------
    def overlay_active(self, ctx) -> bool:
        """表单请求在途或收回动画未结束时占据叠加层（优先级高于菜单）。"""
        return self.is_panel_active()

    def overlay_paint(self, painter: "QPainter", ctx) -> None:
        """叠加层自绘入口：表单视图 + 复用输入框逐帧对齐（ctx 由宿主传入）。"""
        self.paint(painter)
