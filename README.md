# Codeliance-Skills

A [Claude Code](https://docs.anthropic.com/en/docs/claude-code) plugin marketplace (skills and mods) by [Codeliance](https://codeliance.com).

## Installation

```
/plugin marketplace add CodelianceAI/Codeliance-Skills
```

Then install individual plugins:

```
/plugin install <plugin-name>@codeliance-skills
```

## Available Plugins

### c4-architecture

C4 architecture modelling with Structurizr DSL. Analyses codebases and produces a `workspace.dsl` capturing the system's structure at all 3 useful C4 levels (System Context, Container, Component). The DSL is designed to be diffable in pull requests — when code changes have architectural impact, reviewers see it in the DSL diff.

```
/plugin install c4-architecture@codeliance-skills
```

**Slash command:** `/c4`

See [plugins/c4-architecture/README.md](plugins/c4-architecture/README.md) for full documentation.

### continue-session

A [mod](https://code.claude.com/docs/en/plugins/mods/overview) that gives Claude a `continueInNewSession(prompt)` tool: when the current unit of work is done, the agent hands off to a fresh session, which starts with `/clear` and then that prompt. Useful for working through a queue of plans without one context filling up.

```
/plugin install continue-session@codeliance-skills
```

Requires Claude Code v2.1.287 or later. Mods run inside Claude Code with your permissions and are not sandboxed; this one clears the conversation and submits prompts as you, so read its README before installing.

**Tool:** `mcp__continue-session__continueInNewSession` · **Slash command:** `/continue-resend`

See [plugins/continue-session/README.md](plugins/continue-session/README.md) for full documentation.

### safe-push-guard

A hook that refuses any Bash command running `safe-push.sh` behind a pipe, redirect, chain, background `&` or command substitution, so the script's progress stays visible while it blocks. Enable it per repo with `"enabledPlugins": { "safe-push-guard@codeliance-skills": true }` in `.claude/settings.json`. Needs `uv`.

See [plugins/safe-push-guard/README.md](plugins/safe-push-guard/README.md).

### stack-guards

Refuses tool calls that break rules shared across a set of repos: `safe-push.sh` behind a shell operator, git hook bypasses (`--no-verify`, `commit -n`, `SKIP=`), bare `python`/`pip` instead of `uv run`, unbraced zsh `$VAR:x` modifiers, and `.env` files read over ssh. Creating a Linear issue always asks. Supersedes safe-push-guard. Enable per repo with `"enabledPlugins": { "stack-guards@codeliance-skills": true }`. Needs `uv`.

See [plugins/stack-guards/README.md](plugins/stack-guards/README.md).

## License

[MIT](LICENSE), except the third-party code vendored under `plugins/c4-architecture/viewer/vendor/`, which keeps its own licenses (in the files beside it).
