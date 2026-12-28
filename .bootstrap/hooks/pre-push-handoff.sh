#!/usr/bin/env bash
# PreToolUse hook：AI push 提醒（不是 Git 原生 pre-push／發布保證）
# 起因：push 完才想起沒寫 HANDOFF，下一棒拿到過期狀態。
# 只看殼層指令（tool_input.command）裡的字面 git push、目前分支與 origin 追蹤 ref，不解析選項／remote／refspec。
# GUI／script 可能漏判，指令裡僅提到 git push 也可能誤擋；檢查已提交的 HANDOFF 差異，
# 同一條指令先 git commit 再 push 時，也看這次要提交的內容。
# origin 沒人開工時，整批提交裡沒有任何一版 HANDOFF 寫過開工標記就擋，改了 HANDOFF 的別處也一樣（跳過開工）。
# 其他情況（非 push 指令、非殼層工具、feature 分支中途推進度、判斷不了）一律放行——寧可漏擋，不要誤擋。
# 退出碼：0＝放行；2＝擋下並把 stderr 交給模型（模型會看到訊息並改走交棒程序）。
# 停用：啟動 AI 工具前，在它的環境設 HANDOFF_HOOK=off。寫在 git push 指令前面無效：hook 在指令執行前跑，讀的是工具的環境。
# source: src/kit v2026-12-24.1 — 權威版在範本，改這裡之前先改範本再同步各專案。

[ "$HANDOFF_HOOK" = "off" ] && exit 0

payload=$(cat 2>/dev/null)
case "$payload" in
  *'git push'*) ;;
  *) exit 0 ;;
esac
# 2026-11-12：只看 "command" 這個欄位，不看整段 payload。Codex 的 PreToolUse
# 沒有 matcher（3.17），每個工具呼叫都會跑到這裡；舊版拿整段 stdin 比對，編輯工具的內容只要
# 提到 git push 就被擋，Claude Code（matcher 只放殼層工具）卻不會，兩個工具結果不同。
# 欄位值可能是 JSON 字串或字串陣列，兩種都收；JSON 字串裡的 \" 跳脫不會讓比對提早結束。
# 只用 grep、不另外依賴直譯器：這支會被抄進各專案，Git Bash 只保證有 grep。
cmd=$(printf '%s' "$payload" \
  | grep -oE '"command"[[:space:]]*:[[:space:]]*("([^"\\]|\\.)*"|\[([^]"]|"([^"\\]|\\.)*")*\])')
printf '%s' "$cmd" \
  | grep -qF 'git push' || exit 0
# 2026-12-19：模型常把 git add、git commit、git push 串成一條指令。hook 在整條指令執行前就跑，
# 當下 commit 還不存在，舊版判成「沒有要推的」而放行（macOS 兩工具實測都如此）。
# 指令裡有 git commit 時，改看這次要提交的：HANDOFF 已 staged，或指令裡寫了 HANDOFF.md。
# 2026-12-22：先拿掉雙引號裡的字（多半是提交訊息），而且 git push 要接在 && || ; ( 或換行後面才算串接；
# 只在提交訊息裡提到 git push 的單純 commit 不擋。包在 bash -c "…" 裡的串接會漏擋，照「寧可漏擋」。
bare=$(printf '%s' "$cmd" | LC_ALL=C sed -E 's/\\"([^"\\]|\\[^"])*\\"//g')
pending=
printf '%s' "$bare" | grep -qF 'git commit' \
  && printf '%s' "$bare" | grep -qE '(&&|\|\||;|\(|\\n)[[:space:]]*git push' && pending=1

root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
cd "$root" || exit 0
[ -f HANDOFF.md ] || exit 0                    # 沒有這套交接制度就不管

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null) || exit 0
main=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null)
main=${main#origin/}
[ -n "$main" ] || main=main
[ "$branch" = "$main" ] || exit 0               # feature 分支中途推進度不擋

git rev-parse --quiet --verify "refs/remotes/origin/$branch" >/dev/null 2>&1 || exit 0
[ -n "$pending" ] || [ -n "$(git rev-list "origin/$branch..HEAD" 2>/dev/null)" ] || exit 0   # 沒有要推的 commit
# 2026-11-12：origin 上的「工作中」不是「無（已交棒）」＝有人開工、還沒交棒，
# 這次 push 是中途安全點，不必更新 HANDOFF。看不出是哪個 session，別台機器的標記也會放行——
# 那種情況本該在 A2.5 停下，這支只是提醒，寧可漏擋。沒有這一欄或讀不到 origin 的檔都照舊往下查。
git show "origin/$branch:HANDOFF.md" 2>/dev/null | grep -F '**工作中**' | grep -vqF '無（已交棒）' && exit 0

# 2026-12-23：origin 沒人開工時，這批提交只要有一版 HANDOFF 寫過開工標記就放行（含開工後又交棒、合併開過工的分支）。
claim() { grep -F '**工作中**' | grep -vqF '無（已交棒）'; }
for c in $(git rev-list --full-history "origin/$branch..HEAD" -- HANDOFF.md 2>/dev/null); do
  git show "$c:HANDOFF.md" 2>/dev/null | claim && exit 0
done

touched=                                       # 這次推送改了 HANDOFF.md
changed=$(git diff --name-only "origin/$branch..HEAD" 2>/dev/null)
printf '%s\n' "$changed" | grep -qx 'HANDOFF.md' && touched=1
if [ -n "$pending" ]; then
  # 已 staged 的看 index；指令會帶進去的看工作樹。
  if git diff --cached --name-only 2>/dev/null | grep -qx 'HANDOFF.md'; then
    touched=1
    git show ':HANDOFF.md' 2>/dev/null | claim && exit 0
  fi
  # git commit -a、git add -A／-u／. 會把改過的 HANDOFF.md 一起帶進這次提交
  if printf '%s' "$cmd" | grep -qF 'HANDOFF.md' \
    || { printf '%s' "$bare" \
      | grep -qE 'git (commit[^&|;]*[[:space:]](-[A-Za-z]*a[A-Za-z]*|--all)|add[[:space:]]+(-A|--all|-u|\.))([[:space:]"\\]|$)' \
      && ! git diff --quiet -- HANDOFF.md 2>/dev/null; }; then
    claim < HANDOFF.md && exit 0
    # 指令提到 HANDOFF.md、檔案卻還沒改：可能是同一條指令才要寫開工標記，現在看不出來，放行。
    [ -n "$touched" ] || ! git diff --quiet HEAD -- HANDOFF.md 2>/dev/null || exit 0
    touched=1
  fi
fi
# 未提交的 staged／unstaged 修改不會隨 push 上傳，不可據此放行；例外只有上面「同一條指令會先提交」那段。
if [ -n "$touched" ]; then
  # origin 的 HANDOFF 沒有「工作中」這一欄就判斷不了，放行。
  git show "origin/$branch:HANDOFF.md" 2>/dev/null | grep -F '**工作中**' | grep -qF '無（已交棒）' || exit 0
  >&2 echo "[handoff-check] AI push 提醒：這次推送改了 HANDOFF.md，整批提交卻都沒有開工標記；origin 的「工作中」是「無（已交棒）」，別台機器看不出你在做。"
  >&2 echo "[handoff-check] 先 git fetch：origin 已前進或已有人開工，就停下來問使用者。沒有的話，照 A5 把 HANDOFF.md 的「工作中」寫成自己、提交，再推一次；要交棒再照 B 模式把它改回來。"
  >&2 echo "[handoff-check] 不要為了通過而繞過；在指令前面加 HANDOFF_HOOK=off 無效。"
  exit 2
fi

>&2 echo "[handoff-check] AI push 提醒：目前 $branch 相對 origin 的已提交差異（含這條指令要先提交的）沒有更新 HANDOFF.md（沒要提交的修改不算）。"
>&2 echo "[handoff-check] origin 的「工作中」是「無（已交棒）」：中途 push 先照 A5 寫開工標記再推；使用者要求交棒才走 handoff skill 的 B 模式並在 B7 驗最終快照。"
>&2 echo "[handoff-check] 若真的只是中途推進度：改推 feature 分支；不能改就停下來問使用者。在指令前面加 HANDOFF_HOOK=off 無效。"
exit 2
