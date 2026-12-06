# 戰術決策計算機

2026 野革盃台灣棒球數據黑客松｜球場戰術決策的助理教練

用中職 2023–2025 例行賽 1,020 場比賽，把「該不該短打、該不該盜壘」變成可以查詢的數字。
資料：Rebas 野球革命 Open Data（ODC-By）。

## 快速開始

```bash
python -m venv .venv
source .venv/bin/activate          # Windows：.venv\Scripts\activate
pip install -r requirements.txt

python -m uvicorn main:app --app-dir src
```

- 網站：http://127.0.0.1:8000/
- API 文件（Swagger）：http://127.0.0.1:8000/docs

壓縮檔已附 `data/processed/` 內的分析結果，可以直接啟動。若要從原始資料重建：

```bash
python scripts/download_data.py    # 下載 1,020 場原始 JSON 到 data/raw/（約 100 MB）
python scripts/build_all.py        # 匯入 → RE → 盜壘重建
python -m pytest tests -v          # 46 項測試
```

不需要後端的展示版：`python scripts/export_static.py`，會輸出 `dist/戰術決策計算機_靜態版.html`
（單一檔案，雙擊即可開啟；只少了「條件篩選」功能）。

## 部署到雲端（Render 免費方案）

repo 已附 `render.yaml` 與 `.python-version`（Python 3.13），`data/processed/` 也一起放進 Git，部署時不需要重建資料。

1. 把整個專案推到 GitHub（`data/raw/` 不放；`data/processed/` 要放）。
2. 用 GitHub 帳號登入 [Render](https://render.com) → **New → Blueprint** → 選這個 repo → **Apply**。
3. 建置完成後會拿到 `https://<服務名稱>.onrender.com`：網站在 `/`，API 文件在 `/docs`，健康檢查在 `/api/health`。

之後每次 push 到主分支，Render 都會自動重新部署。

免費方案的限制：

- 閒置 15 分鐘會休眠，下一個請求約 1 分鐘才會喚醒。上台展示前幾分鐘先開一次網址。
- 記憶體 512 MB；實測尖峰約 205 MB。
- 檔案系統是暫時性的；本服務只讀資料，不受影響。

## 網站頁面

| 頁面 | 內容 |
| --- | --- |
| 查詢局面 | 點壘包、出局燈號設定局面 → RE、各季 RE、至少得 1 分比例；正常打擊／短打／盜壘同一把尺比較；打席結果分布、後續局面、觸擊比較、白話解釋。可另外用局數、分差、賽季篩選歷史紀錄（描述性）。 |
| 得分期望值表 | 24 格 RE 熱度表，可切換三季合併或單季，點任一格直接查詢 |
| 盜壘分析 | 各出局數盜二壘、盜三壘的實際成功率（95% 區間）vs 損益兩平門檻；事件重建方法與驗證；損益兩平計算機 |
| 短打分析 | 24 格「有觸擊代碼」vs 其他打席的得分差與區間 |
| 資料與方法 | 對帳漏斗、資料流程、公式、與來源 RE 對照、假說登記表、紀錄型態 |

## API

| 方法 | 端點 | 說明 |
| --- | --- | --- |
| GET | `/api/meta` | 資料範圍、對帳漏斗、口徑 |
| GET | `/api/re-table` | 24 格 RE（含各季） |
| POST | `/api/scenario` | 情境查詢（RE、結果分布、狀態轉移、觸擊比較、白話解釋） |
| POST | `/api/tactics` | 正常打擊／短打／盜壘比較 |
| GET | `/api/breakeven` | 任意狀態轉移的損益兩平成功率 |
| GET | `/api/steals` | 盜壘事件重建與基準 |
| GET | `/api/bunts` | 24 格觸擊比較 |
| GET | `/api/quality` | 資料品質、來源 RE 對照、假說登記表 |

初審提案的 `GET /re-table`、`POST /scenario` 保留為相容端點。原本的 `GET /`（資料口徑）改為網站首頁，口徑移到 `/api/meta`。

POST 範例：

```json
{
  "inning": 8, "score_diff": -1, "outs": 0,
  "runner_on_first": true, "runner_on_second": false, "runner_on_third": false,
  "filters": {"inning_min": 7, "diff_min": -1, "diff_max": 0, "seasons": [2024, 2025]}
}
```

`filters` 可省略。局數與分差只用於描述與條件篩選，不改變 RE 主值（回應中 `context.used_in_calculation = false`）。

## 專案結構

```
src/
  common.py          路徑、壘況編碼、原子寫檔
  data_processor.py  A. 匯入原始 JSON、紀錄型態分類、品質旗標
  re_engine.py       B. 半局重建、剩餘得分、24 格 RE、來源 RE 對照
  scenario.py        C. 情境分析（結果分布、狀態轉移、觸擊比較、條件篩選）
  steals.py          C. 盜壘事件重建與損益兩平
  tactics.py         C. 三種戰術比較（歷史描述／模型估計／判讀分層）
  insights.py        網站總覽資料與假說登記表
  main.py            D. FastAPI 與網站
frontend/            網站（純 HTML/CSS/JS，無建置步驟）
scripts/             下載、重建、靜態版輸出
tests/               單元測試（合成資料）＋ API 快照測試
```

## 與初審提案的對照

重建後的數字與提案、技術報告一致：1,020 場、77,956 列、77,790 筆原始觀察、88 個不完整半局、
77,417 筆有效觀察、24 格 RE（0 出局一壘有人 0.810，n = 4,714，SE 0.019）、觸擊比較 963 vs 3,751（−0.082）、
SB 1,338／CS 603／CS_E 5／PO 85（68.8%）、來源 RE 加權比值 0.906。

### 這一版新增

1. **確認 H5 的成因**：來源 schema 將 `PA.outs`、`PA.bases` 定義為「結束打席前」，也就是最後一球之前的局面，
   已包含打席中途的盜壘、牽制、暴投結果。打席中途沒有跑壘事件時，PA 局面與前一打席結束局面 97.8% 相同；
   有時則 99% 以上不同。報告中「約 6% 壘況對不上」主要也來自這個語意。
2. **盜壘事件重建（開發目標 1–2）**：以前一打席結束局面為起點，重建 1,999 個盜壘相關事件中的 1,893 個（94.7%）；
   推論規則與可直接觀察的事件後局面一致率 99.1%（n = 1,271）。結果：盜二壘在 1 出局時成功率 63.3%
   （95% 區間 59–67%），低於 72% 門檻；2 出局時 68.8%，高於 62% 門檻；0 出局 66.1% 與 68% 門檻無明顯差異。
3. **三種戰術同一把尺比較（開發目標 3–6）**：每個策略分成歷史描述、模型估計、判讀三層，並附「之後至少得 1 分」比例。
4. **條件篩選**：可依局數、分差、賽季看描述性子集合（開發目標 4 的描述性比較），樣本不足時標示。

### 仍然不能主張

RE 不是勝率；勝率模型尚未建立。歷史描述含選擇偏誤，不是因果效果。標準誤假設觀察獨立，可能偏小。
盜壘模型未計牽制、暴投與失敗後跑者留壘等分支。

## 授權

程式：依團隊決定。資料：Rebas 野球革命 Open Data，ODC-By，使用時請標示來源。
