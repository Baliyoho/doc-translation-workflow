#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接棒、中途提交與交棒的機械步驟，一條指令做完（交接程序的正常路徑）。

source: src/kit v2027-01-02 — 權威版在範本，改這裡之前先改範本再同步各專案。

用法（在專案裡任何位置都可以；沒有 python 就用 python3）：
  python -X utf8 .bootstrap/handoff.py takeover [--claim "機器 ／ 工具 ／ session 名" [-m 訊息]]
  python -X utf8 .bootstrap/handoff.py commit --claim "機器 ／ 工具 ／ session 名" -m "訊息" 檔案 [檔案 ...]
  python -X utf8 .bootstrap/handoff.py handoff --claim "機器 ／ 工具 ／ session 名" -m "訊息" [--edit -] [--unchanged] [檔案 ...]

-m 可以給多次，每個一段；也可以改用 -F 檔案（-F - 從標準輸入讀），兩種只能用一種。

--claim：開工時寫進「工作中」的身分，至少要有機器與工具兩段（共用規則 1）。commit 與 handoff 拿它跟
  origin 上的「工作中」去掉開工時間後逐段比對，完全相同才往下做；缺段、只是其中一部分都停（共用規則 1、13）。

takeover：fetch 一次，印 git 狀態與 origin 上的 HANDOFF.md 全文。本機跟 origin 一致、工作樹乾淨、站在
  「工作分支」上時，跑 tools/verify_state.py 與 tools/check_system.py（只記錄不修，共用規則 3），結束碼取兩者較差的。
  跑 verify_state.py 時帶環境變數 VERIFY_STATE_REUSE=1：測試很久的專案可以讓它在程式沒改時沿用上次的完整結果；
  範本的 verify_state.py 不理會它，一律完整跑。交棒也帶。
  不加 --claim 只讀，不寫檔。git 狀態不正常、fetch 失敗或分支不對是 3，這時不驗證也不寫標記，判讀見
  handoff skill 的 mode-a-stop.md。
  --claim：先把本機帶到該做事的地方。工作樹乾淨、沒有領先、origin 上的「工作中」是空的時候，換到「工作分支」寫的分支、
  離開已完全併入預設分支的分支、快轉到 origin（只用 git switch 與 merge --ff-only），再用快轉後的程式從頭跑一次；
  換不過去就停。其他情形不動，照上面停下。
  驗證跑完（不論結果）且 origin 上的「工作中」是「無（已交棒）」時，把那一行改成開工標記，只提交
  HANDOFF.md；push 前再 fetch，origin 跟剛才不同就停。origin 上已是同一身分就不重寫；是別人就停、不寫。
  寫成功後印中途提交的指令與交棒步驟，之後使用者說交棒就照它做（共用規則 14）。--hook 由接棒的 hook（handoff_turn.py）用：步驟由 hook 給，這裡不印。
commit：中途提交。fetch 確認本機不落後、origin 上的「工作中」是 --claim 的身分；逐檔 git add 指定的檔，staged
  裡有沒指定的檔就停；git diff --cached --check 與 tools/check_system.py --staged 都過才 commit，再 push 到 origin
  同名分支（不 force），fetch 後印 origin 的「工作中」。任何一步失敗就停在那裡，不 reset、不 force、不 stash。
handoff：交棒提交。其他欄位由呼叫者逐欄改好（共用規則 13），或用 --edit 給改法（檔名，- 是標準輸入；格式見 apply_edits），
  有一條對不上就整批不套用；除了本程式改的行跟接棒時一模一樣就停，逐欄核對過、真的沒有要改的才加 --unchanged。本程式把「工作中」改回「無（已交棒）」、交接時間
  改成當下，先跑 tools/check_system.py --staged（不過就不提交），再跑 tools/verify_state.py（結果寫進 HANDOFF.md，不擋），
  寫完結果再跑一次 --staged，過了才 commit 與 push。HANDOFF.md 太大、太多行、沒留空間給下一棒的開工標記就停，除了 --edit 的改法不改別的。
  push 失敗後重跑同一行：本機的交棒 commit 還沒推上、工作樹乾淨、origin 上仍是自己，就只重推，不另提交。
同一個資料夾一次只讓一支會寫檔的（takeover --claim、commit、handoff）跑，另一支停下、什麼都不改。這只管程式跑的那幾秒，
  跟「工作中」標記無關：標記仍是給人看的訊號，不是鎖。
結束碼：0 通過；1 驗證有未驗證的項目；2 驗證有未達成；3 停下（原因印在最後幾行）。
"""
import argparse
import datetime
import errno
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STOP = 3
FREE = '無（已交棒）'
HANDOFF = 'HANDOFF.md'
VERIFY_STATE = 'tools/verify_state.py'
CHECK_SYSTEM = 'tools/check_system.py'
VERIFIED = '- 交棒提交的驗證（`handoff` 自動填，不手寫）：'
# 跟 tools/check_system.py 的 HANDOFF_MAX_BYTES 同一個數字。交棒時留空間給下一棒寫開工標記與本程式寫驗證結果。
HANDOFF_MAX_BYTES = 10 * 1024
HANDOFF_RESERVE = 400
HANDOFF_MAX_LINES = 80          # 同上，跟 tools/check_system.py 同一個數字
# 叫模型寫到這裡為止，超過上面的上限才退回；中間留給它估不準的新內容（2026-12 的 26 次退回，第一次最多超出 639）。
HANDOFF_TARGET_BYTES = 9000
HANDOFF_TARGET_LINES = 75
HEAVY_MARGIN = 1000             # 離目標多近才列出較大的行
HEAVY_LINE = 150                # 多大的行才列
HEAVY_HEAD = 12                 # 列出的開頭至少幾個字；對到別行就加長
REUSE = 'VERIFY_STATE_REUSE'
SETTLED = 'HANDOFF_SETTLED'     # 接棒換過分支或快轉過、正在重跑；一次接棒只換一次，不來回跳
rerun = False                   # main() 讀完就從環境拿掉，免得傳進專案的驗證程式
PLATFORMS = {'darwin': 'macOS', 'win32': 'Windows', 'linux': 'Linux'}
NEXT_CLAIM = '[next] 開工標記已推上：改 session 名（共用規則 15）跟接棒回報同一次送出'
# 只印交棒的寫法時，不讀 mode-b.md 的工具會自己 git commit、git push，跳過制度檢查（2027-01-01 Antigravity CLI 2／2）。
NEXT_COMMIT = ('[next] 交棒前要提交並推送時用這一條，不要自己 git commit、git push：它先跑制度檢查，過了才提交並推上去\n'
               '{python} -X utf8 .bootstrap/handoff.py commit --claim "{claim}" -m "<訊息>" <檔…>')
CLAIMED = '[claim] 開工標記已推上'
REPORT = ('回報寫給沒看過 HANDOFF.md 的人，400 字以內，細節連到 HANDOFF.md：現況、驗證判定（沿用的要寫明沿用哪一次）、跟快照不同的地方、下一步、等使用者決定的事；'
          '這次才發現證據不足的逐項寫，快照本來就列的未驗證寫項數並連到 HANDOFF.md。沒有不一致就不必再查別的檔。')
EDIT_FORM = '''@@ 換 <那一行的開頭，夠認出唯一一行就好>
<新的整行，可以多行>
@@ 刪 <那一行的開頭>
@@ 加 <那一行的開頭；新內容插在它後面>
<新的行>
@@ 改 <全文只出現一次的字串>
<換成的字串>
EDIT'''
EDIT_RULES = (
    '逐欄核對、改成當下狀態：做完的待辦與過時的刪掉，不寫經過與 commit hash；驗證只寫實際跑過的，沒跑的列「未驗證」；'
    '等使用者決定或要使用者給的事都要有，寫明在等使用者；repo 外成果寫位置與待辦。「工作中」、交接時間、「交棒提交的驗證」由程式改。')
POWERSHELL = ('   PowerShell 沒有 <<\'EDIT\'：把改法（不含最後的 EDIT）存成專案外的 UTF-8 檔，改用 --edit <那個檔>。\n'
              if sys.platform == 'win32' else '')
HANDOFF_STEPS = '''[handoff-steps] 使用者要求交棒時照這三步，不必再讀別的檔（共用規則 14）；程式停下、或有沒做完的工作要收，才讀 .bootstrap/handoff/mode-b.md：
1. 今天學到的先寫進該放的維護文件，接著一條指令做完：
{python} -X utf8 .bootstrap/handoff.py handoff --claim "{claim}" -m "chore: 交棒，<一句話>" --edit - [其他檔] <<'EDIT'
{form}
{powershell}   {rules}寫到 {rows} 行、{limit} 位元組以內（一個中文字 3 位元組）；超過 {most_rows} 行或 {most} 位元組會退回。
2. 印出 push 成功後，改 session 名：↗、已交棒、次數加 1（工具不能改名就跳過）。
3. 回報 5 行內：結果、驗證、分支與 commit、接手最容易搞砸的一件事、session：<標題>。'''
NEXT_HANDOFF = '[next] push 成功：照共用規則 15 把 session 名改成 ↗、交棒次數加 1，跟交棒回報同一次送出'


def next_steps(claim):
    """接棒後給模型的中途提交指令與交棒步驟；沒有交棒 hook 的工具靠它（handoff_turn.py 也用）。"""
    return NEXT_COMMIT.format(python=interpreter(), claim=claim) + '\n' + HANDOFF_STEPS.format(
        python=interpreter(), claim=claim, form=EDIT_FORM, rules=EDIT_RULES, powershell=POWERSHELL,
        rows=HANDOFF_TARGET_LINES, limit=HANDOFF_TARGET_BYTES, most_rows=HANDOFF_MAX_LINES,
        most=HANDOFF_MAX_BYTES - HANDOFF_RESERVE)


def git(*args, check=False, stdin=None):
    done = subprocess.run(['git', '-c', 'core.quotePath=false', *args], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', input=stdin)
    if check and done.returncode:
        raise SystemExit('git %s 失敗：%s' % (' '.join(args), (done.stderr or done.stdout).strip()))
    return done


def out(*args):
    return git(*args, check=True).stdout.strip()


def state():
    """→ (分支, 落後, 領先, 未提交清單)；fetch 或 origin 分支有問題時回傳 None 並印原因。"""
    branch = out('rev-parse', '--abbrev-ref', 'HEAD')
    if git('fetch', '--quiet', 'origin').returncode:
        print('[git] fetch origin 失敗：不知道本機是不是最新')
        return None
    counts = left_right(branch)
    if counts is None:
        print('[git] origin 上沒有分支 %s' % branch)
        return None
    behind, ahead = counts
    dirty = [line for line in git('status', '--porcelain', '--untracked-files=all').stdout.splitlines() if line]
    return branch, behind, ahead, dirty


def left_right(branch):
    """→ (本機落後, 領先)，跟 origin 同名分支比；origin 上沒有這條分支回傳 None。"""
    counts = git('rev-list', '--left-right', '--count', 'origin/%s...HEAD' % branch)
    return None if counts.returncode else tuple(int(n) for n in counts.stdout.split())


def interpreter():
    return 'python3' if shutil.which('python3') and sys.platform != 'win32' else 'python'


def busy_lines(text):
    return [line for line in text.splitlines() if '**工作中**' in line]


def origin_text(branch):
    return git('show', 'origin/%s:%s' % (branch, HANDOFF)).stdout


def field(line):
    """「- **工作中**：值」→ 值（去頭尾空白）。"""
    return line.partition('：')[2].strip()


def origin_busy(branch):
    return busy_lines(origin_text(branch))


def is_free(lines):
    return len(lines) == 1 and field(lines[0]).strip('`') == FREE


def identity(text):
    """「`機器` ／ `工具` ／ `session 名`，2026-… 開工」→ 各段；去掉開工時間、反引號與空白。缺機器或工具回傳 None。"""
    text = text.strip()
    if '\n' in text:
        return None
    text = re.sub(r'（開工[^（）]*）$', '', text)
    text = re.sub(r'，[^，]*開工$', '', text)
    parts = tuple(part.strip(' \t\u3000`').strip() for part in text.split('／'))
    if len(parts) < 2 or not all(parts) or '｜' in parts[1]:
        return None
    return parts


def is_mine(lines, mine):
    return mine is not None and len(lines) == 1 and identity(field(lines[0])) == mine


def describe(lines):
    return '；'.join(lines) or '讀不到那一行'


def bad_claim(text):
    print('[claim] 停：--claim 至少要寫「機器 ／ 工具」，可以再加「 ／ session 名」；收到的是「%s」；沒有改任何東西' % text)
    return STOP


def stamp_now():
    """→ (當下時間, '+08' 或 '+05:30' 這種時區)。"""
    when = datetime.datetime.now().astimezone()
    offset = when.strftime('%z')
    return when, offset[:3] if offset.endswith('00') else offset[:3] + ':' + offset[3:]


def run_check(name, *extra, reuse=False):
    """跑專案的一支驗證程式 → (結束碼, 判定那一行)。沒有這支就算未驗證（1）。reuse：准它沿用上次的完整結果。"""
    path = ROOT / name
    if not path.exists():
        print('[verify] 沒有 %s：這一項未驗證' % name)
        return 1, '沒有 %s' % name
    env = {key: value for key, value in os.environ.items() if key != REUSE}
    done = subprocess.run([sys.executable, '-X', 'utf8', name, *extra], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=dict(env, **{REUSE: '1'}) if reuse else env)
    kept = [line for line in done.stdout.splitlines() if line.strip()]
    print('\n'.join(kept))
    if done.stderr.strip():
        print(done.stderr.strip())
    verdict = next((line for line in reversed(kept) if line.startswith('判定：')), '沒印判定')
    print('[verify] %s：exit=%d' % (' '.join((name,) + extra), done.returncode))
    return done.returncode, verdict


def worst(*codes):
    """兩個驗證結果合成一個結束碼：有未達成（2）就是 2，有未驗證（其他非 0）就是 1。"""
    return 2 if 2 in codes else (1 if any(codes) else 0)


def work_branch(text):
    """HANDOFF.md 的「工作分支」寫的分支名；寫「無」或讀不出來回傳 None。"""
    rows = [line for line in text.splitlines() if '**工作分支**' in line]
    if len(rows) != 1 or field(rows[0]).startswith('無'):
        return None
    name = re.search(r'`([^`\s]+)`', field(rows[0]))
    return name.group(1).split('@')[0].strip() if name else None


def default_branch():
    """origin 的預設分支名；本機沒記就當 main。"""
    done = git('symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    return done.stdout.strip().partition('/')[2] or 'main'


def after_merge(branch, main):
    """branch 已完全併進預設分支時該去哪條（預設分支的「工作分支」，寫「無」就是預設分支）；還沒併、預設分支指定的
    就是 branch、或讀不到它的 HANDOFF.md 時回傳 None。留在併完的分支上接棒，標記等於沒佔住預設分支。
    跟預設分支停在同一個 commit 時也換：剛開的分支要先寫進「工作分支」才會留著。"""
    if branch == main or git('merge-base', '--is-ancestor', 'origin/' + branch, 'origin/' + main).returncode:
        return None
    text = origin_text(main)
    target = work_branch(text) or main
    return None if not text or target == branch else target


def settle(branch, behind, ahead, dirty):
    """接棒（--claim）前把本機帶到該做事的地方：換到「工作分支」、離開已併入預設分支的分支、快轉到 origin。
    → 動過沒有；該換卻換不過去回傳 None。

    只在工作樹乾淨、沒有領先、origin 上的「工作中」是空的時候動，不會弄丟東西；其他情形留給 takeover 照舊停下。"""
    if dirty or ahead or not is_free(origin_busy(branch)):
        return False
    moved, why, wanted = False, 'HANDOFF.md 的「工作分支」', work_branch(origin_text(branch))
    if wanted in (None, branch):
        main = default_branch()
        target = after_merge(branch, main)
        if target == main and not is_free(origin_busy(main)):
            print('[branch] 停：%s 已併入 %s，該在 %s 接棒，但它的「工作中」不是「%s」（%s）；沒換分支，沒寫開工標記'
                  % (branch, main, main, FREE, describe(origin_busy(main))))
            return None
        if target:
            wanted, why = target, '%s 已併入 %s' % (branch, main)
    if wanted and wanted != branch:
        if rerun:
            print('[branch] 停：已經換到 %s，它的 HANDOFF.md 又把「工作分支」寫成 %s；沒寫開工標記' % (branch, wanted))
            return None
        switched = git('switch', '--quiet', wanted)
        if switched.returncode:
            print('[branch] 停：該換到 %s（%s），git switch %s 失敗：%s；沒寫開工標記'
                  % (wanted, why, wanted, switched.stderr.strip()))
            return None
        print('[branch] 已從 %s 換到 %s（%s）' % (branch, wanted, why))
        branch, moved = wanted, True
        counts = left_right(branch)
        if counts is None:
            print('[branch] 停：origin 上沒有分支 %s；沒寫開工標記' % branch)
            return None
        behind, ahead = counts
    if behind and not ahead and is_free(origin_busy(branch)):
        news = out('log', '--oneline', '-10', 'HEAD..origin/' + branch)
        out('merge', '--ff-only', '--quiet', 'origin/' + branch)
        print('[git] 本機原本落後 %d 個 commit，已快轉：\n%s' % (behind, news))
        moved = True
    return moved


def takeover(args):
    mine = identity(args.claim) if args.claim is not None else None
    if args.claim is not None and mine is None:
        return bad_claim(args.claim)
    now = state()
    if now is None:
        return STOP
    branch, behind, ahead, dirty = now
    if mine is not None:
        moved = settle(branch, behind, ahead, dirty)
        if moved is None:
            return STOP
        if moved:       # 快轉後這支程式與驗證程式都可能換了版本，用新的從頭跑
            sys.stdout.flush()
            return subprocess.run([sys.executable, '-X', 'utf8', __file__, *sys.argv[1:]], cwd=ROOT,
                                  env=dict(os.environ, **{SETTLED: '1'})).returncode
    seen = out('rev-parse', 'origin/' + branch)
    print('[git] 分支 %s；本機落後 origin %d 個 commit、領先 %d 個；HEAD %s，origin %s' % (
        branch, behind, ahead, out('rev-parse', '--short', 'HEAD'), seen[:7]))
    print('[git] 未提交或未追蹤 %d 個檔%s' % (len(dirty), ('：' + '；'.join(dirty[:10])) if dirty else ''))
    print('[git] 最近 commit（origin）：')
    print(out('log', '--oneline', '-3', 'origin/' + branch))
    text = origin_text(branch)
    print('[handoff] 以下是 origin/%s 的 %s' % (branch, HANDOFF))
    print(text.rstrip() or '（origin 上沒有 %s）' % HANDOFF)
    if behind or ahead or dirty:
        print('[verify] 沒跑：本機跟 origin 不一致或有未提交的檔，照 mode-a-stop.md 的 A1 判讀'
              + ('；也沒寫開工標記' if args.claim else ''))
        return STOP
    wanted = work_branch(text)
    if wanted and wanted != branch:
        print('[branch] 停：HANDOFF.md 的「工作分支」是 %s，目前在 %s；先 git switch %s 再重跑（mode-a.md 的 A2）'
              % (wanted, branch, wanted))
        return STOP
    command = [line for line in text.splitlines() if '**驗證指令**' in line]
    if command and VERIFY_STATE not in command[0]:
        print('[verify] HANDOFF.md 的驗證指令不是 %s：除了下面兩項，照它另外跑一次（共用規則 3）：%s'
              % (VERIFY_STATE, field(command[0])))
    code = worst(run_check(VERIFY_STATE, reuse=True)[0], run_check(CHECK_SYSTEM, '--quiet')[0])
    if mine is None:
        return code
    busy = busy_lines(text)
    if is_mine(busy, mine):
        print('[claim] origin 上的「工作中」已經是本 session，不重寫：%s' % busy[0])
        return code
    if not is_free(busy):
        print('[claim] 沒寫：origin 上的「工作中」不是「%s」（%s），照 mode-a-stop.md 的 A2.5 停下來'
              % (FREE, describe(busy)))
        return STOP
    path = ROOT / HANDOFF
    local = path.read_text(encoding='utf-8')
    when, offset = stamp_now()
    line = busy[0]
    claimed = line[:line.index('：') + 1] + '%s，%s (%s) 開工' % (
        ' ／ '.join('`%s`' % part for part in mine), when.strftime('%Y-%m-%d %H:%M'), offset)
    path.write_text(local.replace(line, claimed, 1), encoding='utf-8', newline='\n')
    message = paragraphs(args.m) if args.m else 'chore(handoff): %s 開工\n' % mine[0]
    if stage([str(path)]) is None:
        return STOP
    done = commit_staged(message)
    if done:
        return done
    if git('fetch', '--quiet', 'origin').returncode:
        print('[push] 沒推：再 fetch 失敗，不知道 origin 有沒有前進；開工 commit 留在本機，這次沒有標記保護')
        return STOP
    if out('rev-parse', 'origin/' + branch) != seen:
        print('[push] 沒推：origin 在接棒後前進了，開工 commit 留在本機；照 mode-a-stop.md 的 A1 判讀，這次沒有標記保護')
        return STOP
    pushed = push_and_confirm(branch, mine)
    if pushed:
        print('[claim] push 沒成功就不是「已標記」：問使用者要不要在沒有標記保護的狀態下繼續')
        return pushed
    if args.hook:
        print(CLAIMED)
        return code
    print(NEXT_CLAIM)
    print('[next] ' + REPORT)
    print(next_steps(' ／ '.join(mine)))
    return code


def paragraphs(parts):
    """多個 -m → 一則訊息，每個一段。"""
    return '\n\n'.join(part.strip() for part in parts if part.strip()) + '\n'


def read_message(args):
    if args.m is None and args.F is None:
        raise SystemExit('要給 -m 或 -F')
    if args.F is not None and (args.m is not None or len(args.F) > 1):
        raise SystemExit('-m 跟 -F 只能用一種，-F 只能給一次；沒有改任何東西')
    message = paragraphs(args.m) if args.m is not None else (
        sys.stdin.read() if args.F[0] == '-' else pathlib.Path(args.F[0]).read_text(encoding='utf-8'))
    if not message.strip():
        raise SystemExit('commit 訊息是空的')
    return message


def holds(branch, mine, verb):
    """origin 上的「工作中」是不是 mine；不是就印原因。"""
    busy = busy_lines(origin_text(branch))
    if is_mine(busy, mine):
        return True
    print('[%s] 沒做：origin 上的「工作中」不是「%s」（%s），照共用規則 1、4 停下來；沒有改任何東西。'
          '是「%s」就先用 takeover --claim 寫開工標記' % (verb, ' ／ '.join(mine), describe(busy), FREE))
    return False


def ready(args, verb):
    """commit 與 handoff 共用的前置檢查 → (分支, 領先, 未提交清單, 身分)，或結束碼。"""
    mine = identity(args.claim)
    if mine is None:
        return bad_claim(args.claim)
    now = state()
    if now is None:
        return STOP
    branch, behind, ahead, dirty = now
    if behind:
        print('[git] 本機落後 origin %d 個 commit：先同步再%s，沒有改任何東西' % (behind, verb))
        return STOP
    return branch, ahead, dirty, mine


def commit(args):
    message = read_message(args)
    got = ready(args, '提交')
    if isinstance(got, int):
        return got
    branch, _ahead, _dirty, mine = got
    if not holds(branch, mine, 'commit'):
        return STOP
    staged = stage(args.files)
    if staged is None:
        return STOP
    code = gate()
    if code:
        return code
    return commit_staged(message) or push_and_confirm(branch, mine)


EDIT = re.compile(r'^@@ (換|刪|加|改) (.+)$')


def apply_edits(text, script):
    """照 script 改 text；→ (改好的全文, 問題清單)。有問題時全文不能用。

    一條改法一個「@@ 動作 對象」，下面到下一個 @@ 為止是新內容：換＝整行換掉、刪＝整行刪掉、加＝插在那一行後面，
    對象是那一行的開頭；改＝換掉一段字串，對象是那段字串。對象都要剛好對到一處：對錯行會改掉別的事，寧可停。
    只給行的開頭是為了少寫字，HANDOFF.md 的一行常有兩三百字。"""
    steps, problems = [], []
    for line in script.replace('\r\n', '\n').split('\n'):
        found = EDIT.match(line)
        if found:
            steps.append((found.group(1), found.group(2).rstrip(), []))
        elif line.startswith('@@'):
            problems.append('看不懂「%s」' % line)
        elif steps:
            steps[-1][2].append(line)
        elif line.strip():
            problems.append('第一個 @@ 之前有內容「%s」' % line[:40])
    if not steps:
        problems.append('沒有任何改法')
    for action, target, body in steps:
        while body and not body[-1].strip():
            body.pop()
        if action in '換加' and not body or action == '刪' and body:
            problems.append('「%s %s」%s新內容' % (action, target[:40], '不該有' if body else '沒有'))
            continue
        if action == '改':
            hits = text.count(target)
            if hits == 1:
                text = text.replace(target, '\n'.join(body), 1)
        else:
            lines = text.split('\n')
            rows = [i for i, line in enumerate(lines) if line.startswith(target)]
            hits = len(rows)
            if hits == 1:
                keep = lines[rows[0]:rows[0] + 1] if action == '加' else []
                lines[rows[0]:rows[0] + 1] = keep + body
                text = '\n'.join(lines)
        if hits != 1:
            problems.append('「%s %s」對到 %d 處，要剛好 1 處' % (action, target[:40], hits))
    return text, problems


def heavy_lines(text):
    """快滿時給模型看的清單：哪幾行大、各佔多少，由大到小；還不到目標附近或沒有大的行就回傳空字串。

    模型寫改法時算不準位元組，刪不夠就退回，多跑一趟要重讀整段對話（2026-12 部署專案 34 次交棒有 26 次）。
    每行附的開頭只對到那一行，可以直接當 @@ 的對象。標題與程式自己會改的行不列。"""
    rows, found = text.split('\n'), []
    if len(text.encode('utf-8')) <= HANDOFF_TARGET_BYTES - HEAVY_MARGIN:
        return ''
    for row in rows:
        size = len(row.encode('utf-8')) + 1
        if size < HEAVY_LINE or row.startswith(('#', VERIFIED, '- **交接時間**')) or '**工作中**' in row:
            continue
        for length in range(HEAVY_HEAD, len(row) + 1):
            head = row[:length].rstrip()
            if sum(other.startswith(head) for other in rows) == 1:
                found.append((size, head))
                break
    return ('較大的行（位元組與那一行的開頭，可以直接當 @@ 的對象；刪掉整行就少這麼多）：\n%s\n' % '\n'.join(
        '%d %s' % one for one in sorted(found, key=lambda one: -one[0]))) if found else ''


def by_hand(text):
    """HANDOFF.md 要由人或模型核對的行：去掉本程式自己會改的三行與結尾空行。"""
    return [line.rstrip() for line in text.rstrip().splitlines()
            if '**工作中**' not in line and not line.startswith(('- **交接時間**：', VERIFIED))]


def untouched(text, mine):
    """這一棒有沒有動過 HANDOFF.md：text 跟開工標記那個 commit 的版本比，中途提交過的更新也算動過。

    Antigravity CLI 漏了 --edit，標記照樣解除，過時的「還沒有 commit」留給下一棒（2027-01-02）。"""
    start = None
    for commit in git('log', '--first-parent', '--format=%H', '--', HANDOFF).stdout.split():
        old = git('show', '%s:%s' % (commit, HANDOFF)).stdout
        if not is_mine(busy_lines(old), mine):
            break
        start = old
    return start is not None and by_hand(start) == by_hand(text)


def handoff(args):
    if args.edit == '-' and args.F == ['-']:
        raise SystemExit('--edit - 跟 -F - 不能一起用：標準輸入只有一份；沒有改任何東西')
    message = read_message(args)
    got = ready(args, '交棒')
    if isinstance(got, int):
        return got
    branch, ahead, dirty, mine = got
    resumed = resume(branch, ahead, dirty, mine)
    if resumed is not None:
        return resumed
    if not holds(branch, mine, 'handoff'):
        return STOP
    if refuse_missing(args.files):      # 要在改 HANDOFF.md 之前查
        return STOP
    path = ROOT / HANDOFF
    text = path.read_text(encoding='utf-8')
    if args.edit is not None:
        script = sys.stdin.read() if args.edit == '-' else pathlib.Path(args.edit).read_text(encoding='utf-8-sig')
        text, problems = apply_edits(text, script)
        if problems:
            print('[edit] 沒交棒：--edit 有 %d 條不能用，整批沒套用，沒有改任何東西：\n%s'
                  % (len(problems), '\n'.join('  - ' + one for one in problems)))
            return STOP
    lines = text.split('\n')
    local = [i for i, line in enumerate(lines) if '**工作中**' in line]
    stamps = [i for i, line in enumerate(lines) if line.startswith('- **交接時間**：')]
    if len(local) != 1 or len(stamps) != 1:
        print('[handoff] 沒交棒：本機 %s 的「工作中」或「交接時間」不是剛好一行；沒有改任何東西' % HANDOFF)
        return STOP
    if not args.unchanged and untouched(text, mine):
        print('[handoff] 沒交棒：%s 除了程式自己改的行，跟接棒時一模一樣；沒有改任何東西。沒做事也要逐欄核對'
              '（交棒者、目前進度、未完成／下一步、驗證、懸置事項），把過時的用 --edit 一起給，重跑同一行。'
              '每一欄都核對過、真的沒有要改的，才加 --unchanged 重跑' % HANDOFF)
        return STOP
    line = lines[local[0]]
    freed = line[:line.index('：') + 1] + FREE
    size = len('\n'.join(lines).replace(line, freed, 1).encode('utf-8'))
    # 制度檢查也會擋行數，但那要等專案的測試跑完；驗證結果那一行還沒有的話，等一下會多一行。
    rows = len(text.splitlines()) + (not any(one.startswith(VERIFIED) for one in lines))
    over = []
    if size > HANDOFF_MAX_BYTES - HANDOFF_RESERVE:
        over.append('有 %d 位元組，交棒時最多 %d（上限 %d，留 %d 給下一棒的開工標記與驗證結果）' % (
            size, HANDOFF_MAX_BYTES - HANDOFF_RESERVE, HANDOFF_MAX_BYTES, HANDOFF_RESERVE))
    if rows > HANDOFF_MAX_LINES:
        over.append('有 %d 行（含驗證結果那一行），超過 %d' % (rows, HANDOFF_MAX_LINES))
    if over:
        if args.edit is not None:       # 改法留著，重跑時只要再給刪減的那幾條，不必整批重寫
            path.write_text(text, encoding='utf-8', newline='\n')
        print('[handoff] 沒交棒：%s %s；%s' % (HANDOFF, '、'.join(over), (
            '--edit 已套用到本機，重跑同一行，--edit 只給要再刪減的' if args.edit is not None
            else '先精簡再重跑，沒有改任何東西')))
        print('[handoff] 一次刪到 %d 位元組、%d 行以內，不要只刪到剛好。%s' % (
            HANDOFF_TARGET_BYTES, HANDOFF_TARGET_LINES, heavy_lines(text)))
        return STOP
    when, offset = stamp_now()
    lines[local[0]] = freed
    lines[stamps[0]] = '- **交接時間**：%s（%s）' % (when.strftime('%Y-%m-%d %H:%M'), offset)
    path.write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    print('[handoff] 本機 %s：工作中改回「%s」，%s' % (HANDOFF, FREE, lines[stamps[0]][2:]))
    files = list(args.files)
    if not any(pathlib.Path(name).resolve() == path for name in files):
        files.append(str(path))
    if stage(files) is None:
        return failed_handoff(STOP)
    code = gate()       # 先查交接檔：不到一秒；有問題就不必等專案的測試跑完才知道
    if code:
        return failed_handoff(code)
    service, service_verdict = run_check(VERIFY_STATE, reuse=True)
    value = VERIFIED + '%s %s（%s）：%s exit=%d（%s）；%s --staged 通過' % (
        PLATFORMS.get(sys.platform, sys.platform), when.strftime('%Y-%m-%d %H:%M'), offset,
        VERIFY_STATE, service, service_verdict.removeprefix('判定：'), CHECK_SYSTEM)
    if record(path, value):
        if stage(files) is None:
            return failed_handoff(STOP)
        print('[verify] %s 寫了驗證結果，再驗一次要提交的內容' % HANDOFF)
        code = gate()
        if code:
            return failed_handoff(code)
    code = commit_staged(message) or push_and_confirm(branch, None)
    if code:
        return failed_handoff(code)
    print(NEXT_HANDOFF)
    return 0


def failed_handoff(code):
    print('[handoff] 沒交棒完成：%s 的改動留在本機，照上面的原因處理後重跑（--edit 給過的不要再給）'
          '（push 失敗時交棒 commit 也留在本機，重跑同一行會直接重推它，不另提交）' % HANDOFF)
    return code


def record(path, value):
    """把交棒提交的驗證結果寫進 HANDOFF.md（取代舊的那一行，沒有就加在「驗證指令」下一行）；→ 有沒有寫。"""
    text = path.read_text(encoding='utf-8').split('\n')
    found = [i for i, line in enumerate(text) if line.startswith(VERIFIED)]
    anchor = [i for i, line in enumerate(text) if line.startswith('- **驗證指令**')]
    if len(found) == 1:
        text[found[0]] = value
    elif not found and len(anchor) == 1:
        text.insert(anchor[0] + 1, value)
    else:
        print('[handoff] 沒寫驗證結果：%s 找不到剛好一行「驗證指令」或「交棒提交的驗證」' % HANDOFF)
        return False
    path.write_text('\n'.join(text), encoding='utf-8', newline='\n')
    print('[handoff] %s 寫入：%s' % (HANDOFF, value[2:]))
    return True


def is_handoff_commit(rev, mine):
    """rev 是不是把 mine 的「工作中」改回「無（已交棒）」的那個 commit。"""
    after, before = git('show', '%s:%s' % (rev, HANDOFF)), git('show', '%s~1:%s' % (rev, HANDOFF))
    if after.returncode or before.returncode:
        return False
    return is_free(busy_lines(after.stdout)) and is_mine(busy_lines(before.stdout), mine)


def resume(branch, ahead, dirty, mine):
    """上一次 handoff 已 commit 但 push 失敗（或其實推上了）時接續 → 結束碼；不是這種情況回傳 None。"""
    if not is_handoff_commit('HEAD', mine):
        return None
    head = out('rev-parse', '--short', 'HEAD')
    if not ahead:
        if not is_free(busy_lines(origin_text(branch))):
            return None
        print('[handoff] 已交棒完成：origin 已有本 session 的交棒 commit %s，「工作中」是「%s」；沒有改任何東西'
              % (head, FREE))
        if dirty:
            print('[handoff] 但本機還有未提交或未追蹤的檔：%s；交棒完成要求本機沒有留下沒推的東西' % '；'.join(dirty[:10]))
            return STOP
        print(NEXT_HANDOFF)
        return 0
    if dirty:
        print('[handoff] 本機已有沒推上的交棒 commit %s，但還有未提交或未追蹤的檔：%s；沒有重推，先處理這些檔'
              % (head, '；'.join(dirty[:10])))
        return STOP
    if not holds(branch, mine, 'handoff'):
        return STOP
    print('[handoff] 上一次的交棒 commit 還沒推上，重推（已驗證過，不另提交、不再驗證）：')
    print(out('log', '--oneline', 'origin/%s..HEAD' % branch))
    code = push_and_confirm(branch, None)
    if code == 0:
        print(NEXT_HANDOFF)
    return code


def refuse_missing(files):
    """指定的檔在工作樹、index 與上一個 commit 都沒有（多半是檔名打錯）→ 印出來並回傳 True，什麼都不 stage。

    git rm --ignore-unmatch 對不存在的路徑也回 0；不先查，打錯的檔會被默默跳過、其餘照樣提交並推送（2026-12-22）。
    """
    missing = []
    for name in files:
        path = pathlib.Path(name).resolve()
        if path.exists() or not path.is_relative_to(ROOT):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if not (git('--literal-pathspecs', 'ls-files', '-z', '--', rel).stdout
                or git('ls-tree', '-z', 'HEAD', '--', rel).stdout):
            missing.append(name)
    if missing:
        print('[git] 找不到指定的檔：%s（工作樹、index 與上一個 commit 都沒有，檔名打錯？）；沒有 stage、沒有提交'
              % '、'.join(missing))
    return bool(missing)


def stage(files):
    """逐檔 stage（不用 -A）→ staged 清單；失敗或 staged 裡有沒指定的檔回傳 None（staged 保留）。"""
    if refuse_missing(files):
        return None
    wanted = set()
    for name in files:
        path = pathlib.Path(name).resolve()
        if not path.is_relative_to(ROOT):
            print('[git] %s 不在這個專案裡' % name)
            return None
        # 工作樹上已刪的檔照指定的路徑記成刪除；git add 一個不在 index 也不在工作樹的路徑會失敗。
        verb = ('add', '--') if path.exists() else (
            '--literal-pathspecs', 'rm', '--cached', '--ignore-unmatch', '-q', '--')
        if git(*verb, str(path)).returncode:
            print('[git] git add %s 失敗' % name)
            return None
        wanted.add(path.relative_to(ROOT).as_posix())
    staged = [name for name in git('diff', '--cached', '--name-only', '-z', check=True).stdout.split('\0') if name]
    extra = [name for name in staged if name not in wanted
             and not any(name.startswith(w.rstrip('/') + '/') for w in wanted)]
    print('[staged] ' + ('、'.join(staged) if staged else '（空）'))
    if not staged:
        print('[git] 沒有可提交的改動')
        return None
    if extra:
        print('[git] staged 裡有沒指定的檔：%s；停下來，staged 保留' % '、'.join(extra))
        return None
    return staged


def gate():
    """提交前：空白錯誤與制度檢查 --staged，都過才回 0（staged 保留）。"""
    spaces = git('diff', '--cached', '--check')
    if spaces.returncode:
        print((spaces.stdout or spaces.stderr).strip())
        print('[commit] 沒提交：git diff --cached --check 抓到空白錯誤；staged 保留')
        return STOP
    code = run_check(CHECK_SYSTEM, '--staged', '--quiet')[0]
    if code:
        print('[commit] 沒提交：%s --staged 沒通過；staged 保留' % CHECK_SYSTEM)
        return code
    return 0


def commit_staged(message):
    done = git('commit', '-q', '-F', '-', stdin=message)
    if done.returncode:
        print('[commit] 失敗：' + (done.stderr or done.stdout).strip())
        return STOP
    print('[commit] ' + out('log', '--oneline', '-1'))
    return 0


def push_and_confirm(branch, mine):
    """push 到 origin 同名分支（不 force），再 fetch 印 origin 的「工作中」。mine：push 後它應該是這個身分；
    None 表示應該是「無（已交棒）」。"""
    push = git('push', 'origin', 'HEAD:refs/heads/' + branch)
    if push.returncode:
        print('[push] 失敗，commit 留在本機：' + (push.stderr or push.stdout).strip())
        return STOP
    fetched = git('fetch', '--quiet', 'origin').returncode == 0
    head, remote = out('rev-parse', '--short', 'HEAD'), out('rev-parse', '--short', 'origin/' + branch)
    print('[push] HEAD %s，origin/%s %s%s' % (head, branch, remote, '' if head == remote else '（不一致）'))
    if not fetched:
        print('[push] push 已回報成功，但之後的 fetch 失敗：沒能再次確認 origin 現況')
    busy = busy_lines(origin_text(branch))
    print('[handoff] origin 上的 ' + ('；'.join(busy) if len(busy) == 1 else
                                      '「工作中」不是剛好一行（%d 行），停下來查' % len(busy)))
    expected = is_free(busy) if mine is None else is_mine(busy, mine)
    if len(busy) == 1 and not expected:
        print('[handoff] origin 上的「工作中」跟預期不同，停下來查')
    return 0 if head == remote and expected else STOP


def hold_folder():
    """同一個資料夾一次只讓一支會寫檔的程式跑 → (能不能往下做, 要留到結束的鎖)。

    兩個 session 同時接棒時，一支會讀到另一支寫到一半的 HANDOFF.md，把空檔推上 origin（2026-12-23）。
    用作業系統的檔案鎖：程式結束或被殺就自動放掉，留下的空檔不必清。鎖不了（沙箱不准寫 .git、檔案系統不支援）
    不是有人在跑，說一聲、照沒有鎖的時候做；真的寫不了，後面的 git 會停。"""
    handle = None
    try:
        handle = open(ROOT / out('rev-parse', '--git-path', 'handoff-mutex'), 'a')
        try:
            import fcntl
        except ImportError:         # Windows
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if handle and error.errno in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
            handle.close()
            print('[lock] 停：同一個資料夾有另一支接棒、提交或交棒程式正在跑；沒有改任何東西，等它跑完再重跑同一行')
            return False, None
        print('[lock] 沒鎖上（%s），照常往下做；這段時間不要在同一個資料夾開另一個 session 接棒或交棒' % error)
    return True, handle


def main():
    # Windows 沒帶 -X utf8 時照系統編碼（如 cp950）讀寫，工具照 UTF-8 讀就是亂碼（2027-01-02 Codex CLI）。
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding='utf-8', errors=stream.errors)
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('takeover')
    t.add_argument('--claim', help='把 origin 上空著的「工作中」寫成這個身分並 push（機器 ／ 工具 ／ session 名）')
    t.add_argument('-m', action='append', help='開工標記的 commit 訊息，可給多次')
    t.add_argument('--hook', action='store_true', help='由接棒的 hook 呼叫：不印改名、回報與交棒步驟')
    for name in ('commit', 'handoff'):
        p = sub.add_parser(name)
        p.add_argument('--claim', required=True, help='本 session 開工時寫的身分；跟 origin 上的「工作中」不同就停')
        p.add_argument('-m', action='append', help='commit 訊息，可給多次，每個一段')
        p.add_argument('-F', action='append', help='從檔案讀 commit 訊息；- 是標準輸入')
        if name == 'handoff':
            p.add_argument('--edit', help='套用到 HANDOFF.md 的改法：檔名，或 - 表示標準輸入')
            p.add_argument('--unchanged', action='store_true', help='逐欄核對過，HANDOFF.md 真的沒有要改的')
        p.add_argument('files', nargs='+' if name == 'commit' else '*')
    args = parser.parse_args()
    global rerun
    rerun = bool(os.environ.pop(SETTLED, None))
    lock = None
    # 只讀的接棒不寫檔，不必等；換過分支後重跑的那支，鎖還在叫它的那支手上。
    if (args.cmd != 'takeover' or args.claim is not None) and not rerun:
        free, lock = hold_folder()
        if not free:
            return STOP
    try:
        return {'takeover': takeover, 'commit': commit, 'handoff': handoff}[args.cmd](args)
    finally:
        if lock:
            lock.close()


if __name__ == '__main__':
    sys.exit(main())
