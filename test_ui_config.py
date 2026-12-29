#!/usr/bin/env python3
"""ui 配置切片单测（U-C1 建立，U-C5 兼容门面删除后定型）。
纯 Python，不依赖 Qt，覆盖：
- 34 个字段默认值锁定（去编号搬家时值一个不改，这里是冻结的唯一真相）；
- 聚合根 SlimeConfig 正确持有 ui 切片（逐实例独立、读写一致、无旧扁平名）；
- __post_init__ 钳位：越界值被夹回范围、颜色规整为 0~255 三元组；
- to_dict/from_dict 往返一致、支持缺项覆盖、颜色 list/tuple 兼容；
- 规范护栏（源码级）：每个字段「下一非空行必须是 # 注释」，切片内不得出现
  SettingSpec / field(metadata)，且不得 import PySide6 或 slime.config（纯内核）。
运行：python test_ui_config.py ；或 pytest test_ui_config.py -v
"""

import ast
import inspect
import os
from slime.ui.config import UIConfig, UILayout, UITheme
from slime.config import SlimeConfig

errors = []


def check(cond, msg):
    # 统一断言收集：失败记录但不立即中断，末尾统一退出。
    if not cond:
        errors.append(msg)


# 34 个字段搬家后的冻结默认值（U-C5 起旧扁平名与兼容门面已删除，此表即默认值唯一真相）。
EXPECTED_LAYOUT = {
    "item_height_screen": 32.0,
    "padding_screen": 20.0,
    "min_width_screen": 84.0,
    "open_anim_speed": 0.18,
    "hover_open_threshold": 0.5,
    "eye_y_ratio": 0.5,
    "eye_area_ratio": 1.15,
    "height_item_factor": 0.7,
    "height_pad_factor": 0.7,
    "screen_edge_margin": 1.0,
    "size_anim_speed": 0.3,
    "form_in_slime": True,
    "form_max_visible_rows": 7,
    "form_row_height_screen": 26.0,
}
EXPECTED_THEME = {
    "font_size_screen": 13,
    "panel_squircle_n": 4.0,
    "text_alpha_hover": 255,
    "text_alpha_normal": 200,
    "text_color_hover": (255, 255, 255),
    "text_color_normal": (220, 235, 255),
    "panel_corner_size_screen": 14.0,
    "text_stroke_enabled": True,
    "text_stroke_color": (20, 30, 50),
    "text_stroke_width_screen": 1.5,
    "text_stroke_alpha": 180,
    "text_shadow_enabled": False,
    "text_shadow_color": (0, 0, 0),
    "text_shadow_offset_screen": 1.5,
    "text_shadow_alpha": 140,
    "font_bold": False,
    "font_family": "",
    "form_grid_alpha": 0.30,
    "form_edit_fill": (255, 255, 255),
    "form_edit_fill_alpha": 0.20,
}


def test_defaults_locked():
    # 切片默认值必须逐项等于冻结值；聚合根持有的 ui 切片默认值也一致。
    layout, theme = UILayout(), UITheme()
    for key, expected in EXPECTED_LAYOUT.items():
        check(getattr(layout, key) == expected, f"layout.{key} 默认值漂移：{getattr(layout, key)!r}")
    for key, expected in EXPECTED_THEME.items():
        val = getattr(theme, key)
        check(
            tuple(val) == expected if isinstance(expected, tuple) else val == expected,
            f"theme.{key} 默认值漂移：{val!r}",
        )
    check(len(EXPECTED_LAYOUT) == 14, "UILayout 应为 14 字段")
    check(len(EXPECTED_THEME) == 20, "UITheme 应为 20 字段")
    cfg = SlimeConfig()
    for key, expected in EXPECTED_LAYOUT.items():
        check(getattr(cfg.ui.layout, key) == expected, f"聚合根 layout.{key} 默认值不一致")
    for key, expected in EXPECTED_THEME.items():
        val = getattr(cfg.ui.theme, key)
        check(
            tuple(val) == expected if isinstance(expected, tuple) else val == expected,
            f"聚合根 theme.{key} 默认值不一致",
        )


def test_aggregate_wiring_no_flat_alias():
    # U-C5：聚合根只经 cfg.ui.* 暴露菜单/表单配置；旧扁平名彻底删除。
    cfg = SlimeConfig()
    check(isinstance(cfg.ui, UIConfig), "聚合根应持有 UIConfig 实例")
    check(SlimeConfig().ui is not cfg.ui, "ui 切片必须逐实例独立（default_factory）")
    # 写切片立即生效
    cfg.ui.theme.font_bold = True
    check(cfg.ui.theme.font_bold is True, "写 cfg.ui.theme 未生效")
    cfg.ui.layout.item_height_screen = 40.0
    check(cfg.ui.layout.item_height_screen == 40.0, "写 cfg.ui.layout 未生效")
    # 旧扁平名与任意不存在名都按标准 Python 语义抛 AttributeError
    for gone in ("menu_font_bold", "menu_item_height_screen", "table_in_slime", "form_grid_alpha", "no_such_field_xyz"):
        raised = False
        try:
            getattr(cfg, gone)
        except AttributeError:
            raised = True
        check(raised, f"旧扁平名 {gone} 应已删除并抛 AttributeError")


def test_clamp_ranges():
    # 越界标量被夹回边界；颜色越界通道被夹到 0~255。
    layout = UILayout(
        item_height_screen=1.0,
        padding_screen=999.0,
        min_width_screen=0.0,
        open_anim_speed=0.01,
        eye_y_ratio=-3.0,
        screen_edge_margin=999.0,
        size_anim_speed=0.0,
        form_max_visible_rows=999,
        form_row_height_screen=-5,
    )
    check(layout.item_height_screen == 16, "item_height 下界钳位")
    check(layout.padding_screen == 60, "padding 上界钳位")
    check(layout.min_width_screen == 40, "min_width 下界钳位")
    check(abs(layout.open_anim_speed - 0.05) < 1e-9, "open_anim 下界钳位")
    check(layout.eye_y_ratio == 0.0, "eye_y_ratio 下界钳位")
    check(layout.screen_edge_margin == 50, "edge_margin 上界钳位")
    check(abs(layout.size_anim_speed - 0.05) < 1e-9, "size_anim 下界钳位")
    check(
        layout.form_max_visible_rows == 15 and isinstance(layout.form_max_visible_rows, int), "可见行数以 int 夹到上界"
    )
    check(layout.form_row_height_screen == 16, "form 行高下界钳位")
    theme = UITheme(
        font_size_screen=1,
        panel_squircle_n=99,
        text_alpha_hover=-1,
        text_alpha_normal=999,
        text_color_hover=(-5, 300, 128),
        panel_corner_size_screen=999,
        text_stroke_width_screen=-3,
        text_stroke_alpha=999,
        text_shadow_offset_screen=99,
        text_shadow_alpha=-1,
        form_grid_alpha=5,
        form_edit_fill=(0, 0, 0),
        form_edit_fill_alpha=-1,
    )
    check(theme.font_size_screen == 8, "字号下界钳位")
    check(theme.panel_squircle_n == 10, "超椭圆幂上界钳位")
    check(theme.text_alpha_hover == 0, "alpha 下界钳位")
    check(theme.text_alpha_normal == 255, "alpha 上界钳位")
    check(theme.text_color_hover == (0, 255, 128), "颜色通道夹 0~255")
    check(theme.panel_corner_size_screen == 40, "圆角上界钳位")
    check(theme.text_stroke_width_screen == 0, "描边宽下界钳位")
    check(theme.text_stroke_alpha == 255 and theme.text_shadow_alpha == 0, "描边/投影 alpha 钳位")
    check(theme.text_shadow_offset_screen == 8, "投影偏移上界钳位")
    check(abs(theme.form_grid_alpha - 1.0) < 1e-9, "网格 alpha 上界钳位")
    check(abs(theme.form_edit_fill_alpha - 0.0) < 1e-9, "编辑格 alpha 下界钳位")


def test_dict_roundtrip():
    # 默认值往返一致；颜色 dict 里是 list、回来是 tuple；缺项覆盖与整包往返。
    layout = UILayout()
    check(UILayout.from_dict(layout.to_dict()) == layout, "UILayout dict 往返不一致")
    theme = UITheme()
    check(UITheme.from_dict(theme.to_dict()) == theme, "UITheme dict 往返不一致")
    dumped = theme.to_dict()
    check(isinstance(dumped["text_color_hover"], list), "dict 中颜色应为 list(JSON 友好)")
    override = UILayout.from_dict({"item_height_screen": 40.0, "unknown_key": 1})
    check(override.item_height_screen == 40.0, "from_dict 缺项覆盖")
    check(override.padding_screen == 20.0, "from_dict 未覆盖项保持默认")
    check(not hasattr(override, "unknown_key"), "from_dict 忽略未知键")
    cfg = UIConfig()
    again = UIConfig.from_dict(cfg.to_dict())
    check(again == cfg, "UIConfig 整包往返不一致")
    partial = UIConfig.from_dict({"theme": {"font_size_screen": 20}})
    check(partial.theme.font_size_screen == 20, "整包 from_dict 子切片覆盖")
    check(partial.layout.item_height_screen == 32.0, "整包 from_dict 缺省子切片用默认")
    from_dicts = UIConfig(layout={"padding_screen": 8.0}, theme={})
    check(from_dicts.layout.padding_screen == 8.0, "UIConfig 接受字典子切片")


def _class_field_lines(src: str):
    # 返回 {类名: [(字段名, 字段声明所在行号(1-based))]}，只收带赋值的注解字段。
    tree = ast.parse(src)
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name in ("UILayout", "UITheme", "UIConfig"):
            items = []
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                    target = stmt.target
                    if isinstance(target, ast.Name):
                        items.append((target.id, stmt.lineno))
            out[node.name] = items
    return out


def test_every_field_has_below_comment():
    # 护栏：每个字段声明的「下一非空物理行」必须是 # 注释（说明改它会改变什么）。
    src = inspect.getsource(__import__("slime.ui.config", fromlist=["config"]))
    lines = src.splitlines()
    for cls_name, fields_ in _class_field_lines(src).items():
        check(len(fields_) > 0, f"{cls_name} 未解析到字段")
        for name, lineno in fields_:
            idx = lineno  # lineno 1-based，下一行即索引 lineno
            while idx < len(lines) and not lines[idx].strip():
                idx += 1
            check(
                idx < len(lines) and lines[idx].lstrip().startswith("#"),
                f"{cls_name}.{name} 下方缺少作用注释（下一非空行必须是 # 注释）",
            )


def test_slice_is_pure_and_idless():
    # 护栏：切片不得出现 SettingSpec/metadata 编号机制，不得 import Qt 或 slime.config。
    src_path = os.path.join(os.path.dirname(__file__), "slime", "ui", "config.py")
    with open(src_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src)
    # AST 精确判断（注释/文档字符串里提到名字不算违规）：代码中不得引用 SettingSpec、
    # 不得出现 metadata= 关键字。
    used_names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    check("SettingSpec" not in used_names, "ui 切片代码不得引用 SettingSpec（已去编号）")
    kw_names = {k.arg for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords}
    check("metadata" not in kw_names, "ui 切片不得使用 field(metadata=...)")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                check(not alias.name.startswith("PySide6"), "ui.config 不得 import PySide6")
                check(alias.name != "slime.config", "ui.config 不得反向 import slime.config")
        if isinstance(node, ast.ImportFrom) and node.module:
            check(not node.module.startswith("PySide6"), "ui.config 不得 from PySide6")
            check(node.module != "slime.config", "ui.config 不得 from slime.config")


ALL_TESTS = [
    test_defaults_locked,
    test_aggregate_wiring_no_flat_alias,
    test_clamp_ranges,
    test_dict_roundtrip,
    test_every_field_has_below_comment,
    test_slice_is_pure_and_idless,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI CONFIG TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI CONFIG TESTS PASSED")


if __name__ == "__main__":
    run_all()
