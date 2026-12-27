"""PreToolUse hook: refuse the tool calls that break the stack's shared rules.

Each rule is a function from the call to a reason (refuse) or None (no decision, so the
normal permission flow continues). Bash rules read the command's simple commands as
shell tokens, so a rule fires on what runs, not on text inside a quoted string (a
commit message, an ssh payload).

- safe-push: safe-push.sh runs bare; it blocks while printing its progress.
- hook-bypass: no --no-verify, commit -n, SKIP=, or hooksPath override.
- bare-python: python and pip run through `uv run`.
- zsh-modifier: `$VAR:x` is a zsh modifier; brace the variable.
- server-env: no ssh, scp or rsync that names a .env file.
- new-ticket: creating a GitHub issue always asks (its number can't be taken back).
"""

import json
import re
import shlex
import sys

OPERATORS = set("();<>|&")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def tokenize(command: str) -> list[str] | None:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None


def simple_commands(tokens: list[str]) -> list[tuple[list[str], list[str]]]:
    """Split on operators; each simple command is (leading env assignments, argv)."""
    out, current = [], []
    for t in tokens + [";"]:
        if t and set(t) <= OPERATORS:
            if current:
                i = 0
                while i < len(current) and ASSIGNMENT.match(current[i]):
                    i += 1
                out.append((current[:i], current[i:]))
            current = []
        else:
            current.append(t)
    return out


def name(word: str) -> str:
    return word.rsplit("/", 1)[-1]


# --- Bash rules -----------------------------------------------------------------------

SAFE_PUSH = "safe-push.sh"


def rule_safe_push(command: str, tokens: list[str] | None) -> str | None:
    if SAFE_PUSH not in command:
        return None
    reason = (
        "safe-push.sh must run bare: no pipe, redirect, `&&`/`||`/`;`, background `&`, "
        "command substitution or second line. It blocks while it prints its progress, "
        "and that progress has to stay visible. Run it as its own command, e.g. "
        "`./safe-push.sh origin` (environment assignments before it are fine)."
    )
    if tokens is None:
        return reason
    if not any(name(t) == SAFE_PUSH for t in tokens):
        return None
    s = command.strip()
    if "\n" in s or "$(" in s or "`" in s or any(t and set(t) <= OPERATORS for t in tokens):
        return reason
    return None


GIT_GLOBAL_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
VERIFY_SUBCOMMANDS = {"commit", "push", "merge", "rebase", "am", "cherry-pick", "revert", "pull"}
COMMIT_SHORT_WITH_ARG = set("mFCctS")  # the rest of a cluster after one of these is its value


def git_parts(argv: list[str]) -> tuple[list[str], str | None, list[str]]:
    """(global options, subcommand, its args) for a git argv."""
    i, glob = 1, []
    while i < len(argv) and argv[i].startswith("-"):
        glob.append(argv[i])
        if argv[i] in GIT_GLOBAL_WITH_ARG and "=" not in argv[i]:
            i += 1
            if i < len(argv):
                glob.append(argv[i])
        i += 1
    if i >= len(argv):
        return glob, None, []
    return glob, argv[i], argv[i + 1 :]


def commit_has_n(args: list[str]) -> bool:
    for a in args:
        if a == "--":
            return False
        if a.startswith("-") and not a.startswith("--") and len(a) > 1:
            for ch in a[1:]:
                if ch == "n":
                    return True
                if ch in COMMIT_SHORT_WITH_ARG:
                    break
    return False


def rule_hook_bypass(command: str, tokens: list[str] | None) -> str | None:
    if tokens is None:
        return None
    reason = (
        "Hooks are never bypassed: no --no-verify, no `git commit -n`, no SKIP= for "
        "pre-commit, no core.hooksPath override. If a hook fails, fix what it found "
        "(the commit helper retries after the linters' own fixes)."
    )
    for env, argv in simple_commands(tokens):
        if not argv:
            continue
        cmd = name(argv[0])
        committing = cmd == "commit-with-linter-retry.sh"
        if cmd == "git":
            glob, sub, args = git_parts(argv)
            if any(g.startswith("core.hooksPath") for g in glob):
                return reason
            if sub == "config" and any(a.startswith("core.hooksPath") for a in args):
                return reason
            if sub in VERIFY_SUBCOMMANDS and "--no-verify" in args:
                return reason
            if sub == "commit" and commit_has_n(args):
                return reason
            committing = sub in {"commit", "push", "merge"}
        if cmd == "commit-with-linter-retry.sh":
            if "--no-verify" in argv[1:] or commit_has_n(argv[1:]):
                return reason
        if committing and any(e.startswith(("SKIP=", "PRE_COMMIT_ALLOW_NO_CONFIG=")) for e in env):
            return reason
    return None


PYTHON = re.compile(r"^(python|python3(\.\d+)?|pip|pip3(\.\d+)?)$")


def rule_bare_python(command: str, tokens: list[str] | None) -> str | None:
    if tokens is None:
        return None
    for _env, argv in simple_commands(tokens):
        if argv and PYTHON.match(name(argv[0])):
            return (
                f"`{argv[0]}` runs outside uv. Use `uv run python …` (or `uv run "
                "--no-project python -I …` for a script outside a project); install "
                "dependencies through pyproject.toml and `uv sync`, never pip."
            )
    return None


ZSH_MODIFIER = re.compile(r"(?<!\\)\$([A-Za-z_][A-Za-z0-9_]*|[0-9])(:[A-Za-z&])")


def outside_single_quotes(command: str) -> str:
    return re.sub(r"'[^']*'", "''", command)


def rule_zsh_modifier(command: str, tokens: list[str] | None) -> str | None:
    m = ZSH_MODIFIER.search(outside_single_quotes(command))
    if not m:
        return None
    var, rest = m.group(1), m.group(2)
    return (
        f"`${var}{rest}` is a zsh history modifier, not `${var}` followed by "
        f"`{rest}`: it silently eats characters. Write `${{{var}}}{rest}`."
    )


ENV_FILE = re.compile(r"(^|[/\s'\"=:])\.env(\.[A-Za-z0-9_-]+)?($|[\s'\";/])")


def rule_server_env(command: str, tokens: list[str] | None) -> str | None:
    if tokens is None:
        return None
    for _env, argv in simple_commands(tokens):
        if argv and name(argv[0]) in {"ssh", "scp", "rsync"}:
            if any(ENV_FILE.search(a) for a in argv[1:]):
                return (
                    "Never read .env files on servers. A box's settings come from its "
                    "systemd environment or the secrets store; ask for the one value "
                    "you need instead."
                )
    return None


BASH_RULES = [rule_safe_push, rule_hook_bypass, rule_bare_python, rule_zsh_modifier, rule_server_env]


def bash_reason(command: str) -> str | None:
    tokens = tokenize(command.strip())
    for rule in BASH_RULES:
        reason = rule(command, tokens)
        if reason:
            return reason
    return None


# --- New tickets ----------------------------------------------------------------------


def creates_issue(args: list[str]) -> bool:
    """`gh issue create` (or `new`), or a POST to a repo's issues through `gh api`."""
    repo = {i + 1 for i, a in enumerate(args) if a in {"-R", "--repo"}}  # its value can stand before the verb
    words = [a for i, a in enumerate(args) if not a.startswith("-") and i not in repo]
    if words[:1] == ["issue"]:
        return words[1:2] in (["create"], ["new"]) and not {"--help", "-h"} & set(args)
    if words[:1] != ["api"] or not any(re.search(r"(^|/)repos/[^/]+/[^/]+/issues$", w) for w in words):
        return False
    method = next((b for a, b in zip(args, args[1:]) if a in {"-X", "--method"}), None)
    if method:
        return method.upper() == "POST"
    return any(a in {"-f", "-F", "--field", "--raw-field", "--input"} for a in args)


def new_ticket_reason(command: str) -> str | None:
    for _env, argv in simple_commands(tokenize(command.strip()) or []):
        if argv and name(argv[0]) == "gh" and creates_issue(argv[1:]):
            return (
                "Creating a ticket needs the user's yes first, even for one (its number "
                "can't be taken back). Ask, and if they agree, approve this prompt."
            )
    return None


def decide(payload: dict) -> tuple[str, str] | None:
    tool = payload.get("tool_name") or ""
    tool_input = payload.get("tool_input") or {}
    if tool == "Bash":
        command = tool_input.get("command") or ""
        reason = bash_reason(command)
        if reason:
            return "deny", reason
        reason = new_ticket_reason(command)
        return ("ask", reason) if reason else None
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("stack-guards: unreadable hook input; no decision", file=sys.stderr)
        return 1
    decision = decide(payload)
    if decision:
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision[0],
                    "permissionDecisionReason": decision[1],
                }
            },
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
