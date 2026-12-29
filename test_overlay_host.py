#!/usr/bin/env python3
"""叠加层面板宿主单测（C7，纯逻辑：不创建 QApplication）。

验证 render.overlay 不再写死 form/menu 类型分支，而是按优先级轮询
OverlayParticipant.overlay_active / overlay_paint：
- 非 MENU 态一律不画；
- 表单激活时表单自绘（菜单被压到 0，不画）；
- 表单不活动、菜单活动时菜单自绘；
- 同时活动只画优先级最高者且只画一次；都不活动则不画。
运行：python test_overlay_host.py
"""

from slime.states import MENU, IDLE
from slime.render.overlay import paint_active_overlay, _participants

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


class _FakePanel:
    def __init__(self, name, active):
        self.name = name
        self._active = active
        self.paints = 0
        self.last_ctx = None

    def overlay_active(self, ctx):
        return self._active

    def overlay_paint(self, painter, ctx):
        self.paints += 1
        self.last_ctx = ctx


class _Ctx:
    def __init__(self, state, form, menu):
        self.state = state
        self.form_controller = form
        self.menu = menu


def _pair(form_active=False, menu_active=False, state=MENU):
    form = _FakePanel("form", form_active)
    menu = _FakePanel("menu", menu_active)
    return _Ctx(state, form, menu), form, menu


def test_non_menu_state_paints_nothing():
    ctx, form, menu = _pair(form_active=True, menu_active=True, state=IDLE)
    paint_active_overlay("PAINTER", ctx)
    check(form.paints == 0 and menu.paints == 0, "非 MENU 态不叠加任何面板")


def test_form_active_wins():
    ctx, form, menu = _pair(form_active=True, menu_active=True)
    paint_active_overlay("PAINTER", ctx)
    check(form.paints == 1 and menu.paints == 0, "表单优先且只画一次")


def test_menu_paints_when_form_idle():
    ctx, form, menu = _pair(form_active=False, menu_active=True)
    paint_active_overlay("PAINTER", ctx)
    check(form.paints == 0 and menu.paints == 1, "表单不活动时菜单自绘")
    check(menu.last_ctx is ctx, "自绘时收到 ctx")


def test_none_active():
    ctx, form, menu = _pair(form_active=False, menu_active=False)
    paint_active_overlay("PAINTER", ctx)
    check(form.paints == 0 and menu.paints == 0, "都不活动则不画")


def test_participant_order():
    ctx, _, _ = _pair()
    seq = [p.name for p in _participants(ctx)]
    check(seq == ["form", "menu"], f"叠加优先级顺序应为 form→menu，实际 {seq}")


def test_real_panels_implement_protocol():
    """真实菜单/表单控制器都提供自绘接口（结构性防回退）。"""
    from slime.ui.menu.view import SlimeMenu
    from slime.panels.form_controller import FormController

    for cls in (SlimeMenu, FormController):
        check(
            hasattr(cls, "overlay_active") and hasattr(cls, "overlay_paint"),
            f"{cls.__name__} 必须实现 OverlayParticipant",
        )


ALL_TESTS = [
    test_non_menu_state_paints_nothing,
    test_form_active_wins,
    test_menu_paints_when_form_idle,
    test_none_active,
    test_participant_order,
    test_real_panels_implement_protocol,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"OVERLAY HOST TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL OVERLAY HOST TESTS PASSED")


if __name__ == "__main__":
    run_all()
