"""步驟 A：讀取 Rebas 原始比賽 JSON，展開成逐打席資料表與跑者事件表。

輸出
- data/processed/plate_appearances_all.csv   一列一筆打席紀錄（含特殊紀錄與品質旗標）
- data/processed/runner_events.csv           一列一筆非打者跑者紀錄（ADVANCE / SB / CS / CS_E / PO）
- data/processed/games.csv                   一列一場比賽
- data/processed/import_reports/summary.json 匯入摘要
- data/processed/import_reports/review_rows.csv 需要人工確認的列

原則：原始欄位保留原值；缺值只加旗標，不補造數值；讀檔失敗或 game_id 重複時阻止正式匯出。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BUNT_CODES,
    PROCESSED_DIR,
    RAW_DIR,
    REPORT_DIR,
    as_int,
    atomic_write_csv,
    atomic_write_json,
)

REQUIRED_PA_FIELDS = ["inning", "outs", "bases", "awayScores", "homeScores", "events"]


class ImportError_(Exception):
    pass


def find_game_files(raw_dir: Path) -> list[Path]:
    """遞迴找出單場比賽檔；排除整季合併檔（*-OpenData.json）。"""
    files = [p for p in raw_dir.rglob("*.json") if not p.name.endswith("OpenData.json")]
    return sorted(files)


def load_game_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ImportError_(f"{path.name}: 最外層不是物件")
    return data


def make_game_id(game: dict) -> str:
    season_id = game.get("seasonId")
    seq = game.get("seq")
    if not season_id or seq is None:
        raise ImportError_("缺少 seasonId 或 seq，無法建立 game_id")
    return f"{season_id}-{int(seq)}"


def season_year(season_id: str) -> int:
    # CPBL-2024-xa -> 2024
    return int(season_id.split("-")[1])


def classify_record(pa: dict) -> str:
    """把每列紀錄分為 plate_appearance 或四種特殊紀錄。"""
    events = pa.get("events") or []
    result = pa.get("result") or ""
    if not events:
        return "tiebreak_runner_placeholder"
    if result:
        return "plate_appearance"
    if all(e.get("type") == "SUB" for e in events):
        return "substitution_only"
    outs_in_pa = sum(
        1 for e in events for r in (e.get("runners") or []) if r.get("isOut")
    )
    start_outs = as_int(pa.get("outs"), 0) or 0
    if start_outs + outs_in_pa >= 3:
        return "baserunning_inning_end"
    return "game_ended_mid_pa"


def quality_flags(pa: dict) -> list[str]:
    flags = []
    for f in REQUIRED_PA_FIELDS:
        if f not in pa or pa[f] is None:
            flags.append(f"missing_{f}")
    outs = as_int(pa.get("outs"))
    bases = as_int(pa.get("bases"))
    inning = as_int(pa.get("inning"))
    if outs is not None and not 0 <= outs <= 2:
        flags.append("outs_out_of_range")
    if bases is not None and not 0 <= bases <= 7:
        flags.append("bases_out_of_range")
    if inning is not None and not 1 <= inning <= 20:
        flags.append("inning_out_of_range")
    if not pa.get("result"):
        flags.append("empty_result")
    return flags


def extract_rows(game: dict, game_id: str, source_file: str):
    year = season_year(game["seasonId"])
    pa_rows, runner_rows = [], []
    for side, key in (("away", "awayPAList"), ("home", "homePAList")):
        for idx, pa in enumerate(game.get(key) or []):
            events = pa.get("events") or []
            pitch_codes = pa.get("pitchCodes") or []
            runner_types = Counter(
                r.get("type") for e in events for r in (e.get("runners") or [])
            )
            non_sub_idx = [i for i, e in enumerate(events) if e.get("type") != "SUB"]
            non_sub = [events[i] for i in non_sub_idx]
            final_idx = non_sub_idx[-1] if non_sub_idx else -1
            mid_runners = [
                r for i, e in enumerate(events) if i < final_idx
                for r in (e.get("runners") or []) if r.get("type") != "PA"
            ]
            pa_rows.append(
                {
                    "game_id": game_id,
                    "season": year,
                    "season_id": game["seasonId"],
                    "seq": game["seq"],
                    "date": game.get("date"),
                    "stadium": game.get("stadium"),
                    "away_team": game.get("awayTeam"),
                    "home_team": game.get("homeTeam"),
                    "team_side": side,
                    "batting_team": game.get("awayTeam") if side == "away" else game.get("homeTeam"),
                    "pa_index": idx,
                    "inning": as_int(pa.get("inning")),
                    "outs": as_int(pa.get("outs")),
                    "bases": as_int(pa.get("bases")),
                    "away_score": as_int(pa.get("awayScores")),
                    "home_score": as_int(pa.get("homeScores")),
                    "end_outs": as_int(pa.get("endOuts")),
                    "end_bases": as_int(pa.get("endBases")),
                    "end_away_score": as_int(pa.get("endAwayScores")),
                    "end_home_score": as_int(pa.get("endHomeScores")),
                    "batter": pa.get("batterName"),
                    "batter_hand": pa.get("batterHand"),
                    "pitcher": pa.get("pitcherName"),
                    "pitcher_hand": pa.get("pitcherHand"),
                    "catcher": pa.get("catcherName"),
                    "pa_order": as_int(pa.get("paOrder")),
                    "is_ph": bool(pa.get("isPH")),
                    "result": pa.get("result") or "",
                    "rbi": as_int(pa.get("RBI")),
                    "pitch_codes": json.dumps(pitch_codes, ensure_ascii=False),
                    "has_bunt_code": any(c in BUNT_CODES for c in pitch_codes),
                    "n_events": len(events),
                    "n_non_sub_events": len(non_sub),
                    "n_sb": runner_types.get("SB", 0),
                    "n_cs": runner_types.get("CS", 0),
                    "n_cs_e": runner_types.get("CS_E", 0),
                    "n_po": runner_types.get("PO", 0),
                    "mid_pa_runner_events": len(mid_runners),
                    "mid_pa_runs": sum(1 for r in mid_runners if r.get("scored")),
                    "mid_pa_outs": sum(1 for r in mid_runners if r.get("isOut")),
                    "src_RE": pa.get("RE"),
                    "src_RE24": pa.get("RE24"),
                    "src_WPA": pa.get("WPA"),
                    "src_homeWE": pa.get("homeWE"),
                    "record_type": classify_record(pa),
                    "quality_flags": "|".join(quality_flags(pa)),
                    "source_file": source_file,
                }
            )
            for e_idx, ev in enumerate(events):
                for r_idx, r in enumerate(ev.get("runners") or []):
                    if r.get("type") == "PA":
                        continue
                    runner_rows.append(
                        {
                            "game_id": game_id,
                            "season": year,
                            "team_side": side,
                            "pa_index": idx,
                            "event_index": e_idx,
                            "runner_index": r_idx,
                            "event_type": ev.get("type"),
                            "is_final_event": e_idx == final_idx,
                            "pitch_code": ev.get("pitchCode"),
                            "runner_type": r.get("type"),
                            "runner_name": r.get("runnerName"),
                            "is_out": bool(r.get("isOut")),
                            "scored": bool(r.get("scored")),
                        }
                    )
    return pa_rows, runner_rows


def run_import(raw_dir: Path = RAW_DIR, out_dir: Path = PROCESSED_DIR, allow_errors: bool = False) -> dict:
    files = find_game_files(raw_dir)
    if not files:
        raise SystemExit(f"在 {raw_dir} 找不到比賽 JSON。請先執行 scripts/download_data.py 或手動放入資料。")

    all_pa, all_runner, games, errors, per_file = [], [], [], [], []
    seen_ids: dict[str, str] = {}
    duplicates = []
    for path in files:
        rel = str(path.relative_to(raw_dir))
        try:
            game = load_game_json(path)
            game_id = make_game_id(game)
        except Exception as exc:  # noqa: BLE001
            errors.append({"file": rel, "error": str(exc)})
            continue
        if game_id in seen_ids:
            duplicates.append({"game_id": game_id, "files": [seen_ids[game_id], rel]})
            continue
        seen_ids[game_id] = rel
        pa_rows, runner_rows = extract_rows(game, game_id, rel)
        all_pa.extend(pa_rows)
        all_runner.extend(runner_rows)
        away_total = sum(as_int(x, 0) or 0 for x in game.get("awayScores") or [])
        home_total = sum(as_int(x, 0) or 0 for x in game.get("homeScores") or [])
        games.append(
            {
                "game_id": game_id,
                "season": season_year(game["seasonId"]),
                "seq": game["seq"],
                "date": game.get("date"),
                "stadium": game.get("stadium"),
                "away_team": game.get("awayTeam"),
                "home_team": game.get("homeTeam"),
                "away_runs": away_total,
                "home_runs": home_total,
                "innings": max(len(game.get("awayScores") or []), len(game.get("homeScores") or [])),
                "n_rows": len(pa_rows),
            }
        )
        per_file.append({"file": rel, "game_id": game_id, "rows": len(pa_rows)})

    if (errors or duplicates) and not allow_errors:
        atomic_write_json(REPORT_DIR / "errors.json", {"errors": errors, "duplicates": duplicates})
        raise SystemExit(
            f"匯入失敗：{len(errors)} 個檔案讀取錯誤、{len(duplicates)} 個重複 game_id。"
            "已阻止正式匯出，詳見 import_reports/errors.json（加 --allow-errors 可強制）"
        )

    pa_df = pd.DataFrame(all_pa).sort_values(["game_id", "team_side", "pa_index"], kind="stable")
    runner_df = pd.DataFrame(all_runner)
    games_df = pd.DataFrame(games).sort_values(["season", "seq"])

    record_counts = pa_df["record_type"].value_counts().to_dict()
    flag_counts = Counter(f for fl in pa_df["quality_flags"] for f in fl.split("|") if f)
    result_counts = pa_df["result"].replace("", "(空)").value_counts().to_dict()
    runner_counts = (
        runner_df.groupby(["runner_type", "season"]).size().unstack(fill_value=0).to_dict(orient="index")
        if len(runner_df)
        else {}
    )
    outcome = {
        "home_win": int((games_df.home_runs > games_df.away_runs).sum()),
        "away_win": int((games_df.away_runs > games_df.home_runs).sum()),
        "tie": int((games_df.home_runs == games_df.away_runs).sum()),
    }
    summary = {
        "n_files": len(files),
        "n_games": len(games_df),
        "games_by_season": games_df["season"].value_counts().sort_index().to_dict(),
        "n_rows": len(pa_df),
        "record_type_counts": record_counts,
        "quality_flag_counts": dict(flag_counts),
        "result_counts": result_counts,
        "runner_type_counts_by_season": runner_counts,
        "game_outcomes": outcome,
        "errors": errors,
        "duplicates": duplicates,
    }

    review = pa_df[pa_df["record_type"].isin(["game_ended_mid_pa"]) | pa_df["result"].eq("H")]

    out_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_csv(out_dir / "plate_appearances_all.csv", pa_df)
    atomic_write_csv(out_dir / "runner_events.csv", runner_df)
    atomic_write_csv(out_dir / "games.csv", games_df)
    atomic_write_json(REPORT_DIR / "summary.json", summary)
    atomic_write_csv(REPORT_DIR / "review_rows.csv", review)
    atomic_write_csv(REPORT_DIR / "per_file.csv", pd.DataFrame(per_file))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="匯入 Rebas 原始比賽 JSON")
    ap.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    ap.add_argument("--out-dir", type=Path, default=PROCESSED_DIR)
    ap.add_argument("--allow-errors", action="store_true")
    args = ap.parse_args(argv)
    s = run_import(args.raw_dir, args.out_dir, args.allow_errors)
    print(f"比賽 {s['n_games']} 場，總列數 {s['n_rows']:,}")
    for k, v in s["record_type_counts"].items():
        print(f"  {k:30s} {v:>7,}")


if __name__ == "__main__":
    main()
