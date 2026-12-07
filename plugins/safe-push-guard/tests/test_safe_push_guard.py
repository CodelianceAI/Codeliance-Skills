import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "hooks" / "safe_push_guard.py"
sys.path.insert(0, str(HOOK.parent))
from safe_push_guard import violation  # noqa: E402

BARE = [
    "./safe-push.sh origin",
    "./safe-push.sh origin --last",
    "./safe-push.sh prod",
    "SAFE_PUSH_FIXES=123 ./safe-push.sh origin",
    "safe-push.sh demo",
    "  ./safe-push.sh origin  ",
    'git commit -m "push with ./safe-push.sh origin > log, never"',
    "cat safe-push.sh.bak | head",
    "ls | grep x",
]

REFUSED = [
    "./safe-push.sh origin > log 2>&1",
    "./safe-push.sh origin > log 2>&1; echo exit=$?; tail -5 log",
    "./safe-push.sh origin | tee log",
    "./safe-push.sh origin 2>&1",
    "cd hub && ./safe-push.sh origin",
    "./safe-push.sh origin || true",
    "./safe-push.sh origin &",
    "./safe-push.sh origin; echo done",
    "./safe-push.sh origin < /dev/null",
    "echo $(./safe-push.sh origin)",
    "echo `./safe-push.sh origin`",
    "./safe-push.sh origin\necho done",
    "(./safe-push.sh origin)",
    "./safe-push.sh 'origin",
]


@pytest.mark.parametrize("command", BARE)
def test_bare_or_unrelated_passes(command):
    assert not violation(command)


@pytest.mark.parametrize("command", REFUSED)
def test_operator_is_refused(command):
    assert violation(command)


def run_hook(payload: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=payload, capture_output=True, text=True
    )


def test_hook_denies_with_reason():
    p = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "./safe-push.sh origin | tee x"}}))
    assert p.returncode == 0
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "bare" in out["permissionDecisionReason"]


def test_hook_gives_no_decision_for_bare_and_other_tools():
    for payload in (
        {"tool_name": "Bash", "tool_input": {"command": "./safe-push.sh origin"}},
        {"tool_name": "Read", "tool_input": {"file_path": "safe-push.sh"}},
    ):
        p = run_hook(json.dumps(payload))
        assert (p.returncode, p.stdout) == (0, "")


def test_unreadable_input_is_reported_not_silent():
    p = run_hook("not json")
    assert p.returncode == 1 and "unreadable" in p.stderr
