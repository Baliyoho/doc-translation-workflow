#!/usr/bin/env bash
# source: src/kit v2026-12-24.1 — Antigravity transport only. Keep policy in the shared hooks.
set -eu
cd "$(dirname "$0")/../.."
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
    return {}

try:
    print(json.dumps(adapt(sys.argv[1])))
except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError):
    print("{}")
' "${1:-}" "$BASH"
  fi
done
printf '{}\n'
