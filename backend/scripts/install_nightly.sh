#!/bin/sh
# Schedule, hourly with launchd (macOS):
#   python -m app.forecast nightly   decides per market whether it is due (session closed over an hour ago,
#                                    next not yet open, no forecasts made): cheap, survives sleep, time zones, DST
#   python -m app.feeds              headlines (older than 15 min) and the earnings / dividend calendar (12 h)
#   python -m app.studies.forward run  silent forward test: weekly avoid list after Friday's close, scored a week later
#   python -m app.studies.outlook run  the dashboard's weekly outlook, after each week's last close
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
    <string>/bin/sh</string><string>-c</string>
    <string>cd "$BACKEND" &amp;&amp; .venv/bin/python -m app.forecast nightly; .venv/bin/python -m app.feeds; .venv/bin/python -m app.studies.forward run; .venv/bin/python -m app.studies.outlook run</string>
  </array>
  <key>WorkingDirectory</key><string>/</string><!-- the shell starts outside ~/Documents (macOS privacy), then cds -->
  <key>StartInterval</key><integer>3600</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL: runs hourly, log at $LOG"
