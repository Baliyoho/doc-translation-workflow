#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一鍵現況查證（交接用）。把接手查證從 5+ 個 AI 回合壓到 1 個回合（省 token）。

用法（專案根目錄執行）：
  python -X utf8 tools/verify_state.py

輸出＝緊湊 key=value 事實快照 ＋ 最後一行判定；與 HANDOFF.md「專案驗證與期望快照」比對
即完成查證。腳本不判斷**期望值**（那放 HANDOFF，會隨進度變，避免兩處維護）——但
**「這一項失敗了」「這一項沒驗到」本身就是事實**，所以一定會反映在結束碼上。

每項檢查保留細的狀態，共五種：
  PASS           ＝ 通過
  FAIL           ＝ 服務回答了，但答得不對（HTTP 非預期、命令非零退出、expect 沒出現）
  ERROR          ＝ 根本沒問到（連線失敗、timeout、未預期例外）——不要自己推論成「未配置」
  SKIP           ＝ 這台機器缺配置（憑證、BASE、執行檔）
  NOT_CONFIGURED ＝ 還沒填任何檢查項
最後一行只用三種判定：PASS 是通過；FAIL 是未達成；ERROR、SKIP、NOT_CONFIGURED 是未驗證。
結束碼：0 全部通過、1 有未驗證、2 有未達成（兩者都有時回 2）。
**沒驗到不等於通過**：舊版缺配置、還沒填檢查項都回 0，「exit 0 就算驗過」的下游流程會
把沒查的東西當成查過；更早的版本連命令非零退出都回 0。

source: src/kit v2026-12-18.2 — 初裝範本版本。
安裝後整份檔案由專案維護，骨架更新不覆寫。可依專案需要調整檢查項或包裝自己的驗證命令。
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

# ── 專案設定（依本專案驗證需求維護）──────────────────────────
BASE = os.environ.get('PROJECT_BASE_URL', '').strip()   # 選用：設了才加驗執行中的閱讀器 /api/health
SECRET_FILE = '.env'                                    # 憑證來源檔
SECRET_KEY = 'GEMINI_API_KEY'                           # 檔內的變數名（僅供 mask 遮罩用）

# (顯示名稱, 相對路徑或完整 URL, 是否需要憑證[, 預期])
# 僅在有設定 PROJECT_BASE_URL 時啟用，避免離線環境出現無意義 SKIP。
HTTP_CHECKS = [
    ('health', '/api/health', False, '"ok"'),
] if BASE else []

_CHECK_GLOSSARY = """\
import json, pathlib
p = pathlib.Path('src/glossary_seed.json')
rows = json.loads(p.read_text(encoding='utf-8'))
assert isinstance(rows, list) and len(rows) > 0, 'glossary must be non-empty list'
seen = set()
for i, r in enumerate(rows):
    en = str(r.get('term_en', '')).strip()
    zh = str(r.get('term_zh', '')).strip()
    assert en and zh, f'row {i} missing term_en/term_zh'
    k = en.lower()
    assert k not in seen, f'duplicate term_en: {en}'
    seen.add(k)
print(f'{len(rows)} terms ok')
"""

_CHECK_GITIGNORE = """\
import pathlib
lines = {
    l.strip()
    for l in pathlib.Path('.gitignore').read_text(encoding='utf-8').splitlines()
    if l.strip() and not l.strip().startswith('#')
}
req = {'.env', 'source/', 'test_samples/', 'pilot_data/', 'data/'}
missing = sorted(req - lines)
assert not missing, f'missing .gitignore rules: {missing}'
print(f'{len(req)} required ignore rules ok')
"""

_CHECK_CLI_HELP = """\
import subprocess, sys
scripts = ['src/run_pipeline.py', 'src/archive_cli.py', 'src/server.py']
for s in scripts:
    p = subprocess.run(
        [sys.executable, '-X', 'utf8', s, '--help'],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30,
    )
    assert p.returncode == 0, f'{s} --help rc={p.returncode}: {p.stderr[:120]}'
print(f'{len(scripts)} cli entrypoints ok')
"""

# (顯示名稱, 命令 list)
CMD_CHECKS = [
    ('unittest', [sys.executable, '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests']),
    ('web_js_syntax', ['node', '--check', 'src/web/app.js']),
    ('py_compile', [sys.executable, '-X', 'utf8', '-m', 'compileall', '-q', 'src', 'tests', 'tools']),
    ('cli_help', [sys.executable, '-X', 'utf8', '-c', _CHECK_CLI_HELP]),
    ('glossary_seed', [sys.executable, '-X', 'utf8', '-c', _CHECK_GLOSSARY]),
    ('gitignore_safety', [sys.executable, '-X', 'utf8', '-c', _CHECK_GITIGNORE]),
]
# ── 專案設定結束 ──────────────────────────────────────────────

OK_STATUS = range(200, 300)
_SECRET = None


def read_secret():
    """從 SECRET_FILE 讀憑證；讀不到回 None（呼叫端標 SKIPPED，不得自行找憑證）。"""
    try:
        for line in open(SECRET_FILE, encoding='utf-8'):
            if line.startswith(SECRET_KEY + '='):
                return line.split('=', 1)[1].strip()
    except OSError:
        pass
    return None


def mask(text):
    """把憑證值從要印出來的字串裡遮掉。

    這一層是必要的，因為印出來的東西有兩個來源不在我們控制下：命令的 stdout／stderr，
    以及例外訊息（urllib 的錯誤字串會帶上整個 URL，而有些服務把 token 放在 query）。
    交接快照會被貼進 HANDOFF、貼進對話、貼進 issue——祕密只要漏一次就等於洩漏。
    """
    if not _SECRET or len(_SECRET) < 4:
        return text
    return text.replace(_SECRET, '***')


def say(line):
    print(mask(line))


def http(name, path, key, expect=None):
    url = path if path.startswith('http') else BASE.rstrip('/') + path
    req = urllib.request.Request(url)
    if key:
        req.add_header('Authorization', f'Bearer {key}')
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(4000).decode('utf-8', 'replace')
            try:
                data = json.loads(body)
                brief = str(len(data)) + ' items' if isinstance(data, list) else 'json ok'
            except json.JSONDecodeError:
                brief = f'{len(body)} bytes'
            if isinstance(expect, int) and r.status != expect:
                say(f'{name}=FAIL http={r.status} 預期 {expect}')
                return 'FAIL'
            if isinstance(expect, str) and expect not in body:
                say(f'{name}=FAIL http={r.status} 回應裡沒有「{expect}」 {brief}')
                return 'FAIL'
            if expect is None and r.status not in OK_STATUS:
                say(f'{name}=FAIL http={r.status} {brief}')
                return 'FAIL'
            say(f'{name}=PASS http={r.status} {brief}')
            return 'PASS'
    except urllib.error.HTTPError as e:
        # 4xx／5xx 也是回答。expect 指定了這個碼就算通過（驗「401 保護生效」用）。
        if isinstance(expect, int) and e.code == expect:
            say(f'{name}=PASS http={e.code}（預期）')
            return 'PASS'
        say(f'{name}=FAIL http={e.code}')
        return 'FAIL'
    except Exception as e:                      # 連線層錯誤：印事實，不下「未配置」結論
        say(f'{name}=ERROR {type(e).__name__}: {e}')
        return 'ERROR'


def cmd(name, argv):
    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=120,
        )
        # 先遮罩完整字串，再做換行整理與截斷，否則憑證跨摘要邊界會洩出前綴。
        out_lines = [l.strip() for l in mask(p.stdout).strip().splitlines() if l.strip()]
        err_lines = [l.strip() for l in mask(p.stderr).strip().splitlines() if l.strip()]
        if name == 'unittest' and err_lines:
            # unittest 將 "Ran N tests ... OK" 輸出於 stderr，優先保留尾端摘要
            summary = [l for l in err_lines if not set(l) <= {'-', '.'}]
            tail = ' | '.join(summary[-2:])[:240]
        else:
            out = ' | '.join(out_lines)
            err = ' | '.join(err_lines)
            tail = out[:300] or err[:200]
        # 非零退出碼**不得被吞掉**：舊版只印 `=rc7` 然後回 0（2026-11-02 改）。
        status = 'PASS' if p.returncode == 0 else 'FAIL'
        say(f'{name}={status} rc{p.returncode} {tail}'.rstrip())
        return status
    except FileNotFoundError:
        say(f'{name}=SKIP（本機沒有 {argv[0]}）')
        return 'SKIP'
    except Exception as e:
        say(f'{name}=ERROR {type(e).__name__}: {e}')
        return 'ERROR'


def verdict(results):
    """三種判定：有 FAIL 是未達成（2），有 ERROR／SKIP／NOT_CONFIGURED 是未驗證（1），否則通過（0）。"""
    failed = [n for n, s in results if s == 'FAIL']
    unverified = [n for n, s in results if s in ('ERROR', 'SKIP', 'NOT_CONFIGURED')]
    if failed:
        line = '判定：未達成——%d 項沒通過（%s）' % (len(failed), '、'.join(failed))
        if unverified:
            line += '；另有 %d 項未驗證（%s）' % (len(unverified), '、'.join(unverified))
        return 2, line
    if unverified:
        return 1, ('判定：未驗證——%d 項沒驗到（%s），沒驗到不等於通過'
                   % (len(unverified), '、'.join(unverified)))
    return 0, '判定：通過——%d 項全部通過' % len(results)


def main(argv=None):
    global _SECRET
    ap = argparse.ArgumentParser()
    ap.parse_args(argv)

    if not HTTP_CHECKS and not CMD_CHECKS:
        print('verify_state=NOT_CONFIGURED（尚未填 HTTP_CHECKS／CMD_CHECKS，見本檔頂端）')
        code, line = verdict([('verify_state', 'NOT_CONFIGURED')])
        print(line)
        return code

    _SECRET = read_secret()
    results = []
    for entry in HTTP_CHECKS:
        name, path, need_key = entry[0], entry[1], entry[2]
        expect = entry[3] if len(entry) > 3 else None
        if need_key and not _SECRET:
            say(f'{name}=SKIP（{SECRET_FILE} 沒有 {SECRET_KEY}'
                '——先確認是不是設定沒帶到，再下結論）')
            results.append((name, 'SKIP'))
            continue
        if not BASE and not path.startswith('http'):
            say(f'{name}=SKIP（未設 PROJECT_BASE_URL）')
            results.append((name, 'SKIP'))
            continue
        results.append((name, http(name, path, _SECRET if need_key else None, expect)))

    for entry in CMD_CHECKS:
        results.append((entry[0], cmd(entry[0], entry[1])))

    tally = {}
    for _, status in results:
        tally[status] = tally.get(status, 0) + 1
    print('verify_state=' + ' '.join(
        '%s:%d' % (s, tally[s]) for s in ('PASS', 'FAIL', 'ERROR', 'SKIP') if tally.get(s)))
    code, line = verdict(results)
    print(line)
    return code


if __name__ == '__main__':
    sys.exit(main())
