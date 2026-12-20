# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-20 19:02（+08）
- **交棒者**：`Mac` ／ `Codex App`（離線模型快測與正式翻譯模型確認）

## 任務目標

依已定案之方案 B（macOS Vision 轉正 → `gemini-3.8-flash` Batch API 抓框與英文 OCR → 整份文件上下文繁中翻譯）與雙軌標籤／`docs_md/` 規格，完成正式流水線（R2，寫程式與測試但跑全量前須再獲同意）及專案驗證（R4）。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`DESKTOP-M8MRS05` ／ `Codex CLI` ／ `㊣　12.20.19｜R1d資料可攜性｜工作中｜交棒0次`，2026-12-20 19:13 (+08) 開工
- 本機能力：
  - Mac（主力執行機）：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `paddlepaddle 3.3.1`、`paddleocr 3.8.0`、`mlx-vlm 0.8.5`、`google-genai 3.12.0`）、本機快取 `PP-DocLayoutV4` 與 `mlx-community/PaddleOCR-VL-1.8-bf16`、`gh` 已登入 `Baliyoho`；`.env` 已配置 Google AI Studio `GEMINI_API_KEY`（帳單是否折抵免費贈送額度待使用者於瀏覽器核對確認）。
  - Win（上次同步環境）：Windows（`DESKTOP-M8MRS05`）、Python 3.13.15（含 Pillow），已自 Mac 同步真實 `source/`、`test_samples/`、`pilot_data/`；不含 `.env`、`.venv_paddle/` 與 macOS Vision／Swift。

## 目前進度

- 第 1 期（R1、R1a、R1b、R1c）通過：方案 B 三階段模型選型、雙軌標籤（正式標籤 `curated` ＋父子樹資料夾標籤 `folder`）與 `docs_md/` 衍生層規格均已落地於 `docs/workflow-design.md` 與 `docs/history.md`。
- **R1d 通過**：見 `docs/workflow-design.md` 第六節。Windows 真實庫僅以暫存副本升級並重匯兩次，原庫未升級。Mac／Win 舊庫請只升級一份主副本後同步，避免各自產生不同 UUID。首次開啟自動備份於 `db/backups/`。後續打包與合併等見路線圖。
- **R3 通過（含 NARA 分類樹與可調左欄）**：薄後端（`src/server.py`、`src/storage.py`）、NARA 層級分類器（`src/nara_classify.py`：`tags.kind='nara'` 之 `RG → Series → Box` 父子樹與 `metadata_json["nara"]`，推斷不出者留空）、瀏覽器動態疊層輕量殼（`src/web/`：左欄「NARA分類」可收合三層樹＋「目錄樹」保留原資料夾父子樹＋左欄寬度與分類區高度雙向拖曳調整並記住設定、單頁點擊切換／左右並排對照、中文層疊／原圖固定寬度切換、像素框自適應字級與 `A−/A+`、FTS5 中英文檢索、右欄檔案位置＋NARA分類與資料夾標籤）、`docs_md/` 匯出（`src/export_md.py`）、底稿零費用載入（`src/import_raw_runs.py`）、Agent 查詢 CLI（`src/archive_cli.py`）與端對端單元測試（`tests/test_r3_viewer_cli.py`、`tests/test_nara_classify.py`）均已實作並驗證通過；隨時可用 `python3 -X utf8 src/server.py --data-root pilot_data` 啟動本機閱讀器（預設 `http://127.0.0.1:8765/`）。
- **NARA 歸檔參考文件完成**：`docs/nara歸檔規範.md`（著錄層級、NAID／RG／HMS Entry／Box／原機關檔號／微捲編號、GIL No. 17 引用格式、36 CFR Part 1236 數位化命名規範與 `metadata_json` 建議）已落地並同步至 `ARCHITECTURE.md` 與 `docs/doc-guide.md`。
- Mac 離線快測完成。使用者檢視對照後決定階段三維持 `gemini-3.8-flash` 整份文件翻譯，見 `docs/workflow-design.md`、`docs/rationale.md`、`docs/history.md`。未擴跑 74 頁。

## 未完成／下一步

1. **R2**：實作正式標準流水線程式（整合方案 3-2 入庫、macOS Vision 轉正、Gemini Batch API 斷點續跑、XY-cut 密集多欄閱讀順序校正、`glossary` 注入、入庫更新 `archive.sqlite` 並自動同步 `docs_md/`）；**僅寫程式與離線測試，跑全量 API 前須先等使用者確認帳單額度並明確同意**。
2. **R4**：補齊 `tools/verify_state.py` 專案驗證項目（納入試驗套件 `unittest` 與關鍵檢查項）。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動。
- `.env` 的 `GEMINI_API_KEY`（`AQ.A...` 格式，走 AI Studio Batch Paid Tier）是否真的從免費贈送額度扣抵**尚未驗證**（使用者表示回家再查 Cloud Billing）；在未獲確認與明確授權前，**禁止執行任何會呼叫 Gemini API 的腳本**。
- `gemini-3.8-flash` 半價促銷至 **2026-12-31**（Batch 推估全量合計約 USD 38.55；2027-01-01 起約 USD 77）；密集四欄頁（如 `p73`）R2 入庫前須加 XY-cut 欄位閱讀順序校正；本機 `PaddleOCR-VL-1.8` 留作離線備援。
- Mac 已備份並執行 NARA 分類，15 份文件均已分類，與備份逐列比對 1,101 個 blocks 無差異。無需重跑分類。
- 條件式例行檢查（B5）：部署、發版與 hook 接線變更不適用。備份及 SQLite 完整性檢查通過，`python3 -X utf8 -m unittest discover -s tests -v` 通過（含 R1d）。

## repo 外成果

- Mac 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（原始 NARA 檔案，唯讀未動）、`test_samples/`（分層樣本＋`manifest.json`）、`.venv_paddle/`、`.env`、`pilot_data/`（含已升級父子樹雙軌標籤並載入方案 B 雙語資料之 `db/archive.sqlite` 及升級前備份 `archive.sqlite.bak-pre-r3`／`bak-pre-tag-kinds`／`bak-pre-folder-levels`／`bak-pre-tag-parent`、`cache/*.webp`、`raw_runs/`、`docs_md/` 含 `INDEX.md`、`glossary.md`、`en/`、`zh/`，以及先前預覽頁）。
- Mac 分類前備份在 `pilot_data/backup-pre-nara-20261220/`（archive.sqlite 與 docs_md/）。快測結果在 `pilot_data/` 的 `compare15.html`、`metrics15.json`、`rows15.json` 與 `raw_runs/translate_hy_mt3_7b_mlx_4bit/`、`raw_runs/translate_gemma_4_26b_a4b_it_4bit/`。四欄顯示及篩選已測，Gemma 有 5 個未配對區塊。僅供對照，未寫回譯文。腳本 `bench15.py`、`report15.py` 同在 pilot_data/，環境為 `.venv_bench/`，權重在 Mac Hugging Face 快取。無待補跑項目。
- Win 上次交接記錄有原始資料、樣本、已分類的試驗庫與 `archive.sqlite.bak-pre-nara-tags`。本次 Mac 快測成果未同步至 Win。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：macOS 2026-12-20 19:02（+08）：tools/verify_state.py exit=1（未驗證——1 項沒驗到（verify_state），沒驗到不等於通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 尚未配置檢查項，輸出 `NOT_CONFIGURED`（exit 1，待 R4 補齊）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）；`python3 -X utf8 -m unittest discover -s tests -v` 應為 `OK`（exit 0）。

## 懸置事項（AI 勿自行處理）

- `.env` 的 `GEMINI_API_KEY` 實際扣款來源（免費贈送 Credits vs 另收費用）待使用者自行於 AI Studio／Cloud Billing 核對確認；額外獨立篩選 metadata 欄位（年代區間、RG/BOX、星標／備註）暫緩待使用者確認；專案授權方式尚未決定；全量 6,464 頁 API 執行時機與花費須待使用者明確同意後才啟動。
