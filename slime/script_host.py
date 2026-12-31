"""脚本宿主 UI 协调层（ScriptMenuHost）——阶段一从 slime_ball 收编。

职责（只做「脚本引擎 -> 右键菜单条目 / pip 安装状态机」这层 UI 编排）：
- 把 ScriptManager 的菜单数据翻译成 ``(label, callback)`` 条目与动作子页；
- 缺依赖时的 pip 自动安装状态机：确认页 -> 只读安装中页 -> 结果页；
- 跨平台「打开脚本目录」。

边界（见《继续黑盒化整合计划》阶段一）：
- 本模块是 Layer2 协调层，刻意放在 ``slime/script/`` 包**之外**：它需要同时接
  脚本引擎（``slime.script``）与菜单 UI（经 ``ctx.menu`` 鸭子调用），而 script
  子包被护栏隔离、只许依赖 config，故协调层不能放进 script 包内。
- 它是架构护栏白名单中唯一允许 import ``slime.script`` 的主体模块；菜单操作
  一律经 ``ctx.menu`` 鸭子调用，不直接 import ``ui.menu.view``，避免硬耦合。
- 不持有 QObject 信号：``scriptMenuDirty`` 等信号留在 SlimeBall；需要整根刷新
  时调构造期注入的 ``build_root_items`` 回调，跨线程刷新仍由主窗口信号负责。
- host 不长期持有 ctx：菜单条目在 ``build_*`` 时用闭包绑定当次 ctx，安装器的
  信号槽同样以闭包携带 ctx，避免与主窗口形成双向引用。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer

from .script.installer import PipInstaller

if TYPE_CHECKING:  # 运行时不导入，仅供类型注解（与 menu_builder 同范式）
    from slime_ball import SlimeBall

    from .config import SlimeConfig

_logger = logging.getLogger(__name__)

# 菜单条目形态：(标签, 载荷)。载荷为无参回调；None 表示禁用/只读项；
# ('submenu', 子条目) 表示展开子页；('back',) 表示返回上一页。
MenuItem = Tuple[str, object]


def open_script_dir(script_dir: "str | os.PathLike[str]") -> None:
    """跨平台打开脚本目录，便于用户放入/编辑脚本（纯函数，不依赖 ctx）。"""
    path = str(script_dir)
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606 - Windows 资源管理器
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError as exc:
        _logger.error("打开脚本目录失败：%s", exc)


class ScriptMenuHost:
    """「脚本」子菜单与缺依赖安装状态机的 UI 编排宿主。

    Parameters
    ----------
    cfg:
        主配置（安装源、行数上限、成功停留时长等均从这里读）。
    build_root_items:
        无参回调，返回**完整根菜单条目**（设置 + 脚本 + 退出）。需要整根替换
        （toggle/action 后保持页面刷新、安装成功后重建）时调用它，保证与主窗口
        ``_build_menu`` 走同一份组装、不产生两套 root。
    """

    def __init__(self, cfg: "SlimeConfig", build_root_items: Callable[[], List[MenuItem]]) -> None:
        self.cfg = cfg
        self._build_root_items = build_root_items
        # 缺依赖自动安装：当前安装器 / 正在安装的脚本 / 滚动输出缓冲
        self._installer: Optional[PipInstaller] = None
        self._install_sid: Optional[str] = None
        self._install_lines: List[str] = []
        # installer 信号槽闭包（携带当次 ctx）；finished 时按同一引用 disconnect
        self._line_slot: Optional[Callable[[str], None]] = None
        self._finished_slot: Optional[Callable[[bool, str], None]] = None
        # 安装成功后「停留片刻再返回」的单次定时器（AUD2-8）：保存引用防 GC，
        # ctx 为 QObject 时挂为其子对象，ctx 销毁时一并作废。
        self._hold_timer: Optional[QTimer] = None

    # ------------------------------------------------------------------
    # 菜单条目构建
    # ------------------------------------------------------------------
    def build_script_menu(self, ctx: "SlimeBall") -> List[MenuItem]:
        """生成「脚本」子菜单的动态条目。"""
        items: List[MenuItem] = []
        for item in ctx.script_mgr.get_menu_items():
            sid = item["script_id"]
            label = item["label"]
            cb: object = None  # 回调可为 Callable 或 ("submenu", ...) 元组
            if item["broken"]:
                if self.cfg.script_install_enabled and item.get("missing_deps"):
                    # 缺依赖：点击进入「是否自动安装」确认页
                    cb = lambda x=sid: self.open_install_confirm(ctx, x)
                else:
                    # 其它加载期硬失败（导入错等）：点击只记录错误，刷新才可能恢复
                    cb = lambda x=sid: self.show_script_error(ctx, x)
            elif item["tripped"] or item["type"] == "brain":
                # 正常 brain 与运行期熔断（tripped）都走 toggle：
                # toggle 启用时会清除熔断状态，即「点击重启用」
                cb = lambda x=sid: self.toggle_script(ctx, x)
            elif item.get("custom_menu"):
                # 带自定义任务页的 tool 脚本：再展开一层动作子页面
                cb = ("submenu", self.build_action_items(ctx, sid))
            else:
                # 普通 tool：点击执行一次入口函数
                cb = lambda x=sid: self.run_script(ctx, x)
            items.append((label, cb))
        blocked = getattr(ctx.script_mgr, "blocked_scripts", None) or []
        if blocked:
            names = "、".join(sid for sid, _ in blocked[:3])
            more = f" 等 {len(blocked)} 个" if len(blocked) > 3 else ""
            items.append((f"⚠ 第三方脚本已禁用：{names}{more}（设置→脚本管理）", None))
        items.append(("— 刷新脚本列表", ctx._reload_scripts))
        items.append(("— 打开脚本目录", lambda: open_script_dir(ctx.script_mgr.script_dir)))
        return items

    def build_action_items(self, ctx: "SlimeBall", script_id: str) -> List[MenuItem]:
        """生成某脚本的自定义任务页条目（动态，运行中动作禁用并标注）。"""
        acts: List[MenuItem] = []
        for act in ctx.script_mgr.get_action_menu(script_id, ctx):
            aid = act["id"]
            if act.get("enabled", True):
                cb = lambda x=script_id, a=aid: self.script_action(ctx, x, a)
            else:
                cb = None  # 禁用项（如运行中）：点击无反应、不关闭菜单
            acts.append((act["label"], cb))
        return acts

    # ------------------------------------------------------------------
    # 脚本管理子页（设置 → 脚本管理）
    # ------------------------------------------------------------------
    def build_manage_menu(self, ctx: "SlimeBall") -> List[MenuItem]:
        """构建「设置 → 脚本管理」子页：全局开关 + 逐脚本管理入口。"""
        items: List[MenuItem] = [("— 运行权限（全局）", None)]
        allow = bool(getattr(ctx.script_mgr, "allow_third_party", False))
        mark = "✓" if allow else "○"
        tail = "开" if allow else "关（仅内置脚本）"
        items.append((f"{mark} 允许第三方脚本：{tail}", lambda: self.toggle_allow_third_party(ctx)))

        blocked = getattr(ctx.script_mgr, "blocked_scripts", None) or []
        if blocked:
            names = "、".join(sid for sid, _ in blocked[:3])
            more = f" 等 {len(blocked)} 个" if len(blocked) > 3 else ""
            items.append((f"⚠ 已拦截 {len(blocked)} 个第三方脚本：{names}{more}", None))

        items.append(("— 脚本列表（点开管理）", None))
        records = ctx.script_mgr.get_manage_items()
        if not records:
            items.append(("（没有脚本）", None))
        for item in records:
            sid = item["script_id"]
            name = item["name"]
            builtin = "内置" if item["builtin"] else "第三方"
            # 子页标题固定为「脚本·名称（内置/第三方 · type）」，不带 ✓/○/⚠
            # 状态前缀，保证 replace_root 按标题路径能逐字恢复本页（C3）。
            label = f"脚本·{name}（{builtin} · {item['type']}）"
            items.append((label, ("submenu", self.build_script_manage_items(ctx, sid))))
        items.append(("— 刷新脚本列表", ctx._reload_scripts))
        items.append(("— 打开脚本目录", lambda: open_script_dir(ctx.script_mgr.script_dir)))
        return items

    def build_script_manage_items(self, ctx: "SlimeBall", script_id: str) -> List[MenuItem]:
        """构建单个脚本的管理子页：状态 + 启停 + 删除。"""
        record = next((r for r in ctx.script_mgr.get_manage_items() if r["script_id"] == script_id), None)
        if record is None:
            return [("脚本不存在", None)]
        state = record["state"]
        if state == "disabled":
            status = "已禁用"
        elif state == "broken":
            status = f"异常：{record.get('error') or '加载失败'}"
        elif state == "tripped":
            status = "已熔断（可重新启用）"
        else:
            status = "启用中"
        items: List[MenuItem] = [(f"状态：{status}", None)]
        if state == "disabled":
            items.append(("✓ 启用脚本", lambda x=script_id: self.toggle_script_enabled(ctx, x)))
        else:
            items.append(("○ 禁用脚本", lambda x=script_id: self.toggle_script_enabled(ctx, x)))
        if record["can_delete"]:
            items.append(("🗑 删除脚本…", lambda x=script_id: self.open_delete_confirm(ctx, x)))
        else:
            items.append(("（内置脚本不可删除）", None))
        description = record.get("description")
        if description:
            items.append((description, None))
        return items

    # ------------------------------------------------------------------
    # 菜单回调
    # ------------------------------------------------------------------
    def script_action(self, ctx: "SlimeBall", script_id: str, action_id: str) -> bool:
        """菜单回调：后台执行脚本自定义动作，保持在任务页并即时刷新状态。"""
        accepted = ctx.script_mgr.invoke_action(script_id, action_id, ctx)
        if accepted:
            autostart = getattr(ctx, "autostart", None)
            note = getattr(autostart, "note_external_action", None)
            if callable(note):
                note(ctx, script_id, action_id)
        ctx.menu.replace_root(self._build_root_items())
        return True

    def run_script(self, ctx: "SlimeBall", script_id: str) -> None:
        """菜单回调：执行一次 tool 型脚本。"""
        if not ctx.script_mgr.run_tool(script_id, ctx):
            inst = ctx.script_mgr.get_script(script_id)
            _logger.warning("脚本 %s 运行失败：%s", script_id, inst.last_error if inst else "脚本不存在")

    def toggle_script(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：切换 brain 型脚本启用状态，原地刷新 ✓/○ 标记。
        返回 True 告知菜单保持打开并停留在「脚本」子菜单（开关型选项不关面板）。"""
        ctx.script_mgr.toggle_brain(script_id, ctx)
        ctx.menu.replace_root(self._build_root_items())
        return True

    def reload_scripts(self, ctx: "SlimeBall") -> None:
        """引擎层：重新扫描脚本目录。菜单的全量重建（回根页面）由主窗口薄壳
        ``_reload_scripts`` 在调用本方法后执行，保持与历史一致的刷新语义。"""
        ctx.script_mgr.reload_all(ctx=ctx)
        autostart = getattr(ctx, "autostart", None)
        if autostart is not None:
            autostart.reset_after_reload(ctx)

    def show_script_error(self, ctx: "SlimeBall", script_id: str) -> None:
        """菜单回调：脚本加载期硬失败时，仅记录其错误，不跳转页面。"""
        inst = ctx.script_mgr.get_script(script_id)
        if inst is not None:
            _logger.error("脚本 %s 当前不可用：%s", script_id, inst.last_error)

    # ------------------------------------------------------------------
    # 脚本管理回调（设置 → 脚本管理）
    # ------------------------------------------------------------------
    def toggle_allow_third_party(self, ctx: "SlimeBall") -> bool:
        """菜单回调：切换「允许第三方脚本」。开启走确认页，关闭直接生效。"""
        if getattr(ctx.script_mgr, "allow_third_party", False):
            return self._apply_allow_third_party(ctx, False)
        return self.open_allow_confirm(ctx)

    def open_allow_confirm(self, ctx: "SlimeBall") -> bool:
        """菜单回调：开启第三方脚本前的风险确认页（保持菜单打开）。"""
        blocked = getattr(ctx.script_mgr, "blocked_scripts", None) or []
        names = "、".join(sid for sid, _ in blocked)
        items: List[MenuItem] = [
            ("⚠ 第三方脚本将以完整权限在主进程内运行", None),
            ("（无沙箱，等同主程序全权限）", None),
            ("请只开启来源可信的脚本", None),
            ("", None),
        ]
        if names:
            items.append((f"将被加载的第三方脚本：{names}", None))
        items.append(("✓ 确认开启", lambda: self._apply_allow_third_party(ctx, True)))
        items.append(("✗ 取消", ("back",)))
        ctx.menu.goto_page("开启第三方脚本", items, add_back=False)
        return True

    def _apply_allow_third_party(self, ctx: "SlimeBall", enabled: bool) -> bool:
        """落地 14012 开关；主窗口接缝负责落盘 + 重载 + 刷新菜单。"""
        setter = getattr(ctx, "_set_allow_third_party", None)
        if not callable(setter):
            _logger.error("SlimeBall 缺少 _set_allow_third_party 接缝")
            return False
        setter(enabled)
        return True

    def toggle_script_enabled(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：切换脚本启用/禁用，刷新根菜单并保持当前子页。"""
        mgr = ctx.script_mgr
        record = next((r for r in mgr.get_manage_items() if r["script_id"] == script_id), None)
        if record is None:
            return True
        if record["state"] == "disabled":
            mgr.enable_script(script_id, ctx=ctx)
        else:
            mgr.disable_script(script_id, ctx=ctx)
        autostart = getattr(ctx, "autostart", None)
        if autostart is not None:
            autostart.reset_after_reload(ctx, script_id)
        ctx.menu.replace_root(self._build_root_items())
        return True

    def open_delete_confirm(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：删除脚本前的二次确认页。"""
        record = next((r for r in ctx.script_mgr.get_manage_items() if r["script_id"] == script_id), None)
        if record is None:
            return True
        path_str = str(record.get("path")) if record.get("path") else "（未知）"
        items: List[MenuItem] = [
            (f"⚠ 将永久删除脚本目录：{path_str}", None),
            ("同时清除其配置、设置编号、自启与禁用记录", None),
            ("此操作不可恢复", None),
            ("", None),
            ("✓ 确认删除", lambda x=script_id: self.do_delete(ctx, x)),
            ("✗ 取消", ("back",)),
        ]
        ctx.menu.goto_page(f"删除脚本·{record['name']}", items, add_back=False)
        return True

    def do_delete(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：执行删除；成功回管理页，失败原地展示原因。"""
        ok, reason = ctx.script_mgr.delete_script(script_id, ctx=ctx)
        if not ok:
            ctx.menu.replace_page("删除结果", [(f"✗ {reason}", None), ("← 返回", ("back",))], add_back=False)
            return True
        autostart = getattr(ctx, "autostart", None)
        if autostart is not None:
            autostart.forget(script_id)
        # 目录已删，重扫校正编号与菜单（该脚本不再被加载）
        ctx.script_mgr.load_all(ctx=ctx)
        if autostart is not None:
            autostart.reset_after_reload(ctx)
        ctx.menu.replace_root(self._build_root_items())
        return True

    # ------------------------------------------------------------------
    # 缺依赖自动安装（pip 状态机）
    # ------------------------------------------------------------------
    def open_install_confirm(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：从「脚本」页进入「是否安装运行库」确认页（保持菜单打开）。"""
        inst = ctx.script_mgr.get_script(script_id)
        if inst is None or not inst.missing_deps:
            self.show_script_error(ctx, script_id)
            return True
        missing = "、".join(inst.missing_deps)
        items: List[MenuItem] = [
            (f"缺少运行库：{missing}", None),
            ("将调用 pip 安装上述依赖", None),
            ("", None),
            ("✓ 是，开始安装", lambda x=script_id: self.start_install(ctx, x)),
            ("✗ 否，返回", ("back",)),
        ]
        ctx.menu.goto_page(f"安装依赖·{inst.name}", items, add_back=False)
        return True

    def start_install(self, ctx: "SlimeBall", script_id: str) -> bool:
        """菜单回调：启动后台 pip 安装，菜单切到只读「安装中」页 + 边缘忙碌波。"""
        # 同一时间只允许一个安装任务
        if self._installer is not None and self._installer.is_running():
            return True
        inst = ctx.script_mgr.get_script(script_id)
        if inst is None:
            return True
        # 安装该脚本声明的全部依赖（已满足的 pip 会自动跳过）
        deps = inst.dependencies or inst.missing_deps
        installer = PipInstaller(deps, ctx.cfg.pip_index_url, parent=ctx)
        self._installer = installer
        self._install_sid = script_id
        self._install_lines = []
        # 信号槽以闭包携带 ctx（host 非 QObject，callable 直连即可），保存引用
        # 以便 finished 时精确 disconnect。
        self._line_slot = lambda text: self.on_install_line(ctx, text)
        self._finished_slot = lambda ok, message: self.on_install_finished(ctx, ok, message)
        installer.line.connect(self._line_slot)
        installer.finished.connect(self._finished_slot)
        # 切到只读忙碌页（无返回项、禁悬停/点击），并启动边缘行波
        ctx.set_busy(True)
        ctx.menu.set_busy(True)
        self.render_install_page(ctx, [f"正在安装：{' '.join(installer.requirements)}", "启动 pip…"])
        installer.start()
        _logger.info("[script:%s] 开始自动安装依赖：%s", script_id, installer.requirements)
        return True

    def on_install_line(self, ctx: "SlimeBall", text: str) -> None:
        """pip 输出一行（已在主线程）：滚动保留最后 N 行并刷新只读页。"""
        self._install_lines.append(text)
        cap = max(2, int(self.cfg.busy_max_lines))
        if len(self._install_lines) > cap:
            self._install_lines = self._install_lines[-cap:]
        head = ["正在安装…"] + self._install_lines
        self.render_install_page(ctx, head)

    def render_install_page(self, ctx: "SlimeBall", lines: List[str]) -> None:
        """把当前输出渲染成只读忙碌页（全部 None 禁用项，无返回按钮）。"""
        items: List[MenuItem] = [(ln if ln else " ", None) for ln in lines]
        ctx.menu.replace_page("安装依赖", items, add_back=False)

    def cancel_install(self, ctx: "SlimeBall") -> None:
        """右键触发：取消正在进行的安装（终止 pip 子进程）。"""
        if self._installer is not None and self._installer.is_running():
            self._installer.cancel()
            _logger.info("[script:%s] 用户取消依赖安装", self._install_sid)

    def on_install_finished(self, ctx: "SlimeBall", ok: bool, message: str) -> None:
        """pip 结束回调（主线程）：退出忙碌态，成功重载脚本，失败给返回入口。"""
        sid = self._install_sid
        installer = self._installer
        self._installer = None
        self._install_sid = None
        ctx.set_busy(False)  # 边缘波缓出
        ctx.menu.set_busy(False)
        if installer is not None:
            try:
                if self._line_slot is not None:
                    installer.line.disconnect(self._line_slot)
                if self._finished_slot is not None:
                    installer.finished.disconnect(self._finished_slot)
            except (RuntimeError, TypeError):
                pass
        self._line_slot = None
        self._finished_slot = None
        if ok:
            # 重新加载该脚本（保留编号），刷新根菜单。replace_root 会按标题路径
            # 恢复栈：程序化的「安装依赖」页不是常驻子菜单，折叠后停在「脚本」页，
            # 再把结果页 goto 压到其上（栈=脚本/结果），pop 即可回到刷新后的脚本页。
            new_inst = ctx.script_mgr.reload_one(sid, ctx=ctx)
            autostart = getattr(ctx, "autostart", None)
            if autostart is not None:
                autostart.reset_after_reload(ctx, sid)
            ctx.menu.replace_root(self._build_root_items())
            if new_inst is None:
                # 脚本目录已被移除等极端情况
                ctx.menu.goto_page(
                    "安装结果",
                    [("⚠ 依赖已装，但未找到该脚本", None), ("可「刷新脚本列表」", None), ("← 返回", ("back",))],
                    add_back=False,
                )
            elif not new_inst.broken:
                # 干净恢复：成功页停留片刻后自动返回「脚本」页
                ctx.menu.goto_page("安装结果", [("✓ 安装完成，脚本已加载", None)], add_back=False)
                hold = max(0.0, float(self.cfg.install_success_hold)) * 1000
                self._schedule_back_to_script(ctx, hold)
            elif new_inst.missing_deps:
                ctx.menu.goto_page(
                    "安装结果",
                    [
                        ("✗ 仍缺少：" + "、".join(new_inst.missing_deps), None),
                        ("请检查 pip 输出后刷新", None),
                        ("← 返回", ("back",)),
                    ],
                    add_back=False,
                )
            else:
                ctx.menu.goto_page(
                    "安装结果",
                    [("⚠ 已安装但脚本仍异常", None), (new_inst.last_error or "", None), ("← 返回", ("back",))],
                    add_back=False,
                )
        else:
            # 失败/取消：未刷新根，栈仍是 脚本/安装依赖，原地换成结果页即可
            tail = self._install_lines[-3:]
            result: List[MenuItem] = [("✗ " + message, None)]
            result += [(ln, None) for ln in tail]
            result.append(("← 返回", ("back",)))
            ctx.menu.replace_page("安装结果", result, add_back=False)

    def _schedule_back_to_script(self, ctx: "SlimeBall", hold_ms: float) -> None:
        """绑定 receiver 的单次定时器（AUD2-8）：不再用无 receiver 的
        ``QTimer.singleShot``（窗口销毁后回调仍可能碰已删对象）。

        ``ctx`` 是 QObject 时挂为其子对象，随 ctx 销毁一并作废；同时由
        ``self._hold_timer`` 保存引用防 GC。重复进入时先停掉上一个未触发的定时器。
        """
        if self._hold_timer is not None:
            self._hold_timer.stop()
        parent = ctx if isinstance(ctx, QObject) else None
        timer = QTimer(parent)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.back_to_script_page(ctx))
        self._hold_timer = timer
        timer.start(max(0, int(hold_ms)))

    def back_to_script_page(self, ctx: "SlimeBall") -> None:
        """成功停留后：弹出结果页回到「脚本」子页面（栈结构：根/脚本/结果）。

        仅当栈顶仍是「安装结果」页才 pop：hold 期间用户已翻到别的页面时不误 pop。
        """
        menu_model = getattr(ctx.menu, "model", None)
        if menu_model is not None and menu_model.stack:
            top_title = menu_model.stack[-1][0]
            if top_title != "安装结果":
                _logger.debug("安装结果停留期间用户已翻页（栈顶 %r），不自动 pop", top_title)
                return
        ctx.menu.pop_page()
