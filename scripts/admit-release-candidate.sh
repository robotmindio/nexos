#!/usr/bin/env bash
set -euo pipefail
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
base=$(git log -1 --format=%B | sed -n 's/^NexOS-Base: \([0-9a-f]\{40\}\)$/\1/p')
[[ "$base" =~ ^[0-9a-f]{40}$ ]]
# Test the same guarded pipeline against the implementation branch before
# merging. Normal maintainer candidates always target the exact stable ref.
git fetch --no-tags origin refs/heads/stable
if [[ "$(git rev-parse FETCH_HEAD)" != "$base" ]]; then
  git fetch --no-tags origin refs/heads/fix/release-binary-cache
  test "$(git rev-parse FETCH_HEAD)" = "$base"
fi
guard=$(mktemp)
trap 'rm -f -- "$guard"' EXIT
git show "$base:scripts/release_candidate_guard.py" > "$guard"
python3 "$guard" "$base" "$GITHUB_SHA"
