"""把網站打包成單一 HTML（內嵌 24 種局面的分析結果），不需後端即可展示。

用法：python scripts/export_static.py   → 產生 dist/戰術決策計算機_靜態版.html
限制：靜態版沒有「條件篩選」與「查詢局面」的即時勝率（需要後端即時計算）；勝率頁的表格與驗證結果會內嵌。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402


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
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace('<link rel="stylesheet" href="assets/styles.css">', f"<style>\n{css}\n</style>")
    html = html.replace(
        '<script src="assets/app.js"></script>',
        f"<script>window.__STATIC__ = {payload};</script>\n<script>\n{js}\n</script>",
    )
    out = ROOT / "dist" / "戰術決策計算機_靜態版.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    p = build()
    print(f"已輸出 {p}（{p.stat().st_size / 1024:.0f} KB）")
