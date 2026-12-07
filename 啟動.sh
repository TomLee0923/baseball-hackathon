#!/bin/sh
# macOS／Linux：在終端機執行 sh 啟動.sh
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "第一次執行：建立 Python 環境並安裝套件（需要網路）……"
  python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt || { echo "安裝失敗，請確認網路後重試"; exit 1; }
fi
echo "網站啟動中：http://127.0.0.1:8000/（按 Ctrl+C 停止）"
( sleep 4; (command -v open >/dev/null && open http://127.0.0.1:8000/) || (command -v xdg-open >/dev/null && xdg-open http://127.0.0.1:8000/) ) &
exec .venv/bin/python -m uvicorn main:app --app-dir src --host 127.0.0.1 --port 8000
