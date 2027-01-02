<!-- source: src/kit v2027-01-01.1 — 權威版在範本，改這裡之前先改範本再同步各專案與全域副本 -->

# 模式 0：建制

> B6、B9 在 `mode-b.md`；「session 命名」見入口 `SKILL.md`。
>
> 按需讀取的參考；必守的條件在 `AGENTS.md` 的共用制度一節，衝突時以它為準。
>
> 建制就是「跑安裝程式，再處理第一批工作」；遠端與工具驗收在 0-6。

## 0. 建制（這個資料夾還沒有這套制度）

**這一模式是「跑安裝程式，再處理第一批工作」，不是交接。** 寫檔、換佔位符、比對雜湊與 `git init` 都由 `bootstrap.py` 做；agent 只做需要理解專案的部分，也就是安裝程式寫進 `HANDOFF.md` 的第一批工作。本節只是執行順序與停止判準。

### 0-1 先確認你在對的資料夾、對的情境

```bash
pwd && ls -a && git status -sb
```

| 看到 | 動作 |
|---|---|
| 空資料夾 | 標準情境，往下走 |
| 明確要繼續首次建制，且確認安裝程式的第一批工作尚未完成 | 直接到 0-4，不重跑安裝。不能只憑沒有 origin 或 upstream 判定 |
| 已有 `.bootstrap/answers.json`、`.bootstrap/handoff/` 或 `.claude/skills/handoff/` | **這不是建制**：要接手走模式 A；要升級骨架跑 `python3 bootstrap.py update`（先預演，加 `--write` 才寫入） |
| 已有程式碼、README 或 Git 歷史 | 可以裝，但**先跟使用者確認**：安裝程式不覆寫任何同名檔，新內容寫到旁邊的 `<路徑>.bootstrap-new`，之後在 0-4 合併 |
| 這是家目錄、桌面或某個大目錄 | **停**：先確認資料夾。灑錯地方的檔案沒人會逐一刪乾淨（安裝程式也會拒絕家目錄與桌面） |

🚫 使用者點頭之前不要跑安裝程式。

### 0-2 自動取得最新正式版

使用者已指定安裝檔時，直接用指定檔跑 0-3。其餘情況不要問路徑，也不要搜尋本機。先備妥 0-3 的參數，把下段存到專案外的新暫存目錄，命名為 `install.py`。用 Python 3.12 以上執行，結束後清掉自己建立的暫存檔。只有取得或核對失敗時才說明原因，請使用者提供可信的 `bootstrap.py`。不要改抓其他來源或略過驗證。

```python
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import urlopen

def fetch(path):
    url = "https://raw.githubusercontent.com/Baliyoho/project-bootstrap/" + path
    with urlopen(url, timeout=30) as response:
        if response.geturl() != url:
            raise ValueError("下載來源改變")
        return response.read()

release = json.loads(fetch("main/docs/releases.json"))[-1]
tag = release["tag"]
if (release["result"] != "通過" or tag != "v" + release["version"]
        or not re.fullmatch(r"v[0-9]{4}-[0-9]{2}-[0-9]{2}([.][0-9]+)?", tag)):
    raise ValueError("發布紀錄不符")
data = fetch(tag + "/bootstrap.py")
if hashlib.sha256(data).hexdigest() != release["bootstrap_sha256"]:
    raise ValueError("bootstrap.py SHA-256 不符")
print("已核對", tag, flush=True)
with tempfile.TemporaryDirectory() as folder:
    script = Path(folder) / "bootstrap.py"
    script.write_bytes(data)
    raise SystemExit(subprocess.call([sys.executable, "-I", "-X", "utf8", str(script), *sys.argv[1:]]))
```

🔴 **絕對不要憑記憶重刻骨架。** 憑印象生出來的版本，缺的永遠是最貴的那部分——每條規則後面的「為什麼」、hook 的邊界條件、`check_system.py` 那幾項檢查。看起來像那套制度，實際上擋不住任何事，而且沒有任何跡象；下一棒會以為自己有防護網。

### 0-3 跑安裝程式（訪談由程式問）

以下指令會下載、核對並安裝一次。若使用者指定安裝檔，把 `install.py` 的路徑換成指定檔。看到「已核對」後若安裝失敗，照安裝錯誤處理，不再問路徑。

```bash
python3 -I -X utf8 "<暫存目錄>/install.py" --target "<專案資料夾>"
```

訪談題目由程式一次問完。拿不到的答案就**留空**，不要自己編一個看起來合理的值——編出來的網址、憑證檔名會被下一棒當成事實，然後照著它去連一個不存在的東西。留空的題目在檔案裡寫成 `<部署後填>`，並列進第一批工作。

不能互動時用答案檔或參數：`--answers <檔案.json>`、`--set KEY=VALUE`（可重複）、`--non-interactive`。答案存在專案的 `.bootstrap/answers.json`，日後 `update` 會用；**答案裡不得有祕密**，程式看到金鑰樣式會拒絕。

安裝程式不碰網路、不 commit、不推送、不建 GitHub repo；不在任何 Git 工作樹裡時會 `git init -b main`（不 add、不 commit），已經在 Git 工作樹裡就不動（`--no-git-init` 可關掉）。**exit 0 才往下**；非 0 照它印的原因回報，不要手動補檔。

### 0-4 第一批工作（寫在 `HANDOFF.md` 的「未完成／下一步」）

先讀安裝訊息指定的 `HANDOFF.md`，遇到同名檔就讀 `HANDOFF.md.bootstrap-new`。確認是首次建制再繼續 0-4 到 0-6。已有遠端協作歷史的專案先走模式 A；遠端失聯或無法確認狀態時停下。逐項做：

- **合併 `*.bootstrap-new`**：原檔是專案的，新內容是骨架的。比對兩份，把骨架的部分合進原檔：`AGENTS.md` 把共用制度那一段（開始到結束標記）整段放進原檔、標記外的專案內容不動；`.gitignore` 只補缺的行；`.claude/settings.json` 只補骨架那兩支 hook 的接線，專案自己的設定原樣保留。合完刪掉 `.bootstrap-new`。拿不準的停下來問使用者。
- **補寫需要理解專案的檔**：`ARCHITECTURE.md` 的「專案本體」、`README.md`、`docs/roadmap.md`。
  `ARCHITECTURE.md` 的「專案本體」這時候通常還是空的，**照實寫「尚未有程式碼」**——不要先畫一個想像中的架構，那會被下一棒當成既成事實去對齊。
- **核對專用規則的理由**：循 `AGENTS.md` 的連結讀 `docs/rationale.md`。空白或仍有「部署後填」的段落要補入實際理由與日期；已有理由的保留。資料不足就問使用者。
- **填 `tools/verify_state.py` 的檢查項**，依訪談的「一鍵驗證該查什麼」；沒有答案就先問使用者。
- **回答留空的題目**：問使用者，答案寫回 `.bootstrap/answers.json`，檔案裡的 `<部署後填>` 換成實際值。訪談說的「絕對不能做」寫成 `AGENTS.md` 的專用規則（接著專用規則的編號），附理由與日期。
- **建 GitHub repo 與首次推送**：照 0-5、0-6。

### 0-5 本機驗收後才首次發布

⚠️ **`.gitignore` 必須先就位再 `git add`**。順序反了祕密就進第一個 commit，之後刪不掉——那是要重建 repo 的等級。
安裝程式第一個寫的就是 `.gitignore`，但 0-4 合併過的話要再看一次。

```bash
git status --porcelain
```

確認清單裡沒有憑證／運行資料後，**逐檔** `git add <路徑>`，不用 `git add .` 或 `git add -A`，再看 staged 清單：

```bash
git diff --cached --name-only
```

依訪談逐一執行 `git check-ignore -- <憑證或運行路徑>`，必須列出該路徑；不要以檔案還沒建立為理由略過。核對 staged 清單沒有任何憑證或運行資料。關鍵字掃描只能降低風險，不能涵蓋所有祕密格式。接著跑兩個本機檢查：

```bash
python3 -X utf8 tools/check_system.py
python3 -X utf8 tools/verify_state.py
```

（Windows 上沒有 `python3` 就用 `python`。）文件必須 exit 0；服務 FAIL／ERROR 不得當通過，SKIP／NOT_CONFIGURED 明列原因與待配置事項。`SKILL.md` 前三行必須是 frontmatter，壞掉 skill 就不會被載入，整套自動化靜默失效。核對 `ARCHITECTURE.md` 與 `HANDOFF.md` 是實況。

這些本機驗收全部完成才建立第一個 commit：

```bash
git commit -m "chore: bootstrap project management skeleton"
```

建 GitHub repo 與第一次 push 前**先問使用者確認**（owner／repo 名、public 或 private）：這是外部動作，不是本機檔案操作。
需先裝好 `gh` 並登入：

```bash
gh repo create <owner>/<repo> --private --source=. --remote=origin --push
```

沒有 `gh` 就到 GitHub 網頁開一個空 repo，然後 `git remote add origin <網址>` 與 `git push -u origin main`。最後 `git status -sb` 確認 upstream 有對齊（hook 需要 upstream 才能比對）。遠端與工具注入尚未驗證，留到 0-6，不可預先寫成通過。

### 0-6 遠端與工具驗收

0-5 已先完成本機驗收。這一節補遠端、runtime 與工具實際注入的驗收；逐項回報，全過或明列不適用／未配置才算交代完整，未驗證不能宣稱通過。

- [ ] `python -X utf8 tools/check_system.py` → `判定：通過`（一次涵蓋死連結與**殘留佔位符**；佔位符那一項掃 `.md`／`.py`／`.sh`／`.json`／`.gitignore`／`.gitattributes` 的 tracked 檔，所以要先 `git add`）
- [ ] `python -X utf8 tools/verify_state.py` → 可執行（尚未填檢查項時印 `NOT_CONFIGURED`，正常）
- [ ] `bash .bootstrap/hooks/git-freshness.sh` → 印出三行 `[facts]`：時間（含 session 名用的 `MM.DD.HH`）與本機、落後 0 領先 0、origin 上「工作中」那一行的原文。印「origin 上沒有分支」表示 0-5 沒做完
- [ ] **子目錄也要有防護**：`cd tools && sh -c 'bash "$(git rev-parse --show-cdup).bootstrap/hooks/git-freshness.sh"'; cd ..` → 要印出跟在根目錄一樣的 `[facts]`。**要跑的是 `.claude/settings.json`／`.codex/hooks.json` 裡原始的那一串命令**，不是直接拿完整路徑跑腳本——後者在任何 cwd 都會過，測不到入口。hook 的 `command` 以 session 的 cwd 執行，而人會從子目錄開 session（`cd tools && claude`）；舊接線在那裡是 exit 127，而 **SessionStart 失敗跟「檢查過了沒事」在畫面上一模一樣**
- [ ] **工作中標記看得見**：把 `HANDOFF.md` 的「工作中」改成 `` `假機器名` ／ `Claude Code` ``，commit、push，再跑 `bash .bootstrap/hooks/git-freshness.sh` → 第三行要印出那個值的原文；改回「無（已交棒）」、commit、push 後再跑 → 要印回 `無（已交棒）`。**驗完記得改回來**
- [ ] **共用制度版本提示**：`printf 2099-01-01 > .claude/.bootstrap-version && bash .bootstrap/hooks/git-freshness.sh` → 要多印一行「共用制度落後」。快取裡放的是**上游最新版**，所以要餵一個比本機**新**的值。**驗完刪掉那個快取檔**（`rm .claude/.bootstrap-version`），否則 12 小時內都會拿到假答案
- [ ] `.bootstrap/handoff/SKILL.md` 與指標 `.claude/skills/handoff/SKILL.md` 都存在，前三行是 `---` / `name: handoff` / `description: ...`（frontmatter 壞掉 skill 就不會被載入）；`.bootstrap/handoff/` 有 `mode-a.md`、`mode-a-stop.md`、`mode-b.md`、`mode-0.md`、`env.md` 五個檔，六個檔檔頭的 `source:` 版本相同（少一個，入口就會指向不存在的檔）
- [ ] **`CLAUDE.md` 只有 `@AGENTS.md` 這一行 import**，不是「去讀 AGENTS.md」那種句子——有 `CLAUDE.md` 時 Claude Code 不會自己讀 `AGENTS.md`，而用文字請它去讀不保證它真的開那個檔。開一個 session 問它「`AGENTS.md` 的共用規則 1 是什麼」，答得出來才算接上
- [ ] `ARCHITECTURE.md` 存在且有「最後更新」標頭（`check_system.py` 會擋），「專案本體」那節寫的是**實況**——還沒有程式碼就照實寫，不要先畫一個想像中的架構
- [ ] 在 Claude Code 打 `/handoff` 看得到這個 skill
- [ ] pre-push hook 會放行無關指令：`echo '{"tool_input":{"command":"git status"}}' | bash .bootstrap/hooks/pre-push-handoff.sh; echo $?` → `0`
- [ ] 接棒交棒 hook 不吵無關的對話：`echo '{"prompt":"今天天氣"}' | bash .bootstrap/hooks/handoff-turn.sh prompt; echo $?` → 只印 `0`
- [ ] `git log --stat -1` 確認第一個 commit **沒有**含憑證或運行資料
- [ ] 關掉 session 重開一次，確認 hook 在對話開頭自動跑

**跨工具（只驗你真的會用的那幾個，用不到的不必建檔）**

- [ ] **可攜層**：`AGENTS.md` 有共用制度一節（開始與結束標記之間 ≤ 40 行）——**這一項不能跳過**，它是唯一不需要任何設定就會被讀到的那一層（**「讀得到」不等於「照做」**），其餘都只是輔助
- [ ] **Codex CLI**：`.codex/hooks.json` 與 `.bootstrap/hooks/codex-hook.cmd` 存在且接線路徑全是相對路徑（`grep -n ':[\\/]' .codex/hooks.json` 應無輸出——絕對路徑在別台機器會靜默失效）；**專案要先被信任**（否則整層 `.codex/` 被跳過）；Windows 的 `commandWindows` 要指向 `.bootstrap/hooks/codex-hook.cmd`，該檔也必須在場；然後**開一次互動式 `codex`**——它開場就會問「Hooks need review」，選 `Trust all and continue`（想一條條看就選 `Review hooks`）。🔴 **這一項不能只看檔案在不在**，而且有三個會讓你誤判的點：①**信任綁 `hooks.json` 的絕對路徑，所以每個專案都要各做一次**，審過一個不會全通；②**在那個 session 裡送出一句話才驗得到**——互動 TUI 開場不跑 `SessionStart`，它跟著第一個 turn 才跑（`0.166.0`，2026-11-01），所以再開一個 session、盯著開場看是**保證看不到**的；③**不要去畫面上找 `[facts]`**——Codex 把 hook 的輸出當 developer context 餵給模型、不顯示給人，所以要驗就問 agent 一個不必複述的是非題（「只回 YES／NO：你的 context 裡有沒有以 `[facts]` 開頭的行」），或暫時讓 hook 自己寫一個檔。`codex exec` 從頭到尾不問也不印，**不能拿它當驗收手段**
- [ ] **Codex skill 來源**：`codex debug prompt-input` 會印一張「Skill roots」表，確認裡面有 `~/.agents/skills`（全域副本放這裡）與本專案的 `.agents/skills`，而且 `handoff` 沒有另外從 `~/.codex/skills` 列出舊的一份。這比問模型「你有哪些 skill」可靠，也不花一次模型呼叫
- [ ] **Codex 桌面 App**：它**有** hooks（App `26.506` 起有 in-app 信任審核，Settings 裡找 Hooks），而且跟 CLI 共用 `~/.codex`。全域 skill 放 `~/.agents/skills/handoff/`，跟 Antigravity 共用；舊位置的處理見 `env.md`
- [ ] **Antigravity CLI 與桌面 App**：分別在新對話送出第一則訊息，核對開場事實、`AGENTS.md` 末段與 handoff 指標指向的六檔。在測試專案核對 push 前提醒的攔阻與放行。
- [ ] **Codex 指標檔**：`.agents/skills/handoff/SKILL.md` 存在，內容只有指標、沒有複製程序內容
- [ ] **共通的真正驗收**（不論哪個工具）：在專案裡講一句「我要接手這個專案」，agent 應該先 `git fetch`、讀 `AGENTS.md` ＋ `HANDOFF.md`，回報 3–5 行才動手。它直接開始翻程式碼就是沒接上——改用明講版：「請先讀 `.bootstrap/handoff/SKILL.md`，照 A 模式接棒」
- [ ] **另一台機器**：clone 後重跑上面「python 可執行」與「hook 自動跑」兩項。`python` 不存在就用 `python3`；Windows 需要 Git for Windows 附的 bash
- [ ] `HANDOFF.md` 的「本機能力」已填實際狀況
- [ ] 沒有留下 `*.bootstrap-new`：每一份都已合進原檔並刪掉（0-4）。留著的話，下一棒分不出哪一份才是現行的

### 0-7 回報

第一次發布後，origin 上的「工作中」是 `無（已交棒）`；之後要再推送，先照 A5 寫開工標記，否則 push 前 hook 會擋。

建制本身就是第一段工作，所以照 **B6** 更新 `HANDOFF.md`（任務目標＝骨架已就緒；做完的第一批工作從「未完成／下一步」拿掉、現在的狀態寫進「目前進度」，沒做完的留著），再照 B9 收尾。回報 ≤5 行：裝了哪一版、驗收結果、repo 與分支、**還沒填的洞**、下一棒第一件事。
