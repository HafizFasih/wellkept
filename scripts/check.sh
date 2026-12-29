#!/usr/bin/env bash
# Every check before showing work, at the same time: Python tests (5 groups), web tests, types, leak check.
# Prints one line per check, the full output of any that failed, and exits 1 if one did.
cd "$(dirname "$0")/.." || exit 1
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
names=() pids=()

run() { # name, command...
  local name=$1
  shift
  "$@" >"$logs/$name" 2>&1 &
  names+=("$name") pids+=($!)
}

# Biggest files first, dealt out like cards, so the groups take about as long as each other.
# test_leak_check.py scans the whole repo and is by far the slowest, so it gets a group of its own.
mapfile -t files < <(ls -S tests/test_*.py | grep -v test_leak_check)
run python-0 uv run pytest -q -p no:warnings tests/test_leak_check.py
for g in 0 1 2 3; do
  group=()
  for i in "${!files[@]}"; do ((i % 4 == g)) && group+=("${files[i]}"); done
  run "python-$((g + 1))" uv run pytest -q -p no:warnings "${group[@]}"
done
run web npm --prefix web test
run types web/node_modules/.bin/tsc --noEmit --incremental false -p web
run leaks uv run python scripts/leak_check.py tests/fixtures docs/guide

failed=0
for i in "${!pids[@]}"; do
  name=${names[i]}
  if wait "${pids[i]}"; then
    echo "ok      $name  $(grep -E ' passed|^ℹ pass|leak check' "$logs/$name" | tail -1)"
  else
    failed=1
    echo "FAILED  $name"
    cat "$logs/$name"
  fi
done
exit $failed
