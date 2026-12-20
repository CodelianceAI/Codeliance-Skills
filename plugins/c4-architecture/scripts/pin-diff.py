# /// script
# requires-python = ">=3.9"
# ///
"""List the structural changes behind a workspace's submodule pin moves.

`/c4 update` compares the model against what changed in the code. In a repository whose
components live in submodules, a plain `git diff` there sees only gitlink lines ("hub moved
from a to b"), never the files inside, so every component change is invisible to it. This
script reads each submodule's own history between its old and new pins instead.

Usage: pin-diff.py [--from REV] [--to REV] [--fetch] [--seam GLOB]... [workspace.dsl]

  workspace.dsl  default architecture/workspace.dsl, relative to the current directory
  --from REV     default: the last commit that touched the workspace
  --to REV       default: HEAD
  --fetch        fetch a pin missing from a submodule's object store before giving up on it
  --seam GLOB    also treat a modified file matching GLOB as a seam (repeatable)

For every submodule (a gitlink at either revision) it reports exactly one of: unchanged,
moved with structural changes, moved with none, new, removed, unreadable. A moved
submodule's structural changes are:

  - directories created or removed;
  - code files added, removed or renamed (tests, docs, assets, templates, lockfiles and
    migrations excluded), each marked with the model `source` that covers it, or as outside
    every modelled source (a candidate new component);
  - modified seam files (container definitions, infrastructure, dependency manifests, API
    schemas), since a new container or integration usually shows up there first;
  - model `source` paths whose file was deleted or renamed.

Every `!include` the workspace pulls from a moved submodule (or from the repository itself) is
diffed line by line, so a generated fragment's change is listed even when nothing else is.

Exit 0: every submodule was read. Exit 1: at least one could not be (a pin missing from the
object store, an uninitialised submodule), reported by name; such a run is never clean.
Exit 2: usage error.
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass, field

GITLINK_MODE = "160000"

NOISE_DIRS = {
    "test", "tests", "__tests__", "spec", "specs", "testdata", "fixtures", "e2e",
    "doc", "docs", "static", "assets", "templates", "migrations", "node_modules",
    "vendor", "__snapshots__", ".github",
}
NOISE_FILE_GLOBS = [
    "test_*", "*_test.*", "*.test.*", "*.spec.*", "conftest.py",
    "*.md", "*.rst", "*.txt", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.ico",
    "*.webp", "*.pdf", "*.css", "*.scss", "*.html", "*.lock", "*.lockb",
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", ".*",
    "*.jsonl", "*.csv", "*.pem", "*.crt", "*.key",
]
SEAM_GLOBS = [
    "Dockerfile", "Dockerfile.*", "*.Dockerfile", "docker-compose*.yml",
    "docker-compose*.yaml", "compose*.yml", "compose*.yaml", "*.tf", "Procfile",
    "pyproject.toml", "package.json", "go.mod", "Cargo.toml", "pom.xml", "build.gradle",
    "openapi*.json", "openapi*.yaml", "openapi*.yml", "*.proto", "serverless.yml",
]


def git(cwd: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", cwd, *args], capture_output=True, text=True, check=check
    )


def gitlinks(root: str, rev: str) -> dict[str, str]:
    """Submodule path -> pinned commit, read from the tree itself (not .gitmodules)."""
    out = git(root, "ls-tree", "-r", "--full-tree", rev).stdout
    links = {}
    for line in out.splitlines():
        meta, path = line.split("\t", 1)
        mode, _, sha = meta.split()
        if mode == GITLINK_MODE:
            links[path] = sha
    return links


def is_noise(path: str) -> bool:
    parts = path.split("/")
    if any(p in NOISE_DIRS for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], g) for g in NOISE_FILE_GLOBS)


def is_seam(path: str, extra: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, g) or fnmatch.fnmatch(path, g) for g in SEAM_GLOBS + extra)


def read_sources(dsl_text: str) -> list[str]:
    """Local `source` paths of the model, AST suffix stripped (as check-sources.sh reads them)."""
    paths = []
    for m in re.finditer(r'^\s*source\s+"([^"]+)"', dsl_text, re.M):
        value = m.group(1)
        if "://" in value or value.startswith("git@"):
            continue
        paths.append(value.split("::", 1)[0])
    return paths


def read_includes(dsl_path: str, root: str) -> list[str]:
    """`!include` targets of the workspace, as repository-relative paths (local files only)."""
    with open(dsl_path) as f:
        text = f.read()
    base = os.path.dirname(os.path.abspath(dsl_path))
    found = []
    for m in re.finditer(r"^\s*!include\s+(\S+)", text, re.M):
        target = m.group(1).strip('"')
        if "://" in target:
            continue
        found.append(os.path.relpath(os.path.normpath(os.path.join(base, target)), root))
    return found


def covering_source(path: str, sources: list[str]) -> str | None:
    """The most specific model source that is this path or a directory above it."""
    best = None
    for s in sources:
        d = s.rstrip("/")
        if path == d or path.startswith(d + "/"):
            if best is None or len(d) > len(best.rstrip("/")):
                best = s
    return best


def readable(repo: str, sha: str, fetch: bool) -> bool:
    if git(repo, "cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0:
        return True
    if fetch:
        git(repo, "fetch", "-q", "origin", sha, check=False)
        return git(repo, "cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0
    return False


def tree_dirs(repo: str, sha: str) -> set[str]:
    out = git(repo, "ls-tree", "-r", "-d", "--name-only", sha).stdout
    return set(out.splitlines())


def line_diff(repo: str, old: str, new: str, path: str) -> list[str]:
    out = git(repo, "diff", "--unified=0", "--no-color", old, new, "--", path).stdout
    return [
        line for line in out.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---")) and line[1:].strip()
    ]


@dataclass
class Report:
    path: str
    status: str
    detail: list[str] = field(default_factory=list)


def diff_submodule(
    sub: str, repo: str, old: str, new: str, sources: list[str], includes: list[str],
    seams: list[str],
) -> list[str]:
    """Structural change lines for one moved submodule; empty when there are none."""
    lines: list[str] = []
    prefix = sub + "/"

    old_dirs, new_dirs = tree_dirs(repo, old), tree_dirs(repo, new)
    for d in sorted(new_dirs - old_dirs):
        if posixpath.dirname(d) in new_dirs - old_dirs or is_noise(d + "/x"):
            continue  # report the top of a new subtree only
        lines.append(f"new directory      {prefix}{d}/")
    for d in sorted(old_dirs - new_dirs):
        if posixpath.dirname(d) in old_dirs - new_dirs or is_noise(d + "/x"):
            continue
        lines.append(f"removed directory  {prefix}{d}/")

    out = git(repo, "diff", "--name-status", "-M", "--no-color", old, new).stdout
    for row in out.splitlines():
        cols = row.split("\t")
        kind = cols[0][0]
        if kind == "R":
            before, after = cols[1], cols[2]
        else:
            before = after = cols[1]
        full_before, full_after = prefix + before, prefix + after

        if kind in "DR":
            cited = [s for s in sources if s.rstrip("/") == full_before]
            for s in cited:
                lines.append(f"model source gone  {s} ({'renamed to ' + full_after if kind == 'R' else 'deleted'})")

        if kind == "M":
            if is_seam(after, seams):
                lines.append(f"seam modified      {full_after}")
            continue
        if kind not in "ADR" or is_noise(after if kind != "D" else before):
            continue
        target = full_before if kind == "D" else full_after
        cover = covering_source(target, sources)
        where = f"under {cover}" if cover else "outside every modelled source"
        label = {"A": "added", "D": "removed", "R": "renamed"}[kind]
        if is_seam(after if kind != "D" else before, seams):
            label = "seam " + label
        shown = f"{full_before} -> {full_after}" if kind == "R" else target
        lines.append(f"{label:<18} {shown} [{where}]")

    for inc in includes:
        if not inc.startswith(prefix):
            continue
        changed = line_diff(repo, old, new, inc[len(prefix):])
        if changed:
            lines.append(f"included fragment  {inc}:")
            lines.extend(f"    {c}" for c in changed)
    return lines


def main(argv: list[str]) -> int:
    dsl = "architecture/workspace.dsl"
    rev_from = rev_to = None
    fetch = False
    seams: list[str] = []
    args = list(argv)
    while args:
        a = args.pop(0)
        if a in ("--from", "--to", "--seam"):
            if not args:
                print(f"{a} needs a value", file=sys.stderr)
                return 2
            v = args.pop(0)
            if a == "--from":
                rev_from = v
            elif a == "--to":
                rev_to = v
            else:
                seams.append(v)
        elif a == "--fetch":
            fetch = True
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        elif a.startswith("-"):
            print(f"Unknown option: {a}", file=sys.stderr)
            return 2
        else:
            dsl = a

    if not os.path.isfile(dsl):
        print(f"Workspace not found: {dsl}", file=sys.stderr)
        return 2
    root = git(os.path.dirname(os.path.abspath(dsl)), "rev-parse", "--show-toplevel").stdout.strip()
    dsl_rel = os.path.relpath(os.path.abspath(dsl), root)
    if rev_from is None:
        rev_from = git(root, "log", "-1", "--format=%H", "--", dsl_rel).stdout.strip()
        if not rev_from:
            print(f"No commit touches {dsl_rel}; pass --from", file=sys.stderr)
            return 2
    rev_to = rev_to or "HEAD"
    for rev in (rev_from, rev_to):
        if git(root, "rev-parse", "--verify", "-q", f"{rev}^{{commit}}", check=False).returncode:
            print(f"Not a commit: {rev}", file=sys.stderr)
            return 2

    with open(dsl) as f:
        sources = read_sources(f.read())
    includes = read_includes(dsl, root)

    old_links, new_links = gitlinks(root, rev_from), gitlinks(root, rev_to)
    reports: list[Report] = []
    for sub in sorted(set(old_links) | set(new_links)):
        old, new = old_links.get(sub), new_links.get(sub)
        repo = os.path.join(root, sub)
        if old == new and new is not None:
            reports.append(Report(sub, "unchanged", [f"pinned at {new[:12]}"]))
            continue
        if old is None and new is not None:
            cited = [s for s in sources if s.rstrip("/") == sub or s.startswith(sub + "/")]
            note = "in the model" if cited else "not in the model: add it, or declare it absent"
            reports.append(Report(sub, "new", [f"added at {new[:12]}; {note}"]))
            continue
        if new is None and old is not None:
            cited = [s for s in sources if s.rstrip("/") == sub or s.startswith(sub + "/")]
            detail = [f"was pinned at {old[:12]}"]
            detail += [f"model source gone  {s} (submodule removed)" for s in cited]
            reports.append(Report(sub, "removed", detail))
            continue
        assert old is not None and new is not None
        initialised = (
            os.path.isdir(repo)
            and git(repo, "rev-parse", "--show-toplevel", check=False).stdout.strip()
            == os.path.realpath(repo)
        )
        missing = [] if initialised else ["the submodule is not initialised"]
        if initialised:
            missing = [
                f"pin {sha[:12]} is not in its object store"
                for sha in (old, new) if not readable(repo, sha, fetch)
            ]
        if missing:
            hint = "" if fetch else "; rerun with --fetch, or fetch it in the submodule"
            reports.append(Report(sub, "unreadable", [f"{old[:12]} -> {new[:12]}: " + ", ".join(missing) + hint]))
            continue
        lines = diff_submodule(sub, repo, old, new, sources, includes, seams)
        status = "moved, structural changes" if lines else "moved, no structural changes"
        reports.append(Report(sub, status, [f"{old[:12]} -> {new[:12]}"] + lines))

    # Fragments the repository carries itself, outside every submodule.
    own = [i for i in includes if not any(i.startswith(s + "/") for s in set(old_links) | set(new_links))]
    own_changes = []
    for inc in own:
        changed = line_diff(root, rev_from, rev_to, inc)
        if changed:
            own_changes.append(f"included fragment  {inc}:")
            own_changes.extend(f"    {c}" for c in changed)

    print(f"Pin moves between {rev_from[:12]} and {rev_to} for {dsl_rel}")
    for r in reports:
        print(f"\n{r.path}: {r.status.upper()}")
        for d in r.detail:
            print(f"  {d}")
    if own_changes:
        print("\n(this repository)")
        for d in own_changes:
            print(f"  {d}")

    counts = {s: sum(r.status == s for r in reports) for s in (
        "unchanged", "moved, structural changes", "moved, no structural changes",
        "new", "removed", "unreadable")}
    print(
        f"\n{len(reports)} submodules = "
        + " + ".join(f"{n} {s}" for s, n in counts.items())
    )
    if sum(counts.values()) != len(reports):
        print("Closing identity failed: a submodule has no status", file=sys.stderr)
        return 1
    if not reports:
        print("No submodule at either revision.", file=sys.stderr)
    if counts["unreadable"]:
        print(f"{counts['unreadable']} submodule(s) unreadable: this list is incomplete.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
