#!/usr/bin/env python3
"""主体架构护栏（纯静态 AST，不需要 QApplication / GUI）。

防反弹核心：任何对分层方向、脚本反向依赖、依赖环、叶子纯净度、config 双写、
ctx 幽灵字段、主窗口体量的回归都会在这里变红。对应 v0.1.19 打磨计划阶段 0.2。

运行：
    python test_architecture.py
    pytest test_architecture.py -v
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PKG = ROOT / "slime"

# ---------------------------------------------------------------------------
# 分层定义（DEV.md §3，已按 shapes 拆包 / eye 拆出后的真实依赖更新）
#   Layer 0 叶子：零内部依赖（config 允许被所有人依赖），且禁止 QtWidgets
#   Layer 1：shapes 包（geometry/deform/boolean/path 视为同一内聚单元）
#   Layer 2：vision/render/behavior/legacy/script_host/input_router
#            （vision 为视觉采样/折射子包，内含 capture/cursor_capture/lens/
#             frame_sources；legacy 为统一兼容门面；script_host 是脚本引擎+菜单
#             UI 的协调层；input_router 是鼠标事件判定 + 状态迁移的输入路由）
#   script 子系统：只允许依赖 config（registry），与主体互不反向依赖
#   Layer 3：组合根 slime_ball.py（包外）；包内仅 SCRIPT_BRIDGE_MODULES 可接 script
# ---------------------------------------------------------------------------
LAYER0 = {
    "config", "physics", "boundary", "particles", "states",
    "containers", "gfx",
    # ui 通用界面内核（U-C1 起）：与 gfx/menu 同为 Layer0，只用 QtCore/QtGui、禁 QtWidgets，
    # 只许向下依赖 gfx/config，不依赖业务模块。
    "ui",
}
SHAPES_SUBMODULES = {"geometry", "deform", "boolean", "path", "__init__"}
# 阶段三：capture/cursor_capture/lens/frame_sources 归并为 vision 子包（见 slime/vision/）。
LAYER2 = {"vision", "render", "behavior", "legacy",
          "script_host", "input_router", "autostart", "runtime", "update"}
# 阶段一：脚本宿主 UI 协调层。它需要同时接 slime.script（PipInstaller）与菜单
# UI（经 ctx.menu 鸭子调用），而 script 子包被隔离、只许依赖 config，故该协调层
# 刻意放在 script 包**之外**（slime/script_host.py，Layer2）。它是主体包内唯一
# 允许 import slime.script 的模块；script 反向依赖主体仍被无环/隔离约束禁止。
SCRIPT_BRIDGE_MODULES = {"slime.script_host"}
# D7：旧的散落顶层门面（menu/renderer/demo/wander/interaction/eye）已合并为唯一
# 门面 legacy.py，这些旧文件不得回流（test_legacy_module_is_reexport_facade 看守）。
REMOVED_FACADES = ("menu.py", "renderer.py", "demo.py", "wander.py",
                   "interaction.py", "eye.py")
# gfx 通用绘制地基（F7）：Layer0 最底层，只许依赖 PySide6 的 QtCore/QtGui，
# 禁止 QtWidgets、禁止 import 任何 slime.* 业务模块（变异此约束应变红）。
GFX_DIR = PKG / "gfx"
GFX_ALLOWED_QT = {"PySide6.QtCore", "PySide6.QtGui", "PySide6"}
# Layer0 叶子禁止 import QtWidgets（QtCore/QtGui 可以）
LEAVES_FORBID_QTWIDGETS = LAYER0


def module_name(path: Path) -> str:
    """文件路径 -> 模块名（slime.xxx / slime.shapes.xxx）。"""
    rel = path.relative_to(ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve_relative(path: Path, level: int, module):
    """把相对导入解析成绝对模块名。"""
    own = module_name(path).split(".")
    if path.name == "__init__.py":
        pkg = own
    else:
        pkg = own[:-1]
    up = level - 1
    anchor = pkg[: len(pkg) - up] if up else pkg
    return ".".join(anchor + ([module] if module else []))


def internal_imports(path: Path):
    """返回该文件 import 的所有 slime.* 内部模块（绝对名）集合。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in runtime_import_nodes(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0:
                resolved = _resolve_relative(path, node.level, node.module)
                if resolved:
                    out.add(resolved)
            elif node.module and node.module.startswith("slime"):
                out.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("slime"):
                    out.add(alias.name)
    return out



def _type_checking_import_nodes(tree):
    """返回位于 ``if TYPE_CHECKING:`` 块内的 import 节点 id 集合。
    这些导入仅供静态类型检查器、运行时不执行，不构成真实依赖，因此分层方向、
    叶子禁 QtWidgets、包内相对导入等架构规则均应忽略它们。"""
    skip = set()
    for top in tree.body:
        if isinstance(top, ast.If) and isinstance(top.test, ast.Name) \
                and top.test.id == "TYPE_CHECKING":
            for sub in ast.walk(top):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    skip.add(id(sub))
    return skip


def runtime_import_nodes(tree):
    """遍历出所有「运行时真实执行」的 import 节点（排除 TYPE_CHECKING 块）。"""
    skip = _type_checking_import_nodes(tree)
    return [n for n in ast.walk(tree)
            if isinstance(n, (ast.Import, ast.ImportFrom)) and id(n) not in skip]

def body_module_files():
    """主体模块文件（slime/ 包下，排除整个 script 子包）。"""
    return [p for p in PKG.rglob("*.py") if "script" not in p.relative_to(PKG).parts]


def _layer_of(mod: str):
    """返回主体模块层级；非主体（script）返回 None。"""
    if not mod.startswith("slime"):
        return None
    parts = mod.split(".")
    if len(parts) == 1:
        return None  # slime 包 __init__
    top = parts[1]
    if top == "script":
        return None
    if top in LAYER0:
        return 0
    if top == "panels":
        return 0  # 面板协议/控制器为 Layer0（只依赖 typing 与更低层）
    if top == "shapes":
        return 1
    if top in LAYER2:
        return 2
    raise AssertionError(f"未登记分层的主体模块：{mod}")


def _build_body_graph():
    """主体（含 shapes 子模块）依赖图：module -> set(internal module)。"""
    graph = {}
    for path in body_module_files():
        mod = module_name(path)
        graph[mod] = {d for d in internal_imports(path) if d.startswith("slime")}
    return graph


# ---------------------------------------------------------------------------
# 用例
# ---------------------------------------------------------------------------
def test_layer0_leaves_no_upward_imports():
    """Layer0 叶子不得 import 任何上层主体模块。"""
    graph = _build_body_graph()
    violations = []
    for mod, deps in graph.items():
        top = mod.split(".")[1] if mod.count(".") >= 1 else None
        if top not in LAYER0:
            continue
        for dep in deps:
            dep_layer = _layer_of(dep)
            if dep_layer is not None and dep_layer > 0:
                violations.append(f"{mod} -> {dep}")
    assert not violations, "Layer0 叶子反向依赖上层：" + ", ".join(violations)


def test_layer2_respects_direction():
    """主体任何模块只能依赖同层或更低层（shapes 内部互引视为同层）。"""
    graph = _build_body_graph()
    violations = []
    for mod, deps in graph.items():
        ml = _layer_of(mod)
        if ml is None:
            continue
        for dep in deps:
            dl = _layer_of(dep)
            if dl is None:
                continue
            # shapes 包内部互引（layer1 -> layer1）允许
            if mod.split(".")[1] == "shapes" and dep.startswith("slime.shapes"):
                continue
            if dl > ml:
                violations.append(f"{mod}(L{ml}) -> {dep}(L{dl})")
    assert not violations, "依赖方向违规（低层依赖了高层）：" + ", ".join(violations)


def test_body_never_imports_script():
    """slime/ 主体包（除 script 子包自身）禁止 import slime.script。
    例外仅 SCRIPT_BRIDGE_MODULES（阶段一的 slime/script_host.py 协调层）：它刻意
    放在 script 包外、是包内唯一接脚本引擎的宿主；组合根 slime_ball.py 在包外，
    本就不受此约束。"""
    violations = []
    for path in body_module_files():
        mod = module_name(path)
        if mod in SCRIPT_BRIDGE_MODULES:
            continue
        for dep in internal_imports(path):
            if dep == "slime.script" or dep.startswith("slime.script."):
                violations.append(f"{mod} -> {dep}")
    assert not violations, "主体模块反向依赖脚本子系统：" + ", ".join(violations)


def test_script_host_is_the_only_script_bridge():
    """script_host 白名单必须真实存在、且只从 script 取安装器/引擎，不把 script
    内部其它模块随意拉进主体；同时它不得被 script 反向依赖（无环护栏另兜底）。
    变异：新增第二个 import slime.script 的主体模块而不登记，应在上面用例变红。"""
    path = PKG / "script_host.py"
    assert path.exists(), "脚本宿主协调层 slime/script_host.py 必须存在"
    deps = internal_imports(path)
    script_deps = {d for d in deps if d == "slime.script" or d.startswith("slime.script.")}
    assert script_deps <= {"slime.script.installer"}, (
        "script_host 只允许依赖 slime.script.installer（PipInstaller），引擎能力"
        "应经 ctx.script_mgr 鸭子调用，实际依赖：" + ", ".join(sorted(script_deps)))


def test_package_acyclic():
    """受维护代码（主体 + script 框架）内部顶层依赖无环。
    注意：slime/script/scripts/ 下是用户脚本（第三方业务脚本等），按范围铁律不属
    主体打磨范围、其包内互引不纳入此护栏。"""
    graph = {}
    for path in PKG.rglob("*.py"):
        rel_parts = path.relative_to(PKG).parts
        # 跳过用户脚本目录（script/scripts/...）
        if len(rel_parts) >= 2 and rel_parts[0] == "script" and rel_parts[1] == "scripts":
            continue
        mod = module_name(path)
        graph[mod] = {d for d in internal_imports(path) if d.startswith("slime")}

    WHITE, GRAY, BLACK = 0, 1, 2
    color = {m: WHITE for m in graph}
    cycle = []

    def dfs(node, stack):
        color[node] = GRAY
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if color[nxt] == GRAY:
                cycle.append(stack + [node, nxt])
                return True
            if color[nxt] == WHITE and dfs(nxt, stack + [node]):
                return True
        color[node] = BLACK
        return False

    for m in sorted(graph):
        if color[m] == WHITE and dfs(m, [m]):
            break
    assert not cycle, "检测到内部 import 环：" + " -> ".join(cycle[0])


def test_layer0_leaves_no_qtwidgets():
    """Layer0 叶子禁止 import PySide6.QtWidgets（可用 QtCore/QtGui）。"""
    violations = []
    for path in body_module_files():
        mod = module_name(path)
        top = mod.split(".")[1] if mod.count(".") >= 1 else None
        if top not in LEAVES_FORBID_QTWIDGETS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in runtime_import_nodes(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "PySide6.QtWidgets":
                violations.append(f"{mod} imports QtWidgets")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "PySide6.QtWidgets":
                        violations.append(f"{mod} imports QtWidgets")
    assert not violations, "Layer0 叶子不应依赖 QtWidgets：" + ", ".join(violations)


def test_gfx_is_layer0_pure_qt():
    """F7：gfx 是最底层通用绘制地基——只许依赖 PySide6.QtCore/QtGui，
    禁止 QtWidgets，禁止 import gfx 之外的任何 slime 业务模块（含 physics/
    shapes/menu/config 等）；gfx 子模块之间互引允许。"""
    assert GFX_DIR.is_dir(), "slime/gfx 包应存在"
    violations = []
    for path in sorted(GFX_DIR.rglob("*.py")):
        mod = module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in runtime_import_nodes(tree):
            # 解析该 import 触及的模块名
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    resolved = _resolve_relative(path, node.level, node.module)
                    names = [resolved] if resolved else []
                elif node.module:
                    names = [node.module]
            else:
                names = [a.name for a in node.names]
            for full in names:
                if full.startswith("slime"):
                    if not full.startswith("slime.gfx"):
                        violations.append(f"{mod} 依赖业务模块 {full}")
                elif full.startswith("PySide6"):
                    root = ".".join(full.split(".")[:2])
                    if root not in GFX_ALLOWED_QT:
                        violations.append(f"{mod} 依赖非 QtCore/QtGui 的 {full}")
    assert not violations, "gfx 越界（只许 QtCore/QtGui 与 gfx 内互引）：" + ", ".join(violations)


def test_render_layers_no_cross_or_back_imports():
    """R9：render/layers 下每个绘制层不得横向 import 兄弟层，也不得反向依赖
    pipeline/compositor（顺序只能由 BODY_LAYERS 编排）；允许依赖 render 的共享
    工具（gradient/edge_curvature/layer）与更底层的 states/shapes/vision/gfx。"""
    layers_dir = PKG / "render" / "layers"
    assert layers_dir.is_dir(), "slime/render/layers 应存在"
    forbidden_prefix = ("slime.render.pipeline", "slime.render.compositor")
    violations = []
    for path in sorted(layers_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        mod = module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in runtime_import_nodes(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    resolved = _resolve_relative(path, node.level, node.module)
                    names = [resolved] if resolved else []
                elif node.module:
                    names = [node.module]
            else:
                names = [a.name for a in node.names]
            for full in names:
                # 横向：引用另一个兄弟层
                if full.startswith("slime.render.layers."):
                    other = full.split(".")[3]
                    if other != mod.split(".")[-1]:
                        violations.append(f"{mod} 横向依赖兄弟层 {full}")
                # 反向：依赖编排器/合成器
                if full.startswith(forbidden_prefix):
                    violations.append(f"{mod} 反向依赖编排层 {full}")
    assert not violations, "render 层间只能由 BODY_LAYERS 编排：" + ", ".join(violations)


def test_config_double_write_consistency():
    """config：顶层 dataclass 字段（除联邦聚合切片）== SETTINGS.key；
    聚合切片(ui)字段不与顶层撞名；U-C5 后不得残留旧扁平兼容门面；id 唯一且全局升序。"""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import importlib
    cfg_mod = importlib.import_module("slime.config")
    from dataclasses import fields
    from slime.ui.config import UILayout, UITheme
    # 联邦聚合切片字段：其字段定义在子 dataclass 内，不占顶层 SETTINGS 键。
    AGGREGATE_SLICE_FIELDS = {"ui"}
    all_field_names = {f.name for f in fields(cfg_mod.SlimeConfig)}
    dataclass_keys = all_field_names - AGGREGATE_SLICE_FIELDS
    spec_keys = {s.key for s in cfg_mod.SETTINGS}
    assert dataclass_keys == spec_keys, (
        "config 双写不一致：仅 dataclass 有=%s；仅 SETTINGS 有=%s"
        % (sorted(dataclass_keys - spec_keys), sorted(spec_keys - dataclass_keys)))
    assert "ui" in all_field_names, "SlimeConfig 应持有 ui 聚合切片"
    # ui 切片字段名不得与顶层 SETTINGS 键撞名（避免读取歧义）。
    slice_keys = {f.name for f in fields(UILayout)} | {f.name for f in fields(UITheme)}
    assert not (slice_keys & spec_keys), "ui 切片字段与顶层 SETTINGS 撞名：%s" % sorted(slice_keys & spec_keys)
    # U-C5：旧扁平兼容门面必须已彻底删除（类上不得再留别名表/属性代理）。
    assert not hasattr(cfg_mod.SlimeConfig, "_LEGACY_UI_ALIASES"), "旧扁平别名表应已删除"
    probe = cfg_mod.SlimeConfig()
    for gone in ("menu_font_bold", "menu_item_height_screen", "table_in_slime"):
        try:
            getattr(probe, gone)
            raise AssertionError(f"旧扁平字段 {gone} 应已删除（抛 AttributeError）")
        except AttributeError:
            pass
    ids = [s.id for s in cfg_mod.SETTINGS]
    assert len(ids) == len(set(ids)), "SettingSpec 编号存在重复"
    assert ids == sorted(ids), "SettingSpec 编号必须全局升序"


# ---- slime_ball 体量上限（阶段 1 每完成一任务只许下调，不许回升）----
# 0基线1317/69；1.3→924/62；2.3→884/61；4.1 FrameCache 884；4.3 LegacyFields mixin 后 853；4.4 意图 839；4.5 运动收编后 811。
SLIME_BALL_MAX_LINES = 811
SLIME_BALL_MAX_METHODS = 61  # SlimeBall 类内全部方法数（含下划线私有）


def _slime_ball_class():
    src = (ROOT / "slime_ball.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "SlimeBall")
    return src, tree, cls


def test_slime_ball_line_cap():
    src, _, _ = _slime_ball_class()
    n = len(src.splitlines())
    assert n <= SLIME_BALL_MAX_LINES, (
        f"slime_ball.py 行数 {n} 超过上限 {SLIME_BALL_MAX_LINES}（只许减不许增）")


def test_slime_ball_method_cap():
    _, _, cls = _slime_ball_class()
    methods = [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    assert len(methods) <= SLIME_BALL_MAX_METHODS, (
        f"SlimeBall 方法数 {len(methods)} 超过上限 {SLIME_BALL_MAX_METHODS}")


def test_ctx_no_ghost_fields():
    """外部主体模块经 ctx.xxx 访问的属性必须已初始化/为方法/为 Qt 内建。
    实现单一来源：复用 tools/ctx_contract.py 的 AST 扫描（阶段 3.2）。"""
    import sys
    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import ctx_contract
    ghosts = ctx_contract.find_ghosts()
    assert not ghosts, "外部模块访问了未初始化的 ctx 幽灵字段：" + ", ".join(ghosts)


def test_package_internal_imports_are_relative():
    """D-1 约定：slime/ 包内部互相引用必须用相对导入（from .x），
    包外（slime_ball / 测试）才用绝对导入。"""
    violations = []
    for path in PKG.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in runtime_import_nodes(tree):
            if (isinstance(node, ast.ImportFrom)
                    and node.level == 0
                    and node.module
                    and node.module.startswith("slime")):
                violations.append(f"{module_name(path)} 绝对导入 {node.module}")
    assert not violations, "包内必须用相对导入：" + ", ".join(violations)



# ---- 阶段 C：ui 菜单黑盒分层护栏（C10，变异任一约束都必须变红）----
# ui 通用界面内核（config/style/box/__init__）：可被 menu 依赖，反向禁止
UI_GENERIC_FILES = ["__init__.py", "config.py", "style.py", "box.py"]
# 菜单黑盒内「零 Qt 纯内核」模块：运行时（TYPE_CHECKING 块除外）禁止任何 PySide6
UI_MENU_ZERO_QT = [
    ("ui", "config.py"),
    ("ui", "style.py"),
    ("ui", "box.py"),
    ("ui", "menu", "model.py"),
    ("ui", "menu", "ports.py"),
    ("ui", "menu", "controller.py"),
    ("ui", "menu", "icons.py"),
]


def test_ui_generic_layer_independent_of_menu():
    """ui 通用层（config/style/box/__init__）不得依赖 ui.menu 子包：
    通用内核要给 form_view/未来会话面板复用，方向只能 menu → 通用层。"""
    violations = []
    for fname in UI_GENERIC_FILES:
        path = PKG / "ui" / fname
        for dep in internal_imports(path):
            if dep.startswith("slime.ui.menu"):
                violations.append(f"slime.ui.{fname[:-3]} -> {dep}")
    assert not violations, "ui 通用层反向依赖菜单子包：" + ", ".join(violations)


def test_ui_menu_core_modules_zero_qt():
    """菜单纯内核模块运行时零 Qt（PySide6 只许出现在 TYPE_CHECKING 注解块）：
    保证它们可脱离 QApplication 做纯逻辑单测。"""
    violations = []
    for parts in UI_MENU_ZERO_QT:
        path = PKG.joinpath(*parts)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in runtime_import_nodes(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else []
            else:
                names = [a.name for a in node.names]
            for full in names:
                if full and full.startswith("PySide6"):
                    violations.append(f"{module_name(path)} 运行时依赖 {full}")
    assert not violations, "这些内核模块必须运行时零 Qt：" + ", ".join(violations)


def test_legacy_module_is_reexport_facade():
    """D7：slime/legacy.py 是合并后的唯一兼容门面——模块级只许文档串/
    __future__/import/__all__ 赋值，且必须从 ui.menu.view 导出 SlimeMenu；
    禁止类/函数/任何可执行逻辑回流。同时旧的 6 个散落门面文件不得回流。"""
    # 旧门面必须已删除，避免重新出现多个冗余兼容壳
    for name in REMOVED_FACADES:
        assert not (PKG / name).exists(), f"旧门面 {name} 已并入 legacy.py，不得回流"
    path = PKG / "legacy.py"
    assert path.exists(), "统一兼容门面 slime/legacy.py 必须存在"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    reexports_slime_menu = False
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level > 0 \
                    and _resolve_relative(path, node.level, node.module) == "slime.ui.menu.view":
                reexports_slime_menu = any(a.name == "SlimeMenu" for a in node.names)
            continue
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            assert targets == ["__all__"], f"门面只许赋值 __all__，出现 {targets}"
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            continue  # 模块 docstring
        raise AssertionError(f"门面模块出现可执行结构：{type(node).__name__}")
    assert reexports_slime_menu, "legacy 门面必须从 slime.ui.menu.view re-export SlimeMenu"


def test_overlay_is_host_not_type_branch():
    """C7：render/overlay 是叠加层宿主，不得再写死 form/menu 类型分支——
    禁止 is_panel_active/draw_text/isinstance 这类按类型判断的旧写法，
    必须经 overlay_active/overlay_paint 让活动面板自绘。"""
    src = (PKG / "render" / "overlay.py").read_text(encoding="utf-8")
    for banned in ("is_panel_active", "draw_text", "isinstance("):
        assert banned not in src, f"overlay 不得回退到类型分支写法：{banned}"
    for required in ("overlay_active", "overlay_paint"):
        assert required in src, f"overlay 必须经 {required} 让面板自绘"


def test_body_annotation_coverage():
    """阶段 3.1：主体（排除 script）函数签名类型注解覆盖率 >= 90%。
    统计每个形参（self/cls 除外）与返回值，防止注解覆盖率回落。"""
    total = have = 0
    per_file = {}
    for path in body_module_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        ft = fn = 0
        for f in ast.walk(tree):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            params = [a for a in (f.args.posonlyargs + f.args.args
                                  + f.args.kwonlyargs) if a.arg not in ("self", "cls")]
            slots = len(params) + 1
            got = sum(a.annotation is not None for a in params) + (f.returns is not None)
            ft += got; fn += slots
        total += fn; have += ft
        if fn:
            per_file[module_name(path)] = ft / fn
    ratio = have / total if total else 1.0
    assert ratio >= 0.90, f"主体类型注解覆盖率 {ratio:.1%} < 90%"

ALL_TESTS = [
    test_layer0_leaves_no_upward_imports,
    test_layer2_respects_direction,
    test_body_never_imports_script,
    test_script_host_is_the_only_script_bridge,
    test_package_acyclic,
    test_layer0_leaves_no_qtwidgets,
    test_gfx_is_layer0_pure_qt,
    test_render_layers_no_cross_or_back_imports,
    test_config_double_write_consistency,
    test_slime_ball_line_cap,
    test_slime_ball_method_cap,
    test_ctx_no_ghost_fields,
    test_package_internal_imports_are_relative,
    test_ui_generic_layer_independent_of_menu,
    test_ui_menu_core_modules_zero_qt,
    test_legacy_module_is_reexport_facade,
    test_overlay_is_host_not_type_branch,
    test_body_annotation_coverage,
]


def run_all():
    failures = []
    for test in ALL_TESTS:
        try:
            test()
            print(f"  [PASS] {test.__name__}")
        except AssertionError as exc:
            failures.append((test.__name__, str(exc)))
            print(f"  [FAIL] {test.__name__}: {exc}")
    print()
    if failures:
        print(f"ARCHITECTURE GUARD FAILED: {len(failures)}/{len(ALL_TESTS)}")
        sys.exit(1)
    print(f"ALL ARCHITECTURE GUARDS PASSED ({len(ALL_TESTS)})")


if __name__ == "__main__":
    run_all()
