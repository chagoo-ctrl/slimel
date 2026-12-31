"""主体「设置」子菜单构建（阶段 1.3 从 slime_ball 外迁；阶段四归入 ui/menu）。

只负责**主体**设置项（演示 / 漫游 / 文字可读性主题 / 菜单加粗）的条目构建与
文字主题的纯逻辑；「脚本」子菜单见 slime/script_host.py（ScriptMenuHost），
二者对称、泾渭分明。Layer0 叶子：运行时不 import 任何内部模块（仅 TYPE_CHECKING
注解），回调在运行时由 host 绑定。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Tuple

if TYPE_CHECKING:
    from slime_ball import SlimeBall

    from ...config import SlimeConfig

# 菜单文字可读性主题预设（名称, 描边, 阴影）：右键菜单循环切换（9019-9026）
TEXT_THEMES = [
    ("描边清晰", True, False),
    ("柔和阴影", False, True),
    ("原版无效果", False, False),
]


def current_text_theme_index(cfg: "SlimeConfig") -> int:
    """根据当前描边/阴影配置反查主题索引；自定义组合（如两者同开）归为 0。"""
    for i, (_, stroke, shadow) in enumerate(TEXT_THEMES):
        if cfg.ui.theme.text_stroke_enabled == stroke and cfg.ui.theme.text_shadow_enabled == shadow:
            return i
    return 0


def cycle_text_theme(cfg: "SlimeConfig") -> int:
    """把 cfg 的描边/阴影切到下一主题，返回新索引。"""
    idx = (current_text_theme_index(cfg) + 1) % len(TEXT_THEMES)
    _, stroke, shadow = TEXT_THEMES[idx]
    cfg.ui.theme.text_stroke_enabled = stroke
    cfg.ui.theme.text_shadow_enabled = shadow
    return idx


def build_settings_submenu(host: "SlimeBall") -> List[Tuple[str, object]]:
    """构造主体「设置」子菜单条目 ``[(label, payload), ...]``。

    回调均绑定到主窗口方法（演示/漫游开关、主题/加粗切换），切换类回调返回
    True 以保持菜单停留在设置页（由 SlimeMenu 页面保持机制处理）。
    「开机自启动」是独立 Layer2 子页，条目由 AutostartHost 组装（含脚本自定义项）。
    """
    theme_name = TEXT_THEMES[current_text_theme_index(host.cfg)][0]
    bold_name = "开" if host.cfg.ui.theme.font_bold else "关"
    items: List[Tuple[str, object]] = [
        ("演示", host._start_demo),
        ("漫游", host._toggle_wander),
        # 子页：逐脚本勾选是否随主程序启动 + 本次启动/停止入口
        ("开机自启动", ("submenu", host.autostart.build_menu(host))),
    ]
    # 脚本管理子页：14012 全局开关 + 逐脚本启停/删除（getattr 兜底老测试桩，
    # 避免无 script_host 的 FakeHost 打挂 test_refract_switch / test_autostart）。
    script_host = getattr(host, "script_host", None)
    if script_host is not None and callable(getattr(script_host, "build_manage_menu", None)):
        items.append(("脚本管理", ("submenu", script_host.build_manage_menu(host))))
    update = getattr(host, "update_service", None)
    if update is not None:
        items.append(("更新", ("submenu", update.build_menu(host))))
    if hasattr(host.cfg, "refract_enabled") and hasattr(host, "_toggle_refract"):
        effective = bool(host.cfg.refract_enabled and host.cfg.capture_mode != "off")
        refract_name = "开" if effective else "关"
        if host.cfg.capture_mode == "off" and host.cfg.refract_enabled:
            refract_name = "开（抓屏关闭）"
        items.append((f"透镜折射：{refract_name}", host._toggle_refract))
    items.extend(
        [
            (f"文字效果：{theme_name}", host._cycle_text_theme),
            (f"菜单加粗：{bold_name}", host._toggle_menu_bold),
        ]
    )
    return items
