#!/bin/zsh
# Run every self-check, four at a time (CHECK_JOBS=6 for more), each with its own temp folder. Exit 1 if any fails.
# Used by the pre-push hook and scripts/deploy.sh.
cd "${0:A:h}/.."
export CHECK_DIR=$(mktemp -d)
trap 'rm -rf "$CHECK_DIR"' EXIT
print -l test_*.py | xargs -P ${CHECK_JOBS:-4} -n 1 sh -c '
  mkdir "$CHECK_DIR/$0.d"
  TMPDIR="$CHECK_DIR/$0.d" python3 "$0" >"$CHECK_DIR/$0.log" 2>&1
  echo $? >"$CHECK_DIR/$0.rc"'
fail=0
for t in test_*.py; do
  rc=$(cat "$CHECK_DIR/$t.rc" 2>/dev/null)   # no result file = the test never finished = failed
  out=$(grep -v Warning "$CHECK_DIR/$t.log")
  if [[ $rc != 0 || "$out" == *Traceback* || "$out" == *FAIL* || "$out" == *AssertionError* ]]; then
    print -r -- "FAIL $t"; print -r -- "$out" | tail -15; fail=1
  else
    print -r -- "ok   $t"
  fi
done
exit $fail
