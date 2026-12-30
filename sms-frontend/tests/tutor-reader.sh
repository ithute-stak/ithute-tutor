#!/usr/bin/env bash
# Only the local Next server with synthetic routes. Never record a real session.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && -n "${DISPLAY:-}" && -n "${DBUS_SESSION_BUS_ADDRESS:-}" ]]
[[ -z "${BROWSER_PASSWORD:-}" && -z "${DATABASE_URL:-}" ]]
umask 077
work=$(mktemp -d "$RUNNER_TEMP/reader.XXXXXXXX")
export HOME="$work" XDG_RUNTIME_DIR="$work/runtime" ACCESSIBILITY_ENABLED=1
unset NO_AT_BRIDGE
mkdir -m 700 "$XDG_RUNTIME_DIR"
cleanup() {
  for pid in "${reader:-}" "${pulse:-}" "${windows:-}" "${web:-}"; do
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
gsettings set org.gnome.desktop.a11y.applications screen-reader-enabled true
for flag in IsEnabled ScreenReaderEnabled; do
  gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
    --method org.freedesktop.DBus.Properties.Set org.a11y.Status "$flag" '<true>'
done
export GTK_MODULES=gail:atk-bridge
export AT_SPI_BUS_ADDRESS=$(gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
  --method org.a11y.Bus.GetAddress | cut -d"'" -f2)
[[ "$AT_SPI_BUS_ADDRESS" == unix:* ]]
# Use a private null sink. Speech Dispatcher needs an output device even
# when no audio is retained or played. Only a local Unix socket is loaded.
pulseaudio -n --daemonize=no --exit-idle-time=-1 \
  -L module-native-protocol-unix -L 'module-null-sink sink_name=synthetic' \
  >"$work/pulse.log" 2>&1 &
pulse=$!
sleep 2
kill -0 "$pulse"
timeout -k 2s 10s spd-say -w "Speech test"
orca --version
orca --enable=speech --debug --debug-file="$work/reader.log" >"$work/console" 2>&1 &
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
for event in ("window:activate", "object:state-changed:focused", "chrome", "traceback", "exception",
              "speech dispatcher", "speech is disabled", "speech enabled", "failed",
              "locus of focus", "document:load-complete", "event manager"):
    print("Orca diagnostics", event, sum(event in line.lower() for line in trace))
for label in ("monthly report", "show absences only", "try again", "review application",
              "flagged answers", "occupancy by room", "campus", "book room",
              "save booking", "weekly period already uses", "application accepted",
              "could not verify", "check out", "checkout saved", "refresh the stay",
              "reload", "checked out"):
    print("Orca match", label, sum(label in line for line in spoken))
# Startup messages alone must never satisfy the control check. Keep individual
# phrase counts above for manual review, including interrupted announcements.
workflows = {
    "attendance": ("monthly report", "show absences only", "could not verify", "try again"),
    "admissions": ("review application", "flagged answers", "application accepted"),
    "boarding": ("occupancy by room", "check out", "checkout saved", "refresh the stay"),
    "booking": ("book room", "save booking", "weekly period already uses"),
}
missing = []
for name, phrases in workflows.items():
    matches = sum(any(phrase in line for phrase in phrases) for line in spoken)
    print("Orca workflow", name, matches)
    if not matches:
        missing.append(name)
if missing:
    raise SystemExit("No verified Tutor speech for " + ", ".join(missing))
PY
