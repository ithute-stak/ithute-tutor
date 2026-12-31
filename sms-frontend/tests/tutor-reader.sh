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
  # The reader and desktop write state as they exit. Wait for this shell's
  # own children before deleting their private home, even on test failure.
  local pid status=$?
  local -a children=()
  for pid in "${reader:-}" "${collector:-}" "${windows:-}" "${pulse:-}" "${web:-}"; do
    if [[ -n "$pid" ]] && kill "$pid" 2>/dev/null; then children+=("$pid"); fi
  done
  for _ in {1..40}; do
    [[ -z "$(jobs -pr)" ]] && break
    sleep .1
  done
  for pid in "${children[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid" 2>/dev/null || true; fi
    wait "$pid" 2>/dev/null || true
  done
  # A D-Bus helper may flush preferences just after the reader exits.
  for _ in {1..3}; do
    if rm -rf -- "$work"; then return "$status"; fi
    sleep .2
  done
  echo "Could not remove the disposable reader home" >&2
  exit 1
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
# The reader can buffer a regular debug file while the test waits for its
# final utterance. Give it a private terminal for line buffering. Record
# the unchanged byte stream immediately, without echo or newline conversion.
python - "$work" <<'PY' &
import os
from pathlib import Path
import sys
import tty

work = Path(sys.argv[1])
master, slave = os.openpty()
tty.setraw(slave)
with (work / "reader.log").open("xb", buffering=0) as trace:
    (work / "terminal").write_text(os.ttyname(slave))
    while True:
        chunk = os.read(master, 65536)
        if not chunk:
            break
        trace.write(chunk)
PY
collector=$!
for _ in {1..30}; do
  [[ -s "$work/terminal" ]] && break
  sleep .1
done
terminal=$(cat "$work/terminal")
[[ "$terminal" =~ ^/dev/pts/[0-9]+$ && -c "$terminal" ]]
orca --enable=speech --debug --debug-file="$terminal" >"$work/console" 2>&1 &
reader=$!
# The desktop bus can still be starting after four seconds on cold runners.
# Keep the original settling interval and require a live, writing reader.
sleep 4
for _ in {1..50}; do
  kill -0 "$reader" "$collector"
  [[ -s "$work/reader.log" ]] && break
  sleep .2
done
kill -0 "$reader" "$collector"
if [[ ! -s "$work/reader.log" ]]; then
  echo "Orca did not produce a trace within the startup window" >&2
  exit 1
fi
export ORCA_TRACE="$work/reader.log"
timeout -k 4s 100s node tests/tutor-browser.cjs --reader | tee "$work/browser.log"
kill -0 "$reader" "$collector"
# Only expose fixed labels and counts. Keep raw accessibility logs in this
# temporary directory, never in the Actions log or an uploaded artifact.
python - "$work/reader.log" "$work/browser.log" <<'PY'
from pathlib import Path
import sys
raw = Path(sys.argv[1]).read_bytes()
trace = raw.decode(errors="replace").splitlines()
marks = {line.split()[0]: int(line.split()[1]) for line in Path(sys.argv[2]).read_text().splitlines()
         if line.startswith(("ORCA_RELOAD_BEGIN ", "ORCA_RELOAD_END "))}
start, stop = marks["ORCA_RELOAD_BEGIN"], marks["ORCA_RELOAD_END"]
assert 0 < start < stop <= len(raw)
recovery = raw[start:stop].decode(errors="replace").splitlines()
announcements = [line.split("SPEECH OUTPUT:", 1)[1].lower()
                 for line in recovery if "SPEECH OUTPUT:" in line]
print("Orca checkout recovery events", len(announcements))
for phrase in ("checked out", "stay register updated", "heading", "checkout saved"):
    print("Orca recovery match", phrase, sum(phrase in line for line in announcements))
if not any("stay register updated" in line or "checked out" in line for line in announcements):
    raise SystemExit("Orca missed the confirmed departure after reloading the register")
# These are trace keywords, not counts of uncaught application errors.
categories = {
    "defunct": ("defunct", "no longer exists", "invalid accessible"),
    "object": ("accessible", "atspi", "axobject", "ax_object", "axutils", "ax_utilities"),
    "bus": ("dbus", "g-dbus", "gdbus"),
    "speech": ("speech", "voice", "synthesizer"),
    "focus": ("focus", "caret", "selection"),
    "window": ("window", "desktop"),
    "script": ("script", "event manager"),
}
counts = dict.fromkeys([*categories, "other"], 0)
for line in trace:
    item = line.lower()
    if "exception" in item or "failed" in item:
        key = next((k for k, terms in categories.items() if any(t in item for t in terms)), "other")
        counts[key] += 1
print("Orca diagnostic line groups", counts)
# Attribute diagnostic lines to the same byte windows as the speech probes.
# Only log allowlisted action labels and aggregate counts, never trace content.
required = {
    "eligibility checked", "approval control", "admission decision",
    "attendance filter", "attendance offline retry", "checkout conflict", "checkout recovery",
    "booking conflict", "booking revision", "cancellation recovery",
    "cancellation result", "guardian receipt retry", "guardian receipt recovered",
}
seen = set()
previous = 0
defunct_in_actions = 0
for marker in Path(sys.argv[2]).read_text().splitlines():
    if not marker.startswith("ORCA_WINDOW "):
        continue
    _, begin, end, action = marker.split(" ", 3)
    begin, end = int(begin), int(end)
    if action not in required or action in seen or not previous <= begin < end <= len(raw):
        raise SystemExit("Invalid or repeated Orca action window")
    seen.add(action)
    previous = end
    window = raw[begin:end].decode(errors="replace").lower().splitlines()
    failures = [line for line in window if "failed" in line or "exception" in line]
    stale = sum(any(term in line for term in categories["defunct"]) for line in failures)
    defunct_in_actions += stale
    speech = sum("speech output:" in line for line in window)
    focus = sum("object:state-changed:focused" in line for line in window)
    print("Orca action", action, "speech", speech, "focus", focus, "defunct diagnostics", stale)
    if not speech:
        raise SystemExit("No speech in checked window for " + action)
if seen != required:
    raise SystemExit("Missing Orca action windows: " + ", ".join(sorted(required - seen)))
print("Orca defunct diagnostics during checked actions", defunct_in_actions, "of", counts["defunct"])
# Distinguish an actual Python traceback from a trace keyword. Report
# only fixed buckets. Never print speech, paths, exception text or stacks.
tracebacks = 0
for source, lines in (("debug", trace), ("console", Path(sys.argv[1]).with_name("console").read_text(errors="replace").splitlines())):
    stacks = [n for n, line in enumerate(lines) if "Traceback (most recent call last):" in line]
    kinds = dict.fromkeys(["defunct", "bus", "speech", "object", "focus", "other"], 0)
    for n in stacks:
        stack = []
        for line in lines[n+1:n+31]:
            if "Traceback (most recent call last):" in line:
                break
            stack.append(line.lower())
            if "Error:" in line or "Exception:" in line:
                break
        excerpt = " ".join(stack)
        key = next((k for k in kinds if k in categories and any(term in excerpt for term in categories[k])), "other")
        kinds[key] += 1
    tracebacks += len(stacks)
    print("Orca Python traceback markers", source, len(stacks), kinds)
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
              "reload", "checked out", "check receipt status", "receipt confirmed"):
    print("Orca match", label, sum(label in line for line in spoken))
# Startup messages alone must never satisfy the control check. Keep individual
# phrase counts above for manual review, including interrupted announcements.
workflows = {
    "guardian receipt": ("check receipt status", "receipt confirmed"),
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
if tracebacks:
    raise SystemExit("Unexpected Python traceback in private screen reader logs")
PY
