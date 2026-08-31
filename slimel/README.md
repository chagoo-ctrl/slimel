# Slimel — 像素风天蓝色发光水球悬浮球

PySide6 透明置顶桌面悬浮球：弹性膜交互、长按悬挂水滴、甩出撞边粘墙、松手下坠弹跳、右键本体变形菜单、Liquid Glass 折射与光标倒影。

## 快速开始

```bash
# 依赖：PySide6 + numpy（PySide6 必须用官方源，清华源没有）
pip install PySide6 numpy -i https://pypi.org/simple/

# 在 slimel/ 目录下运行（代码用 from slime import ... 绝对包导入）
cd slimel
python slime_ball.py
```

- Python ≥ 3.10
- numpy ≥ 1.16（`np.interp(period=...)` 需要）
- Python 3.10 另需 `tomli`（3.11+ 用标准库 tomllib，依赖已自动声明）

## 交互

| 操作 | 效果 |
|------|------|
| 左键短按拖动 | 拖动球 |
| 长按 0.35s | 进入水滴悬挂（质心下垂+惯性晃动） |
| 悬挂时高速松手 | 甩出（FLY，撞边粘墙） |
| 悬挂时低速松手 | 下坠弹跳（FALL） |
| 粘墙后左键撕下 | 脱离墙壁（有撕下保护） |
| 右键 | 打开/关闭菜单（本体变形为圆角矩形面板） |

菜单「设置」包含「演示」（自动播放表情/触手/多边形序列）、「漫游」（自主飞行巡逻）；「脚本」子菜单动态列出已安装的扩展脚本；另有「退出」。

## 项目结构

```
slime_ball.py            主窗口 QWidget：窗口标志/鼠标事件/主循环编排
slime/
├── __init__.py          导出 SlimeConfig / SettingSpec / SETTINGS / 查询接口
├── config.py            SlimeConfig dataclass + SettingSpec 元数据注册表
├── physics.py           无 QWidget 依赖的数学/几何工具
├── boundary.py          ScreenBoundary：屏幕圆角矩形约束
├── particles.py         ParticleSystem：发射/更新/绘制
├── shapes.py            身体轮廓构造 + 倒影几何工具
├── renderer.py          SlimeRenderer：辉光/身体/折射/玻璃光/高光/倒影/涟漪/眼睛
├── interaction.py       膜交互：出入迟滞/凹陷顶出/wake/眼睛基准与钳制/涟漪/粒子
├── capture.py           ScreenCapture：降频抓屏（affinity/opacity）
├── lens.py              球面透镜扭曲（numpy 径向重映射）
├── cursor_capture.py    Windows 系统光标图案抓取
├── menu.py              SlimeMenu：菜单项/布局/命中/动画/文字/屏幕边缘避让
├── states.py            状态常量 + 每状态 update 函数 + STATE_UPDATERS 分发表
├── demo.py              脚本化演示控制器
├── wander.py            自主漫游控制器（IDLE→FLY→STICK 循环 + 动效意图）
└── script/              脚本系统（模块化脚本总成）
    ├── manager.py       ScriptManager：扫描/加载/卸载/调用/异常熔断/菜单数据
    ├── config_store.py  每脚本一个 JSON 的配置读写与持久化
    ├── id_allocator.py  20000~40000 设置编号段的分配与回收
    ├── registry.py      独立的 SCRIPT_SETTINGS 注册表
    ├── SCRIPT_GUIDE.md  脚本开发指南（规范/字段/接口/模板）
    └── scripts/         用户脚本目录（每个子目录是一个脚本包）
```

## 配置

所有可调参数集中在 `slime/config.py` 的 `SlimeConfig` dataclass，每项有唯一编号和 `SettingSpec` 元数据。运行时通过 `w.cfg.xxx` 访问。

```python
from slime import get_editable_settings, get_setting_by_id
get_editable_settings(w.cfg)   # 所有可自定义设置
get_setting_by_id(8009)        # 按编号查 SettingSpec
```

## 扩展
- **脚本系统（推荐）**：在 `slime/script/scripts/` 放入「`pyproject.toml` + `__init__.py`」目录包即可被自动加载，右键「脚本」菜单调用。`tool` 型点击执行一次 `run(ctx)`，`brain` 型启用后每帧执行 `update(ctx, dt)`；脚本配置项自动注册到独立的 `SCRIPT_SETTINGS`（编号 20000~40000）并持久化。完整规范见 [slime/script/SCRIPT_GUIDE.md](slime/script/SCRIPT_GUIDE.md)。

- **行为树/AI**：实现 `update(ctx, dt)` 方法，赋值 `w.brain = MyBrain()`。brain 只读状态+写意图字段（`expression`/`poly_sides`/`tentacles`/`desired_vx/vy` 等），不直接改几何。
- **新状态**：在 `states.py` 加常量+updater+注册，详见 `DEV.md §12.1`。
- **新表情**：在 `renderer.py` 加常量+`_draw_eye_*` 方法+分发分支。

## 开发者文档

完整架构、坐标系统、模块依赖、ctx 属性契约、状态机、渲染管线、配置规则等详见 [DEV.md](DEV.md)。

## 测试

```bash
cd slimel
python test_smoke.py             # 离屏冒烟测试
python test_script_system.py    # 脚本系统测试（编号/配置/加载/熔断）
pytest -v                        # pytest 方式运行全部测试
```

## 许可

MIT
