# ARCHITECTURE — 文檔翻譯工作流 由什麼組成

> 最後更新：2026-12-22（補上明暗切換 `theme.js`）

本檔是找東西的起點：這個專案由什麼組成、東西放哪、要找什麼看哪份、哪一份是權威版。規則在 [AGENTS.md](AGENTS.md)，現在做到哪在 [HANDOFF.md](HANDOFF.md)，兩者都不在這裡重述。

## 找什麼看哪份

一個問題一列，指到回答它的那一份。專案自己的文件也加在這張表，不然沒人找得到它。

| 想知道什麼 | 看哪份 |
|---|---|
| 專案由什麼組成、東西放哪、哪一份是權威版 | 本檔 |
| 這個專案是什麼、怎麼連線、怎麼跑、怎麼確認成果 | [README.md](README.md) |
| 在這裡工作要守的規矩 | [AGENTS.md](AGENTS.md) |
| 現在做到哪、下一步、這條分支有沒有人在做 | [HANDOFF.md](HANDOFF.md) |
| 往哪走、每個項目做到哪 | [docs/roadmap.md](docs/roadmap.md) |
| 某條現行規則或設定為什麼這樣定 | [docs/rationale.md](docs/rationale.md) |
| 什麼時候、誰、決定了什麼 | [docs/history.md](docs/history.md) |
| 某個名詞在這裡是什麼意思 | [docs/glossary.md](docs/glossary.md) |
| R1d 的識別、升級及重匯設計 | [設計依據](docs/rationale.md#r1d-portability)、[名詞](docs/glossary.md#典藏與引用)、[升級與還原](README.md#既有資料庫首次升級) |
| 標準化文檔翻譯工作流的現行架構與資料規格 | [docs/workflow-design.md](docs/workflow-design.md)（權威版） |
| 查一份文件屬於哪個 NARA 系列、哪一箱或案卷，核對分類程式推斷 | [nara-verify 查核指引](.claude/skills/nara-verify/SKILL.md)（[Codex 指標](.agents/skills/nara-verify/SKILL.md)）與 [JSONL 唯讀查詢](.claude/skills/nara-verify/lookup.py) |
| 美國國家檔案（NARA）命名、歸檔層級與編號原則 | [docs/nara歸檔規範.md](docs/nara歸檔規範.md)（[互動層級與調卷對照圖](docs/diagrams/nara-hierarchy.html)） |
| 新內容該寫進哪份、每份文件怎麼寫 | [docs/doc-guide.md](docs/doc-guide.md) |
| 接棒、交棒與同步的逐步程序 | [.bootstrap/handoff/SKILL.md](.bootstrap/handoff/SKILL.md) |
| 整理專案結構與文件的自檢報告（不查交接） | 目前無進行中的檢查。使用者說「自檢」或「覆核」時照 [.bootstrap/self-check/SKILL.md](.bootstrap/self-check/SKILL.md) 執行，報告放 `docs/check/` |

## 共用結構

<!-- 共用結構開始 source: src/kit v2027-01-02 — 到下方的結束標記為止由範本管理，是共用結構表的短表；專案只改標記外，要改這一段回範本改再同步 -->
每個專案都有的共用文件與機制。每份放什麼、不放什麼、怎麼寫、誰能寫，見 [`docs/doc-guide.md`](docs/doc-guide.md)。必備＝每個部署專案都有；條件式＝條件成立才建；選用＝專案自己決定。

### 文件

| 路徑 | 回答什麼 | 必備／條件式 |
|---|---|---|
| `AGENTS.md` | AI 開工時自動讀：共用制度（必守條件）＋專案專用（專用規則、例外、按需讀取）；共用規則與專用規則各自從 1 編號，別處引用寫「共用規則 N」「專用規則 N」；連線資料不放這裡 | 必備 |
| `CLAUDE.md` | 一行 `@AGENTS.md`，讓 Claude Code 讀得到 `AGENTS.md`（Claude Code 有 `CLAUDE.md` 就不自己讀 `AGENTS.md`，官方文件也說部分 session 讀不到） | 必備 |
| `HANDOFF.md` | 這一棒交給下一棒什麼 | 必備，每條分支一份 |
| `docs/roadmap.md` | 專案往哪走、每個項目做到哪 | 必備 |
| `docs/rationale.md` | 現行規則、設定或決策為什麼這樣定 | 必備 |
| `docs/history.md` | 什麼時候、誰、決定了什麼；哪些前提變了 | 必備 |
| `docs/decisions.md` | 現在有哪些決策有效、各管到哪裡；規則、分期、名詞等已有固定位置的不收 | 條件式：有符合收錄門檻的決策才建，專案自己加，不空建 |
| `docs/glossary.md` | 名詞是什麼意思 | 必備 |
| `docs/doc-guide.md` | 新內容該寫進哪份文件；每份文件放什麼、不放什麼、怎麼寫、誰能寫 | 必備 |
| `README.md` | 這個專案是什麼、為什麼做、怎麼開始；寫程式時加開發與驗證，不寫程式時寫成果在哪、怎麼確認；快速開始含連線資料，另有授權；不放交接程序 | 必備 |
| `ARCHITECTURE.md` | 這個專案由什麼組成、東西放哪、要找什麼看哪份、哪一份是權威版；分段見 `docs/doc-guide.md` | 必備 |
| `CHANGELOG.md` | 對外發版改了什麼 | 條件式：專案有對外發版，專案自己加 |
| `docs/check/` | 結構與文件自檢報告（`checking-YYMMDD.md`），含覆核與使用者決定 | 條件式：專案執行過自檢才建，不空建 |

### 機制

| 路徑 | 回答什麼 | 必備／條件式 |
|---|---|---|
| `.bootstrap/hooks/git-freshness.sh` | 開場 hook：fetch 一次，印出時間、落後與領先、未提交檔數、origin 的「工作中」；只報事實，不下指示 | 必備 |
| `.bootstrap/hooks/pre-push-handoff.sh` | push 前 hook：只接工具的指令前 hook，不加 git 原生 pre-push | 必備 |
| `.bootstrap/hooks/handoff-turn.sh` | 接棒與交棒 hook（共用規則 14）：Claude Code 全接，Codex 與 Antigravity 只接「接棒」；使用者說那兩個字時呼叫 `.bootstrap/handoff_turn.py`，其他訊息不輸出任何字 | 必備 |
| `.bootstrap/hooks/codex-hook.cmd` | Codex 在 Windows 的啟動器 | 必備 |
| `.claude/settings.json` | Claude Code 的 hook 接線與權限規則 | 必備 |
| `.claude/settings.local.json` | 各機器本地設定 | 選用，不進 Git |
| `.codex/hooks.json` | Codex 的 hook 接線，掛同樣的腳本 | 必備 |
| `.agents/hooks.json` | Antigravity CLI 與 App 的開場與 push 前接線 | 必備 |
| `.bootstrap/hooks/ag-wrap.sh` | Antigravity 事件與共用 hook 的格式轉換 | 必備 |
| `.codex/rules/handoff.rules` | Codex 的執行規則：共用規則 6、7 寫得成指令開頭的禁止操作標 forbidden；只在專案的 `.codex/` 被信任時載入，只比指令開頭 | 必備 |
| `.bootstrap/handoff.py` | 交接程式：接棒（驗證、寫開工標記）、中途提交、交棒（改回已交棒、填交接時間、驗證後提交與推送）的固定步驟一條指令做完；只做程式能確定的事，要判斷的留在下一列的 skill；不放寬共用規則的任何條件 | 必備 |
| `.bootstrap/handoff_turn.py` | 上面那支接棒與交棒 hook 的程式：接棒跑完交接程式再交給模型寫回報，交棒先查好狀態並給步驟，還沒推上時擋下改名 | 必備 |
| `.bootstrap/handoff/`（六個檔） | 交接程序的參考檔，按需讀取，不是制度成立的前提；不自帶寫入去處表，要提就連 `docs/doc-guide.md`；規則的理由與關鍵事故在 `docs/rationale.md` 的「共用規則的理由」段，skill 不另存理由與事故，做某一步要避開的錯誤寫成那一步旁的一句坑 | 必備部署，選讀 |
| `.claude/skills/handoff/SKILL.md`、`.agents/skills/handoff/SKILL.md` | 給 Claude Code、Codex 與 Antigravity 的指標，指向上一列；description 由產生程式從權威版的 frontmatter 取得，驗證程式核對 | 必備 |
| `.bootstrap/self-check/`（`SKILL.md`、`report.tmpl`） | 結構與文件自檢、覆核與記決定的參考檔及固定報告範本，按需讀取；使用者要求「自檢」或「覆核」時才執行（不自動、不排程），只報告不修 | 必備部署，選讀 |
| `.claude/skills/self-check/SKILL.md`、`.agents/skills/self-check/SKILL.md` | 給 Claude Code、Codex 與 Antigravity 的自檢指標，指向上一列；description 由產生程式從權威版的 frontmatter 取得，驗證程式核對 | 必備 |
| `.claude/skills/<名稱>/`、`.agents/skills/<名稱>/` | 專案自己的操作食譜；後者只放指標 | 條件式：同一操作做過兩次以上而且踩過坑 |
| `tools/verify_state.py` | 專案驗證：`HANDOFF.md` 的專案驗證指令預設指向它，可包任意命令；查專案自己的服務、測試或要人工確認的項目 | 必備 |
| `tools/check_system.py` | 制度檢查：每個專案都一樣的機械檢查，範圍見 `docs/doc-guide.md` | 必備 |
| `.bootstrap/answers.json` | 安裝訪談的答案與共用檔的指紋，更新時用；不含祕密 | 條件式：用安裝程式裝的專案 |
| `.gitignore` | 排除祕密樣式與本機檔 | 必備 |
| `.gitattributes` | 換行規則 | 必備 |
<!-- 共用結構結束 -->

## 專案本體

| 目錄／元件 | 職責 | 進入點 | 相依 |
|---|---|---|---|
| `src/portability.py` | R1d 典藏身分、SQLite 快照、結構升級、專案設定、處理與修訂紀錄 | 由 `db.connect` 和入庫工具呼叫 | Python 標準函式庫 |
| `src/db.py` | SQLite + FTS5 資料庫初始化、遷移、三軌標籤（`curated`／`folder`／`nara` 父子樹）防覆蓋、CJK bigram 檢索與全文查詢 | `from db import connect` | Python 3.12+（`sqlite3`） |
| `src/nara_classify.py` | 依 `docs/nara歸檔規範.md` 與程式內的候選對照表，自檔名／路徑／首頁 OCR 推斷 `RG → Series → Box` 層級標籤，並提供八格 `metadata_json["nara"]` 正規化、更新與左樹單一來源同步 | `python3 -X utf8 src/nara_classify.py --data-root pilot_data` | `src/db.py`、`src/export_md.py` |
| `src/storage.py` | `MediaStorage` 媒體讀取抽象層（本機／NAS 檔案系統＋物件儲存 URL 前綴預留介面） | `from storage import LocalMediaStorage` | Python 3.12+ |
| `src/ingest.py` | 方案 3-2 唯讀入庫掃描器（`Document` 切分、父資料夾轉 `tags`、自然排序、重複檔名標記、專案設定及同路徑影像指紋檢查） | `python3 src/ingest.py --media-root ... --db ...` | `src/db.py`、Pillow |
| `src/export_md.py` | 由 SQLite 零成本匯出 Agent 友善純文字衍生層（`docs_md/` 含 `INDEX.md`、`glossary.md`、`en/`、`zh/`） | `python3 -X utf8 src/export_md.py --data-root ...` | `src/db.py` |
| `src/import_raw_runs.py` | 由 `raw_runs/` 回填既有庫的 OCR 與機譯（保留區塊 UUID 和人工修訂，衝突時回滾）並同步 `docs_md/` | `python3 -X utf8 src/import_raw_runs.py --data-root ...` | `src/db.py`、`src/export_md.py` |
| `src/archive_cli.py` | Agent 與終端機查詢及彈性標籤管理 CLI（`stats`、`tags`、`docs`、`search`、`show`、`tag`、`glossary`、`export-md`） | `python3 -X utf8 src/archive_cli.py --help` | `src/db.py`、`src/export_md.py` |
| `src/server.py` | 零外部相依薄後端 Web 服務（REST API、FTS5 檢索、人工校對寫回、NARA 八格表讀寫與左樹同步、標籤編輯與媒體串流） | `python3 -X utf8 src/server.py --data-root pilot_data` | `src/db.py`、`src/nara_classify.py`、`src/storage.py`、`src/export_md.py` |
| `src/web/` | 瀏覽器動態疊層輕量殼前端（`index.html`、`styles.css`、`app.js`、明暗切換 `theme.js`：點擊切換／並排對照、自適應字級、檢索高亮、左欄「NARA分類」三層樹＋「目錄樹」與雙向可拖曳調整尺寸、右欄 NARA 八格著錄與調卷表＋資料夾標籤編輯） | 由 `src/server.py` 提供於 `/` 與 `/static/` | 現代瀏覽器 |
| `tests/test_portability.py` | R1d 升級與快照、搬遷、來源核對、校訂保護和 CLI／Markdown 引用測試 | `python3 -X utf8 -m unittest discover -s tests -p test_portability.py` | Python 3.12+、Pillow |
| `tests/test_r3_viewer_cli.py` | R3 端對端自動化測試（資料庫遷移、標籤防覆蓋、FTS5、`docs_md`、CLI、薄後端 API 與路徑穿越安全檢查） | `python3 -X utf8 -m unittest discover -s tests -v` | Python 3.12+（`unittest`） |
| `tests/test_nara_classify.py` | NARA 層級分類推斷規則（單件優先、年份排除、缺層留空）、資料庫寫入與 `/api/tags` 回傳測試 | `python3 -X utf8 -m unittest discover -s tests -v` | Python 3.12+（`unittest`） |
| `src/vision_ocr.swift` | macOS 原生 Vision 引擎：四方向自動轉正偵測、`.accurate` 英文 OCR 與歸一化座標輸出 | `swiftc -O src/vision_ocr.swift -o tmp/vision_ocr` | macOS Swift / Vision / CoreGraphics |
| `src/run_pilot_local.py` | 本機零費用實測編排器（入庫 → 平行 Vision 抓框 → 轉正 WebP 快取 → 段落合併入庫 → 互動式 HTML 預覽） | `python3 -X utf8 src/run_pilot_local.py --data-root <新目錄>` | `src/db.py`、`src/ingest.py`、`src/vision_ocr.swift`、Pillow |
| `src/run_paddle_vl.py` | 本機 PaddleOCR-VL-1.8（`PP-DocLayoutV4` ＋ Apple MLX BF16）實測與離線備援腳本，含 Vision 並陳預覽 | `.venv_paddle/bin/python -X utf8 src/run_paddle_vl.py` | `.venv_paddle`（`paddleocr 3.8.0`、`mlx-vlm`） |
| `src/run_gemini_batch_ocr.py` | Gemini Batch API（5 折）多模型抓框＋英文 OCR 實測、費用精算與 5 引擎並陳對照頁產生器 | `.venv_paddle/bin/python -X utf8 src/run_gemini_batch_ocr.py --submit --poll --wait --build-compare` | `google-genai`、`.env`（`GEMINI_API_KEY`） |
| `src/run_gemini_batch_translate.py` | Gemini Batch API（5 折）整份文件跨頁上下文繁中翻譯實測與中文動態疊層並陳預覽頁產生器 | `.venv_paddle/bin/python -X utf8 src/run_gemini_batch_translate.py --submit --poll --wait --build-compare` | `google-genai`、`.env`、`src/glossary_seed.json` |
| `src/reading_order.py` | 遞迴 XY-cut 多欄閱讀順序校正、座標正規化與完全重複區塊去重（補齊密集四欄頁跨欄跳序） | `from reading_order import sort_blocks_xy_cut` | Python 標準函式庫 |
| `src/pipeline_prepare.py` | R2 階段一：全量方案 3-2 入庫 ＋ macOS Vision 自動轉正 ＋ 轉正 WebP 快取（斷點續跑、單頁錯誤隔離） | `python -X utf8 src/pipeline_prepare.py --media-root source --data-root data/nara_full` | `src/ingest.py`、`src/vision_ocr.swift`、Pillow |
| `src/pipeline_batch_ocr.py` | R2 階段二：鎖定 `gemini-3.8-flash` 分批 OCR Batch 流水線（體積／3M Token 節流、斷點續跑、失敗頁重試、XY-cut 校正、`--dry-run` 費用預覽） | `python -X utf8 src/pipeline_batch_ocr.py --data-root data/nara_full --dry-run` | `src/reading_order.py`、`google-genai`（延遲載入） |
| `src/pipeline_batch_translate.py` | R2 階段三：鎖定 `gemini-3.8-flash` 長文件自動切段翻譯 Batch 流水線（跨段唯讀脈絡、術語表合併注入、空白頁免 API、斷點續跑） | `python -X utf8 src/pipeline_batch_translate.py --data-root data/nara_full --dry-run` | `src/db.py`、`src/glossary_seed.json`、`google-genai`（延遲載入） |
| `src/run_pipeline.py` | R2 正式標準流水線統一 CLI（`status`、`prepare`、`ocr`、`translate`、`import` 一鍵回填＋NARA 歸類＋`docs_md/` 同步） | `python -X utf8 src/run_pipeline.py status --data-root data/nara_full` | 上列 R2 模組、`src/import_raw_runs.py`、`src/nara_classify.py`、`src/export_md.py` |
| `tests/test_r2_pipeline.py` | R2 正式流水線離線自動化測試（XY-cut 四欄／單欄／鍵值表、轉正續跑、OCR 分批解析與重試、長文件切段翻譯與回填同步） | `python -X utf8 -m unittest discover -s tests -p test_r2_pipeline.py -v` | Python 3.12+、Pillow |
| `src/glossary_seed.json` | 冷戰台美史核心專有名詞對照種子表（機構、人名、報刊、公文戳記） | 由翻譯腳本載入或匯入 SQLite `glossary` 表 | 無 |

## 資料流

`source/`（唯讀原圖）→ 入庫掃描（方案 3-2 切分邏輯文件＋上層資料夾轉 tags）→ 前處理與抓位置（自動轉正、`cache/` WebP 閱讀圖、`bbox` 座標）→ 英文 OCR ＋ 歷史語境中文翻譯（原始回應落 `raw_runs/` JSON 底稿）→ 寫入 `db/archive.sqlite`（含 FTS5 中英文全文索引）→ 薄後端 Web 服務 ＋ 瀏覽器輕量殼動態疊層閱讀（細節見 [docs/workflow-design.md](docs/workflow-design.md)）。

## 不在 Git 的東西

`.env`、`.venv_paddle/`（本機 Python 3.12 PaddleOCR／MLX／`google-genai` 虛擬環境）、`source/`（原始歷史檔案，唯讀不動）、`test_samples/`（從 `source/` 複製的 74 頁測試樣本）、`pilot_data/`（本機實測產出的 SQLite、WebP 快取、各引擎原始 JSON 底稿與並陳預覽頁）、`data/`（全量正式流水線產出的 SQLite、WebP、`raw_runs/` 與 `docs_md/`）——各機器保有自己的本地副本。Git 存的是 source 與文件，不是資料備份；換機器時這些不會跟著過去，所以 `HANDOFF.md` 的「本機能力」要寫明這台有哪些、缺哪些。
