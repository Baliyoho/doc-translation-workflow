# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-22 14:24（+08）
- **交棒者**：`Mac` ／ `Antigravity App`（R2 全量 6,464 頁完成入庫與唯讀公網瀏覽保護）

## 任務目標

全量 365 份／6,464 頁 NARA 檔案已完成方案 B 流水線落地於 Mac mini `data/nara_full/`；後續依使用者安排推進跨機備份／同步（或遠期打包交換）、閱讀器篩選功能補強或人工校訂。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`Mac` ／ `Claude Code` ／ `㊣　12.22.14｜介面改版｜工作中｜交棒0次`，2026-12-22 14:45 (+08) 開工
- 本機能力：
  - Mac（主力執行機，本次環境）：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow 13.0.0）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `google-genai 3.12.0` 等）、Homebrew `cloudflared 2026.12.2`、`.env` 已配置 `GEMINI_API_KEY`（原可用額度 TWD 1,868.41，本次全量實支約 TWD 1,064，預計結餘約 TWD 800，`Auto-reload: Off`）。
  - Win（依前棒紀錄，本次未驗證）：Windows（`DESKTOP-M8MRS05`）、Python 3.13.15（含 Pillow），含 `source/`、`test_samples/`、`pilot_data/`，尚未同步 Mac 新產出的 `data/nara_full/`。

## 目前進度

- **第 1 期（R1、R1a、R1b、R1c、R1d）與第 2 期（R2、R3、R4）全數通過**：
- **R2 全量 6,464 頁 100% 通過（2026-12-22，Mac mini `data/nara_full/`）**：
  - 階段一（零費用）：365 份邏輯文件、6,464 / 6,464 頁 Vision 轉正 WebP（1,267.62 MB，0 錯誤）。
  - 階段二（OCR）：19 批＋`page_3746` 單頁補齊，6,464 / 6,464 頁 100% 完成，實支 **USD 17.94（約 TWD 583）**；另修復 `google-genai` `JobState.` 列舉前綴導致輪詢卡住的 Bug。
  - 術語表補強：依全量 OCR 高頻統計擴充 `src/glossary_seed.json` 至 **55 條**（+25 條冷戰台美財經與 FTZ 核心詞）。
  - 階段三（繁中翻譯）：10 批＋1 批 60 頁單頁補翻，6,385 非空白頁全數完成 ＋ 79 空白頁免 API（6,464 / 6,464 頁 0 失敗），實支 **USD 14.80（約 TWD 481）**；兩階段合計實支 **USD 32.74（約 TWD 1,064）**。
  - 階段四（入庫與衍生層）：SQLite 寫入 **69,307 區塊**（68,804 含譯文）與 FTS5 索引、NARA 自動歸類 **365 / 365** 份（RG 59: 86、RG 84: 160、RG 469: 75、RG 476: 18、RG 489: 26）、`docs_md/` 365 份全部匯出，並於閱讀器實測通過。
- **R3 公網純瀏覽安全加固通過**：`src/server.py` 與前端已新增 `--read-only`（攔截所有寫入 API、隱藏本機路徑與編輯按鈕）、HTML 登入表單＋HMAC 簽章 Session Cookie（相容 Basic Auth）與 `X-Robots-Tag: noindex, nofollow` 等安全標頭（見 `tests/test_server_security.py`）；已實測搭配 `cloudflared` Quick Tunnel 運作正常，交棒前已依指示關閉所有本機與公網伺服器。
- **R4 通過**：`tools/verify_state.py` 6 項跨平台離線驗證（含 20 個 unittest）與 `tools/check_system.py` 全部通過。

## 未完成／下一步

1. **資料備份與跨機同步（可選，待使用者確認）**：將 Mac mini 的 `data/nara_full/`（SQLite、轉正 WebP 快取、`raw_runs/`、`docs_md/`）備份至外接碟或同步至 Windows 機，或依路線圖啟動遠期打包與交換工具。
2. **後續使用與維護**：本機／區網瀏覽可啟動 `python3 -X utf8 src/server.py --data-root data/nara_full --media-root source --host 127.0.0.1 --port 8765`；若需再對外純瀏覽，改加 `--read-only` 並以環境變數 `ARCHIVE_AUTH_USER`／`ARCHIVE_AUTH_PASS` 搭配 `cloudflared tunnel --url http://127.0.0.1:8766 --no-autoupdate`。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動；公網啟動時密碼請透過環境變數 `ARCHIVE_AUTH_PASS` 傳入，勿寫入檔案或 Git。
- Tier 1 Batch 佇列上限 3M enqueued tokens，大批量翻譯時若 3 批並行偶遇 `429 RESOURCE_EXHAUSTED`，改帶 `--max-active-jobs 1` 或 `2` 即可斷點續跑。
- 條件式例行檢查（B5）：部署、發版與 hook 接線變更不適用；本機共用制度 `v2026-12-18.2` 落後上游 `v2026-12-18.3`（暫未升級）。

## repo 外成果

- Mac 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（唯讀，6,464 張原圖／10.78 GB）、`data/nara_full/`（**全量正式成果**：`db/archive.sqlite` 365 份／6,464 頁／69,307 塊＋自動備份、`cache/` 6,464 張 WebP、`raw_runs/` 全量 OCR 與翻譯 JSON 底稿與 manifest、`docs_md/` 365 份中英 Markdown）、`pilot_data/`、`test_samples/`、`.venv_paddle/`、`.env`。本機所有閱讀器與 Cloudflare Tunnel 均已關閉。
- Win（依前棒紀錄，本次未驗證）：`source/`、`test_samples/`、`pilot_data/` 與區網預覽伺服器（PID 13252，本次未檢查）。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：macOS 2026-12-22 14:24（+08）：tools/verify_state.py exit=0（通過——6 項全部通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 應為 `verify_state=PASS:6`（`Ran 20 tests | OK`，exit 0；設 `PROJECT_BASE_URL` 時為 `PASS:7`）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）。

## 懸置事項（AI 勿自行處理）

- 額外獨立篩選 metadata 欄位（年代區間、RG/BOX、星標／備註）暫緩待使用者確認；專案授權方式尚未決定；是否將 `data/nara_full/` 同步至 Windows／外接碟或啟動遠期開發項目（見 `docs/roadmap.md`）待使用者安排。
