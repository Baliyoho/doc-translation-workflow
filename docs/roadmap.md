# 路線圖 / Roadmap — 文檔翻譯工作流 往哪走

> 最後更新：2026-12-22（R2 全量 6,464 頁完成與第 2 期通過）

<!-- 檔頭開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
> **本檔回答**：這個專案往哪走、每個項目做到哪。放什麼、怎麼寫、誰能改，見 [文件指南的 `docs/roadmap.md` 一節](doc-guide.md#docsroadmapmd)。
> **狀態**只用三種：通過、未達成、未驗證；沒跑或跳過的算未驗證。**優先**：P1 最先做，數字越大越後面。**誰能動**：🧑 使用者手動 ｜ 🤝 等使用者點頭後 AI 做 ｜ 🤖 AI 可做。
<!-- 檔頭結束 -->

## 目標與分期

建立一套處理大量英文歷史檔案的標準化工作流程：先討論定案流水線設計、成品格式與儲存方式，再實作 OCR → 中文翻譯 → 圖形介面閱讀工具。

| 期 | 要達成什麼 | 什麼條件算做完 | 狀態 |
|---|---|---|---|
| 1 | 定案標準化處理流程（流水線設計、成品格式、儲存方式） | 設計決策文件完成並經使用者確認，`.gitignore` 補齊資料目錄規則 | 通過（2026-12-19） |
| 2 | 完成 OCR → 中文翻譯流水線與圖形閱讀介面 | 能對樣本英文歷史檔案跑完 OCR、翻譯並於圖形介面開啟閱讀，且通過專案驗證 | 通過（2026-12-22） |

## 項目

| ID | 項目 | 狀態 | 相依 | 優先 | 誰能動 |
|---|---|---|---|---|---|
| R1 | 討論並定案標準化流程設計（流水線架構、成品格式、儲存方式與 `.gitignore` 補齊） | 通過（2026-12-19，見 [workflow-design.md](workflow-design.md) 與 [history.md](history.md)） | — | P1 | 🤝 |
| R1a | 在 74 頁 `test_samples/` 執行零費用本機實測（方案 3-2 入庫、SQLite 建庫、macOS Vision 自動轉正與抓框預覽） | 通過（2026-12-19，74 頁 10.4 秒，旋轉 74/74 準確，見 `src/run_pilot_local.py`） | R1 | P1 | 🤖 |
| R1c | 在 M6 Mac mini 24GB 實測 PaddleOCR-VL（`PP-DocLayout`＋Metal VLM）跑 74 頁 `test_samples/`，比較切框粒度與辨識精準度 | 通過（2026-12-19，PaddleOCR-VL-1.8＋MLX BF16 74/74 頁 5m24s，顯著優於 Vision 但難字與表格遜於 Gemini，改留離線備援，見 `src/run_paddle_vl.py`） | R1a | P1 | 🤝 |
| R1b | 在 `test_samples/` 執行 Gemini VLM 路線（4-B vs 4-C）與模型等級實測，估算 6,464 頁總費用並拍板全量模型 | 通過（2026-12-19，74 頁 Batch 實測 3 檔 OCR 與 2 檔整份文件翻譯，拍板方案 B：`3.8-flash` OCR＋翻譯，推估全量約 USD 38.55，見 `src/run_gemini_batch_ocr.py`、`src/run_gemini_batch_translate.py`） | R1c | P1 | 🤝 |
| R1d | [資料可攜性](workflow-design.md) 基礎、來源追溯、版本升級與重匯保護，定案第二層交換及合併規格 | 通過（2026-12-20，見 `tests/test_portability.py`） | R1b、R3 | P1 | 🤝 |
| R2 | 實作英文歷史檔案 OCR 與中文翻譯流水線（含 Batch API、斷點續跑、XY-cut 排序校正、`glossary`、可調整標籤來源欄位與 `docs_md/` 衍生匯出）並完成全量 6,464 頁處理 | 通過（2026-12-22，Mac mini 全量 365 份／6,464 頁 100% 完成並入庫 `data/nara_full/`、NARA 歸類 365/365、匯出 `docs_md/`，實支 USD 32.74／約 TWD 1,064） | R1d | P2 | 🤝 |
| R3 | 實作薄後端、瀏覽器動態疊層輕量殼（點擊切換／並排對照、標籤瀏覽與編輯、中英文全文檢索）及 Agent 查詢 CLI | 通過（2026-12-19，見 `src/server.py`、`src/web/`、`src/archive_cli.py`、`src/export_md.py`、`src/import_raw_runs.py` 與 `tests/test_r3_viewer_cli.py`） | R1a | P2 | 🤖 |
| R4 | 補齊 `tools/verify_state.py` 專案驗證項目 | 通過（2026-12-21，見 `tools/verify_state.py`：含 `unittest`、`node --check`、Python 語法編譯、CLI `--help`、`glossary_seed.json`、`.gitignore` 防護與選用 `PROJECT_BASE_URL` 健康檢查） | R2 | P2 | 🤖 |

## 遠期開發（第三層）

依實際研究計畫需求排程，不阻擋 R2 或 R4。第二層規格見 [工作流設計第六節](workflow-design.md)。

| 項目 | 驗收方向 | 狀態 | 優先 | 誰能動 |
|---|---|---|---|---|
| R5 搬遷與交換 | 一鍵打包、校驗、還原與 JSONL 雙向交換，跨機往返保留來源及校訂 | 未達成 | P3 | 🤝 |
| R6 合併與聯合檢索 | 多庫搜尋、合併預覽、自動合併與人工衝突介面，保留舊引用 | 未達成 | P3 | 🤝 |
| R7 多計畫與多語 | 設定管理介面、可替換分類及翻譯設定、多語閱讀器 | 未達成 | P3 | 🤝 |
| R8 典藏與研究整合 | 依合作對象評估 IIIF、Dublin Core、METS／ALTO、Web Annotation、BagIt、JSON-LD、跨計畫知識圖譜及向量語意搜尋 | 未達成 | P3 | 🤝 |
| R9 協作 | 雲端同步與多人編輯，驗證並行修訂不互相覆寫 | 未達成 | P3 | 🤝 |
