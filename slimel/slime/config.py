"""集中管理所有可调参数 + 设置元数据注册表。

设计
----
- SlimeConfig 是 dataclass，持有运行时实际值，模块通过 ctx.cfg.xxx 快速访问。
- SETTINGS 是 SettingSpec 元组，为每个参数提供编号、分类、是否可自定义、
  取值范围、条件显示等元信息，供未来设置菜单直接遍历生成 UI。
- 编号规则：分类前缀 + 序号
    1xxx 窗口/渲染    2xxx 物理弹簧    3xxx 膜交互
    4xxx 状态阈值     5xxx 眼睛        6xxx 粒子/涟漪
    7xxx 辉光/玻璃    8xxx 透镜/倒影/抓屏  9xxx 菜单
    10xxx 颜色        11xxx 形状/几何  12xxx 内部固定
- editable=False 的参数为「固定参数」，不在设置菜单中暴露（改了容易崩）。
- visible_if(cfg) -> bool 可控制某参数仅在特定条件下显示（如 capture_mode!='off'
  时才显示抓帧间隔）。
"""
from dataclasses import dataclass, field
from typing import Callable, Optional, Tuple
from PySide6.QtGui import QColor


def qcolor_to_tuple(c):
    """QColor → (r, g, b, a) 元组，用于 JSON 序列化。"""
    return (c.red(), c.green(), c.blue(), c.alpha())


def qcolor_from_tuple(t):
    """(r, g, b) 或 (r, g, b, a) 元组 → QColor，用于反序列化。"""
    if len(t) == 4:
        return QColor(t[0], t[1], t[2], t[3])
    return QColor(t[0], t[1], t[2])


# ---------- 设置元数据 ----------
@dataclass(frozen=True)
class SettingSpec:
    id: int                       # 唯一编号
    key: str                      # SlimeConfig 字段名
    label: str                    # 设置菜单显示名
    category: str                 # 分类
    editable: bool = True         # False=固定参数，不在菜单暴露
    vtype: str = "float"          # float / int / color / str / bool
    vmin: Optional[float] = None
    vmax: Optional[float] = None
    step: Optional[float] = None
    visible_if: Optional[Callable[["SlimeConfig"], bool]] = None
    desc: str = ""


# ---------- 配置数据类 ----------
@dataclass
class SlimeConfig:
    # ===== 1xxx 窗口/渲染 =====
    pixel_scale: int = 1              # 1001 像素块放大倍数
    win_size: int = 1300              # 1002 窗口边长（屏幕像素）
    radius_screen: float = 36.0       # 1003 球半径（屏幕像素）
    frame_interval_ms: int = 16       # 1004 主循环帧间隔（ms）
    max_dt: float = 0.05              # 1005 单帧最大 dt（秒，防卡顿跳变）
    init_margin_screen: float = 50.0  # 1006 初始位置距屏幕右下角边距

    # ===== 2xxx 物理弹簧（内部坐标，按 16ms/帧 调参） =====
    gravity: float = 2.86             # 2001 悬挂下垂重力
    mem_k: float = 0.18               # 2002 瞳孔/眼珠弹簧刚度
    mem_d: float = 0.50               # 2003 瞳孔/眼珠弹簧阻尼
    deform_k: float = 0.16            # 2004 膜变形弹簧刚度
    deform_d: float = 0.36            # 2005 膜变形弹簧阻尼
    deform_angle_lerp: float = 0.30   # 2006 变形方向平滑
    hang_kx: float = 0.06             # 2007 悬挂质心水平刚度
    hang_dx: float = 0.10             # 2008 悬挂质心水平阻尼
    hang_ky: float = 0.10             # 2009 悬挂质心垂直刚度
    hang_dy: float = 0.22             # 2010 悬挂质心垂直阻尼
    hang_impulse: float = 0.12        # 2011 鼠标速度对质心的冲量
    hang_max_length: float = 4.0       # 2036 悬挂弹簧最长长度（×R，默认4.0=两倍直径）
    release_k: float = 0.08           # 2012 松手尖端收回刚度
    release_d: float = 0.25           # 2013 松手尖端收回阻尼
    release_done: float = 2.0         # 2014 尖端距圆心小于此值视为收回完成（内部像素）
    fly_damping: float = 0.985        # 2015 飞行速度阻尼
    fly_stretch_div: float = 22.0     # 2016 飞行拉长速度除数
    fly_stretch_max: float = 0.4      # 2017 飞行最大拉长量
    fly_stretch_lerp: float = 0.2     # 2018 飞行拉长平滑
    fly_stop_spd: float = 0.3         # 2019 飞行停止速度
    fall_gravity: float = 0.8         # 2020 下坠重力（屏幕像素/帧²）
    fall_bounce: float = 0.6          # 2021 撞底反弹能量保留
    fall_stop_speed: float = 3.0      # 2022 反弹速度低于此值落地
    fall_squash_k: float = 0.12       # 2023 撞底压扁刚度
    fall_squash_d: float = 0.40       # 2024 撞底压扁阻尼
    fall_squash_vref: float = 14.0    # 2025 撞底速度/该值=压扁量
    fall_tip_k: float = 0.10          # 2026 FALL 尖端收回刚度
    fall_tip_d: float = 1.0           # 2027 FALL 尖端收回阻尼
    fall_drop_dist: float = 1.6       # 2028 虚拟地面距松手质心（×R）
    stick_squash_target: float = 0.12 # 2029 粘墙残留压扁量
    stick_k: float = 0.12             # 2030 粘墙压扁刚度
    stick_d: float = 0.28             # 2031 粘墙压扁阻尼
    stick_impact_squash: float = 1.0  # 2032 刚粘上时的初始压扁量
    squash_compress: float = 0.45     # 2033 沿法线压缩比例
    squash_expand: float = 0.35       # 2034 垂直方向拉伸比例
    mouse_vel_smooth: float = 0.45    # 2035 鼠标速度平滑系数

    # ===== 3xxx 膜交互 =====
    enter_ratio: float = 0.90         # 3001 入膜判定半径比例
    exit_ratio: float = 1.10          # 3002 出膜判定半径比例
    press_range_screen: float = 16.0  # 3003 外部按压影响范围（屏幕像素）
    max_dent_screen: float = 16.0     # 3004 最大凹陷深度（屏幕像素）
    max_bump_screen: float = 20.0     # 3005 最大凸起高度（屏幕像素）
    bump_exponent: float = 2.0        # 3006 凸起曲线指数
    bump_cap: float = 1.3             # 3007 凸起量上限（×R 归一化）
    bump_tip_radius_mul: float = 0.8  # 3008 凸起尖端粒子半径系数
    deform_profile_w1: float = 0.5    # 3009 变形轮廓宽峰权重
    deform_profile_w2: float = 0.5    # 3010 变形轮廓窄峰权重
    deform_profile_exp1: float = 1.2  # 3011 变形轮廓宽峰指数
    deform_profile_exp2: float = 4.0  # 3012 变形轮廓窄峰指数
    wake_cap_screen: float = 7.0      # 3013 wake 尾迹最大幅度（屏幕像素）
    wake_factor: float = 0.6          # 3014 wake 速度系数
    wake_smooth: float = 0.20         # 3015 wake 幅度平滑
    wake_decay: float = 0.80          # 3016 无交互时 wake 衰减
    wake_pos_smooth: float = 0.20     # 3017 wake 位置平滑
    wake_speed_threshold: float = 0.1 # 3018 wake 速度阈值
    wake_amt_threshold: float = 0.05  # 3019 wake 生效阈值
    wake_exponent: float = 2.5        # 3020 wake 轮廓指数

    # ===== 4xxx 状态阈值 =====
    hang_ms: float = 0.35             # 4001 长按进入悬挂秒数
    fly_threshold: float = 13.0       # 4002 甩出速度阈值（屏幕像素/帧）
    fly_speed_mul: float = 1.1        # 4003 松手初速度倍率
    stick_grace_dist: float = 40.0    # 4004 撕下后重新吸附距离

    # ===== 5xxx 眼睛 =====
    eye_dx_screen: float = 12.0       # 5001 左右眼间距半宽（屏幕像素）
    eye_r_screen: float = 8.0         # 5002 眼睛横半径（屏幕像素）
    eye_r_y_extra_screen: float = 0.8 # 5003 眼睛纵半径额外量（屏幕像素）
    eye_y_offset_screen: float = 3.0  # 5004 正常状态眼睛上移量（屏幕像素）
    eye_stick_offset: float = 3.5     # 5005 粘墙时眼睛向墙内偏移（内部坐标）
    eye_pos_smooth: float = 0.25      # 5006 眼睛位置平滑系数
    eye_rot_smooth: float = 0.20      # 5007 眼睛旋转平滑系数
    eye_pupil_influence: float = 0.85 # 5008 瞳孔偏移对眼睛位置的影响
    pupil_max_screen: float = 5.5     # 5009 瞳孔最大偏移（屏幕像素）
    pupil_dist_screen: float = 250.0  # 5010 瞳孔跟踪距离参考（屏幕像素）
    hang_pupil_vel_factor: float = 0.2  # 5011 悬挂时眼珠速度系数
    pupil_hang_max: float = 2.5       # 5012 悬挂时瞳孔最大偏移
    fly_pupil_offset: float = 2.0     # 5013 飞行时瞳孔顺向偏移
    fall_pupil_offset: float = 2.0    # 5014 下坠时瞳孔向下偏移
    eye_squeeze_stroke_ratio: float = 0.55  # 5015 ><表情笔画粗细/眼睛横半径
    eye_hollow_ratio: float = 2.0 / 3.0     # 5016 空心椭圆表情内/外长短轴比例

    # ===== 6xxx 粒子/涟漪 =====
    particle_drag: float = 0.90       # 6001 粒子速度阻尼
    particle_min_speed_ratio: float = 0.35  # 6002 粒子最小初速比例
    particle_life_min: int = 16       # 6003 粒子最短寿命（帧）
    particle_life_max: int = 34       # 6004 粒子最长寿命（帧）
    particle_alpha_max: int = 235     # 6005 粒子最大 alpha
    particle_sizes: tuple = (1, 1, 1, 2)  # 6006 粒子尺寸随机池
    ripple_grow_screen: float = 3.0   # 6007 涟漪扩散速度（屏幕像素/帧）
    ripple_alpha_decay: float = 12.0  # 6008 涟漪 alpha 衰减/帧
    ripple_initial_alpha: float = 220.0  # 6009 涟漪初始 alpha
    crossing_particle_count: int = 16 # 6010 穿膜粒子数
    crossing_particle_speed: float = 2.4  # 6011 穿膜粒子速度
    stick_particle_count: int = 22    # 6012 粘墙粒子数
    stick_particle_speed: float = 2.8 # 6013 粘墙粒子速度
    click_particle_count: int = 16    # 6014 点击粒子数
    click_particle_speed: float = 2.8 # 6015 点击粒子速度
    fall_particle_count: int = 18     # 6016 撞底粒子数
    fall_particle_speed: float = 2.2  # 6017 撞底粒子速度
    bump_particle_prob: float = 0.4   # 6018 凸起溅出粒子概率
    bump_particle_count: int = 1      # 6019 凸起溅出粒子数
    bump_particle_speed: float = 1.0  # 6020 凸起溅出粒子速度
    drag_particle_prob: float = 0.5   # 6021 拖动水花概率
    hang_drip_prob: float = 0.12      # 6022 悬挂滴水概率
    hang_drip_speed: float = 0.4      # 6023 悬挂滴水速度
    fall_drip_threshold: float = 3.0  # 6024 下坠带出水滴速度阈值
    fall_drip_prob: float = 0.15      # 6025 下坠带出水滴概率
    fly_trail_prob: float = 0.7       # 6026 飞行拖尾概率
    fly_trail_speed: float = 0.6      # 6027 飞行拖尾速度
    bump_particle_threshold: float = 3.0  # 6028 凸起粒子触发阈值（内部像素）

    # ===== 7xxx 辉光/玻璃/高光 =====
    # 7001 已废弃（早期辉光参数，编号永不复用）
    glow_bump_boost: int = 40         # 7002 凸起辉光增强
    glow_dent_boost: int = 18         # 7003 凹陷辉光减弱
    glow_fly_boost: int = 20          # 7004 飞行辉光增强
    glow_fall_boost_mul: int = 35     # 7005 下坠压扁辉光增强系数
    body_fill_color: tuple = (135, 206, 250)  # 7006 身体平涂颜色
    body_fill_alpha: int = 50         # 7007 身体平涂透明度
    glass_edge_width_out: float = 2.0 # 7008 外描边宽度（内部像素）
    glass_edge_alpha_out: int = 45    # 7009 外描边 alpha
    glass_edge_width_in: float = 1.0  # 7010 内描边宽度
    glass_edge_alpha_in: int = 105    # 7011 内描边 alpha
    specular_alpha: int = 90          # 7012 镜面高光 alpha
    specular_rx_mul: float = 0.45     # 7013 高光横半径/R
    specular_ry_mul: float = 0.20     # 7014 高光纵半径/R
    specular_y_offset: float = 0.38   # 7015 高光上移量/R
    specular_mid_stop: float = 0.6    # 7016 高光中段渐变位置
    specular_mid_alpha_ratio: float = 0.35  # 7017 高光中段 alpha 比例
    refract_rim_width: float = 4.5    # 7018 伪折射亮带宽度（内部像素）
    refract_rim_alpha: int = 38       # 7019 伪折射亮带 alpha

    # ===== 8xxx 透镜/倒影/抓屏 =====
    mirror_max_dist: float = 3.0      # 8001 倒影淡出距离（×R）
    mirror_base_alpha: float = 0.90   # 8002 倒影基础不透明度
    mirror_scale_mul: float = 1.8     # 8003 倒影放大倍率
    mirror_min_scale: float = 0.30    # 8004 高曲率处最小缩放
    mirror_max_scale: float = 1.20    # 8005 低曲率处最大缩放
    mirror_blur: float = 0.65         # 8006 倒影模糊（0=锐，越小越糊）
    mirror_ray_dist_mul: float = 3.5  # 8007 倒影射线最大距离（×R）
    mirror_cursor_interval_ms: int = 80  # 8008 光标抓取间隔（ms）
    capture_mode: str = 'affinity'    # 8009 抓屏模式 affinity/opacity/off
    capture_interval_ms: int = 100    # 8010 抓帧间隔（ms）
    refract_lens_strength: float = 0.38  # 8011 透镜扭曲强度
    refract_bg_margin: float = 1.5    # 8012 采样外边距/R
    edge_table_samples: int = 720     # 8013 边缘表采样点数（固定）
    ray_edge_iterations: int = 20     # 8014 射线求交迭代次数（固定）
    curvature_delta: float = 0.18     # 8015 曲率估计角度步长
    curvature_search_mul: float = 1.6 # 8016 曲率搜索范围系数
    curvature_min_radius: float = 0.5 # 8017 最小曲率半径

    # ===== 9xxx 菜单 =====
    menu_item_height_screen: float = 32.0  # 9001 每项高度（屏幕像素）
    menu_padding_screen: float = 20.0      # 9002 面板内边距
    menu_font_size_screen: int = 13        # 9003 菜单字号
    menu_min_width_screen: float = 84.0    # 9004 最小宽度
    menu_squircle_n: float = 4.0           # 9005 超椭圆幂次
    menu_anim_speed: float = 0.18          # 9006 形变动画速度
    menu_hover_open_threshold: float = 0.5 # 9007 展开超过此值才检测悬停
    menu_eye_y_ratio: float = 0.62         # 9008 眼睛在菜单中的 Y 比例
    menu_eye_area_ratio: float = 1.15      # 9009 眼睛区高度（×item_h）
    menu_height_item_factor: float = 0.7   # 9010 高度项数系数
    menu_height_pad_factor: float = 0.7    # 9011 高度 padding 系数
    menu_screen_edge_margin: float = 1.0   # 9012 菜单距屏幕边缘最小余量（屏幕像素）
    menu_text_alpha_hover: int = 255       # 9013 选中文字 alpha
    menu_text_alpha_normal: int = 200      # 9014 未选中文字 alpha
    menu_text_color_hover: tuple = (255, 255, 255)   # 9015 选中文字颜色
    menu_text_color_normal: tuple = (220, 235, 255)  # 9016 未选中文字颜色
    menu_corner_size_screen: float = 14.0  # 9017 菜单圆角大小（屏幕像素）

    # ===== 10xxx 颜色 =====
    particle_colors: tuple = field(default_factory=lambda: (
        QColor(225, 243, 255), QColor(160, 212, 255),
        QColor(120, 190, 250), QColor(255, 255, 255),
    ))                                # 10001 粒子颜色组
    eye_color: QColor = field(default_factory=lambda: QColor(12, 42, 88, 235))  # 10002
    glow_stops: tuple = (             # 10003 辉光渐变色标
        (0.00, 110, 190, 255, 70),
        (0.35,  95, 175, 250, 34),
        (0.70,  80, 160, 245, 10),
        (1.00,  80, 160, 245,  0),
    )
    body_stops: tuple = (             # 10004 身体渐变色标
        (0.00, 135, 206, 250, 185),
        (0.45, 115, 195, 246, 115),
        (0.72,  95, 178, 240,  30),
        (1.00,  80, 165, 235,   0),
    )
    ripple_color: tuple = (235, 248, 255)  # 10005 涟漪颜色
    glass_edge_color: tuple = (220, 240, 255)      # 10006 外描边颜色
    glass_edge_color_in: tuple = (255, 255, 255)   # 10007 内描边颜色

    # ===== 11xxx 形状/几何 =====
    circle_segments: int = 64         # 11001 圆形顶点数（固定）
    teardrop_arc_segments: int = 44   # 11002 水滴圆弧段数（固定）
    teardrop_smooth_range: float = 0.3  # 11003 锥尖长出的 smoothstep 范围（×R）
    teardrop_min_tip_ratio: float = 1.0  # 11004 尖端超过 R×该值才画锥形
    teardrop_tip_width_screen: float = 8.0  # 11005 提起/水滴平顶宽度（屏幕像素）
    teardrop_corner_ratio: float = 0.5   # 11006 平顶圆角大小/平顶半宽
    teardrop_corner_n: float = 2.0       # 11007 平顶圆角超椭圆幂次（2=圆弧）
    poly_corner_ratio: float = 0.28      # 11008 多边形圆角/内切圆半径
    poly_corner_n: float = 4.0           # 11009 多边形圆角超椭圆幂次
    # 11010 tentacle_segments 已废弃（螺旋触手删除，编号永不复用）
    # 11011 tentacle_base_width_screen 已废弃（螺旋触手删除，编号永不复用）

    # ===== 12xxx 内部固定（不暴露给设置菜单） =====
    eye_clamp_iterations_inside: int = 12   # 12001 眼内限位迭代次数
    eye_clamp_iterations_outside: int = 16  # 12002 眼外限位迭代次数
    menu_close_threshold: float = 0.001     # 12003 菜单关闭判定阈值
    stretch_threshold: float = 0.01         # 12004 拉长生效阈值
    squash_threshold: float = 0.01          # 12005 压扁生效阈值
    morph_threshold: float = 0.001          # 12006 形变生效阈值

    # ===== 13xxx 漫游 =====
    wander_idle_min: float = 1.5            # 13001 IDLE 最短等待（秒）
    wander_idle_max: float = 4.0            # 13002 IDLE 最长等待（秒）
    wander_fly_speed: float = 4.5           # 13003 漫游飞行速度（屏幕像素/帧@60fps）
    wander_fly_min_speed: float = 2.0       # 13004 最低维持速度（低于此重新加速）
    wander_fly_steer: float = 0.15          # 13005 转向速率（弧度/帧@60fps）
    wander_cruise_speed: float = 1.8        # 13006 沿边巡逻速度（屏幕像素/帧@60fps）
    wander_stick_min: float = 2.5           # 13007 粘滞最短停留（秒）
    wander_stick_max: float = 6.0           # 13008 粘滞最长停留（秒）
    wander_launch_speed: float = 5.5        # 13009 脱离墙壁初速度
    wander_steer_drift: float = 1.2         # 13010 换航向时最大偏转（弧度）
    # --- 漫游变形（台型+超椭圆圆角，DEV §17.4）---
    wander_shape_amount: float = 0.6        # 13011 变形强度（0=圆 1=完整台型）
    wander_shape_tip_dist: float = 1.6      # 13012 后台线段距圆心倍数（×R）
    wander_shape_tip_hw: float = 0.25       # 13013 后台线段半宽倍数（×R，全宽=2×hw=0.5R）
    wander_shape_corner_ratio: float = 0.5  # 13014 超椭圆圆角大小比
    wander_shape_corner_n: float = 2.5      # 13015 超椭圆幂次（2=圆弧 4=方）
    wander_shape_smooth: float = 0.12       # 13016 变形启停平滑速率
    # --- 漫游边缘行波 ---
    wander_wave_amp: float = 4.0            # 13017 波幅（内部像素）
    wander_wave_width: float = 0.35         # 13018 波角宽度（弧度，高斯σ）
    wander_wave_speed: float = 3.5          # 13019 波传播角速度（弧度/秒）
    wander_wave_interval: float = 1.2       # 13020 波发射间隔（秒）
    wander_stick_pause: float = 0.35        # 13021 撞墙后停顿（秒，等挤压回弹）
    # --- 漫游微调系数（原魔法数字入 config）---
    wander_cruise_lerp: float = 0.08         # 13022 巡航速度维持平滑系数
    wander_detach_normal: float = 0.7        # 13023 弹离墙壁时内法线分量比例
    wander_detach_tangent: float = 0.3       # 13024 弹离墙壁时切线分量比例
    demo_tentacle_tip_hw_screen: float = 8.0  # 13025 演示触手台顶全宽（屏幕像素）
    demo_tentacle_tip_dist_screen: float = 72.0  # 13026 演示触手尖端距圆心（屏幕像素）

    def __post_init__(self):
        """配置值合法性校验：防止除零、几何越界等运行时崩溃。
        非法值钳位到安全范围并打印警告，不抛异常（避免启动失败）。"""
        import warnings
        if self.pixel_scale < 1:
            warnings.warn(f"pixel_scale={self.pixel_scale} < 1，钳位到 1")
            self.pixel_scale = 1
        if self.radius_screen <= 0:
            warnings.warn(f"radius_screen={self.radius_screen} <= 0，钳位到 1.0")
            self.radius_screen = 1.0
        if self.win_size < 100:
            warnings.warn(f"win_size={self.win_size} < 100，钳位到 100")
            self.win_size = 100
        if self.frame_interval_ms < 1:
            warnings.warn(f"frame_interval_ms={self.frame_interval_ms} < 1，钳位到 1")
            self.frame_interval_ms = 1
        if self.max_dt <= 0:
            warnings.warn(f"max_dt={self.max_dt} <= 0，钳位到 0.05")
            self.max_dt = 0.05


# ---------- 设置元数据表 ----------
CAT_RENDER = "窗口/渲染"
CAT_PHYSICS = "物理"
CAT_MEMBRANE = "膜交互"
CAT_STATE = "状态阈值"
CAT_EYE = "眼睛"
CAT_PARTICLE = "粒子/涟漪"
CAT_GLASS = "辉光/玻璃"
CAT_LENS = "透镜/倒影/抓屏"
CAT_MENU = "菜单"
CAT_COLOR = "颜色"
CAT_SHAPE = "形状/几何"
CAT_INTERNAL = "内部固定"
CAT_BEHAVIOR = "行为/漫游"


def _cap_on(mode_key):
    """生成 visible_if：仅当指定 capture 模式字段 != 'off' 时显示。"""
    return lambda cfg: getattr(cfg, mode_key) != 'off'


SETTINGS: Tuple[SettingSpec, ...] = (
    # 1xxx 窗口/渲染
    SettingSpec(1001, "pixel_scale", "像素块大小", CAT_RENDER, vtype="int", vmin=1, vmax=8, step=1,
                desc="每个逻辑像素放大倍数，越大越像大块像素"),
    SettingSpec(1002, "win_size", "窗口边长", CAT_RENDER, vtype="int", vmin=400, vmax=4096, step=10,
                desc="透明窗口边长（屏幕像素），需大于球+辉光"),
    SettingSpec(1003, "radius_screen", "球半径", CAT_RENDER, vmin=12, vmax=120, step=1,
                desc="史莱姆主体半径（屏幕像素）"),
    SettingSpec(1004, "frame_interval_ms", "帧间隔", CAT_RENDER, editable=False, vtype="int"),
    SettingSpec(1005, "max_dt", "最大帧间隔", CAT_RENDER, editable=False),
    SettingSpec(1006, "init_margin_screen", "初始边距", CAT_RENDER, vmin=0, vmax=300, step=5),

    # 2xxx 物理
    SettingSpec(2001, "gravity", "重力", CAT_PHYSICS, vmin=0, vmax=10, step=0.1),
    SettingSpec(2002, "mem_k", "眼珠弹簧刚度", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2003, "mem_d", "眼珠弹簧阻尼", CAT_PHYSICS, vmin=0, vmax=2, step=0.01),
    SettingSpec(2004, "deform_k", "膜变形刚度", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2005, "deform_d", "膜变形阻尼", CAT_PHYSICS, vmin=0, vmax=2, step=0.01),
    SettingSpec(2006, "deform_angle_lerp", "变形方向平滑", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2007, "hang_kx", "悬挂水平刚度", CAT_PHYSICS, vmin=0, vmax=0.5, step=0.01),
    SettingSpec(2008, "hang_dx", "悬挂水平阻尼", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2009, "hang_ky", "悬挂垂直刚度", CAT_PHYSICS, vmin=0, vmax=0.5, step=0.01),
    SettingSpec(2010, "hang_dy", "悬挂垂直阻尼", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2011, "hang_impulse", "鼠标冲量系数", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2012, "release_k", "尖端收回刚度", CAT_PHYSICS, vmin=0, vmax=0.5, step=0.01),
    SettingSpec(2013, "release_d", "尖端收回阻尼", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2014, "release_done", "收回完成距离", CAT_PHYSICS, editable=False),
    SettingSpec(2015, "fly_damping", "飞行阻尼", CAT_PHYSICS, vmin=0.9, vmax=1.0, step=0.005),
    SettingSpec(2016, "fly_stretch_div", "飞行拉长除数", CAT_PHYSICS, vmin=5, vmax=60, step=1),
    SettingSpec(2017, "fly_stretch_max", "最大拉长量", CAT_PHYSICS, vmin=0, vmax=1, step=0.05),
    SettingSpec(2018, "fly_stretch_lerp", "拉长平滑", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2019, "fly_stop_spd", "飞行停止速度", CAT_PHYSICS, vmin=0, vmax=2, step=0.05),
    SettingSpec(2020, "fall_gravity", "下坠重力", CAT_PHYSICS, vmin=0, vmax=5, step=0.1),
    SettingSpec(2021, "fall_bounce", "反弹系数", CAT_PHYSICS, vmin=0, vmax=1, step=0.05),
    SettingSpec(2022, "fall_stop_speed", "落地停止速度", CAT_PHYSICS, vmin=0, vmax=10, step=0.5),
    SettingSpec(2023, "fall_squash_k", "撞底压扁刚度", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2024, "fall_squash_d", "撞底压扁阻尼", CAT_PHYSICS, vmin=0, vmax=2, step=0.01),
    SettingSpec(2025, "fall_squash_vref", "压扁速度参考", CAT_PHYSICS, vmin=1, vmax=50, step=1),
    SettingSpec(2026, "fall_tip_k", "下坠尖端刚度", CAT_PHYSICS, vmin=0, vmax=0.5, step=0.01),
    SettingSpec(2027, "fall_tip_d", "下坠尖端阻尼", CAT_PHYSICS, vmin=0, vmax=2, step=0.01),
    SettingSpec(2028, "fall_drop_dist", "下坠距离(R)", CAT_PHYSICS, vmin=0.5, vmax=5, step=0.1,
                desc="松手后虚拟地面距质心的距离（×R）"),
    SettingSpec(2029, "stick_squash_target", "粘墙残留压扁", CAT_PHYSICS, vmin=0, vmax=0.5, step=0.01),
    SettingSpec(2030, "stick_k", "粘墙压扁刚度", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2031, "stick_d", "粘墙压扁阻尼", CAT_PHYSICS, vmin=0, vmax=2, step=0.01),
    SettingSpec(2032, "stick_impact_squash", "粘墙初始压扁", CAT_PHYSICS, editable=False),
    SettingSpec(2033, "squash_compress", "沿法线压缩", CAT_PHYSICS, vmin=0, vmax=1, step=0.05),
    SettingSpec(2034, "squash_expand", "垂直拉伸", CAT_PHYSICS, vmin=0, vmax=1, step=0.05),
    SettingSpec(2035, "mouse_vel_smooth", "鼠标速度平滑", CAT_PHYSICS, vmin=0, vmax=1, step=0.01),
    SettingSpec(2036, "hang_max_length", "悬挂弹簧最长(R)", CAT_PHYSICS, vmin=1.0, vmax=10.0, step=0.5,
                desc="HANG 状态下水滴质心偏离锚点(鼠标)的最大距离，单位 R。默认 4.0=两倍直径，防止大范围甩动时弹簧拉得过长。"),
    # 3xxx 膜交互
    SettingSpec(3001, "enter_ratio", "入膜半径比例", CAT_MEMBRANE, vmin=0.5, vmax=1.0, step=0.05),
    SettingSpec(3002, "exit_ratio", "出膜半径比例", CAT_MEMBRANE, vmin=1.0, vmax=1.5, step=0.05),
    SettingSpec(3003, "press_range_screen", "按压范围", CAT_MEMBRANE, vmin=0, vmax=60, step=1),
    SettingSpec(3004, "max_dent_screen", "最大凹陷", CAT_MEMBRANE, vmin=0, vmax=60, step=1),
    SettingSpec(3005, "max_bump_screen", "最大凸起", CAT_MEMBRANE, vmin=0, vmax=80, step=1),
    SettingSpec(3006, "bump_exponent", "凸起曲线指数", CAT_MEMBRANE, editable=False),
    SettingSpec(3007, "bump_cap", "凸起上限", CAT_MEMBRANE, editable=False),
    SettingSpec(3008, "bump_tip_radius_mul", "凸起尖端系数", CAT_MEMBRANE, editable=False),
    SettingSpec(3009, "deform_profile_w1", "变形宽峰权重", CAT_MEMBRANE, editable=False),
    SettingSpec(3010, "deform_profile_w2", "变形窄峰权重", CAT_MEMBRANE, editable=False),
    SettingSpec(3011, "deform_profile_exp1", "变形宽峰指数", CAT_MEMBRANE, editable=False),
    SettingSpec(3012, "deform_profile_exp2", "变形窄峰指数", CAT_MEMBRANE, editable=False),
    SettingSpec(3013, "wake_cap_screen", "尾迹最大幅度", CAT_MEMBRANE, vmin=0, vmax=30, step=0.5),
    SettingSpec(3014, "wake_factor", "尾迹速度系数", CAT_MEMBRANE, vmin=0, vmax=2, step=0.05),
    SettingSpec(3015, "wake_smooth", "尾迹幅度平滑", CAT_MEMBRANE, vmin=0, vmax=1, step=0.01),
    SettingSpec(3016, "wake_decay", "尾迹衰减", CAT_MEMBRANE, vmin=0, vmax=1, step=0.01),
    SettingSpec(3017, "wake_pos_smooth", "尾迹位置平滑", CAT_MEMBRANE, vmin=0, vmax=1, step=0.01),
    SettingSpec(3018, "wake_speed_threshold", "尾迹速度阈值", CAT_MEMBRANE, editable=False),
    SettingSpec(3019, "wake_amt_threshold", "尾迹生效阈值", CAT_MEMBRANE, editable=False),
    SettingSpec(3020, "wake_exponent", "尾迹轮廓指数", CAT_MEMBRANE, editable=False),

    # 4xxx 状态阈值
    SettingSpec(4001, "hang_ms", "长按悬挂时间", CAT_STATE, vmin=0.1, vmax=2.0, step=0.05,
                desc="长按多少秒进入水滴悬挂"),
    SettingSpec(4002, "fly_threshold", "甩出速度阈值", CAT_STATE, vmin=1, vmax=50, step=1),
    SettingSpec(4003, "fly_speed_mul", "松手速度倍率", CAT_STATE, vmin=0.5, vmax=3, step=0.1),
    SettingSpec(4004, "stick_grace_dist", "撕下保护距离", CAT_STATE, vmin=0, vmax=200, step=5),

    # 5xxx 眼睛
    SettingSpec(5001, "eye_dx_screen", "眼间距半宽", CAT_EYE, vmin=2, vmax=30, step=0.5),
    SettingSpec(5002, "eye_r_screen", "眼睛横半径", CAT_EYE, vmin=2, vmax=20, step=0.5),
    SettingSpec(5003, "eye_r_y_extra_screen", "纵半径额外量", CAT_EYE, vmin=0, vmax=10, step=0.2),
    SettingSpec(5004, "eye_y_offset_screen", "眼睛上移量", CAT_EYE, vmin=0, vmax=20, step=0.5),
    SettingSpec(5005, "eye_stick_offset", "粘墙偏移", CAT_EYE, vmin=0, vmax=20, step=0.5),
    SettingSpec(5006, "eye_pos_smooth", "眼睛位置平滑", CAT_EYE, vmin=0, vmax=1, step=0.01),
    SettingSpec(5007, "eye_rot_smooth", "眼睛旋转平滑", CAT_EYE, vmin=0, vmax=1, step=0.01),
    SettingSpec(5008, "eye_pupil_influence", "瞳孔影响", CAT_EYE, vmin=0, vmax=1, step=0.01),
    SettingSpec(5009, "pupil_max_screen", "瞳孔最大偏移", CAT_EYE, vmin=0, vmax=20, step=0.5),
    SettingSpec(5010, "pupil_dist_screen", "瞳孔跟踪距离", CAT_EYE, vmin=50, vmax=1000, step=10),
    SettingSpec(5011, "hang_pupil_vel_factor", "悬挂瞳孔速度系数", CAT_EYE, editable=False),
    SettingSpec(5012, "pupil_hang_max", "悬挂瞳孔上限", CAT_EYE, editable=False),
    SettingSpec(5013, "fly_pupil_offset", "飞行瞳孔偏移", CAT_EYE, editable=False),
    SettingSpec(5014, "fall_pupil_offset", "下坠瞳孔偏移", CAT_EYE, editable=False),
    SettingSpec(5015, "eye_squeeze_stroke_ratio", "><笔画粗细比", CAT_EYE,
                vmin=0.2, vmax=1.0, step=0.05,
                desc="><表情笔画粗细占眼睛横半径的比例"),
    SettingSpec(5016, "eye_hollow_ratio", "空心眼内轴比例", CAT_EYE,
                vmin=0.3, vmax=0.9, step=0.05,
                desc="空心椭圆内长短轴与外长短轴的比例（2/3≈0.67）"),

    # 6xxx 粒子/涟漪
    SettingSpec(6001, "particle_drag", "粒子阻尼", CAT_PARTICLE, vmin=0.8, vmax=1.0, step=0.01),
    SettingSpec(6002, "particle_min_speed_ratio", "粒子最小速比", CAT_PARTICLE, editable=False),
    SettingSpec(6003, "particle_life_min", "粒子最短寿命", CAT_PARTICLE, vtype="int", vmin=1, vmax=60, step=1),
    SettingSpec(6004, "particle_life_max", "粒子最长寿命", CAT_PARTICLE, vtype="int", vmin=10, vmax=120, step=1),
    SettingSpec(6005, "particle_alpha_max", "粒子最大alpha", CAT_PARTICLE, vmin=0, vmax=255, step=5),
    SettingSpec(6006, "particle_sizes", "粒子尺寸池", CAT_PARTICLE, editable=False, vtype="tuple"),
    SettingSpec(6007, "ripple_grow_screen", "涟漪扩散速度", CAT_PARTICLE, vmin=0.5, vmax=10, step=0.5),
    SettingSpec(6008, "ripple_alpha_decay", "涟漪衰减", CAT_PARTICLE, vmin=1, vmax=50, step=1),
    SettingSpec(6009, "ripple_initial_alpha", "涟漪初始alpha", CAT_PARTICLE, vmin=0, vmax=255, step=5),
    SettingSpec(6010, "crossing_particle_count", "穿膜粒子数", CAT_PARTICLE, editable=False),
    SettingSpec(6011, "crossing_particle_speed", "穿膜粒子速度", CAT_PARTICLE, editable=False),
    SettingSpec(6012, "stick_particle_count", "粘墙粒子数", CAT_PARTICLE, editable=False),
    SettingSpec(6013, "stick_particle_speed", "粘墙粒子速度", CAT_PARTICLE, editable=False),
    SettingSpec(6014, "click_particle_count", "点击粒子数", CAT_PARTICLE, editable=False),
    SettingSpec(6015, "click_particle_speed", "点击粒子速度", CAT_PARTICLE, editable=False),
    SettingSpec(6016, "fall_particle_count", "撞底粒子数", CAT_PARTICLE, editable=False),
    SettingSpec(6017, "fall_particle_speed", "撞底粒子速度", CAT_PARTICLE, editable=False),
    SettingSpec(6018, "bump_particle_prob", "凸起粒子概率", CAT_PARTICLE, vmin=0, vmax=1, step=0.05),
    SettingSpec(6019, "bump_particle_count", "凸起粒子数", CAT_PARTICLE, editable=False),
    SettingSpec(6020, "bump_particle_speed", "凸起粒子速度", CAT_PARTICLE, editable=False),
    SettingSpec(6021, "drag_particle_prob", "拖动水花概率", CAT_PARTICLE, vmin=0, vmax=1, step=0.05),
    SettingSpec(6022, "hang_drip_prob", "悬挂滴水概率", CAT_PARTICLE, vmin=0, vmax=1, step=0.01),
    SettingSpec(6023, "hang_drip_speed", "悬挂滴水速度", CAT_PARTICLE, editable=False),
    SettingSpec(6024, "fall_drip_threshold", "下坠滴水阈值", CAT_PARTICLE, editable=False),
    SettingSpec(6025, "fall_drip_prob", "下坠滴水概率", CAT_PARTICLE, vmin=0, vmax=1, step=0.01),
    SettingSpec(6026, "fly_trail_prob", "飞行拖尾概率", CAT_PARTICLE, vmin=0, vmax=1, step=0.05),
    SettingSpec(6027, "fly_trail_speed", "飞行拖尾速度", CAT_PARTICLE, editable=False),
    SettingSpec(6028, "bump_particle_threshold", "凸起粒子阈值", CAT_PARTICLE, editable=False),

    # 7xxx 辉光/玻璃
    SettingSpec(7002, "glow_bump_boost", "凸起辉光增强", CAT_GLASS, editable=False),
    SettingSpec(7003, "glow_dent_boost", "凹陷辉光减弱", CAT_GLASS, editable=False),
    SettingSpec(7004, "glow_fly_boost", "飞行辉光增强", CAT_GLASS, editable=False),
    SettingSpec(7005, "glow_fall_boost_mul", "下坠辉光系数", CAT_GLASS, editable=False),
    SettingSpec(7006, "body_fill_color", "身体填充颜色", CAT_GLASS, vtype="color"),
    SettingSpec(7007, "body_fill_alpha", "身体填充透明度", CAT_GLASS, vmin=0, vmax=255, step=1),
    SettingSpec(7008, "glass_edge_width_out", "外描边宽度", CAT_GLASS, vmin=0, vmax=8, step=0.5),
    SettingSpec(7009, "glass_edge_alpha_out", "外描边alpha", CAT_GLASS, vmin=0, vmax=255, step=5),
    SettingSpec(7010, "glass_edge_width_in", "内描边宽度", CAT_GLASS, vmin=0, vmax=4, step=0.5),
    SettingSpec(7011, "glass_edge_alpha_in", "内描边alpha", CAT_GLASS, vmin=0, vmax=255, step=5),
    SettingSpec(7012, "specular_alpha", "高光alpha", CAT_GLASS, vmin=0, vmax=255, step=5),
    SettingSpec(7013, "specular_rx_mul", "高光横半径", CAT_GLASS, vmin=0.1, vmax=1, step=0.05),
    SettingSpec(7014, "specular_ry_mul", "高光纵半径", CAT_GLASS, vmin=0.05, vmax=0.8, step=0.05),
    SettingSpec(7015, "specular_y_offset", "高光上移量", CAT_GLASS, vmin=0, vmax=1, step=0.05),
    SettingSpec(7016, "specular_mid_stop", "高光中段位置", CAT_GLASS, editable=False),
    SettingSpec(7017, "specular_mid_alpha_ratio", "高光中段比例", CAT_GLASS, editable=False),
    SettingSpec(7018, "refract_rim_width", "折射亮带宽度", CAT_GLASS, vmin=0, vmax=12, step=0.5),
    SettingSpec(7019, "refract_rim_alpha", "折射亮带alpha", CAT_GLASS, vmin=0, vmax=255, step=5),

    # 8xxx 透镜/倒影/抓屏
    SettingSpec(8001, "mirror_max_dist", "倒影淡出距离", CAT_LENS, vmin=1, vmax=10, step=0.5),
    SettingSpec(8002, "mirror_base_alpha", "倒影不透明度", CAT_LENS, vmin=0, vmax=1, step=0.05),
    SettingSpec(8003, "mirror_scale_mul", "倒影放大倍率", CAT_LENS, vmin=0.5, vmax=4, step=0.1),
    SettingSpec(8004, "mirror_min_scale", "倒影最小缩放", CAT_LENS, vmin=0.05, vmax=1, step=0.05),
    SettingSpec(8005, "mirror_max_scale", "倒影最大缩放", CAT_LENS, vmin=0.5, vmax=3, step=0.05),
    SettingSpec(8006, "mirror_blur", "倒影模糊", CAT_LENS, vmin=0, vmax=1, step=0.05,
                desc="0=锐利，越小越模糊"),
    SettingSpec(8007, "mirror_ray_dist_mul", "倒影射线距离", CAT_LENS, editable=False),
    SettingSpec(8008, "mirror_cursor_interval_ms", "光标抓取间隔", CAT_LENS,
                vtype="int", vmin=16, vmax=500, step=10),
    SettingSpec(8009, "capture_mode", "抓屏模式", CAT_LENS, vtype="str",
                desc="affinity=Win10零闪烁 / opacity=兼容回退 / off=关闭"),
    SettingSpec(8010, "capture_interval_ms", "抓帧间隔", CAT_LENS,
                vtype="int", vmin=16, vmax=1000, step=10, visible_if=_cap_on("capture_mode")),
    SettingSpec(8011, "refract_lens_strength", "透镜扭曲强度", CAT_LENS,
                vmin=0, vmax=1, step=0.05, visible_if=_cap_on("capture_mode")),
    SettingSpec(8012, "refract_bg_margin", "透镜采样边距", CAT_LENS,
                vmin=0.5, vmax=4, step=0.1, visible_if=_cap_on("capture_mode")),
    SettingSpec(8013, "edge_table_samples", "边缘表采样数", CAT_LENS, editable=False, vtype="int"),
    SettingSpec(8014, "ray_edge_iterations", "射线求交迭代", CAT_LENS, editable=False, vtype="int"),
    SettingSpec(8015, "curvature_delta", "曲率步长", CAT_LENS, editable=False),
    SettingSpec(8016, "curvature_search_mul", "曲率搜索系数", CAT_LENS, editable=False),
    SettingSpec(8017, "curvature_min_radius", "最小曲率半径", CAT_LENS, editable=False),

    # 9xxx 菜单
    SettingSpec(9001, "menu_item_height_screen", "菜单项高度", CAT_MENU, vmin=16, vmax=64, step=1),
    SettingSpec(9002, "menu_padding_screen", "菜单内边距", CAT_MENU, vmin=4, vmax=60, step=1),
    SettingSpec(9003, "menu_font_size_screen", "菜单字号", CAT_MENU, vtype="int", vmin=8, vmax=32, step=1),
    SettingSpec(9004, "menu_min_width_screen", "菜单最小宽度", CAT_MENU, vmin=40, vmax=300, step=2),
    SettingSpec(9005, "menu_squircle_n", "超椭圆幂次", CAT_MENU, vmin=2, vmax=10, step=0.5,
                desc="2=椭圆, 4=squircle, 越大越方"),
    SettingSpec(9006, "menu_anim_speed", "菜单动画速度", CAT_MENU, vmin=0.05, vmax=0.5, step=0.01),
    SettingSpec(9007, "menu_hover_open_threshold", "悬停检测阈值", CAT_MENU, editable=False),
    SettingSpec(9008, "menu_eye_y_ratio", "菜单眼睛Y比例", CAT_MENU, editable=False),
    SettingSpec(9009, "menu_eye_area_ratio", "菜单眼睛区比例", CAT_MENU, editable=False),
    SettingSpec(9010, "menu_height_item_factor", "菜单高度项系数", CAT_MENU, editable=False),
    SettingSpec(9011, "menu_height_pad_factor", "菜单高度边距系数", CAT_MENU, editable=False),
    SettingSpec(9012, "menu_screen_edge_margin", "菜单边缘余量", CAT_MENU,
                vmin=0, vmax=50, step=1,
                desc="菜单展开时距屏幕边缘的最小余量（屏幕像素）"),
    SettingSpec(9013, "menu_text_alpha_hover", "选中文字alpha", CAT_MENU, vmin=0, vmax=255, step=5),
    SettingSpec(9014, "menu_text_alpha_normal", "未选中文字alpha", CAT_MENU, vmin=0, vmax=255, step=5),
    SettingSpec(9015, "menu_text_color_hover", "选中文字颜色", CAT_MENU, vtype="color"),
    SettingSpec(9016, "menu_text_color_normal", "未选中文字颜色", CAT_MENU, vtype="color"),
    SettingSpec(9017, "menu_corner_size_screen", "菜单圆角大小", CAT_MENU,
                vmin=0, vmax=40, step=1,
                desc="菜单超椭圆圆角大小（屏幕像素），0=直角"),

    # 10xxx 颜色
    SettingSpec(10001, "particle_colors", "粒子颜色组", CAT_COLOR, editable=False, vtype="color"),
    SettingSpec(10002, "eye_color", "眼睛颜色", CAT_COLOR, vtype="color"),
    SettingSpec(10003, "glow_stops", "辉光渐变色标", CAT_COLOR, editable=False, vtype="tuple"),
    SettingSpec(10004, "body_stops", "身体渐变色标", CAT_COLOR, editable=False, vtype="tuple"),
    SettingSpec(10005, "ripple_color", "涟漪颜色", CAT_COLOR, vtype="color"),
    SettingSpec(10006, "glass_edge_color", "外描边颜色", CAT_COLOR, vtype="color"),
    SettingSpec(10007, "glass_edge_color_in", "内描边颜色", CAT_COLOR, vtype="color"),

    # 11xxx 形状
    SettingSpec(11001, "circle_segments", "圆形顶点数", CAT_SHAPE, editable=False, vtype="int"),
    SettingSpec(11002, "teardrop_arc_segments", "水滴圆弧段数", CAT_SHAPE, editable=False, vtype="int"),
    SettingSpec(11003, "teardrop_smooth_range", "锥尖平滑范围", CAT_SHAPE, editable=False),
    SettingSpec(11004, "teardrop_min_tip_ratio", "锥尖最小距离", CAT_SHAPE, editable=False),
    SettingSpec(11005, "teardrop_tip_width_screen", "提起平顶宽度", CAT_SHAPE,
                vtype="float", vmin=0, vmax=40, step=0.5,
                desc="提起/悬挂时水滴平顶宽度（屏幕像素），0=尖顶"),
    SettingSpec(11006, "teardrop_corner_ratio", "平顶圆角比", CAT_SHAPE, editable=False,
                vmin=0, vmax=1, step=0.05),
    SettingSpec(11007, "teardrop_corner_n", "平顶圆角幂次", CAT_SHAPE, editable=False,
                vmin=1, vmax=8, step=0.5),
    SettingSpec(11008, "poly_corner_ratio", "多边形圆角比", CAT_SHAPE,
                vmin=0, vmax=0.49, step=0.02,
                desc="多边形超椭圆圆角占内切圆半径比例"),
    SettingSpec(11009, "poly_corner_n", "多边形圆角幂次", CAT_SHAPE,
                vmin=1, vmax=8, step=0.5),
    # 11010/11011 已废弃（螺旋触手删除，编号永不复用）

    # 12xxx 内部固定
    SettingSpec(12001, "eye_clamp_iterations_inside", "眼内限位迭代", CAT_INTERNAL, editable=False, vtype="int"),
    SettingSpec(12002, "eye_clamp_iterations_outside", "眼外限位迭代", CAT_INTERNAL, editable=False, vtype="int"),
    SettingSpec(12003, "menu_close_threshold", "菜单关闭阈值", CAT_INTERNAL, editable=False),
    SettingSpec(12004, "stretch_threshold", "拉长生效阈值", CAT_INTERNAL, editable=False),
    SettingSpec(12005, "squash_threshold", "压扁生效阈值", CAT_INTERNAL, editable=False),
    SettingSpec(12006, "morph_threshold", "形变生效阈值", CAT_INTERNAL, editable=False),

    # ===== 13xxx 漫游 =====
    SettingSpec(13001, "wander_idle_min", "漫游发呆最短", CAT_BEHAVIOR,
                vmin=0.5, vmax=10, step=0.5,
                desc="漫游时 IDLE 发呆最短时间（秒）"),
    SettingSpec(13002, "wander_idle_max", "漫游发呆最长", CAT_BEHAVIOR,
                vmin=1, vmax=20, step=0.5,
                desc="漫游时 IDLE 发呆最长时间（秒）"),
    SettingSpec(13003, "wander_fly_speed", "漫游飞行速度", CAT_BEHAVIOR,
                vmin=1, vmax=15, step=0.5,
                desc="自由飞行的巡航速度（屏幕像素/帧@60fps）"),
    SettingSpec(13004, "wander_fly_min_speed", "飞行最低速度", CAT_BEHAVIOR,
                vmin=0.5, vmax=8, step=0.5,
                desc="速度低于此值时重新加速，避免漫游中停下"),
    SettingSpec(13005, "wander_fly_steer", "飞行转向速率", CAT_BEHAVIOR,
                vmin=0, vmax=2, step=0.05,
                desc="每帧最大转向弧度，越大拐弯越急"),
    SettingSpec(13006, "wander_cruise_speed", "沿边巡逻速度", CAT_BEHAVIOR,
                vmin=0.5, vmax=6, step=0.2,
                desc="粘滞时沿屏幕边缘巡逻的速度"),
    SettingSpec(13007, "wander_stick_min", "粘墙最短停留", CAT_BEHAVIOR,
                vmin=0.5, vmax=10, step=0.5,
                desc="粘墙后至少停留多久再脱离（秒）"),
    SettingSpec(13008, "wander_stick_max", "粘墙最长停留", CAT_BEHAVIOR,
                vmin=1, vmax=20, step=0.5,
                desc="粘墙后最多停留多久必脱离（秒）"),
    SettingSpec(13009, "wander_launch_speed", "脱离初速度", CAT_BEHAVIOR,
                vmin=2, vmax=15, step=0.5,
                desc="从墙壁弹向空中的初速度"),
    SettingSpec(13010, "wander_steer_drift", "换航向最大偏转", CAT_BEHAVIOR,
                editable=False, vmin=0, vmax=5, step=0.1),
    SettingSpec(13011, "wander_shape_amount", "漫游变形强度", CAT_BEHAVIOR,
                vmin=0, vmax=1, step=0.05,
                desc="0=纯圆，1=完整台型；飞行时后方拉平的程度"),
    SettingSpec(13012, "wander_shape_tip_dist", "后台线段距离", CAT_BEHAVIOR,
                editable=False, vmin=1.0, vmax=2.0, step=0.05,
                desc="后台线段距圆心的倍数（×R），默认1.2"),
    SettingSpec(13013, "wander_shape_tip_hw", "后台线段半宽", CAT_BEHAVIOR,
                editable=False, vmin=0.1, vmax=1.0, step=0.05,
                desc="后台线段半宽倍数（×R），全宽=2×半宽=R"),
    SettingSpec(13014, "wander_shape_corner_ratio", "台型圆角比例", CAT_BEHAVIOR,
                vmin=0, vmax=1, step=0.05,
                desc="超椭圆圆角大小占平顶半宽的比例"),
    SettingSpec(13015, "wander_shape_corner_n", "台型圆角幂次", CAT_BEHAVIOR,
                vmin=1, vmax=6, step=0.1,
                desc="超椭圆幂次：2=圆弧，4=更方"),
    SettingSpec(13016, "wander_shape_smooth", "变形平滑速率", CAT_BEHAVIOR,
                editable=False, vmin=0.01, vmax=0.5, step=0.01),
    SettingSpec(13017, "wander_wave_amp", "漫游波幅", CAT_BEHAVIOR,
                vmin=0, vmax=15, step=0.5,
                desc="边缘行波的波幅（内部像素），0=关闭"),
    SettingSpec(13018, "wander_wave_width", "波角宽度", CAT_BEHAVIOR,
                vmin=0.1, vmax=1.5, step=0.05,
                desc="行波高斯角宽度（弧度），越小越尖"),
    SettingSpec(13019, "wander_wave_speed", "波传播速度", CAT_BEHAVIOR,
                vmin=0.5, vmax=10, step=0.5,
                desc="行波沿边缘传播角速度（弧度/秒）"),
    SettingSpec(13020, "wander_wave_interval", "波发射间隔", CAT_BEHAVIOR,
                vmin=0.3, vmax=5, step=0.1,
                desc="每隔多少秒从前方发射一个新波"),
    SettingSpec(13021, "wander_stick_pause", "撞墙停顿", CAT_BEHAVIOR,
                vmin=0, vmax=2, step=0.05,
                desc="飞行撞墙后停顿多久再沿边巡逻（秒），让挤压回弹播放"),
    SettingSpec(13022, "wander_cruise_lerp", "巡航维持系数", CAT_BEHAVIOR,
                editable=False,
                desc="FLY 巡航速度拉回目标速率的平滑系数（每帧@60fps）"),
    SettingSpec(13023, "wander_detach_normal", "弹离法线比例", CAT_BEHAVIOR,
                editable=False,
                desc="STICK 弹离墙壁时内法线方向的速度分量比例"),
    SettingSpec(13024, "wander_detach_tangent", "弹离切线比例", CAT_BEHAVIOR,
                editable=False,
                desc="STICK 弹离墙壁时切线方向的速度分量比例"),
    SettingSpec(13025, "demo_tentacle_tip_hw_screen", "演示触手台顶宽", CAT_BEHAVIOR,
                editable=False, vtype="float",
                desc="演示模式下触手平顶线段全宽（屏幕像素）"),
    SettingSpec(13026, "demo_tentacle_tip_dist_screen", "演示触手尖端距", CAT_BEHAVIOR,
                editable=False, vtype="float",
                desc="演示模式下触手尖端距圆心的距离（屏幕像素）"),
)


# ---------- 设置菜单查询接口 ----------
def get_editable_settings(cfg: "SlimeConfig"):
    """返回所有 editable=True 且 visible_if 通过的 SettingSpec 列表，供设置菜单遍历。"""
    result = []
    for spec in SETTINGS:
        if not spec.editable:
            continue
        if spec.visible_if is not None and not spec.visible_if(cfg):
            continue
        result.append(spec)
    return result


def get_setting_by_id(sid: int):
    """按编号查找 SettingSpec。"""
    for spec in SETTINGS:
        if spec.id == sid:
            return spec
    return None


def get_settings_by_category(cat: str):
    """按分类返回 SettingSpec 列表。"""
    return [s for s in SETTINGS if s.category == cat]
