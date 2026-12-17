"""SlimeConfig 运行时配置数据类（config 子包，阶段五自原 config.py 拆出）。

持有运行时实际值，模块经 ctx.cfg.xxx 访问；dataclass 字段与
settings_table.SETTINGS 的 key 一一对应，由 test_config_double_write_consistency
护栏强制。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtGui import QColor

# ui 联邦配置切片（菜单 + 球内表单）。该切片零 slime 依赖，单向引入不构成环。
from ..ui.config import UIConfig


# ---------- 配置数据类 ----------
@dataclass
class SlimeConfig:
    # ===== 1xxx 窗口/渲染 =====
    pixel_scale: int = 2              # 1001 像素块放大倍数（内部低分辨率画布最近邻放大，DEV §5）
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
    capture_fallback_on_unsupported: str = 'off'  # 8018 系统不支持affinity时的回退 off/opacity
    capture_affinity_hack: bool = False  # 8019 实验性：顺序hack让Win10分层窗口设affinity（默认关闭）
    refract_enabled: bool = True       # 8020 透镜折射总开关（真背景折射；伪折射亮带不受影响）

    # ===== ui 模块配置切片（联邦配置：菜单 + 球内表单）=====
    # 去数字编号、字段名即身份；34 个字段的定义/默认/钳位/作用注释全部在 slime/ui/config.py。
    # 菜单/表单只经本切片读写（cfg.ui.layout/theme.字段名）；旧扁平名与兼容门面已于 U-C5 删除。
    ui: UIConfig = field(default_factory=UIConfig)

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

    # ===== 14xxx 脚本安装 / 忙碌指示 =====
    script_install_enabled: bool = True     # 14001 缺依赖脚本是否提供「自动安装」入口
    busy_wave_enabled: bool = True          # 14002 等待时身体边缘顺时针行波开关
    busy_wave_amp: float = 3.0              # 14003 忙碌波波幅（内部像素）
    busy_wave_period: float = 3.0           # 14004 波沿边缘转一圈的秒数（越小越快）
    busy_wave_lobes: int = 3                # 14005 绕边缘一周的波瓣数
    busy_wave_fade: float = 0.18            # 14006 波强度启停缓动速率（每帧@60fps）
    busy_max_lines: int = 6                 # 14007 安装页最多显示的 pip 输出行数
    install_success_hold: float = 1.5       # 14008 安装成功后结果页停留秒数
    pip_index_url: str = ""                 # 14009 pip 源（空串=跟随系统 pip 默认配置）
    autostart_delay_seconds: float = 2.0    # 14010 主程序启动后延迟多久拉起自启脚本（秒）
    autostart_stop_on_exit: bool = True     # 14011 退出时是否调用自启脚本的停止钩子

    def __post_init__(self) -> None:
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
        if self.capture_fallback_on_unsupported not in ('off', 'opacity'):
            warnings.warn(
                f"capture_fallback_on_unsupported="
                f"{self.capture_fallback_on_unsupported!r} 非法，归一化到 'off'")
            self.capture_fallback_on_unsupported = 'off'
        if self.autostart_delay_seconds < 0:
            warnings.warn(
                f"autostart_delay_seconds={self.autostart_delay_seconds} < 0，钳位到 0")
            self.autostart_delay_seconds = 0.0
        elif self.autostart_delay_seconds > 60:
            warnings.warn(
                f"autostart_delay_seconds={self.autostart_delay_seconds} > 60，钳位到 60")
            self.autostart_delay_seconds = 60.0
