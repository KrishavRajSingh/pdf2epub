#!/bin/zsh
# Run every self-check, 6 at a time (each test logs to its own temp folder). Exit 1 if any fails.
# Used by the pre-push hook and scripts/deploy.sh.
cd "${0:A:h}/.."
one() {
  out=$(python3 "$1" 2>&1); rc=$?
  out=$(print -r -- "$out" | grep -v Warning)
  if [[ $rc -ne 0 || "$out" == *Traceback* || "$out" == *FAIL* || "$out" == *AssertionError* ]]; then
    print -r -- "FAIL $1"$'\n'"$(print -r -- "$out" | tail -15)"; return 1
  fi
  print -r -- "ok   $1"
}
if [[ $1 == --one ]]; then one "$2"; exit $?; fi
# xargs exits non-zero when any run fails
print -rl -- test_*.py | xargs -P 6 -n 1 "${0:A}" --one || exit 1
