#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文件與交接快照的機械檢查（交接用）。verify_state.py 查「服務現況」，本腳本查「文件本身」。

**名字講的就是範圍**（2026-11-02 改）：它查**機械可判定**的腐化模式，
不查「文件寫得對不對」。它不是完整的 Markdown 驗證器（連結檢查是 regex，而且刻意
跳過圍欄與行內程式碼），也**不判斷待辦是否真的完成**——那是交接程序 B6 的事，沒有
工具代替得了。舊版叫「文檔一致性檢查」，而「一致性」聽起來像它驗過全部，於是
「通過」被讀成「文件沒問題」。

用法（專案根目錄執行）：
  python -X utf8 tools/check_system.py              # 全部檢查
  python -X utf8 tools/check_system.py --quiet      # 只印問題與結論
  python -X utf8 tools/check_system.py --docs-only   # 只查文件，不查交接快照（第 7 項）

檢查項目（都是實際發生過的腐化模式）：
  1. 死連結     ——markdown 相對連結指向不存在的檔案（整併文件時最常見）
  2. 過期字串   ——換了網址／改了名稱後殘留的舊值（見下方 STALE_PATTERNS，依專案調整）
  3. 缺日期標頭 ——DATED_DIRS 底下每份都要有「最後更新」，否則無法判斷可信度
  4. 硬編數量   ——「共 N 份」這類會自己過期的寫法
  5. 殘留佔位符 ——部署訪談沒換掉的洞（2026-08-05 加入：原本是部署自檢清單上一個要人工 grep
                  的核取方塊，而人工核取方塊遲早會有人跳過；改由工具擋才會自動發生。這一項掃
                  PLACEHOLDER_GLOBS 的所有檔案，不只 .md——佔位符也會留在 tools/verify_state.py
                  這種非文件檔裡；比對的是 PLACEHOLDER_NAMES 這份封閉清單，不是雙大括號語法）
                  另外報出還留著的「<部署後填…>」，只提醒、不影響判定：剛部署本來就有，但 AI 回報
                  「文件填好了」時這裡要對得上（2026-12-17 加入：實測裡有工具說補好了，其實還留著）
  6. 工作中欄位 ——HANDOFF.md 的「工作中」標記不見了，或標記在工作中卻沒填工具欄（2026-10-30
                  加入，2026-10-31 補工具欄：這個欄位是跨機器誤接棒防呆的唯一依據，掉了不會有
                  任何徵兆——下一棒只會看到一切正常然後接棒，正是這套骨架最怕的靜默失效。而
                  「欄位缺席」與「沒人在做」分不開，所以不接受「沒寫就是沒人」：必須明確寫
                  「無（已交棒）」。工具欄同理——少了它，同機器換工具的誤接棒會靜默退化成
                  「大概是你自己另一個視窗」，而退化後的畫面跟「沒這個機制」一模一樣。
                  沒有 HANDOFF.md 的 repo 整項跳過——那個洞由第 7 項補）
  7. 交接快照   ——`HANDOFF.md` 必須存在、必要欄位與章節齊備、不超過 80 行
                  （2026-11-02 加入：第 6 項只在「HANDOFF.md 有出現在
                  輸入清單裡」時才驗，所以**整份被刪掉或改名時它回報乾淨**，而那正好
                  把跨機器誤接棒防呆連根拔掉。80 行與必要章節是 skill B6 的規則，
                  在此之前較強的版本只存在於骨架自己的 repo，沒有部署給使用者。
                  真的只想查文件時用 `--docs-only`）
  8. 常態入口   ——每個 session 都會載入的檔（`AGENTS.md`、它的共用制度一節、`CLAUDE.md`；
                  `HANDOFF.md` 的長度在第 7 項量）不超過行數與位元組預算，而且沒有金鑰
                  樣式的字串。入口一長，模型就開始略讀，規則讀不到跟沒寫一樣；入口
                  會被每個工具讀進去，祕密放在那裡等於每次都外流。金鑰比對只認幾種
                  常見格式，抓不到的仍靠共用規則 6。`CLAUDE.md` 要恰好是 `@AGENTS.md` 一行：
                  它只由程式寫，規則塞在這裡，換一個工具就讀不到
  9. 理由連結   ——`AGENTS.md`「### 專用規則」的每一條都要有連到 `docs/rationale.md#錨點` 的
                  連結，錨點要在理由檔裡找得到（`<a id="…">` 或標題）。規則的理由不在手邊，
                  下一棒就會覺得規則多餘而繞過它；而理由放在另一份檔，連結一斷就等於沒寫。
                  只查連結與錨點在不在，不查理由寫得對不對
 10. 歷史配對   ——改了 `AGENTS.md` 專用規則或例外的 commit，同一個 commit 要改 `docs/history.md`。
                  commit 訊息寫了「純文字校正」的只列為提醒、交人逐筆核對是不是真的沒改規範含義；
                  沒寫的算未達成。規則改了卻沒留下誰、何時、為什麼決定，下一棒只看得到規則變了，
                  分不出是使用者的決定還是 AI 自己改的。從 `docs/history.md` 第一次出現的 commit
                  查起；淺層 clone 看不到完整歷史，這項算未驗證
 11. 結構       ——共用結構的必備路徑都在；各文件的段落標題齊全（`HANDOFF.md` 在第 7 項；條件式文件存在才查）；
                  每份現行文件（`archive/` 以外的 Markdown）都出現在 `ARCHITECTURE.md`，
                  本身或所在資料夾都算；`ARCHITECTURE.md`「專案本體」表第一欄用 code 寫的路徑
                  要真的存在；`docs/` 底下專案自己的文件在 `docs/doc-guide.md`「專案文件」有一節
                  （資料夾一節也算），每節有回答什麼、放什麼、不放什麼、誰能寫四欄。找不到的文件跟
                  不存在一樣，寫了卻不存在的路徑會被下一棒照著去找；沒寫規定的文件，下一棒不知道
                  該往裡放什麼。只查在不在，不查內容寫得對不對
 12. 操作食譜   ——`.claude/skills/<名稱>/`（handoff、self-check 以外）的 `SKILL.md` 有 frontmatter 的 `name` 與
                  `description`、`name` 等於目錄名、入口不超過字元上限、四個段落標題（入口或同目錄
                  子檔裡）齊全；`.agents/skills/<名稱>/SKILL.md` 指標，以及 handoff、self-check 在兩個 skill 目錄的指標
                  （權威版在 `.bootstrap/<名稱>/`，不套食譜格式）要有權威版、`name` 與
                  `description` 跟權威版相同、內文只放權威版連結與一句提醒。食譜長了沒人讀完，指標跟權威版
                  一分岔，照指標做的那一棒就走舊步驟。只查格式，不查步驟對不對、坑寫全沒有；
                  孤兒與死連結由第 11、1 項查
 13. 協作文件   ——路線圖項目表欄位齊全且 ID 不重複；`HANDOFF.md` 提到的項目 ID（跟 `docs/roadmap.md` 項目表同字首的字樣）都要在項目表；
                  `docs/rationale.md` 產生區段以外的每個 `###` 段落，都要有 `AGENTS.md` 的規則或
                  `docs/decisions.md` 的決策連進來；`docs/decisions.md`（有才查）每則四欄齊全、理由連結指得到段落；
                  `docs/history.md` 每一筆舊的只能改「狀態：」以後的字。指向不存在的項目、撤銷的規則
                  留下理由、改寫過去的決定，都不會有別的徵兆。只查 ID、連結與文字有沒有變，
                  不查內容對不對；淺層 clone 看不到歷史，歷史那一半算未驗證

提交前 --staged 核對必備檔都已進 Git。共用內容摘要只查範本管理的整檔、產生區段與接線，
不驗證檢查器本身。範本章節與決策編號只查共用文件的正文。

每行保留細的狀態，最後一行用三種判定彙總：有問題是未達成（結束碼 2），有項目跳過或沒跑成是未驗證（結束碼 1），全部查過而且乾淨才是通過（結束碼 0）。`--docs-only` 跳過第 7 項，所以至多是未驗證。Git 還在追蹤、工作樹上卻沒有的檔（搬走或刪掉還沒 stage）先列出來，算未達成。本工具唯讀，絕不修改任何檔案。

source: src/kit v2027-01-02 — 權威版在範本，改這裡之前先改範本再同步各專案。
「專案設定」區塊以外的內容應與權威版一致；副本落後時用這一行辨識。
"""
import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
from urllib.parse import unquote

# ── 專案設定（部署後依實際情況調整）────────────────────────────
# 過期字串：搬遷／改名後不該再出現的東西。留空 list 就跳過這項檢查。
STALE_PATTERNS = [
    # ('localhost:8080', '已遷到正式網域，文件不該再出現本機位址'),
]
# 這些關鍵字出現在同一行時視為「刻意保留的歷史敘述」，不報錯。
STALE_OK = ('已停用', '已退役', '歷史', '勿再啟動', '~~')
# 這些路徑整份豁免（例如保存歷史決策的文件、已退役的部署設定）。
STALE_OK_PATHS = ()
# 這些路徑下的 .md 必須在前 8 行有「最後更新」。比對的是路徑前綴，所以單一檔案也放得進來。
# ARCHITECTURE.md 在列，是因為它會被拿來「找檔案」：沒有日期就無法判斷這份結構圖是哪一天的事實，
# 而過期的結構圖比沒有更糟——照著它找不到檔案的人，通常不會回頭修文件。
DATED_DIRS = ('docs/', 'ARCHITECTURE.md')
# 連結檢查的豁免路徑。專案若放了範本類的檔，裡面的相對路徑照「它被複製過去之後的位置」寫，
# 用它現在的位置解析必然解不到——那是假警報，不是死連結，把該檔或目錄加進來。
# 只豁免真的會誤報的檔：豁免太多，真的死連結也跟著被無視。
LINK_OK_PATHS = ()
# 佔位符檢查掃哪些檔（不只 .md：訪談要填的值也會落在 .gitignore 與 verify_state.py 裡）。
PLACEHOLDER_GLOBS = ('*.md', '*.py', '*.sh', '*.json', '.gitignore', '.gitattributes')
# 豁免路徑。專案若真的有檔案會用到上面那些名字當樣板變數，把該檔或該目錄加進來。
PLACEHOLDER_OK_PATHS = ()
# 已推送、改了歷史紀錄舊筆、又不能改寫歷史的 commit（完整 hash）。每加一筆都要在 docs/history.md 記原因。
HISTORY_EDIT_OK = ('8da7c732cee2c24b067bb50f5e17202adf640b66',)
# ── 專案設定結束 ──────────────────────────────────────────────
# 以上依專案調整，以下與權威版一致。`tools/sync_project.py` 升級本檔時，會把上面這一段
# 原樣留下、只換掉其餘部分——沒有這個標記它就得用啟發式猜邊界，而猜錯就是把專案自己的
# 過期字串規則與豁免路徑默默洗掉，然後沒有人會發現。

# 第 7 項要求的欄位與章節。**這是制度的一部分，不是專案設定**——所以放在上面那個
# 標記之外，`sync_project.py` 升級本檔時會跟著覆蓋。要改就改範本。
HANDOFF_FILE = 'HANDOFF.md'
HANDOFF_FIELDS = ('交接時間', '交棒者', '工作分支', '工作中', '驗證指令')
HANDOFF_SECTIONS = ('任務目標', 'Git 狀態', '目前進度', '未完成／下一步',
                    '地雷與注意事項', 'repo 外成果', '專案驗證與期望快照', '懸置事項（AI 勿自行處理）')
# 常態入口預算。數字由制度的權威範本定（範本驗證程式核對兩邊相同），改這裡之前先改範本。
# 行數與位元組都要量：行數擋不住一行塞很長，位元組擋不住拆成很多短行。
SHARED_MAX_LINES, SHARED_MAX_BYTES = 40, 6 * 1024
AGENTS_MAX_LINES, AGENTS_MAX_BYTES = 100, 12 * 1024
HANDOFF_MAX_LINES, HANDOFF_MAX_BYTES = 80, 10 * 1024
CLAUDE_MAX_LINES = 1
AGENTS_FILE, CLAUDE_FILE = 'AGENTS.md', 'CLAUDE.md'
SHARED_START, SHARED_END = '<!-- 共用制度開始', '<!-- 共用制度結束 -->'
# 第 9 項：專用規則要連到理由檔的錨點（連結從 AGENTS.md 的位置算）。
REASON_FILE = 'docs/rationale.md'
REASON_LINK_RE = re.compile(r'\]\(' + re.escape(REASON_FILE) + r'#([^)\s]+)\)')
RULE_SECTION = '### 專用規則'
# 第 10 項：專用規則與例外（共用制度結束標記之後、按需讀取之前）改了，同一個 commit 要改歷史紀錄。
HISTORY_FILE = 'docs/history.md'
TEXT_FIX_MARK = '純文字校正'
RULES_END = ('### 按需讀取', '### 碰到才讀')
# 第 13 項：協作文件之間。roadmap 的項目表、理由檔專案部分的段落、歷史紀錄的舊筆。
ROADMAP_FILE = 'docs/roadmap.md'
ROADMAP_ITEMS = '## 項目'
ROADMAP_ID_RE = re.compile(r'^([A-Za-z]{1,4})(\d+[a-z]?)$')
CLAUDE_LINE = '@AGENTS.md'
# 第 11 項：共用結構的必備路徑與各文件的段落標題。兩份清單的權威是範本（結構表與各範本的標題），
# 範本驗證程式核對這裡跟範本一致；改這裡之前先改範本。標題寫「A|B」表示兩種寫法擇一。
REQUIRED_PATHS = (
    'AGENTS.md', 'CLAUDE.md', 'HANDOFF.md', 'README.md', 'ARCHITECTURE.md',
    'docs/roadmap.md', 'docs/rationale.md', 'docs/history.md', 'docs/glossary.md', 'docs/doc-guide.md',
    '.agents/hooks.json', '.bootstrap/hooks/ag-wrap.sh',
    '.bootstrap/hooks/git-freshness.sh', '.bootstrap/hooks/pre-push-handoff.sh', '.bootstrap/hooks/codex-hook.cmd',
    '.bootstrap/hooks/handoff-turn.sh', '.bootstrap/handoff_turn.py',
    '.bootstrap/handoff.py', '.claude/settings.json', '.codex/hooks.json', '.codex/rules/handoff.rules',
    '.bootstrap/handoff/SKILL.md', '.bootstrap/handoff/env.md', '.bootstrap/handoff/mode-0.md',
    '.bootstrap/handoff/mode-a.md', '.bootstrap/handoff/mode-a-stop.md',
    '.bootstrap/handoff/mode-b.md',
    '.claude/skills/handoff/SKILL.md', '.agents/skills/handoff/SKILL.md',
    '.bootstrap/self-check/SKILL.md', '.bootstrap/self-check/report.tmpl', '.claude/skills/self-check/SKILL.md',
    '.agents/skills/self-check/SKILL.md',
    'tools/verify_state.py', 'tools/check_system.py',
    '.gitignore', '.gitattributes',
)
# 條件式文件：條件成立才由專案自己建，所以不在必備路徑裡；存在時不算專案自己的文件，段落標題要齊。
# 鍵等於結構表「文件」標條件式的路徑（資料夾以 / 結尾），標題等於文件指南裡的最小骨架。
CONDITIONAL_DOCS = {
    'docs/decisions.md': ('## 生效中的決策',),
    'CHANGELOG.md': (),
    'docs/check/': (),
}
REQUIRED_HEADINGS = {
    'AGENTS.md': ('## 共用制度', '## 專案專用', '### 專用規則', '### 例外', '### 按需讀取'),
    'ARCHITECTURE.md': ('## 找什麼看哪份', '## 共用結構', '## 專案本體', '## 資料流', '## 不在 Git 的東西'),
    'README.md': ('## 為什麼做', '## 快速開始', '## 開發與驗證|## 成果在哪、怎麼確認', '## 協作方式', '## 授權'),
    'docs/roadmap.md': ('## 目標與分期', '## 項目'),
    'docs/rationale.md': ('## 共用規則的理由', '## 專用規則的理由'),
    'docs/history.md': ('## 決定紀錄', '## 前提變更'),
    'docs/glossary.md': ('## 共用名詞', '## 專案名詞'),
    'docs/doc-guide.md': ('### 文件設計原則', '## 專案文件'),
}
# 第 13 項：決策文件每則的欄位；理由連結從 docs/ 的位置算。
DECISION_FILE, DECISION_SECTION = 'docs/decisions.md', '## 生效中的決策'
DECISION_FIELDS = ('決定', '適用範圍', '為什麼', '出處')
DECISION_LINK_RE = re.compile(r'\]\(rationale\.md#([^)\s]+)\)')
# 第 12 項：專案操作食譜。段落標題與入口上限的權威是範本，範本驗證程式核對這裡跟範本一致；改這裡之前先改範本。
RECIPE_DIR, RECIPE_POINTER_DIR = '.claude/skills', '.agents/skills'
# 範本管的 skill：內容在工具中立的 .bootstrap/<名稱>/，兩個工具的 skill 目錄都只放指標。
SHARED_SKILL_DIR, SHARED_SKILLS = '.bootstrap', ('handoff', 'self-check')
RECIPE_HEADINGS = ('## 什麼時候用', '## 步驟', '## 坑', '## 做完怎麼確認')
RECIPE_MAX_CHARS = 6000
ARCH_FILE = 'ARCHITECTURE.md'
BODY_SECTION = '## 專案本體'
INDEX_SECTION = '## 找什麼看哪份'
# 文件指南「專案文件」：`docs/` 底下專案自己新增的文件各要一節（資料夾一節也算），每節有必寫的四欄。
GUIDE_FILE = 'docs/doc-guide.md'
GUIDE_SECTION = '## 專案文件'
GUIDE_MUST = ('**回答什麼**', '**放什麼**', '**不放什麼**', '**誰能寫**')
# 只認格式明確的金鑰，寧可漏也不誤報：誤報會教人無視這一項。
SECRET_RE = re.compile(
    r'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----'
    r'|\bAKIA[0-9A-Z]{16}\b'
    r'|\bgh[pousr]_[A-Za-z0-9]{36,}'
    r'|\bgithub_pat_[A-Za-z0-9_]{40,}'
    r'|\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}'
    r'|\bxox[abprs]-[A-Za-z0-9-]{10,}'
    r'|\bAIza[0-9A-Za-z_-]{35}')

COUNT_RE = re.compile(r'(共|計|全)\s*\d+\s*(份|個|支|條)|\d+\s*份(?!量)')
COUNT_CONTEXT = ('份', '個檔', '支腳本', '知識庫')
# 部署訪談會填的佔位符（第 1 節那張表）。這裡刻意用「名字的封閉清單」而不是「任何雙大括號」
# 或「雙大括號＋全大寫」：專案自己的樣板語法長得一模一樣——verify_state.py 範本裡有 docker 的
# --format '{{ .Names }}'，也遇過專案拿同樣的大寫雙大括號寫法產 HTML——用語法比對兩者都會中。
# 骨架只會留下下面這幾個洞，列舉它們就抓得完，而且不可能誤傷別人的樣板。
# 範本新增佔位符時要同步這份清單（verify_bootstrap.py 會比對，漏了會 FAIL）。
PLACEHOLDER_NAMES = (
    'PROJECT_NAME', 'ONELINER', 'GH_OWNER', 'GH_REPO', 'GH_VISIBILITY', 'LANG',
    'TZ', 'TODAY', 'SECRETS', 'RUNTIME_DIRS', 'STACK_DIRS', 'VERIFY_TARGETS',
)
PLACEHOLDER_RE = re.compile(r'\{\{(?:' + '|'.join(PLACEHOLDER_NAMES) + r')\}\}')


def tracked(*globs):
    # -z 不能拿掉：git ls-files 預設 core.quotepath=true，會把非 ASCII 檔名輸出成加了
    # 雙引號的八進位跳脫（"\350\256\200..."）。那串原封不動包成 Path，開檔必炸——Windows
    # 是 OSError errno 22、macOS／Linux 是 FileNotFoundError，兩邊都是 traceback 而不是
    # FAIL，接手的人很容易判成「環境或 Python 版本問題」而跳過驗證，正好繞開這套骨架
    # 唯一的文檔關卡。2026-08-05 實際部署時踩到（中文檔名的專案會一直踩）。
    # -z 另外連「檔名含換行」也一起擋掉，比 -c core.quotepath=false 更完整。
    out = subprocess.run(['git', 'ls-files', '-z', *globs],
                         capture_output=True, text=True, encoding='utf-8').stdout
    return [pathlib.Path(p) for p in out.split('\0') if p]


def tracked_md():
    return tracked('*.md')


def split_missing(files):
    """→ (工作樹上有的, Git 還在追蹤、工作樹上卻沒有的)。

    檔案搬走或刪掉、還沒 stage 時就是這樣。照開會丟 FileNotFoundError，跟上面的非 ASCII 檔名
    一樣，看起來像環境壞了而不是檔案狀態沒整理好（2026-12-14）。
    """
    return [p for p in files if p.exists()], [p for p in files if not p.exists()]


FENCE_RE = re.compile(r'^\s*(```+|~~~+)')
TITLE_RE = re.compile(r'\s+["\'][^"\']*["\']\s*$')


def strip_code(text):
    """把圍欄區塊與行內 code span 換成空白（行號不變）。

    為什麼（2026-11-02）：文件裡的程式碼與範例常含 `[x](path)` 這種形狀，
    那不是連結、那個路徑也不該存在。照掃就會**把正確的文件報成死連結**，而「這支腳本的
    FAIL 可以無視」一旦被學會，真的死連結也跟著被無視——那比沒有這項檢查更糟。
    """
    out, fence = [], None
    for line in text.split('\n'):
        m = FENCE_RE.match(line)
        if fence is not None:
            out.append('')
            if m and line.strip().startswith(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            out.append('')
            continue
        out.append(re.sub(r'`[^`]*`', lambda s: ' ' * len(s.group(0)), line))
    return '\n'.join(out)


def link_target(raw):
    """從 `](...)` 裡取出真正的路徑：去掉 <>、去掉 "title"、去掉 anchor、解開 %20 這類編碼。

    `[x](path "title")` 舊版會拿 `path "title"` 去開檔，必然不存在——又一種假警報。
    """
    link = raw.strip()
    # 先去 title，再去 destination 的角括號；兩種合法寫法可以同時出現。
    link = TITLE_RE.sub('', link).strip()
    if link.startswith('<') and link.endswith('>'):
        link = link[1:-1].strip()
    # 先切 anchor 再解碼：檔名裡的 # 寫成 %23，反過來會被切斷。
    return unquote(link.split('#')[0]).strip()


def check_links(files):
    bad, total = [], 0
    for md in files:
        posix = md.as_posix()
        if any(posix == p or posix.startswith(p) for p in LINK_OK_PATHS):
            continue
        body = strip_code(md.read_text(encoding='utf-8'))
        for m in re.finditer(r'\[([^\]]*)\]\(([^)]+)\)', body):
            link = link_target(m.group(2))
            if not link or link.startswith(('http://', 'https://', 'mailto:')):
                continue
            total += 1
            if not (md.parent / link).resolve().exists():
                bad.append(f'{md.as_posix()} -> {link}')
    return total, bad


def check_stale(files):
    bad = []
    if not STALE_PATTERNS:
        return bad
    for md in files:
        posix = md.as_posix()
        if any(posix.startswith(p) or posix == p for p in STALE_OK_PATHS):
            continue
        for n, line in enumerate(md.read_text(encoding='utf-8').split('\n'), 1):
            for pat, why in STALE_PATTERNS:
                if pat in line and not any(ok in line for ok in STALE_OK):
                    bad.append(f'{posix}:{n}  「{pat}」（{why}）  {line.strip()[:70]}')
    return bad


def check_dates(files):
    bad = []
    for md in files:
        if not any(md.as_posix().startswith(d) for d in DATED_DIRS):
            continue
        head = '\n'.join(md.read_text(encoding='utf-8').split('\n')[:8])
        if '最後更新' not in head:
            bad.append(f'{md.as_posix()}  前 8 行沒有「最後更新：YYYY-MM-DD」')
    return bad


def check_placeholders(files):
    bad = []
    for md in files:
        posix = md.as_posix()
        if any(posix == p or posix.startswith(p) for p in PLACEHOLDER_OK_PATHS):
            continue
        for n, line in enumerate(md.read_text(encoding='utf-8').split('\n'), 1):
            for m in PLACEHOLDER_RE.finditer(line):
                bad.append(f'{posix}:{n}  「{m.group(0)}」  {line.strip()[:70]}')
    return bad


# 交棒後「工作中」欄位唯一合法的值。hook 與這支檢查器都只接受它，
# 不接受任何含「無」的字串（2026-11-02）。
FREE_MARK = '無（已交棒）'


def check_busy_field(files):
    # 第 6 項：HANDOFF.md 的「工作中」欄位必須在。這一欄是 handoff skill A2.5 判斷
    # 「同一條分支有沒有別人在做」的唯一依據，而它掉了不會有任何徵兆——下一棒
    # 只會看到一切正常然後接棒。不接受「沒寫就是沒人在做」：那和「忘了寫」分不開。
    found, bad = False, []
    for md in files:
        if md.as_posix() != 'HANDOFF.md':
            continue
        found = True
        text = md.read_text(encoding='utf-8')
        if '**工作中**' not in text:
            bad.append('HANDOFF.md  「Git 狀態」缺「- **工作中**：無（已交棒）」欄位'
                       '——跨機器誤接棒防呆靠它（見 handoff skill 的 A2.5／A5／B6）')
            continue
        # 2026-10-31 加：標記在「工作中」的時候必須帶工具欄
        # （`機器` ／ `工具` ／ `session 名`，最後一欄可選）。少了工具名，同一台機器換個
        # 工具就分不出是不是自己另一個視窗，而同機器通常就是同一個工作樹，
        # 兩個 agent 即時互相覆寫——比跨機器那個洞更貴。新格式少一欄不會壞掉，只會靜默
        # 退化回舊行為，而退化後的畫面跟「沒這個機制」一模一樣，所以要擋在這裡。
        # 判別子是 session 名裡的全形豎線：`機器` ／ `工具` 的第二欄不會有它，
        # `機器` ／ `session 名`（舊格式）的第二欄一定有。
        # 2026-11-02 改成精確比對。舊版用 `'無' in value` 判「已交棒」，
        # 於是標記寫著別台機器正在做、而 session 主題叫「修無效連結」，整個格式驗證就被
        # 跳過——兩支 hook 用同一個判準，所以同一個**正常的任務名稱**會讓它們印出錯誤的
        # 綠燈。現在只有正規化後完整等於「無（已交棒）」才算空閒，其餘一律驗欄位。
        # 同時擋「欄位重複」：hook 只讀第一列，重複的話判讀結果等於看運氣。
        rows = [(n, l) for n, l in enumerate(text.splitlines(), 1) if '**工作中**' in l]
        if len(rows) > 1:
            bad.append('HANDOFF.md:%s  有 %d 列「工作中」欄位——這一欄只能有一列，'
                       'hook 只會讀到第一列，其餘的靜默失效（B6 是覆寫，不要往下疊）'
                       % ('、'.join(str(n) for n, _ in rows), len(rows)))
        for num, line in rows:
            # 砍掉「，2026-… (+08) 開工」那段尾註，再去頭尾的半形／全形空白與反引號
            value = line.split('：', 1)[-1].split('，')[0].strip(' \t\u3000`').strip()
            if value == FREE_MARK:
                continue
            fields = [f.strip(' \t\u3000`').strip() for f in value.split('／')]
            if not fields[0]:
                bad.append(f'HANDOFF.md:{num}  「工作中」欄位有值、但解析不出機器欄'
                           f'（讀到：{value[:40]}）——交棒後要正好寫「{FREE_MARK}」，'
                           '開工時寫 `機器` ／ `工具` ／ `session 名`（第三欄可選）')
            elif len(fields) < 2 or not fields[1] or '｜' in fields[1]:
                bad.append(f'HANDOFF.md:{num}  「工作中」標記缺工具欄——格式是 '
                           '`機器` ／ `工具` ／ `session 名`（可選）。少了工具名，'
                           '同機器換工具的誤接棒就擋不住（見 handoff skill 的 A5）')
    return found, bad


def check_snapshot(files):
    """第 7 項：交接快照的結構（存在、必要欄位、必要章節、行數上限）。

    為什麼第 6 項不夠：它是「HANDOFF.md 有出現在輸入清單裡才驗」，
    所以**整份被刪掉或改名時，它回報乾淨**——而那一刀正好把跨機器誤接棒防呆連根拔掉，
    一聲不響。欄位唯一性、必要章節與 80 行這幾條是 skill B6 的規則，在 2026-11-02 之前
    只有骨架自己的 repo 在驗，使用者的專案拿不到。

    天花板：它驗結構，**不驗內容**。待辦是不是真的做完、快照寫得對不對，仍然只能靠 B6
    逐項核對；這一項全過不代表狀態正確。
    """
    bad = []
    target = [md for md in files if md.as_posix() == HANDOFF_FILE]
    if not target:
        return ['%s 不存在或沒被 git 追蹤——它是這套制度的核心檔，'
                '少了它 A2.5 的跨機器防呆與 B6 的交接快照都沒有依據'
                '（真的只想查文件請用 --docs-only）' % HANDOFF_FILE]
    text = target[0].read_text(encoding='utf-8')
    lines = text.splitlines()
    if len(lines) > HANDOFF_MAX_LINES:
        bad.append('%s 有 %d 行，超過 %d 行——它是當下快照，不是日誌（歷史查 Git；見 B6）'
                   % (HANDOFF_FILE, len(lines), HANDOFF_MAX_LINES))
    size = len(text.encode('utf-8'))
    if size > HANDOFF_MAX_BYTES:
        bad.append('%s 有 %d 位元組，超過 %d——它是當下快照，不是日誌（歷史查 Git；見 B6）'
                   % (HANDOFF_FILE, size, HANDOFF_MAX_BYTES))
    for label in HANDOFF_FIELDS:
        hits = re.findall(r'^- \*\*' + re.escape(label) + r'\*\*：(.+)$', text, re.M)
        if len(hits) != 1 or not hits[0].strip():
            bad.append('%s 的「%s」欄位要有且只有一列、而且非空（讀到 %d 列）'
                       % (HANDOFF_FILE, label, len(hits)))
    for heading in HANDOFF_SECTIONS:
        # 比對**開頭**而不是整行：標題後面加註記（`## 目前進度（2026-11-01）`）無害，
        # 真正的病是同一節出現兩次——那就是 B6 禁止的「往下疊成日誌」。2026-11-02 在
        # 六個專案上實跑時量到：整行相等會把加了日期後綴的那一份判成「缺章節」，
        # 訊息指著錯的方向，而同一份檔案真的有兩個同名章節。
        hits = re.findall(r'^## ' + re.escape(heading), text, re.M)
        if len(hits) == 0:
            bad.append('%s 缺少章節「## %s」（這一節放什麼見 docs/doc-guide.md 的 HANDOFF.md 一節）'
                       % (HANDOFF_FILE, heading))
        elif len(hits) > 1:
            bad.append('%s 有 %d 個「## %s」——它是當下快照，不要往下疊成日誌'
                       '（歷史查 Git；見 B6）' % (HANDOFF_FILE, len(hits), heading))
    return bad


def handoff_field(text, label):
    hits = re.findall(r'^- \*\*' + re.escape(label) + r'\*\*：(.+)$', text, re.M)
    return hits[0].split('，')[0].strip(' \t\u3000`').strip() if len(hits) == 1 else None


def handoff_refresh_problems(before, after):
    """交棒那一次提交：工作中改回「無（已交棒）」時，交接時間也要跟著改。

    2026-12-10 起共用規則 13 允許逐欄改成當下狀態、不必整份重寫；逐欄改最容易漏的是
    沒去動的欄位。這裡只守交接時間，其他欄位寫得對不對仍靠 B6 逐項核對。
    """
    if before is None or after is None:
        return []
    if handoff_field(after, '工作中') != FREE_MARK or handoff_field(before, '工作中') in (None, FREE_MARK):
        return []
    if handoff_field(after, '交接時間') == handoff_field(before, '交接時間'):
        return ['%s 這次是交棒（工作中改回「%s」），交接時間卻跟上一版一樣：'
                '逐欄核對時漏了，見共用規則 13' % (HANDOFF_FILE, FREE_MARK)]
    return []


def check_handoff_refreshed():
    def show(spec):
        p = subprocess.run(['git', 'show', spec], capture_output=True, text=True, encoding='utf-8')
        return p.stdout if p.returncode == 0 else None
    return handoff_refresh_problems(show('HEAD:' + HANDOFF_FILE), show(':' + HANDOFF_FILE))


def budget_problems(name, text, max_lines, max_bytes=None):
    bad = []
    lines = len(text.splitlines())
    if lines > max_lines:
        bad.append('%s %d 行，超過 %d 行' % (name, lines, max_lines))
    size = len(text.encode('utf-8'))
    if max_bytes is not None and size > max_bytes:
        bad.append('%s %d 位元組，超過 %d' % (name, size, max_bytes))
    return bad


def check_entry():
    """第 8 項：常態入口的行數、位元組與金鑰樣式字串。

    天花板：只量長度、只認幾種金鑰格式；入口該不該收某段內容（現況、規則、指引以外
    的東西要搬去參考檔）仍靠寫的人判斷。
    """
    bad = []
    texts = {}
    for name in (AGENTS_FILE, CLAUDE_FILE, HANDOFF_FILE):
        path = pathlib.Path(name)
        if path.is_file():
            texts[name] = path.read_text(encoding='utf-8')
        elif name != HANDOFF_FILE:   # HANDOFF.md 不在時第 7 項會報
            bad.append('%s 不存在——它是每個 session 的入口' % name)
    agents = texts.get(AGENTS_FILE)
    if agents is not None:
        bad += budget_problems(AGENTS_FILE + ' 全檔', agents, AGENTS_MAX_LINES, AGENTS_MAX_BYTES)
        if agents.count(SHARED_START) == 1 and agents.count(SHARED_END) == 1:
            a, b = agents.index(SHARED_START), agents.index(SHARED_END) + len(SHARED_END)
            bad += budget_problems(AGENTS_FILE + ' 的共用制度', agents[a:b],
                                   SHARED_MAX_LINES, SHARED_MAX_BYTES)
        else:
            bad.append('%s 找不到成對的共用制度標記，量不到它的預算' % AGENTS_FILE)
    if CLAUDE_FILE in texts:
        bad += budget_problems(CLAUDE_FILE, texts[CLAUDE_FILE], CLAUDE_MAX_LINES)
        if texts[CLAUDE_FILE].rstrip('\n') != CLAUDE_LINE:
            bad.append('%s 要恰好是 `%s` 一行：規則都寫在 %s，這個檔只由程式寫' % (CLAUDE_FILE, CLAUDE_LINE, AGENTS_FILE))
    for name, text in texts.items():
        for n, line in enumerate(text.split('\n'), 1):
            hit = SECRET_RE.search(line)
            if hit:
                bad.append('%s:%d 有金鑰樣式的字串（%s…）——入口每個 session 都會讀，祕密不能放這裡'
                           % (name, n, hit.group(0)[:8]))
    return bad


def heading_anchor(title):
    """GitHub 的標題錨點：小寫、去掉標點、空白換成連字號；中文字照留。"""
    return re.sub(r'[^\w\- ]', '', title.strip().lower()).replace(' ', '-')


def rule_items(agents):
    """「### 專用規則」一節裡的每一條（編號項目連同縮排的續行）；找不到這一節回 None。"""
    if agents.count(SHARED_END) == 1:
        agents = agents[agents.index(SHARED_END):]
    lines = strip_code(agents).split('\n')
    start = next((i for i, l in enumerate(lines) if l.strip() == RULE_SECTION), None)
    if start is None:
        return None
    items, current = [], None
    for line in lines[start + 1:]:
        if line.startswith('#'):
            break
        if re.match(r'\d+\. ', line):
            current = [line]
            items.append(current)
        elif current is not None and line.startswith(' '):
            current.append(line)
        else:
            current = None
    return items


def reason_anchors(text):
    """理由檔裡連得到的錨點：`<a id>` 與各級標題。"""
    return (set(re.findall(r'<a id="([^"]+)"', text))
            | {heading_anchor(m) for m in re.findall(r'(?m)^#{1,6} (.+)$', text)})


def check_reasons():
    """第 9 項：每條專用規則都連到理由檔裡找得到的錨點。

    天花板：只查連結與錨點在不在；理由寫得對不對、是不是這條規則的理由，靠寫的人。
    """
    path = pathlib.Path(AGENTS_FILE)
    if not path.is_file():
        return []   # 第 8 項會報入口不存在
    items = rule_items(path.read_text(encoding='utf-8'))
    if items is None:
        return ['%s 找不到「%s」一節——專用規則要放在這一節，才查得到理由連結'
                % (AGENTS_FILE, RULE_SECTION.lstrip('# '))]
    reasons = pathlib.Path(REASON_FILE)
    text = reasons.read_text(encoding='utf-8') if reasons.is_file() else ''
    anchors = reason_anchors(text)
    bad = []
    for item in items:
        head = re.match(r'(\d+)\.', item[0]).group(1)
        links = REASON_LINK_RE.findall('\n'.join(item))
        if not links:
            bad.append('專用規則 %s 沒有連到 %s 的理由連結：%s' % (head, REASON_FILE, item[0][:40]))
        for anchor in links:
            if anchor not in anchors:
                bad.append('專用規則 %s 的理由連結指不到 %s 裡的段落：#%s' % (head, REASON_FILE, anchor))
    return bad


def git_out(*args):
    r = subprocess.run(['git', *args], capture_output=True, text=True, encoding='utf-8')
    return r.stdout if r.returncode == 0 else None


def git_texts(names):
    """一次讀出多個「commit:路徑」的內容，沒有的是 None；讀不成回傳 None。逐個叫 git show 會隨歷史越來越慢。"""
    r = subprocess.run(['git', 'cat-file', '--batch'], input=''.join(n + '\n' for n in names).encode('utf-8'),
                       capture_output=True)
    texts, at = [], 0
    while r.returncode == 0 and at < len(r.stdout):
        end = r.stdout.index(b'\n', at)
        head, at = r.stdout[at:end], end + 1
        if head.endswith(b' missing'):
            texts.append(None)
            continue
        size = int(head.split()[-1])
        texts.append(r.stdout[at:at + size].decode('utf-8', 'replace').replace('\r\n', '\n').replace('\r', '\n'))
        at += size + 1
    return texts if r.returncode == 0 and len(texts) == len(names) else None


def rules_region(text):
    """專用規則與例外：共用制度結束標記之後，到「按需讀取」之前。"""
    if text is None:
        return ''
    a = text.find(SHARED_END)
    text = text[a + len(SHARED_END):] if a >= 0 else text
    ends = [text.find(h) for h in RULES_END if h in text]
    return text[:min(ends)] if ends else text


def check_history_pairs():
    """第 10 項 → (問題, 待核對的純文字校正, 沒查成的原因或 None)。

    天花板：只看同一個 commit 有沒有動歷史紀錄，不看那一筆寫得對不對；commit 訊息寫了
    「純文字校正」是不是真的沒改含義，要人看。還沒 commit 的改動等 commit 之後才查得到。
    """
    if git_out('rev-parse', '--is-shallow-repository') == 'true\n':
        return [], [], '淺層 clone 看不到完整歷史'
    if git_out('rev-parse', '--verify', '-q', 'HEAD') is None:
        return [], [], None          # 還沒有任何 commit，沒東西可查
    born = (git_out('log', '--diff-filter=A', '--format=%H', '--', HISTORY_FILE) or '').split()
    if not born:
        return [], [], None          # 歷史紀錄還沒進 Git，規則從它出現才開始算
    start = born[-1]
    commits = (git_out('log', '--no-merges', '--format=%H', 'HEAD', '--not', start + '^@', '--', AGENTS_FILE)
               or '').split()
    bad, noted = [], []
    for c in commits:
        files = (git_out('show', '--format=', '--name-only', c) or '').split('\n')
        if HISTORY_FILE in files:
            continue
        before = git_out('show', c + '^:' + AGENTS_FILE)
        after = git_out('show', c + ':' + AGENTS_FILE)
        if rules_region(before) == rules_region(after):
            continue
        subject = (git_out('log', '-1', '--format=%s', c) or '').strip()
        message = git_out('log', '-1', '--format=%B', c) or ''
        line = '%s %s' % (c[:7], subject[:50])
        (noted if TEXT_FIX_MARK in message else bad).append(line)
    return bad, noted, None


def plain_cell(cell):
    """表格欄去掉裝飾後的字：HTML 標籤、連結的網址、頭尾的標點、Markdown 記號與圖示（`~~R1~~ ✅` → R1）。"""
    cell = re.sub(r'<[^>]*>', '', cell)
    cell = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', cell)
    return re.sub(r'^[\W_]+|[\W_]+$', '', cell)


def roadmap_table(text):
    """讀取項目表，保留專案加的欄。支援「## 項目」下分多張子表（如依 ### 分組）。先檢查每列，再用 ID 集合查交接引用。"""
    ids, bad = set(), []
    required = ('ID', '項目', '狀態', '相依', '優先', '誰能動')
    lines = text.splitlines()
    start = next((i for i, line in enumerate(strip_code(text).splitlines()) if line.rstrip() == ROADMAP_ITEMS), None)
    if start is None:
        return ids, ['路線圖缺少項目段落']
    header, found_table = None, False
    for n, line in enumerate(lines[start + 1:], start + 2):
        if line.startswith('## '):
            break
        line = line.strip()
        if '|' not in line:
            header = None
            continue
        cells = [s.strip() for s in re.split(r'(?<!\\)\|', line.removeprefix('|').removesuffix('|'))]
        if header is None:
            found_table = True
            header = [plain_cell(c) for c in cells]
            for name in required:
                if header.count(name) != 1:
                    bad.append('項目表欄位「%s」缺少或重複' % name)
            continue
        if all(re.fullmatch(r':?-+:?', c) for c in cells):
            continue
        row = dict(zip(header, cells))
        if len(cells) != len(header) or any(not row.get(k) for k in required):
            bad.append('項目表第 %d 行欄位不齊' % n)
        cell = plain_cell(row.get('ID', ''))
        if not ROADMAP_ID_RE.fullmatch(cell):
            bad.append('項目表第 %d 行 ID 格式不符' % n)
        elif cell in ids:
            bad.append('項目表第 %d 行 ID 重複：%s' % (n, cell))
        else:
            ids.add(cell)
    if not found_table:
        bad.append('路線圖缺少項目表')
    return ids, bad


def handoff_unknown_ids(handoff, ids):
    """HANDOFF.md 提到、看起來是項目 ID（跟 roadmap 的 ID 同一個字首）卻不在項目表的。"""
    prefixes = sorted({ROADMAP_ID_RE.match(i).group(1) for i in ids}, key=len, reverse=True)
    if not prefixes:
        return []
    pattern = re.compile(r'(?<![A-Za-z0-9_./#-])((?:%s)\d+[a-z]?)(?![A-Za-z0-9_.-])' % '|'.join(map(re.escape, prefixes)))
    return sorted({m.group(1) for m in pattern.finditer(strip_code(handoff))} - ids)


def outside_regions(text):
    """去掉產生的區段（「<!-- X開始 … <!-- X結束 -->」）之後的文字，那些段落由範本管。"""
    return re.sub(r'(?s)<!-- (\S+?)開始.*?<!-- \1結束 -->', '', text)


def orphan_reasons(reasons, agents, decisions=''):
    """理由檔專案部分的 ### 段落，AGENTS.md 與決策文件都沒有連結指到它（`<a id>` 或標題錨點）。"""
    linked = set(REASON_LINK_RE.findall(agents)) | set(DECISION_LINK_RE.findall(strip_code(decisions)))
    bad, pending = [], set()
    for line in outside_regions(reasons).split('\n'):
        pending |= set(re.findall(r'<a id="([^"]+)"', line))
        if line.startswith('### '):
            title = line[4:].strip()
            if not ((pending | {heading_anchor(title)}) & linked):
                bad.append('%s 的「%s」沒有 %s 的規則連進來，也沒有 %s 的決策連進來：撤銷了就刪段並把理由搬進 %s'
                           % (REASON_FILE, title, AGENTS_FILE, DECISION_FILE, HISTORY_FILE))
            pending = set()
        elif line.strip() and not line.startswith('<a id='):
            pending = set() if line.startswith('#') else pending
    return bad


def decision_problems(decisions, reasons):
    """決策文件每一則（「生效中的決策」底下的 ###）：四欄齊全，「為什麼」連得到理由檔的段落。

    天花板：不查是否符合收錄門檻、是否還有效、有沒有跟別的文件重複。
    """
    entries, inside = [], False
    for line in strip_code(decisions).split('\n'):
        if line.startswith('## '):
            inside = line.rstrip() == DECISION_SECTION
        elif inside and line.startswith('### '):
            entries.append((line[4:].strip(), []))
        elif inside and entries:
            entries[-1][1].append(line)
    bad, anchors = [], reason_anchors(reasons)
    for title, body in entries:
        fields = {m[1]: m[2] for m in (re.match(r'- \*\*([^*]+)\*\*：\s*(.*)$', l) for l in body) if m}
        for name in DECISION_FIELDS:
            if not fields.get(name, '').strip():
                bad.append('%s 的「%s」缺「%s」一欄' % (DECISION_FILE, title, name))
        links = DECISION_LINK_RE.findall(fields.get('為什麼', ''))
        if fields.get('為什麼', '').strip() and not links:
            bad.append('%s 的「%s」沒有連到 %s 的理由' % (DECISION_FILE, title, REASON_FILE))
        for anchor in links:
            if anchor not in anchors:
                bad.append('%s 的「%s」理由連結指不到 %s 裡的段落：#%s' % (DECISION_FILE, title, REASON_FILE, anchor))
    return bad


def history_entries(text):
    """歷史紀錄每一筆（「- **」開頭的行），去掉「狀態：」以後的字：舊筆只能改狀態。"""
    return [re.sub(r'狀態：.*$', '', l).rstrip() for l in (text or '').split('\n') if l.startswith('- **')]


def check_history_edits():
    """→ (問題, 沒查成的原因或 None)：改了歷史紀錄舊筆「狀態」以外內容的 commit。"""
    if git_out('rev-parse', '--is-shallow-repository') == 'true\n':
        return [], '淺層 clone 看不到完整歷史'
    if git_out('rev-parse', '--verify', '-q', 'HEAD') is None:
        return [], None
    bad = []
    ok = set(globals().get('HISTORY_EDIT_OK', ()))
    commits = [c for c in (git_out('log', '--no-merges', '--format=%H', 'HEAD', '--', HISTORY_FILE) or '').split()
               if c not in ok]
    texts = git_texts([c + mark + HISTORY_FILE for c in commits for mark in ('^:', ':')])
    if texts is None:
        return [], 'git cat-file 沒有讀出歷史紀錄的舊版本'
    for c, before, after in zip(commits, texts[::2], texts[1::2]):
        if before is None:
            continue
        after = set(history_entries(after))
        lost = [e for e in history_entries(before) if e not in after]
        if lost:
            subject = (git_out('log', '-1', '--format=%s', c) or '').strip()
            bad.append('%s %s 改了舊筆：%s' % (c[:7], subject[:40], lost[0][:40]))
    return bad, None


def check_documents():
    """第 13 項 → (問題, 沒查成的原因清單)：協作文件之間。

    天花板：ID 只認跟項目表同字首的字樣；理由段落只看有沒有規則或決策連進來，不看理由還成不成立；
    歷史紀錄只看舊筆的文字有沒有變，不看新筆寫得對不對。
    """
    bad, skipped = [], []
    texts = {n: pathlib.Path(n).read_text(encoding='utf-8')
             for n in (HANDOFF_FILE, ROADMAP_FILE, REASON_FILE, AGENTS_FILE, DECISION_FILE)
             if pathlib.Path(n).is_file()}
    if ROADMAP_FILE in texts:
        ids, errors = roadmap_table(texts[ROADMAP_FILE])
        bad.extend(errors)
        for i in handoff_unknown_ids(texts.get(HANDOFF_FILE, ''), ids):
            bad.append('%s 提到項目 %s，%s 的項目表沒有這個 ID' % (HANDOFF_FILE, i, ROADMAP_FILE))
    if REASON_FILE in texts and AGENTS_FILE in texts:
        bad += orphan_reasons(texts[REASON_FILE], texts[AGENTS_FILE], texts.get(DECISION_FILE, ''))
    if DECISION_FILE in texts:
        bad += decision_problems(texts[DECISION_FILE], texts.get(REASON_FILE, ''))
    edits, why = check_history_edits()
    bad += edits
    if why:
        skipped.append('歷史紀錄舊筆：' + why)
    return bad, skipped


def mentions(path, text):
    """path 在 text 裡以完整路徑出現（前後不接其他路徑字元），`docs/` 不算出現在 `docs/roadmap.md` 裡。"""
    # 邊界只認 ASCII 路徑字元：中文緊貼著路徑（「放在docs/x.md」）也算提到。
    return re.search(r'(?<![A-Za-z0-9_./-])' + re.escape(path) + r'(?![A-Za-z0-9_.-])', text) is not None


def check_structure(files):
    """第 11 項：必備路徑、段落標題、孤兒文件、專案本體表的路徑。

    天花板：只查在不在。條件式文件的條件（有沒有對外發版、有沒有符合門檻的決策）程式看不出來，
    只在它存在時查段落標題；
    文件內容對不對、索引那一列寫得清不清楚，靠寫的人。
    """
    bad = []
    for rel in REQUIRED_PATHS:
        if not pathlib.Path(rel).exists():
            bad.append('缺必備的 %s（共用結構要每個專案都有）' % rel)
    for rel, heads in {**REQUIRED_HEADINGS, **CONDITIONAL_DOCS}.items():
        path = pathlib.Path(rel)
        if not path.is_file():
            continue          # 必備的上面已經報缺檔；條件式的沒有就不查
        have = {l.rstrip() for l in strip_code(path.read_text(encoding='utf-8')).split('\n')}
        for head in heads:
            if not any(h in have for h in head.split('|')):
                bad.append('%s 缺段落標題「%s」' % (rel, head.replace('|', '」或「')))
    arch = pathlib.Path(ARCH_FILE)
    if not arch.is_file():
        return bad
    text = arch.read_text(encoding='utf-8')
    lines = text.split('\n')
    start = next((i for i, l in enumerate(lines) if l.strip() == INDEX_SECTION), None)
    index = []
    for line in lines[start + 1:] if start is not None else []:
        if line.startswith('## '):
            break
        index.append(line)
    index = '\n'.join(index)
    for md in files:
        rel = md.as_posix()
        if rel == ARCH_FILE or 'archive/' in ('/' + rel):
            continue
        # 所在資料夾也算：兩層以上的資料夾寫在哪都算；`docs/` 這種一層的到處都提到，只有寫在查找索引才算。
        parents = [rel.rsplit('/', k)[0] + '/' for k in range(1, rel.count('/') + 1)]
        if not mentions(rel, text) and not any(mentions(d, text if d.count('/') > 1 else index) for d in parents):
            bad.append('%s 沒出現在 %s（查找索引或共用結構段）——找不到的文件跟不存在一樣' % (rel, ARCH_FILE))
    start = next((i for i, l in enumerate(lines) if l.strip() == BODY_SECTION), None)
    if start is not None:
        for line in lines[start + 1:]:
            if line.startswith('## '):
                break
            cells = line.strip().strip('|').split('|')
            if not line.lstrip().startswith('|') or not cells or cells[0].strip().startswith('<'):
                continue          # 不是表格列，或是範本給的「<…>」待填列
            for raw in re.findall(r'`([^`]+)`', cells[0]):
                target = raw.strip().rstrip('/')
                if not target or any(c in target for c in '*?<>{}') or ' ' in target:
                    continue
                if not pathlib.Path(target).exists():
                    bad.append('%s「專案本體」列了 %s，但它不存在' % (ARCH_FILE, raw.strip()))
    return bad + guide_problems(files)


def guide_problems(files):
    """第 11 項的文件指南部分：專案自己的 `docs/` 文件在「專案文件」有一節，每節有必寫的四欄。

    天花板：只查有沒有那一節、四欄的標籤在不在，不查寫得對不對。
    """
    path = pathlib.Path(GUIDE_FILE)
    if not path.is_file():
        return []          # 缺檔由必備路徑報
    lines = path.read_text(encoding='utf-8').split('\n')     # 標題是 code 寫的路徑，不能先剝掉 code
    start = next((i for i, l in enumerate(lines) if l.strip() == GUIDE_SECTION), None)
    if start is None:
        return []          # 缺標題由段落標題報
    blocks, current = {}, None
    for line in lines[start + 1:]:
        if line.startswith('## '):
            break
        head = re.match(r'^###\s+`([^`]+)`', line)
        if head:
            current = head[1].strip().rstrip('/')
            blocks[current] = ''
        elif current is not None:
            blocks[current] += line + '\n'
    bad = ['%s「專案文件」的 %s 缺「%s」一欄' % (GUIDE_FILE, rel, col.strip('*'))
           for rel, body in blocks.items() for col in GUIDE_MUST if col not in body]
    for md in files:
        rel = md.as_posix()
        if not rel.startswith('docs/') or rel in REQUIRED_PATHS or 'archive/' in ('/' + rel):
            continue
        if any(rel == c or (c.endswith('/') and rel.startswith(c)) for c in CONDITIONAL_DOCS):
            continue          # 條件式文件的規定在共用區段，不必另寫一節
        if not any(rel == b or rel.startswith(b + '/') for b in blocks):
            bad.append('%s 是專案自己的文件，%s「專案文件」沒有它的一節' % (rel, GUIDE_FILE))
    return bad


def frontmatter(text):
    """SKILL.md 開頭 `---` 之間的 `鍵: 值`（只認單行值）與其後的內文；沒有 frontmatter 回 (None, text)。"""
    lines = text.split('\n')
    if not lines or lines[0].strip() != '---':
        return None, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == '---'), None)
    if end is None:
        return None, text
    keys = {}
    for line in lines[1:end]:
        m = re.match(r'([A-Za-z_-]+):\s*(.*)$', line)
        if m:
            keys[m.group(1)] = m.group(2).strip().strip('"\'')
    return keys, '\n'.join(lines[end + 1:])


def pointer_problems(pointer, keys_auth, target):
    """一份指標：name、description 跟權威版相同，內文只放權威版連結與一句勿複製的提醒。"""
    bad = []
    rel = pointer.as_posix()
    keys, body = frontmatter(pointer.read_text(encoding='utf-8'))
    keys = keys or {}
    for key in ('name', 'description'):
        if keys.get(key) != keys_auth.get(key):
            bad.append('%s 的 %s 跟權威版 %s 不同' % (rel, key, target))
    link = '../../../' + target
    content = [line.strip() for line in body.splitlines() if line.strip()
               and not line.startswith('<!-- source: ') and line != '# 本檔只是指標，請讀權威版']
    if not any('](' + link + ')' in line for line in content):
        bad.append('%s 沒連到權威版 %s' % (rel, target))
    if any(l.startswith('## ') for l in strip_code(body).split('\n')):
        bad.append('%s 是指標卻有段落標題——內容只寫在權威版' % rel)
    elif (len(content) != 2 or not re.fullmatch(
            r'(?:\*\*權威版：)?\[[^\]]+\]\(' + re.escape(link) + r'\)(?:\*\*)?', content[0])
          or not re.fullmatch(r'[^。！？]*(?:勿|不要|禁止)[^。！？]*複製[^。！？]*(?:改|寫|更新)[^。！？]*權威版[。！]?', content[1])):
        bad.append('%s 指標只放權威版連結與一句勿複製、直接改權威版的提醒' % rel)
    return bad


def check_recipes():
    """第 12 項：操作食譜與指標的格式。

    天花板：只查格式。步驟還對不對、坑寫全沒有、有沒有把規則寫進來、description 會不會被觸發，靠寫的人。
    """
    bad = []
    recipes = {}                     # 名稱 → (權威版 frontmatter, 權威版路徑)
    for name in SHARED_SKILLS:       # 範本管的 skill 不套食譜格式，只記下 frontmatter 給指標比對
        entry = pathlib.Path(SHARED_SKILL_DIR, name, 'SKILL.md')
        if entry.is_file():
            recipes[name] = (frontmatter(entry.read_text(encoding='utf-8'))[0] or {}, entry.as_posix())
    pointers = []                    # (指標檔, 名稱)
    root = pathlib.Path(RECIPE_DIR)
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir():
            continue
        entry = folder / 'SKILL.md'
        rel = entry.as_posix()
        # 範本管的 skill 只在 .bootstrap/ 有權威版時才當指標；還沒升級的舊專案那裡是整份，照食譜查。
        if folder.name in SHARED_SKILLS and folder.name in recipes:
            if entry.is_file():
                pointers.append((entry, folder.name))
            continue
        if not entry.is_file():
            bad.append('%s/ 沒有 SKILL.md（食譜的入口）' % folder.as_posix())
            continue
        text = entry.read_text(encoding='utf-8')
        keys, _ = frontmatter(text)
        recipes[folder.name] = (keys or {}, rel)
        if keys is None:
            bad.append('%s 開頭沒有 `---` 圍起的 frontmatter' % rel)
        else:
            for key in ('name', 'description'):
                if not keys.get(key):
                    bad.append('%s 的 frontmatter 缺 %s' % (rel, key))
            if keys.get('name') and keys['name'] != folder.name:
                bad.append('%s 的 name 是 %s，跟目錄名 %s 不同' % (rel, keys['name'], folder.name))
        if len(text) > RECIPE_MAX_CHARS:
            bad.append('%s 有 %d 字元，超過入口上限 %d（拆子檔，入口只留摘要）' % (rel, len(text), RECIPE_MAX_CHARS))
        have = set()
        for md in sorted(folder.glob('*.md')):
            have |= {l.rstrip() for l in strip_code(md.read_text(encoding='utf-8')).split('\n')}
        for head in RECIPE_HEADINGS:
            if head not in have:
                bad.append('%s 缺段落「%s」（入口或同目錄子檔都沒有）' % (rel, head))
    proot = pathlib.Path(RECIPE_POINTER_DIR)
    for folder in sorted(proot.iterdir()) if proot.is_dir() else []:
        pointer = folder / 'SKILL.md'
        if folder.is_dir() and pointer.is_file():
            pointers.append((pointer, folder.name))
    for pointer, name in pointers:
        if name not in recipes:
            home = SHARED_SKILL_DIR if name in SHARED_SKILLS else RECIPE_DIR
            bad.append('%s 是指標，但權威版 %s/%s/SKILL.md 不存在' % (pointer.as_posix(), home, name))
            continue
        bad.extend(pointer_problems(pointer, *recipes[name]))
    return bad

FILL_LATER = '<部署後填'
# handoff skill 與指標裡的「<部署後填>」是在教怎麼填，不是待填的洞。
FILL_LATER_SKIP = ('.claude/', '.agents/', '.bootstrap/')


def check_fill_later(files):
    """第 5 項的提醒：還留著的「<部署後填…>」。反引號裡的是在談這個記號，不算。"""
    hits = []
    for md in files:
        posix = md.as_posix()
        if posix.startswith(FILL_LATER_SKIP):
            continue
        for n, line in enumerate(md.read_text(encoding='utf-8').split('\n'), 1):
            if FILL_LATER in re.sub(r'`[^`]*`', '', line):
                hits.append(f'{posix}:{n}  {line.strip()[:70]}')
    return hits


def check_counts(files):
    bad = []
    for md in files:
        for n, line in enumerate(md.read_text(encoding='utf-8').split('\n'), 1):
            if line.lstrip().startswith('>') and '最後更新' in line:
                continue
            m = COUNT_RE.search(line)
            if m and any(w in line for w in COUNT_CONTEXT):
                bad.append(f'{md.as_posix()}:{n}  「{m.group(0)}」 {line.strip()[:70]}')
    return bad


# build_kit.py 依 owners.json 重生。只比對範本管理的部分，個別專案不用保存範本。
MANAGED = {
  ".agents/hooks.json": {
    "whole": "76f915fff118d3de7d806875470e3e98ab8d6b704e9be50f6b810db71474d8dd"
  },
  ".agents/skills/handoff/SKILL.md": {
    "whole": "0fd33fbf8b1fa23d1808d5947f4902b017eb11ef3af001169a1c511bb8793cc4"
  },
  ".agents/skills/self-check/SKILL.md": {
    "whole": "62988a26c1df8dc78f3b850fab7defdb044b1953018e7630b541525f9bee322b"
  },
  ".bootstrap/handoff.py": {
    "whole": "20d802965542cdf4b748e5183d90823d01a21c2b0cf97b7fe1efa993e29336d3"
  },
  ".bootstrap/handoff/SKILL.md": {
    "whole": "66026cf357f1c59279dcc66e5fdf10feacd2c1ded91f684c913bb0f8b89bd0fa"
  },
  ".bootstrap/handoff/env.md": {
    "whole": "f226c92e64d160af8c1b4545540706f439179472328287cf9b8f535baa627657"
  },
  ".bootstrap/handoff/mode-0.md": {
    "whole": "397b07c0e414b154ffb4889ba7dd4d32333cfd0fe43ae3b1f6fc302f0d672957"
  },
  ".bootstrap/handoff/mode-a-stop.md": {
    "whole": "d4eb993482bb776f3e660bda52a26d4f0b9fb8aa28e43e463d0fa76788209117"
  },
  ".bootstrap/handoff/mode-a.md": {
    "whole": "685e3c02d985046355da1b59b4c9f819659e3d9db23701761874e06bb2fd35e2"
  },
  ".bootstrap/handoff/mode-b.md": {
    "whole": "778822278776dc5a94c56f51d3d3e85b5e0c61b8bb062de7375bc677a56dd53b"
  },
  ".bootstrap/handoff_turn.py": {
    "whole": "1824c03dc8119b7051474de24274d9a5a4d8cf42e0741f94030d53b48532a4d0"
  },
  ".bootstrap/hooks/ag-wrap.sh": {
    "whole": "e985b79f397c42c551f2a5d746db2287c769f70e443f4ad250f8c621e6ed5ffb"
  },
  ".bootstrap/hooks/codex-hook.cmd": {
    "whole": "536bf0f8d5b439cc96da54eb24387a1c6cfb79f9b21d5e204fda705523a2fcad"
  },
  ".bootstrap/hooks/git-freshness.sh": {
    "whole": "6c91247801f06f91f0accd7aa57fc8fa441aff191a61eff930003da3274b8ec2"
  },
  ".bootstrap/hooks/handoff-turn.sh": {
    "whole": "d40590adf9eb22de5d33aa1e1ccf80e273c8dff1cb56d55392a775fe42cf472e"
  },
  ".bootstrap/hooks/pre-push-handoff.sh": {
    "whole": "4ae9fd86fef0d9f9b1fefee5ba65ae35c6b28ce33a3c536355e1b2554bf6d7c2"
  },
  ".bootstrap/self-check/SKILL.md": {
    "whole": "d59e135ba632e85010a254f42c526d1dd3b71ea321014299f90be6f2215a5089"
  },
  ".bootstrap/self-check/report.tmpl": {
    "whole": "9ad07ce9d687d9ea2ed22d768bb5e07106b6065575bc406dab25e9c1ca43df63"
  },
  ".claude/settings.json": {
    "keys": [
      "hooks",
      "permissions.deny"
    ],
    "parts": {
      "hooks.PostToolUse": [
        "7658b9293cc48fe4a73d6dd0ab2cf75c4db285394ed23f015eb7e127b62ccb64"
      ],
      "hooks.PreToolUse": [
        "320b1a0ee1b1b242c20b5b7024a8019b1202ac450b654436b608eb4d100f33b1",
        "7658b9293cc48fe4a73d6dd0ab2cf75c4db285394ed23f015eb7e127b62ccb64"
      ],
      "hooks.SessionStart": [
        "f622bde8fc49ebdd3fff4ba8711dcb5647c6c9b8f6ddf8b14c4bd06c83847cb2"
      ],
      "hooks.UserPromptSubmit": [
        "999e151208fa27c91a47844bad3514fd9fd994d86d046a5a4c0bd0f0a529e486"
      ],
      "permissions.deny": [
        "1360bf267715e5649d28c4f3bc109c9827aff260f5f35affede31eb3ac60ea69",
        "c722f3539ffcdfc3488ad8dd572c07dab8f0edeb70ba286845b47834c560591c",
        "3a457dc4f1d16e68ef0b6fbcdcc8c068413c6b76230136483c5c051cab583370",
        "acc499aa86336b58ea94e5d9ead338816d4736a24d2b49230c6033c6e20a120a",
        "350d5f527a917b0af99c3383cbdd56972005aeb5c0d4873408b1167b335cd26d",
        "70ef3dc6d983336045eaaea36e28933cc4300e90a59d6882f6681fb799327d66",
        "ef56d71bb25fc8592e3d04da1d434919afc980545eaa28ed6334d86d4cb9da90",
        "369baf40dcac50ac4f88658e4e76209ff19b6dfb7dfef074f3b0724614bc1af7",
        "ba74ff6900af360174302572ba7d5c6e1c051ddb7a901498edb85478aacee68c",
        "0adf9cc24556275870869518eec49eed75ecac39d34f77dcd840eada1eafe393",
        "14866f3f9f5b2f377dfcededc3f7ba9a79b15ea96eaadcbe39bd71da77b9662c",
        "ddee424d5af11c163b68ccc116da82507b61ac7e40da61b65d2e6316f5f94a15",
        "16f0969f96b8b314b637e15efd96234908bf090a1a03cf5b469af15c5f4a2ec3",
        "920eb60dbb43dbe9cd410af608312702cb650a530a7e7e4b73ef6fe3e50b8499",
        "19adfd3ebfbb103d9d1eacda1a94729be48396ae067cfa54e9c7ea2f26892436",
        "9a2fc3f8b8650c2b710a719c1ec3fa105cfd55dad33f3bdd4a4194a1a3225029",
        "f2645a67998fee7d58b6e9e0f64713ea117a75fd5ee594d73b2ae450ea17be84",
        "7f08b37e1d23e11f1e9d7e69202b29f55f18e790a3d173a506eb8ed740f17ee8",
        "5d239c8607e9abad81e8ec91ae6774452995e2ab6cf1a13a933c5906e56b7ffd",
        "3ff10a7eff09855dd8c605100d00f47b3cef0c487477a7bc9fcf3362dc6925cf",
        "e788c701ddb97c73fb6b8135a00e6f7400ef062bcbe1c136c0d08d2f7d7592ef",
        "9fb56eeb867166dc65954449575b8488fbc8b5a35045909785c0f871a7ce9fa9",
        "a821acd5de461f36ea8ea77c55ef882818c5eaedb1eefadc1c91a00ccce1adfe",
        "1df3ef1087e3be797583d26f2429b0ac0418e0751f8418b575d7a78d4b704960",
        "982d047defcab869c89058a8f2ab7bb87a09267c08d6d649b10d8115b7f15bef",
        "33195155e9e909338d211ea2a1d4e9899dda69ed20ba484540adb752b1bf5afb",
        "9479c192848f2ac23d2451944c443cf3f17c71f9c3d7ce26af07de667c82fb90",
        "6697146fecd89a0f9da7572c366e9ab25d298bba637aa122eb1c05f29632051a",
        "dee95f0196243466cb95dba928ff0ddefdf3ab177f842eb3529b6af2e345c5d9",
        "26d711766b3b2fbb877787225e4a8d83a3fa9808004af5d49d7f2775252116f5",
        "9eda1d97d0e91738abb97dfd46b9f7e59242d703ae88550356a7bdca8fb9a23d",
        "80e8ef9cd19396375d9aa334a610a0bf559e46f4be8e899cb27451c3e33a798c",
        "e02ae417001bb7d93f71a48766eb7fd3c7a4e7fd074c6c800cef7e43f0a91f40",
        "c750ab81f72f706649e979421f8d39989e502dbd473e8b17d9c35c843026d173",
        "25b0c36f88e0699eb710e88c4b420a300a61e31f9e91e159a9725bae982e8645",
        "ea22c6523efc8f366cd6d24b1f5a4248a61b2c0d9d5b3a233ebf1111e7175f4a",
        "1f1bd76d5ecb94c32714d1b79609373105565a5b19af3895971a7fdd4311dedf",
        "3f325bd24dc4e94aa5021b87ce5ef64f79a585ea706cf94cd34fac399171d5f7",
        "d815aea8c919fc1eaba184c078a1da84c7b6db81675ab3136df7e86505378861",
        "fd1910de77163f1c87bee1ad402760fd97fba540f0dd8e98667c2617fa0a56ae",
        "a115e0202e86ff3917346fe7d53486f9cd77b3ad9e175bea75189017f6a9d3ef",
        "f6503d2471d500f9067b523df304c906548a2b77d9cfa72ed1c8d7978b9db8b6",
        "4cb646a33ac60fdc564676a75cb7f7ba2b806682a165968ac31470c3c507f7e1",
        "0c003ec2f8793927fbfd6bb97ff37d75d692a8900f9ef2d6bd3210000923ec5c",
        "5616d4993da267c11e5487a3ef9235fe863d2f605b32a6785bdbd30ab834902c",
        "595fe4158397309600af5af8acb5e8413a71ab32dd9c20b827af5af268ef18bc",
        "bcc611d883bbc8e1ee3c5728b3ba7662d82cfb59f38fdfcfaa4dcc2c62122ad1",
        "6205fb1e1dcc0b3f2d5c52ec372008c18b772cae9f1e2afa4a7e2a934647af82",
        "ca5026020cd89775b85f1713989ff4d284593de5784b7b441be2a3f8ab06e0e9",
        "3e5ac080515ad407b80cf02ecf859caf1bfe0a990dc821aa4e12ba19eb56c3f5",
        "7588bd15ac97dac71ff56b6d10fbec2b59ada23d89696ad5d2d73deece6c825d",
        "602e935e664cbdc81399be4067c0e0290112026ceb3a15d716eadd9d28128169"
      ]
    }
  },
  ".claude/skills/handoff/SKILL.md": {
    "whole": "0fd33fbf8b1fa23d1808d5947f4902b017eb11ef3af001169a1c511bb8793cc4"
  },
  ".claude/skills/self-check/SKILL.md": {
    "whole": "62988a26c1df8dc78f3b850fab7defdb044b1953018e7630b541525f9bee322b"
  },
  ".codex/hooks.json": {
    "keys": [
      "hooks"
    ],
    "parts": {
      "hooks.PreToolUse": [
        "098c2314de00672df233f7682d5d1efb6f3d103275b68fb3546e1b162fd7df28"
      ],
      "hooks.SessionStart": [
        "a796b5634cf98139f9ae77e8534343c3a18bb2238c2a338c872c7bd956671bf6"
      ],
      "hooks.UserPromptSubmit": [
        "ac4f03e09d06efcad803da69c836d018ec9b68db026b376a858f9ad6b9e18ebd"
      ]
    }
  },
  ".codex/rules/handoff.rules": {
    "whole": "563889da3fba71ea5dedd9a11fe1d73a8d5733583d08b49e61978e657bc73f5e"
  },
  ".gitattributes": {
    "regions": {
      "換行規則": "43b6cb33fc8260fc6074609771d800cd004a4e2e4b553c1902bed5d7eeb258ea"
    }
  },
  ".gitignore": {
    "regions": {
      "祕密與本機檔": "3ee5bbda993289a60ba067ea6ab42473cee15d7428a4c566d39cd75021108951"
    }
  },
  "AGENTS.md": {
    "regions": {
      "共用制度": "9f64a8118c77fac4371294cb49e4c297aed854b8280fce14d44fab0225d601e9",
      "按需讀取": "3aa84aaec0b8aec0b39de2f7f532d3de3323f45ef71308f9434812811cbabdb7"
    }
  },
  "ARCHITECTURE.md": {
    "regions": {
      "共用結構": "d67eea06897a9b336d19ff9133718a73aae71120da9173327f5ffd29f866192f"
    }
  },
  "CLAUDE.md": {
    "whole": "7c8dfd6a66ffe34e39388343ff3e5eb20d74ed59a6455ee7c8b062ed7b1ce404"
  },
  "README.md": {
    "regions": {
      "協作方式": "4d30390598ba181b238effb532c229963b3aa94b91a4bb8caaeac84f9af5b1b4"
    }
  },
  "docs/doc-guide.md": {
    "regions": {
      "共用文件規定": "4eb2629cc2699ad549bdf748e26ce28308967757dc87ecd4556c54a4351e2717"
    }
  },
  "docs/glossary.md": {
    "regions": {
      "共用名詞": "b01c946dc275d3849361caeff44f9e4bd662c26fbd6500ae9272d7f982969fa6",
      "檔頭": "a0ba29ce465f7846fdfff394e9cc41ffa52c5bbd0e2428e7e0b8330148f757e4"
    }
  },
  "docs/history.md": {
    "regions": {
      "檔頭": "c41fa676e3651e57b6311ebe88e6d75882f52367d38c95dcca2e14baf6632b31"
    }
  },
  "docs/rationale.md": {
    "regions": {
      "共用規則的理由": "dd351338a6cdbb845e6083dc7a7ee1566446d0e7853dd432145c0bded10f3a02",
      "檔頭": "cbe80784b5448feb94f908a5fffefab7c5f7cee6ff0ab7395ce45d4b00c1bc80"
    }
  },
  "docs/roadmap.md": {
    "regions": {
      "檔頭": "6257d2a8b2d8b831f3ea4e35a62e9923f4dfc1eebfb78f17a7c5ebba83b0d63a"
    }
  }
}


def fingerprint(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def region_text(text, name):
    lines = text.splitlines()
    prefix = '<!-- ' if any(line.startswith('<!-- ' + name + '開始') for line in lines) else '# '
    starts = [i for i, line in enumerate(lines) if line.startswith(prefix + name + '開始 ')]
    end = prefix + name + '結束' + (' -->' if prefix == '<!-- ' else '')
    if len(starts) != 1 or lines.count(end) != 1 or lines.index(end) <= starts[0]:
        raise ValueError('區段標記缺失、重複或順序有誤：' + name)
    return '\n'.join(lines[starts[0]:lines.index(end) + 1])


def wiring_parts(text, keys):
    """以事件、分組條件和處理器為單位。允許專案另加接線與禁止條目。"""
    data = json.loads(text)
    parts = {}
    for key in keys:
        value = data
        for field in key.split('.'):
            value = value[field]
        if key == 'hooks':
            for event, groups in value.items():
                for group in groups:
                    for handler in group['hooks']:
                        parts.setdefault('hooks.' + event, []).append(
                            fingerprint([group.get('matcher'), handler]))
        elif key == 'permissions.deny' and isinstance(value, list):
            parts[key] = [fingerprint(item) for item in value]
        else:
            raise ValueError('設定鍵格式不符：' + key)
    return parts


def managed_problems():
    bad = []
    for rel, spec in MANAGED.items():
        path = pathlib.Path(rel)
        if not path.is_file():
            continue  # 缺檔由第 11 項列出
        try:
            text = path.read_text(encoding='utf-8')
            if 'whole' in spec and fingerprint(text) != spec['whole']:
                bad.append(rel + ' 與部署範本不同')
            for name, expected in spec.get('regions', {}).items():
                if fingerprint(region_text(text, name)) != expected:
                    bad.append('%s 的「%s」與部署範本不同' % (rel, name))
            if 'keys' in spec:
                current = wiring_parts(text, spec['keys'])
                for key, expected in spec['parts'].items():
                    if any(current.get(key, []).count(item) != 1 for item in expected):
                        bad.append('%s 的 %s 缺少、重複或改動了共用設定' % (rel, key))
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
            bad.append('%s 無法核對共用內容：%s' % (rel, exc))
    return bad


def reference_problems(files):
    """只查共用協作文件，避免誤報專案自己的其他文件與範例。

    只認不會跟專案用語撞到的寫法：範本說明或部署包的章節、帶版本前綴的決策或需求編號。
    單獨的 Q 加數字、「見」加章節號可能是專案自己的待決事項、章節或術語（例如模型量化等級），不擋；
    共用內容本身由建置時的範本檢查與上面的共用摘要把關。
    """
    pattern = re.compile(r'(?:範本說明|部署包)\s*第?\s*\d+(?:\.\d+)*\s*節'
                         r'|(?<![A-Za-z0-9_])v\d+\s*[QFD]\d+(?![A-Za-z0-9_])')
    return ['%s:%d 引用未部署的範本章節或決策編號：%s' % (path, n, match.group())
            for path in files if path.as_posix() in REQUIRED_PATHS or path.as_posix() == DECISION_FILE
            for n, line in enumerate(strip_code(path.read_text(encoding='utf-8')).splitlines(), 1)
            if (match := pattern.search(line))]


def required_index_problems():
    """Git 的 stage 0 一般檔案才會跟著下一次提交到別台機器。"""
    listing = git_out('ls-files', '--stage', '-z', '--', *REQUIRED_PATHS)
    if listing is None:
        return ['無法讀取 Git 暫存區']
    regular = set()
    for entry in listing.split('\0'):
        if entry:
            meta, path = entry.split('\t', 1)
            mode, _, stage = meta.split()
            if stage == '0' and mode in ('100644', '100755'):
                regular.add(path)
    return [rel for rel in REQUIRED_PATHS if rel not in regular or
            not pathlib.Path(rel).is_file() or pathlib.Path(rel).is_symlink()]


def check_staged_consistency():
    """本次文件／檢查器不得部分 stage，才能用工作樹檢查證明提交內容。"""
    def names(*args):
        p = subprocess.run(['git', 'diff', '--name-only', '-z', *args],
                           capture_output=True, text=True, encoding='utf-8')
        if p.returncode:
            raise RuntimeError('無法讀取 Git 提交集合')
        return set(filter(None, p.stdout.split('\0')))
    staged = names('--cached')
    dirty = names()
    return sorted(p for p in staged & dirty if p.endswith('.md') or p in REQUIRED_PATHS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--staged', action='store_true', help='提交前檢查，拒絕本次文件／檢查器部分 stage')
    ap.add_argument('--docs-only', action='store_true',
                    help='只查文件，不查交接快照（第 7 項）')
    args = ap.parse_args()

    if args.staged:
        missing = required_index_problems()
        if missing:
            print('[index] 暫存區或工作樹缺少必備的一般檔案：' + '、'.join(missing))
            print('判定：未達成——必備檔案不齊')
            return 2
        partial = check_staged_consistency()
        if partial:
            print('[index] 🔴 本次文件／必備檔有未暫存變更，請先核對並重新 stage：' + '、'.join(partial))
            return 2
    files, gone = split_missing(tracked_md())
    others, gone_others = split_missing(tracked(*PLACEHOLDER_GLOBS))
    gone = sorted(set(gone) | set(gone_others))
    if not files:
        print('找不到 tracked markdown——請在專案根目錄執行，且檔案已 git add')
        print('判定：未驗證——一項都沒查到')
        return 1

    problems = 0
    skipped = []
    if gone:
        problems += len(gone)
        print(f'[files]   🔴 {len(gone)} 個檔 Git 還在追蹤、工作樹上卻沒有，其餘各項沒查到它們：')
        for p in gone:
            print(f'            {p.as_posix()}')
        print('            搬走或刪掉的，先 git add 舊路徑與新路徑再跑；誤刪的用 git restore 還原')

    total, dead = check_links(files)
    if not args.quiet:
        print(f'[links]   檢查 {total} 個相對連結')
    if dead:
        problems += len(dead)
        print(f'[links]   🔴 {len(dead)} 個死連結：')
        for b in dead:
            print(f'            {b}')

    stale = check_stale(files)
    if stale:
        problems += len(stale)
        print(f'[stale]   🔴 {len(stale)} 處過期字串：')
        for b in stale:
            print(f'            {b}')

    undated = check_dates(files)
    if undated:
        problems += len(undated)
        print(f'[dates]   🔴 {len(undated)} 份缺「最後更新」標頭：')
        for b in undated:
            print(f'            {b}')
    elif not args.quiet:
        print('[dates]   受管目錄全部有「最後更新」標頭')

    left = check_placeholders(others)
    if left:
        problems += len(left)
        print(f'[holes]   🔴 {len(left)} 處殘留佔位符（部署訪談沒填完，照文件做會失敗）：')
        for b in left:
            print(f'            {b}')
    elif not args.quiet:
        print('[holes]   沒有殘留的佔位符')

    found_handoff, busy = check_busy_field(files)
    if busy:
        problems += len(busy)
        print(f'[busy]    🔴 {len(busy)} 處「工作中」欄位問題：')
        for b in busy:
            print(f'            {b}')
    elif not found_handoff:
        skipped.append('工作中欄位')
        print('[busy]    沒有 HANDOFF.md，跳過這一項')
    elif not args.quiet:
        print('[busy]    HANDOFF.md 的「工作中」欄位在位')

    if args.docs_only:
        skipped.append('交接快照')
        print('[snap]    --docs-only：跳過交接快照檢查')
    else:
        snap = check_snapshot(files)
        if snap:
            problems += len(snap)
            print(f'[snap]    🔴 {len(snap)} 處交接快照問題：')
            for b in snap:
                print(f'            {b}')
        elif not args.quiet:
            print('[snap]    交接快照的欄位、章節與行數都合格（內容仍由 B6 核對）')

    entry = check_entry()
    if entry:
        problems += len(entry)
        print(f'[entry]   🔴 {len(entry)} 處常態入口問題：')
        for b in entry:
            print(f'            {b}')
    elif not args.quiet:
        print('[entry]   常態入口在行數與位元組預算內，沒有金鑰樣式的字串')

    reasons = check_reasons()
    if reasons:
        problems += len(reasons)
        print(f'[reasons] 🔴 {len(reasons)} 處專用規則的理由連結問題：')
        for b in reasons:
            print(f'            {b}')
    elif not args.quiet:
        print('[reasons] 每條專用規則都連到理由檔裡找得到的段落')

    pairs, fixes, why = check_history_pairs()
    if why:
        skipped.append('歷史配對')
        print(f'[history] 沒查：{why}')
    if pairs:
        problems += len(pairs)
        print(f'[history] 🔴 {len(pairs)} 個 commit 改了專用規則或例外，同一個 commit 卻沒改 {HISTORY_FILE}'
              f'（純文字校正要在 commit 訊息寫「{TEXT_FIX_MARK}」）：')
        for b in pairs:
            print(f'            {b}')
    if fixes:
        print(f'[history] 🟡 {len(fixes)} 個 commit 自稱純文字校正、沒改 {HISTORY_FILE}，請逐筆核對沒改規範含義：')
        for b in fixes:
            print(f'            {b}')
    elif not (pairs or why or args.quiet):
        print(f'[history] 改了專用規則或例外的 commit 都同時改了 {HISTORY_FILE}')

    structure = check_structure(files)
    structure += managed_problems()
    structure += reference_problems(files)
    if structure:
        problems += len(structure)
        print(f'[struct]  🔴 {len(structure)} 處結構問題：')
        for b in structure:
            print(f'            {b}')
    elif not args.quiet:
        print('[struct]  必備路徑與段落標題齊全，現行文件都出現在 ARCHITECTURE.md，專案本體的路徑都存在')

    recipes = check_recipes()
    if recipes:
        problems += len(recipes)
        print(f'[recipes] 🔴 {len(recipes)} 處操作食譜問題：')
        for b in recipes:
            print(f'            {b}')
    elif not args.quiet:
        print('[recipes] 操作食譜與指標的格式合格（沒有食譜也算）')

    docs, why = check_documents()
    for w in why:
        skipped.append('協作文件')
        print(f'[docs]    沒查：{w}')
    if docs:
        problems += len(docs)
        print(f'[docs]    🔴 {len(docs)} 處協作文件之間的問題：')
        for b in docs:
            print(f'            {b}')
    elif not (why or args.quiet):
        print('[docs]    HANDOFF 引用的項目 ID 都在路線圖，理由檔的段落都有規則或決策連進來，歷史紀錄舊筆沒被改')

    if args.staged:
        refreshed = check_handoff_refreshed()
        if refreshed:
            problems += len(refreshed)
            print(f'[refresh] 🔴 {refreshed[0]}')
        elif not args.quiet:
            print('[refresh] 不是交棒提交，或交棒時交接時間有更新')

    counts = check_counts(files)
    if counts:
        print(f'[counts]  🟡 {len(counts)} 處硬編數量（會自己過期，建議改成不寫數字）：')
        for b in counts:
            print(f'            {b}')

    fill = check_fill_later(files)
    if fill:
        print(f'[fill]    🟡 {len(fill)} 處還留著「<部署後填>」（剛部署是正常的；回報文件已填好之前要清掉）：')
        for b in fill:
            print(f'            {b}')

    print()
    if problems:
        line = f'判定：未達成——{problems} 個問題需修正（🟡 只是提醒，不計入）'
        if skipped:
            line += f'；另有 {len(skipped)} 項未驗證（{"、".join(skipped)}）'
        print(line)
        return 2
    if skipped:
        print(f'判定：未驗證——{len(skipped)} 項跳過（{"、".join(skipped)}），其餘乾淨')
        return 1
    print('判定：通過——機械檢查全部乾淨（語意與「待辦是否真的完成」仍由交接程序 B6 核對）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
