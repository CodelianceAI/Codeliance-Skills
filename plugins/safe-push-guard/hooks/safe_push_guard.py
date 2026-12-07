"""PreToolUse hook: refuse a Bash call that runs safe-push.sh with any shell operator.

safe-push.sh blocks while it waits on CI and deploys, and prints its progress as it goes.
Behind a pipe or redirect that progress is invisible while the session is blocked on it;
chained or backgrounded, its exit status is lost or misread. So it runs bare: environment
assignments before it and arguments after it, nothing else on the line.

Input is the hook's JSON on stdin; a refusal is a `deny` decision with the reason. A call
that does not run safe-push.sh gets no decision, so the normal permission flow continues.
"""

import json
import shlex
import sys

SCRIPT = "safe-push.sh"
REASON = (
    "safe-push.sh must run bare: no pipe, redirect, `&&`/`||`/`;`, background `&`, "
    "command substitution or second line. It blocks while it prints its progress, and "
    "that progress has to stay visible. Run it as its own command, e.g. "
    "`./safe-push.sh origin` (environment assignments before it are fine)."
)


def runs_safe_push(tokens: list[str]) -> bool:
    return any(t == SCRIPT or t.endswith("/" + SCRIPT) for t in tokens)


def violation(command: str) -> bool:
    """True when the command runs safe-push.sh and has anything but a bare form."""
    if SCRIPT not in command:
        return False
    stripped = command.strip()
    try:
        lexer = shlex.shlex(stripped, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        # Unbalanced quotes: we cannot tell where safe-push.sh sits, so refuse.
        return True
    if not runs_safe_push(tokens):
        return False  # named only inside a quoted string, e.g. a commit message
    if "\n" in stripped or "$(" in stripped or "`" in stripped:
        return True
    operator_chars = set("();<>|&")
    return any(t and set(t) <= operator_chars for t in tokens)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("safe-push-guard: unreadable hook input; no decision", file=sys.stderr)
        return 1
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    if violation(command):
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": REASON,
                }
            },
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
