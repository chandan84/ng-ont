#!/bin/sh
# Runs a tool behind the Google sign-in proxy in one container. If either stops, the container stops and Cloud Run starts a new one.
#   run-with-sign-in.sh "tool command" ["helper command"]
set -u
pids=""
trap 'kill $pids 2>/dev/null; wait; exit 0' TERM INT
env -u OAUTH2_PROXY_CLIENT_SECRET -u OAUTH2_PROXY_COOKIE_SECRET sh -c "exec $1" & pids="$!"
if [ -n "${2:-}" ]; then env -u OAUTH2_PROXY_CLIENT_SECRET -u OAUTH2_PROXY_COOKIE_SECRET sh -c "exec $2" & pids="$pids $!"; fi
oauth2-proxy & pids="$pids $!"
while :; do
  for p in $pids; do kill -0 "$p" 2>/dev/null || { echo "a process stopped; restarting" >&2; kill $pids 2>/dev/null; exit 1; }; done
  sleep 3 & wait $!
done
