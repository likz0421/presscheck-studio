@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动插件安装器...
echo.
"resources\python\python.exe" install_plugins.py
echo.
pause
