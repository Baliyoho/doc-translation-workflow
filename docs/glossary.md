# 名詞表 / Glossary — 這個詞在這裡是什麼意思

> 最後更新：2026-12-20（補入 R1d 典藏、追溯與交換名詞）

<!-- 檔頭開始 source: src/kit v2026-12-24.1 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
> **本檔回答**：這個詞在這個專案裡是什麼意思、英文叫什麼。放什麼、怎麼寫、誰能改，見 [文件指南的 `docs/glossary.md` 一節](doc-guide.md#docsglossarymd)。
<!-- 檔頭結束 -->

## 共用名詞

<!-- 共用名詞開始 source: src/kit v2026-12-24.1 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
- **session**（session）：AI 從開工到停下的一段工作，不論用哪個工具。
- **交接文件**（handoff note）：`HANDOFF.md`。
- **交棒**（handoff）：session 把 repo 內的成果推上 origin，在交接文件留下現況及 repo 外成果的位置與狀態後，釋出工作中標記。
- **接棒**（pickup）：新的 session 從上一棒停下的地方接著做。
- **工作中標記**（advisory lock）：origin 上 `HANDOFF.md` 的「工作中」一行；`無（已交棒）` 表示沒人在做。大家約好遵守，不強制。
- **懸置事項**（blocker）：`HANDOFF.md` 中等待使用者決定、AI 不得自行處理的事項。處理方式見 [`AGENTS.md`](../AGENTS.md) 共用規則 5。
- **預設分支**（default branch）：測試要一直是過的那條分支，通常是 `main`。
- **工作分支**（feature branch）：`HANDOFF.md` 指定下一棒要接著做的分支。
- **常態入口**（always-loaded context）：每個 session 開場都會讀的文件，包括承載共用制度與專案規則的 `AGENTS.md`，以及 `HANDOFF.md`。
- **按需讀取的參考檔**（progressive disclosure）：只有遇到特定情況才讀的檔，例如 handoff skill、操作食譜。
- **操作食譜**（runbook）：記錄特定操作的必要步驟、常見問題與確認方法的 skill。建立條件與格式見[文件指南](doc-guide.md)。
- **範本**（template）：發到各專案的制度檔，由 `bootstrap.py` 寫入與更新。
- **骨架**（scaffold）：範本裝進專案之後，專案裡的那整套檔；範本是發出去的來源，骨架是裝好的結果。文件指南說的「最小骨架」另指條件式文件可以照抄的起始內容。
- **安裝程式**（installer）、**更新程式**（updater）：`bootstrap.py` 的安裝與更新；安裝把範本寫進專案，更新把範本管的部分升級到新版，專案自己寫的內容不動。
- **開場 hook**（session start hook）：每個 session 開場自動跑的腳本：fetch 一次，印出時間、落後與領先、未提交檔數與 origin 上的工作中標記；只報事實，不下指示。
- **push 前 hook**（pre-push hook）：在工具執行推送指令前攔截高風險推送的腳本，工具外的推送不經過它。
- **共用制度**（shared rules）：範本發到各專案、在 `AGENTS.md` 標記之間逐字相同的那一段；其中編號的條文稱**共用規則**。
- **索引**（index）：從入口循連結找到任何知識的那套指引，不是一份檔；由 `ARCHITECTURE.md` 的查找索引、`AGENTS.md` 的觸發索引、文件指南的寫入索引、名詞表與連結旁的說明組成。
- **結構表**（structure table）：範本裡列出每個部署專案共用的文件與機制、放在哪、各文件規定的那張表；由程式產生到文件指南的共用區段，`ARCHITECTURE.md` 的「共用結構」段是由它產生的短表。
- **文件規定**（document spec）：結構表中界定每份文件用途、讀寫與檢查方式的十欄規格，詳見[文件指南](doc-guide.md)。
- **文件指南**（documentation guide）：部署到每個專案的 `docs/doc-guide.md`，回答新內容該寫進哪份、每份文件怎麼寫；收「內容放哪」總表（寫入索引）與各文件的文件規定。
- **產生的區段**（generated section）：部署文件裡由成對標記界定、由安裝與更新程式依範本整段寫入的內容。
- **擁有者**（owner）：決定一個檔或一段內容更新時由誰管：core 是共用制度，更新時整份換；adapter 是工具接線，更新時換；project 歸專案，安裝時給初稿，之後更新程式不動。
- **制度檢查**（system check）：每個專案都一樣的機械檢查，查結構、產生的區段、欄位、預算與祕密，不管內容對錯；部署後是 `tools/check_system.py`。
- **專案驗證**（project verification）：專案自己的檢查，查服務、測試或要人工確認的項目；部署後是 `tools/verify_state.py`，`HANDOFF.md` 的專案驗證指令預設指向它。
- **孤兒文件**（orphan document）：沒列在查找索引或共用結構段的現行文件；就算正文有連結連到它，沒列入就算。
- **前提變更**（premise change）：歷史紀錄裡的一節，記改了其他分支也依賴的前提；開場 hook 在非預設分支印出。
- **條件式文件**（conditional document）：範本規定在特定條件成立時才建立的文件；與必備文件相對。和「按需讀取的參考檔」不同：後者一定存在，只是需要時才讀。
- **使用者**（user）：使用本系統的人，負責裁定規範與待決事項。
- **agent**（agent）：執行工作的 AI；一個 session，或 session 派出的子代理，都算一個 agent。
- **子代理**（subagent）：session 內派出、代為執行部分任務的 agent。
- **可加不可搬**（additive customization）：專案可自訂的範圍：必備路徑不改名、不搬家；可以加檔、加選用目錄、填空位。偏離就是正式例外。
- **正式例外**（waiver）：經使用者宣告、寫在 `AGENTS.md`「例外」小節，專案不適用某條共用規則的部分。
- **通過／未達成／未驗證**（pass / fail / unverified）：分別表示有證據符合條件、有證據不符合、或證據不足（含未跑與跳過）。回報見 [`AGENTS.md`](../AGENTS.md) 共用規則 12。
- **只靠遵守**（honor system）：只有規則文字；違反時沒有紀錄，也沒有機器提醒。
- **留痕**（audit）：違反時事後查得到；不保證有人去看。
- **提醒**（warn）：機器在該注意的時機，或發現違反時說出來；不擋。
- **阻擋**（enforce）：用機械手段讓違反的動作做不成。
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
