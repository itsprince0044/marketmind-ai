#!/bin/sh
# Put MarketMind online from this Mac: the Vercel website (https://marketmind-ai-tau.vercel.app) reads data
# from the API here through a free Cloudflare tunnel. Run ./live.sh and leave the window open; Ctrl+C stops it.
# The tunnel's address changes on every start, so this updates Vercel and rebuilds the site (about 1 minute).
# A free tunnel can't recover after the internet drops, so this checks it every 30 seconds and reconnects.
# shortcut: needs this Mac awake and online; move the API to a server (docs/DEPLOY.md) for an always-on link.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.docker/bin:/opt/homebrew/bin:$PATH"
SITE=https://marketmind-ai-tau.vercel.app
LOG=$(mktemp -t marketmind-tunnel)
TUNNEL=""

connect() {
  [ -n "$TUNNEL" ] && kill "$TUNNEL" 2>/dev/null || true
  echo "$(date +%H:%M) Opening the tunnel..."
  : >"$LOG"
  cloudflared tunnel --no-autoupdate --url http://localhost:8010 >"$LOG" 2>&1 &
  TUNNEL=$!
  URL=""
  for _ in $(seq 1 60); do
    URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" | head -1 || true)
    [ -n "$URL" ] && curl -fs "$URL/health" >/dev/null 2>&1 && break
    sleep 2
  done
  if ! curl -fs "$URL/health" >/dev/null 2>&1; then
    echo "$(date +%H:%M) The tunnel didn't start (is the internet on?). Trying again in 30 seconds."
    URL=""; return 1
  fi
  echo "$(date +%H:%M) Pointing Vercel at $URL and rebuilding the website..."
  for env in production preview; do
    vercel env update BACKEND_URL "$env" --value "$URL" --yes --cwd frontend >/dev/null 2>&1 \
      || vercel env add BACKEND_URL "$env" --value "$URL" --no-sensitive --yes --cwd frontend >/dev/null 2>&1
  done
  vercel redeploy "$SITE" --target production --cwd frontend >/dev/null 2>&1
  echo "$(date +%H:%M) Live: $SITE"
}

echo "Starting MarketMind in Docker..."
docker compose up -d >/dev/null 2>&1
pkill -f "cloudflared tunnel --no-autoupdate --url http://localhost:8010" 2>/dev/null || true
trap 'kill $TUNNEL 2>/dev/null; echo; echo "Stopped: the website shows errors until you run ./live.sh again."; exit 0' INT TERM
caffeinate -dims -w $$ &  # keep the Mac awake while this runs
connect || true
echo "Leave this window open; Ctrl+C to stop."

misses=0
while true; do
  sleep 30
  if [ -n "$URL" ] && curl -fs --max-time 10 "$URL/health" >/dev/null 2>&1; then misses=0; continue; fi
  misses=$((misses + 1))
  if [ -z "$URL" ] || [ "$misses" -ge 3 ]; then
    echo "$(date +%H:%M) The tunnel stopped answering; reconnecting."
    connect && misses=0 || true
  fi
done
