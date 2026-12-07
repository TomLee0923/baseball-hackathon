@echo off
chcp 65001 >nul
title 戰術決策計算機
cd /d "%~dp0app"
if not exist "python\python.exe" goto offline
"python\python.exe" -I -X utf8 launcher.py
if errorlevel 1 goto offline
echo.
echo 網站已停止。可以關閉這個視窗。
pause
exit /b 0

:offline
echo 無法在這台電腦執行完整版，改開離線版。
start "" "offline.html"
timeout /t 5 >nul
exit /b 0
