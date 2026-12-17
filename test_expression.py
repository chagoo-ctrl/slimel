#!/usr/bin/env python3
"""表情唯一收口单测（D5，纯逻辑：不创建 QApplication）。

验证 slime.behavior.expression：
- 合法值（normal/squeeze/hollow）原样透传、不重写；
- 非法字符串 / None / 缺失属性一律回退 DEFAULT_EXPRESSION；
- 常量集合与默认值符合契约；finalize 幂等。
运行：python test_expression.py
"""
from slime.behavior.expression import (
    VALID_EXPRESSIONS, DEFAULT_EXPRESSION, finalize_expression,
)

errors = []


def check(cond, msg):
    print(f"  {'OK ' if cond else 'XX '} {msg}")
    if not cond:
        errors.append(msg)


class _Ctx:
    def __init__(self, expression):
        if expression is not _MISSING:
            self.expression = expression


_MISSING = object()


def test_constants():
    check(VALID_EXPRESSIONS == {"normal", "squeeze", "hollow"},
          "合法集合恰为 normal/squeeze/hollow")
    check(DEFAULT_EXPRESSION == "normal", "默认表情为 normal")


def test_valid_passthrough():
    for value in ("normal", "squeeze", "hollow"):
        ctx = _Ctx(value)
        finalize_expression(ctx)
        check(ctx.expression == value, f"合法值 {value} 原样透传")


def test_invalid_fallback():
    for bad in ("angry", "", "NORMAL", None, 0, 3.14):
        ctx = _Ctx(bad)
        finalize_expression(ctx)
        check(ctx.expression == DEFAULT_EXPRESSION,
              f"非法值 {bad!r} 回退 {DEFAULT_EXPRESSION}")


def test_missing_attr_fallback():
    ctx = _Ctx(_MISSING)
    finalize_expression(ctx)
    check(getattr(ctx, "expression", None) == DEFAULT_EXPRESSION,
          "缺失 expression 属性时补默认值")


def test_idempotent():
    ctx = _Ctx("weird")
    finalize_expression(ctx)
    first = ctx.expression
    finalize_expression(ctx)
    check(ctx.expression == first == DEFAULT_EXPRESSION, "重复 finalize 幂等")


ALL_TESTS = [
    test_constants,
    test_valid_passthrough,
    test_invalid_fallback,
    test_missing_attr_fallback,
    test_idempotent,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"EXPRESSION TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL EXPRESSION TESTS PASSED")


if __name__ == "__main__":
    run_all()
