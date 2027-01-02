# HANDOFF — 工作交接狀態

- **交接時間**：2027-01-02 16:44（+08）
- **交棒者**：Claude Code／Mac（同步共用制度到 2027-01-02，專案業務未變動）

## 任務目標

全量 365 份／6,464 頁 NARA 檔案已完成方案 B 流水線落地於 Mac mini `data/nara_full/`；閱讀器介面已改版。後續依使用者安排推進備份／同步、閱讀器篩選功能、譯文抽查或遠期項目。

## Git 狀態

- Repo：public `Baliyoho/doc-translation-workflow`；預設分支：`main`。
- **工作分支**：無。
- **工作中**：無（已交棒）
- 本機能力：
  - Mac（主力執行機，本次環境，硬體、套件及額度依前棒紀錄，未重新核對）：M6 Mac mini 24GB RAM、macOS 27.2.1（arm64）、Python 3.15.2（含 Pillow 13.0.0）、Swift 6.4.2、`uv`、`.venv_paddle/`（Python 3.12 含 `google-genai 3.12.0` 等）、Homebrew `cloudflared 2026.12.2`、`.env` 已配置 `GEMINI_API_KEY`（預計結餘約 TWD 800，實際餘額未驗證，`Auto-reload: Off`）。
  - Win（依前棒紀錄，本次未驗證）：Windows（`DESKTOP-M8MRS05`）、Python 3.13.15（含 Pillow），含 `source/`、`test_samples/`、`pilot_data/`，尚未同步 Mac 新產出的 `data/nara_full/`。

## 目前進度

- **第 1 期（R1、R1a、R1b、R1c、R1d）與第 2 期（R2、R3、R4）全數通過**：
- **R2 全量 6,464 頁 100% 通過（2026-12-22，Mac mini `data/nara_full/`）**：
  - 階段一（零費用）：365 份邏輯文件、6,464 / 6,464 頁 Vision 轉正 WebP（1,267.62 MB，0 錯誤）。
  - 階段二（OCR）：19 批＋`page_3746` 單頁補齊，6,464 / 6,464 頁 100% 完成，實支 **USD 17.94（約 TWD 583）**；另修復 `google-genai` `JobState.` 列舉前綴導致輪詢卡住的 Bug。
  - 術語表補強：依全量 OCR 高頻統計擴充 `src/glossary_seed.json` 至 **55 條**（+25 條冷戰台美財經與 FTZ 核心詞）。
  - 階段三（繁中翻譯）：10 批＋1 批 60 頁單頁補翻，6,385 非空白頁全數完成 ＋ 79 空白頁免 API（6,464 / 6,464 頁 0 失敗），實支 **USD 14.80（約 TWD 481）**；兩階段合計實支 **USD 32.74（約 TWD 1,064）**。
  - 階段四（入庫與衍生層）：SQLite 寫入 **69,307 區塊**（68,804 含譯文）與 FTS5 索引、NARA 自動歸類 **365 / 365** 份（RG 59: 86、RG 84: 160、RG 469: 75、RG 476: 18、RG 489: 26）、`docs_md/` 365 份全部匯出，並於閱讀器實測通過。
- **R3 閱讀器**：
  - 外觀為「書閣」風格，登入頁同款；右上角可切換明亮／跟隨系統／深色（`src/web/theme.js`，選擇存在瀏覽器）。明暗、左右對照、目錄樹、檢索與編輯畫面版面已看過；**未驗證**：手機尺寸、改版後在編輯畫面實際按「儲存」。
  - 譯文框放不下時會自動加寬、長高、避讓（`src/web/app.js` 的 `growClippedBoxes`、`nudgeOverlaps`）。「適高」下抽測 67 頁無裁切；未逐頁檢查全量，密集頁面仍有少數框相疊，滑過時會移到最上層。
  - 公網唯讀模式（`--read-only`、登入頁、Session Cookie、安全標頭）運作正常，2026-12-25 由公網網址實測登入保護、寫入回 403 與圖片讀取通過。
- **R4 通過**：`tools/verify_state.py` 6 項跨平台離線驗證（含 20 個 unittest）與 `tools/check_system.py` 全部通過。

## 未完成／下一步

1. **等使用者選下一件事**：候選為閱讀器篩選功能（年代、RG／Box、星標、備註）、譯文品質抽查、搬遷與交換工具（見 `docs/roadmap.md`「遠期開發」）。
2. **備份 `data/nara_full/`（建議儘早，使用者 2026-12-22 表示先做別的）**：在已知位置沒有找到入庫後的完整備份；`db/backups/` 內 3 份都是入庫前的版本，OCR 與翻譯底稿也在同一顆硬碟。
3. **啟動方式**：本機瀏覽用 `python3 -X utf8 src/server.py --data-root data/nara_full --media-root source --host 127.0.0.1 --port 8765`；對外純瀏覽改用 `--port 8766 --read-only`，以環境變數 `ARCHIVE_AUTH_USER`／`ARCHIVE_AUTH_PASS` 給帳密，再執行 `cloudflared tunnel --url http://127.0.0.1:8766 --no-autoupdate`（每次重開網址都會換）。
- 等使用者：這版讓 Codex 多一支接棒 hook，每台機器要審核一次（CLI 打 `/hooks` 或桌面 App 的 Hooks 設定）；沒審核前只有這支不跑，接棒由模型自己跑程式。

## 地雷與注意事項

- 本 repo 為 **public**，`source/`、`test_samples/`、`pilot_data/`、`data/`、`.venv*/` 與 `.env` 均已列入 `.gitignore`，絕不可提交；`source/` 嚴格唯讀不動；公網啟動時密碼請透過環境變數 `ARCHIVE_AUTH_PASS` 傳入，勿寫入檔案或 Git。
- **公網伺服器交棒時仍開著**（使用者明確要求交棒時保持運作，請勿隨交棒關閉）：Mac 上的 `src/server.py`（埠 8766，唯讀）與 `cloudflared` 由 2026-12-25 的 Codex App session 啟動，以獨立背景程序運作，未設定開機自啟，Mac 睡眠或重開機可能中斷。伺服器即時讀取 `src/web/`，改前端檔案會立刻反映到公網，請先在 repo 外的副本改好再放回。網址不寫在這份公開文件；密碼沒有存進專案，遺失時換一組重啟即可。
- 已知登入者可下載 `data/nara_full/` 內的檔案，使用者已決定不修（見 `docs/history.md`）；若要新增「備註」之類不宜給讀者看的資料，須先重新評估。
- Tier 1 Batch 佇列上限 3M enqueued tokens，大批量翻譯時若 3 批並行偶遇 `429 RESOURCE_EXHAUSTED`，改帶 `--max-active-jobs 1` 或 `2` 即可斷點續跑。
- 條件式例行檢查（B5）：2027-01-02 只同步共用制度到 `v2027-01-02`，部署、發版與備份不適用；新版接棒／交棒 hook（`handoff-turn.sh`）在真實工具裡的執行、推送前攔截、Windows 上的執行未驗證。

## repo 外成果

- Mac 公網服務（2026-12-25 16:50 +08）：前次程序已停止，原因未驗證。已換新帳密與臨時網址，交棒時閱讀器 PID 90648、cloudflared PID 90660。公網未登入 API 回 401、登入後健康檢查與單張 WebP 讀取通過、POST 回 403。2026-12-28 核對兩個程序仍在執行，公網網址沒有重測。網址與帳密已私下交給使用者。
- Mac 本機磁碟（已於 `.gitignore` 排除，未進 Git）：`source/`（唯讀，6,464 張原圖／10.78 GB）、`data/nara_full/`（**全量正式成果**：`db/archive.sqlite` 365 份／6,464 頁／69,307 塊＋自動備份、`cache/` 6,464 張 WebP、`raw_runs/` 全量 OCR 與翻譯 JSON 底稿與 manifest、`docs_md/` 365 份中英 Markdown）、`pilot_data/`、`test_samples/`、`.venv_paddle/`、`.env`。其餘檔案數量沿用前棒紀錄，未重新清點。2026-12-25 以唯讀方式核對資料庫：365 份／6,464 頁／69,307 塊，資料庫 `quick_check` 為 ok，與紀錄一致。
- Win（依前棒紀錄，本次未驗證）：`source/`、`test_samples/`、`pilot_data/` 與區網預覽伺服器（PID 13252，本次未檢查）。

## 專案驗證與期望快照

- **驗證指令**：`python3 -X utf8 tools/verify_state.py`（有 `python` 可用 `python`）
- 交棒提交的驗證（`handoff` 自動填，不手寫）：macOS 2027-01-02 16:44（+08）：tools/verify_state.py exit=0（通過——6 項全部通過）；tools/check_system.py --staged 通過
- 期望快照：`tools/verify_state.py` 應為 `verify_state=PASS:6`（`Ran 20 tests | OK`，exit 0；設 `PROJECT_BASE_URL` 時為 `PASS:7`）；`python3 -X utf8 tools/check_system.py` 應為 `判定：通過`（exit 0）。

## 懸置事項（AI 勿自行處理）

- 額外獨立篩選 metadata 欄位（年代區間、RG/BOX、星標／備註）暫緩待使用者確認，做之前要問清楚要哪幾個欄位；專案授權方式尚未決定；是否將 `data/nara_full/` 同步至 Windows／外接碟或啟動遠期開發項目（見 `docs/roadmap.md`）待使用者安排。
