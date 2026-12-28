<!-- source: src/kit v2026-12-24.1 — 權威版在範本，改這裡之前先改範本再同步各專案與全域副本 -->

# 工具與平台差異（按需讀取）

本檔只寫環境怪癖與操作提醒，**不改變共用狀態的判讀**。「工作中」標記、`HANDOFF.md`、交棒完成的定義、push 前 hook 的行為，在各工具與平台都一樣，照 `AGENTS.md` 的共用制度與模式檔；本檔和它們衝突時以它們為準。

先讀你所在工具的一節，再讀平台的一節。沒寫的就是目前沒有已知差異。

**新增條目的條件**：觀察到重複發生的失敗，寫明工具版本、平台與日期。只限某工具或平台、會讓交接結果不同的規則（例如只在 Windows 擋下某種推送）不放這裡；它屬於共用制度，要各工具與平台一起加，並先經對照實測與使用者決定。

## 開場沒有 [facts] 時依序查

出現症狀才查，不必每次接棒都查版本。查到原因後照實回報，不把缺了開場事實的狀態當成正常。

1. 手動重跑開場 hook（`AGENTS.md` 寫了路徑）。有輸出，表示 hook 本身正常，問題在工具沒有載入接線，往下查；沒有輸出或報錯，看 stderr。
2. Codex：專案要先被信任。未信任的專案不載入專案的 `.codex/hooks.json`，開場就沒有 `[facts]`（`0.169.0-alpha.11.1` 會在 stderr 印 `Untrusted project-local configuration is disabled`；macOS，2026-11-16 連續兩格重現）。專案信任與 hook 審核是兩件事，兩者都要過，驗收方法見下方「hook 接線有改或同步過」。
3. Windows：開場 hook 依序用 `python3`、`python` 產生輸出，WindowsApps 的 `python3` 別名可能找得到卻執行失敗（Codex CLI `0.166.0`，2026-11-16）。兩者都失敗時 hook 會在 stderr 報錯，回報使用者需要可執行的 Python。
4. 回報時寫明工具與版本（例如 `codex --version`）。同一台機器可能有多個版本：2026-11-16 的 Mac 上，Codex App 外掛內附 `0.167.0-alpha.3.2`、ChatGPT App 內附 `0.169.0-alpha.11.1`，`PATH` 上一個都沒有。

## Codex

### 跑得久的指令

驗證仍照專案要求執行；省的是工具往返與輸出，不省檢查。每次往返都重送整段上下文：2026-11-14 一次接棒，兩次驗證共空等 15 次呼叫，超過一半的輸入來自空等。以下是 Codex 桌面 App 2026-11-14 的實測用法，參數上限以當前工具 schema 為準：

- `exec_command` 可先等 30000 ms；有 `session_id` 才用 `write_stdin` 等結果，勿每一兩秒輪詢。若透過 `functions.exec`，外層也要設 `// @exec: {"yield_time_ms": 60000}`，否則內層等 60 秒，外層仍在 30 秒交回。可在同一段 JS 先 `await exec_command`，尚未結束再 `await write_stdin` 等 30000 ms；超過一分鐘仍未完才回報進度並繼續等，不丟棄執行中的 promise。
- 已在上下文讀過的規則不再整份讀；正常接棒不展開理由與歷史。必要的獨立讀取合併一批；驗證、stage、commit、fetch 比對、push 等有相依的動作維持順序，任一步失敗就停。
- 成功驗證只回傳摘要與 exit code，完整輸出留本機暫存日誌；FAIL／SKIP 要讀細節。工具提供摘要選項才使用，不猜選項或吞掉結束碼。交棒已取得的結果依 B7 的失效條件決定是否重跑。

### hook 接線有改或同步過

**Codex hook 接線有改或同步過，就重新檢查信任並驗收實際執行。** 在互動 CLI 的 `/hooks` 或桌面 App 的 Hooks 設定審核當前定義，再於新 session 送出一則最小測試訊息；確認 hook 成功、輸出確實進入 context。只看檔案或信任狀態不算驗收：2026-11-01 在 Windows 的真專案上量到 hook 已信任，卻因 PATH 的 `bash` 指向缺少 `/bin/bash` 的 WSL 而 exit 1。模型呼叫仍依專案原有的額度與授權規則，不因這一項自動取得授權。

### 全域 skill 位置

專案沒有 `.bootstrap/handoff/` 時，讀 `~/.agents/skills/handoff/`（跟 Antigravity 共用一份）。舊位置 `~/.codex/skills/handoff/` 還留著時，Codex 會把兩份都列出來，可能讀到舊版（macOS CLI `0.174.0`，2026-12-23 用 `codex debug prompt-input` 核對）：裝好新位置後，請使用者移走舊的那份。

## Antigravity CLI 與桌面 App

### 桌面 App 的權限模式與沙箱阻擋

只適用於 Antigravity 桌面 App。

- 接棒與交棒時**不預先詢問**使用者是否為 Turbo，直接執行 Git 步驟（如 `git fetch`、`git add`、`git commit`）。
- 辨識 App 與 CLI：桌面 App 的殼層環境會有 `ANTIGRAVITY_LS_ADDRESS` 與 `ANTIGRAVITY_CONVERSATION_ID`（並附內建 `conversations` 技能）。
- 若執行 Git 操作時因終端沙箱無法寫入 `.git/`（例如 `.git/FETCH_HEAD`、`.git/index.lock` 或 `refs/...lock` 報 `Operation not permitted`），即暫停並請使用者查看輸入框旁的 Local Permissions，由使用者決定是否切換至 Turbo；不自行開啟 Turbo。切換前不修改交接檔、不提交、不推送，也不宣告交接完成。

### 工具與平台差異

- 2026-12-15 macOS CLI 1.5.25 與 App 2.41.1 實測：hook 程序從 `.agents/` 執行，輸入的 cwd 卻是工作區。在新對話送出第一則訊息後查開場事實。缺少時手動跑開場 hook 核對；hook 失敗可能直接放行。
- 專案接線放 `.agents/hooks.json`。全域 handoff 裝在 `~/.agents/skills/handoff/`（跟 Codex 共用一份），複製完整六檔。舊位置 `~/.gemini/config/skills/handoff/` 優先，還留著就會讀到舊版：裝好新位置後，請使用者移走舊的那份。
- **auto 模式擋本機提交**：2026-12-16 macOS CLI 1.5.25 實測，預設 auto 模式下，互動與非互動都一樣：`git add`、`git commit` 建立 `.git/index.lock` 回傳 128（Operation not permitted），fetch 寫 `.git/FETCH_HEAD` 回傳 255；allow 規則解不開。開工標記與交棒都要提交：遇到這個錯誤，請使用者離開 auto 模式（Shift+Tab 或設定 `agentMode`）並逐次核准，或自己在使用者層設定加 `command(git commit)` 等 allow 規則。
- **非互動 `agy -p` 的提交看安全判斷**：2026-12-17 macOS CLI 1.5.25 日誌，沙箱擋下 `.git` 寫入後改要求不經沙箱執行時，auto 模式另以模型判斷是否放行（日誌 `autorun: safety gate`）。判斷不放行或判斷服務 503 時，非互動模式自動拒絕（`soft-denying tool confirmation`）並結束對話，沒有回覆。同一類提交有時放行、有時被拒；指令越單純越可能放行，但沒有保證。
- **Windows CLI 預設 auto 沙箱與 1.6.0 headless 拒權**：2026-12-17（CLI 1.5.31／1.5.32）與 2026-12-18（CLI 1.6.0）Windows 11 實測，預設 `auto` 沙箱除封鎖 `.git/index.lock`（`Permission denied`）外，推往本機 bare origin 時 MSYS2 `sh.exe` 會報 `NtCreateDirectoryObject ... 0xC0000022`，沙箱內呼叫 `python`／`py` 也可能遭拒；PowerShell 沙箱常先印出 `InitializeDefaultDrives 作業失敗`（未碰受限路徑時仍可 exit 0）。在 1.6.0 非互動 `agy -p` 轉沙箱外執行時，串接多條 Git 指令（如 `git add ...; git commit ...; git push`）特別容易遭 safety-gate 要求詢問而被 headless 自動拒絕（`stderr` 報 `required the "command" permission`、無回覆、`result.denied_actions` 含 `command`）。拆成單純指令可降低拒率，但穩定寫入與推送仍需使用者主動離開 `auto` 模式或逐次核准。
- **App 的 Request Review（預設）與 Auto 都擋本機提交**。2026-12-16 macOS App 2.41.1 實測，兩種設定下 `git commit` 都無法建立 `.git/index.lock`（128），另測 `git fetch origin`（Request Review 接在 push 後，Auto 接在 commit 後），都無法開啟 `.git/FETCH_HEAD`（255）。Turbo 對該對話的所有指令都不設限，是否切換由使用者決定。使用者同意時，在輸入框旁的 Local Permissions 選 Turbo，只套用到該對話。實測可暫存、提交、推送至本機 origin 並 fetch。網路遠端未驗證。
- **剛信任的工作區，第一個互動對話不載入專案 hook**：沒有開場事實，也沒有 push 前提醒。開新對話再開工。範本不改使用者層設定。推送回傳 0 卻報 `main.lock` 錯時，先核對遠端實際提交，不要重推。
- 桌面 App 可透過內建 `conversations` 技能（`ConversationService/UpdateConversation`）依共用規則 15 改對話標題。CLI 的 `/title` 只改終端機標題；無法改對話名時依共用規則 15 回報不適用。

## Claude Code

- 家目錄 `~/.claude/skills/handoff/` 與專案 `.claude/skills/handoff/` 都有時，Skill 工具載入的是家目錄那份（2.1.321，2026-11-12 實測）。專案的那份只是指標；專案有 `.bootstrap/handoff/` 就改讀那裡（入口「模式檔與本檔同目錄」那條）。

## Windows

- **開場沒有 `[facts]`**：照上方「開場沒有 [facts] 時依序查」，Windows 特有的是第 3 步的 `python3` 別名。
- **文件寫的 `python3` 指令**：WindowsApps 的 `python3` 別名找得到但不能用（exit 49、沒有輸出），文件裡寫成 `python3 -X utf8 …` 的指令照抄會失敗，改用 `python`，先用 `python --version` 確認版本夠新（Claude Code，2026-12-11；開場 hook 的同一個別名見上方第 3 步）。
- **驗證與測試跑得比 macOS 久**：原生 Windows 上一次完整驗證可能要二到四分鐘，常超過指令工具的預設等待（120 秒）。2026-11-16 在一台 Windows 11 上連跑三次，分別是 224、234、244 秒；2026-12-11 另一台 Windows 11 是 110–130 秒，機器之間差很多。約九成花在子程序密集的測試（真的建 Git repo、起子程序比對），同一套在 macOS 上快得多。做法：提高該次指令的 timeout，或丟到背景再取結果。逾時不是驗證失敗，別把它寫成沒過；也不要為了避開上限只跑一部分就宣稱通過。（數字是在 Claude Code 的指令工具下量的；Codex 的等待設定見上方「跑得久的指令」。）
- **開場 fetch 撞 `.lock`**：IDE 或 Git 圖形工具的背景 fetch（例如 VS Code 系的 `git.autofetch`）跟開場 hook 同時跑，或中斷後留下 `.git/refs/remotes/origin/*.lock`、`.git/FETCH_HEAD.lock`，開場會報 `fetch origin 失敗` 並附 `cannot lock ref`；hook 已等 2 秒重試過一次（Windows 11，2026-12-19）。先看有沒有 `git` 程序還在跑（工作管理員或 `tasklist | findstr git`），有就等它結束再手動重跑 fetch；確定沒有程序在用，才由使用者決定刪掉那個 `.lock`，AI 不自行刪。常撞就請使用者在該工作區關掉背景 fetch（設定 `"git.autofetch": false`）。這是共用制度的「fetch 失敗」：照實回報，沒同步前不改檔。
- **工作區沙箱下的 Git 更新**：若已授權的 Git 操作被沙箱拒絕寫入 `.git`，用 Codex 的單次命令審核核准該操作，並保留目前的工作區沙箱。推送後核對遠端分支與本機追蹤參照。Windows 實測 HTTP 推送可以在遠端收到 commit 且命令回傳 0 時，仍因無法鎖定 `.git` 而留下舊追蹤參照（Codex CLI `0.166.0`，2026-11-16）。

## macOS

- **指令工具跑在 zsh 上**：macOS 的預設殼層是 zsh，下面三種寫法跟 bash 不同，而且常常不報錯，只是結果不對（zsh 5.9，Claude Code 桌面 App，2026-11-17 踩到）：
  - 管線的結束碼是 `${pipestatus[1]}`，不是 bash 的 `PIPESTATUS`。提交指令要用 `&&` 綁住驗證的結束碼，不要靠管線之後再讀。
  - `echo =====` 會被當成 `=` 開頭的檔名展開而失敗；印分隔線改用 `echo ----` 或加引號。
  - 沒加引號的 `$變數` 不會被拆成多個參數。拿它裝多個 git pathspec，會變成一個比對不到任何檔的 pathspec，結果是「零命中」而不是錯誤；多個參數要逐個寫出或用陣列。
