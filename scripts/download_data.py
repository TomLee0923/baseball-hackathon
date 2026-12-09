"""下載 Rebas 野球革命 Open Data 的中職 2023–2026 例行賽資料到 data/raw/。

資料授權：ODC-By（https://github.com/rebas-tw/rebas.tw-open-data）
用法：python scripts/download_data.py
"""
from __future__ import annotations

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
BASE = "https://github.com/rebas-tw/rebas.tw-open-data/releases/download"
FILES = [
    "v0.1.0-2023.0/CPBL-2023-G1-G150-OpenData.zip",
    "v0.1.0-2023.1/CPBL-2023-G151-G300-OpenData.zip",
    "v0.1.0-2024/CPBL-2024-OpenData.zip",
    "v0.1.0-2025/CPBL-2025-OpenData.zip",
]
# 2026 例行賽（Rebas Open Data）：GitHub 發布頁尚未列出時，請把 CPBL-2026-OpenData.zip 解壓到 data/raw/CPBL-2026-OpenData/
MANUAL = {"CPBL-2026-OpenData": "CPBL-2026-OpenData.zip"}


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for rel in FILES:
        name = rel.split("/")[-1]
        target = RAW / name.removesuffix(".zip")
        if target.exists() and any(target.rglob("*.json")):
            print(f"已存在，略過：{name}")
            continue
        print(f"下載 {name} …", flush=True)
        with urllib.request.urlopen(f"{BASE}/{rel}", timeout=300) as resp:
            data = resp.read()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for member in zf.infolist():
                dest = (target / member.filename).resolve()
                if not str(dest).startswith(str(target.resolve())):
                    sys.exit(f"壓縮檔路徑異常：{member.filename}")
            zf.extractall(target)
    for folder, name in MANUAL.items():
        if not ((RAW / folder).exists() and any((RAW / folder).rglob("*.json"))):
            print(f"缺少 {folder}：請把 {name} 解壓到 data/raw/{folder}/")
    n = sum(1 for p in RAW.rglob("*.json") if not p.name.endswith("OpenData.json"))
    print(f"完成：data/raw 內共有 {n} 場比賽檔（預期 1,380）")


if __name__ == "__main__":
    main()
