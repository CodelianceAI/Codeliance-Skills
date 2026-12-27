# stack-guards

A PreToolUse hook that refuses tool calls breaking rules our repos share. Each refusal
says why and what to do instead. Bash rules read the command's simple commands as shell
tokens, so text inside a quoted string (a commit message, an ssh payload) never trips them.

| Rule | Refuses | Why |
|---|---|---|
| safe-push | `safe-push.sh` with a pipe, redirect, `&&`/`\|\|`/`;`, `&`, `$(…)`, backticks, subshell or second line | It blocks while printing its progress, which must stay visible |
| hook-bypass | `--no-verify` on commit/push/merge/rebase/am/cherry-pick/revert/pull, `git commit -n` (in any flag cluster), `SKIP=` or `PRE_COMMIT_ALLOW_NO_CONFIG=` before a commit or push, a `core.hooksPath` override; also through `git -C <dir>` and `commit-with-linter-retry.sh` | Hooks are the blocking gates |
| bare-python | `python`, `python3[.x]`, `pip`, `pip3` as a command, including `.venv/bin/python` | Python runs through `uv run`; dependencies through `pyproject.toml` |
| zsh-modifier | an unbraced `$NAME:x` outside single quotes | zsh reads `:x` as a modifier and silently eats characters; write `${NAME}:x` |
| server-env | `ssh`, `scp` or `rsync` naming a `.env` file | Server `.env` files are never read |
| new-ticket | `gh issue create`, or a POST to a repo's issues through `gh api`, gets **ask**, not deny | A new ticket needs the user's yes, and its number can't be taken back |

Enable it per repo in `.claude/settings.json`, and name the marketplace so other machines
are offered the install:

```json
{
  "enabledPlugins": { "stack-guards@codeliance-skills": true },
  "extraKnownMarketplaces": {
    "codeliance-skills": { "source": { "source": "github", "repo": "CodelianceAI/Codeliance-Skills" } }
  }
}
```

Enabled but not installed loads nothing, so each machine installs it for each repo
(`claude plugin install stack-guards@codeliance-skills --scope project`, run in the repo).
Requires [uv](https://docs.astral.sh/uv/). Tests:
`uv run --no-project --with pytest pytest plugins/stack-guards/tests`.
