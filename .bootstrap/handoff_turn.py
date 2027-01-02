#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接棒與交棒用最少的模型回話做完（共用規則 14）。由 .bootstrap/hooks/handoff-turn.sh 呼叫。
Claude Code 接下面全部；Codex 與 Antigravity（第二個參數 codex、antigravity）只接 prompt 的「接棒」。

source: src/kit v2027-01-02 — 權威版在範本，改這裡之前先改範本再同步各專案。

stdin 是 Claude Code 格式的 hook JSON（Codex 相同，Antigravity 由 ag-wrap.sh 轉），stdout 是 hook 的回答；跟接棒、交棒無關時什麼都不印。
每多回一次話就重讀整段對話，所以把不需要判斷的步驟搬到模型回話之前與之後；實際動作都交給 .bootstrap/handoff.py。

prompt（UserPromptSubmit）
  「接棒」：跑 .bootstrap/handoff.py takeover --claim（換分支、快轉、驗證、推開工標記），設 session 名，輸出放進對話。
    模型只寫回報，一次回話；在桌面 App 裡，之後做事時順便用改名工具再設一次名稱。
    「接棒，做某事」也算；問句、只讀或說不要的不動，交給模型。
  「交棒」：只讀不寫。fetch 後把狀態、HANDOFF.md 全文、剩多少位元組與步驟放進對話，模型不必先查。
    這一棒中途對話被壓縮過的話，另附這一棒的 commit 與使用者說過的話，讓模型拿原始紀錄核對。
title（set_session_title 的 PreToolUse、PostToolUse，只看本 session）
  改成「↗」之前：還沒真的交棒就擋下改名（共用規則 15：推上後才改）。
  改成「↗」之後：這一輪是只說「交棒」的那一輪，就結束這一輪，不再叫模型。
hook 出任何例外都不擋使用者：印一行原因，照 .bootstrap/handoff/ 的程序由模型自己做。
"""
import contextlib
import datetime
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True      # 載入交接程式不留 __pycache__：專案的 .gitignore 不一定排除它
PROGRAM = '.bootstrap/handoff.py'
_spec = importlib.util.spec_from_file_location('bootstrap_handoff', ROOT / PROGRAM)
rh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rh)

CLAUDE = 'Claude Code'
OTHERS = {'codex': 'Codex', 'antigravity': 'Antigravity'}      # 接線給的第二個參數；沒有就是 Claude Code
TOOL = CLAUDE               # main() 照接線改
HOST = 'CLAUDE_CODE_HOST_SESSION_ID'      # 桌面 App 自己的 session 編號：/clear 會換掉對話 ID，這個不變；CLI 沒有
# hook 設的名稱（sessionTitle），桌面 App 會轉成半形，並當成已經同步過、不再送出去，手機的遠端連線就停在
# 「mac-兩個英文字」這種預設代號（2026-12-25）。用改名工具設的照原樣存、也會送到手機，所以接棒後第一次做事時
# 順便用它再設一次。CLI 沒有這個工具，不必設。
RENAME = 'mcp__ccd_session_mgmt__set_session_title'
# Claude Code 單一欄位超過 10,000 字就改成存檔加 2,000 字預覽，模型會少看到內容；留一點餘裕。
LIMIT = 9500
OTHER_LIMIT = 12000         # 其他工具沒有這個上限（Codex 的接線寫了不截），但還要放交棒步驟
TAIL = 1500                 # 太長時結尾留這麼多：驗證判定、推送結果（接棒）或懸置事項（交棒）都在結尾
SOURCES = 'HANDOFF.md，驗證細節重跑 tools/verify_state.py'
TAKEOVER_SECONDS = 170      # 比 settings.json 給這支 hook 的 180 秒短，逾時才有機會說明
SPLIT = r'[，,。.、；;：:！!\s]+'
# 桌面 App 會把 hook 設的名稱轉成半形（㊣→正、全形空格→空格、｜→|），用改名工具設的則照原樣；兩種都要認得。
TITLE = re.compile(r'^[㊣正↗][　 ](\d\d\.\d\d\.\d\d)[｜|]([^｜|]*)[｜|][^｜|]*[｜|]交棒(\d+)次$')


def classify(prompt):
    """→ ('takeover', 同一則交代的工作)、('handoff', 是不是只說交棒) 或 None。"""
    text = prompt.strip()
    # 問號在中間也算提問（「少了基本指令？例如 接棒、交棒」）；誤放過只是交給模型自己做，誤認會叫模型去交棒。
    if not text or re.search(r'[？?]|[嗎呢]$', text):
        return None
    found = re.match(r'(?:請|先|請先)?接棒吧?(?:%s(.*))?$' % SPLIT, text, re.S)
    if found:
        rest = (found.group(1) or '').strip()
        return None if re.search(r'唯讀|只讀|只看|不要|不用|不寫|別|先不|怎麼|什麼', rest) else ('takeover', rest)
    parts = [part for part in re.split(SPLIT, text) if part]
    # 「交棒了」多半是說別的對話已經交完（2026-12-29），不算；「可以交棒了」是叫這裡交。
    if len(text) <= 60 and any(re.fullmatch(r'(?:先|請|那|就|好|可以|直接|現在|幫我|然後)*(?:交棒吧?|可以交棒了)', part) for part in parts):
        return 'handoff', len(parts) == 1
    return None


def state_path():
    return ROOT / rh.out('rev-parse', '--git-path', 'handoff-turn.json')


def load():
    try:
        data = json.loads(state_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data):
    data['sessions'] = dict(list(data.get('sessions', {}).items())[-10:])
    state_path().write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def machine():
    return {'darwin': 'Mac', 'win32': 'Windows'}.get(sys.platform, sys.platform)


def working_title(old, rest, now=None):
    """接棒後的 session 名：已照格式的沿用時間、主題與次數（共用規則 15），否則從 0 開始。"""
    kept = TITLE.match(old or '')
    if kept:
        return '㊣　%s｜%s｜工作中｜交棒%s次' % kept.groups()
    topic = rest if rest and len(rest) <= 10 and '｜' not in rest and '／' not in rest and '\n' not in rest else '待指派'
    return '㊣　%s｜%s｜工作中｜交棒0次' % ((now or datetime.datetime.now()).strftime('%m.%d.%H'), topic)


def done_title(old, plus):
    kept = TITLE.match(old or '')
    if not kept:
        return '↗　<接棒時的 MM.DD.HH>｜<主題，10 字內>｜已交棒｜交棒<原次數%s>次' % ('加 1' if plus else '')
    when, topic, count = kept.groups()
    return '↗　%s｜%s｜已交棒｜交棒%d次' % (when, '<主題，10 字內>' if topic == '待指派' else topic, int(count) + plus)


def context(event, text, **more):
    return {'hookSpecificOutput': dict(hookEventName=event, additionalContext=text, **more)}


def host():
    """桌面 App 的 session 編號。只有 Claude Code 算：在它的殼層裡啟動別的工具時，這個變數會被繼承。"""
    return os.environ.get(HOST) if TOOL == CLAUDE else None


def fit(head, body, where):
    """head 一定留，body 太長時從中間截並說明去哪讀。不從結尾截：驗證沒過時輸出最長，
    截掉的剛好是判定，模型會以為接棒正常（2026-12-23 故障測試）。"""
    limit = LIMIT if TOOL == CLAUDE else OTHER_LIMIT
    if len(head) + len(body) > limit:
        note = '\n…（超過 hook 能放的長度，中間沒放：讀 %s）…\n' % where
        body = body[:limit - len(head) - len(note) - TAIL] + note + body[-TAIL:]
    return head + body


def current():
    return rh.out('rev-parse', '--abbrev-ref', 'HEAD')


def names(data):
    """本 session 在紀錄裡用的名字，先試前面的：App 的 session 編號、對話 ID（CLI，與加上編號之前的紀錄）。"""
    return [name for name in (host(), data.get('session_id')) if name]


def record(known, data):
    """本 session 接棒時的 (開工標記, 寫在哪條分支)；沒接過回傳 None。早一版只存標記，分支當成現在這條。"""
    kept = next(filter(None, map(known.get('sessions', {}).get, names(data))), None)
    if isinstance(kept, str):
        kept = {'claim': kept}
    return kept and (kept['claim'], kept.get('branch') or current())


def remember(known, data, claim, branch):
    """talk 是看過接棒內容的那段對話：/clear 之後標記還是自己的，但新對話什麼都不知道，要再給一次。"""
    known.setdefault('sessions', {})[(names(data) or [''])[0]] = {
        'claim': claim, 'branch': branch, 'talk': data.get('session_id', '')}
    save(known)


def cleared(known, data):
    """標記是本 session 的，但這段對話沒看過接棒內容（中間 /clear 過）。"""
    kept = known.get('sessions', {}).get(host())
    return isinstance(kept, dict) and kept.get('talk', data.get('session_id')) != data.get('session_id')


def left_on(kept):
    """本 session 的標記寫在另一條分支、origin 上還沒改回 → 那條分支名；沒有就回傳 None。

    在工作分支接棒、併進 main 後在 main 交棒時，main 的「工作中」是空的，看起來像已經交完；
    那條分支的標記會一直掛著，擋住下一棒（2026-12-23 故障測試）。"""
    if not kept or kept[1] == current():
        return None
    claim, branch = rh.identity(kept[0]), kept[1]
    if not rh.is_mine(rh.origin_busy(branch), claim):
        return None
    if rh.git('fetch', '--quiet', 'origin', branch).returncode:      # 分支在 origin 上刪掉了就沒有東西要收
        return None if rh.git('ls-remote', '--exit-code', '--heads', 'origin', branch).returncode == 2 else branch
    return branch if rh.is_mine(rh.origin_busy(branch), claim) else None


def run_takeover(*more):
    done = subprocess.run([sys.executable, '-X', 'utf8', PROGRAM, 'takeover', '--hook', *more],
                          cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=TAKEOVER_SECONDS)
    return done.stdout + (('\n' + done.stderr.strip()) if done.stderr.strip() else '')


def after_clear(known, data, rest, kept):
    """/clear 之後再說接棒：標記已經是自己的，不重推，只把現況再給一次。fetch 後不是自己的了就回傳 None，照一般接棒做。"""
    output = run_takeover()
    away = kept[1] != current()
    ours = left_on(kept) if away else rh.is_mine(rh.origin_busy(kept[1]), rh.identity(kept[0]))
    if '[handoff] 以下是' not in output or not ours:
        return None
    old = data.get('session_title') or ''
    title = working_title(old, '') if TITLE.match(old) else rh.identity(kept[0])[-1]
    renaming = bool(TITLE.match(old)) and old != title and in_app()
    remember(known, data, *kept)
    head = ('[接棒] origin 上的開工標記「%s」本來就是本 session（/clear 之前）推上的：沒有重推，也不用再跑 takeover 或讀 HANDOFF.md。'
            '沒提交或沒推的改動可能是 /clear 之前做到一半的，先看內容，不要丟掉。\n' % kept[0])
    if away:
        head += '標記寫在分支 %s，現在卻在 %s：下面是現在這條的內容，先確認要在哪條做，交棒要回 %s。\n' % (kept[1], current(), kept[1])
    head += verdict(output) + report(rest, title, renaming)
    return context('UserPromptSubmit', fit(head, output, SOURCES))


def verdict(output):
    failed = re.findall(r'^\[verify\] (\S+)[^：\n]*：exit=([1-9]\d*)', output, re.M)
    return ('驗證沒過（%s）：接棒只記錄不修，回報一開頭就寫，並列出沒過的項目。\n'
            % '、'.join('%s exit=%s' % one for one in failed)) if failed else ''


def in_app():
    return bool(host())


def again(kept):
    """讀不到 session 名的工具再次接棒時的舊名稱：沿用上次開工標記的時間與主題，次數加 1（那一棒已經不在 origin 上）。"""
    found = kept and TITLE.match(rh.identity(kept[0])[-1])
    return '㊣　%s｜%s｜工作中｜交棒%d次' % (found.group(1), found.group(2), int(found.group(3)) + 1) if found else ''


def report_elsewhere(rest, title, claim):
    """Codex、Antigravity 接棒之後要模型做的事：沒有交棒的 hook，所以交棒步驟現在就給。"""
    name = ('session 名：有改名工具（Codex 桌面版的 set_thread_title）就跟回報同一次送出，改成「%s」，回報最後一行寫 session：%s；'
            '沒有就寫 session：不適用：工具不能改名；交棒%s次。\n' % (title, title, TITLE.match(title).group(3)))
    first = ('使用者同一則訊息還交代了工作，直接開始做；接棒回報（驗證判定、跟快照不同的地方）併進做完時的回報。\n' if rest else
             '這一輪只寫回報，除了改名不呼叫工具。' + rh.REPORT + '\n')
    return first + name + rh.next_steps(claim) + '\n'


def report(rest, title, renaming):
    """接棒之後要模型做的事。renaming：名稱之後還要用改名工具再設一次（只在桌面 App）。

    接棒那一輪不改名：回報後面接著工具呼叫的話，桌面 App 的對話紀錄多半只留約 100 字的摘要（2026-12-25 起 16 次有 14 次）。"""
    later = ('第一次用工具時，同一則訊息順便用 ToolSearch 載入 %s；再下一次用工具時，順便用它把 self 改成「%s」'
             '（主題還是「待指派」就換成這次的工作，10 字內）：hook 設的名稱在桌面 App 會變成半形，也不會送到手機。不要為此多回一次話。\n'
             % (RENAME, title)) if renaming else ''
    if rest:
        return ('使用者同一則訊息還交代了工作，直接開始做；接棒回報（驗證判定、跟快照不同的地方、session 名）併進做完時的回報。\n' + later)
    return ('這一輪只寫回報，不呼叫工具、不開任務清單、不用 wrap_up（AGENTS.md 共用規則 14）。' + rh.REPORT
            + '回報最後一行寫 session：%s\n' % title
            + ('這一輪也不改名，等使用者交代工作：' + later if later else ''))


def takeover(data, rest):
    known = load()
    kept = record(known, data)
    if kept and rh.is_mine(rh.origin_busy(kept[1]), rh.identity(kept[0])):    # 接過棒、還沒交：沒有東西要推
        if not cleared(known, data):
            return None
        answer = after_clear(known, data, rest, kept)
        if answer:
            return answer
    title = working_title(data.get('session_title') if TOOL == CLAUDE else again(kept), rest)
    claim = '%s ／ %s ／ %s' % (machine(), TOOL, title)
    # 訊息帶完整身分：交棒時靠它找到這一棒從哪個 commit 開始
    output = run_takeover('--claim', claim, '-m', 'chore(handoff): 接棒，' + claim)
    if rh.CLAIMED not in output:
        return context('UserPromptSubmit', fit(
            '[接棒] hook 已替你跑過 takeover，但沒寫成開工標記，也沒改 session 名；原因在下面的輸出。'
            '照 AGENTS.md 共用規則 4 判讀，細節讀 .bootstrap/handoff/mode-a-stop.md；處理好再自己跑 .bootstrap/handoff.py takeover --claim。\n', output, SOURCES))
    remember(known, data, claim, current())
    if TOOL != CLAUDE:
        return context('UserPromptSubmit', fit(
            '[接棒] hook 已接棒完成：開工標記「%s」已推上。不要再跑 takeover 或讀 HANDOFF.md。\n' % claim
            + verdict(output) + report_elsewhere(rest, title, claim), output, SOURCES))
    head = ('[接棒] hook 已接棒完成：開工標記「%s」已推上，session 名已設好。不要再跑 takeover 或讀 HANDOFF.md。\n' % claim)
    head += (verdict(output) + report(rest, title, in_app())
             + '使用者說交棒時 hook 會印步驟；沒印就照 .bootstrap/handoff/mode-b.md。\n')
    return context('UserPromptSubmit', fit(head, output, SOURCES), sessionTitle=title)


STEPS = '''步驟（整個交棒一次回話做完：不開任務清單、不先查別的、不用 wrap_up）。同一則訊息依序送出：
1. 先寫回報，5 行內：這次的結果、驗證了什麼與沒驗證什麼、接手最容易搞砸的一件事、等使用者決定的事，最後一行「session：{title}（推上後才會變成這個名字）」。推送還沒發生，不要寫成已交棒。
2. 接著一支 Bash。今天學到的先寫進該放的維護文件，放在同一支裡：
{python} -X utf8 .bootstrap/handoff.py handoff --claim "{claim}" -m "chore: 交棒，<一句話>" --edit - [其他檔] <<'EDIT'
{form}
{powershell}   {rules}
3. 最後用 {rename} 把 self 改成「{title}」。沒推上時 hook 會擋下改名，照原因處理；推上了 hook 會結束這一輪。這個工具還沒載入的話，跟第 2 步同時載入，下一次回話再改名。
第 2 步停下、或有沒做完的工作要收，才讀 .bootstrap/handoff/mode-b.md。
'''
READ_ONLY = '''origin 上的「工作中」已經是「無（已交棒）」。本 session 沒有未交付成果時照共用規則 13 只讀交棒：同一則訊息先寫回報（含 session：{title}），再用 {rename} 把 self 改成「{title}」，不改檔、不提交；還有成果沒交付就停下來告訴使用者。
'''


def typed(entry):
    """使用者自己打的字，壓成一行；工具結果、系統附的內容、壓縮摘要與子代理的都回傳空字串。"""
    if entry.get('type') != 'user' or any(entry.get(key) for key in ('isMeta', 'isCompactSummary', 'isSidechain')) \
            or (entry.get('origin') or {}).get('kind', 'human') != 'human':
        return ''
    body = (entry.get('message') or {}).get('content')
    if isinstance(body, list):
        parts = [part for part in body if isinstance(part, dict)]
        body = '' if any(part.get('type') == 'tool_result' for part in parts) else ' '.join(
            part.get('text') or '' for part in parts if part.get('type') == 'text')
    return ' '.join(re.sub(r'(?s)<system-reminder>.*?</system-reminder>', ' ', body).split()) if isinstance(body, str) else ''


def squeezed(data, claim, room):
    """這一棒中途對話被壓縮過 → 交棒前要核對的原始紀錄（最多 room 字）；沒壓縮過、讀不到對話紀錄就是空字串。

    Claude Code 會把閒置約一小時的長對話自動換成摘要，回來說交棒時，模型手上只剩摘要（2026-12-25 發生過，那次沒漏）。"""
    found = rh.git('log', '-1', '--format=%H %ct', '--fixed-strings', '--grep=' + claim).stdout.split()
    start = int(found[1]) - TAKEOVER_SECONDS if found else 0        # 「接棒，做某事」說在開工 commit 之前
    said, last = [], None
    try:
        with open(data.get('transcript_path') or '', encoding='utf-8', errors='replace') as lines:
            for line in lines:
                if '"user"' not in line and 'compact_boundary' not in line:
                    continue
                try:
                    entry = json.loads(line)
                    when = datetime.datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).astimezone()
                    if when.timestamp() < start:
                        continue
                    if entry.get('subtype') == 'compact_boundary':
                        last = when, (entry.get('compactMetadata') or {}).get('preTokens') or '?'
                    elif typed(entry):
                        said.append((when, typed(entry)))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except OSError:
        return ''
    if not last:
        return ''
    commits = rh.git('log', '--format=%h %s', '-15', found[0] + '..HEAD').stdout.splitlines() if found else []
    text = ('[壓縮] 這段對話在這一棒中途壓縮過（最近一次 %s，%s token 換成摘要），你記得的不完整。先拿下面的原始紀錄核對再寫：'
            '使用者做的決定、給的限制、交代了還沒做的事，HANDOFF.md 或維護文件都要有；對不出結果的寫「未驗證」並在回報說，不要照摘要補。\n'
            '這一棒的 commit：\n%s\n壓縮前使用者說過的話（新的在前）：\n') % (
                last[0].strftime('%m-%d %H:%M'), last[1], '\n'.join('- ' + line[:100] for line in commits) or '- 無')
    said = [(when, words) for when, words in said if when <= last[0]]
    for shown, (when, words) in enumerate(reversed(said)):
        line = '- %s %s\n' % (when.strftime('%H:%M'), words if len(words) <= 160 else words[:160] + '…')
        if len(text) + len(line) > room - 200:
            return text + '- （更早的 %d 則放不下，在 %s）\n' % (len(said) - shown, data['transcript_path'])
        text += line
    return text


def room(now, target, unit):
    """離目標還有多少；超過就說至少要刪多少。"""
    return '還能加 %d %s' % (target - now, unit) if now <= target else '至少要刪 %d %s，新寫的另外抵掉' % (now - target, unit)


def handoff(data, alone):
    with contextlib.redirect_stdout(sys.stderr):      # 它會印原因，不能混進 hook 的 JSON
        now = rh.state()
    if now is None:
        return context('UserPromptSubmit', '[交棒] hook 沒能 fetch origin 或 origin 沒有這條分支：照 AGENTS.md 共用規則 4 處理，先不要交棒。')
    branch, behind, ahead, dirty = now
    busy = rh.origin_busy(branch)
    free = rh.is_free(busy)
    known, session = load(), data.get('session_id', '')
    kept = record(known, data)
    elsewhere = left_on(kept)
    if elsewhere:
        return context('UserPromptSubmit', (
            '[交棒] 先不要交棒：本 session 的開工標記寫在分支 {0}，origin 上還掛著，現在卻在 {1}；從這裡交棒會留下沒人收的標記。'
            '先確認工作樹乾淨、{1} 的 commit 都推上，換回 {0}，再照 .bootstrap/handoff/mode-b.md 交棒。改成「↗」在那之前會被擋下。'
        ).format(elsewhere, branch))
    mine = kept and kept[0]
    held = rh.field(busy[0]) if len(busy) == 1 else ''
    parts = rh.identity(held)
    claim = ' ／ '.join(parts) if parts else '<origin 上的「工作中」，去掉開工時間>'
    if free:
        whose = '沒有人在做'
    elif mine and rh.is_mine(busy, rh.identity(mine)):
        whose = '是本 session 推上的'
    elif mine:
        whose = '不是本 session 接棒時寫的「%s」，照共用規則 4 停下來' % mine
    else:
        whose = 'hook 沒有本 session 的接棒紀錄，先確認是你在這段對話裡推上的；不是就停下來'
    text = (ROOT / 'HANDOFF.md').read_text(encoding='utf-8')
    size = len((text.replace(held, rh.FREE, 1) if held else text).encode('utf-8'))
    rows = len(text.splitlines())
    title = done_title(data.get('session_title'), 0 if free else 1)
    head = '\n'.join([
        '[交棒] hook 已 fetch：分支 %s；本機落後 origin %d 個 commit、領先 %d 個；未提交或未追蹤 %d 個檔%s' % (
            branch, behind, ahead, len(dirty), ('：' + '；'.join(dirty[:10])) if dirty else ''),
        'origin 上的「工作中」：%s（%s）' % (held or '讀不到剛好一行', whose),
        'HANDOFF.md 交棒時 %d 位元組、%d 行；這次寫到 %d 位元組、%d 行以內：%s；%s（一個中文字 3 位元組；超過 %d 位元組或 %d 行會退回，多跑一趟）' % (
            size, rows, rh.HANDOFF_TARGET_BYTES, rh.HANDOFF_TARGET_LINES, room(size, rh.HANDOFF_TARGET_BYTES, '位元組'),
            room(rows, rh.HANDOFF_TARGET_LINES, '行'), rh.HANDOFF_MAX_BYTES - rh.HANDOFF_RESERVE, rh.HANDOFF_MAX_LINES),
        (READ_ONLY if free else STEPS).format(title=title, claim=claim, rename=RENAME,
                                             python=rh.interpreter(), form=rh.EDIT_FORM, rules=rh.EDIT_RULES, powershell=rh.POWERSHELL)])
    if alone:
        known['handoff'] = {'session': session, 'prompt': data.get('prompt_id')}
        save(known)
    body = '以下是本機 HANDOFF.md 現在的全文：\n' + text
    if parts:
        head += squeezed(data, claim, max(1500, LIMIT - len(head) - len(body)))
    heavy = '' if free else rh.heavy_lines(text)
    if len(head) + len(heavy) + len(body) <= LIMIT:     # 放不下就不列：全文與步驟比較要緊
        head += heavy
    return context('UserPromptSubmit', fit(head, body, 'HANDOFF.md'))


def undelivered(data):
    """還不能說已交棒的原因；可以就回傳 None。只看本機記的 origin：handoff 推完已經 fetch 過。"""
    branch = current()
    counts = rh.left_right(branch)
    if counts is None:
        return 'origin 上沒有分支 %s' % branch
    if counts[1]:
        return '本機還有 %d 個 commit 沒推上' % counts[1]
    if not rh.is_free(rh.origin_busy(branch)):
        return 'origin 上的「工作中」還不是「%s」' % rh.FREE
    changed = rh.git('status', '--porcelain', '--untracked-files=no').stdout.splitlines()
    if changed:         # 未追蹤的不擋：可能不是這份工作的（共用規則 7）
        return '還有沒提交的改動：%s' % '、'.join(line[3:] for line in changed[:5])
    elsewhere = left_on(record(load(), data))
    if elsewhere:
        return '本 session 的開工標記還掛在 origin 的分支 %s 上' % elsewhere
    return None


def same_turn(turn, data):
    """turn 是不是這一則訊息記下的；沒有訊息編號就當成不是，寧可讓模型多回一次話。"""
    return bool(turn and turn.get('prompt')) and turn == {'session': data.get('session_id'), 'prompt': data.get('prompt_id')}


def rename(data):
    given = data.get('tool_input') or {}
    title = given.get('title') or ''
    if given.get('session_id') != 'self':
        return None
    if not title.startswith('↗'):
        return None
    reason = undelivered(data)
    if data.get('hook_event_name') == 'PreToolUse':
        return reason and {'hookSpecificOutput': {
            'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
            'permissionDecisionReason': '還沒交棒，不能改成 ↗（共用規則 15）：%s。看上一個指令的輸出，處理好再改名。' % reason}}
    if reason:
        return None
    known = load()
    turn = known.pop('handoff', None)
    for name in names(data):
        known.get('sessions', {}).pop(name, None)
    save(known)
    if not same_turn(turn, data):
        return None
    return {'continue': False, 'stopReason': '交棒完成：%s 已推上，session 名已改成「%s」。' % (
        rh.out('log', '--oneline', '-1'), title)}


def main():
    global TOOL
    TOOL = OTHERS.get((sys.argv[2:] or [''])[0], CLAUDE)
    sys.stdout.reconfigure(encoding='utf-8')
    data, answer = {}, None
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8'))
        if sys.argv[1] == 'title':
            answer = rename(data)
        elif data.get('permission_mode') != 'plan':
            asked = classify(data.get('prompt') or '')
            if asked and (TOOL == CLAUDE or asked[0] == 'takeover'):      # 其他工具交棒照接棒時給的步驟做
                answer = {'takeover': takeover, 'handoff': handoff}[asked[0]](data, asked[1])
    except (Exception, SystemExit) as error:
        if sys.argv[1:2] == ['prompt']:
            answer = context('UserPromptSubmit', '[hook] 接棒／交棒的 hook 沒跑完（%s：%s）。先看 git 狀態與 origin 上的「工作中」，'
                             '再照 .bootstrap/handoff/ 的程序自己做。' % (type(error).__name__, error))
    if answer:
        # 其他工具的輸出多經過一層轉接（Windows 的 PowerShell、ag-wrap.sh），只用 ASCII 就不怕編碼不同
        print(json.dumps(answer, ensure_ascii=TOOL != CLAUDE))


if __name__ == '__main__':
    main()
