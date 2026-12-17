#!/bin/sh
# Put MarketMind online from this Mac: the Vercel website (https://marketmind-ai-tau.vercel.app) reads data
# from the API here through a free ngrok tunnel. Run ./live.sh and leave the window open; Ctrl+C stops it.
# First time only: brew install ngrok, then ngrok config add-authtoken <your token>.
# The ngrok address stays the same and reconnects by itself after the internet drops.
# shortcut: needs this Mac awake and online, and the free plan allows 20,000 requests and 1 GB a month;
# move the API to a server (docs/DEPLOY.md) for an always-on link.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.docker/bin:/opt/homebrew/bin:$PATH"
SITE=https://marketmind-ai-tau.vercel.app

# true only when the address answers with MarketMind's own health reply (error pages and other hosts don't)
ours() { curl -fs --max-time 10 "$1/health" 2>/dev/null | grep -q '"database":"ok"'; }

echo "Starting MarketMind in Docker..."
docker compose up -d >/dev/null 2>&1

echo "$(date +%H:%M) Opening the tunnel..."
LOG=$(mktemp -t marketmind-tunnel)
# --inspect=false: don't keep copies of requests (they include sign-in details)
ngrok http 8010 --inspect=false --log="$LOG" --log-format=logfmt >/dev/null 2>&1 &
TUNNEL=$!
trap 'kill $TUNNEL 2>/dev/null || true' EXIT
trap 'echo; echo "Stopped: sign-in on the website is off until you run ./live.sh again."; exit 0' INT TERM
caffeinate -dims -w $$ &  # keep the Mac awake while this runs

URL=""
for _ in $(seq 1 30); do
  URL=$(grep 'started tunnel' "$LOG" 2>/dev/null | grep -oE 'url=https://[^ ]+' | head -1 | cut -d= -f2 || true)
  [ -n "$URL" ] && ours "$URL" && break
  kill -0 "$TUNNEL" 2>/dev/null || break  # ngrok gave up: the reason is in its log
  sleep 2
done
if [ -z "$URL" ] || ! ours "$URL"; then
  echo "The tunnel didn't start. ngrok said:"
  grep -oE 'err="[^"]+"' "$LOG" | grep -v '"<nil>"' | tail -1 || echo "nothing (is the internet on?)"
  exit 1
fi

echo "$(date +%H:%M) Pointing Vercel at the tunnel and rebuilding the website (about 1 minute)..."
for env in production preview; do
  vercel env update BACKEND_URL "$env" --value "$URL" --yes --cwd frontend >/dev/null 2>&1 \
    || vercel env add BACKEND_URL "$env" --value "$URL" --no-sensitive --yes --cwd frontend >/dev/null 2>&1
done
vercel redeploy "$SITE" --target production --cwd frontend >/dev/null 2>&1 \
  || { echo "Vercel didn't rebuild the website. Check the internet and run ./live.sh again."; exit 1; }
echo "$(date +%H:%M) Live: $SITE"
echo "Keep this window AND the lid open: closing the lid puts the Mac to sleep and takes sign-in down. Ctrl+C to stop."
wait "$TUNNEL" || true
echo "$(date +%H:%M) The tunnel closed. Run ./live.sh again."
