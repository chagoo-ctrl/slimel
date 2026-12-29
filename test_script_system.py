"""脚本系统（slime.script）集成测试。

不启动真实悬浮球窗口，用 MockCtx 模拟脚本所需的 ctx 接口，覆盖：
1. 示例脚本扫描加载、编号分配、SCRIPT_SETTINGS 注册、默认配置初始化；
2. tool 型脚本执行；
3. brain 型脚本启用 / 每帧调用 / 停用；
4. brain 异常熔断（连续失败 5 次熔断为 tripped，菜单可重启用）；
5. 卸载回收编号、reload_all；
6. 缺依赖 / 坏元数据脚本的容错；
7. 元数据值非法（slot_size）不炸穿全局加载；
8. 编号弹性扩容 / 搬迁且配置值按 key 不丢、全局编号不重复；
9. entry 相对脚本包根解析（helper:run）与缺失子模块容错；
10. settings 声明校验（非法 vtype / 键名跳过、不占编号）；
11. permissions 知情声明的菜单数据；
12. 多 brain 并行按菜单名顺序执行；
13. 代码审查加固：非表声明容错、加载期 broken 不可直接启用、编号失败保留声明；
14. 脚本自定义任务菜单（get_menu/on_action、后台执行、防重入、兼容旧 tool）；
15. 本地消息总线（receive 通道注册/注销、懒启停、dispatch 路由）；
16. 缺依赖自动安装（需求串解析、pip 命令构造、[缺依赖] 标签与原始依赖留存）。

运行：
    cd slimel
    python test_script_system.py
"""

import logging
import shutil
import socket
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

# 无真实 PySide6 环境（CI/无 GUI）时注入最小 stub：脚本系统只经 slime.config
# 间接用到 PySide6.QtGui.QColor，占位即可让 import 链与 SlimeConfig 实例化通过。
try:
    import PySide6  # noqa: F401
except ImportError:
    import types

    _qt = types.ModuleType("PySide6")
    _qtgui = types.ModuleType("PySide6.QtGui")

    class _QColor:
        def __init__(self, *a, **k):
            pass

    _qtgui.QColor = _QColor
    _qt.QtGui = _qtgui
    sys.modules["PySide6"] = _qt
    sys.modules["PySide6.QtGui"] = _qtgui

logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")

from slime import SlimeConfig
from slime.script import ScriptManager, SCRIPT_SETTINGS, get_script_setting_by_id, clear_script_registry

SCRIPTS_DIR = Path(__file__).parent / "slime" / "script" / "scripts"
PASS, FAIL = 0, 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name} {extra}")


class MockParticles:
    def __init__(self):
        self.emitted = []

    def emit(self, x, y, count, speed, **kw):
        self.emitted.append((x, y, count, speed, kw))


class MockCtx:
    """模拟 SlimeBall 中脚本会访问的最小接口。"""

    def __init__(self, script_cfg):
        self.expression = "normal"
        self.cx = 50.0
        self.cy = 50.0
        self.cfg = SlimeConfig()
        self.script_cfg = script_cfg
        self.ripples = []
        self.particles = MockParticles()

    def add_ripple(self, x, y):
        self.ripples.append((x, y))


def make_script(base: Path, sid: str, toml: str, code: str, files=None):
    """在 base 下创建脚本包；files 为 {相对路径: 内容} 的额外文件（如 helper.py）。"""
    d = base / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(textwrap.dedent(toml), encoding="utf-8")
    (d / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")
    for rel, content in (files or {}).items():
        fp = d / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(textwrap.dedent(content), encoding="utf-8")
    return d


def test_load_and_registry():
    clear_script_registry()
    print("\n[1] 加载示例脚本 / 编号 / 注册表 / 默认配置")
    tmp = Path(tempfile.mkdtemp())
    cfg_dir = tmp / "cfg"
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, cfg_dir)
    ids = mgr.load_all(ctx=None)
    # scripts 目录除两个示例外还可能放入其他脚本，
    # 这里只断言两个示例一定被加载（不把其他脚本数量耦合进来）
    check("加载到两个示例脚本", {"emotion_cycle", "particle_burst"} <= set(ids), ids)
    ec = mgr.get_script("emotion_cycle")
    pb = mgr.get_script("particle_burst")
    check("emotion_cycle 为 brain 型", ec.type == "brain")
    check("particle_burst 为 tool 型", pb.type == "tool")
    check("两脚本均未 broken", not ec.broken and not pb.broken, f"{ec.last_error}/{pb.last_error}")
    check("首个脚本 base_id=20000", ec.base_id == 20000, ec.base_id)
    check("第二个脚本 base_id=20050", pb.base_id == 20050, pb.base_id)
    # 仅统计两个示例脚本的配置项（2+3），不包含其他内置业务脚本
    example_spec_count = len(ec.settings_spec) + len(pb.settings_spec)
    check("两个示例脚本 SCRIPT_SETTINGS 共 5 项(2+3)", example_spec_count == 5, example_spec_count)
    spec = get_script_setting_by_id(20000)
    check(
        "20000 号设置存在且 key 带命名空间",
        spec is not None and spec.key == "emotion_cycle.interval",
        spec.key if spec else None,
    )
    check("默认配置已初始化 interval=1.5", mgr.config_store.get("emotion_cycle", "interval") == 1.5)
    check("编号状态文件已生成", (cfg_dir / "_allocator.json").exists())
    shutil.rmtree(tmp, ignore_errors=True)


def test_tool_run():
    clear_script_registry()
    print("\n[2] tool 型脚本执行")
    tmp = Path(tempfile.mkdtemp())
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    ok = mgr.run_tool("particle_burst", ctx)
    check("run_tool 返回成功", ok)
    check(
        "粒子被发射 24 个", len(ctx.particles.emitted) == 1 and ctx.particles.emitted[0][2] == 24, ctx.particles.emitted
    )
    check("涟漪被添加", len(ctx.ripples) == 1, ctx.ripples)
    # 修改配置后生效
    mgr.config_store.set("particle_burst", "count", 40)
    mgr.run_tool("particle_burst", ctx)
    check("修改配置后发射 40 个", ctx.particles.emitted[-1][2] == 40)
    # tool 异常不熔断：坏 tool 反复可点
    make_script(
        tmp / "badtool",
        "badtool",
        """
        [tool.slimel.script]
        id = "badtool"
        type = "tool"
    """,
        "def run(ctx): raise RuntimeError('x')\n",
    )
    mgr2 = ScriptManager(SlimeConfig(), tmp / "badtool", tmp / "cfg2")
    mgr2.load_all()
    bt = mgr2.get_script("badtool")
    r1 = mgr2.run_tool("badtool", MockCtx(mgr2.config_store))
    r2 = mgr2.run_tool("badtool", MockCtx(mgr2.config_store))
    check("tool 失败不熔断、仍可再次执行", r1 is False and r2 is False and not bt.broken)
    shutil.rmtree(tmp, ignore_errors=True)


def test_brain_cycle():
    clear_script_registry()
    print("\n[3] brain 型脚本启用 / 每帧 / 停用")
    tmp = Path(tempfile.mkdtemp())
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    mgr.config_store.set("emotion_cycle", "interval", 0.1)
    enabled = mgr.toggle_brain("emotion_cycle", ctx)
    check("toggle 后为启用", enabled and len(mgr.active_brains) == 1)
    check("on_enable 立即设为 normal", ctx.expression == "normal", ctx.expression)
    # 推进超过间隔
    exprs = set()
    for _ in range(30):
        mgr.update_brains(ctx, 0.05)
        exprs.add(ctx.expression)
    check("随时间切换到多种表情", len(exprs) >= 2, exprs)
    # 停用
    mgr.toggle_brain("emotion_cycle", ctx)
    check("停用后 active_brains 清空", len(mgr.active_brains) == 0)
    check("on_disable 复位 normal", ctx.expression == "normal")
    # 启用状态已持久化
    meta = mgr.config_store.get_meta("emotion_cycle")
    check("启用状态持久化(False)", meta.get("enabled") is False, meta)
    shutil.rmtree(tmp, ignore_errors=True)


def test_breaker():
    clear_script_registry()
    print("\n[4] brain 异常熔断（tripped 语义）")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(
        scripts,
        "bad_brain",
        """
        [tool.slimel.script]
        id = "bad_brain"
        name = "坏脑"
        type = "brain"
        entry = "bad_brain:update"
        [project]
        name = "bad_brain"
        dependencies = []
    """,
        """
        n = 0
        def update(ctx, dt):
            global n
            n += 1
            raise RuntimeError("boom")
    """,
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    bad = mgr.get_script("bad_brain")
    check("坏脚本加载时未 broken/tripped", not bad.broken and not bad.tripped)
    mgr.toggle_brain("bad_brain", ctx)
    for _ in range(5):
        mgr.update_brains(ctx, 0.016)
    check(
        "连续失败 5 次后熔断为 tripped（非 broken）",
        bad.tripped and not bad.broken and bad not in mgr.active_brains,
        f"broken={bad.broken} tripped={bad.tripped}",
    )
    item = next(i for i in mgr.get_menu_items() if i["script_id"] == "bad_brain")
    check("菜单显示熔断并带 tripped 字段", item["tripped"] and item["label"].startswith("[熔断]"), item["label"])
    # 手动重新启用（等同菜单点击）清除熔断
    mgr.toggle_brain("bad_brain", ctx)
    check("重启用清除 tripped/fail_count", not bad.tripped and bad.fail_count == 0 and bad in mgr.active_brains)
    shutil.rmtree(tmp, ignore_errors=True)


def test_unload_reclaim():
    clear_script_registry()
    print("\n[5] 卸载回收编号 / reload")
    tmp = Path(tempfile.mkdtemp())
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, tmp / "cfg")
    mgr.load_all()
    base_ec = mgr.get_script("emotion_cycle").base_id
    mgr.unload_script("emotion_cycle")
    check("卸载后脚本移除", mgr.get_script("emotion_cycle") is None)
    check("编号已回收", mgr.allocator.get_base_id("emotion_cycle") is None)
    check("配置文件保留(策略A)", (tmp / "cfg" / "emotion_cycle.json").exists())
    # 重新加载，编号被 particle_burst 之后的新脚本复用低地址
    mgr.load_all()
    ec = mgr.get_script("emotion_cycle")
    check("重装后仍从 20000 起（与 particle_burst 排序后）", ec.base_id == base_ec, ec.base_id)
    shutil.rmtree(tmp, ignore_errors=True)


def test_bad_metadata_and_missing_dep():
    clear_script_registry()
    print("\n[6] 坏元数据 / 缺依赖容错")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    # id 非法
    make_script(
        scripts,
        "bad id",
        """
        [tool.slimel.script]
        id = "bad id"
        type = "tool"
        [project]
        name = "x"
    """,
        "def run(ctx): pass\n",
    )
    # 缺依赖
    make_script(
        scripts,
        "need_dep",
        """
        [tool.slimel.script]
        id = "need_dep"
        name = "缺依赖脚本"
        type = "tool"
        [project]
        name = "need_dep"
        dependencies = ["definitely_not_installed_xyz"]
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    ids = mgr.load_all()
    check("非法 id 脚本被拒绝", "bad id" not in ids and "need_dep" in ids)
    nd = mgr.get_script("need_dep")
    check("缺依赖脚本标记 broken", nd is not None and nd.broken)
    check("记录缺失依赖名", "definitely_not_installed_xyz" in nd.missing_deps, nd.missing_deps)
    shutil.rmtree(tmp, ignore_errors=True)


def test_bad_slot_does_not_break_global_load():
    clear_script_registry()
    print("\n[7] 非法 slot_size / 加载兜底不炸全局")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    # slot_size 非数字（旧版会抛 ValueError 炸穿 load_all）
    make_script(
        scripts,
        "bad_slot",
        """
        [tool.slimel.script]
        id = "bad_slot"
        slot_size = "not-a-number"
    """,
        "def run(ctx): pass\n",
    )
    # slot_size 非正数
    make_script(
        scripts,
        "zero_slot",
        """
        [tool.slimel.script]
        id = "zero_slot"
        slot_size = 0
    """,
        "def run(ctx): pass\n",
    )
    # 其后的正常脚本必须照常加载
    make_script(
        scripts,
        "good_after",
        """
        [tool.slimel.script]
        id = "good_after"
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    ids = mgr.load_all()
    check("非法 slot 脚本被拒绝", "bad_slot" not in ids and "zero_slot" not in ids, ids)
    check("后续正常脚本不受影响照常加载", ids == ["good_after"], ids)
    check("正常脚本仍从 20000 起编号", mgr.get_script("good_after").base_id == 20000)
    shutil.rmtree(tmp, ignore_errors=True)


def test_slot_auto_expand():
    clear_script_registry()
    print("\n[8] 编号弹性扩容 / 搬迁 / 配置值不丢 / 无重复编号")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    # 首版：slot_size=2，只声明 1 项
    make_script(
        scripts,
        "grow",
        """
        [tool.slimel.script]
        id = "grow"
        type = "brain"
        slot_size = 2
        [tool.slimel.script.settings.k0]
        vtype = "float"
        default = 0.5
    """,
        "def update(ctx, dt): pass\n",
    )
    # 邻居占住紧邻高地址，迫使 grow 扩容时搬迁
    make_script(
        scripts,
        "neighbor",
        """
        [tool.slimel.script]
        id = "neighbor"
        slot_size = 4
        [tool.slimel.script.settings.n0]
        vtype = "int"
        default = 1
    """,
        "def run(ctx): pass\n",
    )
    cfg_dir = tmp / "cfg"
    mgr = ScriptManager(SlimeConfig(), scripts, cfg_dir)
    mgr.load_all()
    grow = mgr.get_script("grow")
    nb = mgr.get_script("neighbor")
    check("初始 grow 占 2 槽从 20000 起", grow.base_id == 20000 and grow.slot_size == 2)
    check("neighbor 紧随其后 20002", nb.base_id == 20002, nb.base_id)
    # 用户改过 k0 的值
    mgr.config_store.set("grow", "k0", 9.9)
    mgr.flush_config()

    # 第二版：grow 声明 6 个合法项（>2 槽），且 neighbor 堵在 20002 → 必须搬迁
    decl = "\n".join(f'[tool.slimel.script.settings.k{i}]\nvtype="float"\ndefault={i}\n' for i in range(6))
    (scripts / "grow" / "pyproject.toml").write_text(
        textwrap.dedent(f"""
        [tool.slimel.script]
        id = "grow"
        type = "brain"
        slot_size = 2
        {decl}
    """),
        encoding="utf-8",
    )
    mgr.load_all()
    grow = mgr.get_script("grow")
    nb = mgr.get_script("neighbor")
    grow_ids = [s.id for s in grow.settings_spec]
    nb_ids = [s.id for s in SCRIPT_SETTINGS if s.key.startswith("neighbor.")]
    all_ids = [s.id for s in SCRIPT_SETTINGS]
    check("grow 实际槽位扩到 6", grow.slot_size == 6, grow.slot_size)
    check("grow 因后方被堵而搬迁（离开 20000）", grow.base_id != 20000, grow.base_id)
    check("grow 6 项编号连续", grow_ids == list(range(grow.base_id, grow.base_id + 6)), grow_ids)
    check("全局编号无重复", len(all_ids) == len(set(all_ids)), all_ids)
    check("两脚本编号段不重叠", not (set(grow_ids) & set(nb_ids)), f"{grow_ids} vs {nb_ids}")
    check(
        "用户旧值按 key 保留（k0=9.9）", mgr.config_store.get("grow", "k0") == 9.9, mgr.config_store.get("grow", "k0")
    )
    check("新增键用 default 补全（k5=5）", mgr.config_store.get("grow", "k5") == 5)

    # 全新加载场景：声明 52 项（>默认 50），第二脚本编号接续不重叠。
    # 目录按名字典序扫描，命名 a_big / z_after 保证扩容脚本先加载。
    scripts2 = tmp / "s2"
    big_decl = "".join(f'[tool.slimel.script.settings.j{i}]\nvtype="float"\ndefault=0\n' for i in range(52))
    make_script(
        scripts2,
        "a_big",
        f"""
        [tool.slimel.script]
        id = "a_big"
        {big_decl}
    """,
        "def run(ctx): pass\n",
    )
    make_script(
        scripts2,
        "z_after",
        """
        [tool.slimel.script]
        id = "z_after"
        [tool.slimel.script.settings.a]
        vtype = "int"
        default = 1
    """,
        "def run(ctx): pass\n",
    )
    mgr2 = ScriptManager(SlimeConfig(), scripts2, tmp / "cfg2")
    mgr2.load_all()
    big = mgr2.get_script("a_big")
    after = mgr2.get_script("z_after")
    check("52 项自动扩到 52 槽", big.slot_size == 52 and len(big.settings_spec) == 52)
    check(
        "后续脚本从扩容段之后接续（20052）",
        after.base_id == 20052 and after.settings_spec[0].id == 20052,
        (after.base_id, after.settings_spec),
    )
    mgr2_ids = [s.id for s in big.settings_spec] + [s.id for s in after.settings_spec]
    check("本次加载两脚本编号不重叠", len(mgr2_ids) == len(set(mgr2_ids)))
    shutil.rmtree(tmp, ignore_errors=True)


def test_entry_relative_root():
    clear_script_registry()
    print("\n[9] entry 相对脚本包根解析")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    # helper:run 指向 helper.py（旧版会静默绑到 __init__ 的 run）
    make_script(
        scripts,
        "sub_entry",
        """
        [tool.slimel.script]
        id = "sub_entry"
        entry = "helper:run"
    """,
        """
        def run(ctx):
            return 'init'
    """,
        files={"helper.py": "def run(ctx): return 'helper-ok'\n"},
    )
    # 子包路径 a.b:func
    make_script(
        scripts,
        "pkg_entry",
        """
        [tool.slimel.script]
        id = "pkg_entry"
        entry = "core.logic:run"
    """,
        """
        def run(ctx):
            return 'init'
    """,
        files={"core/__init__.py": "", "core/logic.py": "def run(ctx): return 'pkg-ok'\n"},
    )
    # 指向不存在的子模块 → broken
    make_script(
        scripts,
        "ghost_entry",
        """
        [tool.slimel.script]
        id = "ghost_entry"
        entry = "ghost:run"
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    se = mgr.get_script("sub_entry")
    pe = mgr.get_script("pkg_entry")
    ge = mgr.get_script("ghost_entry")
    check("helper:run 未 broken", not se.broken, se.last_error)
    check("helper:run 绑定到 helper 子模块", se.module.run(None) == "helper-ok", se.module.run(None))
    check("core.logic:run 绑定到子包模块", not pe.broken and pe.module.run(None) == "pkg-ok", pe.last_error)
    check("缺失子模块标记 broken", ge.broken and "导入失败" in (ge.last_error or ""), ge.last_error)
    shutil.rmtree(tmp, ignore_errors=True)


def test_settings_validation():
    clear_script_registry()
    print("\n[10] settings 声明校验（非法项跳过、不占编号）")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(
        scripts,
        "validated",
        """
        [tool.slimel.script]
        id = "validated"
        [tool.slimel.script.settings.a]
        vtype = "float"
        default = 1.0
        [tool.slimel.script.settings."bad.key"]
        vtype = "float"
        [tool.slimel.script.settings.b]
        vtype = "not_a_type"
        [tool.slimel.script.settings.c]
        vtype = "int"
        default = 3
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    inst = mgr.get_script("validated")
    keys = [s.key for s in inst.settings_spec]
    ids = [s.id for s in inst.settings_spec]
    check("非法键名/非法 vtype 被跳过", keys == ["validated.a", "validated.c"], keys)
    check("非法项不占编号（合法项连续 20000/20001）", ids == [20000, 20001], ids)
    check("脚本本身仍可加载（未 broken）", not inst.broken)
    shutil.rmtree(tmp, ignore_errors=True)


def test_permissions_menu():
    clear_script_registry()
    print("\n[11] permissions 知情声明")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(
        scripts,
        "danger",
        """
        [tool.slimel.script]
        id = "danger"
        [tool.slimel.script.permissions]
        network = true
        filesystem = false
    """,
        "def run(ctx): pass\n",
    )
    make_script(
        scripts,
        "safe",
        """
        [tool.slimel.script]
        id = "safe"
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    items = {i["script_id"]: i for i in mgr.get_menu_items()}
    check("危险脚本 danger 标记为 True", items["danger"]["danger"] is True)
    check("permissions 原样输出", items["danger"]["permissions"].get("network") is True)
    check("菜单名追加「高权限」标记", "高权限" in items["danger"]["label"], items["danger"]["label"])
    check("安全脚本无标记", items["safe"]["danger"] is False and "高权限" not in items["safe"]["label"])
    shutil.rmtree(tmp, ignore_errors=True)


def test_multi_brain_order():
    clear_script_registry()
    print("\n[12] 多 brain 并行按菜单名顺序执行")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(
        scripts,
        "zeta",
        """
        [tool.slimel.script]
        id = "zeta"
        type = "brain"
    """,
        """
        def update(ctx, dt):
            ctx.log.append('zeta')
    """,
    )
    make_script(
        scripts,
        "alpha",
        """
        [tool.slimel.script]
        id = "alpha"
        type = "brain"
    """,
        """
        def update(ctx, dt):
            ctx.log.append('alpha')
    """,
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    ctx.log = []
    mgr.toggle_brain("alpha", ctx)
    mgr.toggle_brain("zeta", ctx)
    mgr.update_brains(ctx, 0.016)
    # get_menu_items 按 name 排序：alpha 在 zeta 前；active_brains 按启用顺序，
    # 这里断言两个 brain 都被执行，且按菜单名字典序 alpha→zeta
    check("两个 brain 同帧都执行", ctx.log == ["alpha", "zeta"], ctx.log)
    shutil.rmtree(tmp, ignore_errors=True)


def test_review_hardening():
    """代码审查加固：非表 permissions/settings 容错、加载期 broken 不可直接
    启用、编号分配失败时原始 settings 声明仍保留（供自愈重建）。"""
    from slime.script.id_allocator import IDAllocationError

    tmp = Path(tempfile.mkdtemp())
    scripts, cfg = tmp / "scripts", tmp / "cfg"

    # case1：permissions/settings 写成非表（字符串/数组），不炸、按空处理
    make_script(
        scripts,
        "badtypes",
        """
        [tool.slimel.script]
        id = "badtypes"
        name = "BadTypes"
        type = "tool"
        permissions = "not-a-table"
        settings = [1, 2, 3]
        """,
        "def run(ctx):\n    pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, cfg)
    ids = mgr.load_all()
    check("非表声明脚本仍登记", ids == ["badtypes"], ids)
    inst = mgr.get_script("badtypes")
    check("非表 permissions 规整为空 dict", inst.permissions == {})
    check("非表 settings 无设置项", inst.settings_spec == [])
    item = mgr.get_menu_items()[0]
    check("非表 permissions 不标 danger", item["danger"] is False)

    # case2：brain 模块导入期硬失败（module=None），toggle 不得直接启用
    make_script(
        scripts,
        "brokenbrain",
        """
        [tool.slimel.script]
        id = "brokenbrain"
        name = "BrokenBrain"
        type = "brain"
        """,
        "raise RuntimeError('import boom')\n",
    )
    mgr2 = ScriptManager(SlimeConfig(), scripts, tmp / "cfg2")
    mgr2.load_all()
    bi = mgr2.get_script("brokenbrain")
    check("导入失败 brain 标记 broken", bi.broken and bi.module is None)
    ctx = MockCtx(mgr2.config_store)
    result = mgr2.toggle_brain("brokenbrain", ctx)
    check("加载期 broken 拒绝启用（返回 False）", result is False)
    check("拒绝后 enabled 仍为 False", bi.enabled is False)
    check("拒绝后不进 active_brains", bi not in mgr2.active_brains)

    # case3：编号分配失败时，原始 settings_decl 已提前挂上（M3），
    # 便于 load_all 统一重建时拿到真实声明
    s3 = tmp / "s3"
    make_script(
        s3,
        "nocap",
        """
        [tool.slimel.script]
        id = "nocap"
        name = "NoCap"
        type = "tool"
        [tool.slimel.script.settings.k1]
        vtype = "float"
        default = 1.0
        """,
        "def run(ctx):\n    pass\n",
    )
    mgr3 = ScriptManager(SlimeConfig(), s3, tmp / "cfg3")

    def _boom(*a, **k):
        raise IDAllocationError("模拟编号池不足")

    mgr3.allocator.ensure_capacity = _boom
    inst3 = mgr3.load_script(s3 / "nocap")
    check("编号失败返回 broken 实例", inst3 is not None and inst3.broken)
    check("编号失败仍保留原始 settings 声明", "k1" in inst3.settings_decl, inst3.settings_decl)
    shutil.rmtree(tmp, ignore_errors=True)


def test_custom_menu():
    """脚本自定义任务菜单：无 run 也可加载、菜单规整、动作后台执行/防重入、
    运行中禁用、普通 tool 兼容。"""
    tmp = Path(tempfile.mkdtemp())
    scripts, cfg = tmp / "scripts", tmp / "cfg"
    started = threading.Event()
    release = threading.Event()

    # 自定义菜单脚本：没有 run，只有 get_menu/on_action
    make_script(
        scripts,
        "tasks",
        """
        [tool.slimel.script]
        id = "tasks"
        name = "Tasks"
        type = "tool"
        """,
        """
        import time
        DONE = {'v': False}
        def get_menu(ctx):
            return [
                {'id': 'job', 'label': '任务' + ('（完成）' if DONE['v'] else '')},
                ('open', '打开目录'),
                'plain_str',
                {'id': '', 'label': '空id应跳过'},
                12345,
            ]
        def on_action(ctx, aid):
            if aid == 'job':
                ctx.started.set()
                ctx.release.wait(timeout=5)
                DONE['v'] = True
        """,
    )
    # 只有 get_menu 没有 on_action：不算可用自定义菜单，且无 run → broken
    make_script(
        scripts,
        "menuonly",
        """
        [tool.slimel.script]
        id = "menuonly"
        name = "MenuOnly"
        type = "tool"
        """,
        "def get_menu(ctx):\n    return []\n",
    )
    # 普通 tool（run），向后兼容
    make_script(
        scripts,
        "plain",
        """
        [tool.slimel.script]
        id = "plain"
        name = "Plain"
        type = "tool"
        """,
        "def run(ctx):\n    ctx.ran = True\n",
    )

    class Ctx:
        refreshes = 0
        ran = False

        def request_script_menu_refresh(self):
            self.refreshes += 1

    mgr = ScriptManager(SlimeConfig(), scripts, cfg)
    mgr.load_all()
    tasks = mgr.get_script("tasks")
    menuonly = mgr.get_script("menuonly")
    plain = mgr.get_script("plain")
    check("无 run 的自定义菜单脚本不 broken", not tasks.broken)
    check("仅 get_menu 无 on_action 且无 run → broken", menuonly.broken)
    check("普通 tool 不 broken", not plain.broken)
    by_id = {i["script_id"]: i for i in mgr.get_menu_items()}
    check("tasks 标记 custom_menu", by_id["tasks"]["custom_menu"] is True)
    check("plain 非 custom_menu", by_id["plain"]["custom_menu"] is False)
    check("tasks 菜单名带 ▤ 进入符号", by_id["tasks"]["label"].startswith("▤"))

    ctx = Ctx()
    ctx.started = started
    ctx.release = release
    acts = mgr.get_action_menu("tasks", ctx)
    labels = [a["id"] for a in acts]
    check("菜单规整（dict/元组/字符串，过滤空id与非法项）", labels == ["job", "open", "plain_str"], labels)

    # 后台执行 + 防重入
    r1 = mgr.invoke_action("tasks", "job", ctx)
    check("动作触发成功", r1 is True)
    check("动作进入运行中集合", started.wait(2.0))
    time.sleep(0.1)
    running_menu = mgr.get_action_menu("tasks", ctx)
    job_item = next(a for a in running_menu if a["id"] == "job")
    check("运行中动作被禁用", job_item["enabled"] is False)
    check("运行中动作标注 ⏳", "⏳" in job_item["label"])
    r2 = mgr.invoke_action("tasks", "job", ctx)
    check("运行中重复触发被拒", r2 is False)
    release.set()
    for _ in range(50):
        if not tasks.running_actions:
            break
        time.sleep(0.05)
    check("动作结束后运行集合清空", tasks.running_actions == set())
    final = next(a for a in mgr.get_action_menu("tasks", ctx) if a["id"] == "job")
    check("结束后菜单动态刷新为完成态", "完成" in final["label"], final["label"])
    check("开始+结束各刷新一次（≥2）", ctx.refreshes >= 2, ctx.refreshes)
    check("普通 tool 仍可 run_tool", mgr.run_tool("plain", ctx) and ctx.ran)
    mgr.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_message_hub():
    """脚本声明 receive 通道 → 加载即向 MessageHub 注册、卸载即注销，
    dispatch 能路由到脚本 on_message，未声明通道/无 on_message 正确处理。"""
    tmp = Path(tempfile.mkdtemp())
    scripts, cfg = tmp / "scripts", tmp / "cfg"
    make_script(
        scripts,
        "receiver",
        """
        [tool.slimel.script]
        id = "receiver"
        name = "Receiver"
        type = "tool"

        [tool.slimel.script.receive]
        channels = ["cookie", "event"]
        """,
        """
        INBOX = []
        def get_menu(ctx):
            return [('noop', '占位')]
        def on_action(ctx, aid):
            pass
        def on_message(ctx, channel, payload):
            INBOX.append((channel, payload))
        """,
    )
    # 声明了通道但没实现 on_message
    make_script(
        scripts,
        "nohandler",
        """
        [tool.slimel.script]
        id = "nohandler"
        name = "NoHandler"
        type = "tool"

        [tool.slimel.script.receive]
        channels = ["cookie"]
        """,
        "def run(ctx):\n    pass\n",
    )

    mgr = ScriptManager(SlimeConfig(), scripts, cfg)
    mgr.hub.port = _free_port()  # 用空闲端口，避免与真机/并发冲突
    mgr.load_all()
    recv = mgr.get_script("receiver")
    check("receiver 解析出两个通道", set(recv.receive_channels) == {"cookie", "event"}, recv.receive_channels)
    check("receiver 识别 on_message", recv.has_on_message)
    check("加载后 hub 已注册通道", mgr.hub.registered_channels("receiver") == {"cookie", "event"})
    check("有通道后 hub 懒启动监听", mgr.hub.is_running)
    noh = mgr.get_script("nohandler")
    check("缺 on_message 者识别为无接收钩子", not noh.has_on_message)
    check("缺 on_message 者不向 hub 注册", mgr.hub.registered_channels("nohandler") == set())

    # dispatch 路由到脚本模块
    ok, info = mgr.hub.dispatch("receiver", "cookie", {"k": 1}, None)
    check("已声明通道 dispatch 成功", ok, info)
    mod = recv.module
    check("on_message 收到消息", mod.INBOX == [("cookie", {"k": 1})], mod.INBOX)
    ok2, _ = mgr.hub.dispatch("receiver", "undeclared", None, None)
    check("未声明通道 dispatch 失败", ok2 is False)

    # HTTP 层：OPTIONS 预检放行 + CORS/PNA 头；错 token 404/403
    import urllib.request, urllib.error

    base = f"http://127.0.0.1:{mgr.hub.port}"
    opt = urllib.request.Request(base + "/msg/receiver/cookie", method="OPTIONS")
    with urllib.request.urlopen(opt, timeout=5) as r:
        check("OPTIONS 预检返回 204", r.status == 204, r.status)
        check("预检带 PNA 放行头", r.headers.get("Access-Control-Allow-Private-Network") == "true")
    bad = urllib.request.Request(
        base + "/msg/receiver/cookie", data=b"{}", method="POST", headers={"X-Report-Token": "wrong"}
    )
    try:
        urllib.request.urlopen(bad, timeout=5)
        check("错 token 返回 403", False)
    except urllib.error.HTTPError as e:
        check("错 token 返回 403", e.code == 403, e.code)

    # 卸载即注销；全部注销后 hub 停止
    mgr.unload_script("receiver")
    check("卸载后注销通道", mgr.hub.registered_channels("receiver") == set())
    check("最后通道注销后 hub 停止", not mgr.hub.is_running)
    mgr.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)


def test_dependency_installer():
    """16. 缺依赖自动安装：需求串解析、pip 命令构造、缺依赖标签/原始依赖留存。"""
    clear_script_registry()
    print("\n[16] 缺依赖自动安装")
    from slime.script import PipInstaller, pip_requirement

    # pip_requirement：切掉 :导入名、保留版本约束、去空白
    check("pip名:导入名 切后缀", pip_requirement("pycryptodome:Crypto") == "pycryptodome")
    check("保留版本约束", pip_requirement("requests>=2.0") == "requests>=2.0")
    check("去空白", pip_requirement("  xlwt ") == "xlwt")

    # 构造 pip 命令：当前解释器 -m pip install + 进度条 + 去重保序
    ins = PipInstaller(["pycryptodome:Crypto", "requests>=2.0", "requests>=2.0", " xlwt "], "")
    check("需求去重保序", ins.requirements == ["pycryptodome", "requests>=2.0", "xlwt"], ins.requirements)
    cmd = ins._build_command()
    check("用当前解释器 -m pip", cmd[:3] == [sys.executable, "-m", "pip"])
    check("含 install", "install" in cmd)
    check("强制进度条", "--progress-bar" in cmd and "on" in cmd)
    check("需求进命令", "pycryptodome" in cmd and "xlwt" in cmd)
    check("无镜像时不加 index-url", "--index-url" not in cmd)
    ins2 = PipInstaller(["xlwt"], "https://pypi.tuna.tsinghua.edu.cn/simple")
    cmd2 = ins2._build_command()
    check(
        "指定镜像时加 index-url",
        "--index-url" in cmd2 and cmd2[cmd2.index("--index-url") + 1] == "https://pypi.tuna.tsinghua.edu.cn/simple",
    )

    # 缺依赖脚本：标签 [缺依赖]，且原始 dependencies 留存供安装
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(
        scripts,
        "need_dep",
        """
        [tool.slimel.script]
        id = "need_dep"
        name = "缺依赖脚本"
        type = "tool"
        [project]
        name = "need_dep"
        dependencies = ["definitely_not_installed_xyz:dnxyz", "xlwt"]
    """,
        "def run(ctx): pass\n",
    )
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    nd = mgr.get_script("need_dep")
    check("缺依赖 broken", nd.broken and nd.missing_deps == ["definitely_not_installed_xyz", "xlwt"], nd.missing_deps)
    check("标签为 [缺依赖]", nd.menu_label().startswith("[缺依赖]"), nd.menu_label())
    check(
        "原始依赖留存（含 :导入名）", nd.dependencies == ["definitely_not_installed_xyz:dnxyz", "xlwt"], nd.dependencies
    )
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_load_and_registry()
    test_tool_run()
    test_brain_cycle()
    test_breaker()
    test_unload_reclaim()
    test_bad_metadata_and_missing_dep()
    test_bad_slot_does_not_break_global_load()
    test_slot_auto_expand()
    test_entry_relative_root()
    test_settings_validation()
    test_permissions_menu()
    test_multi_brain_order()
    test_review_hardening()
    test_custom_menu()
    test_message_hub()
    test_dependency_installer()
    print(f"\n{'=' * 50}\n结果：{PASS} 通过，{FAIL} 失败")
    sys.exit(1 if FAIL else 0)
