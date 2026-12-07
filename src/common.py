"""共用設定與小工具：路徑、壘況編碼、原子寫檔。"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
REPORT_DIR = PROCESSED_DIR / "import_reports"
FRONTEND_DIR = ROOT / "frontend"

BASES_LABEL = {
    0: "無人在壘",
    1: "一壘有人",
    2: "二壘有人",
    3: "一、二壘有人",
    4: "三壘有人",
    5: "一、三壘有人",
    6: "二、三壘有人",
    7: "滿壘",
}

BUNT_CODES = {"BUNT", "TRY_BUNT", "FOUL_BUNT"}
STEAL_TYPES = {"SB", "CS", "CS_E", "PO"}


def as_int(value: Any, default: int | None = None) -> int | None:
    """把來源欄位轉成整數；空值或格式錯誤回傳 default，不自行猜值。"""
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def bases_code(first: bool, second: bool, third: bool) -> int:
    """b = 1·B1 + 2·B2 + 4·B3"""
    return int(bool(first)) * 1 + int(bool(second)) * 2 + int(bool(third)) * 4


def bases_tuple(code: int) -> tuple[bool, bool, bool]:
    return bool(code & 1), bool(code & 2), bool(code & 4)


def state_label(outs: int, bases: int) -> str:
    return f"{outs} 出局・{BASES_LABEL[bases]}"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def atomic_write_csv(path: Path, df) -> None:
    atomic_write_text(path, df.to_csv(index=False))
