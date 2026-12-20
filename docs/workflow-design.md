# 標準化文檔翻譯工作流設計（Workflow Design）

> 最後更新：2026-12-20（確認階段三正式翻譯模型）

本檔記載本專案現行定案的系統設計規格（現況）；各決策的裁定經過與被否決選項見 [docs/history.md](history.md)，專案名詞對照見 [docs/glossary.md](glossary.md)。

## 1. 輕量殼與動態疊層閱讀（Thin Viewer Shell & Dynamic Overlay）

- **渲染模式**：採 **動態疊層渲染（Dynamic Overlay Rendering）**，不預先合成第二份覆蓋後圖檔（避免 10 GB 體積翻倍與無法選字複製）。
- **主畫面雙模式**：同一套資料同時支援兩種視圖切換：
  1. **點擊切換模式（Toggle Overlay）**：預設顯示原始英文頁面，點擊或快捷鍵即時將對應區塊覆蓋為中文。
  2. **左右對照模式（Side-by-Side）**：一側顯示覆蓋中文的頁面，另一側顯示原始英文頁面。
- **首版導覽功能**：僅實作 **標籤／目錄瀏覽** 與 **中英文全文檢索**（命中結果直接跳轉至對應頁面並高亮該文字區塊）；其餘功能（如按需匯出合成圖／PDF、備用純文表格檢視）列為後續擴充。
- **運作環境**：極輕量薄後端 Web 服務（查 SQLite＋提供靜態圖檔）搭配瀏覽器前端，本機與自有 NAS Docker 容器共用同一套程式。

## 2. 資料模型與檢索設計（SQLite + FTS5 + Raw JSON）

採雙層儲存原則：**AI 每次辨識／翻譯的原始回應先不可變地落地為純文字 JSON（`raw_runs/`），再寫入單檔 SQLite（`db/archive.sqlite`）**；日後調整 schema 或分詞策略時，可由 `raw_runs/` 零 API 成本重建資料庫。

### 核心實體層級

1. **`documents`（邏輯文件，最小管理與閱讀單位）**
   - 欄位：`id`、`title`、`collection`（資料集批次）、`source_rel_path`（原路徑溯源）、`group_key`（前綴分組鍵）、`page_count`、`metadata_json`（預留擴充欄，供待定的年代／RG-BOX 檔號／校對星標等欄位使用）、`created_at`、`updated_at`。
2. **`tags` 與 `document_tags`（雙軌多對多標籤／父子樹驅動目錄樹）**
   - **雙類命名空間（`tags.kind` ＋ `tags.parent_id`）**：將標籤明確拆為兩類且各自獨立（同類別同父節點下名稱唯一，不同父資料夾底下可允許同名子資料夾）：
     1. **資料夾標籤（`folder`）＋父子關聯（`tags.parent_id`）**：入庫時自動依文件完整上層資料夾路徑建立父子鏈（`L1` → `L2` → `L3`… 層級由 `parent_id` 自動推算，含防循環檢查）；左欄「標籤瀏覽」、右欄「資料夾標籤」與「目錄樹」皆直接呈現明確的父子從屬關係。調整資料夾標籤的上層、增刪或改名／合併時，整棵目錄樹即時連動更新。
     2. **正式標籤（`curated`）**：供使用者與後續規則建立的正式主題分類體系（無父節點，`level = 0`），於瀏覽介面、CLI 與 `docs_md/` 中皆與資料夾標籤清楚分組。
   - **可調整與防覆蓋設計**：`document_tags` 記錄標籤來源（`source`：`folder`／`rule`／`manual`）、層級快取（`level`）與 `removed` 標記（人工移除後重掃不會還原），且標籤完全與 OCR／翻譯解耦（`raw_runs/` 與 `pages`／`blocks` 僅綁定 `document_id` 與原檔路徑）。日後調整標籤皆零 API 成本，調整後即時同步刷新 `docs_md/`。
3. **`pages`（文件內各頁，流水線原子處理與斷點續跑單位）**
   - 欄位：`id`、`document_id`、`page_index`、`media_rel_path`（相對於 `DATA_ROOT/media/`）、`cache_rel_path`（已轉正 WebP 閱讀圖相對路徑）、`sha256`、`width`、`height`、`rotation`（`0 / 90 / 180 / 270`）、`duplicate_flag`、`ocr_status`、`translate_status`、`model_name`、`prompt_version`、`error_message`、`updated_at`。
4. **`blocks` 與 `blocks_fts`（文字區塊與中英文對照檢索）**
   - `blocks`：`id`、`page_id`、`reading_order`、`block_type`（`heading / paragraph / table / footnote / header / stamp / margin_note`）、歸一化座標 `[ymin, xmin, ymax, xmax]`（0–1000，對應轉正後頁面座標系）、`text_en`、`text_zh`、`text_zh_edited`（人工修訂獨立欄位，避免重跑模型覆蓋人工校對）、`confidence`。
   - `blocks_fts`：SQLite FTS5 全文檢索表，以支援 2 字以上中文與英文精準檢索並反查 `document_id / page_id / block_id`。
5. **`glossary`（歷史專有名詞對照表）**
   - 存放英文原文／威妥瑪拼音／縮寫對應之標準繁體中文譯名（如 `CUSA → 美援運用委員會`、`K. T. Li → 李國鼎`、`Kung Lung Pao → 公論報`），於翻譯階段注入上下文。

## 3. 入庫切分與原檔保護（方案 3-2）

- **`source/` 嚴格唯讀**：絕不移動、改名或修改原始檔案；所有切分、排序與標籤整理僅寫入資料庫。
- **文件切分規則（方案 3-2）**：
  - 預設每個含圖檔的末層資料夾對應 1 份 `Document`，父層資料夾名稱自動轉為初始 `tags`。
  - 若同一個末層資料夾內出現 2 組以上明確的日期前綴（如 `0120-1.jpg`、`19610522-1.jpg`），自動依前綴拆成多份獨立 `Document` 並繼承父層 `tags`；同資料夾內混雜無日期前綴的檔案歸入「未分組（unprefixed）」。此分組規則設計為可開關選項，以利套用至不同資料集。
- **排序與異常標記**：統一忽略副檔名大小寫（`.jpg`／`.JPG`），採自然排序（Natural Sort）；偵測到 ` (2)` 等疑似重複檔名時於 `pages.duplicate_flag` 標記提醒，不自動刪檔。

## 4. 三階段流水線（已定案：方案 B）

基於 74 頁 `test_samples/` 五引擎 OCR 與兩方案整份文件翻譯實測，拍板採用 **方案 B**（各階段職責分離，原始回應皆不可變落地至 `raw_runs/`）：

1. **階段一：本機前處理與自動轉正（macOS Vision）**
   - 以 `src/vision_ocr.swift` 執行四方向自動轉正（74/74 頁準確、平均 0.14 秒／頁、零費用），產出已轉正的 `cache/` 輕量 WebP 閱讀圖（長邊 ~1800px，壓縮率 ~86%，`source/` 嚴格唯讀不動）。
2. **階段二：版面抓框與英文 OCR（`gemini-3.8-flash`，Batch API 5 折）**
   - 直接以轉正 WebP 送入 `gemini-3.8-flash`（`MEDIA_RESOLUTION_HIGH`、`thinkingLevel=LOW`、嚴格 JSON Schema 輸出 `box_2d` 0–1000 座標、語意 `block_type` 與英文原文，表格維持緊湊 HTML `<table>`）。
   - 入庫後處理須加入多欄閱讀順序校正（XY-cut），補齊極密集四欄印刷頁偶發的跨欄跳序；**本機 PaddleOCR-VL-1.8（`PP-DocLayoutV4` ＋ Apple MLX BF16，`src/run_paddle_vl.py`）保留作為零費用離線備援**。
3. **階段三：歷史語境繁體中文翻譯（`gemini-3.8-flash`，Batch API 5 折）**
   - 正式翻譯維持使用 `gemini-3.8-flash`。本次評估的本機 Hy-MT3 7B 與 Gemma 4 26B 均不取代階段三。詳見[模型選擇依據與快測限制](rationale.md#stage-3-translation)。
   - 採**純文字、整份邏輯文件跨頁上下文**送批（不含圖片 token），搭配 `src/glossary_seed.json`（及資料庫 `glossary` 表）注入冷戰台美史專有名詞，維持台灣繁體中文公文／史料語氣與 HTML 表格結構保真，依 `(page_id, block_id)` 精準回填每區塊 `text_zh`。
- **API 接通與實測費用基線**：使用 Google AI Studio（`google-genai` SDK，`GEMINI_API_KEY` 置於本機 `.env`，走 Paid Tier 1 ＋ Batch API 5 折）。依 74 頁實測推估全量 6,464 頁（2026-12-31 前半價促銷期）：OCR 約 USD 21.2 ＋ 純文字翻譯約 USD 17.35 ＝ **合計約 USD 38.55**（2027-01-01 起恢復原價合計約 USD 77）。

## 5. 標準資料包與儲存佈局（Archive Bundle / `DATA_ROOT`）

採 **方案 5-C（先本機標準化跑通 → 後續無痛搬遷至自有 NAS Docker 5-A，並預留雲端 R2／S3 5-B 介面）**，單人使用為主：

```text
<DATA_ROOT>/
├── media/          # 唯讀原始圖檔（資料庫一律存相對路徑）
├── cache/          # 已轉正輕量 WebP 閱讀圖（長邊 ~1800px，可隨時刪除重建）
├── raw_runs/       # 每頁 OCR／翻譯原始 JSON 底稿（唯增不改，可零成本重建 DB）
├── db/
│   └── archive.sqlite  # 唯一權威資料庫（寫入、標籤與人工修訂皆以此為準）
└── docs_md/        # 由 SQLite 自動衍生的 Agent 友善純文字層（唯讀、可隨時重建）
    ├── INDEX.md    # 全部文件總目錄（doc_id、標題、tags、頁數、原路徑、檔名）
    ├── glossary.md # 現行歷史專有名詞對照表
    ├── en/         # 每份邏輯文件 1 份純英文 OCR Markdown（D0001-<slug>.md）
    └── zh/         # 每份邏輯文件 1 份純繁中譯文 Markdown（優先採人工修訂版）
```

- **Agent 友善純文字衍生層（`docs_md/`）與查詢 CLI**：
  - 採**中英同檔名分檔（`en/` 與 `zh/`）**，免去 `bbox` 座標雜訊與雙語混排的 token 浪費，支援任意 Agent 直接 `grep`／`read_file` 或匯入 Obsidian／NotebookLM／RAG。
  - 每份 `.md` 附 YAML Frontmatter（`doc_id`、`title`、`tags`〔正式歸類標籤〕、`folder_tags`〔原資料夾標籤〕、`source_rel_path`、`page_count`），內文依校正後閱讀順序以 `## Page N (<檔名>) {#pXXXX}` 分段、HTML 表格轉為標準 Markdown Table。
  - **檔名不綁標籤**：固定以 `D0001-<slug>.md` 命名，日後無論如何重分文件標籤，既有檔案路徑皆不斷鏈，只需從 SQLite 秒速重建更新 YAML Frontmatter 與 `INDEX.md`。
  - 另於 R2／R3 提供輕量查詢 CLI，讓具終端權限的 Agent 可直查 SQLite FTS5 與 `tags` 後跳讀對應 `.md`。
- 備份策略：大體積唯讀原圖（~10 GB）走本地／NAS 磁碟備份；高價值小體積資料（`db/` ＋ `raw_runs/`，合計 ~100 MB）可定期同步雲端異地備份；`docs_md/`（~30–35 MB）亦可隨時由 `db/` 重建或直接提供 Agent 掛載。
- 媒體讀取層抽象為 `MediaStorage` 介面（預設本機／NAS 檔案系統，日後可擴充物件儲存網址前綴）。
