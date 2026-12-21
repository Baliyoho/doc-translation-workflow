# 文檔翻譯工作流

將英文歷史檔案經由 OCR、中文翻譯並透過圖形介面閱讀，同時建立標準化的流水線設計、成品格式與儲存方式。

> 最後更新：2026-12-21（補齊 R4 專案驗證說明）

## 為什麼做

處理大量英文歷史檔案時，需要一套可重複、標準化的工作流程：先進行 OCR 辨識，再翻譯為中文，最後提供圖形介面方便閱讀與查閱；同時釐清並定案整條流水線的設計、成品格式與儲存方式。

## 既有資料庫首次升級

**同一個舊庫有多台電腦的副本時，只在一份主副本首次升級，再同步升級後的資料庫。** 分別升級會產生不同的永久 UUID。先停用其他寫入程式，確認原始影像與底稿已備份。下列閱讀器、CLI 及入庫工具透過 `db.connect` 首次開啟舊庫時，會自動備份到資料庫旁的 `backups/`，再升至 v1。重掃與底稿重匯也會為既有文件庫建立快照，位置印在標準錯誤輸出。

還原時先停用服務，保留現況。把所選快照複製到**新資料根目錄**的 `db/archive.sqlite`，勿混入舊 WAL 或 SHM。用 SQLite 執行 `PRAGMA integrity_check` 及 `PRAGMA foreign_key_check`，確認分別為 ok 與零列。還原舊版結構請配合同版本程式。搬遷時另帶 `cache/`、`raw_runs/` 和原圖，確認外接媒體根目錄。Windows 的 `pilot_data/` 本身不含原圖。

## 快速開始

### 1. 啟動薄後端動態疊層閱讀器（零外部相依）

直接以系統 Python 3.12+ 啟動（預設讀取本機 `pilot_data/` 資料包，改用 `--data-root` 可指向任意標準資料包）：

```bash
python3 -X utf8 src/server.py --data-root pilot_data --host 127.0.0.1 --port 8765
```

啟動後於瀏覽器開啟 `http://127.0.0.1:8765/`：
- **點擊切換模式（預設）**：點擊頁面空白處或按 `Space` 即時切換「中文動態疊層 ↔ 原始英文頁面」。
- **左右對照模式**：按 `V` 或點擊「視圖」按鈕切換左右並排對照（雙側區塊懸停／點擊聯動高亮）。
- **檢索與彈性標籤**：左側支援 SQLite FTS5 中英文全文檢索與標籤／目錄樹導覽；右側顯示目前文件資料夾、圖檔與中英文文字檔位置，並支援文件標籤增刪改併且即時同步 `docs_md/`。

### 2. Agent 與終端機查詢 CLI

```bash
python3 -X utf8 src/archive_cli.py stats
python3 -X utf8 src/archive_cli.py tags
python3 -X utf8 src/archive_cli.py search 尹仲容 --json
python3 -X utf8 src/archive_cli.py show D0001 --page 1 --lang both
python3 -X utf8 src/archive_cli.py tag add D0001 "重點史料"
python3 -X utf8 src/archive_cli.py export-md
```

### 3. 離線回填 OCR 與機譯，更新 `docs_md/`

需有對應的 `db/archive.sqlite` 和已入庫的文件、頁面。原始底稿無法單獨還原 UUID、人工修訂或手動標籤。

```bash
python3 -X utf8 src/import_raw_runs.py --data-root pilot_data
```

### 4. 建立獨立典藏與取得引用識別碼

可在資料根目錄建立選用的 `profile.json`。以下指令以 repo 外的資料夾為例。

```json
{"collection":"NARA","source":"NARA","source_language":"en","target_language":"zh-Hant","prefix_split":true}
```

```bash
python3 -X utf8 src/ingest.py --media-root ../archive/media --db ../archive/db/archive.sqlite --profile ../archive/profile.json
python3 -X utf8 src/archive_cli.py --data-root ../archive show D0001 --json
```

設定快照隨庫保存，重掃可省略 `--profile`。有專案術語時匯入指定 `--glossary-seed`，只補缺項。跨庫引用請保存 JSON 中的典藏與實體 UUID。重匯若發現底稿與既有區塊不符，先核對來源及切分差異。Vision 試跑須用新資料根目錄。打包、合併與完整交換工具尚待開發，見[規格](docs/workflow-design.md)。

## 開發與驗證

執行一鍵專案驗證（含 R1d／R2 離線／R3／NARA 自動化測試、前端 JS 語法檢查、Python 語法編譯、CLI 進入點、`glossary_seed.json` 結構與 `.gitignore` 防護；不依賴本機資料包、不呼叫付費 API）：

```bash
python3 -X utf8 tools/verify_state.py
```

若本機已啟動閱讀器伺服器，可加上 `PROJECT_BASE_URL=http://127.0.0.1:8765` 一併驗證 `/api/health`。也可單獨執行單元測試：

```bash
python3 -X utf8 -m unittest discover -s tests -v
```

## 協作方式

<!-- 協作方式開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改這一段回範本改再同步 -->
協作工具包含 Claude Code、Codex CLI、Antigravity CLI 與桌面 App（不含 IDE）。
這個專案由不同的 AI session、模型與機器輪流做。開工時跟 AI 說「接棒」，收工時說「交棒」；
要先讓舊 session 交棒，新 session 才讀得到最新狀態。

常用的說法：

| 跟 AI 說 | 在哪說 | 它會做什麼 |
|---|---|---|
| 建制（或「幫我把交接機制建起來」） | 還沒裝制度的資料夾，要先裝好全域 handoff skill | 跑 `bootstrap.py` 把骨架裝進去，再完成首次建制（模式 0） |
| 接棒 | 已裝制度的專案 | 同步 origin、把「工作中」改成自己、跑驗證，回報現況與下一步 |
| 交棒 | 同上 | 把成果推上 origin、改寫 `HANDOFF.md`、把「工作中」改回「無（已交棒）」 |
| 自檢 | 同上 | 檢查結構與文件，報告寫進 `docs/check/`，只報告不修 |
| 覆核 | 同上 | 由另一位 AI 覆核最新一份自檢報告，只填報告裡預留的位置 |

| 想知道什麼 | 看哪份 |
|---|---|
| 現在做到哪、下一步、這條分支有沒有人在做 | [HANDOFF.md](HANDOFF.md) |
| 在這裡工作要守的規矩 | [AGENTS.md](AGENTS.md) |
| 專案由什麼組成、東西放哪、哪一份是權威版 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 往哪走、每個項目做到哪 | [docs/roadmap.md](docs/roadmap.md) |

兩支共用工具：

```bash
python -X utf8 tools/check_system.py
python -X utf8 tools/verify_state.py
```

`check_system.py` 是制度檢查：死連結、日期標頭、殘留佔位符與交接快照的格式，`--docs-only`
只查文件，提交前加 `--staged`。`verify_state.py` 是這個專案自己的檢查項。兩支最後一行都是
判定：結束碼 0 全部通過、1 有未驗證（跳過、沒問到或還沒填檢查項）、2 有未達成。macOS／Linux 常常只有 `python3`，`python` 不存在就改用 `python3`；
兩支都**需要 Python 3.12 以上**，跟安裝程式同一個下限。
<!-- 協作方式結束 -->

## 授權

尚未決定。
