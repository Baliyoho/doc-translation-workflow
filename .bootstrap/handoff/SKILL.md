---
name: handoff
description: 交接制度的參考檔（按需讀取，不是必讀）：接棒時 git 狀態不正常（落後、領先、分岔、fetch 失敗、來源不明的未提交變更、別人的「工作中」標記）怎麼判讀與處理；交棒時 HANDOFF.md 怎麼覆寫、怎麼安全提交與 push；中途同步；在還沒有這套制度的資料夾裡把骨架建起來（模式 0 建制）。規則本身在專案 AGENTS.md 的共用制度一節，衝突時以那裡為準。Triggers on 合併分支、併 main、接手、接棒、交棒、收工、換機器、同步進度、建制、導入這套制度、建立交接機制、幫我建 HANDOFF、新專案骨架、handoff、hand off、resume work、bootstrap project、set up handoff。
---

<!-- source: src/kit v2026-12-24.1 — 權威版在範本，改這裡之前先改範本再同步各專案與全域副本 -->

# 交接與同步程序（參考檔入口）

> **這個目錄是按需讀取的參考，不是制度成立的前提。** 必守的條件在專案 `AGENTS.md` 的共用制度一節；本目錄的步驟與它衝突時以 `AGENTS.md` 為準，使用者明確指示仍優先。
>
> 在程序細節上，**核心優先序：SKILL.md**（含同目錄的模式檔）優先於專案實例。專案自己的 override 寫在 `AGENTS.md` 的專用規則，只可加嚴；舊專案留著的 `docs/ai-notes/handover-protocol.md`（2026-11-17 起不再部署）是不同步的專案實例，升級時須人工遷移。不得在單一專案就地修改共用 skill，回範本修正再同步。模式 0 的權威是 project-bootstrap 的安裝程式 `bootstrap.py`。

接棒或交棒時，Antigravity 桌面 App 不預先詢問模式；遇 `.git/` 寫入遭拒（`Operation not permitted`）依 [env.md 的沙箱阻擋處理](env.md#桌面-app-的權限模式與沙箱阻擋)停下提醒切換 Turbo。

## 適用判斷（先做這一步）

| 專案根目錄的狀態 | 走哪裡 |
|---|---|
| 使用者要繼續首次建制，且安裝程式留下的第一批工作尚未完成 | 優先讀 `mode-0.md` 的 0-4，依安裝輸出找交接檔，不重裝。既有專案缺遠端仍照模式 A 停下 |
| 有 `AGENTS.md` ＋ `HANDOFF.md` | 適用，需要細節時往下找 |
| 沒有，而且使用者**明講**要導入這套制度（建交接機制／建骨架／bootstrap） | **模式 0 建制** |
| 沒有，使用者也沒提 | **本程序不適用**。直接做他要的事，**不要憑空建立交接檔案**；最多問一句「要不要導入這套交接制度？」，他說要才走模式 0 |

專案沒有 `tools/verify_state.py`／`tools/check_system.py` 也能用：對應步驟改為「跳過並在回報寫明沒有該工具」，**不要自己發明驗證**。

## 需要細節時讀哪個檔

| 情況 | 模式 | 讀 |
|---|---|---|
| 這個資料夾還沒有這套制度，使用者要求建起來 | **0 建制** | `mode-0.md` |
| 接棒、續作、換機器；已交棒後又要改檔 | **A 接棒** | `mode-a.md`（正常路徑，跑 `.bootstrap/handoff.py takeover`）；開場 `[facts]` 有不正常的值讀 `mode-a-stop.md` |
| **使用者要求**交棒／收工／換人接手 | **B 交棒** | `mode-b.md`（要判斷的部分；提交與推送跑 `.bootstrap/handoff.py handoff`） |
| 工作告一段落；想拉最新或推一個安全點 | **C 同步** | `mode-b.md` 的 C 節 |
| 開場沒有 `[facts]`；在 Codex 或 Windows 上：指令跑得久、hook 接線有改、Git 寫不進 `.git` | 任何模式 | `env.md`（依工具、依平台各讀一節） |

- **使用者沒要求就不得自行交棒**：告一段落時自己判斷要不要 commit／push（C），不改 `↗`、不加次數。A5 開工標記與 C 中途安全點都不宣稱交棒。
- **交棒時把半成品推到新分支**：推完要切回原持有開工標記的分支（例如 `main`），把那裡 `HANDOFF.md` 的「工作分支」寫成新分支、「工作中」改回 `無（已交棒）` 再推，下一棒才找得到。細節在 `mode-b.md` 的 B1。
- **接棒時本機落後就先同步**：快轉成功後重讀 `HANDOFF.md`，再決定「未完成／下一步」的第 1 項；快轉前讀到的是舊版，照它做會重做或漏做。細節在 `mode-a-stop.md` 的 A1。
- **模式檔與本檔同目錄**：專案有 `.bootstrap/handoff/` 就讀那裡（各工具 skill 目錄裡的 `SKILL.md` 只是指向它的指標），沒有就讀全域 `~/.claude/skills/handoff/`（Codex 與 Antigravity 是 `~/.agents/skills/handoff/`）。
- 要改、質疑或想繞過任何一條規則之前，先讀專案 `docs/rationale.md` 的「共用規則的理由」。`mode-a.md` 與 `mode-a-stop.md`、`mode-b.md`、`mode-0.md` 衝突時以後三者為準；`env.md` 只寫環境差異，不改變共用狀態的判讀；它們全部與 `AGENTS.md` 衝突時以 `AGENTS.md` 為準。

## 禁止的操作與停下來問的情況

規則只在 `AGENTS.md`：禁止的操作是共用規則 7，停下來問的情況是共用規則 4、8，這裡不重寫，以免兩份各自演化。各種 git 異常（落後、領先、分岔、fetch 失敗、不能 fast-forward、遠端意外前進、沒有 upstream、來源不明的未提交變更、別人的「工作中」標記）怎麼判讀，在 `mode-a-stop.md`。

規則沒列、這套程序另外要停下來問使用者的：

- 功能分支要併進預設分支：要使用者驗收；文件與基建分支驗證過可以自己併（`mode-b.md` 的分支模型）。
- 憑證缺失，或要跨機器搬憑證。
- 建制（模式 0）：資料夾不是空的、已有 Git 歷史或 README；要覆蓋既有的 `.gitignore`／`README.md`；建 GitHub repo 與第一次 push。

## session 命名（每則訊息都適用）

格式、兩種狀態、何時改與交棒計數的規則在 `AGENTS.md` 共用規則的「session 命名」那一條，這裡不重寫，以免兩份各自演化。時間戳用開場 `[facts]` 第一行印的 `MM.DD.HH`。那一條沒講到的情況（漏改名、舊標題沒次數、續聊）在 `mode-b.md` 的「session 命名細則」；為什麼要改名在 `docs/rationale.md` 的共用規則 15。
