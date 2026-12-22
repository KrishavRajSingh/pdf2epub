#!/bin/zsh
# Run every self-check, 5 at a time. Exit 1 if any fails. Used by the pre-push hook and scripts/deploy.sh.
cd "${0:A:h}/.."
logs=$(mktemp -d)
one='out=$(python3 "$1" 2>&1); rc=$?
out=$(print -r -- "$out" | grep -v Warning)
if [[ $rc -ne 0 || "$out" == *Traceback* || "$out" == *FAIL* || "$out" == *AssertionError* ]]; then
  { print -r -- "FAIL $1"; print -r -- "$out" | tail -15 } > "$2/$1.fail"
else
  print -r -- "ok   $1"; touch "$2/$1.ok"
fi'
# biggest files first, so a long one does not run alone at the end
ls -S test_*.py | xargs -P 5 -I{} zsh -c "$one" _ {} $logs 2>/dev/null || true
for f in $logs/*.fail(N); do cat $f; done
# a test that left no "ok" (killed, never started) counts as failed
[[ $(ls test_*.py | wc -l) -eq $(print -l $logs/*.ok(N) | grep -c .) ]]
