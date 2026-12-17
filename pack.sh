#!/bin/sh
# Make MarketMind-copy.zip: everything another computer needs to run MarketMind (docs/ANOTHER-COMPUTER.md).
# Holds the code, market data, forecasts and the demo account. Leaves out API keys and every other account.
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.docker/bin:$PATH"
DEMO=demo@marketmind.test
TMP=$(mktemp -d); OUT="$TMP/MarketMind"; SQL="$TMP/marketmind.sql"
trap 'rm -rf "$TMP"' EXIT
db() { docker compose exec -T db "$@"; }

echo "1/3 Copying the code..."
mkdir -p "$OUT/data" "$OUT/backend/research_cache"
git ls-files -z | rsync -a --from0 --files-from=- ./ "$OUT/"
for d in sec splits; do [ ! -d "backend/research_cache/$d" ] || cp -R "backend/research_cache/$d" "$OUT/backend/research_cache/"; done
cp docs/ANOTHER-COMPUTER.md "$OUT/START-HERE.md"

echo "2/3 Copying the data (a minute or two)..."
[ "$(db psql -U prince -d marketmind -Atc "select count(*) from users where email='$DEMO'")" = 1 ] || { echo "No $DEMO account found."; exit 1; }
db pg_dump -U prince --no-owner marketmind \
  --exclude-table-data=users --exclude-table-data=user_sessions --exclude-table-data=admins \
  --exclude-table-data=super_admins --exclude-table-data=admin_totp --exclude-table-data=watch_items \
  --exclude-table-data='practice_*' --exclude-table-data=email_alert_prefs >"$SQL"
ID=$(db psql -U prince -d marketmind -Atc "select id from users where email='$DEMO'")
rows() {  # table, which rows: append just those rows to the dump
  printf '\nCOPY public.%s FROM stdin;\n' "$1" >>"$SQL"
  db psql -U prince -d marketmind -qc "COPY (select * from $1 where $2) TO STDOUT" >>"$SQL"
  printf '\\.\n' >>"$SQL"
}
rows users "id = $ID"
rows watch_items "user_id = $ID"
rows practice_accounts "user_id = $ID"
rows practice_trades "account_id in (select id from practice_accounts where user_id = $ID)"
gzip -c "$SQL" >"$OUT/data/marketmind.sql.gz"

echo "3/3 Zipping..."
rm -f MarketMind-copy.zip
(cd "$TMP" && zip -qr - MarketMind) >MarketMind-copy.zip
echo "Done: $PWD/MarketMind-copy.zip ($(du -h MarketMind-copy.zip | cut -f1))"
