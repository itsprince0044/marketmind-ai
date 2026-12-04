#!/bin/sh
# Schedule `python -m app.forecast nightly` hourly with launchd (macOS). The command itself decides, per
# market, whether it is due (session closed over an hour ago, next not yet open, no forecasts made), so
# hourly runs are cheap and survive sleep, time zones and daylight saving.
#   scripts/install_nightly.sh            install or update
#   scripts/install_nightly.sh uninstall  remove
set -eu
LABEL=com.marketmind.nightly
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/marketmind-nightly.log"
BACKEND="$(cd "$(dirname "$0")/.." && pwd)"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [ "${1:-}" = uninstall ]; then
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi
[ -x "$BACKEND/.venv/bin/python" ] || { echo "missing $BACKEND/.venv: create the virtualenv first" >&2; exit 1; }

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$BACKEND/.venv/bin/python</string><string>-m</string><string>app.forecast</string><string>nightly</string>
  </array>
  <key>WorkingDirectory</key><string>$BACKEND</string>
  <key>StartInterval</key><integer>3600</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL: runs hourly, log at $LOG"
