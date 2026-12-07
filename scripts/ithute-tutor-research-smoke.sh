#!/usr/bin/env sh
# Read-only production smoke test. Never creates survey responses or contacts.
set -eu
base="${1:-https://tutor.ithute.co.ls}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
curl -fsS --max-time 20 "$base/research/" > "$tmp/index"
grep -q 'flutter_bootstrap.js' "$tmp/index"
curl -fsS --max-time 20 "$base/research/flutter_bootstrap.js" > "$tmp/bootstrap"
test -s "$tmp/bootstrap"
curl -fsS --max-time 20 "$base/api/market-research/options" > "$tmp/options"
python3 - "$tmp/options" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert len(data["districts"]) == 10
assert "Programming" in data["courses"]
PY
for route in summary contacts recommendations sites reports/pdf reports/xlsx; do
  status="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$base/api/market-research/$route")"
  case "$status" in 401|403) ;; *) echo "Unexpected unauthenticated status $status: $route" >&2; exit 1;; esac
done
curl -fsS --max-time 20 "$base/" >/dev/null
echo "Research portal, public API, admin access boundaries and legacy root passed."
