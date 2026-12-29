"""透镜折射开关测试。"""

from __future__ import annotations

from slime import SlimeConfig, get_setting_by_id
from slime.render.layers.background_refraction import BackgroundRefractionLayer
from slime.ui.menu.builder import build_settings_submenu


class _Autostart:
    def build_menu(self, host):
        return [("fake", None)]


class _Host:
    def __init__(self):
        self.cfg = SlimeConfig()
        self.autostart = _Autostart()

    def _start_demo(self):
        pass

    def _toggle_wander(self):
        pass

    def _cycle_text_theme(self):
        pass

    def _toggle_menu_bold(self):
        pass

    def _toggle_refract(self):
        self.cfg.refract_enabled = not self.cfg.refract_enabled
        return True

    def _refresh_menu_keep_page(self):
        pass


class _Ctx:
    def __init__(self, cfg):
        self.cfg = cfg
        self._bg_pix = object()


def main() -> int:
    failures = []

    def check(name, ok, detail=""):
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    cfg = SlimeConfig()
    check("默认开启", cfg.refract_enabled is True)
    spec = get_setting_by_id(8020)
    check("8020 存在", spec is not None and spec.key == "refract_enabled", spec)
    check("8020 是 bool", spec is not None and spec.vtype == "bool", spec)
    layer = BackgroundRefractionLayer()
    check("有帧时开启", layer.enabled(_Ctx(cfg)) is True)
    cfg.refract_enabled = False
    check("关闭后不画真折射", layer.enabled(_Ctx(cfg)) is False)

    host = _Host()
    host.cfg.refract_enabled = True
    labels = [label for label, _ in build_settings_submenu(host)]
    check("菜单含透镜开关", any(label.startswith("透镜折射：开") for label in labels), labels)
    host.cfg.refract_enabled = False
    labels = [label for label, _ in build_settings_submenu(host)]
    check("菜单显示关", any(label == "透镜折射：关" for label in labels), labels)
    host.cfg.refract_enabled = True
    host.cfg.capture_mode = "off"
    labels = [label for label, _ in build_settings_submenu(host)]
    check("抓屏关闭提示", any(label == "透镜折射：开（抓屏关闭）" for label in labels), labels)

    before = host.cfg.refract_enabled
    result = host._toggle_refract()
    check("回调保持设置页", result is True)
    check("回调翻转配置", host.cfg.refract_enabled is (not before))

    print("\n===== 透镜折射测试：%d 通过 / %d 失败 =====" % (10 - len(failures), len(failures)))
    assert not failures, failures
    return 0


def test_test_refract_switch():
    main()
