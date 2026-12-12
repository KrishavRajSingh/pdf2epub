#!/bin/zsh
# Tests first, then ship the COMMITTED tree (git archive HEAD, never the working dir) to the VPS and rebuild.
# Usage: scripts/deploy-vps.sh   (host from PDF2EPUB_HOST, default root@77.237.235.155 (Contabo))
cd "${0:A:h}/.."
host=${PDF2EPUB_HOST:-root@77.237.235.155}
scripts/check.sh || { print "tests failed, not deploying"; exit 1; }
# ponytail (P-deploy, 11-25): a restart kills a running paid book (ysvsr 11-19 x2, 11-24 x1, 11-25 x1). Wait up to
# 20 min while one runs; FORCE=1 skips the wait (only for a site-down fix). The wait sits AFTER the image build and
# right before the restart: the build takes minutes, and a check before it let a book start mid-build (11-25 16:52).
# ssh timeouts: the Mac slept mid-wait on 12-06 and a plain ssh hung the deploy for 12 h
wait_idle() {
  [[ -n $FORCE ]] && return 0
  for i in {1..40}; do
    busy=$(ssh -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 $host 'tail -n 4000 /opt/pdf2epub/data/conversions.log' | python3 scripts/paid_busy.py)
    # ponytail (12-12, K L): also ask the running app which jobs it holds (scripts/jobs_busy.py); an ssh or
    # exec failure counts as busy, never as idle
    jobs=$(ssh -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 $host \
      'cd /opt/pdf2epub && docker compose exec -T app python3 - < src/scripts/jobs_busy.py' 2>/dev/null) || jobs="unknown (check failed)"
    busy="$busy $jobs"; busy=${busy## }; busy=${busy%% }
    [[ -z $busy ]] && return 0
    (( i == 40 )) && { print "paid conversion still running after 20 min ($busy), not deploying; FORCE=1 to override"; return 1 }
    print "paid conversion running ($busy), waiting 30 s"
    sleep 30
  done
}
print "deploying $(git rev-parse --short HEAD) to $host"
ssh $host 'rm -rf /opt/pdf2epub/src.new && mkdir -p /opt/pdf2epub/src.new' || exit 1
git archive HEAD | ssh $host 'tar -x -C /opt/pdf2epub/src.new' || exit 1
ssh $host 'cd /opt/pdf2epub && rm -rf src && mv src.new src && cp src/deploy/docker-compose.yml . \
  && cat src/deploy/Caddyfile > Caddyfile && docker compose build' || exit 1
wait_idle || exit 1
# caddy reload is graceful (open uploads keep going); cat > keeps the mounted file's inode.
# The app is asked once more in the same command as the restart, so no book starts between check and restart
guard='b=$(docker compose exec -T app python3 - < src/scripts/jobs_busy.py) || { echo "job check failed, not restarting"; exit 3; }
  [ -n "$b" ] && { echo "a book just started ($b), not restarting"; exit 3; }'
[[ -n $FORCE ]] && guard=true
ssh $host "cd /opt/pdf2epub && $guard"'
  docker compose up -d && docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile \
  && docker image prune -f >/dev/null' || { print "not deployed: rerun scripts/deploy.sh in a few minutes"; exit 1 }
for i in {1..30}; do
  code=$(ssh $host 'curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/stats')
  [[ $code == 200 ]] && { print "live: /stats 200"; exit 0 }
  sleep 5
done
print "app not answering on the box after 150 s"; exit 1
