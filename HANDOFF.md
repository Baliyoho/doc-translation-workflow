# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-21 17:01（+08）
- **交棒者**：`DESKTOP-M8MRS05` ／ `Antigravity App`（R4 專案驗證項目補齊與文件更新）

## 任務目標

依方案 B（macOS Vision 轉正 → `gemini-3.8-flash` Batch API 抓框與英文 OCR → 長文件分段上下文繁中翻譯）於 2026-12-31 半價促銷截止前在 Mac mini 執行全量 6,464 頁處理（R2 程式與 R4 專案驗證均已就緒並通過離線測試，實際送批前仍由使用者確認啟動）。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`Mac` ／ `Antigravity App` ／ `㊣　12.21.17｜R2全量實跑｜工作中｜交棒0次`，2026-12-21 17:04 (+08) 開工
- 本機能力：
  - Mac（主力執行機，依前棒紀錄，本次未驗證）：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `paddlepaddle 3.3.1`、`paddleocr 3.8.0`、`mlx-vlm 0.8.5`、`google-genai 3.12.0`）、本機快取 `PP-DocLayoutV4` 與 `mlx-community/PaddleOCR-VL-1.8-bf16`、`gh` 已登入 `Baliyoho`；`.env` 已配置 Google AI Studio `GEMINI_API_KEY`（帳單已核實：免費贈金 TWD 553.41 ＋ Prepay TWD 1,315.00 ＝ TWD 1,868.41，`Auto-reload: Off`）。
  - Win（本次交棒環境）：Windows（`DESKTOP-M8MRS05`）、Python 3.13.15（含 Pillow），已自 Mac 同步真實 `source/`、`test_samples/`、`pilot_data/`；不含 `.env`、`.venv_paddle/` 與 macOS Vision／Swift。

## 目前進度

- 第 1 期（R1、R1a、R1b、R1c）通過：方案 B 三階段模型選型、雙軌標籤（正式標籤 `curated` ＋父子樹資料夾標籤 `folder`）與 `docs_md/` 衍生層規格均已落地於 `docs/workflow-design.md` 與 `docs/history.md`。
- **R1d 通過**：永久 UUID、SQLite v1 升級與備份、來源與修訂歷程、重匯保護已實作。Windows 暫存副本連續重匯兩次，區塊 UUID、英文與譯文一致。打包與合併等只定規格，見 `docs/workflow-design.md` 第六節及路線圖。
- **R3 通過**：雙語閱讀器、FTS5、CLI、Markdown 匯出。右欄為「NARA 館藏編號」三區八格表（`全宗/收藏集` ＋ Catalog 三層 NAID 外連 ＋ HMS／原件四格），查證狀態改為可點擊展開四種說明的狀態圓點，移除欄位編號；左右欄 RG 與 Series 採代號／滿寬全稱雙行顯示；工具列視圖切換改為無文字雙圖示組。以 `documents.metadata_json["nara"]` 為權威，經 `PATCH /api/documents/{id}/nara` 單一來源同步左欄三層樹與 `docs_md/`。
- **R2 正式流水線程式完成（離線通過，待 Mac 實跑）**：已實作 `src/reading_order.py`（XY-cut 多欄排序與去重，實測 `p73` 四欄 33 塊全數校正）、`src/pipeline_prepare.py`（全量入庫＋Vision 轉正 WebP 續跑）、`src/pipeline_batch_ocr.py`（鎖定 `gemini-3.8-flash`、350 頁／180 MB／600K token 切批、2.2M 佇列節流、斷點續跑與失敗頁重試）、`src/pipeline_batch_translate.py`（長文件 20 頁／220 塊分段＋前文唯讀脈絡、`glossary` 注入、空白頁免 API）、`src/run_pipeline.py`（`status`/`prepare`/`ocr`/`translate`/`import`）與 `tests/test_r2_pipeline.py`。
- **API 額度已核實**：2026-12-21 於 AI Studio 與 Cloud Billing 確認試跑 TWD 106.59（`3.8-flash` Batch 實支 TWD 14.56）100% 由免費贈金折抵（實付 TWD 0.00）；現有可用額度合計 TWD 1,868.41，足以涵蓋 12/31 前全量 6,464 頁推估費用（約 TWD 1,272）。
- **R4 通過**：已補齊 `tools/verify_state.py` 6 項跨平台離線驗證（`unittest`、`node --check`、Python `compileall`、CLI `--help`、`glossary_seed.json` 結構與 `.gitignore` 防護），並支援設定 `PROJECT_BASE_URL` 時加驗 `/api/health`。
- **NARA 查核與互動圖**：離線雙軌互動圖放於 `docs/diagrams/nara-hierarchy.html`。2026-12-20 官網核實紀錄留存於 `docs/nara歸檔規範.md`；後續若更新對照表，查證入口為 RG 476（746）、FTZHF 23889544、RG 489 FTZBAR 7821087、RG 84 台北 CGR 1756593／GR 1756590／UCSF 4490790、RG 59 SAJM 27022894／SFOROCA 2143331／CF 2363845／RRROC 624490（2291272）。

## 未完成／下一步

1. **R2 實跑（切換至 Mac mini，正式庫放 `data/nara_full`，已於 `.gitignore` 排除）**：
   - 先執行階段一零費用入庫與 Vision 轉正：`python3 -X utf8 src/run_pipeline.py prepare --media-root source --data-root data/nara_full --workers 4`（6,464 頁全量文件，約 15–20 分鐘）。
   - 跑 `--dry-run` 確認分批計畫後，經使用者點頭先送第 1 批 OCR 試水溫（`--submit --max-batches 1`），驗收後再送完剩餘 OCR 批次。
   - 待階段二全量 OCR 完成後，自動統計未收錄高頻專有名詞／縮寫候選清單供使用者快速審訂補強 `src/glossary_seed.json`，再分批送階段三翻譯，最後執行 `run_pipeline.py import` 一鍵回填 SQLite＋NARA 歸類＋匯出 `docs_md/`。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動。
- `gemini-3.8-flash` 半價促銷至 **2026-12-31**（Batch 全量 6,464 頁推估約 TWD 1,272；2027-01-01 起翻倍至約 TWD 2,544）；Tier 1 Batch 佇列上限 3M enqueued tokens、Files API 單檔上限 2 GB，正式送批務必使用 `src/run_pipeline.py`（勿使用預設跑三模型的舊實驗腳本）。
- 額度機制：扣款優先吃免費贈金（TWD 553.41），用完才扣 Prepay（TWD 1,315.00，2027-09-22 到期）；Prepay 餘額歸零會暫停贈金；`Auto-reload: Off` 不會自動刷卡。
- **首次開庫會升級**：Mac、Win 同源舊庫只升級一份主副本，再同步完整快照；全量新庫放獨立 `data/nara_full/` 不影響 `pilot_data/`。
- 條件式例行檢查（B5）：部署、發版與 hook 接線變更不適用。Windows `verify_state.py` 6/6（帶 `PROJECT_BASE_URL=http://127.0.0.1:8765` 7/7）與 `check_system.py` 通過；macOS Vision 與實際 Gemini Batch API 本次未驗證。

## repo 外成果

- Mac 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（唯讀未動，6,464 張原圖／10.78 GB）、`test_samples/`、`.venv_paddle/`、`.env`、`pilot_data/`（含前棒 DB／備份／`raw_runs/`／`docs_md/` 與離線快測對照檔，依前棒紀錄，本次未驗證）。
- Win：`source/`、`test_samples/`、`pilot_data/db/archive.sqlite`（原庫 v0，未升級）、`pilot_data/windows-preview/`（獨立 v1 預覽庫）與 `tmp/nara-research-1220/` 留在本機。
- Win 區網測試伺服器以 `src/server.py --data-root pilot_data/windows-preview --media-root source --host 0.0.0.0 --port 8765` 運行中（PID 13252，區網 http://192.168.31.226:8765/ 與本機 http://127.0.0.1:8765/；無登入驗證，僅指向獨立預覽庫）。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：Windows 2026-12-21 17:01（+08）：tools/verify_state.py exit=0（通過——6 項全部通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 應為 `verify_state=PASS:6`（`判定：通過——6 項全部通過`，exit 0；設 `PROJECT_BASE_URL` 時為 `PASS:7`）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）。

## 懸置事項（AI 勿自行處理）

- 額外獨立篩選 metadata 欄位（年代區間、RG/BOX、星標／備註）暫緩待使用者確認；專案授權方式尚未決定；實際對全量 6,464 頁送出付費／扣抵額度之 Gemini Batch API 前，須先由使用者確認啟動批次。
