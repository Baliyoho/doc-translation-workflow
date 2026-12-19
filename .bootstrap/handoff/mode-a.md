<!-- source: src/kit v2026-12-18.2 — 權威版在範本，改這裡之前先改範本再同步各專案與全域副本 -->

# 模式 A：接棒（正常路徑）

> 按需讀取的參考。必守的條件在 `AGENTS.md` 的共用制度一節，衝突時以它為準。本檔只寫「一切正常」的走法；任何一步跟這裡寫的不一樣，讀同目錄的 `mode-a-stop.md`（完整判讀表、占用處理、漏交棒補救）。A1–A4 不修改任何檔案。

接棒時，Antigravity 桌面 App 不預先詢問模式；遇 `.git/` 寫入遭拒（`Operation not permitted`）依 [env.md 的沙箱阻擋處理](env.md#桌面-app-的權限模式與沙箱阻擋)停下提醒切換 Turbo。

## A1＋A2.5 同步與占用：讀開場的 [facts]

開場 hook 會 fetch 一次，印出幾行 `[facts]`：時間（含 session 名用的 `MM.DD.HH`）、本機、分支；與 `origin/<當前分支>` 的落後與領先、origin 的短 SHA、未提交檔數、本機 `HANDOFF.md` 跟 origin 那份不同時另註一句；origin 那份 `HANDOFF.md` 的「工作中」原文。只報事實，判讀由你做。

一切正常的樣子：fetch 成功、落後 0、領先 0、未提交 0、「工作中」是 `無（已交棒）`。這時記下 origin 的 SHA（A5 要比對），往下走。

**它是快照，不是通行證。** 下列情況先重跑一次 `bash .bootstrap/hooks/git-freshness.sh`，以新輸出為準：已交棒後續聊要改檔、之後切換過分支、工具沒有跑 hook 或開場找不到 `[facts]`。

任何一個值不是上面那樣（含腳本跑不起來、專案沒有這支 hook）：不要自己判斷「大概沒事」，讀 `mode-a-stop.md` 的 A1 與 A2.5 照表走。

## A2 站對分支

讀 `HANDOFF.md` 的「工作分支」。寫「無」就待在預設分支；指向別條分支就 `git switch <branch>`（切換失敗就停，禁止自動 stash），**切換後重做 A1**。要開新分支，從現在的主幹開，不是從 `main` 開。

## A3 最小讀取

只讀 `AGENTS.md` ＋ `HANDOFF.md`；其他文件等任務真的碰到再讀。

## A4 驗證：跑交接程式

```bash
python -X utf8 .bootstrap/handoff.py takeover
```

`python` 不存在就用 `python3`。它 fetch 一次，印 git 狀態與 origin 的 `HANDOFF.md`，狀態正常才跑 `tools/verify_state.py` 與 `tools/check_system.py`（只記錄，不修）；git 狀態不正常、不在「工作分支」上時印原因、不驗證，結束碼 3，照 `mode-a-stop.md` 判讀。HANDOFF 的驗證指令不是 `verify_state.py` 時它會提醒，照那條另外跑。把結果跟「專案驗證與期望快照」比對，以實況為準，差異留到開工標記推上去之後才修。FAIL／ERROR 是待修問題，SKIP／NOT_CONFIGURED 是未驗證，都不能寫成通過；要把連線失敗標成 SKIPPED 之前，先讀 `mode-a-stop.md` 的 A4。專案沒有 `.bootstrap/handoff.py` 是還沒升級到這一版，照該專案 `.claude/skills/handoff/` 裡的舊版程序做。

## A5 回報後才動手

用 Markdown 條列回報（不重述整份 HANDOFF；避免純文字單換行被折疊成一段）：

```markdown
- **Git**：<分支>、<與 origin 關係>、<工作分支>
- **驗證**：<verify_state 關鍵值／SKIPPED 與原因>
- **現況**：<用自己的話講一句現在做到哪>
- **下一步**：<我打算做的第一件事>

session：㊣　<MM.DD.HH｜主題>｜工作中｜交棒<N>次（已改）／不適用：<本工具不能改名>；交棒<N>次
```

改 session 名稱跟回報同一次送出（規則在 `AGENTS.md` 共用規則的「session 命名」那一條）。**只讀、只問問題的 session 不寫開工標記。** 確定要改檔才寫，寫完才開始改；要寫就在上面那一行加 `--claim`，一次做完驗證與開工標記：

```bash
python -X utf8 .bootstrap/handoff.py takeover --claim "desk-win ／ Claude Code ／ ㊣　10.30.09｜匯入格式｜工作中｜交棒0次"
```

`--claim` 用全形斜線 `／` 分三段：機器 ／ 工具 ／ session 名（第三段可省）。**工具欄不能省**，寫慣用名（`Claude Code`／`Codex CLI`／`Antigravity App`／`Antigravity CLI`）；之後的 `commit`、`handoff` 都帶同一串。程式只在 origin 的「工作中」是 `無（已交棒）` 時寫，只提交 `HANDOFF.md`；push 前重新 fetch，遠端 SHA 跟 A1 記下的不同就停；push 後重讀 origin 的「工作中」確認是本 session。origin 上是別人就停，照 `mode-a-stop.md` 的 A2.5。

**push 失敗就不是「已標記」**：告訴使用者這次沒有標記保護，問要不要在這個狀態下繼續，不要靜默往下做。開工標記是協調訊號，不是互斥鎖；這次 push 是開工例外，不算交棒、不加次數。
