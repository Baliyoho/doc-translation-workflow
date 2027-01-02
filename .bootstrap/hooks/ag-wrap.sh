#!/usr/bin/env bash
# source: src/kit v2027-01-02 — Antigravity transport only. Keep policy in the shared hooks.
set -eu
cd "$(dirname "$0")/../.."
# PreInvocation 每次呼叫模型前都會觸發：最近一則訊息沒提到接棒就不起 Python。
if [ "${1:-}" = handoff-turn.sh ]; then
  payload=$(cat)
  case "$payload" in
    *接棒*|*u63a5*) exec <<< "$payload" ;;
    *) printf '{}\n'; exit 0 ;;
  esac
fi
for py in python3 python; do
  if "$py" -X utf8 -c 'import sys; sys.exit(sys.version_info < (3, 8))' </dev/null 2>/dev/null; then
    exec "$py" -X utf8 -c '
import json, subprocess, sys

def adapt(script):
    event = json.load(sys.stdin)
    if not isinstance(event, dict):
        return {}
    kind = event.get("hookEventName")
    if script == "git-freshness.sh" and kind == "SessionStart":
        raw = subprocess.check_output([sys.argv[2], ".bootstrap/hooks/git-freshness.sh"], input=b"")
        if not raw.strip():
            return {}
        facts = json.loads(raw)["hookSpecificOutput"]["additionalContext"]
        return {"injectSteps": [{"systemMessage": {"systemMessage": facts}}]}
    if script == "pre-push-handoff.sh" and kind == "PreToolUse":
        tool = event.get("toolCall")
        if not isinstance(tool, dict) or tool.get("name") != "run_command":
            return {}
        args = tool.get("args")
        command = args.get("CommandLine") if isinstance(args, dict) else None
        if not isinstance(command, str):
            return {}
        body = json.dumps({"tool_input": {"command": command}}).encode()
        result = subprocess.run([sys.argv[2], ".bootstrap/hooks/pre-push-handoff.sh"],
                                input=body, capture_output=True)
        if result.returncode == 2:
            return {"decision": "deny", "reason": result.stderr.decode("utf-8")}
        if result.returncode == 0:
            return {"decision": "allow"}
    if script == "handoff-turn.sh" and kind == "PreInvocation":
        # Only the first model call of a turn; subagents share the workspace but not the handoff.
        talk = event.get("conversationId")
        if event.get("invocationNum") != 0 or event.get("rootConversationId") not in (None, "", talk):
            return {}
        body = json.dumps({"prompt": event.get("lastUserInput") or "", "session_id": talk or ""}).encode()
        raw = subprocess.check_output([sys.argv[2], ".bootstrap/hooks/handoff-turn.sh", "prompt", "antigravity"], input=body)
        if not raw.strip():
            return {}
        text = json.loads(raw)["hookSpecificOutput"]["additionalContext"]
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return {}

try:
    print(json.dumps(adapt(sys.argv[1])))
except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError):
    print("{}")
' "${1:-}" "$BASH"
  fi
done
printf '{}\n'
