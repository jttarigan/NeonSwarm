#!/bin/bash
# Neural Engine placement check: records an Instruments "Core AI" trace (it carries the ane-hw-intervals track) of OUR
# app while tools/ios_device_run.sh runs a suite, then prints the Neural Engine activity it saw (tools/ane_intervals.py).
# No Neural Engine predictions while a COREML job ran = Core ML placed the model on the CPU/GPU.
# Recipe from Beatflow (docs/DEVICE_DAY_CHECKLIST.md): don't add --instrument 'Neural Engine' (over Wi-Fi it ends the
# recording after ~1 s); wake the Wi-Fi link first; copying takes minutes afterwards.
# 2026-10-15 recipe fix: the first version recorded --all-processes for 360 s; on the iPhone 12 over Wi-Fi (10-14) xctrace
# hung after its time limit at 987 MB, ignored SIGINT and left an unreadable trace. Now: start the suite, wait for the
# app's process to appear, --attach to its pid only, short limit (default 120 s), and a watchdog that stops xctrace
# (SIGINT, then SIGTERM) if it is still running 3 min after its limit. Use a short suite (one ~65 s job, PRIMER=0).
# Usage: DEVICE=<udid> tools/ios_ane_trace.sh <suite> [trace seconds, default 120]
#   → results/ios/traces/<utc>_<suite>.trace and _ane.xml; the suite's results land where ios_device_run.sh puts them.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${DEVICE:?set DEVICE=<udid>}"
SUITE="${1:?usage: DEVICE=<udid> tools/ios_ane_trace.sh <suite> [seconds]}"
SECS="${2:-120}"
OUT="$ROOT/results/ios/traces"; mkdir -p "$OUT"
T="$OUT/$(date -u +%Y-%m-%dT%H-%M-%SZ)_${SUITE//,/+}.trace"
TMP="$(mktemp -d -t neonswarm-ane)"; trap 'rm -rf "$TMP"' EXIT

app_pid() {   # prints the pid of our app on the device, or nothing
  xcrun devicectl device info processes --device "$DEVICE" --json-output "$TMP/procs.json" >/dev/null 2>&1 || return 0
  python3 -c 'import json,sys
for p in json.load(open(sys.argv[1]))["result"]["runningProcesses"]:
    if "NeonSwarm.app/" in (p.get("executable") or ""): print(p["processIdentifier"]); break' "$TMP/procs.json" 2>/dev/null || true
}

xcrun devicectl device info details --device "$DEVICE" >/dev/null 2>&1 || true   # wakes an idle Wi-Fi tunnel
# Instruments needs its own link to the phone: `xcrun xctrace list devices` must list it under "== Devices ==", not
# "Devices Offline" (2026-10-15, iPhone 12 over the a campus Wi-Fi: devicectl fine, xctrace offline → no process found).
if xcrun xctrace list devices 2>/dev/null | sed -n '/== Devices ==/,/== Devices Offline ==/p' | grep -q "$DEVICE"; then :; else
  echo "xctrace sees $DEVICE as offline (xcrun xctrace list devices) — no trace possible. Over Wi-Fi Instruments finds the" >&2
  echo "phone through Bonjour _apple-mobdev2._tcp (check: dns-sd -B _apple-mobdev2._tcp); devicectl uses _remotepairing._tcp," >&2
  echo "so devicectl can work while Instruments can't. Use the home Wi-Fi (on a campus Wi-Fi only _remotepairing showed, 2026-10-15)." >&2; exit 1
fi
OLD=$(app_pid)                             # a leftover instance is terminated by the runner's launch; never attach to it
PRIMER=0 "$ROOT/tools/ios_device_run.sh" "$SUITE" > "$TMP/run.log" 2>&1 &
RUN_PID=$!
PID=""
for ((t = 0; t < 900; t += 3)); do         # the runner rebuilds + reinstalls first (~5 min)
  kill -0 "$RUN_PID" 2>/dev/null || break
  P=$(app_pid); if [ -n "$P" ] && [ "$P" != "$OLD" ]; then PID=$P; break; fi
  sleep 3
done
if [ -z "$PID" ]; then
  wait "$RUN_PID" || true; cat "$TMP/run.log"; echo "never saw the app's process; no trace recorded" >&2; exit 1
fi
# xctrace does not take devicectl's pid ("Cannot find process for provided pid", iPhone 12, 2026-10-15) → attach by the
# executable's name; the pid only gates the start (the new instance is up, not a leftover).
echo "app pid $PID (devicectl) — recording ${SECS}s, attach by name ${ATTACH:-NeonSwarm}"
# 2026-10-16 (iPhone 12, home Wi-Fi, xctrace online): "Cannot find process matching name" right after devicectl showed
# the pid — Instruments' process list lags devicectl's → retry the attach every 3 s for up to ~30 s.
for ((a = 0; a < 10; a++)); do
  xcrun xctrace record --no-prompt --quiet --template 'Core AI' --device "$DEVICE" --attach "${ATTACH:-NeonSwarm}" \
    --time-limit "${SECS}s" --output "$T" > "$TMP/xctrace.log" 2>&1 &
  TRACE_PID=$!
  sleep 3
  if kill -0 "$TRACE_PID" 2>/dev/null || ! grep -q "Cannot find process" "$TMP/xctrace.log"; then break; fi
  echo "attach try $((a + 1)): $(head -1 "$TMP/xctrace.log")"
done
( sleep $((SECS + 180)); kill -INT "$TRACE_PID" 2>/dev/null && echo "watchdog: SIGINT to xctrace" >&2
  sleep 30; kill -TERM "$TRACE_PID" 2>/dev/null && echo "watchdog: SIGTERM to xctrace" >&2 ) &
DOG_PID=$!
wait "$TRACE_PID" || echo "xctrace exited with $? (a time-limit or target-exit stop is normal)"; cat "$TMP/xctrace.log"
pkill -P "$DOG_PID" 2>/dev/null || true; kill "$DOG_PID" 2>/dev/null || true   # its sleep would hold our stdout open
RC=0; wait "$RUN_PID" || RC=$?
cat "$TMP/run.log"
[ "$RC" = 0 ] || echo "suite runner exited with $RC" >&2
[ -e "$T" ] || { echo "no trace recorded ($T missing)" >&2; exit 1; }
xcrun xctrace export --input "$T" --toc | grep -E '<duration>|<end-reason>' || true
xcrun xctrace export --input "$T" --xpath '/trace-toc/run[@number="1"]/data/table[@schema="ane-hw-intervals"]' > "${T%.trace}_ane.xml"
python3 "$ROOT/tools/ane_intervals.py" "${T%.trace}_ane.xml"
echo "trace: $T"
exit "$RC"
