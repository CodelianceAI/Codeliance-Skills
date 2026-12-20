# c4-architecture

A Claude Code plugin that analyses codebases and produces C4 architecture models in Structurizr DSL.

> **Disclaimer:** This project is not affiliated with, endorsed by, or associated with
> [Structurizr](https://structurizr.com) or [Simon Brown](https://simonbrown.je).
> It uses the open-source [Structurizr CLI](https://github.com/structurizr/cli)
> and [Structurizr DSL](https://docs.structurizr.com/dsl).
> "Structurizr" is a trademark of Structurizr Limited.

## Features

- **Architecture discovery** — reads build files, source code, and config to map out actors, services, data stores, and how they connect
- **Full C4 depth** — models all 3 useful levels: System Context, Container, and Component (Level 4 Code is what the IDE shows)
- **Single-file DSL output** — produces one `workspace.dsl` capturing the entire architecture in a diffable, version-controlled format
- **DSL-first, AI-agent-friendly** — no visual-only styling; every line carries architectural meaning that agents can read, reason about, and maintain
- **Source traceability** — components carry `source` properties linking to the code they represent; a validation script catches stale references
- **Optional image rendering** — SVG diagrams via `structurizr-cli` + `plantuml`, with clickable drill-down links between views

## Project Layout

The DSL file lives in your project, versioned alongside code. When architecture changes with code, reviewers see the impact in the DSL diff.

```
project-root/
├── architecture/
│   ├── workspace.dsl          # Committed — the architecture source of truth
│   └── .diagrams/             # Gitignored — rendered SVG output
├── src/
├── ...
```

## Prerequisites

**Optional (for validation and rendering):**

- `brew install structurizr-cli` — validates DSL syntax and exports to PlantUML format
- `brew install plantuml` — renders exported PlantUML files to PNG or SVG images

Neither tool is required. The skill generates a valid `workspace.dsl` file that is fully usable without any additional tooling.

> **Note:** The standalone Structurizr CLI is being consolidated into
> [Structurizr vNext](https://github.com/structurizr/structurizr) (v6.0.0, Apache-2.0 licence).
> The `export` and `validate` commands remain free and open source.

## Usage

Run `/c4` inside Claude Code. The skill reads the current project and produces a C4 architecture model.

- **`/c4`** or **`/c4 full`** — scan the entire codebase and generate a complete workspace from scratch.
- **`/c4 update`** — read the existing `architecture/workspace.dsl`, diff against the current codebase, and apply targeted edits for what changed. Preserves comments, formatting, and manual adjustments. In a repository whose components are git submodules, it reads each submodule's history between its old and new pins (`scripts/pin-diff.py`), since the superproject's own diff shows only that a pin moved.

**Primary output:** `architecture/workspace.dsl` — committed to the repository as the architecture source of truth.

**Optional rendered images:** `architecture/.diagrams/` — gitignored SVG files for documentation or presentations.

To manually render images after generation, use the bundled render script:

```bash
# Render SVGs with drill-down links (clicking a system → containers, clicking a container → components)
scripts/render.sh architecture/workspace.dsl architecture/.diagrams
```

## Example Output

These diagrams were generated from the [example workspace](skills/c4-architecture/examples/example-workspace.dsl) — a video streaming platform. The SVGs are clickable: clicking a system drills into its containers, clicking a container drills into its components.

### System Context

Who uses the system and what external dependencies does it have?

![System Context](skills/c4-architecture/examples/.diagrams/SystemContext.svg)

### Containers

What are the deployable units inside the system?

![Containers](skills/c4-architecture/examples/.diagrams/Containers.svg)

### Components

What are the logical building blocks inside each container?

| Container | View |
|-----------|------|
| API Gateway | [ComponentsOfApiGateway.svg](skills/c4-architecture/examples/.diagrams/ComponentsOfApiGateway.svg) |
| Video Service | [ComponentsOfVideoService.svg](skills/c4-architecture/examples/.diagrams/ComponentsOfVideoService.svg) |
| User Service | [ComponentsOfUserService.svg](skills/c4-architecture/examples/.diagrams/ComponentsOfUserService.svg) |
| Recommendation Engine | [ComponentsOfRecommendationEngine.svg](skills/c4-architecture/examples/.diagrams/ComponentsOfRecommendationEngine.svg) |

## C4 Levels

| Level | View | What it shows |
|-------|------|---------------|
| 1 — System Context | `systemContext` | The system, its actors (people), and external system dependencies |
| 2 — Container | `container` | The internal deployable units: services, databases, message queues, frontends |
| 3 — Component | `component` (one per container) | Logical groupings within a container: handlers, services, repositories, clients, middleware |
| Optional — Deployment | `deployment` | Infrastructure and deployment environments |
| Optional — Dynamic | `dynamic` | Key behavioural flows showing runtime interactions |

## Interactive Viewer

A static page for browsing a large model: pick a view, then click a box to expand or collapse what is inside it. Hover or click a box or an edge for its description, technology, tags and `source`.

![Viewer](skills/c4-architecture/examples/viewer.png)

Collapsing never hides a relationship. Relationships between two collapsed boxes are merged into one edge labeled with their count, and those with both ends inside one collapsed box are listed on that box ("⟲ N relationships inside"). The side panel shows the **closing identity** for the current view, counted from what is drawn against the export's own counts:

- relationships drawn individually + relationships inside merged edges and box badges = relationships in the view
- boxes drawn + elements inside collapsed boxes = elements in the view

Any relationship or element that is not drawn turns the panel red.

**Build** (needs `structurizr-cli` and [`uv`](https://docs.astral.sh/uv/)):

```bash
structurizr-cli export -workspace architecture/workspace.dsl -format json -output /tmp/c4
scripts/build-viewer.py --out architecture/viewer --title "My system" model=/tmp/c4/workspace.json
```

Each `LABEL=EXPORT.json` is one group in the view selector; pass several to show, say, a proposal beside the live model. `--views LABEL=REGEX` keeps only the views of that export whose key matches. The output directory holds `index.html`, `viewer-core.js` and `vendor/` (Cytoscape.js, ELK and cytoscape-elk, with their licenses), copied verbatim, and `model.js`, the only file a model change rewrites. Open `index.html` from disk; it needs no server or network. The build fails on an export with no elements or a label left with no views.

**Check** (needs `node`): `scripts/check-viewer.js architecture/viewer` runs the viewer's own collapse code in headless Cytoscape over every view, collapsed as the page opens it and fully expanded, and requires the identity to hold. It then drops one relationship and one element from each view's data and requires the identity to fail; a mutation that survives fails the check. It also fails when the directory was built by a different plugin version. As a pre-commit hook:

```yaml
- repo: https://github.com/CodelianceAI/Codeliance-Skills
  rev: c4-architecture--v0.5.0
  hooks:
    - id: check-c4-viewer   # defaults: files ^architecture/viewer/, args [architecture/viewer]
```

## Pre-Commit Validation

Components in the DSL carry `source` properties that point to the code they represent. The bundled `check-sources.sh` script verifies these paths exist, catching stale references when files are renamed, moved, or deleted.

For Python files with `::Symbol` references, the script also validates that the symbol exists in the file's AST (requires [`uv`](https://docs.astral.sh/uv/)). Pass `--no-ast` to skip symbol validation.

**Manual usage:**

```bash
scripts/check-sources.sh architecture/workspace.dsl
scripts/check-sources.sh --no-ast architecture/workspace.dsl  # skip AST symbol checks
```

**Git pre-commit hook (`.git/hooks/pre-commit` or via a hook manager):**

```bash
#!/usr/bin/env bash
if [[ -f architecture/workspace.dsl ]]; then
  bash scripts/check-sources.sh architecture/workspace.dsl
fi
```

The script validates local file paths and, for Python files, AST symbols. URLs, SSH references, and FQCNs are skipped. Non-Python `::` suffixes are stripped before checking the file.

Exit codes:
- `0` — all local source paths and symbols exist
- `1` — one or more paths or symbols are missing (details printed to stderr)
- `2` — usage error (missing argument or DSL file not found)

## Plugin Structure

```
c4-architecture/
├── .claude-plugin/
│   └── plugin.json
├── commands/
│   └── c4.md
├── scripts/
│   ├── build-viewer.py
│   ├── check-ast.py
│   ├── check-sources.sh
│   ├── check-viewer.js
│   ├── pin-diff.py                     # Structural changes behind submodule pin moves
│   └── render.sh
├── viewer/                             # Copied into every built viewer
│   ├── index.html
│   ├── viewer-core.js                  # Collapse and identity, shared with check-viewer.js
│   └── vendor/                         # Cytoscape.js, ELK, cytoscape-elk and their licenses
├── skills/
│   └── c4-architecture/
│       ├── SKILL.md
│       ├── references/
│       │   ├── structurizr-dsl-reference.md
│       │   └── structurizr-dsl-advanced.md
│       └── examples/
│           ├── example-workspace.dsl
│           ├── viewer.png              # Viewer screenshot
│           └── .diagrams/              # Rendered example SVGs
├── tests/
│   ├── test-check-sources.sh           # Test suite for source validation
│   ├── test-viewer.sh                  # Test suite for the viewer build and check
│   ├── test-pin-diff.sh                # Test suite for pin-diff.py
│   └── fixtures/                       # DSL, source and export fixtures
└── README.md
```

Run the test suites manually from the plugin root:

```bash
bash tests/test-check-sources.sh
bash tests/test-viewer.sh
bash tests/test-pin-diff.sh
```

The test suites also run automatically via a [pre-commit](https://pre-commit.com/) hook whenever the validation scripts or test fixtures change. To set it up:

```bash
pip install pre-commit
pre-commit install
```

## Acknowledgements

Inspired by [bitsmuggler/c4-skill](https://github.com/bitsmuggler/c4-skill) by Patrick Roos.
