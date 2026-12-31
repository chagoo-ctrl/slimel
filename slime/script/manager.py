"""脚本系统总调度：扫描 / 加载 / 卸载 / 调用 / 熔断 / 菜单数据。

职责
----
1. 扫描 ``scripts/`` 目录，解析每个脚本包的 ``pyproject.toml`` 元数据；
2. 校验元数据、检查第三方依赖、分配设置编号、注册 SettingSpec、加载配置；
3. 用 importlib 动态导入脚本模块，构造 :class:`ScriptInstance`；
4. 提供 tool 型一次性触发（:meth:`run_tool`）与 brain 型每帧驻留
   （:meth:`update_brains`）两种调用方式，全部异常隔离；
5. brain 连续失败达到阈值自动**熔断**（``tripped``，运行期状态，菜单可
   直接重启用），加载期硬失败为 ``broken``（需刷新），二者语义分离；
6. 输出右键菜单所需的动态条目（:meth:`get_menu_items`）。

本模块**不直接持有 ctx**（避免与 SlimeBall 构造时序耦合），所有需要 ctx
的方法都由调用方（slime_ball）在调用时传入。

线程模型（AUD2-4 / AUD1-7）
--------------------------
- 自定义动作（``on_action`` / ``on_autostart_action``）与自启入口（hook/action）
  经 :meth:`_submit_background` 丢进动作线程池执行；这些线程在任务期间被标记为
  「脚本动作 worker」（见 :mod:`slime.script.thread_guard`）。
- worker 线程**禁止直接触碰菜单 / 表单 / 任何 Qt UI**：主线程专属入口经
  ``assert_main_thread`` 守卫，越线调用抛 ``ThreadAccessError``；需要主线程
  执行的逻辑统一走 ``ctx.call_on_main(fn)`` 排队。``request_table`` /
  ``request_input`` / ``request_script_menu_refresh`` 是允许的 worker 接缝。
- ``on_message`` 在消息总线 HTTP 线程执行（不经本模块线程池，不打 worker 标记）；
  brain ``update`` 与 ``on_load/on_enable/on_disable`` 钩子在主线程执行。
"""

import importlib
import importlib.util
import json
import logging
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

# Python 3.11+ 标准库 tomllib；3.10 回退到第三方 tomli
try:
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - 取决于解释器版本
    import tomli as tomllib  # type: ignore

from .autostart_decl import parse_autostart_decl
from .config_store import ScriptConfigStore
from .id_allocator import IDAllocationError, SettingIDAllocator
from .message_hub import MessageHub
from .registry import clear_all as clear_all_registry
from .registry import clear_script_settings, get_declared_defaults, register_script_settings, validate_settings_decl
from .thread_guard import GuardedCtx, clear_action_worker, is_action_worker, mark_action_worker

logger = logging.getLogger(__name__)

# brain 型脚本连续失败多少次后自动熔断
BRAIN_FAIL_THRESHOLD = 5

# 卸载/重载前等待该脚本在飞动作清空的超时（秒）；超时记 warning 后继续，不卡死主线程
ACTION_DRAIN_TIMEOUT = 5.0

# 合法 script_id：字母/数字/下划线/连字符
_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# 依赖声明开头的包名（去掉版本说明符）
_DEP_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+")
# requires_slimel 中的操作符与版本
_VER_RE = re.compile(r"\s*(>=|<=|==|!=|>|<|=)?\s*([0-9][0-9.]*[0-9])\s*$")
# 知情式敏感权限：声明为真时加载告警、菜单加标记（运行时不做沙箱拦截）。
# 脚本在主进程内 exec，等同完全信任：不做沙箱，故默认只加载内置脚本（AUD1-1）。
DANGER_PERMISSIONS = ("filesystem", "network", "subprocess")
# 随主程序发布的内置脚本 id。其余一律视为第三方：默认不加载（需 allow_third_party_scripts）。
BUILTIN_SCRIPT_IDS = frozenset({"emotion_cycle", "particle_burst"})

TYPE_TOOL = "tool"
TYPE_BRAIN = "brain"
VALID_TYPES = (TYPE_TOOL, TYPE_BRAIN)


class ScriptLoadError(RuntimeError):
    """脚本加载失败（元数据非法 / 入口缺失 / 导入异常等）。"""


@dataclass
class ScriptInstance:
    """单个脚本的运行时状态。"""

    script_id: str
    name: str
    description: str = ""
    type: str = TYPE_TOOL
    author: str = ""
    version: str = ""
    requires_slimel: str = ""
    entry_module: str = ""
    entry_func: str = "run"
    slot_size: int = 50  # 实际占用槽位 = max(声明槽位, 合法配置项数)
    base_id: int = 0
    path: Path | None = None
    module: object = None
    enabled: bool = False  # brain 型是否处于启用状态
    broken: bool = False  # 加载期硬失败（缺依赖/导入失败/入口缺失/编号失败），需刷新才可能恢复
    tripped: bool = False  # 运行期熔断（brain 连续失败达阈值），菜单可直接重启用
    fail_count: int = 0  # brain 连续失败计数
    last_error: str | None = None
    missing_deps: list = field(default_factory=list)
    dependencies: list = field(default_factory=list)  # pyproject 原始依赖声明（供自动安装）
    permissions: dict = field(default_factory=dict)
    settings_spec: list = field(default_factory=list)
    settings_decl: dict = field(default_factory=dict)  # 原始 settings 声明，编号变化时重建用
    has_on_load: bool = False
    has_on_enable: bool = False
    has_on_disable: bool = False
    # 自定义菜单（tool 型脚本可提供 get_menu/on_action，渲染成任务子页面）
    has_custom_menu: bool = False  # 模块提供 get_menu(ctx)
    has_on_action: bool = False  # 模块提供 on_action(ctx, action_id)
    running_actions: set = field(default_factory=set)  # 正在后台执行的 action_id（防重入）
    # 外部消息接收（MessageHub 通道，模块提供 on_message(ctx, channel, payload)）
    receive_channels: list = field(default_factory=list)
    has_on_message: bool = False
    # 随主程序自启动（pyproject [tool.slimel.script.autostart]；None=未登记）
    autostart: dict | None = None
    autostart_decl_raw: dict | None = None  # 原始声明，加载失败时仍可在自启页展示异常
    has_on_autostart: bool = False
    has_on_autostart_stop: bool = False
    has_on_autostart_menu: bool = False
    has_on_autostart_action: bool = False

    def claims_danger(self):
        """是否声明了任一知情式敏感权限。"""
        return any(bool(self.permissions.get(k)) for k in DANGER_PERMISSIONS)

    def menu_label(self):
        """生成菜单显示文字。"""
        if self.broken:
            if self.missing_deps:
                # 缺依赖：与代码异常区分，点击进入自动安装确认页
                return f"[缺依赖] {self.name}（{','.join(self.missing_deps)}）"
            reason = self.last_error or "不可用"
            return f"[异常] {self.name}（{reason}）"
        suffix = "［高权限］" if self.claims_danger() else ""
        if self.type == TYPE_BRAIN:
            if self.tripped:
                return f"[熔断] {self.name}（点击重启用）{suffix}"
            mark = "✓" if self.enabled else "○"
            return f"{mark} {self.name}{suffix}"
        if self.has_custom_menu and self.has_on_action:
            return f"▤ {self.name}{suffix}"  # 带任务子页
        return f"▷ {self.name}{suffix}"


class ScriptManager:
    def __init__(self, cfg, script_dir, config_dir, action_workers: int = 4, allow_third_party: bool = True):
        """
        参数
        ----
        cfg : SlimeConfig
            核心配置（只读引用，脚本通过 ctx.cfg 访问）。
        script_dir : Path|str
            用户脚本目录（每个子目录是一个脚本包）。
        config_dir : Path|str
            脚本配置 JSON 与编号状态文件存放目录。
        action_workers : int
            自定义动作线程池大小（P3-10），低配机器可调小。
        allow_third_party : bool
            是否加载非内置（第三方）脚本。脚本在主进程内 exec、无沙箱，
            因此主程序默认传 False（只加载内置脚本，AUD1-1）；直接构造
            ScriptManager 做测试时默认 True 以保持既有用例。
        """
        self.cfg = cfg
        self.script_dir = Path(script_dir)
        self.config_dir = Path(config_dir)
        self.script_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.allow_third_party = bool(allow_third_party)
        # 被信任边界拦下的第三方脚本 [(script_id, path)]，供菜单提示
        self.blocked_scripts: list = []

        self.allocator = SettingIDAllocator(self.config_dir / "_allocator.json")
        self.config_store = ScriptConfigStore(self.config_dir)
        self.scripts: dict = {}  # script_id -> ScriptInstance
        self.active_brains: list = []  # 启用中的 brain ScriptInstance（有序）
        # running_actions 跨线程访问锁（P1-2）：worker 线程 add/discard，
        # 主线程 get_action_menu 读取，统一用此锁保护
        self._actions_lock = threading.Lock()
        # 自定义菜单动作在后台线程执行，避免长任务（网络请求/轮询）卡住 Qt 主线程
        from concurrent.futures import ThreadPoolExecutor

        self._action_pool = ThreadPoolExecutor(max_workers=max(1, action_workers), thread_name_prefix="slimel-action")
        # 每个脚本一把生命周期锁：start/stop 即使 action id 不同，也不并发执行；
        # 任务页 start/stop 与自启动走同一把锁。RLock 允许同一线程重入（如 stop
        # 内部再调用一次幂等 stop）。
        self._lifecycle_locks: dict[str, threading.RLock] = {}
        self._lifecycle_locks_guard = threading.Lock()
        # 本地消息总线（外部程序/浏览器扩展 → 脚本 on_message），懒启动；
        # token 每安装随机生成并持久化在 config_dir（不进 git）。
        self.hub = MessageHub(token_file=self.config_dir / "_hub_token.json")
        # 用户禁用的脚本 id（「设置 → 脚本管理」持久化在 _disabled.json）：
        # 禁用=不导入、不进「脚本」菜单，但配置/编号/自启记录保留（重启用不漂）。
        self.disabled_ids: set = set()
        self.disabled_scripts: dict = {}  # script_id -> {name, type, path, builtin}
        self._load_disabled()

    def shutdown(self):
        """主程序退出时调用：关闭本地消息总线与后台动作线程池（不等待长任务）。"""
        try:
            self.hub.stop()
        except Exception:
            logger.debug("关闭消息总线失败", exc_info=True)
        try:
            self._action_pool.shutdown(wait=False)
        except Exception:
            logger.debug("关闭动作线程池失败", exc_info=True)

    # ==================== 生命周期 ====================
    def load_all(self, ctx=None):
        """扫描脚本目录并加载全部脚本。单个脚本失败不影响其他脚本。

        本方法幂等：调用时先卸载现存脚本（保留编号记录以稳定 base_id）、
        清空注册表后重新扫描，因此可重复调用，也直接用于「刷新」。
        元数据有效即登记（broken 脚本也保留编号，修复后刷新即可恢复原编号）；
        全部加载后以登记集合校正编号表，回收已删除脚本的编号。
        """
        # 绑定 ctx 供消息总线回调 on_message 使用；先卸载现存脚本
        if ctx is not None:
            self.hub.bind_ctx(ctx)
        # 先卸载现存脚本（reclaim_id=False：保留 allocations，使重装后编号稳定）
        for sid in list(self.scripts.keys()):
            self.unload_script(sid, reclaim_id=False, ctx=ctx)
        clear_all_registry()
        self.blocked_scripts = []
        self.disabled_scripts = {}

        candidate_dirs = self._scan_script_dirs()
        registered_ids = []
        slot_sizes = {}
        for script_path in candidate_dirs:
            # 已被用户禁用：不导入、不登记为可用脚本，只记录元信息供「脚本管理」
            # 展示（编号保留，见下方 rebuild 的 active 集合）。先解析 id 判断，
            # 避免对禁用脚本执行任何 import（导入=执行脚本代码）。
            meta, _raw = self._parse_pyproject(script_path)
            if meta is not None and meta["id"] in self.disabled_ids:
                self.disabled_scripts[meta["id"]] = {
                    "name": meta["name"],
                    "type": meta["type"],
                    "path": script_path,
                    "builtin": meta["id"] in BUILTIN_SCRIPT_IDS,
                }
                logger.info("[script:%s] 已被用户禁用，跳过加载", meta["id"])
                continue
            # 最后防线：单个脚本加载的任何未预期异常都不允许炸穿整个加载流程
            try:
                inst = self.load_script(script_path, ctx=ctx)
            except Exception:  # noqa: BLE001 - 兜底隔离，保证后续脚本继续加载
                logger.error("脚本 %s 加载时发生未预期异常，已跳过（不影响其他脚本）", script_path.name, exc_info=True)
                inst = None
            if inst is not None:
                registered_ids.append(inst.script_id)
                slot_sizes[inst.script_id] = inst.slot_size

        # 以「已加载 + 已禁用」集合为准校正分配表：已删除脚本的编号被回收，
        # 现存（含禁用）脚本尽量保留原 base_id（状态文件损坏时也在此自愈）。
        # 禁用只回收导入，不回收编号，故 disabled id 一并纳入 active 集合（C6）。
        retained_ids = registered_ids + [sid for sid in self.disabled_ids if sid not in registered_ids]
        if retained_ids:
            try:
                self.allocator.rebuild(retained_ids, slot_sizes)
            except IDAllocationError as exc:
                logger.error("编号表校正失败：%s", exc)
            # rebuild 后统一按最终 base_id 重新注册一遍设置项（register
            # 内部先清自身再追加，幂等）。不能只对「编号变化者」增量重建：
            # 编号自愈重排后，某脚本的旧编号可能已被另一脚本获得，增量按
            # id 清理会误删后者 Spec；统一重建使结果与处理顺序无关。
            for sid in registered_ids:
                inst = self.scripts[sid]
                new_base = self.allocator.get_base_id(sid)
                if new_base is None:
                    continue
                if new_base != inst.base_id:
                    logger.warning("[script:%s] 编号段由 %d 调整为 %d，重建设置项", sid, inst.base_id, new_base)
                    inst.base_id = new_base
                inst.settings_spec = register_script_settings(sid, new_base, inst.settings_decl)
        logger.info(
            "脚本加载完成：登记 %d 个（可用 %d，brain 启用 %d，禁用 %d）",
            len(registered_ids),
            sum(1 for s in self.scripts.values() if not s.broken),
            len(self.active_brains),
            len(self.disabled_scripts),
        )
        return registered_ids

    def load_script(self, script_path, ctx=None):
        """加载单个脚本。

        元数据合法即登记并返回 ScriptInstance（即使因缺依赖/导入失败而 broken，
        也会返回，便于菜单展示异常状态）；当元数据无法解析、ID 冲突、
        slot_size 非法时返回 None。
        """
        script_path = Path(script_path)
        meta, _raw = self._parse_pyproject(script_path)
        if meta is None:
            return None

        script_id = meta["id"]
        if script_id in self.scripts:
            logger.error("脚本 ID 冲突：%r 已被占用，拒绝加载 %s", script_id, script_path)
            return None

        # ---- 信任边界（AUD1-1）----
        # 非内置脚本 = 第三方：默认不导入（导入即 exec_module，等同给主程序全权限）。
        # 拒绝时绝不执行任何脚本代码，只登记给菜单提示。
        if script_id not in BUILTIN_SCRIPT_IDS and not self.allow_third_party:
            self.blocked_scripts.append((script_id, str(script_path)))
            logger.warning(
                "[script:%s] 第三方脚本已禁用（allow_third_party_scripts=false），未加载：%s",
                script_id,
                script_path,
            )
            return None

        # ---- 槽位需求：声明槽位与合法配置项数取大者（槽位只扩不缩）----
        try:
            declared_slot = int(meta.get("slot_size", self.allocator.DEFAULT_SLOT))
            if declared_slot <= 0:
                raise ValueError("slot_size 必须为正整数")
        except (TypeError, ValueError) as exc:
            logger.error("脚本 %s 的 slot_size=%r 非法（%s），拒绝加载", script_path.name, meta.get("slot_size"), exc)
            return None
        settings_decl = meta.get("settings", {})
        valid_count = len(validate_settings_decl(script_id, settings_decl, log_warnings=False))
        needed_slots = max(declared_slot, valid_count)

        # ---- 构造实例（先建对象，便于在 broken 状态下也能展示在菜单）----
        inst = ScriptInstance(
            script_id=script_id,
            name=meta.get("name", script_id),
            description=meta.get("description", ""),
            type=meta.get("type", TYPE_TOOL),
            author=meta.get("author", ""),
            version=meta.get("version", ""),
            requires_slimel=meta.get("requires_slimel", ""),
            entry_module=meta["entry_module"],
            entry_func=meta["entry_func"],
            slot_size=needed_slots,
            path=script_path,
            permissions=meta.get("permissions", {}),
            receive_channels=meta.get("receive_channels", []),
        )
        inst.autostart_decl_raw = meta.get("autostart")
        # 原始声明先挂上：即使后续编号分配失败，load_all 末尾统一重建时
        # 也能按真实声明注册（而非空声明）
        inst.settings_decl = settings_decl

        # ---- 主程序版本兼容检查（仅警告，不阻止加载）----
        ver_warn = self._check_version(inst.requires_slimel)
        if ver_warn:
            logger.warning("[script:%s] %s", script_id, ver_warn)

        # ---- 敏感权限知情告警（非强制，运行时不做沙箱拦截）----
        claimed = [k for k in DANGER_PERMISSIONS if bool(inst.permissions.get(k))]
        if claimed:
            logger.warning("[script:%s] 声明了敏感权限 %s（知情声明，请确认来源可信）", script_id, claimed)

        # ---- 保证编号容量：新分配 / 原地扩展 / 搬迁；随后再注册 Spec ----
        try:
            inst.base_id, relocated = self.allocator.ensure_capacity(script_id, needed_slots)
        except IDAllocationError as exc:
            self._mark_broken(inst, f"编号分配失败：{exc}")
            self.scripts[script_id] = inst
            return inst
        inst.settings_spec = register_script_settings(script_id, inst.base_id, settings_decl)
        if relocated:
            logger.warning("[script:%s] 槽位扩容后编号段搬迁至 %d，已按新编号重建设置项", script_id, inst.base_id)

        # ---- 加载用户配置，并用出厂默认值补全 ----
        self.config_store.load(script_id)
        defaults = get_declared_defaults(script_id)
        saved_meta = self.config_store.get_meta(script_id)
        init_meta = {
            "script_id": script_id,
            "base_id": inst.base_id,
            "enabled": saved_meta.get("enabled", False),
            "name": inst.name,
            "version": inst.version,
        }
        self.config_store.init_defaults(script_id, defaults, meta=init_meta)

        # ---- 依赖检查（只提示，不阻断；真正 import 失败由熔断兜底）----
        deps = meta.get("dependencies", [])
        inst.dependencies = list(deps)
        inst.missing_deps = self._check_dependencies(deps)
        if inst.missing_deps:
            self._mark_broken(inst, f"缺少依赖 {inst.missing_deps}，请先 pip install")
            self.scripts[script_id] = inst
            logger.error("[script:%s] 缺少第三方依赖：%s", script_id, inst.missing_deps)
            return inst

        # ---- 动态导入模块 ----
        try:
            inst.module = self._import_module(inst)
        except Exception as exc:
            self._mark_broken(inst, f"导入失败：{type(exc).__name__}: {exc}")
            self.scripts[script_id] = inst
            logger.error("[script:%s] 模块导入失败", script_id, exc_info=True)
            return inst

        # ---- 探测生命周期钩子与自定义菜单能力 ----
        inst.has_on_load = callable(getattr(inst.module, "on_load", None))
        inst.has_on_enable = callable(getattr(inst.module, "on_enable", None))
        inst.has_on_disable = callable(getattr(inst.module, "on_disable", None))
        inst.has_custom_menu = callable(getattr(inst.module, "get_menu", None))
        inst.has_on_action = callable(getattr(inst.module, "on_action", None))
        inst.has_on_message = callable(getattr(inst.module, "on_message", None))
        inst.has_on_autostart = callable(getattr(inst.module, "on_autostart", None))
        inst.has_on_autostart_stop = callable(getattr(inst.module, "on_autostart_stop", None))
        inst.has_on_autostart_menu = callable(getattr(inst.module, "get_autostart_menu", None))
        inst.has_on_autostart_action = callable(getattr(inst.module, "on_autostart_action", None))
        # 声明了接收通道却没有 on_message：告警但不阻断加载
        if inst.receive_channels and not inst.has_on_message:
            logger.warning(
                "[script:%s] 声明了接收通道 %s 但未实现 on_message，外部消息将被忽略", script_id, inst.receive_channels
            )

        # ---- 校验入口函数 ----
        # brain 必须有每帧入口（默认 update）；tool 可以走 on_action 自定义菜单，
        # 此时允许没有 run（纯任务页脚本）；两者皆无才判定为加载失败。
        entry = getattr(inst.module, inst.entry_func, None)
        if not callable(entry):
            if inst.type == TYPE_BRAIN or not inst.has_on_action:
                self._mark_broken(inst, f"入口函数 {inst.entry_module}:{inst.entry_func} 不存在或不可调用")
                self.scripts[script_id] = inst
                logger.error("[script:%s] %s", script_id, inst.last_error)
                return inst

        # ---- 解析自启动声明（缺失=不参与；声明有问题只告警，脚本仍可用）----
        inst.autostart = parse_autostart_decl(
            script_id,
            meta.get("autostart"),
            inst.type,
            has_on_autostart=inst.has_on_autostart,
            has_on_autostart_stop=inst.has_on_autostart_stop,
            has_on_autostart_menu=inst.has_on_autostart_menu,
            has_on_autostart_action=inst.has_on_autostart_action,
            has_on_action=inst.has_on_action,
            has_entry=callable(entry),
        )
        if inst.autostart is not None:
            for warning in inst.autostart.get("warnings", ()):
                logger.warning("[script:%s] autostart 声明：%s", script_id, warning)
            if inst.autostart.get("error"):
                logger.warning("[script:%s] 自启动不可用：%s", script_id, inst.autostart["error"])

        self.scripts[script_id] = inst

        # ---- 注册外部消息接收通道（MessageHub 懒启动监听）----
        if inst.receive_channels and inst.has_on_message:
            self.hub.register(
                script_id, inst.receive_channels, lambda c, ch, pl, _mod=inst.module: _mod.on_message(c, ch, pl)
            )

        # ---- 恢复上次启用状态（brain）----
        if inst.type == TYPE_BRAIN and saved_meta.get("enabled", False):
            self._activate_brain(inst, ctx)

        # ---- on_load 钩子 ----
        if inst.has_on_load and ctx is not None:
            self._safe_hook(inst, "on_load", ctx)

        logger.info(
            "已加载脚本：%s（id=%s, type=%s, base_id=%d, %d 项设置）",
            inst.name,
            script_id,
            inst.type,
            inst.base_id,
            len(inst.settings_spec),
        )
        return inst

    def unload_script(self, script_id, reclaim_id=True, ctx=None, drain_timeout: float = ACTION_DRAIN_TIMEOUT):
        """卸载脚本：停用 brain → on_disable → 落盘配置 → 移除模块 → 回收编号。

        配置 JSON 文件始终保留（回收策略 A）。
        ``drain_timeout``：卸载前等待在飞动作清空的超时（秒，AUD2-11），测试可缩短。
        """
        inst = self.scripts.pop(script_id, None)
        if inst is None:
            return
        # AUD2-11：先等在飞动作清空，再跑 on_disable / 自启 stop 钩子，
        # 避免普通 on_action 与卸载链路并发（超时后告警继续，不卡死主线程）。
        self._drain_running_actions(inst, timeout=drain_timeout)
        # 注销外部消息接收通道（最后一个脚本注销后 hub 自动停止监听）
        self.hub.unregister(script_id)
        # brain 先停用
        if inst in self.active_brains:
            self._deactivate_brain(inst, ctx)
        if inst.has_on_disable and ctx is not None and inst.module is not None:
            self._safe_hook(inst, "on_disable", ctx)
        # 卸载/刷新前先停自启动服务：否则旧模块的后台监听会继续占端口，
        # 重载后的新实例再启动就撞车（只对声明了停止入口的脚本生效）。
        if (
            ctx is not None
            and inst.module is not None
            and inst.autostart
            and inst.autostart.get("stop_kind") in ("hook", "action")
        ):
            try:
                callback = self._autostart_callable(inst, ctx, "stop")
                if callback is not None:
                    with self._lifecycle_lock(script_id):
                        callback()
                    logger.info("[script:%s] 卸载前已停止自启服务", script_id)
            except Exception:  # noqa: BLE001 - 卸载链路不允许再抛
                logger.error("[script:%s] 卸载前停止自启服务失败", script_id, exc_info=True)
        # 从 sys.modules 移除，释放模块
        pkg_unique = f"slimel_script_{script_id}"
        for mod_name in list(sys.modules):
            if mod_name == pkg_unique or mod_name.startswith(pkg_unique + "."):
                sys.modules.pop(mod_name, None)
        clear_script_settings(script_id)
        self.config_store.unload(script_id)
        if reclaim_id:
            self.allocator.reclaim(script_id)
        logger.info("已卸载脚本：%s（编号回收=%s）", script_id, reclaim_id)

    def reload_all(self, ctx=None):
        """刷新脚本列表（load_all 已幂等：先卸载再重扫，编号保持稳定）。"""
        return self.load_all(ctx=ctx)

    def reload_one(self, script_id, ctx=None):
        """只重载单个脚本（用于装完依赖后恢复），保留其编号槽位。
        返回重载后的 ScriptInstance；脚本已不存在/元数据非法时返回 None。"""
        old = self.scripts.get(script_id)
        if old is None or old.path is None:
            return None
        script_path = old.path
        # reclaim_id=False：保留 allocations，重装后编号不变
        self.unload_script(script_id, reclaim_id=False, ctx=ctx)
        try:
            inst = self.load_script(script_path, ctx=ctx)
        except Exception:  # noqa: BLE001 - 单脚本重载失败不炸主流程
            logger.error("脚本 %s 重载时发生未预期异常", script_id, exc_info=True)
            inst = None
        # 单脚本重载后校正一次编号表（rebuild 幂等，其余脚本编号尽量不动）
        ids, slots = [], {}
        for sid, s in self.scripts.items():
            ids.append(sid)
            slots[sid] = s.slot_size
        if ids:
            try:
                self.allocator.rebuild(ids, slots)
            except IDAllocationError as exc:
                logger.error("单脚本重载后编号校正失败：%s", exc)
        return inst

    # ==================== 执行 ====================
    def run_tool(self, script_id, ctx):
        """执行一次 tool 型脚本的入口函数。异常隔离，返回是否成功。"""
        inst = self.scripts.get(script_id)
        if inst is None:
            logger.error("run_tool：脚本 %r 不存在", script_id)
            return False
        if inst.type != TYPE_TOOL:
            logger.error("run_tool：%s 不是 tool 型脚本", script_id)
            return False
        if inst.broken or inst.module is None:
            logger.error("run_tool：%s 处于不可用状态（%s）", script_id, inst.last_error)
            return False
        try:
            getattr(inst.module, inst.entry_func)(ctx)
            return True
        except Exception as exc:
            inst.last_error = f"{type(exc).__name__}: {exc}"
            logger.error("[script:%s] tool 执行异常", script_id, exc_info=True)
            return False

    # ==================== 自定义菜单动作 ====================
    def get_action_menu(self, script_id, ctx):
        """调用脚本 ``get_menu(ctx)`` 取动态任务菜单项，规整为
        ``[{"id","label","enabled"}]``；异常隔离返回空列表。"""
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None or not inst.has_custom_menu:
            return []
        try:
            raw = inst.module.get_menu(ctx)
        except Exception:
            logger.error("[script:%s] get_menu 异常", script_id, exc_info=True)
            return []
        return self._normalize_actions(raw, inst)

    def _normalize_actions(self, raw, inst):
        """把脚本返回的多种菜单项形式统一为 dict 列表，并标注运行中状态。
        读取 running_actions 时持锁（P1-2），与 worker 线程的 add/discard 互斥。"""
        result: list = []
        if not raw:
            return result
        with self._actions_lock:
            running = set(inst.running_actions)  # 快照，避免遍历时被修改
        for item in raw:
            if isinstance(item, dict):
                aid = str(item.get("id", "")).strip()
                label = str(item.get("label", aid))
                enabled = bool(item.get("enabled", True))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                aid, label = str(item[0]).strip(), str(item[1])
                enabled = True
            elif isinstance(item, str):
                aid = label = item.strip()
            else:
                continue
            if not aid:
                continue
            if aid in running:
                label = f"⏳ {label}（运行中）"
                enabled = False
            result.append({"id": aid, "label": label, "enabled": enabled})
        return result

    # ==================== 随主程序自启动注册表 ====================
    def get_autostart_items(self):
        """返回全部声明了 ``[tool.slimel.script.autostart]`` 的脚本条目。

        数据契约（AutostartHost / 菜单层只读这个 dict，不碰 ScriptInstance）：
        script_id / name / type / broken / tripped / enabled / error /
        default_enabled / delay / start_kind / stop_kind / has_menu /
        has_action / running。
        加载失败但声明过自启的脚本也保留（菜单显示 [异常]），便于排查。
        """
        items = []
        for inst in sorted(self.scripts.values(), key=lambda s: s.name):
            spec = inst.autostart
            if spec is None:
                if not (inst.broken and inst.autostart_decl_raw):
                    continue
                spec = {
                    "enabled": False,
                    "start_kind": "",
                    "stop_kind": "",
                    "action": "",
                    "stop_action": "",
                    "has_menu": False,
                    "has_action": False,
                    "error": inst.last_error or "脚本不可用",
                    "delay": None,
                }
            start_key = spec.get("action", "") if spec.get("start_kind") == "action" else "@autostart:start"
            stop_key = spec.get("stop_action", "") if spec.get("stop_kind") == "action" else "@autostart:stop"
            with self._actions_lock:
                keys = {str(k) for k in inst.running_actions}
                running_start = bool(start_key) and start_key in keys
                running_stop = bool(stop_key) and stop_key in keys
                running = running_start or running_stop
            if running_start:
                running_phase = "start"
            elif running_stop:
                running_phase = "stop"
            else:
                running_phase = ""
            items.append(
                {
                    "script_id": inst.script_id,
                    "name": inst.name,
                    "type": inst.type,
                    "broken": bool(inst.broken),
                    "tripped": bool(inst.tripped),
                    "enabled": bool(inst.enabled),
                    "error": spec.get("error", ""),
                    "default_enabled": bool(spec.get("enabled", False)),
                    "delay": spec.get("delay"),
                    "start_kind": spec.get("start_kind", ""),
                    "stop_kind": spec.get("stop_kind", ""),
                    "action": spec.get("action", ""),
                    "stop_action": spec.get("stop_action", ""),
                    "has_menu": bool(spec.get("has_menu", False)),
                    "has_action": bool(spec.get("has_action", False)),
                    "running": running,
                    "running_phase": running_phase,
                }
            )
        return items

    def get_autostart_menu(self, script_id, ctx):
        """调用脚本 ``get_autostart_menu(ctx)``（可选），规整为动作列表。

        没实现 ``on_autostart_action`` 时全部置灰：只读展示，避免假按钮。
        """
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None or not inst.has_on_autostart_menu:
            return []
        try:
            raw = inst.module.get_autostart_menu(ctx)
        except Exception:
            logger.error("[script:%s] get_autostart_menu 异常", script_id, exc_info=True)
            return []
        result = self._normalize_actions(raw, inst)
        if not inst.has_on_autostart_action:
            for item in result:
                item["enabled"] = False
        return result

    def invoke_action(self, script_id, action_id, ctx):
        """后台线程执行脚本 ``on_action(ctx, action_id)``，立即返回不阻塞 UI。
        同一动作运行中则忽略（防重入）；开始/结束请求主程序刷新脚本菜单。"""
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None:
            logger.error("invoke_action：脚本 %r 不存在或未加载", script_id)
            return False
        if not inst.has_on_action:
            logger.error("invoke_action：%s 未实现 on_action", script_id)
            return False
        safe_ctx = GuardedCtx(ctx) if ctx is not None else ctx
        return self._submit_background(
            inst,
            safe_ctx,
            action_id,
            lambda: inst.module.on_action(safe_ctx, action_id),
            lifecycle=self._is_lifecycle_action(inst, action_id),
        )

    def invoke_autostart_action(self, script_id, action_id, ctx):
        """后台线程执行脚本自定义自启菜单的 ``on_autostart_action(ctx, aid)``。

        与任务菜单的 on_action 共用 running_actions 防重入：同一 id 在两边
        不会并发执行（脚本通常也是同一份底层状态）。
        """
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None:
            logger.error("invoke_autostart_action：脚本 %r 不存在或未加载", script_id)
            return False
        if not inst.has_on_autostart_action:
            logger.error("invoke_autostart_action：%s 未实现 on_autostart_action", script_id)
            return False
        safe_ctx = GuardedCtx(ctx) if ctx is not None else ctx
        return self._submit_background(
            inst, safe_ctx, action_id, lambda: inst.module.on_autostart_action(safe_ctx, action_id)
        )

    def invoke_autostart(self, script_id, ctx, phase="start", on_done=None):
        """后台线程执行自启动/停止入口（hook/action/entry），立即返回。

        ``phase``：``"start"`` 走 start_kind，``"stop"`` 走 stop_kind。
        只处理 hook/action/entry 三种显式入口；brain 的启用状态归脚本菜单，
        若 brain 需要启动期动作，应实现 on_autostart（即 hook 分支）。
        ``on_done(ok)`` 在动作线程的 finally 中调用，供宿主准确更新记账；
        不需要完成通知时省略。
        返回 False 表示没有可执行入口或已在运行。
        """
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None:
            logger.error("invoke_autostart：脚本 %r 不存在或未加载", script_id)
            return False
        safe_ctx = GuardedCtx(ctx) if ctx is not None else ctx
        callback = self._autostart_callable(inst, safe_ctx, phase)
        if callback is None:
            logger.warning("[script:%s] 自启动 %s 没有可执行入口", script_id, phase)
            return False
        # action 入口直接复用任务动作 id 作为防重入键：用户在任务页点「启动」
        # 与自启同时触发时，同一 on_action 不会并发执行；hook/entry 用专用键。
        spec = inst.autostart or {}
        kind = spec.get("start_kind" if phase == "start" else "stop_kind", "")
        if kind == "action":
            key = spec.get("action" if phase == "start" else "stop_action", "")
        else:
            key = ""
        key = key or f"@autostart:{phase}"
        return self._submit_background(inst, safe_ctx, key, callback, on_done=on_done, lifecycle=True)

    def run_autostart_blocking(self, script_id, ctx, phase="stop"):
        """同步执行自启动/停止入口（仅退出收尾用，避免线程池已关时丢停止）。"""
        inst = self.scripts.get(script_id)
        if inst is None or inst.module is None:
            return False
        callback = self._autostart_callable(inst, ctx, phase)
        if callback is None:
            return False
        with self._lifecycle_lock(script_id):
            callback()
        return True

    def _autostart_callable(self, inst, ctx, phase):
        """按已解析的 kind 返回无参可调用对象；无入口返回 None。"""
        spec = inst.autostart or {}
        kind = spec.get("start_kind" if phase == "start" else "stop_kind", "")
        module = inst.module
        if module is None:
            return None
        if kind == "hook":
            hook_name = "on_autostart" if phase == "start" else "on_autostart_stop"
            fn = getattr(module, hook_name, None)
            return (lambda: fn(ctx)) if callable(fn) else None
        if kind == "action":
            action_id = spec.get("action" if phase == "start" else "stop_action", "")
            fn = getattr(module, "on_action", None)
            if not action_id or not callable(fn):
                return None
            return lambda: fn(ctx, action_id)
        if kind == "entry":
            fn = getattr(module, inst.entry_func, None)
            return (lambda: fn(ctx)) if callable(fn) else None
        return None

    @staticmethod
    def _is_lifecycle_action(inst, action_id: str) -> bool:
        """任务页的 start/stop 动作也走脚本生命周期锁，避免与自启动并发。"""
        spec = inst.autostart or {}
        if not spec:
            return False
        return action_id in {spec.get("action", ""), spec.get("stop_action", "")}

    def _lifecycle_lock(self, script_id: str) -> threading.RLock:
        with self._lifecycle_locks_guard:
            lock = self._lifecycle_locks.get(script_id)
            if lock is None:
                lock = threading.RLock()
                self._lifecycle_locks[script_id] = lock
            return lock

    def _drain_running_actions(self, inst, timeout: float = ACTION_DRAIN_TIMEOUT) -> None:
        """卸载/重载前等待该脚本在飞动作清空（AUD2-11）。

        自动作 worker 线程调用时跳过等待（否则等自己 = 死锁）；主线程/其它线程
        按 ``0.02s`` 轮询，超过 ``timeout`` 记 warning 后继续卸载，不卡死主线程。
        """
        if is_action_worker():
            logger.debug("[script:%s] 自动作 worker 线程卸载，跳过在飞动作等待", inst.script_id)
            return
        deadline = time.monotonic() + timeout
        while True:
            with self._actions_lock:
                if not inst.running_actions:
                    return
                pending = sorted(inst.running_actions)
            if time.monotonic() >= deadline:
                logger.warning(
                    "[script:%s] 等待在飞动作清空超时（%.1fs），继续卸载：%s",
                    inst.script_id,
                    timeout,
                    pending,
                )
                return
            time.sleep(0.02)

    def _submit_background(self, inst, ctx, key, callback, on_done=None, lifecycle=False):
        """动作池统一提交：防重入、记录异常、首尾刷新脚本菜单。

        ``on_done(ok)`` 在 finally 中执行（动作线程），用于自启动宿主同步
        `_started`；回调异常只记日志，不影响后续菜单刷新。
        ``lifecycle=True`` 时同一脚本的 start/stop 共用一把 RLock，即使
        action id 不同也不会并发。
        """
        if key in inst.running_actions:
            logger.info("[script:%s] 动作 %s 正在运行，忽略重复触发", inst.script_id, key)
            return False
        with self._actions_lock:
            # 双重检查：锁内再次确认，避免两个 worker 同时通过检查
            if key in inst.running_actions:
                return False
            inst.running_actions.add(key)
        self._request_menu_refresh(ctx)
        lock = self._lifecycle_lock(inst.script_id) if lifecycle else None

        def _job():
            ok = True
            mark_action_worker()
            try:
                if lock is None:
                    callback()
                else:
                    with lock:
                        callback()
            except Exception as exc:
                ok = False
                inst.last_error = f"{type(exc).__name__}: {exc}"
                logger.error("[script:%s] 动作 %s 执行异常", inst.script_id, key, exc_info=True)
            finally:
                clear_action_worker()
                with self._actions_lock:
                    inst.running_actions.discard(key)
                if on_done is not None:
                    try:
                        on_done(ok)
                    except Exception:  # noqa: BLE001 - 完成回调不能炸线程池
                        logger.error("[script:%s] 动作 %s 完成回调异常", inst.script_id, key, exc_info=True)
                self._request_menu_refresh(ctx)

        self._action_pool.submit(_job)
        return True

    @staticmethod
    def _request_menu_refresh(ctx):
        """线程安全请求主程序刷新脚本菜单（worker 线程调用）；ctx 无此方法
        （如测试 MockCtx）时静默跳过。"""
        fn = getattr(ctx, "request_script_menu_refresh", None)
        if callable(fn):
            try:
                fn()
            except Exception:
                logger.debug("菜单刷新请求失败", exc_info=True)

    def update_brains(self, ctx, dt):
        """每帧调用所有启用中 brain 的入口函数，连续失败自动熔断。

        执行顺序按脚本 ``name`` 字典序（与菜单顺序一致、跨重启确定）：
        多 brain 并行写同一意图字段时，后执行者覆盖。"""
        # 排序复制遍历：熔断会从 active_brains 移除元素，且不依赖本次启用先后
        for inst in sorted(self.active_brains, key=lambda s: s.name):
            if inst.broken or inst.tripped or inst.module is None:
                continue
            try:
                getattr(inst.module, inst.entry_func)(ctx, dt)
                inst.fail_count = 0
            except Exception as exc:
                inst.fail_count += 1
                inst.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "[script:%s] brain 更新失败（%d/%d）：%s",
                    inst.script_id,
                    inst.fail_count,
                    BRAIN_FAIL_THRESHOLD,
                    exc,
                )
                if inst.fail_count >= BRAIN_FAIL_THRESHOLD:
                    self._trip_breaker(inst, ctx)

    def toggle_brain(self, script_id, ctx=None):
        """切换 brain 型脚本启用/禁用，返回切换后的 enabled 状态。"""
        inst = self.scripts.get(script_id)
        if inst is None or inst.type != TYPE_BRAIN:
            return False
        if inst.enabled:
            self._deactivate_brain(inst, ctx)
        else:
            # 加载期硬失败且模块未导入成功（缺依赖/导入错）：不能直接启用，
            # 需先修复后「刷新脚本列表」。运行期熔断（tripped）模块仍在，
            # 允许由此清除状态并重启用。
            if inst.broken and inst.module is None:
                logger.error("[script:%s] 模块未加载成功（%s），请修复后刷新脚本列表", script_id, inst.last_error)
                return False
            # 重新启用时清除加载失败标记与运行期熔断状态
            inst.broken = False
            inst.tripped = False
            inst.fail_count = 0
            inst.last_error = None
            self._activate_brain(inst, ctx)
        # 持久化启用状态
        meta = self.config_store.get_meta(script_id)
        meta["enabled"] = inst.enabled
        meta["base_id"] = inst.base_id
        self.config_store.set_meta(script_id, meta)
        self.config_store.save(script_id)
        return inst.enabled

    # ==================== 查询 ====================
    def get_script(self, script_id):
        return self.scripts.get(script_id)

    def get_menu_items(self):
        """返回菜单动态条目，按脚本名字典序排列。"""
        items = []
        for inst in sorted(self.scripts.values(), key=lambda s: s.name):
            items.append(
                {
                    "script_id": inst.script_id,
                    "label": inst.menu_label(),
                    "name": inst.name,
                    "type": inst.type,
                    "enabled": inst.enabled,
                    "broken": inst.broken,
                    "tripped": inst.tripped,
                    "missing_deps": list(inst.missing_deps),
                    "dependencies": list(inst.dependencies),
                    "danger": inst.claims_danger(),
                    "custom_menu": inst.has_custom_menu and inst.has_on_action,
                    "running": bool(inst.running_actions),
                    "permissions": dict(inst.permissions),
                    "error": inst.last_error,
                    "description": inst.description,
                }
            )
        return items

    # ==================== 脚本管理（设置 → 脚本管理） ====================
    def get_manage_items(self):
        """返回「脚本管理」页条目：已加载脚本 + 已禁用脚本，按名字字典序。

        字段：script_id / name / type / builtin / state / enabled /
        missing_deps / error / description / path / can_delete。
        state ∈ loaded | broken | tripped | disabled。
        """
        items = []

        def _state_of(inst):
            if inst.broken:
                return "broken"
            if inst.tripped:
                return "tripped"
            return "loaded"

        for inst in sorted(self.scripts.values(), key=lambda s: s.name):
            items.append(
                {
                    "script_id": inst.script_id,
                    "name": inst.name,
                    "type": inst.type,
                    "builtin": inst.script_id in BUILTIN_SCRIPT_IDS,
                    "state": _state_of(inst),
                    "enabled": inst.enabled,
                    "missing_deps": list(inst.missing_deps),
                    "error": inst.last_error,
                    "description": inst.description,
                    "path": inst.path,
                    "can_delete": inst.script_id not in BUILTIN_SCRIPT_IDS,
                }
            )
        for sid, entry in sorted(self.disabled_scripts.items(), key=lambda kv: str(kv[1].get("name", kv[0]))):
            items.append(
                {
                    "script_id": sid,
                    "name": entry.get("name", sid),
                    "type": entry.get("type", TYPE_TOOL),
                    "builtin": bool(entry.get("builtin", sid in BUILTIN_SCRIPT_IDS)),
                    "state": "disabled",
                    "enabled": False,
                    "missing_deps": [],
                    "error": None,
                    "description": "",
                    "path": entry.get("path"),
                    "can_delete": sid not in BUILTIN_SCRIPT_IDS,
                }
            )
        return items

    def set_allow_third_party(self, enabled: bool, ctx=None) -> bool:
        """切换全局「允许第三方脚本」（14012）并立即重载脚本。

        只负责引擎侧：改属性 + 重扫。``user_prefs.json`` 与菜单刷新由
        SlimeBall._set_allow_third_party 编排（本模块不碰偏好文件）。
        """
        self.allow_third_party = bool(enabled)
        self.load_all(ctx=ctx)
        return self.allow_third_party

    def disable_script(self, script_id: str, ctx=None) -> bool:
        """禁用脚本：不加载、不进「脚本」菜单；配置 / 编号 / 自启记录保留。"""
        inst = self.scripts.get(script_id)
        if inst is None:
            return False
        # reclaim_id=False：保留编号，重启用后 base_id 不漂（C6）
        self.unload_script(script_id, reclaim_id=False, ctx=ctx)
        self.disabled_ids.add(script_id)
        self.disabled_scripts[script_id] = {
            "name": inst.name,
            "type": inst.type,
            "path": inst.path,
            "builtin": script_id in BUILTIN_SCRIPT_IDS,
        }
        self._save_disabled()
        logger.info("[script:%s] 已禁用（不加载，配置/编号/自启保留）", script_id)
        return True

    def enable_script(self, script_id: str, ctx=None) -> bool:
        """重新启用被禁用的脚本；加载失败（全局拦/缺依赖/导入错）返回 False。"""
        if script_id not in self.disabled_ids:
            return False
        entry = self.disabled_scripts.get(script_id)
        path = entry.get("path") if entry else self._find_script_path(script_id)
        self.disabled_ids.discard(script_id)
        self.disabled_scripts.pop(script_id, None)
        self._save_disabled()
        if path is None:
            logger.warning("[script:%s] 启用失败：未找到脚本目录", script_id)
            return False
        try:
            inst = self.load_script(path, ctx=ctx)
        except Exception:  # noqa: BLE001 - 单脚本启用失败不炸主流程
            logger.error("[script:%s] 启用时发生未预期异常", script_id, exc_info=True)
            inst = None
        if inst is None:
            # 第三方被全局拦（进 blocked）/ 元数据非法 / 导入失败，均视为启用未成功
            logger.warning("[script:%s] 启用失败：加载返回空", script_id)
            return False
        # load_script 内部已 ensure_capacity；校正一次分配表保持与现存脚本一致
        self._rebuild_allocations()
        logger.info("[script:%s] 已重新启用", script_id)
        return True

    def delete_script(self, script_id: str, ctx=None):
        """删除脚本目录并清理记录，返回 ``(成功, 原因)``。

        守卫：内置脚本不可删；目标必须是 ``script_dir`` 下的直属脚本目录；
        符号链接 / 越界路径拒绝；删除前先卸载（含在飞动作 drain 与停自启）。
        自启勾选记录的清除由 ``AutostartHost.forget`` 在 UI 层调用（本模块
        不 import autostart，遵守架构护栏）。
        """
        if script_id in BUILTIN_SCRIPT_IDS:
            return False, "内置脚本不可删除"
        inst = self.scripts.get(script_id)
        path = inst.path if inst is not None else None
        if path is None:
            entry = self.disabled_scripts.get(script_id)
            path = entry.get("path") if entry else self._find_script_path(script_id)
        if path is None:
            return False, "未找到脚本目录"

        # 先拦符号链接（resolve 会跟随链接、导致越界判断混淆），再按真实路径
        # 校验必须落在脚本根目录下；Windows junction 由 resolve 后的越界判断兜底。
        if path.is_symlink():
            return False, "拒绝删除：脚本目录是符号链接"
        resolved_root = self.script_dir.resolve()
        try:
            resolved = path.resolve()
        except OSError as exc:
            return False, f"路径解析失败：{exc}"
        if resolved.parent != resolved_root:
            return False, "拒绝删除：脚本目录不在脚本根目录下"

        # 先卸载（内部已 reclaim 编号 + 停自启服务 + 等在飞动作清空）
        if inst is not None:
            self.unload_script(script_id, reclaim_id=True, ctx=ctx)
        else:
            self.allocator.reclaim(script_id)

        # 清禁用记录与脚本配置
        self.disabled_ids.discard(script_id)
        self.disabled_scripts.pop(script_id, None)
        self._save_disabled()
        try:
            self.config_store.drop(script_id)
        except Exception:  # noqa: BLE001 - 配置清理失败不阻断目录删除
            logger.warning("[script:%s] 清理脚本配置失败", script_id, exc_info=True)

        try:
            shutil.rmtree(path)
        except OSError as exc:
            return False, f"删除失败：{exc}"

        logger.info("[script:%s] 已删除脚本目录并清理配置/编号/禁用记录", script_id)
        return True, ""

    def _rebuild_allocations(self):
        """以「已加载 + 已禁用」为准重建编号表；disabled id 保留原编号。"""
        ids = list(self.scripts.keys()) + [sid for sid in self.disabled_ids if sid not in self.scripts]
        slots = {sid: s.slot_size for sid, s in self.scripts.items()}
        if ids:
            try:
                self.allocator.rebuild(ids, slots)
            except IDAllocationError as exc:
                logger.error("编号表校正失败：%s", exc)

    def _find_script_path(self, script_id: str):
        """按 id 在脚本目录里找脚本包目录；找不到返回 None。"""
        for child in self._scan_script_dirs():
            meta, _raw = self._parse_pyproject(child)
            if meta is not None and meta["id"] == script_id:
                return child
        return None

    def _load_disabled(self):
        """从 ``config_dir/_disabled.json`` 读取禁用脚本 id；损坏自愈。"""
        path = self.config_dir / "_disabled.json"
        self.disabled_ids = set()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("根节点必须是 JSON 对象")
            raw = data.get("disabled", [])
            if not isinstance(raw, list):
                raise ValueError("disabled 必须是数组")
            self.disabled_ids = {str(sid) for sid in raw if str(sid).strip() and _ID_RE.match(str(sid).strip())}
        except Exception as exc:  # noqa: BLE001 - 损坏文件必须自愈，不阻断启动
            bak = path.with_suffix(".json.bak")
            logger.error("禁用脚本状态文件损坏（%s），备份到 %s 后重建", exc, bak.name)
            try:
                path.replace(bak)
            except OSError:
                pass
            self.disabled_ids = set()

    def _save_disabled(self):
        """原子落盘禁用脚本 id；失败只记日志，不把异常抛回菜单点击链路。"""
        path = self.config_dir / "_disabled.json"
        payload = {"version": 1, "disabled": sorted(self.disabled_ids)}
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            logger.error("禁用脚本状态落盘失败：%s", exc)

    def flush_config(self):
        """主循环定期 / 退出时调用，落盘脚本配置。"""
        self.config_store.flush(force=True)

    # ==================== 内部：启用/停用/熔断 ====================
    def _activate_brain(self, inst, ctx):
        inst.enabled = True
        if inst not in self.active_brains:
            self.active_brains.append(inst)
        if inst.has_on_enable and ctx is not None and inst.module is not None:
            self._safe_hook(inst, "on_enable", ctx)

    def _deactivate_brain(self, inst, ctx):
        inst.enabled = False
        if inst in self.active_brains:
            self.active_brains.remove(inst)
        if inst.has_on_disable and ctx is not None and inst.module is not None:
            self._safe_hook(inst, "on_disable", ctx)

    def _trip_breaker(self, inst, ctx):
        """brain 连续失败达到阈值：熔断停用。
        熔断是**运行期**状态（tripped），区别于加载期硬失败（broken）：
        模块本身可用，菜单点击即可清除熔断并重新启用，无需刷新列表。"""
        inst.tripped = True
        inst.broken = False
        self._deactivate_brain(inst, ctx)
        logger.error(
            "[script:%s] 连续失败 %d 次，已自动熔断停用（菜单可重启用）：%s",
            inst.script_id,
            BRAIN_FAIL_THRESHOLD,
            inst.last_error,
        )

    def _safe_hook(self, inst, hook_name, ctx):
        """调用生命周期钩子，钩子异常不影响主流程。"""
        try:
            getattr(inst.module, hook_name)(ctx)
        except Exception as exc:
            logger.warning("[script:%s] 钩子 %s 异常：%s", inst.script_id, hook_name, exc)

    @staticmethod
    def _mark_broken(inst, reason):
        inst.broken = True
        inst.last_error = reason

    # ==================== 内部：扫描与解析 ====================
    def _scan_script_dirs(self):
        """返回脚本目录下所有含 pyproject.toml 的一级子目录（按名字排序）。"""
        if not self.script_dir.exists():
            return []
        result = []
        for child in sorted(self.script_dir.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and (child / "pyproject.toml").is_file():
                result.append(child)
        return result

    def _parse_pyproject(self, script_path):
        """读取并校验 pyproject.toml，返回 (规整后的 meta dict, 原始 raw)。

        失败返回 (None, None)。
        """
        toml_path = script_path / "pyproject.toml"
        try:
            with open(toml_path, "rb") as f:
                raw = tomllib.load(f)
        except Exception as exc:
            logger.error("脚本 %s 的 pyproject.toml 解析失败：%s", script_path.name, exc)
            return None, None

        tool = raw.get("tool", {}).get("slimel", {}).get("script", {})
        if not tool:
            logger.error("脚本 %s 缺少 [tool.slimel.script] 段", script_path.name)
            return None, None

        script_id = str(tool.get("id", "")).strip()
        if not script_id or not _ID_RE.match(script_id):
            logger.error("脚本 %s 的 id 非法（需匹配 %s）：%r", script_path.name, _ID_RE.pattern, script_id)
            return None, None

        stype = str(tool.get("type", TYPE_TOOL)).strip()
        if stype not in VALID_TYPES:
            logger.error("脚本 %s 的 type 非法：%r（应为 tool/brain）", script_path.name, stype)
            return None, None

        # entry：缺省时 tool→"目录名:run"，brain→"目录名:update"。
        # 模块名相对**脚本包根**解析："helper:run" 指向脚本目录下 helper.py，
        # "a.b:func" 指向子包模块；模块名为空或等于 id 时指向 __init__.py。
        default_func = "run" if stype == TYPE_TOOL else "update"
        entry = str(tool.get("entry", "")).strip()
        if entry:
            if ":" not in entry:
                logger.error("脚本 %s 的 entry 需为 '模块:函数' 格式：%r", script_path.name, entry)
                return None, None
            entry_module, entry_func = entry.split(":", 1)
            entry_module = entry_module.strip() or script_id
        else:
            entry_module, entry_func = script_id, default_func

        permissions = tool.get("permissions", {})
        if not isinstance(permissions, dict):
            logger.warning("脚本 %s 的 permissions 不是表（%r），按无权限声明处理", script_path.name, permissions)
            permissions = {}
        settings_decl = tool.get("settings", {})
        if not isinstance(settings_decl, dict):
            logger.warning("脚本 %s 的 settings 不是表（%r），按无配置项处理", script_path.name, settings_decl)
            settings_decl = {}
        # 自启动声明：[tool.slimel.script.autostart]（缺省=脚本不参与自启动）
        autostart_decl = tool.get("autostart", None)
        if autostart_decl is not None and not isinstance(autostart_decl, dict):
            logger.warning("脚本 %s 的 autostart 不是表（%r），按未登记处理", script_path.name, autostart_decl)
            autostart_decl = None
        # 外部消息接收通道：[tool.slimel.script.receive] channels=[...]
        receive = tool.get("receive", {})
        receive_channels = []
        if isinstance(receive, dict):
            raw_chs = receive.get("channels", [])
            if isinstance(raw_chs, (list, tuple)):
                receive_channels = [str(c).strip() for c in raw_chs if str(c).strip()]
        meta = {
            "id": script_id,
            "name": str(tool.get("name", script_id)),
            "description": str(tool.get("description", "")),
            "type": stype,
            "author": str(tool.get("author", "")),
            "version": str(tool.get("version", "")),
            "requires_slimel": str(tool.get("requires_slimel", "")),
            "entry_module": entry_module.strip(),
            "entry_func": entry_func.strip() or default_func,
            "slot_size": tool.get("slot_size", self.allocator.DEFAULT_SLOT),
            "permissions": permissions,
            "settings": settings_decl,
            "autostart": autostart_decl,
            "receive_channels": receive_channels,
            "dependencies": raw.get("project", {}).get("dependencies", []),
        }
        return meta, raw

    def _import_module(self, inst):
        """把脚本目录作为独立包动态导入，返回入口所在模块对象。"""
        pkg_unique = f"slimel_script_{inst.script_id}"
        init_path = inst.path / "__init__.py"
        if not init_path.is_file():
            raise ScriptLoadError(f"缺少入口文件 __init__.py：{inst.path}")

        # 清理旧模块（reload 场景）
        for mod_name in list(sys.modules):
            if mod_name == pkg_unique or mod_name.startswith(pkg_unique + "."):
                sys.modules.pop(mod_name, None)

        spec = importlib.util.spec_from_file_location(
            pkg_unique, init_path, submodule_search_locations=[str(inst.path)]
        )
        if spec is None or spec.loader is None:
            raise ScriptLoadError("无法构造模块 spec")
        module = importlib.util.module_from_spec(spec)
        sys.modules[pkg_unique] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            # exec 失败时立即清除半初始化模块（P2-11），
            # 避免残留到下次 reload 才清理
            sys.modules.pop(pkg_unique, None)
            raise

        # 入口模块名相对脚本包根解析：
        #   等于 script_id / 为空 → __init__.py（上面的 module）
        #   "helper" → slimel_script_<id>.helper（脚本目录下 helper.py）
        #   "a.b"    → slimel_script_<id>.a.b（子包模块）
        em = inst.entry_module
        if em and em != inst.script_id:
            module = importlib.import_module(f"{pkg_unique}.{em}")
        return module

    # ==================== 内部：依赖 / 版本检查 ====================
    @staticmethod
    def _check_dependencies(dependencies):
        """返回缺失的依赖列表（按 pip 包名展示，便于用户 pip install）。
        支持 ``"pip名:导入名"`` 语法处理包名与顶层模块名不一致的情况，
        例如 ``pycryptodome:Crypto``；缺省导入名=pip 名。"""
        missing = []
        for dep in dependencies:
            raw = str(dep).strip()
            if ":" in raw:
                pip_name, import_name = (s.strip() for s in raw.split(":", 1))
            else:
                match = _DEP_NAME_RE.match(raw)
                if not match:
                    continue
                pip_name = import_name = match.group(0)
            if not pip_name or not import_name:
                continue
            try:
                if importlib.util.find_spec(import_name) is None:
                    missing.append(pip_name)
            except (ImportError, ValueError):
                missing.append(pip_name)
        return missing

    @staticmethod
    def _check_version(requires):
        """极简版本约束检查，返回警告字符串（无需警告时返回空串）。"""
        if not requires:
            return ""
        from .. import __version__ as current

        match = _VER_RE.match(str(requires))
        if not match:
            return f"requires_slimel={requires!r} 无法解析，已忽略版本检查"
        op, need = match.group(1) or ">=", match.group(2)
        cur_tuple = tuple(int(x) for x in current.split(".") if x.isdigit())
        need_tuple = tuple(int(x) for x in need.split(".") if x.isdigit())
        ok = {
            ">=": cur_tuple >= need_tuple,
            "<=": cur_tuple <= need_tuple,
            ">": cur_tuple > need_tuple,
            "<": cur_tuple < need_tuple,
            "==": cur_tuple == need_tuple,
            "=": cur_tuple == need_tuple,
            "!=": cur_tuple != need_tuple,
        }.get(op, True)
        if not ok:
            return f"要求 slimel {op}{need}，当前为 {current}，可能存在兼容性问题"
        return ""
