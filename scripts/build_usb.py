"""組出「隨身碟一鍵開啟」資料夾與 zip（Windows 筆電免安裝、免網路）。

    python scripts/build_usb.py   → dist/戰術決策計算機_隨身碟版.zip

內容：可攜式 Windows Python（python-build-standalone，核對 SHA256）＋ win_amd64 套件 ＋ 網站程式與資料
＋ 離線版 HTML ＋ 啟動檔（usb/）。需要網路（GitHub、PyPI）。
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBS_TAG = "20241206"
PBS_FILE = f"cpython-3.13.1+{PBS_TAG}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PBS_URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_TAG}/"
RUNTIME_REQS = ["fastapi==0.165.2", "uvicorn==0.56.0", "pandas==3.1.2", "numpy==2.5.5"]
NAME = "戰術決策計算機"
PRUNE = ["tcl", "include", "libs", "Lib/tkinter", "Lib/idlelib", "Lib/turtledemo", "Lib/ensurepip"]


def download(url: str, dest: Path) -> Path:
    if not dest.exists():
        print("下載", url)
        with urllib.request.urlopen(url) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    return dest


def python_runtime(cache: Path, target: Path) -> None:
    tgz = download(PBS_URL + PBS_FILE, cache / PBS_FILE)
    sums = download(PBS_URL + "SHA256SUMS", cache / f"SHA256SUMS-{PBS_TAG}").read_text()
    expected = next(line.split()[0] for line in sums.splitlines() if line.endswith(PBS_FILE))
    actual = hashlib.sha256(tgz.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"SHA256 不符：{actual} ≠ {expected}")
    with tarfile.open(tgz) as t:
        t.extractall(target, filter="data")  # 產生 target/python/
    py = target / "python"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                    "--target", str(py / "Lib" / "site-packages"), "--platform", "win_amd64",
                    "--python-version", "3.13", "--implementation", "cp", "--abi", "cp313",
                    "--only-binary=:all:", "--no-compile", *RUNTIME_REQS], check=True)
    for rel in PRUNE:
        shutil.rmtree(py / rel, ignore_errors=True)
    sp = py / "Lib" / "site-packages"
    for p in list(sp.glob("pip")) + list(sp.glob("pip-*.dist-info")) + list(sp.glob("bin")):
        shutil.rmtree(p, ignore_errors=True)
    for p in list(py.rglob("tests")) + list(py.rglob("__pycache__")):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for p in (py / "DLLs").glob("*"):
        if p.name.startswith(("_tkinter", "tcl", "tk")):
            p.unlink()


def build() -> Path:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "export_static.py")], check=True)
    offline = ROOT / "dist" / f"{NAME}_離線版.html"
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        top = Path(tmp) / NAME
        app = top / "app"
        app.mkdir(parents=True)
        python_runtime(cache, app)
        for d in ("src", "frontend"):
            shutil.copytree(ROOT / d, app / d, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "data" / "processed", app / "data" / "processed")
        shutil.copytree(ROOT / "data" / "players", app / "data" / "players")
        shutil.copy(ROOT / "usb" / "launcher.py", app / "launcher.py")
        shutil.copy(offline, app / "offline.html")
        shutil.copy(offline, top / offline.name)
        for f in ("開啟戰術決策計算機.bat", "使用說明.txt"):
            shutil.copy(ROOT / "usb" / f, top / f)
        out = ROOT / "dist" / f"{NAME}_隨身碟版.zip"
        out.unlink(missing_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in sorted(top.rglob("*")):
                z.write(p, p.relative_to(Path(tmp)))
    return out


if __name__ == "__main__":
    p = build()
    print(f"已輸出 {p}（{p.stat().st_size / 1024 / 1024:.0f} MB）")
