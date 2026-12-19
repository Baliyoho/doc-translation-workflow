# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-19 17:48（+08）
- **交棒者**：`Mac` ／ `Antigravity App`（完成 R1c PaddleOCR-VL-1.8 與 R1b Gemini Batch 74 頁實測，定案方案 B、`docs_md/` 衍生層與彈性標籤規格，待進入 R2／R3 實作）

## 任務目標

依已定案之方案 B（macOS Vision 轉正 → `gemini-3.8-flash` Batch API 抓框與英文 OCR → 整份文件上下文繁中翻譯）與 `docs_md/`、彈性標籤設計，實作標準流水線（R2，暫不跑全量）、薄後端動態疊層輕量殼與查詢 CLI（R3）及專案驗證（R4）。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`Mac` ／ `Antigravity App` ／ `㊣　12.19.17｜R3輕量殼與CLI｜工作中｜交棒0次`，2026-12-19 17:59 (+08) 開工
- 本機能力：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `paddlepaddle 3.3.1`、`paddleocr 3.8.0`、`mlx-vlm 0.8.5`、`google-genai 3.12.0`）、本機快取 `PP-DocLayoutV4` 與 `mlx-community/PaddleOCR-VL-1.8-bf16`、`gh` 已登入 `Baliyoho`；`.env` 已配置 Paid Tier 1 `GEMINI_API_KEY`（帳號有免費贈送額度）。

## 目前進度

- 第 1 期（R1、R1a、R1b、R1c）全數通過：五大設計面向、方案 B 三階段模型選型、Agent 友善 `docs_md/` 衍生層與可調整標籤設計均已定案落地於 `docs/workflow-design.md` 與 `docs/history.md`。
- 74 頁樣本實測全數完成並留存底稿與並陳預覽：五引擎 OCR 對照（`pilot_data/compare.html`）與方案 B／C 中文動態疊層對照（`pilot_data/translate_compare.html`，100% 區塊覆蓋、0 簡體字、表格保真）；全量 6,464 頁依使用者指示暫不執行。

## 未完成／下一步

1. 與使用者確認先建 **R3**（可直接吃既有 74 頁雙語實測資料零費用做出薄後端動態疊層輕量殼與 Agent 查詢 CLI）或先寫 **R2** 正式流水線程式（含 Batch API、斷點續跑、XY-cut 多欄排序校正、`glossary`、`document_tags` 來源區分與防覆蓋、`docs_md/` 衍生匯出；僅寫程式，跑全量前須先獲使用者確認）。
2. R4：補齊 `tools/verify_state.py` 專案驗證項目。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動。
- `gemini-3.8-flash` 半價促銷至 **2026-12-31**（Batch 推估 6,464 頁方案 B 合計約 USD 38.55；2027-01-01 起約 USD 77）；使用者已明示先別執行全量，啟動全量前務必再次取得同意。
- 密集四欄印刷頁（如 `p73`）`gemini-3.8-flash` 偶有跨欄跳序，R2 入庫前須加 XY-cut 欄位閱讀順序校正；本機 `PaddleOCR-VL-1.8`（MLX BF16）留作離線備援。
- 條件式例行檢查（B5）：尚無部署／發版流程，不適用。

## repo 外成果

- 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（6,464 頁 10 GB 原始 NARA 檔案，唯讀未動）、`test_samples/`（74 頁分層樣本＋`manifest.json`）、`.venv_paddle/`（Python 3.12 虛擬環境）、`.env`（已填 Paid Tier 1 `GEMINI_API_KEY`）、`pilot_data/`（含 `db/archive.sqlite`、`cache/*.webp`、Vision／PaddleOCR-VL-1.8／Gemini 3 檔 OCR 與 2 檔翻譯原始 JSON 底稿、`index.html`、`compare.html`、`translate_compare.html`）。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：macOS 2026-12-19 17:48（+08）：tools/verify_state.py exit=1（未驗證——1 項沒驗到（verify_state），沒驗到不等於通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 尚未配置檢查項，輸出 `NOT_CONFIGURED`（exit 1，待 R4 補齊）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）。

## 懸置事項（AI 勿自行處理）

- 額外獨立篩選 metadata 欄位（年代區間、RG/BOX、校對／星標）待使用者確認；文件最終標籤分類調整規則待後續討論；專案授權方式尚未決定；全量 6,464 頁 API 執行時機與花費須待使用者明確同意後才啟動。
