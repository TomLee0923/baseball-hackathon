@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 戰術決策計算機（本機版）

where python >nul 2>nul
if errorlevel 1 goto nopython

if exist ".venv\Scripts\python.exe" goto run
echo 第一次執行：建立 Python 環境並安裝套件，需要網路，約 1 到 3 分鐘……
python -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto fail

:run
echo.
echo 網站啟動中，瀏覽器會自動打開 http://127.0.0.1:8000/
echo 這個視窗不要關；關掉視窗，網站就會停止。
echo 之後不需要網路。
echo.
start "" cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:8000/"
".venv\Scripts\python.exe" -m uvicorn main:app --app-dir src --host 127.0.0.1 --port 8000
echo.
echo 網站已停止。如果上面有錯誤訊息，常見原因是 8000 埠被其他程式占用，請關掉其他啟動視窗後再試一次。
pause
exit /b 0

:nopython
echo 找不到 Python。請先到 https://www.python.org/downloads/ 安裝 Python 3.11 以上，
echo 安裝畫面記得勾選「Add python.exe to PATH」，裝好後再雙擊這個檔案。
pause
exit /b 1

:fail
echo 安裝失敗。請確認有網路後再雙擊一次；若仍失敗，刪除 .venv 資料夾後重試。
pause
exit /b 1
