# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-20 23:05（+08）
- **交棒者**：`DESKTOP-M8MRS05` ／ `Antigravity App`（NARA 雙軌互動圖、官網核實與右欄八格著錄表）

## 任務目標

依已定案之方案 B（macOS Vision 轉正 → `gemini-3.8-flash` Batch API 抓框與英文 OCR → 整份文件上下文繁中翻譯）與三類標籤／`docs_md/` 規格，完成正式流水線（R2，寫程式與測試但跑全量前須再獲同意）及專案驗證（R4）。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`DESKTOP-M8MRS05` ／ `Antigravity App` ／ `㊣　12.21.10｜NARA介面微調｜工作中｜交棒0次`，2026-12-21 11:07 (+08) 開工
- 本機能力：
  - Mac（主力執行機，依前棒紀錄，本次未驗證）：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `paddlepaddle 3.3.1`、`paddleocr 3.8.0`、`mlx-vlm 0.8.5`、`google-genai 3.12.0`）、本機快取 `PP-DocLayoutV4` 與 `mlx-community/PaddleOCR-VL-1.8-bf16`、`gh` 已登入 `Baliyoho`；`.env` 已配置 Google AI Studio `GEMINI_API_KEY`（帳單是否折抵免費贈送額度待使用者於瀏覽器核對確認）。
  - Win（本次交棒環境）：Windows（`DESKTOP-M8MRS05`）、Python 3.13.15（含 Pillow），已自 Mac 同步真實 `source/`、`test_samples/`、`pilot_data/`；不含 `.env`、`.venv_paddle/` 與 macOS Vision／Swift。

## 目前進度

- 第 1 期（R1、R1a、R1b、R1c）通過：方案 B 三階段模型選型、雙軌標籤（正式標籤 `curated` ＋父子樹資料夾標籤 `folder`）與 `docs_md/` 衍生層規格均已落地於 `docs/workflow-design.md` 與 `docs/history.md`。
- **R1d 通過**：永久 UUID、SQLite v1 升級與備份、來源與修訂歷程、重匯保護已實作。Windows 暫存副本連續重匯兩次，區塊 UUID、英文與譯文一致。打包與合併等只定規格，見 `docs/workflow-design.md` 第六節及路線圖。
- **R3 通過**：雙語閱讀器、FTS5、CLI、Markdown 匯出。右欄已改為「NARA 著錄與調卷」三區八格表（共用全宗 RG ＋ Catalog 三層 NAID 外連 ＋ HMS／原件四格＋查證狀態），以 `documents.metadata_json["nara"]` 為權威，經 `PATCH /api/documents/{id}/nara` 單一來源同步左欄三層樹與 `docs_md/`（保護人工編修／已核實紀錄）；正式標籤仍保留於庫、API、CLI 和匯出。
- **NARA 查核與互動圖**：離線雙軌互動圖已放於 `docs/diagrams/nara-hierarchy.html` 並自 `docs/nara歸檔規範.md` 與 `ARCHITECTURE.md` 連結。2026-12-20 上官網核實：RG 469 CTSF（`1742009`，`UD 409`）已建 1,795 筆 File Units（系列頁無箱單）；RG 84 台北 GR（`1756590`，`UD 3257`／舊 `UD 3257A`）為 0 案卷附 Box 1–25 箱單（含 `Box 15 [Old Box 5]`）；現行 `UD 2312` 同指 `1596905` 與 `1597035`；RG 59 `220915323`（父 `2363845`，掛 `A1 3118A, A1 3118B`）在 Container 26、`2291272`（父 `624490`）在 Container 1，兩卷皆 0 Item；Digital Object 限掛 File Unit／Item。尚未批量回填未逐件核實之 NAID。
- 後續若要更新對照表，先查 RG 476 現名（NAID 746）、FTZHF 23889544、RG 489 FTZBAR 7821087。RG 84 台北 CGR 1756593、GR 1756590、UCSF 4490790，留意新舊箱號及 GR Box 55 歸屬未驗證。RG 59 SAJM 27022894、SFOROCA 2143331、CF 2363845、RRROC 624490（台北會議案卷 2291272）。以上數字為查證入口，逐件核實後再歸類。
- Mac 離線快測完成。使用者檢視對照後決定階段三維持 `gemini-3.8-flash` 整份文件翻譯，見 `docs/workflow-design.md`、`docs/rationale.md`、`docs/history.md`。未擴跑 74 頁。

## 未完成／下一步

1. **R2**：實作正式標準流水線程式（整合方案 3-2 入庫、macOS Vision 轉正、Gemini Batch API 斷點續跑、XY-cut 密集多欄閱讀順序校正、`glossary` 注入、入庫更新 `archive.sqlite` 並自動同步 `docs_md/`）；**僅寫程式與離線測試，跑全量 API 前須先等使用者確認帳單額度並明確同意**。
2. **R4**：補齊 `tools/verify_state.py` 專案驗證項目（納入試驗套件 `unittest` 與關鍵檢查項）。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動。
- `.env` 的 `GEMINI_API_KEY`（`AQ.A...` 格式，走 AI Studio Batch Paid Tier）是否真的從免費贈送額度扣抵**尚未驗證**（使用者表示回家再查 Cloud Billing）；在未獲確認與明確授權前，**禁止執行任何會呼叫 Gemini API 的腳本**。
- `gemini-3.8-flash` 半價促銷至 **2026-12-31**（Batch 推估全量合計約 USD 38.55；2027-01-01 起約 USD 77）；密集四欄頁（如 `p73`）R2 入庫前須加 XY-cut 欄位閱讀順序校正；本機 `PaddleOCR-VL-1.8` 留作離線備援。
- **首次開庫會升級**：Mac、Win 同源舊庫只升級一份主副本，再同步完整快照，避免獨立產生不同 UUID。Win 預覽副本另有自己的 UUID。未核對編修差異前勿用副本覆蓋主庫。Mac 前棒已做 NARA 分類。
- 條件式例行檢查（B5）：部署、發版與 hook 接線變更不適用。Windows 單元測試 12/12、`node --check src/web/app.js`、預覽 API `/api/documents/1` 回傳 `nara` 八格與 `check_system.py` 通過。瀏覽器實機點擊編輯態、Mac Vision 與實際 Gemini API 本次未驗證。

## repo 外成果

- Mac 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（原始 NARA 檔案，唯讀未動）、`test_samples/`（分層樣本＋`manifest.json`）、`.venv_paddle/`、`.env`、`pilot_data/`（含已升級父子樹雙軌標籤並載入方案 B 雙語資料之 `db/archive.sqlite` 及升級前備份 `archive.sqlite.bak-pre-r3`／`bak-pre-tag-kinds`／`bak-pre-folder-levels`／`bak-pre-tag-parent`、`cache/*.webp`、`raw_runs/`、`docs_md/` 含 `INDEX.md`、`glossary.md`、`en/`、`zh/`，以及先前預覽頁）。
- Mac 分類前備份在 `pilot_data/backup-pre-nara-20261220/`（archive.sqlite 與 docs_md/）。快測結果在 `pilot_data/` 的 `compare15.html`、`metrics15.json`、`rows15.json` 與 `raw_runs/translate_hy_mt3_7b_mlx_4bit/`、`raw_runs/translate_gemma_4_26b_a4b_it_4bit/`。四欄顯示及篩選已測，Gemma 有 5 個未配對區塊。僅供對照，未寫回譯文。腳本 `bench15.py`、`report15.py` 同在 pilot_data/，環境為 `.venv_bench/`，權重在 Mac Hugging Face 快取。無待補跑項目。
- Win：`source/`、`test_samples/`、`pilot_data/db/archive.sqlite`（原庫 v0，未升級）與 `archive.sqlite.bak-pre-nara-tags` 留在本機。上列 Mac 成果依前棒紀錄，本次未驗證。
- Win Pilot 交棒時以新版 `src/server.py` 運行於 http://127.0.0.1:8765/（PID 8652，由本對話背景常駐啟動，結束後若停止可用 `python -X utf8 src/server.py --data-root pilot_data/windows-preview --media-root source` 重啟），使用獨立 v1 庫；升級前快照在 `pilot_data/windows-preview/db/backups/`。預覽庫內既有 `metadata_json["nara"]` 推斷欄位可直接於右欄八格表顯示，未寫入新 NAID，亦未動原庫。
- Win `tmp/nara-research-1220/` 是 NARA 官方系列 JSONL 摘錄（RG 469、84、476、489），未進 Git，RG 59 用 Catalog 網頁查。換機可按 nara-verify 重新查詢，無需搬移快取。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：Windows 2026-12-20 23:05（+08）：tools/verify_state.py exit=1（未驗證——1 項沒驗到（verify_state），沒驗到不等於通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 尚未配置檢查項，輸出 `NOT_CONFIGURED`（exit 1，待 R4 補齊）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）；`python3 -X utf8 -m unittest discover -s tests -v` 應為 `OK`（exit 0）。

## 懸置事項（AI 勿自行處理）

- `.env` 的 `GEMINI_API_KEY` 實際扣款來源（免費贈送 Credits vs 另收費用）待使用者自行於 AI Studio／Cloud Billing 核對確認；額外獨立篩選 metadata 欄位（年代區間、RG/BOX、星標／備註）暫緩待使用者確認；專案授權方式尚未決定；全量 6,464 頁 API 執行時機與花費須待使用者明確同意後才啟動。
