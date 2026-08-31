"""脚本系统总调度：扫描 / 加载 / 卸载 / 调用 / 熔断 / 菜单数据。

职责
----
1. 扫描 ``scripts/`` 目录，解析每个脚本包的 ``pyproject.toml`` 元数据；
2. 校验元数据、检查第三方依赖、分配设置编号、注册 SettingSpec、加载配置；
3. 用 importlib 动态导入脚本模块，构造 :class:`ScriptInstance`；
4. 提供 tool 型一次性触发（:meth:`run_tool`）与 brain 型每帧驻留
   （:meth:`update_brains`）两种调用方式，全部异常隔离；
5. brain 连续失败达到阈值自动熔断，避免坏脚本拖垮主循环；
6. 输出右键菜单所需的动态条目（:meth:`get_menu_items`）。

本模块**不直接持有 ctx**（避免与 SlimeBall 构造时序耦合），所有需要 ctx
的方法都由调用方（slime_ball）在调用时传入。
"""
import importlib
import importlib.util
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Python 3.11+ 标准库 tomllib；3.10 回退到第三方 tomli
try:
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - 取决于解释器版本
    import tomli as tomllib  # type: ignore

from .registry import (register_script_settings, get_declared_defaults,
                       clear_script_settings, clear_all as clear_all_registry)
from .config_store import ScriptConfigStore
from .id_allocator import SettingIDAllocator, IDAllocationError

logger = logging.getLogger(__name__)

# brain 型脚本连续失败多少次后自动熔断
BRAIN_FAIL_THRESHOLD = 5

# 合法 script_id：字母/数字/下划线/连字符
_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# 依赖声明开头的包名（去掉版本说明符）
_DEP_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+")
# requires_slimel 中的操作符与版本
_VER_RE = re.compile(r"\s*(>=|<=|==|!=|>|<|=)?\s*([0-9][0-9.]*[0-9])\s*$")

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
    slot_size: int = 50
    base_id: int = 0
    path: Path = None
    module: object = None
    enabled: bool = False           # brain 型是否处于启用状态
    broken: bool = False            # 是否因加载失败 / 熔断而不可用
    fail_count: int = 0             # brain 连续失败计数
    last_error: str = None
    missing_deps: list = field(default_factory=list)
    permissions: dict = field(default_factory=dict)
    settings_spec: list = field(default_factory=list)
    settings_decl: dict = field(default_factory=dict)  # 原始 settings 声明，编号变化时重建用
    has_on_load: bool = False
    has_on_enable: bool = False
    has_on_disable: bool = False

    def menu_label(self):
        """生成菜单显示文字。"""
        if self.broken:
            reason = self.last_error or ("缺依赖:" + ",".join(self.missing_deps)
                                         if self.missing_deps else "不可用")
            return f"[异常] {self.name}（{reason}）"
        if self.type == TYPE_BRAIN:
            mark = "✓" if self.enabled else "○"
            return f"{mark} {self.name}"
        return f"▷ {self.name}"


class ScriptManager:
    def __init__(self, cfg, script_dir, config_dir):
        """
        参数
        ----
        cfg : SlimeConfig
            核心配置（只读引用，脚本通过 ctx.cfg 访问）。
        script_dir : Path|str
            用户脚本目录（每个子目录是一个脚本包）。
        config_dir : Path|str
            脚本配置 JSON 与编号状态文件存放目录。
        """
        self.cfg = cfg
        self.script_dir = Path(script_dir)
        self.config_dir = Path(config_dir)
        self.script_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)

        self.allocator = SettingIDAllocator(self.config_dir / "_allocator.json")
        self.config_store = ScriptConfigStore(self.config_dir)
        self.scripts = {}          # script_id -> ScriptInstance
        self.active_brains = []    # 启用中的 brain ScriptInstance（有序）

    # ==================== 生命周期 ====================
    def load_all(self, ctx=None):
        """扫描脚本目录并加载全部脚本。单个脚本失败不影响其他脚本。

        本方法幂等：调用时先卸载现存脚本（保留编号记录以稳定 base_id）、
        清空注册表后重新扫描，因此可重复调用，也直接用于「刷新」。
        元数据有效即登记（broken 脚本也保留编号，修复后刷新即可恢复原编号）；
        全部加载后以登记集合校正编号表，回收已删除脚本的编号。
        """
        # 先卸载现存脚本（reclaim_id=False：保留 allocations，使重装后编号稳定）
        for sid in list(self.scripts.keys()):
            self.unload_script(sid, reclaim_id=False, ctx=ctx)
        clear_all_registry()

        candidate_dirs = self._scan_script_dirs()
        registered_ids = []
        slot_sizes = {}
        for script_path in candidate_dirs:
            inst = self.load_script(script_path, ctx=ctx)
            if inst is not None:
                registered_ids.append(inst.script_id)
                slot_sizes[inst.script_id] = inst.slot_size

        # 以登记脚本集合为准校正分配表：已删除脚本的编号被回收，
        # 现存脚本尽量保留原 base_id（状态文件损坏时也在此自愈）
        if registered_ids:
            try:
                self.allocator.rebuild(registered_ids, slot_sizes)
            except IDAllocationError as exc:
                logger.error("编号表校正失败：%s", exc)
            # rebuild 后回填 base_id（保留原编号的不变，新分配的更新）；
            # 若编号发生变化（状态文件损坏自愈等极端情况），用新编号重建设置项
            for sid in registered_ids:
                inst = self.scripts[sid]
                new_base = self.allocator.get_base_id(sid)
                if new_base is None:
                    continue
                if new_base != inst.base_id:
                    logger.warning("[script:%s] 编号段由 %d 调整为 %d，重建设置项",
                                   sid, inst.base_id, new_base)
                    inst.base_id = new_base
                    inst.settings_spec = register_script_settings(
                        sid, new_base, inst.settings_decl)
        logger.info("脚本加载完成：登记 %d 个，可用 %d 个，brain 启用 %d 个",
                    len(registered_ids),
                    sum(1 for s in self.scripts.values() if not s.broken),
                    len(self.active_brains))
        return registered_ids

    def load_script(self, script_path, ctx=None):
        """加载单个脚本。

        元数据合法即登记并返回 ScriptInstance（即使因缺依赖/导入失败而 broken，
        也会返回，便于菜单展示异常状态）；仅当元数据无法解析或 ID 冲突时
        返回 None。
        """
        script_path = Path(script_path)
        meta, _raw = self._parse_pyproject(script_path)
        if meta is None:
            return None

        script_id = meta["id"]
        if script_id in self.scripts:
            logger.error("脚本 ID 冲突：%r 已被占用，拒绝加载 %s",
                         script_id, script_path)
            return None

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
            slot_size=int(meta.get("slot_size", self.allocator.DEFAULT_SLOT)),
            path=script_path,
            permissions=meta.get("permissions", {}),
        )

        # ---- 主程序版本兼容检查（仅警告，不阻止加载）----
        ver_warn = self._check_version(inst.requires_slimel)
        if ver_warn:
            logger.warning("[script:%s] %s", script_id, ver_warn)

        # ---- 分配编号段 ----
        try:
            inst.base_id = self.allocator.allocate(script_id, inst.slot_size)
        except IDAllocationError as exc:
            self._mark_broken(inst, f"编号分配失败：{exc}")
            self.scripts[script_id] = inst
            return inst

        # ---- 注册 SettingSpec ----
        settings_decl = meta.get("settings", {})
        inst.settings_decl = settings_decl
        inst.settings_spec = register_script_settings(
            script_id, inst.base_id, settings_decl)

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
        inst.missing_deps = self._check_dependencies(meta.get("dependencies", []))
        if inst.missing_deps:
            self._mark_broken(
                inst, f"缺少依赖 {inst.missing_deps}，请先 pip install")
            self.scripts[script_id] = inst
            logger.error("[script:%s] 缺少第三方依赖：%s",
                         script_id, inst.missing_deps)
            return inst

        # ---- 动态导入模块 ----
        try:
            inst.module = self._import_module(inst)
        except Exception as exc:
            self._mark_broken(inst, f"导入失败：{type(exc).__name__}: {exc}")
            self.scripts[script_id] = inst
            logger.error("[script:%s] 模块导入失败", script_id, exc_info=True)
            return inst

        # ---- 校验入口函数 ----
        entry = getattr(inst.module, inst.entry_func, None)
        if not callable(entry):
            self._mark_broken(
                inst, f"入口函数 {inst.entry_module}:{inst.entry_func} 不存在或不可调用")
            self.scripts[script_id] = inst
            logger.error("[script:%s] %s", script_id, inst.last_error)
            return inst
        inst.has_on_load = callable(getattr(inst.module, "on_load", None))
        inst.has_on_enable = callable(getattr(inst.module, "on_enable", None))
        inst.has_on_disable = callable(getattr(inst.module, "on_disable", None))

        self.scripts[script_id] = inst

        # ---- 恢复上次启用状态（brain）----
        if inst.type == TYPE_BRAIN and saved_meta.get("enabled", False):
            self._activate_brain(inst, ctx)

        # ---- on_load 钩子 ----
        if inst.has_on_load and ctx is not None:
            self._safe_hook(inst, "on_load", ctx)

        logger.info("已加载脚本：%s（id=%s, type=%s, base_id=%d, %d 项设置）",
                    inst.name, script_id, inst.type, inst.base_id,
                    len(inst.settings_spec))
        return inst

    def unload_script(self, script_id, reclaim_id=True, ctx=None):
        """卸载脚本：停用 brain → on_disable → 落盘配置 → 移除模块 → 回收编号。

        配置 JSON 文件始终保留（回收策略 A）。
        """
        inst = self.scripts.pop(script_id, None)
        if inst is None:
            return
        # brain 先停用
        if inst in self.active_brains:
            self._deactivate_brain(inst, ctx)
        if inst.has_on_disable and ctx is not None and inst.module is not None:
            self._safe_hook(inst, "on_disable", ctx)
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
            logger.error("run_tool：%s 处于不可用状态（%s）",
                         script_id, inst.last_error)
            return False
        try:
            getattr(inst.module, inst.entry_func)(ctx)
            return True
        except Exception as exc:
            inst.last_error = f"{type(exc).__name__}: {exc}"
            logger.error("[script:%s] tool 执行异常", script_id, exc_info=True)
            return False

    def update_brains(self, ctx, dt):
        """每帧调用所有启用中 brain 的入口函数，连续失败自动熔断。"""
        # 复制列表遍历，因为熔断会从 active_brains 移除元素
        for inst in list(self.active_brains):
            if inst.broken or inst.module is None:
                continue
            try:
                getattr(inst.module, inst.entry_func)(ctx, dt)
                inst.fail_count = 0
            except Exception as exc:
                inst.fail_count += 1
                inst.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("[script:%s] brain 更新失败（%d/%d）：%s",
                               inst.script_id, inst.fail_count,
                               BRAIN_FAIL_THRESHOLD, exc)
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
            # 重新启用时清除熔断状态
            inst.broken = False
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
            items.append({
                "script_id": inst.script_id,
                "label": inst.menu_label(),
                "name": inst.name,
                "type": inst.type,
                "enabled": inst.enabled,
                "broken": inst.broken,
                "error": inst.last_error,
                "description": inst.description,
            })
        return items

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
        """brain 连续失败达到阈值：熔断停用。"""
        inst.broken = True
        self._deactivate_brain(inst, ctx)
        logger.error("[script:%s] 连续失败 %d 次，已自动熔断禁用：%s",
                     inst.script_id, BRAIN_FAIL_THRESHOLD, inst.last_error)

    def _safe_hook(self, inst, hook_name, ctx):
        """调用生命周期钩子，钩子异常不影响主流程。"""
        try:
            getattr(inst.module, hook_name)(ctx)
        except Exception as exc:
            logger.warning("[script:%s] 钩子 %s 异常：%s",
                           inst.script_id, hook_name, exc)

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
        for child in sorted(self.script_dir.iterdir(),
                            key=lambda p: p.name.lower()):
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
            logger.error("脚本 %s 的 pyproject.toml 解析失败：%s",
                         script_path.name, exc)
            return None, None

        tool = raw.get("tool", {}).get("slimel", {}).get("script", {})
        if not tool:
            logger.error("脚本 %s 缺少 [tool.slimel.script] 段", script_path.name)
            return None, None

        script_id = str(tool.get("id", "")).strip()
        if not script_id or not _ID_RE.match(script_id):
            logger.error("脚本 %s 的 id 非法（需匹配 %s）：%r",
                         script_path.name, _ID_RE.pattern, script_id)
            return None, None

        stype = str(tool.get("type", TYPE_TOOL)).strip()
        if stype not in VALID_TYPES:
            logger.error("脚本 %s 的 type 非法：%r（应为 tool/brain）",
                         script_path.name, stype)
            return None, None

        # entry：缺省时 tool→"目录名:run"，brain→"目录名:update"
        default_func = "run" if stype == TYPE_TOOL else "update"
        entry = str(tool.get("entry", "")).strip()
        if entry:
            if ":" not in entry:
                logger.error("脚本 %s 的 entry 需为 '模块:函数' 格式：%r",
                             script_path.name, entry)
                return None, None
            entry_module, entry_func = entry.split(":", 1)
        else:
            entry_module, entry_func = script_id, default_func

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
            "permissions": tool.get("permissions", {}),
            "settings": tool.get("settings", {}),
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
            pkg_unique, init_path,
            submodule_search_locations=[str(inst.path)])
        if spec is None or spec.loader is None:
            raise ScriptLoadError("无法构造模块 spec")
        module = importlib.util.module_from_spec(spec)
        sys.modules[pkg_unique] = module
        spec.loader.exec_module(module)

        # entry_module 若指向子模块（"pkg.sub"），再导入子模块
        em = inst.entry_module
        if em and em != inst.script_id and "." in em:
            sub_name = em.split(".", 1)[1]
            module = importlib.import_module(f"{pkg_unique}.{sub_name}")
        return module

    # ==================== 内部：依赖 / 版本检查 ====================
    @staticmethod
    def _check_dependencies(dependencies):
        """返回缺失的依赖列表。仅做友好提示，包名≠导入名时可能误报，
        真正运行时的 ImportError 仍会被加载/熔断逻辑捕获。"""
        missing = []
        for dep in dependencies:
            match = _DEP_NAME_RE.match(str(dep).strip())
            if not match:
                continue
            pkg = match.group(0)
            try:
                if importlib.util.find_spec(pkg) is None:
                    missing.append(pkg)
            except (ImportError, ValueError):
                missing.append(pkg)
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
            ">":  cur_tuple > need_tuple,
            "<":  cur_tuple < need_tuple,
            "==": cur_tuple == need_tuple,
            "=":  cur_tuple == need_tuple,
            "!=": cur_tuple != need_tuple,
        }.get(op, True)
        if not ok:
            return (f"要求 slimel {op}{need}，当前为 {current}，"
                    f"可能存在兼容性问题")
        return ""
