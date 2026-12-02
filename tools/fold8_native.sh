#!/bin/bash
# Galaxy Z Fold 8 (SM8850 / Adreno 840, borrowed, 2026-10-20) native GPU column for Tables 4/4c: base E3 at 60 and 120 Hz,
# the §5.3 native k sweep, and one FG control that records what NNAPI falls back to (the Fold has NO vendor NNAPI driver,
# CPU reference only → no NPU FG column). Conditions from Main (the author AFK): use the phone AS IS — unplugged, no setting
# changes, no taps; screen_off_timeout is 30 s and a screen-off means the PIN lock, so our FLAG_KEEP_SCREEN_ON activity is
# launched ON TOP of NPUBench's app (never a dark gap). Only com.neonswarm.research is touched; it is uninstalled at the end.
# Two phases, each on Main's word:
#   PHASE=install tools/fold8_native.sh   # on "install": device + found state, perfetto probe, install (Play Protect guard), gates
#   PHASE=run     tools/fold8_native.sh   # right after: gates, am start on top (log line "IN FRONT"), suite, pull, uninstall
# Run both under one `caffeinate -is` (the Mac drives the run). Log: results/android/fold8_native.log.
# Log markers for the session to relay: "IN FRONT" (tell Main at once), "LAST JOB STARTED" (if Main asks for it), "=== done".
# Env: BATT_MIN=40 TEMP_MAX=38 (battery °C) THERMAL_MAX=1 INSTALL_TIMEOUT=180 (s; NPUBench's install took 88 s with no tap — Play Protect scan; a dialog would need a tap)
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/results/android"; LOG="$ROOT/results/android/fold8_native.log"
exec > >(tee -a "$LOG") 2>&1
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="$ANDROID_HOME/platform-tools/adb"
PKG=com.neonswarm.research
APK="$ROOT/android/app/build/outputs/apk/release/app-release.apk"
DEV_RESULTS=/sdcard/Android/data/$PKG/files/NeonSwarmResults
PHASE="${PHASE:-}"; BATT_MIN="${BATT_MIN:-40}"; TEMP_MAX="${TEMP_MAX:-38}"; THERMAL_MAX="${THERMAL_MAX:-1}"
INSTALL_TIMEOUT="${INSTALL_TIMEOUT:-180}"
LAST_JOB=S2P2-E4-k256-r30p60-fgnet
# android_run.sh prepends one 15 s PRIMER; the second one keeps NPUBench's force-stop + uninstall underneath out of E3.
SUITE="${SUITE:-PRIMER,S2P2-E3,S2P2-E3-r120p120,S2P2-E4-k64,S2P2-E4-k128,S2P2-E4-k256,S2P2-E4-k512,$LAST_JOB}"   # env SUITE= for a short re-run
LAST_JOB="${SUITE##*,}"
ts() { date -u +%H:%M:%SZ; }
stop_app() { "$ADB" shell am force-stop $PKG >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5; do [ -z "$("$ADB" shell pidof $PKG 2>/dev/null | tr -d '\r')" ] && { echo "$(ts) $PKG stopped (pidof empty)"; return 0; }; sleep 2; done
  echo "$(ts) WARNING: $PKG still has a pid after force-stop"; return 1; }
top() { "$ADB" shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -m1 topResumedActivity | grep -oE '[A-Za-z0-9_.]+/[A-Za-z0-9_.]+' | head -1; }
state() {  # one line of device state
  local b
  b=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r')
  THERMAL=$("$ADB" shell dumpsys thermalservice 2>/dev/null | tr -d '\r' | grep -m1 -oE "Thermal Status: [0-9]+" | awk '{print $3}')
  WAKE=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "mWakefulness=[A-Za-z]+" | cut -d= -f2)
  LOCK=$("$ADB" shell dumpsys window 2>/dev/null | tr -d '\r' | grep -q "isKeyguardShowing=true" && echo locked || echo unlocked)
  LEVEL=$(echo "$b" | awk '/^ *level:/{print $2}'); PLUGGED=$(echo "$b" | awk '/(AC|USB|Wireless) powered: true/{f=1} END{print f+0}')
  TEMP=$(echo "$b" | awk '/^ *temperature:/{printf "%d", $2/10; exit}')   # One UI lists more "…temperature:" lines
  echo "$(ts) battery ${LEVEL:-?} % plugged=$PLUGGED thermal=${THERMAL:-?} wake=${WAKE:-?} $LOCK temp=${TEMP:-?} C top=$(top)"
}
wait_unlock() {  # read-only poll: the author unlocks the phone by hand (Main, 2026-10-20 20:4x), max LOCK_WAIT s
  local t0; t0=$(date +%s)
  while :; do state >/dev/null; [ "$LOCK" = unlocked ] && [ "${WAKE:-}" = Awake ] && return 0
    [ $(( $(date +%s) - t0 )) -lt "${LOCK_WAIT:-0}" ] || return 0
    echo "$(ts) waiting for unlock (${WAKE:-?} / $LOCK)"; sleep 5; done; }
gates_ok() { wait_unlock  # lock/screen → STOP (adb can't fix them, no taps allowed); the rest → STOP too (no waiting on a borrowed phone)
  state
  [ "$LOCK" = unlocked ] && [ "${WAKE:-}" = Awake ] || { echo "STOP: screen ${WAKE:-?} / $LOCK — no unlock possible; tell Main"; return 3; }
  [ "${THERMAL:-9}" -le "$THERMAL_MAX" ] || { echo "STOP: thermal ${THERMAL:-?} > $THERMAL_MAX"; return 3; }
  [ "${LEVEL:-0}" -ge "$BATT_MIN" ] || { echo "STOP: battery ${LEVEL:-?} % < $BATT_MIN"; return 3; }
  [ "${TEMP:-99}" -le "$TEMP_MAX" ] || { echo "STOP: battery ${TEMP:-?} C > $TEMP_MAX"; return 3; }
  echo "$(ts) gates passed"; }

echo "=== fold8_native PHASE=$PHASE $(date -u +%Y-%m-%dT%H:%M:%SZ) (WIB = UTC+7)"
case "$PHASE" in install|run) ;; *) sed -n '2,13p' "$0"; exit 2 ;; esac
echo "Mac: $(pmset -g ac 2>/dev/null | grep -m1 -oE "Wattage = [0-9]+W" || echo "no AC adapter?") · $(pmset -g batt | sed -n 2p | tr -s ' ')"
MATCH=$("$ADB" devices | awk -F'\t' '/RRGL808STFK/ && $2=="device"{print $1}')
[ "$(echo "$MATCH" | grep -c .)" = 1 ] || { echo "STOP: Fold 8 not (uniquely) on adb:"; "$ADB" devices; exit 2; }
export ANDROID_SERIAL="$MATCH"; echo "$(ts) ANDROID_SERIAL=$ANDROID_SERIAL"

if [ "$PHASE" = install ]; then
  # APK: the normal bf5feae release build (no validation layer) with every config of the suite
  if unzip -l "$APK" | grep -q VkLayer_khronos_validation; then echo "STOP: the APK on disk is the validation build"; exit 1; fi
  LIST=$(unzip -l "$APK")   # one listing: `unzip | grep -q` under pipefail fails on SIGPIPE
  for c in ${SUITE//,/ }; do grep -q "assets/bench-$c\.json" <<< "$LIST" || { echo "STOP: APK lacks bench-$c.json"; exit 1; }; done
  echo "$(ts) APK OK: $(shasum "$APK" | cut -c1-12), $(ls -la "$APK" | awk '{print $6, $7, $8}')"
  echo "--- found state (read only; nothing here changes a setting)"; state
  echo "model: $("$ADB" shell getprop ro.product.model | tr -d '\r') build $("$ADB" shell getprop ro.build.display.id | tr -d '\r') sdk $("$ADB" shell getprop ro.build.version.sdk | tr -d '\r')"
  echo "settings: screen_off_timeout=$("$ADB" shell settings get system screen_off_timeout | tr -d '\r') stay_on=$("$ADB" shell settings get global stay_on_while_plugged_in | tr -d '\r') peak_refresh_rate=$("$ADB" shell settings get system peak_refresh_rate | tr -d '\r') min_refresh_rate=$("$ADB" shell settings get system min_refresh_rate | tr -d '\r') low_power=$("$ADB" shell settings get global low_power | tr -d '\r') brightness=$("$ADB" shell settings get system screen_brightness | tr -d '\r') auto=$("$ADB" shell settings get system screen_brightness_mode | tr -d '\r')"
  echo "display: $("$ADB" shell dumpsys display 2>/dev/null | tr -d '\r' | grep -m4 -oE "(mActiveModeId|mUserPreferredModeId|renderFrameRate|mActiveRenderFrameRate)=[0-9.]+" | tr '\n' ' ')"
  echo "already installed? $("$ADB" shell pm path $PKG 2>/dev/null | tr -d '\r')"
  # Perfetto probe (no screen needed): does an unrooted trace start on One UI 9 / Android 17?
  P=$(printf '%s\n' 'buffers { size_kb: 1024 }' 'data_sources { config { name: "linux.ftrace" ftrace_config { ftrace_events: "power/gpu_frequency" } } }' 'duration_ms: 2000' \
      | "$ADB" shell perfetto --txt -c - --background -o /data/misc/perfetto-traces/neonswarm_probe.pftrace 2>&1 | tr -d '\r' | tail -1)
  sleep 3; "$ADB" shell rm -f /data/misc/perfetto-traces/neonswarm_probe.pftrace
  if [[ "$P" =~ ^[0-9]+$ ]]; then echo "$(ts) perfetto OK (probe pid $P) → TRACE=1"; echo 1 > "$ROOT/results/android/.fold8_trace"
  else echo "$(ts) perfetto probe failed ($P) → TRACE=0 (run untraced)"; echo 0 > "$ROOT/results/android/.fold8_trace"; fi
  # Install with a timeout: a Play Protect dialog blocks `adb install` until someone taps — nobody can.
  echo "$(ts) installing (timeout ${INSTALL_TIMEOUT}s)"
  if perl -e 'alarm shift; exec @ARGV' "$INSTALL_TIMEOUT" "$ADB" install -r "$APK"; then echo "$(ts) install OK"
  else echo "$(ts) STOP: install failed or timed out (Play Protect dialog?) — tell Main; nothing launched"
    echo "installed now? $("$ADB" shell pm path $PKG 2>/dev/null | tr -d '\r')"; exit 4; fi
  echo "versionName: $("$ADB" shell dumpsys package $PKG | tr -d '\r' | grep -m1 -oE 'versionName=[^ ]+') $("$ADB" shell dumpsys package $PKG | tr -d '\r' | grep -m1 lastUpdateTime | sed 's/^ *//')"
  gates_ok || exit 3
  echo "=== install phase done $(ts) — ready to launch on top (PHASE=run)"
  exit 0
fi

# PHASE=run
"$ADB" shell pm path $PKG >/dev/null 2>&1 || { echo "STOP: $PKG not installed — run PHASE=install first"; exit 1; }
gates_ok || exit 3
TRACE=$(cat "$ROOT/results/android/.fold8_trace" 2>/dev/null || echo 0)
# Main (2026-10-20): NeonTide installs before our suite, never during it → wait (read-only) for its package, max 300 s
for _ in $(seq 1 "${NT_WAIT:-60}"); do "$ADB" shell pm path org.neontide.lab 2>/dev/null | grep -q package: && break; sleep 5; done
echo "$(ts) org.neontide.lab: $("$ADB" shell pm path org.neontide.lab 2>/dev/null | tr -d '\r' | grep -c package:) path(s) — launching"
gates_ok || exit 3
# Watcher: "IN FRONT" once our activity is top-resumed, "LAST JOB STARTED" once the last job's directory appears.
( for _ in $(seq 1 60); do case "$(top)" in $PKG/*) echo "$(ts) IN FRONT ($(top)) — tell Main"; break ;; esac; sleep 1; done
  for _ in $(seq 1 900); do
    "$ADB" shell "ls -d $DEV_RESULTS/*/*-$LAST_JOB" >/dev/null 2>&1 && { echo "$(ts) LAST JOB STARTED ($LAST_JOB)"; break; }
    "$ADB" shell pidof $PKG >/dev/null 2>&1 || break; sleep 3; done ) &
WATCH=$!
( while :; do sleep 10; "$ADB" shell pidof $PKG >/dev/null 2>&1 || break
    echo "$(ts) display: $("$ADB" shell dumpsys display 2>/dev/null | tr -d '\r' | grep -oE "mActiveRenderFrameRate=[0-9.]+" | tr '\n' ' ')sf: $("$ADB" shell dumpsys SurfaceFlinger 2>/dev/null | tr -d '\r' | grep -m2 -iE "refresh-rate|activeMode|renderRate" | tr -s ' ' | tr '\n' ' ' | cut -c1-200)"; done ) &
RATES=$!
echo "$(ts) RUN start (TRACE=$TRACE) suite PRIMER,$SUITE"
if [ "$TRACE" = 1 ]; then RUNNER="$ROOT/tools/android_gpufreq_trace.sh"; else RUNNER="$ROOT/tools/android_run.sh"; fi
if NO_INSTALL=1 PRIMER=1 REPEATS=1 "$RUNNER" "$SUITE"; then echo "$(ts) RUN ok"; RC=0; else echo "$(ts) RUN FAILED"; RC=4; fi
kill $WATCH $RATES 2>/dev/null; wait $WATCH $RATES 2>/dev/null
stop_app || true
echo "--- end state"; state

# Readout, then uninstall only once the run is safely on the Mac
NEW=$(ls -t "$ROOT/results/android/NeonSwarmResults" | grep -E '^20' | head -1)
NJOBS=$(ls "$ROOT/results/android/NeonSwarmResults/$NEW"/*/summary.json 2>/dev/null | wc -l | tr -d ' ')
echo "newest run: $NEW ($NJOBS job summaries; expected $(( $(tr , "\n" <<< "$SUITE" | wc -l) + 1 )) incl. the PRIMERs)"
[ -f "$ROOT/results/android/NeonSwarmResults/$NEW/gpufreq.txt" ] && { echo "--- gpufreq.txt"; cat "$ROOT/results/android/NeonSwarmResults/$NEW/gpufreq.txt"; }
python3 "$ROOT/tools/summarize.py" "$ROOT/results/android/NeonSwarmResults/$NEW" 2>&1 | head -40
if [ "$RC" = 0 ] && [ "$NJOBS" -ge 1 ]; then
  "$ADB" uninstall $PKG; sleep 1
  "$ADB" shell pm path $PKG >/dev/null 2>&1 && echo "WARNING: $PKG still installed" || echo "$(ts) $PKG uninstalled (pm path empty)"
else echo "$(ts) NOT uninstalled (run failed or nothing pulled) — the data is still on the phone; pull, then uninstall by hand"; fi
echo "=== done $(ts) rc=$RC — say 'done fold8' to Main"
exit $RC
