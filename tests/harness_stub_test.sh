#!/usr/bin/env bash
# The harness files moved to adapters/harness/. Coding agents installed before the move still call
# the old paths: the stubs there must forward (and keep blocking what the guard blocks).
source "$(dirname "$0")/lib.sh"
REPO="$(cd "$(dirname "$0")/.." && pwd -P)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
git init -q "$T/w"; git -C "$T/w" remote add origin "$T/o.git"; git -C "$T/w" remote add upstream "$T/u.git"
push=$(jq -cn --arg d "$T/w" '{tool_name:"Bash",tool_input:{command:"git push upstream main"},cwd:$d}')
ok=$(jq -cn --arg d "$T/w" '{tool_name:"Bash",tool_input:{command:"git status"},cwd:$d}')
assert_eq 2 "$(printf '%s' "$push" | "$REPO/hooks/guard-frontend.sh" >/dev/null 2>&1; echo $?)" "old guard path still blocks"
assert_eq 0 "$(printf '%s' "$ok" | "$REPO/hooks/guard-frontend.sh" >/dev/null 2>&1; echo $?)" "old guard path still allows"
assert_eq 2 "$(printf '%s' "$push" | "$REPO/hooks/guard-adapter.sh" codex >/dev/null 2>&1; echo $?)" "old adapter path forwards args"
assert_eq yes "$(bash "$REPO/install.sh" --help | grep -q -- '--scope' && echo yes)" "old install.sh forwards to the harness installer"
assert_eq yes "$([ -x "$REPO/adapters/harness/hooks/guard-frontend.sh" ] && echo yes)" "moved guard is executable"
exit $FAILS
