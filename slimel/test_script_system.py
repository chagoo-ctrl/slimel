"""脚本系统（slime.script）集成测试。

不启动真实悬浮球窗口，用 MockCtx 模拟脚本所需的 ctx 接口，覆盖：
1. 示例脚本扫描加载、编号分配、SCRIPT_SETTINGS 注册、默认配置初始化；
2. tool 型脚本执行；
3. brain 型脚本启用 / 每帧调用 / 停用；
4. brain 异常熔断（连续失败 5 次自动禁用）；
5. 卸载回收编号、reload_all；
6. 缺依赖 / 坏元数据脚本的容错。

运行：
    cd slimel
    python test_script_system.py
"""
import logging
import shutil
import sys
import tempfile
import textwrap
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

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

from slime import SlimeConfig
from slime.script import (ScriptManager, SCRIPT_SETTINGS,
                          get_script_setting_by_id)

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


def make_script(base: Path, sid: str, toml: str, code: str):
    d = base / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "pyproject.toml").write_text(textwrap.dedent(toml), encoding="utf-8")
    (d / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return d


def test_load_and_registry():
    print("\n[1] 加载示例脚本 / 编号 / 注册表 / 默认配置")
    tmp = Path(tempfile.mkdtemp())
    cfg_dir = tmp / "cfg"
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, cfg_dir)
    ids = mgr.load_all(ctx=None)

    check("加载到 2 个示例脚本", set(ids) == {"emotion_cycle", "particle_burst"}, ids)
    ec = mgr.get_script("emotion_cycle")
    pb = mgr.get_script("particle_burst")
    check("emotion_cycle 为 brain 型", ec.type == "brain")
    check("particle_burst 为 tool 型", pb.type == "tool")
    check("两脚本均未 broken", not ec.broken and not pb.broken,
          f"{ec.last_error}/{pb.last_error}")
    check("首个脚本 base_id=20000", ec.base_id == 20000, ec.base_id)
    check("第二个脚本 base_id=20050", pb.base_id == 20050, pb.base_id)
    check("SCRIPT_SETTINGS 共 5 项(2+3)", len(SCRIPT_SETTINGS) == 5,
          len(SCRIPT_SETTINGS))
    spec = get_script_setting_by_id(20000)
    check("20000 号设置存在且 key 带命名空间",
          spec is not None and spec.key == "emotion_cycle.interval",
          spec.key if spec else None)
    check("默认配置已初始化 interval=1.5",
          mgr.config_store.get("emotion_cycle", "interval") == 1.5)
    check("编号状态文件已生成", (cfg_dir / "_allocator.json").exists())
    shutil.rmtree(tmp, ignore_errors=True)
    return mgr


def test_tool_run():
    print("\n[2] tool 型脚本执行")
    tmp = Path(tempfile.mkdtemp())
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    ok = mgr.run_tool("particle_burst", ctx)
    check("run_tool 返回成功", ok)
    check("粒子被发射 24 个", len(ctx.particles.emitted) == 1
          and ctx.particles.emitted[0][2] == 24, ctx.particles.emitted)
    check("涟漪被添加", len(ctx.ripples) == 1, ctx.ripples)
    # 修改配置后生效
    mgr.config_store.set("particle_burst", "count", 40)
    mgr.run_tool("particle_burst", ctx)
    check("修改配置后发射 40 个", ctx.particles.emitted[-1][2] == 40)
    shutil.rmtree(tmp, ignore_errors=True)


def test_brain_cycle():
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
    print("\n[4] brain 异常熔断")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    make_script(scripts, "bad_brain", """
        [tool.slimel.script]
        id = "bad_brain"
        name = "坏脑"
        type = "brain"
        entry = "bad_brain:update"
        [project]
        name = "bad_brain"
        dependencies = []
    """, """
        n = 0
        def update(ctx, dt):
            global n
            n += 1
            raise RuntimeError("boom")
    """)
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    mgr.load_all()
    ctx = MockCtx(mgr.config_store)
    bad = mgr.get_script("bad_brain")
    check("坏脚本加载时未 broken（运行期才出错）", not bad.broken)
    mgr.toggle_brain("bad_brain", ctx)
    for _ in range(5):
        mgr.update_brains(ctx, 0.016)
    check("连续失败 5 次后熔断", bad.broken and bad not in mgr.active_brains)
    # 手动重新启用会清除熔断
    mgr.toggle_brain("bad_brain", ctx)
    check("手动重启用清除 broken", not bad.broken and bad in mgr.active_brains)
    shutil.rmtree(tmp, ignore_errors=True)


def test_unload_reclaim():
    print("\n[5] 卸载回收编号 / reload")
    tmp = Path(tempfile.mkdtemp())
    mgr = ScriptManager(SlimeConfig(), SCRIPTS_DIR, tmp / "cfg")
    mgr.load_all()
    base_ec = mgr.get_script("emotion_cycle").base_id
    mgr.unload_script("emotion_cycle")
    check("卸载后脚本移除", mgr.get_script("emotion_cycle") is None)
    check("编号已回收", mgr.allocator.get_base_id("emotion_cycle") is None)
    check("配置文件保留(策略A)",
          (tmp / "cfg" / "emotion_cycle.json").exists())
    # 重新加载，编号被 particle_burst 之后的新脚本复用低地址
    mgr.load_all()
    ec = mgr.get_script("emotion_cycle")
    check("重装后仍从 20000 起（与 particle_burst 排序后）",
          ec.base_id == base_ec, ec.base_id)
    shutil.rmtree(tmp, ignore_errors=True)


def test_bad_metadata_and_missing_dep():
    print("\n[6] 坏元数据 / 缺依赖容错")
    tmp = Path(tempfile.mkdtemp())
    scripts = tmp / "scripts"
    # id 非法
    make_script(scripts, "bad id", """
        [tool.slimel.script]
        id = "bad id"
        type = "tool"
        [project]
        name = "x"
    """, "def run(ctx): pass\n")
    # 缺依赖
    make_script(scripts, "need_dep", """
        [tool.slimel.script]
        id = "need_dep"
        name = "缺依赖脚本"
        type = "tool"
        [project]
        name = "need_dep"
        dependencies = ["definitely_not_installed_xyz"]
    """, "def run(ctx): pass\n")
    mgr = ScriptManager(SlimeConfig(), scripts, tmp / "cfg")
    ids = mgr.load_all()
    check("非法 id 脚本被拒绝", "bad id" not in ids and "need_dep" in ids)
    nd = mgr.get_script("need_dep")
    check("缺依赖脚本标记 broken", nd is not None and nd.broken)
    check("记录缺失依赖名", "definitely_not_installed_xyz" in nd.missing_deps,
          nd.missing_deps)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_load_and_registry()
    test_tool_run()
    test_brain_cycle()
    test_breaker()
    test_unload_reclaim()
    test_bad_metadata_and_missing_dep()
    print(f"\n{'='*50}\n结果：{PASS} 通过，{FAIL} 失败")
    sys.exit(1 if FAIL else 0)
