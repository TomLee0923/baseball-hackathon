"""一次跑完資料流程：匯入 → RE → 盜壘重建 → 勝率模型驗證。用法：python scripts/build_all.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import data_processor  # noqa: E402
import re_engine  # noqa: E402
import steals  # noqa: E402
import wp_eval  # noqa: E402

if __name__ == "__main__":
    print("A. 匯入原始資料"); data_processor.main([])
    print("\nB. 計算 RE"); re_engine.main([])
    print("\nC. 重建盜壘事件"); steals.main([])
    print("\nD. 勝率模型交叉驗證"); wp_eval.main([])
    print("\n完成。啟動網站：python -m uvicorn main:app --app-dir src")
