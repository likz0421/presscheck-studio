@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONPATH=%~dp0resources\backend
echo PressCheck Studio 启动诊断
echo =========================
echo.
echo Python 版本与依赖自检：
"resources\python\python.exe" -c "import sys; print(sys.version); import fastapi, uvicorn, pikepdf, pymupdf, PIL, vtracer; print('deps-ok'); import app.main; print('app-ok')"
echo.
echo 退出码: %ERRORLEVEL%
echo.
echo 如果上面出现 Traceback，请把这段文字截图发给开发者。
pause
