#!/usr/bin/env bash
# Only the local Next server with synthetic routes. Never record a real session.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && -n "${DISPLAY:-}" && -n "${DBUS_SESSION_BUS_ADDRESS:-}" ]]
[[ -z "${BROWSER_PASSWORD:-}" && -z "${DATABASE_URL:-}" ]]
umask 077
work=$(mktemp -d "$RUNNER_TEMP/reader.XXXXXXXX")
export HOME="$work" XDG_RUNTIME_DIR="$work/runtime" NO_AT_BRIDGE=0
mkdir -m 700 "$XDG_RUNTIME_DIR"
cleanup() {
  for pid in "${reader:-}" "${windows:-}" "${web:-}"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  rm -rf -- "$work"
}
trap cleanup EXIT
node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3217 &
web=$!
curl -fsS --retry 8 --retry-connrefused --retry-delay 1 --max-time 4 http://127.0.0.1:3217/apply >/dev/null
openbox >"$work/windows.log" 2>&1 &
windows=$!
gsettings set org.gnome.desktop.interface toolkit-accessibility true
export GTK_MODULES=gail:atk-bridge
orca --version
orca --debug --debug-file="$work/reader.log" >"$work/console" 2>&1 &
reader=$!
sleep 4
kill -0 "$reader"
timeout -k 4s 100s node tests/tutor-browser.cjs --reader
kill -0 "$reader"
# Only expose fixed labels and counts. Keep raw accessibility logs in this
# temporary directory, never in the Actions log or an uploaded artifact.
python - "$work/reader.log" <<'PY'
from pathlib import Path
import sys
trace = Path(sys.argv[1]).read_text(errors="replace").splitlines()
spoken = [line.split("SPEECH OUTPUT:", 1)[1].lower()
          for line in trace if "SPEECH OUTPUT:" in line]
print("Orca speech events", len(spoken), "trace lines", len(trace))
for label in ("monthly report", "show absences only", "try again", "review application",
              "flagged answers", "occupancy by room", "campus", "book room",
              "save booking", "weekly period already uses"):
    print("Orca match", label, sum(label in line for line in spoken))
if not spoken:
    raise SystemExit("No speech output captured")
PY
