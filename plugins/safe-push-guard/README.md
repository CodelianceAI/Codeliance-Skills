# safe-push-guard

A PreToolUse hook on Bash. It refuses any command that runs `safe-push.sh` with a shell
operator: a pipe, redirect, `&&`, `||`, `;`, background `&`, `$(…)` or backticks, a
subshell, or a second line. Environment assignments before it and arguments after it are
fine (`SAFE_PUSH_FIXES=123 ./safe-push.sh origin`).

Why: `safe-push.sh` blocks while it waits on CI and deploys, and prints its progress as it
goes. Behind a redirect or pipe that progress is invisible while the session is blocked on
it, and chained or backgrounded its exit status is lost.

A command that only mentions `safe-push.sh` inside a quoted string (a commit message, say)
is not refused. A command whose quotes don't balance is refused, since the hook can't tell
where the script sits.

Enable it per repo in `.claude/settings.json`:

```json
{
  "enabledPlugins": { "safe-push-guard@codeliance-skills": true }
}
```

Requires [uv](https://docs.astral.sh/uv/) on the PATH. Tests:
`uv run --no-project --with pytest pytest plugins/safe-push-guard/tests`.
