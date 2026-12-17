#!/usr/bin/env bash
# 一键回归：架构护栏（纯静态）-> gfx 地基 -> ui 配置切片 -> ui 样式内核 -> ui 盒模型 -> ui 菜单模型 -> ui 菜单端口 -> ui 菜单控制器 -> ui 菜单绘制 -> ui 菜单图标 -> 叠加层面板宿主 -> 脚本系统 -> 脚本宿主 -> 脚本自启动 -> 本体开机启动 -> 输入路由 -> 离屏漫游 -> 离屏冒烟 -> 表情收口 -> 更新清单 -> 更新引擎 -> 加密包 -> 透镜折射 -> 单实例控制。
# 任一失败立即以非零码退出，最后打印汇总。用法：bash run_tests.sh
set -u
cd "$(dirname "$0")"
export QT_QPA_PLATFORM=offscreen
PY="${PYTHON:-python3}"

run() {
    local name="$1"; shift
    echo "=================================================="
    echo "▶ $name : $*"
    echo "=================================================="
    "$@"
    local code=$?
    if [ $code -ne 0 ]; then
        echo "✗ $name 失败（exit=$code）"
        echo "==================== 汇总 ===================="
        echo "在「$name」处失败，后续用例未执行。"
        exit $code
    fi
    echo "✓ $name 通过"
    RESULTS+=("$name")
}

RESULTS=()
run "架构护栏"      "$PY" test_architecture.py
run "gfx 地基测试"   "$PY" test_gfx.py
run "抓屏模块测试"   "$PY" test_capture.py
run "ui 配置切片"    "$PY" test_ui_config.py
run "ui 样式内核"    "$PY" test_ui_style.py
run "ui 盒模型"      "$PY" test_ui_box.py
run "ui 菜单模型"    "$PY" test_ui_menu_model.py
run "ui 菜单端口"    "$PY" test_ui_menu_ports.py
run "ui 菜单控制器"  "$PY" test_ui_menu_controller.py
run "ui 菜单绘制"    "$PY" test_ui_menu_paint.py
run "ui 菜单图标"    "$PY" test_ui_menu_icons.py
run "叠加层面板宿主"  "$PY" test_overlay_host.py
run "脚本系统测试"  "$PY" test_script_system.py
run "脚本宿主测试"  "$PY" test_script_host.py
run "脚本自启动测试" "$PY" test_autostart.py
run "本体开机启动测试" "$PY" test_bootstart.py
run "输入路由测试"  "$PY" test_input_router.py
run "漫游/表单测试" "$PY" test_wander.py
run "离屏冒烟测试"  "$PY" test_smoke.py
run "表情收口测试"  "$PY" test_expression.py
run "更新清单测试"  "$PY" test_update_manifest.py
run "更新引擎测试"  "$PY" test_update_engine.py
run "加密包测试"    "$PY" test_update_encrypted.py
run "透镜折射测试"  "$PY" test_refract_switch.py
run "配置偏好测试"  "$PY" test_config_persist.py
run "单实例控制测试" "$PY" test_runtime_control.py

echo "==================== 汇总 ===================="
for name in "${RESULTS[@]}"; do echo "  ✓ $name"; done
echo "全部 ${#RESULTS[@]} 套回归通过。"
