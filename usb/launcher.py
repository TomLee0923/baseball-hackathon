"""隨身碟一鍵啟動：用隨身 Python 啟動完整版網站，準備好就開瀏覽器；任何一步失敗就改開離線版。

放在 USB 的 app/ 資料夾裡，由「開啟戰術決策計算機.bat」呼叫：
    python\\python.exe -I -X utf8 launcher.py
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFFLINE = HERE / "offline.html"
PORTS = range(8765, 8786)
APP_ID = "tactical-decision-calculator"


def say(msg: str = "") -> None:
    print(msg, flush=True)


def open_offline(reason: str) -> None:
    say(f"完整版無法啟動（{reason}），改開離線版。")
    say("離線版也有戰術建議與勝率，只少了「只看相似比賽」。")
    webbrowser.open(OFFLINE.as_uri())


def running_instance() -> int | None:
    """已經有一個在跑（例如點了兩次）就直接用它。"""
    for port in PORTS:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.4) as r:
                if json.loads(r.read().decode()).get("status") == "ok":
                    return port
        except Exception:
            continue
    return None


def free_port() -> int:
    for port in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError(f"{PORTS.start}–{PORTS.stop - 1} 埠都被占用")


def main() -> int:
    sys.dont_write_bytecode = True  # 不在隨身碟上寫快取檔
    sys.path.insert(0, str(HERE / "src"))
    say("戰術決策計算機（完整版，隨身碟執行）")
    say("=" * 40)

    port = running_instance()
    if port:
        url = f"http://127.0.0.1:{port}/"
        say(f"已經在執行中，直接打開 {url}")
        webbrowser.open(url)
        return 0

    say("正在啟動……從隨身碟第一次啟動約需 10–40 秒，請稍候。")
    try:
        port = free_port()
        import uvicorn
        import main as website  # 載入 pandas 與資料
    except Exception as e:  # noqa: BLE001
        open_offline(f"{type(e).__name__}: {e}")
        return 0

    server = uvicorn.Server(uvicorn.Config(website.app, host="127.0.0.1", port=port, log_level="warning"))
    url = f"http://127.0.0.1:{port}/"
    opened = threading.Event()

    def opener() -> None:
        for _ in range(240):  # 最多等 60 秒
            if server.started:
                try:  # 先讓伺服器把常用資料載入，網頁打開時比較快
                    urllib.request.urlopen(url + "api/re-table", timeout=30).read()
                except Exception:
                    pass
                say(f"已啟動：{url}")
                say("這個視窗不要關；關掉視窗，網站就會停止。")
                webbrowser.open(url)
                opened.set()
                return
            if server.should_exit:
                return
            time.sleep(0.25)
        server.should_exit = True

    threading.Thread(target=opener, daemon=True).start()
    try:
        server.run()
    except Exception as e:  # noqa: BLE001
        if not opened.is_set():
            open_offline(f"{type(e).__name__}: {e}")
        return 0
    if not opened.is_set():
        open_offline("伺服器沒有在時間內啟動")
    return 0


if __name__ == "__main__":
    sys.exit(main())
