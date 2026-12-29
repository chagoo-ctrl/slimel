"""核心配置用户偏好落盘测试（0.1.34）。

覆盖：白名单、类型校验、范围钳位、字符串枚举、损坏/超长文件容错、
原子写、重启后回填（含折射开关）。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from slime import SlimeConfig
from slime.config import persist
from slime.config.persist import apply_prefs, load_prefs, prefs_path, save_pref, toggle_bool_pref


def main() -> int:
    failures = []
    stats = {"total": 0}

    def check(name, ok, detail=""):
        stats["total"] += 1
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    tmp = Path(tempfile.mkdtemp(prefix="slime-prefs-"))
    path = prefs_path(tmp)

    # 默认值与路径
    check("出厂默认开启", SlimeConfig().refract_enabled is True)
    check("路径在安装根", path.name == "user_prefs.json" and path.parent == tmp)

    # 基本写读 + 重启回填
    check("写 false 成功", save_pref(path, "refract_enabled", False) is True)
    raw = json.loads(path.read_text("utf-8"))
    check("文件只含一个键", raw == {"refract_enabled": False}, raw)
    cfg = SlimeConfig()
    applied = apply_prefs(cfg, load_prefs(path))
    check("重启后为关", cfg.refract_enabled is False, applied)
    check("返回已应用键", applied == ["refract_enabled"], applied)

    # 菜单回调路径：翻转并落盘（path=None 只翻转不写盘）
    check("toggle 不落盘模式", toggle_bool_pref(None, "refract_enabled", True) is False)
    check("toggle 翻转并写盘", toggle_bool_pref(path, "refract_enabled", False) is True)
    check("toggle 后文件为 true", load_prefs(path)["refract_enabled"] is True)

    # 再写回 true（保留其它键）
    save_pref(path, "refract_enabled", True)
    save_pref(path, "capture_interval_ms", 250)
    data = load_prefs(path)
    check("多键共存", data == {"refract_enabled": True, "capture_interval_ms": 250}, data)

    # 白名单
    check("未知键拒绝", save_pref(path, "no_such_key", 1) is False)
    check("不可编辑项拒绝", save_pref(path, "edge_table_samples", 100) is False)
    check("颜色项拒绝", save_pref(path, "eye_color", (1, 2, 3, 4)) is False)

    # 类型与钳位
    save_pref(path, "refract_lens_strength", 9.9)
    check("浮点超上界钳位", load_prefs(path)["refract_lens_strength"] == 1.0, load_prefs(path))
    save_pref(path, "refract_lens_strength", -3)
    check("负值钳到 0", load_prefs(path)["refract_lens_strength"] == 0.0)
    check("int 接受整数", save_pref(path, "mirror_cursor_interval_ms", 120) is True)
    check("int 拒绝浮点", save_pref(path, "mirror_cursor_interval_ms", 120.5) is False)
    check("bool 拒绝 1", save_pref(path, "refract_enabled", 1) is False)

    # 字符串枚举
    check("capture_mode 合法", save_pref(path, "capture_mode", "off") is True)
    check("capture_mode 非法", save_pref(path, "capture_mode", "bogus") is False)

    # 手工写入脏数据：load 清洗
    path.write_text(
        json.dumps(
            {
                "refract_enabled": 1,
                "capture_interval_ms": "fast",
                "capture_mode": "affinity",
                "unknown": 5,
                "edge_table_samples": 1,
            }
        ),
        encoding="utf-8",
    )
    clean = load_prefs(path)
    check("脏数据只留合法项", clean == {"capture_mode": "affinity"}, clean)

    # 损坏 / 超长 / 非对象
    path.write_text("{not json", encoding="utf-8")
    check("损坏文件按空处理", load_prefs(path) == {})
    path.write_text("[]", encoding="utf-8")
    check("非对象按空处理", load_prefs(path) == {})
    path.write_text("x" * (persist.MAX_PREFS_BYTES + 1), encoding="utf-8")
    check("超长文件按空处理", load_prefs(path) == {})
    path.unlink()
    check("缺失文件按空处理", load_prefs(path) == {})

    # 原子写：不残留 .tmp
    save_pref(path, "capture_interval_ms", 150)
    check("无临时文件残留", not list(tmp.glob("*.tmp")), list(tmp.iterdir()))

    # apply 不因未知键/只读属性报错
    cfg2 = SlimeConfig()
    applied2 = apply_prefs(cfg2, {"no_such_key": 1, "edge_table_samples": 1})
    check("apply 忽略非法键", applied2 == [], applied2)

    print(
        "\n===== 配置偏好测试：%d 项，%d 通过 / %d 失败 ====="
        % (stats["total"], stats["total"] - len(failures), len(failures))
    )
    assert not failures, failures
    return 0


def test_test_config_persist():
    main()
