"""把網站打包成單一 HTML 離線版（內嵌分析結果與勝率模型），雙擊即可開啟，不需網路與後端。

用法：python scripts/export_static.py   → 產生 dist/戰術決策計算機_離線版.html
不需要網路：勝率模型在瀏覽器裡計算（frontend/assets/wp-lite.js），數字字型也內嵌。
限制：只少了「條件篩選」（需要後端即時查詢歷史紀錄）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import wp_tactics  # noqa: E402


def inline_fonts(css: str, assets: Path) -> str:
    """把 assets/fonts/ 的字型換成 data URL，離線也能顯示原本的數字字型。"""
    import base64
    import re

    def sub(m):
        path = assets / m.group(1)
        data = base64.b64encode(path.read_bytes()).decode()
        return f'url("data:font/woff2;base64,{data}")'
    return re.sub(r'url\("(fonts/[^"]+\.woff2)"\)', sub, css)


def build() -> Path:
    c = TestClient(main.app)
    data = {
        "meta": c.get("/api/meta").json(),
        "reTable": c.get("/api/re-table").json(),
        "steals": c.get("/api/steals").json(),
        "bunts": c.get("/api/bunts").json(),
        "quality": c.get("/api/quality").json(),
        "wpValidation": c.get("/api/wp-validation").json(),
        "wpStealGrid": c.get("/api/wp-steal-grid").json(),
        "wpTableTop": c.get("/api/wp-table", params={"half": "top"}).json(),
        "wpTableBottom": c.get("/api/wp-table", params={"half": "bottom"}).json(),
        "players": c.get("/api/players").json(),
        "wpModel": wp_tactics.static_bundle(),
        "scenario": {},
        "tactics": {},
    }
    for o in range(3):
        for b in range(8):
            body = {"outs": o, "runner_on_first": bool(b & 1), "runner_on_second": bool(b & 2), "runner_on_third": bool(b & 4)}
            data["scenario"][f"{o}-{b}"] = c.post("/api/scenario", json=body).json()
            data["tactics"][f"{o}-{b}"] = c.post("/api/tactics", json=body).json()

    fe = ROOT / "frontend"
    html = (fe / "index.html").read_text(encoding="utf-8")
    css = (fe / "assets" / "styles.css").read_text(encoding="utf-8")
    js = (fe / "assets" / "app.js").read_text(encoding="utf-8")
    wpl = (fe / "assets" / "wp-lite.js").read_text(encoding="utf-8")
    summ = (fe / "assets" / "summary.js").read_text(encoding="utf-8")
    css = inline_fonts(css, fe / "assets")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace('<link rel="stylesheet" href="assets/styles.css">', f"<style>\n{css}\n</style>")
    html = html.replace('<script src="assets/summary.js"></script>\n', "")
    html = html.replace(
        '<script src="assets/app.js"></script>',
        f"<script>window.__STATIC__ = {payload};</script>\n<script>\n{wpl}\n</script>\n<script>\n{summ}\n</script>\n<script>\n{js}\n</script>",
    )
    out = ROOT / "dist" / "戰術決策計算機_離線版.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    p = build()
    print(f"已輸出 {p}（{p.stat().st_size / 1024:.0f} KB）")
