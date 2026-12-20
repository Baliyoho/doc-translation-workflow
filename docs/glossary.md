# 名詞表 / Glossary — 這個詞在這裡是什麼意思

> 最後更新：2026-12-20（補入 R1d 典藏、追溯與交換名詞）

<!-- 檔頭開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
> **本檔回答**：這個詞在這個專案裡是什麼意思、英文叫什麼。放什麼、怎麼寫、誰能改，見 [文件指南的 `docs/glossary.md` 一節](doc-guide.md#docsglossarymd)。
<!-- 檔頭結束 -->

## 共用名詞

<!-- 共用名詞開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
- **交棒**（handoff）：session 把 repo 內的成果推上 origin，在交接文件留下現況及 repo 外成果的位置與狀態後，釋出工作中標記。
- **接棒**（pickup）：新的 session 從上一棒停下的地方接著做。
- **工作中標記**（advisory lock）：origin 上 `HANDOFF.md` 的「工作中」一行；`無（已交棒）` 表示沒人在做。大家約好遵守，不強制。
- **預設分支**（default branch）：測試要一直是過的那條分支，通常是 `main`。
- **工作分支**（feature branch）：`HANDOFF.md` 指定下一棒要接著做的分支。
- **常態入口**（always-loaded context）：每個 session 開場都會讀的文件，包括承載共用制度與專案規則的 `AGENTS.md`，以及 `HANDOFF.md`。
- **按需讀取的參考檔**（progressive disclosure）：只有遇到特定情況才讀的檔，例如 handoff skill、操作食譜。
- **文件指南**（documentation guide）：部署到每個專案的 `docs/doc-guide.md`，回答新內容該寫進哪份、每份文件怎麼寫；收「內容放哪」總表（寫入索引）與各文件的文件規定。
- **制度檢查**（system check）：每個專案都一樣的機械檢查，查結構、產生的區段、欄位、預算與祕密，不管內容對錯；部署後是 `tools/check_system.py`。
- **專案驗證**（project verification）：專案自己的檢查，查服務、測試或要人工確認的項目；部署後是 `tools/verify_state.py`，`HANDOFF.md` 的專案驗證指令預設指向它。
- **通過／未達成／未驗證**（pass / fail / unverified）：分別表示有證據符合條件、有證據不符合、或證據不足（含未跑與跳過）。回報見 [`AGENTS.md`](../AGENTS.md) 共用規則 12。
<!-- 共用名詞結束 -->

## 專案名詞

- **動態疊層渲染（Dynamic Overlay Rendering）**：不修改或另存合成圖檔，而是在瀏覽器前端依資料庫座標即時於原圖上繪製中文覆蓋層的顯示方式。
- **邊界座標（Bounding Box / `bbox`）**：文字區塊在轉正後頁面中的矩形位置，採 0–1000 歸一化座標 `[ymin, xmin, ymax, xmax]` 記錄。
- **邏輯文件（Document）**：本系統閱讀、檢索與資料管理的最小單位（可對應一個單檔資料夾，或年度資料夾內依日期前綴拆出的一期報告）；其下包含多張 `pages`。
- **原始底稿（Raw Run JSON / `raw_runs/`）**：流水線呼叫 OCR 或 VLM 時原樣保存的不可變 JSON 回應檔，可在已有文件與頁面資料的庫中離線回填模型輸出。僅靠底稿無法還原永久識別碼及人工修訂。
- **標準資料包（Archive Bundle / `DATA_ROOT`）**：包含 `media/`、`cache/`、`raw_runs/`、`db/archive.sqlite` 且全採相對路徑的自包含資料目錄，可在本機與 NAS 間搬遷。使用外部原圖目錄的工作副本仍需另帶原圖。

### 典藏與引用

- **典藏（Archive）**：獨立資料庫所管理的一組文獻及其關聯，以 `archive_uid` 辨識。搬遷後仍屬同一典藏。
- **永久識別碼（Persistent Identifier / UUID）**：典藏或實體建立時取得的 UUID v4。跨庫引用使用典藏 UUID、實體類別及實體 UUID，D0001 等編號只在原庫內有效。
- **影像指紋（Image Fingerprint）**：原始影像檔案的 SHA-256 摘要。兩筆頁面資料可以有相同指紋和不同的 `page_uid`。
- **專案設定快照（Profile Snapshot）**：隨典藏保存的入庫設定，包含已指定的來源、集合、語言及文件切分選項。

### 處理與交換

- **來源與處理歷程（Provenance）**：從文字區塊回查頁面、文件、原圖及處理批次的關聯和證據。人工修訂另記於 `edit_history`。
- **處理批次（Run）**：一次處理或底稿匯入的紀錄，以 `run_uid` 辨識，透過 `page_runs` 關聯各頁。
- **結構版本（Schema Version）**：SQLite 的 `user_version` 所記錄的資料表結構版本，與資料包版本及交換格式版本各自獨立。
- **資料包清單（Manifest）**：交換規格中的 `manifest.json`，描述一次匯出的內容、版本、來源與外部相依。每次匯出有獨立的 `package_uid`。
- **交換資料（Exchange Data / JSONL）**：交換規格中每行一筆、以 UUID 表達關聯的結構化資料。完整包、閱讀包與文字包的內容範圍見[工作流設計第六節](workflow-design.md)。
