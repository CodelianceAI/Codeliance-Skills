import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "hooks" / "stack_guards.py"
sys.path.insert(0, str(HOOK.parent))
import stack_guards as g  # noqa: E402

PASS = [
    # safe-push
    "./safe-push.sh origin",
    "SAFE_PUSH_FIXES=123 ./safe-push.sh origin --last",
    'git commit -m "push with ./safe-push.sh origin > log, never"',
    # hooks
    'git commit -m "x"',
    'git -C hub commit -m "no -n here"',
    "git push origin main",
    "git push -n origin main",  # push -n is a dry run
    'git commit -am "add -n flag docs"',
    'git commit -m "--no-verify is banned"',
    './commit-with-linter-retry.sh -a -m "x"',
    "SKIP_CACHE=1 pytest",
    "git log -n 5",
    "git merge -n main",  # merge -n is --no-stat
    "git commit -mnote",  # -m takes the rest of its cluster as the message
    "git commit -m x -- -n.txt",  # after --, a path named -n.txt
    # python
    "uv run python manage.py migrate",
    "uv run --no-project python -I x.py",
    "ssh box 'cd /srv && .venv/bin/python manage.py shell'",
    "echo python is fine in text",
    "pytest -q",
    # zsh
    'echo "${VAR}:r"',
    "export PATH=$HOME/bin:$PATH",
    "echo $HOST:8080",
    "grep -E 'x$y:z' file",
    "echo \\$NAME:r",
    # env
    "ssh box systemctl status app",
    "scp file box:/tmp/",
    "cat .env.example",
    "ssh box 'ls /etc/environment'",
]

REFUSED = {
    "safe-push": [
        "./safe-push.sh origin > log 2>&1",
        "./safe-push.sh origin | tee log",
        "cd hub && ./safe-push.sh origin",
        "./safe-push.sh origin &",
        "echo $(./safe-push.sh origin)",
        "./safe-push.sh origin\necho done",
        "./safe-push.sh 'origin",
    ],
    "hook-bypass": [
        'git commit --no-verify -m "x"',
        'git -C hub commit --no-verify -m "x"',
        'git commit -am "x" -n',
        'git commit -n -m "x"',
        'git commit -anm "x"',
        "git push --no-verify origin main",
        "git -C scribe push --no-verify",
        "git merge --no-verify main",
        './commit-with-linter-retry.sh -a -n -m "x"',
        './commit-with-linter-retry.sh --no-verify -m "x"',
        'SKIP=ruff git commit -m "x"',
        "SKIP=semgrep git push origin",
        'SKIP=ruff ./commit-with-linter-retry.sh -m "x"',
        "git -c core.hooksPath=/dev/null commit -m x",
        "git config core.hooksPath /tmp/none",
        'cd hub && git commit --no-verify -m "x"',
    ],
    "bare-python": [
        "python manage.py migrate",
        "python3 -m pytest",
        "/usr/bin/python3 x.py",
        "python3.12 x.py",
        "pip install requests",
        "cd x && python3 run.py",
        "FOO=1 python x.py",
        ".venv/bin/python -c 1",
    ],
    "zsh-modifier": [
        "echo $VAR:r",
        'aws s3 cp x "s3://$BUCKET:latest"',
        "chown $USER:staff file",
        "echo $1:h",
    ],
    "server-env": [
        "ssh box cat /srv/app/.env",
        "ssh box 'cat /srv/app/.env'",
        "scp box:/srv/app/.env .",
        "rsync -av box:/srv/app/.env.production /tmp/",
        "ssh box 'grep KEY .env'",
    ],
}

CASES = [(rule, c) for rule, cs in REFUSED.items() for c in cs]
RULES = {
    "safe-push": g.rule_safe_push,
    "hook-bypass": g.rule_hook_bypass,
    "bare-python": g.rule_bare_python,
    "zsh-modifier": g.rule_zsh_modifier,
    "server-env": g.rule_server_env,
}


@pytest.mark.parametrize("command", PASS)
def test_allowed_command_gets_no_reason(command):
    assert g.bash_reason(command) is None


@pytest.mark.parametrize("rule,command", CASES)
def test_refused_by_its_own_rule(rule, command):
    """Each case is refused by the rule it is listed under, not only by some rule."""
    assert RULES[rule](command, g.tokenize(command.strip())) is not None


def test_closing_identity_every_rule_has_cases():
    assert set(REFUSED) == set(RULES) and set(RULES.values()) == set(g.BASH_RULES)


def run_hook(payload) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True
    )


def decision(p):
    return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout else None


def test_bash_denial_end_to_end():
    out = decision(run_hook({"tool_name": "Bash", "tool_input": {"command": "python x.py"}}))
    assert out["permissionDecision"] == "deny" and "uv run" in out["permissionDecisionReason"]


def test_linear_create_asks_and_update_passes():
    create = decision(run_hook({"tool_name": "mcp__linear-server__save_issue", "tool_input": {"title": "t", "team": "COD"}}))
    assert create["permissionDecision"] == "ask"
    update = run_hook({"tool_name": "mcp__linear-server__save_issue", "tool_input": {"id": "COD-1", "title": "t"}})
    assert update.stdout == ""
    other = run_hook({"tool_name": "mcp__linear-server__save_comment", "tool_input": {"body": "x"}})
    assert other.stdout == ""


def test_unreadable_input_is_reported_not_silent():
    p = subprocess.run([sys.executable, "-I", str(HOOK)], input="nope", capture_output=True, text=True)
    assert p.returncode == 1 and "unreadable" in p.stderr
