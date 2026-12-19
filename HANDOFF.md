# HANDOFF — 工作交接狀態

- **交接時間**：2026-12-19 13:30（+08）
- **交棒者**：`Mac` ／ `Antigravity App`（R1 規格定案、74 頁樣本與 Apple Vision 實測完成，下一棒試測 PaddleOCR-VL）

## 任務目標

完成 74 頁樣本的本機版面抓框／OCR 選型（R1c 實測 PaddleOCR-VL）與 Gemini 翻譯路線實測（R1b），拍板後進入全量流水線（R2）與動態疊層輕量殼（R3）實作。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：`Mac` ／ `Antigravity App` ／ `㊣　12.19.13｜試測PaddleVL｜工作中｜交棒0次`，2026-12-19 13:34 (+08) 開工
- 本機能力：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow）、Swift 6.4.2、`gh` 已登入 `Baliyoho`；尚未配置 `.env`（尚未放入 `GEMINI_API_KEY`）。

## 目前進度

- R1 通過：五大設計面向已定案落地於 `docs/history.md` 與 `docs/workflow-design.md`。
- R1a 通過：74 頁 `test_samples/` 本機入庫（方案 3-2：15 份文件、14 標籤）、macOS Vision 轉正（74/74 準確、10.4 秒）、轉正 WebP 快取（19.7 MB）、SQLite+FTS5（876 KB）與預覽殼（`pilot_data/index.html`）跑通；使用者檢視後回饋切框較亂且有部分辨識錯誤，指示下一棒試測 PaddleOCR-VL。

## 未完成／下一步

1. R1c（優先）：確認環境與模型下載（~2–3 GB）後，在本機 M6 Mac mini 24GB 實測 PaddleOCR-VL（`PP-DocLayout` 語意版面抓框＋`llama.cpp` Metal 或 `mlx-vlm` 後端）跑 74 頁 `test_samples/`，輸出對照預覽頁比對切框與錯字改善幅度。
2. R1b：待使用者提供 `.env` 的 `GEMINI_API_KEY`（可用 Google AI Pro/Ultra 每月贈送額度）並同意小額測試費用後，實測 Gemini 歷史語境翻譯＋`glossary` 與 6,464 頁總費用估算。
3. R2、R3、R4：依序建置全量流水線、薄後端動態疊層輕量殼與 `tools/verify_state.py`。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動。
- Safari 開啟 `file://` 本機預覽頁會阻擋 `../` 上層路徑圖片，預覽 HTML 須置於 `pilot_data/index.html`（讀子目錄）或改由本機 HTTP 服務提供。
- 在 Mac 上跑 PaddleOCR-VL 務必將 VLM 後端切到 `llama-cpp-server`（Metal）或 `mlx-vlm-server`，勿用預設純 CPU PaddlePaddle 跑 VLM。
- 條件式例行檢查（B5）：尚無部署／發版流程，不適用。

## repo 外成果

- 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（6,464 頁 10 GB 原始 NARA 檔案，唯讀未動）、`test_samples/`（74 頁分層樣本＋`manifest.json`＋`README.md`）、`pilot_data/`（R1a 產出之 `db/archive.sqlite`、`cache/*.webp`、`raw_runs/vision_ocr/*.json`、`index.html`）。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：macOS 2026-12-19 13:30（+08）：tools/verify_state.py exit=1（未驗證——1 項沒驗到（verify_state），沒驗到不等於通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 尚未配置檢查項，輸出 `NOT_CONFIGURED`（exit 1，待 R4 補齊）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）。

## 懸置事項（AI 勿自行處理）

- 額外獨立篩選 metadata 欄位（年代區間、RG/BOX、校對／星標）待使用者確認（資料庫已預留 `metadata_json`）；專案授權方式尚未決定；R1c 下載模型與 R1b 呼叫 Gemini API 費用前先確認。
