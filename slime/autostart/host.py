"""脚本随主程序自启动的调度宿主（Layer2，唯一碰 Qt 的地方）。

职责边界（刻意拆开，避免主窗口/本模块长成上帝文件）：

* :mod:`slime.script.autostart_decl` —— 解析脚本 ``pyproject.toml`` 声明（引擎侧）；
* :mod:`slime.autostart.state`       —— ``_autostart.json`` 勾选状态持久化；
* :mod:`slime.autostart.menu`        —— 「设置 → 开机自启动」子菜单的纯数据组装；
* 本模块                             —— 延迟调度、启停编排、退出收尾。

脚本引擎经 ``ctx.script_mgr`` 鸭子调用，不 import ``slime.script``；
菜单刷新经 ``ctx.request_script_menu_refresh``（Qt 信号在主窗口），本模块
不持有 QObject 信号、不长期持有 ctx。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QTimer

from .boot import STATUS_DISABLED, STATUS_ENABLED, STATUS_STALE, SystemBootManager
from .menu import build_menu as build_autostart_menu
from .menu import build_script_menu as build_autostart_script_menu
from .state import AutostartStateStore

if TYPE_CHECKING:  # 运行时不导入，避免与组合根形成环
    from slime_ball import SlimeBall

    from ..config import SlimeConfig

logger = logging.getLogger(__name__)

# 单个脚本的延迟上限：与全局配置 0~60 秒保持一致，防止 int/QTimer 溢出
MAX_DELAY_SECONDS = 60.0

# 退出收尾的 stop 钩子总预算（秒）：超时未结束的脚本记 warning 后继续退出，
# 不允许单个卡死钩子把窗口关闭拖垮（AUD2-13）。
STOP_BUDGET_SECONDS = 5.0


class AutostartHost:
    """自启动注册表的运行期宿主：延迟拉起、手动启停、退出收尾。"""

    def __init__(self, cfg: "SlimeConfig", config_dir: Path | str, boot: SystemBootManager | None = None) -> None:
        self.cfg: "SlimeConfig" = cfg
        self.state: AutostartStateStore = AutostartStateStore(Path(config_dir) / "_autostart.json")
        # 主程序本体的系统级开机启动（Windows 登录项，与脚本勾选状态无关）
        self.boot: SystemBootManager = boot if boot is not None else SystemBootManager()
        # 本次进程内由自启动拉起的脚本（不持久化；手动启停不混入）
        self._started: Set[str] = set()
        self._started_lock = threading.RLock()
        # 正在提交/执行启动动作的脚本；此窗口内请求停止则排队，等启动完成
        # 再提交 stop，避免 start/stop 两个不同防重入键并发。
        self._starting: Set[str] = set()
        self._pending_stops: Set[str] = set()
        # 每个脚本一个可取消的 QTimer；窗口关闭/重载时必须停掉，不能依赖
        # QTimer.singleShot 的“排队后不可撤销”行为。
        self._timers: Dict[str, QTimer] = {}
        self._closing = False
        # 退出/全量重载递增全局 epoch；单脚本重载只递增该脚本 epoch。
        # 旧启动/停止动作的完成回调不得再改新状态，也不能误伤其他脚本。
        self._state_epoch = 0
        self._script_epochs: Dict[str, int] = {}

    # ------------------------------------------------------------------
    # 启动调度
    # ------------------------------------------------------------------
    def schedule_startup(self, ctx: "SlimeBall", *, skip_no_stop: bool = False) -> None:
        """主窗口构造完成后调用：按脚本声明/全局延迟排队拉起。

        每个脚本一个可取消的 ``QTimer``，互不阻塞；到点后仍在 __init__ 之后
        的事件循环里执行，不会拖慢悬浮球首帧。脚本缺失/异常/未勾选直接跳过。

        ``skip_no_stop`` 供“刷新脚本列表”使用：没有停止入口的脚本无法安全
        重启，刷新后先跳过，避免旧监听未停、新实例又占同一端口。
        """
        if self._closing:
            return
        for item in ctx.script_mgr.get_autostart_items():
            sid = item["script_id"]
            if item.get("broken") or item.get("error"):
                continue
            if not self.state.is_enabled(sid, bool(item.get("default_enabled"))):
                continue
            if skip_no_stop and item.get("start_kind") and not item.get("stop_kind"):
                logger.warning("[autostart] 刷新后跳过 %s：声明了启动但没有停止入口，旧服务可能仍在运行", sid)
                continue
            delay_ms = int(self._delay_seconds(item) * 1000)
            self._schedule_timer(ctx, sid, delay_ms)
            logger.info("[autostart] 已排队：%s（延迟 %.1fs）", sid, delay_ms / 1000)

    def _delay_seconds(self, item: dict) -> float:
        """脚本级延迟钳位到 0~60 秒，非法值回退全局配置。"""
        delay = item.get("delay")
        if delay is None:
            delay = self.cfg.autostart_delay_seconds
        try:
            if isinstance(delay, bool):
                raise TypeError("布尔值不是延迟秒数")
            delay_s = float(delay)
            if not math.isfinite(delay_s):
                raise ValueError("延迟必须是有限数字")
        except (TypeError, ValueError):
            try:
                delay_s = float(self.cfg.autostart_delay_seconds)
            except (TypeError, ValueError):
                delay_s = 2.0
        return min(MAX_DELAY_SECONDS, max(0.0, delay_s))

    def _schedule_timer(self, ctx: "SlimeBall", script_id: str, delay_ms: int) -> None:
        """创建/替换某脚本的单次定时器；同脚本重复排队时旧定时器被取消。"""
        if self._closing:
            return
        self._cancel_timer(script_id)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda s=script_id: self._on_timer(ctx, s))
        self._timers[script_id] = timer
        timer.start(max(0, int(delay_ms)))

    def _on_timer(self, ctx: "SlimeBall", script_id: str) -> None:
        """到点回调：先移除定时器，再核对关闭/勾选/脚本状态。"""
        timer = self._timers.pop(script_id, None)
        if timer is not None:
            timer.deleteLater()
        if self._closing:
            return
        item = self._item(ctx, script_id)
        if item is None or item.get("broken") or item.get("error"):
            logger.warning("[autostart] 跳过 %s：脚本已不可用", script_id)
            return
        if not self.state.is_enabled(script_id, bool(item.get("default_enabled"))):
            logger.info("[autostart] 跳过 %s：延迟期间已被取消勾选", script_id)
            return
        self._start(ctx, script_id)

    def _cancel_timer(self, script_id: str) -> None:
        timer = self._timers.pop(script_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _cancel_all_timers(self) -> None:
        for script_id in list(self._timers):
            self._cancel_timer(script_id)

    # ------------------------------------------------------------------
    # 系统级开机启动（Slime 本体）
    # ------------------------------------------------------------------
    def system_boot_status(self) -> str:
        """本体开机启动状态（unsupported/disabled/enabled/stale/error）。"""
        return self.boot.status()

    def system_boot_error(self) -> str:
        """最近一次开机启动注册失败的说明；空串=正常。"""
        return self.boot.last_error

    def toggle_system_boot(self, ctx: "SlimeBall") -> bool:
        """切换本体开机启动：已开→删值；未开/路径失效→写值（顺带修复）。"""
        status = self.boot.status()
        if status == STATUS_ENABLED:
            ok = self.boot.disable()
        elif status in (STATUS_DISABLED, STATUS_STALE):
            ok = self.boot.enable()
        else:
            ok = False
        if not ok:
            logger.warning("[boot] 开机启动切换失败（%s）：%s", status, self.boot.last_error or "未说明")
        self._refresh(ctx)
        return True

    # ------------------------------------------------------------------
    # 菜单/状态查询
    # ------------------------------------------------------------------
    def is_enabled(self, ctx: "SlimeBall", script_id: str) -> bool:
        """当前生效的「下次启动自动运行」开关（用户选择优先于声明默认）。"""
        item = self._item(ctx, script_id)
        default = bool(item.get("default_enabled")) if item else False
        return self.state.is_enabled(script_id, default)

    def is_started(self, script_id: str) -> bool:
        """本次进程内是否由自启动拉起（手动启动不记账）。"""
        with self._started_lock:
            return script_id in self._started

    # ------------------------------------------------------------------
    # 菜单回调
    # ------------------------------------------------------------------
    def toggle(self, ctx: "SlimeBall", script_id: str) -> bool:
        """切换「随主程序启动」：开启顺带立即拉起，关闭顺带停止。保持菜单打开。"""
        item = self._item(ctx, script_id)
        if item is None or item.get("broken") or item.get("error"):
            return True
        enabled = not self.state.is_enabled(script_id, bool(item.get("default_enabled")))
        self.state.set_enabled(script_id, enabled)
        self.state.save()
        if enabled:
            self._cancel_timer(script_id)  # 立即启动，取消尚未到点的旧计划
            self._start(ctx, script_id)
        else:
            self._cancel_timer(script_id)  # 延迟窗口内取消，不能再拉起
            self._stop(ctx, script_id)
        self._refresh(ctx)
        return True

    def start_once(self, ctx: "SlimeBall", script_id: str) -> bool:
        """「本次启动」：只拉起当前进程，不改持久化开关。保持菜单打开。"""
        self._cancel_timer(script_id)
        self._start(ctx, script_id)
        self._refresh(ctx)
        return True

    def stop(self, ctx: "SlimeBall", script_id: str) -> bool:
        """手动停止本次自启动拉起的脚本；未拉起时无动作。保持菜单打开。"""
        self._cancel_timer(script_id)
        self._stop(ctx, script_id)
        self._refresh(ctx)
        return True

    def run_script_action(self, ctx: "SlimeBall", script_id: str, action_id: str) -> bool:
        """执行脚本自定义自启菜单动作（后台线程池，防重入由引擎负责）。"""
        ctx.script_mgr.invoke_autostart_action(script_id, action_id, ctx)
        self._refresh(ctx)
        return True

    def note_external_action(self, ctx: "SlimeBall", script_id: str, action_id: str) -> None:
        """脚本任务页手动执行 stop_action 时，同步清掉自启记账。"""
        item = self._item(ctx, script_id)
        if item is None:
            return
        stop_action = str(item.get("stop_action", "") or "")
        stop_key = str(item.get("stop_kind", "") or "")
        if stop_key == "action" and action_id == stop_action:
            with self._started_lock:
                self._started.discard(script_id)

    def build_menu(self, ctx: "SlimeBall") -> List[Tuple[str, object]]:
        """构建「设置 → 开机自启动」子页面条目（纯数据，绘制归菜单内核）。"""
        return build_autostart_menu(self, ctx)

    def build_script_menu(self, ctx: "SlimeBall", script_id: str) -> List[Tuple[str, object]]:
        """构建某脚本的自定义自启菜单子页。"""
        return build_autostart_script_menu(self, ctx, script_id)

    def refresh(self, ctx: "SlimeBall") -> bool:
        """菜单内「刷新自启动列表」：重扫脚本目录并重建菜单。"""
        script_host = getattr(ctx, "script_host", None)
        reload_scripts = getattr(script_host, "reload_scripts", None)
        if callable(reload_scripts):
            try:
                reload_scripts(ctx)
            except Exception:  # noqa: BLE001 - 菜单回调不能把异常抛给 Qt
                logger.exception("[autostart] 刷新脚本列表失败")
        self._refresh(ctx)
        return True

    # ------------------------------------------------------------------
    # 脚本重载后的重新排队
    # ------------------------------------------------------------------
    def reset_after_reload(self, ctx: "SlimeBall", script_id: Optional[str] = None) -> None:
        """脚本被重载后同步内存态：全量刷新时重排所有勾选项，单脚本时只重排它。

        引擎在 ``unload_script`` 时已调用停止入口，因此这里的 ``_started``
        必须同步清掉，否则菜单会误显示“仍在运行”。全量刷新递增全局
        ``_state_epoch``、单脚本只递增该脚本 epoch，让对应旧完成回调失效。
        """
        if self._closing:
            return
        if script_id is None:
            self._state_epoch += 1
            self._cancel_all_timers()
            self._script_epochs.clear()
            with self._started_lock:
                self._started.clear()
                self._starting.clear()
                self._pending_stops.clear()
            self.schedule_startup(ctx, skip_no_stop=True)
            return
        self._script_epochs[script_id] = self._script_epochs.get(script_id, 0) + 1
        self._cancel_timer(script_id)
        with self._started_lock:
            self._started.discard(script_id)
            self._starting.discard(script_id)
            self._pending_stops.discard(script_id)
        item = self._item(ctx, script_id)
        if item is None or item.get("broken") or item.get("error"):
            return
        if not self.state.is_enabled(script_id, bool(item.get("default_enabled"))):
            return
        if item.get("start_kind") and not item.get("stop_kind"):
            logger.warning("[autostart] 刷新后不自动重启 %s：没有停止入口", script_id)
            return
        self._schedule_timer(ctx, script_id, 0)

    def forget(self, script_id: str) -> None:
        """删除脚本时移除其自启勾选记录并清理运行期状态。"""
        self.state.forget(script_id)
        self.state.save()
        self._cancel_timer(script_id)
        self._script_epochs.pop(script_id, None)
        with self._started_lock:
            self._started.discard(script_id)
            self._starting.discard(script_id)
            self._pending_stops.discard(script_id)

    # ------------------------------------------------------------------
    # 启停编排
    # ------------------------------------------------------------------
    def _start(self, ctx: "SlimeBall", script_id: str) -> None:
        item = self._item(ctx, script_id)
        if item is None or item.get("broken") or item.get("error"):
            return
        with self._started_lock:
            if script_id in self._started:
                return
        kind = item.get("start_kind", "")
        if kind not in ("hook", "action", "entry"):
            logger.warning("[autostart] %s 没有可用启动入口", script_id)
            return
        epoch = (self._state_epoch, self._script_epochs.get(script_id, 0))

        def done(ok: bool) -> None:
            # 完成回调在动作线程执行；只改集合，菜单刷新走 Qt 信号回主线程。
            if epoch != (self._state_epoch, self._script_epochs.get(script_id, 0)):
                return
            with self._started_lock:
                self._starting.discard(script_id)
                pending_stop = script_id in self._pending_stops
                self._pending_stops.discard(script_id)
                if not ok:
                    self._started.discard(script_id)
            self._refresh(ctx)
            if pending_stop:
                # 启动动作结束后才提交停止，保证同一脚本的启停不并发。
                self._stop(ctx, script_id)

        # 先记账再提交：动作可能极快完成，完成回调先于 invoke 返回。
        with self._started_lock:
            self._starting.add(script_id)
            self._started.add(script_id)
        try:
            accepted = ctx.script_mgr.invoke_autostart(script_id, ctx, "start", on_done=done)
        except Exception:  # noqa: BLE001 - 脚本引擎异常不能炸菜单
            with self._started_lock:
                self._starting.discard(script_id)
                self._pending_stops.discard(script_id)
                self._started.discard(script_id)
            logger.exception("[autostart] 提交启动 %s 失败", script_id)
            return
        if accepted:
            logger.info("[autostart] 已提交启动：%s（%s）", script_id, kind)
        else:
            with self._started_lock:
                self._starting.discard(script_id)
                self._pending_stops.discard(script_id)
                self._started.discard(script_id)
            logger.info("[autostart] 启动 %s 未提交（可能已在运行）", script_id)

    def _stop(self, ctx: "SlimeBall", script_id: str) -> None:
        with self._started_lock:
            if script_id not in self._started:
                return
            if script_id in self._starting:
                self._pending_stops.add(script_id)
                logger.info("[autostart] %s 启动尚未结束，停止已排队", script_id)
                return
        item = self._item(ctx, script_id)
        kind = item.get("stop_kind", "") if item else ""
        if kind not in ("hook", "action"):
            with self._started_lock:
                self._started.discard(script_id)
            logger.info("[autostart] 已停止：%s（无停止钩子）", script_id)
            return
        epoch = (self._state_epoch, self._script_epochs.get(script_id, 0))

        def done(ok: bool) -> None:
            if epoch != (self._state_epoch, self._script_epochs.get(script_id, 0)):
                return
            with self._started_lock:
                if ok:
                    self._started.discard(script_id)
                else:
                    # 停止失败：保留记账，菜单继续显示「停止」，允许重试。
                    self._started.add(script_id)
            self._refresh(ctx)

        try:
            accepted = ctx.script_mgr.invoke_autostart(script_id, ctx, "stop", on_done=done)
        except Exception:  # noqa: BLE001 - 停止提交异常不能炸菜单
            logger.exception("[autostart] 提交停止 %s 失败", script_id)
            return
        if not accepted:
            # stop 自己已在运行：保留记账，等原 stop 的完成回调收尾。
            logger.info("[autostart] %s 停止已在执行，保留当前标记", script_id)
            return
        logger.info("[autostart] 已提交停止：%s（%s）", script_id, kind)

    # ------------------------------------------------------------------
    # 退出收尾
    # ------------------------------------------------------------------
    def shutdown(self, ctx: "SlimeBall", budget: float = STOP_BUDGET_SECONDS) -> None:
        """退出前停掉由自启动拉起的服务（AUD2-13：后台线程 + 总超时预算）。

        只处理 hook/action 停止入口；没有停止能力的脚本随进程结束。
        每个钩子放到独立 daemon 线程并发启动，统一 ``deadline = monotonic()+budget``，
        逐个 join 剩余时间；超时未结束的记 warning（含 script_id）后继续退出，
        不抛异常、不无限阻塞。保留原位置参数调用：``shutdown(ctx)``。
        """
        self._state_epoch += 1
        self._closing = True
        self._cancel_all_timers()
        with self._started_lock:
            started = list(self._started)
            self._started.clear()
            self._starting.clear()
            self._pending_stops.clear()
        if not self.cfg.autostart_stop_on_exit:
            return

        eligible: list[str] = []
        for script_id in started:
            item = self._item(ctx, script_id)
            if item is None or item.get("stop_kind") not in ("hook", "action"):
                continue
            eligible.append(script_id)
        if not eligible:
            return

        deadline = time.monotonic() + max(0.0, float(budget))
        threads: list[tuple[str, threading.Thread]] = []

        def _run_stop(script_id: str) -> None:
            try:
                ctx.script_mgr.run_autostart_blocking(script_id, ctx, "stop")
                logger.info("[autostart] 退出时已停止：%s", script_id)
            except Exception:  # noqa: BLE001 - 退出链路不允许再抛
                logger.exception("[autostart] 退出停止 %s 失败", script_id)

        for script_id in eligible:
            thread = threading.Thread(target=_run_stop, args=(script_id,), daemon=True, name=f"slime-stop-{script_id}")
            thread.start()
            threads.append((script_id, thread))

        for script_id, thread in threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning("[autostart] 退出停止 %s 超时（预算已用尽），继续退出", script_id)
                continue
            thread.join(remaining)
            if thread.is_alive():
                logger.warning("[autostart] 退出停止 %s 超时（%.1fs 预算内未完成），继续退出", script_id, budget)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _item(self, ctx: "SlimeBall", script_id: str) -> Optional[dict]:
        for item in ctx.script_mgr.get_autostart_items():
            if item.get("script_id") == script_id:
                return item
        return None

    @staticmethod
    def _refresh(ctx: "SlimeBall") -> None:
        """线程安全地请主窗口重建菜单（当前页由 MenuModel 按标题路径恢复）。"""
        fn = getattr(ctx, "request_script_menu_refresh", None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                logger.debug("自启动菜单刷新失败", exc_info=True)
