"""ui 模块自有配置切片（联邦配置试点：菜单 + 球内表单）。

设计约定（详见 docs/REFACTOR_范本_菜单模块.md）：
- **去数字编号**：设置身份就是点分字段路径 ``ui.<切片>.<字段名>``，不发数字号、
  不写 SettingSpec、不用 field(metadata)。
- **每个字段下一行必有注释**，说清「调大/调小/打开会改变什么」、单位与特殊取值。
- 取值范围/钳位写在本文件 ``__post_init__``，代码即约束；默认值与旧 SlimeConfig
  对应扁平字段逐项相等（由 test_ui_config 对拍保证）。
- 纯 Python dataclass，不 import QtGui/QtWidgets，不依赖任何业务模块。

子切片：
- :class:`UILayout`：几何 / 时序 / 行为（面板尺寸、缓动、眼睛区比例、表单几何）。
- :class:`UITheme`：外观皮肤（字体、文字颜色/透明度、描边、投影、面板形状、表单配色），
  可整体热切换、可 dict 往返。
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, Dict, Tuple

# 一个 RGB 颜色通道三元组，取值 0~255。
RGB = Tuple[int, int, int]


def _clamp(value: float, low: float, high: float) -> float:
    # 把标量夹进 [low, high]，越界返回边界值（不抛异常，避免启动失败）。
    if value < low:
        return low
    if value > high:
        return high
    return value


def _clamp_int(value: int, low: int, high: int) -> int:
    # 整数版钳位，结果保持 int（字号、alpha、可见行数等）。
    return int(_clamp(value, low, high))


def _clamp_color(value: Any) -> RGB:
    # 颜色规整为 3 通道 int 元组，每通道夹进 0~255；兼容 list/tuple。
    seq = tuple(value)[:3]
    return tuple(_clamp_int(int(c), 0, 255) for c in seq)  # type: ignore[return-value]


@dataclass
class UILayout:
    """面板几何 / 动画时序 / 行为参数（菜单与球内表单共用）。"""

    item_height_screen: float = 32.0
    # 每个菜单项/表单行的高度（屏幕像素，约16~64）：调大→每行更高、整块面板更高。

    padding_screen: float = 20.0
    # 面板四周内边距（屏幕像素，约4~60）：调大→文字/图标离圆角边框更远、面板更宽松。

    min_width_screen: float = 84.0
    # 面板最小宽度（屏幕像素，约40~300）：文字再短也不会窄于此值，保证圆→矩形过渡有形。

    open_anim_speed: float = 0.18
    # 圆↔面板的开合缓动系数（每帧逼近比例，约0.05~0.5）：调大→展开/收起更快到位。

    hover_open_threshold: float = 0.5
    # 开合度超过此值（0~1）才开始做悬停高亮，避免半开时误高亮；内部算法阈值，不对用户开放。

    eye_y_ratio: float = 0.5
    # 眼睛在顶部「眼睛区」内的纵向比例（0=顶边/0.5=居中/1=底边，约0~1）：与菜单项数无关。

    eye_area_ratio: float = 1.15
    # 顶部眼睛区高度 = 该项 × item_height：调大→眼睛区更高、首行文字整体下移；内部固定。

    height_item_factor: float = 0.7
    # 面板高度里「每项贡献」的系数：调大→随项数增多面板纵向长得更快；内部固定。

    height_pad_factor: float = 0.7
    # 面板高度里「内边距贡献」的系数：调大→上下留白在总高里占比更大；内部固定。

    screen_edge_margin: float = 1.0
    # 面板展开时距屏幕边缘的最小余量（屏幕像素，约0~50）：调大→面板越界时越早被推回。

    size_anim_speed: float = 0.3
    # 页面切换时框体宽高伸缩的缓动系数（约0.05~0.6）：调大→翻页/项数变化时尺寸更快到位。

    form_in_slime: bool = True
    # 球内表单开关：True=脚本表格/输入框画在球身内；False=回退为系统弹窗。

    form_max_visible_rows: int = 7
    # 表单数据区同时可见行数（约2~15）：调大→一屏看到更多行、面板更高，超出部分滚轮翻行。

    form_row_height_screen: float = 26.0
    # 表单每行数据的高度（屏幕像素，约16~48）：调大→表格行更高、字与格更松。

    def __post_init__(self) -> None:
        # 按各字段声明的合法范围钳位；默认值本就在范围内，故对现状零影响。
        self.item_height_screen = _clamp(self.item_height_screen, 16, 64)
        self.padding_screen = _clamp(self.padding_screen, 4, 60)
        self.min_width_screen = _clamp(self.min_width_screen, 40, 300)
        self.open_anim_speed = _clamp(self.open_anim_speed, 0.05, 0.5)
        self.eye_y_ratio = _clamp(self.eye_y_ratio, 0.0, 1.0)
        self.screen_edge_margin = _clamp(self.screen_edge_margin, 0, 50)
        self.size_anim_speed = _clamp(self.size_anim_speed, 0.05, 0.6)
        self.form_max_visible_rows = _clamp_int(int(self.form_max_visible_rows), 2, 15)
        self.form_row_height_screen = _clamp(self.form_row_height_screen, 16, 48)

    def to_dict(self) -> Dict[str, Any]:
        # 序列化为纯字典（键=字段名），供热切换/未来持久化。
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UILayout":
        # 由（允许缺项的）字典构造，未知键忽略；构造时仍走 __post_init__ 钳位。
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class UITheme:
    """外观皮肤：字体、文字配色/描边/投影、面板形状、表单配色（可整体换肤）。"""

    font_size_screen: int = 13
    # 菜单/表单文字字号（屏幕像素，约8~32）：调大→字更大、面板随之变宽变高。

    panel_squircle_n: float = 4.0
    # 面板超椭圆幂次（约2~10）：2=椭圆、4=squircle、越大轮廓越方。

    text_alpha_hover: int = 255
    # 当前悬停（选中）项文字不透明度（0~255）：调大→选中项更实更亮。

    text_alpha_normal: int = 200
    # 未选中项文字不透明度（0~255）：调小→非选中项更淡，突出选中项。

    text_color_hover: RGB = (255, 255, 255)
    # 选中项文字颜色（RGB 0~255）。

    text_color_normal: RGB = (220, 235, 255)
    # 未选中项文字颜色（RGB 0~255），默认偏冷的浅蓝白。

    panel_corner_size_screen: float = 14.0
    # 面板超椭圆圆角大小（屏幕像素，约0~40）：0=直角，调大→四角更圆。

    text_stroke_enabled: bool = True
    # 文字描边开关：打开→文字带深色描边，在任意背景上都清晰可读。

    text_stroke_color: RGB = (20, 30, 50)
    # 文字描边颜色（RGB），默认近黑的深蓝。

    text_stroke_width_screen: float = 1.5
    # 文字描边宽度（屏幕像素，约0~6）：调大→描边更粗、文字更「重」。

    text_stroke_alpha: int = 180
    # 文字描边不透明度（0~255）：调大→描边更明显。

    text_shadow_enabled: bool = False
    # 文字投影开关：打开→文字带偏移投影，是描边之外的轻量可读性方案，默认关。

    text_shadow_color: RGB = (0, 0, 0)
    # 文字投影颜色（RGB）。

    text_shadow_offset_screen: float = 1.5
    # 文字投影偏移量（屏幕像素，约0~8）：调大→阴影离字更远。

    text_shadow_alpha: int = 140
    # 文字投影不透明度（0~255）：调大→阴影更深。

    font_bold: bool = False
    # 菜单字体加粗开关：打开→文字加粗（设置菜单里可循环切换）。

    font_family: str = ""
    # 字体族名：空串=用系统默认字体；填如 "Microsoft YaHei" 指定字体；内部固定不对用户开放。

    form_grid_alpha: float = 0.30
    # 表单表格网格线透明度（0~1）：调大→格子线更明显。

    form_edit_fill: RGB = (255, 255, 255)
    # 表单中「可编辑格」的底色（RGB）。

    form_edit_fill_alpha: float = 0.20
    # 可编辑格底色不透明度（0~1）：调大→可编辑格高亮底色更实。

    def __post_init__(self) -> None:
        # 标量按范围钳位、颜色规整为 0~255 三元组；默认值均在范围内，对现状零影响。
        self.font_size_screen = _clamp_int(int(self.font_size_screen), 8, 32)
        self.panel_squircle_n = _clamp(self.panel_squircle_n, 2, 10)
        self.text_alpha_hover = _clamp_int(self.text_alpha_hover, 0, 255)
        self.text_alpha_normal = _clamp_int(self.text_alpha_normal, 0, 255)
        self.text_color_hover = _clamp_color(self.text_color_hover)
        self.text_color_normal = _clamp_color(self.text_color_normal)
        self.panel_corner_size_screen = _clamp(self.panel_corner_size_screen, 0, 40)
        self.text_stroke_color = _clamp_color(self.text_stroke_color)
        self.text_stroke_width_screen = _clamp(self.text_stroke_width_screen, 0, 6)
        self.text_stroke_alpha = _clamp_int(self.text_stroke_alpha, 0, 255)
        self.text_shadow_color = _clamp_color(self.text_shadow_color)
        self.text_shadow_offset_screen = _clamp(self.text_shadow_offset_screen, 0, 8)
        self.text_shadow_alpha = _clamp_int(self.text_shadow_alpha, 0, 255)
        self.form_grid_alpha = _clamp(self.form_grid_alpha, 0.0, 1.0)
        self.form_edit_fill = _clamp_color(self.form_edit_fill)
        self.form_edit_fill_alpha = _clamp(self.form_edit_fill_alpha, 0.0, 1.0)

    def to_dict(self) -> Dict[str, Any]:
        # 序列化为纯字典；颜色转 list 以便 JSON 友好。
        out: Dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            out[f.name] = list(value) if isinstance(value, tuple) else value
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UITheme":
        # 由（允许缺项的）字典构造，未知键忽略；颜色兼容 list/tuple，构造时统一钳位。
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class UIConfig:
    """ui 模块配置聚合：几何/行为(layout) + 外观(theme) 两个子切片。"""

    layout: UILayout = field(default_factory=UILayout)
    # 面板几何/时序/行为参数子切片。

    theme: UITheme = field(default_factory=UITheme)
    # 外观皮肤子切片，可被整体替换实现换肤。

    def __post_init__(self) -> None:
        # 允许用字典构造子切片（from_dict 链路），实例则原样保留。
        if isinstance(self.layout, dict):
            self.layout = UILayout.from_dict(self.layout)
        if isinstance(self.theme, dict):
            self.theme = UITheme.from_dict(self.theme)

    def to_dict(self) -> Dict[str, Any]:
        # 整包序列化：{"layout": {...}, "theme": {...}}，键全是字段名、无数字编号。
        return {"layout": self.layout.to_dict(), "theme": self.theme.to_dict()}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UIConfig":
        # 整包反序列化，子切片缺省时用默认值。
        return cls(
            layout=UILayout.from_dict(data.get("layout", {})),
            theme=UITheme.from_dict(data.get("theme", {})),
        )
