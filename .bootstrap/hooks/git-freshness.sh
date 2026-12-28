#!/usr/bin/env bash
# source: src/kit v2026-12-24.1 — 權威版在範本，改這裡之前先改範本再同步各專案。
# SessionStart hook：fetch 一次，只報事實，不下指示。
# 用 SessionStart JSON 把最多 5 行 [facts] 放進 context；Codex 會把裸的 [facts] 誤認為壞 JSON。只讀：不 pull、不 push、不寫任何檔。
# 怎麼判讀交給模型與 AGENTS.md 的共用制度；舊版的判讀表、全綠行與工具身分猜測在 2026-11-13 移除，
# 理由與 E1 對照實測見 project-bootstrap 的 experiments/handoff-ab/RESULTS.md。

cd "$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null) || exit 0
me=${HOSTNAME:-$(hostname 2>/dev/null || uname -n 2>/dev/null)}

facts=''
emit() { facts="${facts}${facts:+
}$1"; }
finish() {
  local py json output
  [ -n "$facts" ] || return
  json='import json, sys
print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": sys.stdin.read()}}, ensure_ascii=False))'
  # Windows 的 python3 可能只是一個 PATH 找得到、實際執行會失敗的別名。它沒讀輸入就結束時，printf 會抱怨 Broken pipe，不是錯誤，不印。
  for py in python3 python; do
    if output=$(printf '%s' "$facts" 2>/dev/null | "$py" -X utf8 -c "$json" 2>/dev/null) && [ -n "$output" ]; then
      printf '%s\n' "$output"
      return
    fi
  done
  printf '%s\n' 'Git facts unavailable: neither python3 nor python could encode SessionStart JSON' >&2
  exit 1
}
trap finish EXIT

# 第 1 行：時間（含 session 名用的 MM.DD.HH）、本機、分支
emit "[facts] 時間 $(date '+%Y-%m-%d %H:%M %z')（session 名用 $(date +%m.%d.%H)）；本機 ${me}；分支 ${branch}"

# 第 2 行：與 origin 的關係
# 背景 fetch（IDE 的 git.autofetch 等）同時在跑會撞 .lock：等 2 秒重試一次。
# 仍失敗就印 git 的第一行錯誤；殘留的 .lock 不自動刪，那可能是別的程序正在用。
fetch_origin() { fetch_err=$(git fetch --quiet origin 2>&1); }
fetch_ok=1
retried=''
if ! fetch_origin; then
  fetch_ok=0
  case $fetch_err in
    *'cannot lock'*|*'.lock'*)
      sleep 2
      retried='，等 2 秒重試過一次'
      fetch_origin && fetch_ok=1 ;;
  esac
fi
if [ "$fetch_ok" -eq 0 ]; then
  reason=$(printf '%s\n' "$fetch_err" | tr -d '\r' | grep -m1 -E '^(fatal|error):')
  [ -n "$reason" ] || reason=$(printf '%s\n' "$fetch_err" | tr -d '\r' | grep -m1 '[^[:space:]]')
  emit "[facts] fetch origin 失敗：不知道本機是不是最新（${reason:-git 沒印原因}${retried}）"
  exit 0
fi
counts=$(git rev-list --left-right --count "origin/${branch}...HEAD" 2>/dev/null)
dirty=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
if [ -z "$counts" ]; then
  emit "[facts] origin 上沒有分支 ${branch}；未提交或未追蹤 ${dirty} 個檔"
  exit 0
fi
behind=$(echo "$counts" | awk '{print $1}')
ahead=$(echo "$counts" | awk '{print $2}')
# 讀 origin 的、不讀本機的：此刻還沒 pull，本機那份可能是舊的。第 3 行也用這份。
remote_handoff=$(git show "origin/${branch}:HANDOFF.md" 2>/dev/null)
# 本機那份跟 origin 不同也是事實：落後時先讀本機那份，會照舊進度做事。
stale=''
if [ -n "$remote_handoff" ] && [ -f HANDOFF.md ] \
  && [ "$(printf '%s' "$remote_handoff" | tr -d '\r')" != "$(tr -d '\r' < HANDOFF.md)" ]; then
  stale='；本機 HANDOFF.md 跟 origin 那份不同'
fi
emit "[facts] 已 fetch：本機落後 origin/${branch} ${behind} 個 commit、領先 ${ahead} 個（origin=$(git rev-parse --short "origin/${branch}" 2>/dev/null)）；未提交或未追蹤 ${dirty} 個檔${stale}"

# 第 3 行：origin 那份 HANDOFF 的「工作中」。
# 照原文印出，不解析、不判讀；有幾列就說幾列，讓重複的欄位看得見。
if [ -n "$remote_handoff" ]; then
  busy=$(printf '%s\n' "$remote_handoff" | grep -F '**工作中**')
  busy_n=$(printf '%s\n' "$busy" | grep -c '[^[:space:]]' || true)
  if [ "$busy_n" -gt 1 ]; then
    emit "[facts] origin 上的 HANDOFF 有 ${busy_n} 列「工作中」，第一列：$(printf '%s\n' "$busy" | head -1)"
  else
    emit "[facts] origin 上的 HANDOFF：${busy:-讀不到「工作中」那一行}"
  fi
fi

# 第 4 行（非預設分支、有新條目才印）：本分支分出之後，預設分支的歷史紀錄「前提變更」一節新增的條目。
# 別的分支改了兩邊都依賴的前提並合進預設分支，這條分支的接棒者要在開工時就知道。
# 只比條目在不在（只往後加），一筆印標題，多筆印條數與最新一筆，全文在那一節。
main=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null)
main=${main#origin/}
[ -n "$main" ] || main=main
if [ "$branch" != "$main" ] && base=$(git merge-base HEAD "origin/${main}" 2>/dev/null); then
  premises() {
    git show "$1:docs/history.md" 2>/dev/null \
      | awk '/^## 前提變更/{f=1;next} /^## /{f=0} f && /^- / && $0 != "- 無。"'
  }
  old=$(premises "$base")
  new=$(premises "origin/${main}" | while IFS= read -r line; do
    printf '%s\n' "$old" | grep -qxF -- "$line" || printf '%s\n' "$line"
  done)
  new_n=$(printf '%s' "$new" | grep -c '^- ' || true)
  if [ "$new_n" -gt 0 ]; then
    last=$(printf '%s\n' "$new" | tail -1)
    title=$(printf '%s\n' "$last" | sed -n 's/^- \*\*\([^*]*\)\*\*.*/\1/p')
    [ -n "$title" ] || title=${last#- }
    if [ "$new_n" -eq 1 ]; then
      emit "[facts] 本分支分出後 origin/${main} 的前提變了：${title}（docs/history.md「前提變更」）"
    else
      emit "[facts] 本分支分出後 origin/${main} 的前提變了 ${new_n} 筆，最新：${title}（其餘見 docs/history.md「前提變更」）"
    fi
  fi
fi

# 第 5 行（有差異才印）：共用制度的版本與上游不同，或家目錄的 handoff skill 跟專案那份不同；兩件都有時併成一行。
notes=""
note() { notes="${notes}${notes:+；}$1"; }
# 版本取自 AGENTS.md 共用制度開始標記裡的 source: 標記。抓不到（離線、沒有 curl）就安靜跳過。
# 結果快取 12 小時。關掉：BOOTSTRAP_VERSION_CHECK=off
UPSTREAM_VERSION_URL=https://raw.githubusercontent.com/Baliyoho/project-bootstrap/main/VERSION  # fork 的人改這一行
if [ "${BOOTSTRAP_VERSION_CHECK:-}" != off ] && [ -f AGENTS.md ]; then
  # 2026-12-08 起標記寫 src/kit；還沒更新共用制度的專案仍是 PROJECT-BOOTSTRAP.md，兩種都認。
  mine=$(sed -n 's|.*共用制度開始 source: src/kit v\([0-9][0-9.-]*\).*|\1|p' AGENTS.md | head -1)
  [ -n "$mine" ] || mine=$(sed -n 's|.*共用制度開始 source: PROJECT-BOOTSTRAP\.md v\([0-9][0-9.-]*\).*|\1|p' AGENTS.md | head -1)
  cache=.claude/.bootstrap-version
  # 本 repo 的 origin/main 已在上面成功 fetch；只在它確為權威來源時讀取該 ref。
  # 其他專案沒有這個 ref，仍沿用 12 小時快取與上游 HTTP。
  origin_url=$(git remote get-url origin 2>/dev/null)
  authority=0
  case "$origin_url" in
    https://github.com/Baliyoho/project-bootstrap|https://github.com/Baliyoho/project-bootstrap.git|git@github.com:Baliyoho/project-bootstrap|git@github.com:Baliyoho/project-bootstrap.git)
      authority=1
      latest=$(git show origin/main:VERSION 2>/dev/null | tr -d '\r\n \t') ;;
  esac
  if [ "$authority" -eq 1 ]; then
    if [[ "$latest" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}(\.[0-9]+)?$ ]]; then
      printf '%s' "$latest" > "$cache" 2>/dev/null
    else
      latest=''
    fi
  else
    if [ -n "$(find "$cache" -mmin -720 2>/dev/null)" ]; then
      latest=$(cat "$cache" 2>/dev/null)
    else
      latest=$(curl -fsS --max-time 5 "$UPSTREAM_VERSION_URL" 2>/dev/null | tr -d '\r\n \t')
      if [[ "$latest" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}(\.[0-9]+)?$ ]]; then
        printf '%s' "$latest" > "$cache" 2>/dev/null
      fi
    fi
  fi
  [[ "$latest" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}(\.[0-9]+)?$ ]] || latest=''
  # 版本號是 YYYY-MM-DD 或 YYYY-MM-DD.N；序號補成三位數後日期與序號能一起比字典序。
  verkey() {
    _d=${1%%.*}
    _n=${1#"$_d"}
    _n=${_n#.}
    [ -n "$_n" ] || _n=0
    case $_n in *[!0-9]*) _n=0 ;; esac
    printf '%s.%03d' "$_d" "$_n"
  }
  if [ -n "$mine" ] && [ -n "$latest" ]; then
    km=$(verkey "$mine")
    kl=$(verkey "$latest")
    if [ "$km" != "$kl" ]; then
      if [ "$(printf '%s\n%s\n' "$km" "$kl" | sort | head -1)" = "$km" ]; then
        note "共用制度落後：本機 v${mine}，上游 v${latest}（更新方法見 project-bootstrap 的 README）"
      else
        note "共用制度比上游新：本機 v${mine}，上游 v${latest}"
      fi
    fi
  fi
fi

# 家目錄的 handoff skill 與專案那份不同：實測 Claude Code 2.1.321 會用家目錄那份蓋掉專案的同名 skill。逐檔比內容，只有一邊有的檔也算不同。
home_skill=${HOME:-}/.claude/skills/handoff
if [ -f .bootstrap/handoff/SKILL.md ] && [ -n "${HOME:-}" ] && [ -d "$home_skill" ]; then
  skill_diff=''
  for f in .bootstrap/handoff/*.md "$home_skill"/*.md; do
    [ -f "$f" ] || continue
    name=${f##*/}
    case " $skill_diff " in *" $name "*) continue ;; esac
    cmp -s ".bootstrap/handoff/$name" "$home_skill/$name" || skill_diff="$skill_diff $name"
  done
  [ -n "$skill_diff" ] && note "家目錄 ~/.claude/skills/handoff/ 與本專案的 handoff skill 不同（${skill_diff# }）；Claude Code 載入的是家目錄那份"
fi
[ -n "$notes" ] && emit "[facts] ${notes}"
exit 0
