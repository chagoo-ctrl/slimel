@echo off
REM 一键回归：架构护栏（纯静态）-> gfx 地基 -> ui 配置切片 -> ui 样式内核 -> ui 盒模型 -> ui 菜单模型 -> ui 菜单端口 -> ui 菜单控制器 -> ui 菜单绘制 -> ui 菜单图标 -> 叠加层面板宿主 -> 脚本系统 -> 脚本宿主 -> 脚本自启动 -> 本体开机启动 -> 输入路由 -> 离屏漫游 -> 离屏冒烟 -> 表情收口 -> 更新清单 -> 更新引擎 -> 加密包 -> 透镜折射 -> 单实例控制。
REM 任一失败立即以非零码退出，最后打印汇总。用法：双击或 run_tests.bat
setlocal
cd /d "%~dp0"
set QT_QPA_PLATFORM=offscreen
if "%PYTHON%"=="" set PYTHON=python

call :RUN "架构护栏" %PYTHON% test_architecture.py || goto :fail
call :RUN "gfx 地基测试" %PYTHON% test_gfx.py || goto :fail
call :RUN "抓屏模块测试" %PYTHON% test_capture.py || goto :fail
call :RUN "ui 配置切片" %PYTHON% test_ui_config.py || goto :fail
call :RUN "ui 样式内核" %PYTHON% test_ui_style.py || goto :fail
call :RUN "ui 盒模型" %PYTHON% test_ui_box.py || goto :fail
call :RUN "ui 菜单模型" %PYTHON% test_ui_menu_model.py || goto :fail
call :RUN "ui 菜单端口" %PYTHON% test_ui_menu_ports.py || goto :fail
call :RUN "ui 菜单控制器" %PYTHON% test_ui_menu_controller.py || goto :fail
call :RUN "ui 菜单绘制" %PYTHON% test_ui_menu_paint.py || goto :fail
call :RUN "ui 菜单图标" %PYTHON% test_ui_menu_icons.py || goto :fail
call :RUN "叠加层面板宿主" %PYTHON% test_overlay_host.py || goto :fail
call :RUN "脚本系统测试" %PYTHON% test_script_system.py || goto :fail
call :RUN "脚本宿主测试" %PYTHON% test_script_host.py || goto :fail
call :RUN "脚本自启动测试" %PYTHON% test_autostart.py || goto :fail
call :RUN "本体开机启动测试" %PYTHON% test_bootstart.py || goto :fail
call :RUN "输入路由测试" %PYTHON% test_input_router.py || goto :fail
call :RUN "漫游/表单测试" %PYTHON% test_wander.py || goto :fail
call :RUN "离屏冒烟测试" %PYTHON% test_smoke.py || goto :fail
call :RUN "表情收口测试" %PYTHON% test_expression.py || goto :fail
call :RUN "更新清单测试" %PYTHON% test_update_manifest.py || goto :fail
call :RUN "更新引擎测试" %PYTHON% test_update_engine.py || goto :fail
call :RUN "加密包测试" %PYTHON% test_update_encrypted.py || goto :fail
call :RUN "透镜折射测试" %PYTHON% test_refract_switch.py || goto :fail
call :RUN "配置偏好测试" %PYTHON% test_config_persist.py || goto :fail
call :RUN "单实例控制测试" %PYTHON% test_runtime_control.py || goto :fail

echo ==================== 汇总 ====================
echo 全部 25 套回归通过。
endlocal
exit /b 0

:RUN
echo ==================================================
echo ▶ %~1
echo ==================================================
%~2 %~3 %~4
if errorlevel 1 (
    echo ✗ %~1 失败
    exit /b 1
)
echo ✓ %~1 通过
exit /b 0

:fail
echo ==================== 汇总 ====================
echo 回归未全部通过，请查看上方输出。
endlocal
exit /b 1
