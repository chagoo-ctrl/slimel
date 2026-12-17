# 参与贡献（Contributing）

感谢你对 Slimel 感兴趣。Slimel 是一个 PySide6 桌面悬浮球，核心是一个**脚本系统**——
大多数新功能不需要改 core，写一个脚本包就行。

## 先选对入口

| 想做的事 | 入口 |
|---|---|
| 报告 bug / 提需求 | GitHub Issues（请附：Windows 版本、Python 版本、复现步骤、`update.log` 相关片段） |
| 写一个新脚本（tool / brain） | 按 [slime/script/SCRIPT_GUIDE.md](slime/script/SCRIPT_GUIDE.md) 写包，可独立发布，不必 PR 进本仓库 |
| 修 core 的 bug | Fork → 改 → 跑全量测试 → PR |
| 改进文档 | 直接 PR |

## 脚本包的最低要求

- 目录结构：`pyproject.toml` + `__init__.py`（见 SCRIPT_GUIDE.md 模板）。
- 在 `[tool.slimel.script]` 里如实声明 `type`、`permissions`；用到网络/文件系统/子进程必须声明。
- 自带使用说明；涉及第三方依赖的在 `pyproject.toml` 的 `dependencies` 声明（脚本菜单支持一键安装）。
- 不要打包 cookie、密钥、打印令牌等凭据。

## core 修改的约定

1. **测试先行**：仓库有架构护栏 + 多套单测。改动前先跑一遍基线确认全绿。
2. **相对导入**：`slime/` 包内部互相引用一律 `from .xxx`；包外代码用 `from slime import ...`。
3. **配置规则**：新设置项要在 `config.py` 的 `SlimeConfig` + `SettingSpec` 注册表里登记唯一编号，
   遵守编号段约定（脚本设置 20000~40000 走 `script/registry.py`）。
4. **无 Qt 依赖的纯逻辑**尽量放 `physics.py` 这类模块，保持可单测。
5. **渲染改动**注意坐标系约定，见 [DEV.md](DEV.md)。

## 测试

```bash
bash run_tests.sh                        # 一键回归（Windows 用 run_tests.bat）
python test_architecture.py              # 架构护栏（纯静态 AST，无需 GUI）
QT_QPA_PLATFORM=offscreen pytest -v      # pytest 一次性收集
```

提交 PR 前必须全量通过；GUI 用例在无显示环境用 `QT_QPA_PLATFORM=offscreen`。

## 许可

向本仓库提交代码即表示你同意以 [MIT License](LICENSE) 授权你的贡献。
