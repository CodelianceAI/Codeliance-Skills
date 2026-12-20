#!/usr/bin/env bash
# Test suite for pin-diff.py: one superproject whose pins move between two commits, covering
# every status the script reports (moved with structural changes, moved with none, unchanged,
# new, removed, unreadable) plus included fragments and the default --from.
#
# Usage: bash tests/test-pin-diff.sh
# PIN_DIFF overrides the script under test (used to mutation-check this suite).

set -euo pipefail

# Under a commit hook git exports GIT_DIR and friends; every `git` below would then act on the
# real repository instead of the fixture.
while IFS= read -r var; do unset "$var"; done < <(env | sed -n 's/^\(GIT_[A-Za-z_]*\)=.*/\1/p')

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
pin_diff="${PIN_DIFF:-$(dirname "$script_dir")/scripts/pin-diff.py}"

passed=0
failed=0
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

g() { git -c user.name=t -c user.email=t@example.invalid -c init.defaultBranch=main \
        -c advice.addEmbeddedRepo=false -c commit.gpgsign=false "$@"; }

component() {  # component <dir> <file>... : a repository with one commit of those files
  local dir=$1; shift
  g init -q "$dir"
  for f in "$@"; do mkdir -p "$dir/$(dirname "$f")"; echo "# $f" > "$dir/$f"; done
  g -C "$dir" add -A && g -C "$dir" commit -qm init
}

run() {  # run <args...> : run pin-diff.py in the superproject
  LAST_EXIT=0
  LAST_OUT=$(cd "$sp" && uv run -q --script "$pin_diff" "$@" 2>&1) || LAST_EXIT=$?
}

section() {  # section <submodule> : that submodule's block of the last report
  awk -v h="$1: " 'index($0, h) == 1 {on=1; print; next} on && /^$/ {on=0} on' <<<"$LAST_OUT"
}

check() {  # check <label> <haystack> <fixed string> [absent]
  local label=$1 hay=$2 needle=$3 absent=${4:-}
  if grep -qF -- "$needle" <<<"$hay"; then found=1; else found=0; fi
  if [[ ( -z "$absent" && $found == 1 ) || ( -n "$absent" && $found == 0 ) ]]; then
    echo "  PASS: $label"; passed=$((passed + 1))
  else
    echo "  FAIL: $label (${absent:+un}expected: $needle)"; failed=$((failed + 1))
    sed 's/^/        /' <<<"$hay"
  fi
}

check_exit() {
  if [[ $LAST_EXIT -eq $1 ]]; then echo "  PASS: $2"; passed=$((passed + 1))
  else echo "  FAIL: $2 (expected exit $1, got $LAST_EXIT)"; failed=$((failed + 1))
       sed 's/^/        /' <<<"$LAST_OUT"; fi
}

# ── Fixture ──────────────────────────────────────────────────────────

sp="$work/stack"
g init -q "$sp"
component "$sp/moved" svc/api.py old.py Dockerfile arch/frag.dsl
component "$sp/quiet" app.py README.md
component "$sp/same" x.py
component "$sp/gone" y.py
component "$sp/lost" z.py
mkdir -p "$sp/architecture"
cat > "$sp/architecture/workspace.dsl" <<'EOF'
workspace {
    !include own.dsl
    !include ../moved/arch/frag.dsl
    source "moved/svc/"
    source "moved/old.py::Thing"
    source "quiet/"
    source "gone/"
}
EOF
echo 'node "A"' > "$sp/architecture/own.dsl"
g -C "$sp" add architecture moved quiet same gone
# lost's first pin is a commit its repository never had: the unreadable old pin.
g -C "$sp" update-index --add --cacheinfo "160000,$(printf '1%.0s' {1..40}),lost"
g -C "$sp" commit -qm "C1: model and first pins"
c1=$(g -C "$sp" rev-parse HEAD)

mkdir -p "$sp/moved/newsvc" && echo w > "$sp/moved/newsvc/worker.py"
echo r > "$sp/moved/svc/routes.py"
g -C "$sp/moved" rm -q old.py
echo 'FROM python' >> "$sp/moved/Dockerfile"
echo 'node "B"' > "$sp/moved/arch/frag.dsl"
g -C "$sp/moved" add -A && g -C "$sp/moved" commit -qm structural

mkdir -p "$sp/quiet/tests" && echo t > "$sp/quiet/tests/test_app.py"
echo more >> "$sp/quiet/README.md"
echo edit >> "$sp/quiet/app.py"
g -C "$sp/quiet" add -A && g -C "$sp/quiet" commit -qm "no structure"

component "$sp/fresh" main.py
g -C "$sp" rm -q --cached gone
# The second commit leaves the workspace alone, so the default --from is C1.
g -C "$sp" add moved quiet fresh lost 2>/dev/null
g -C "$sp" commit -qm "C2: pins move"

# ── Tests ────────────────────────────────────────────────────────────

echo "Report over every status (default --from):"
run
moved=$(section moved); quiet=$(section quiet)
check "moved submodule is moved with structural changes" "$moved" "moved: MOVED, STRUCTURAL CHANGES"
check "new directory is listed" "$moved" "new directory      moved/newsvc/"
check "new file outside the model is a candidate" "$moved" "moved/newsvc/worker.py [outside every modelled source]"
check "new file under a source names it" "$moved" "added              moved/svc/routes.py [under moved/svc/]"
check "deleted sourced file is a gone model source" "$moved" "model source gone  moved/old.py (deleted)"
check "modified seam is listed" "$moved" "seam modified      moved/Dockerfile"
check "included fragment change is listed" "$moved" 'included fragment  moved/arch/frag.dsl:'
check "fragment's new line is shown" "$moved" '+node "B"'
check "quiet submodule moved with none" "$quiet" "quiet: MOVED, NO STRUCTURAL CHANGES"
check "test file is not structural" "$quiet" "test_app.py" absent
check "unchanged submodule" "$(section same)" "same: UNCHANGED"
check "new submodule not in the model" "$(section fresh)" "fresh: NEW"
check "new submodule says to model it" "$(section fresh)" "not in the model"
check "removed submodule" "$(section gone)" "gone: REMOVED"
check "removed submodule's model source" "$(section gone)" "model source gone  gone/ (submodule removed)"
check "unreadable old pin is reported" "$(section lost)" "lost: UNREADABLE"
check "unreadable names the missing pin" "$(section lost)" "pin 111111111111 is not in its object store"
check "unreadable is not called clean" "$(section lost)" "NO STRUCTURAL" absent
check "own fragment is not listed when unchanged" "$LAST_OUT" "(this repository)" absent
check "closing identity" "$LAST_OUT" \
  "6 submodules = 1 unchanged + 1 moved, structural changes + 1 moved, no structural changes + 1 new + 1 removed + 1 unreadable"
check "incomplete list is said to be" "$LAST_OUT" "1 submodule(s) unreadable: this list is incomplete."
check_exit 1 "unreadable exits 1"

echo "Explicit range equals the default:"
default_out=$LAST_OUT
run --from "$c1" --to HEAD
check "same report" "$LAST_OUT" "$default_out"

echo "Nothing moved:"
run --from HEAD --to HEAD
check "all unchanged" "$LAST_OUT" "5 submodules = 5 unchanged + 0 moved"
check_exit 0 "fully read exits 0"

echo "The repository's own fragment:"
echo 'node "C"' > "$sp/architecture/own.dsl"
g -C "$sp" add architecture/own.dsl && g -C "$sp" commit -qm "C3: own fragment"
run --from HEAD~1 --to HEAD architecture/workspace.dsl
check "own fragment change is listed" "$LAST_OUT" "included fragment  architecture/own.dsl:"
check "own fragment's line is shown" "$LAST_OUT" '+node "C"'

echo "Uninitialised submodule:"
mv "$sp/quiet" "$work/quiet-away"
run --from "$c1" --to HEAD~1
check "uninitialised submodule is unreadable" "$(section quiet)" "the submodule is not initialised"
check_exit 1 "uninitialised exits 1"
mv "$work/quiet-away" "$sp/quiet"

echo "Usage errors:"
run --bogus
check_exit 2 "unknown option exits 2"
run --from nosuchrev
check_exit 2 "bad revision exits 2"

echo
echo "Results: $passed passed, $failed failed"
[[ $failed -eq 0 ]]
