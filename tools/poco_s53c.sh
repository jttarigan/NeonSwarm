#!/bin/bash
# §5.3 ASYNC/ASYNC2/N30 rows on the POCO X6 Pro under the GPU-clock trace (2026-10-19, after a 3 h run).
# Conditions: phone stays on the charger (~100 %, trickle), nobody taps it. Gates before launch:
#   APK on disk = normal release build with the 9 configs (not the validation build) · the Poco is the only matching
#   adb device · battery >= BATT_MIN · thermal status 0 (cool-down) · screen on and NOT locked (adb
#   cannot wake or unlock the Poco: INJECT_EVENTS refused) · our package not running.
# Usage (under caffeinate):  caffeinate -is tools/poco_s53c.sh            # ~13 min of jobs + the cool-down wait
# APK: the normal release build of bf5feae (copy in build/apk-copies/app-release-bf5feae-normal.apk; restore it if a
#      validation build overwrote android/app/build/outputs/apk/release/app-release.apk — the first gate checks).
# Env: REPEATS=1 (suite launches, order rotated; readout covers the newest REPEATS runs) SUITE=<ids> (default: the 9 async/async2/n30 jobs; 2026-10-21 plugged SERIAL control:
#      SUITE=S2P2-E4-k64,S2P2-E4-k64-r30p60-fgnet,… TAG=s53d) TAG=s53c (log name) PLUGGED_REQ=1 (wait until AC/USB/wireless powered; 0 = battery allowed;
#      on 10-21 the phone was off the charger although it was meant to be plugged) IDLE_TOUCH=120 (s without a touch: someone used the phone at 21:12 on 10-19) BATT_MIN=95 GATE_MAX=1800 (s to wait for thermal/battery) DRY=1 (gates + state only, no install/run)
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/results/android"; LOG="$ROOT/results/android/poco_${TAG:-s53c}.log"
exec > >(tee -a "$LOG") 2>&1
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="$ANDROID_HOME/platform-tools/adb"
PKG=com.neonswarm.research
APK="$ROOT/android/app/build/outputs/apk/release/app-release.apk"
IDLE_TOUCH="${IDLE_TOUCH:-120}"; BATT_MIN="${BATT_MIN:-95}"; GATE_MAX="${GATE_MAX:-1800}"; DRY="${DRY:-0}"; PLUGGED_REQ="${PLUGGED_REQ:-1}"
if [ -z "${SUITE:-}" ]; then
SUITE=S2P2-E4-k64-r30p60-fgnet-async,S2P2-E4-k64-r30p60-fgnet-async2,S2P2-E4-k64-r30p60-fgnet-n30
SUITE=$SUITE,S2P2-E4-k128-r30p60-fgnet-async,S2P2-E4-k128-r30p60-fgnet-async2,S2P2-E4-k128-r30p60-fgnet-n30
SUITE=$SUITE,S2P2-E4-k256-r30p60-fgnet-async,S2P2-E4-k256-r30p60-fgnet-async2,S2P2-E4-k256-r30p60-fgnet-n30
fi
ts() { date -u +%H:%M:%SZ; }
stop_app() { "$ADB" shell am force-stop $PKG >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5; do [ -z "$("$ADB" shell pidof $PKG 2>/dev/null | tr -d '\r')" ] && { echo "$(ts) $PKG stopped (pidof empty)"; return 0; }; sleep 2; done
  echo "$(ts) WARNING: $PKG still has a pid after force-stop"; return 1; }
state() {  # one line of device state
  local b t s w
  # CC-20261128-2 M2: one dropped adb read must not end the slot: retry empty reads
  b=""; for _ in 1 2 3; do b=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r'); [ -n "$b" ] && break; sleep 2; done
  t=$("$ADB" shell dumpsys thermalservice 2>/dev/null | tr -d '\r' | grep -m1 -oE "Thermal Status: [0-9]+" | awk '{print $3}')
  w=""; for _ in 1 2 3; do w=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "mWakefulness=[A-Za-z]+" | cut -d= -f2); [ -n "$w" ] && break; sleep 2; done
  # CC-20261128-1 M2: an unreadable keyguard state is "unknown" (a gate stop), never "unlocked"
  s=""; for _ in 1 2 3; do s=$("$ADB" shell dumpsys window 2>/dev/null | tr -d '\r' | grep -m1 -oE "(is|m)KeyguardShowing=(true|false)" | cut -d= -f2); [ -n "$s" ] && break; sleep 2; done
  case "$s" in true) s=locked ;; false) s=unlocked ;; *) s=unknown ;; esac
  TOUCH=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "lastUserActivityTime=[0-9]+ \([0-9]+ ms ago" | grep -oE "\([0-9]+" | tr -d '(')
  TOUCH_S=$(( ${TOUCH:-0} / 1000 ))
  LEVEL=$(echo "$b" | awk '/^ *level:/{print $2}'); PLUGGED=$(echo "$b" | awk '/(AC|USB|Wireless) powered: true/{f=1} END{print f+0}')
  THERMAL="${t:-?}"; WAKE="${w:-?}"; LOCK="$s"
  echo "$(ts) battery ${LEVEL:-?} % plugged=$PLUGGED thermal=$THERMAL wake=$WAKE $LOCK last_touch=${TOUCH_S}s top=$("$ADB" shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -m1 topResumedActivity | grep -oE '[A-Za-z0-9_.]+/' | head -1 | tr -d /) temp=$(echo "$b" | awk '/temperature:/{print $2/10 " C"}')"
}

echo "=== poco_s53c $(date -u +%Y-%m-%dT%H:%M:%SZ) (WIB = UTC+7) suite: $SUITE"
echo "Mac: $(pmset -g ac 2>/dev/null | grep -m1 -oE "Wattage = [0-9]+W" || echo "no AC adapter?") · $(pmset -g batt | sed -n 2p | tr -s ' ')"

# 1. APK check (the 00:32 validation build must not be installed for timing rows)
ASSETS=$(unzip -l "$APK")
if grep -q VkLayer_khronos_validation <<<"$ASSETS"; then echo "STOP: the APK on disk is the validation build"; exit 1; fi
for id in ${SUITE//,/ }; do
  grep -q "assets/bench-$id\.json\$" <<<"$ASSETS" || { echo "STOP: the APK lacks the config of $id — rebuild (gradlew assembleRelease)"; exit 1; }
done
echo "$(ts) APK OK: normal build, every suite config, $(ls -la "$APK" | awk '{print $6, $7, $8}')"

# 2. The Poco, and only the Poco
# POCO_SERIAL=<ip:port> (2026-11-24): after `adb connect` the serial is the address, not the mDNS name.
# No built-in default (2026-11-28): POCO_SERIAL from the environment, else from git-ignored tools/poco_serial.local.
[ -n "${POCO_SERIAL:-}" ] || { [ -r "$ROOT/tools/poco_serial.local" ] && POCO_SERIAL=$(head -1 "$ROOT/tools/poco_serial.local" | tr -d '[:space:]'); }
[ -n "${POCO_SERIAL:-}" ] || { echo "STOP: set POCO_SERIAL=<ip:port or adb serial> (or put it in tools/poco_serial.local)"; exit 2; }
MATCH=""; for _ in 1 2 3; do   # CC-20261203-2 M3: one dropped read must not end the slot
  MATCH=$("$ADB" devices | awk -F'\t' -v s="$POCO_SERIAL" 'index($1,s) && $2=="device"{print $1}'); [ -n "$MATCH" ] && break
  "$ADB" connect "$POCO_SERIAL" >/dev/null 2>&1 || true; sleep 3; done
[ "$(echo "$MATCH" | grep -c .)" = 1 ] || { echo "STOP: Poco not (uniquely) on adb:"; "$ADB" devices; exit 2; }
export ANDROID_SERIAL="$MATCH"; echo "$(ts) ANDROID_SERIAL=$ANDROID_SERIAL"

# 3. Found state (left as found; nothing below changes a setting)
echo "--- found state"; state
echo "settings: stay_on_while_plugged_in=$("$ADB" shell settings get global stay_on_while_plugged_in | tr -d '\r') screen_off_timeout=$("$ADB" shell settings get system screen_off_timeout | tr -d '\r') brightness=$("$ADB" shell settings get system screen_brightness | tr -d '\r') auto=$("$ADB" shell settings get system screen_brightness_mode | tr -d '\r')"
echo "foreground: $("$ADB" shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -m1 -E "topResumedActivity|mResumedActivity" | sed 's/^ *//')"
BS_PID=$("$ADB" shell pidof ${HELPER_APP:-none} 2>/dev/null | tr -d '\r')
BS_VER=$("$ADB" shell dumpsys package ${HELPER_APP:-none} 2>/dev/null | tr -d '\r' | grep -m1 -oE 'versionName=[^ ]+')
if [ -n "$BS_PID" ]; then "$ADB" shell am force-stop ${HELPER_APP:-none}; sleep 1; BS_PID=$("$ADB" shell pidof ${HELPER_APP:-none} 2>/dev/null | tr -d '\r'); fi
echo "helper app: ${BS_VER:-not installed} · pid after check: ${BS_PID:-none}"
[ -n "$BS_PID" ] && { echo "ABORT: ${HELPER_APP:-none} still running"; exit 1; }
echo "cohort: post-reset 11-11 · build $("$ADB" shell getprop ro.build.version.incremental | tr -d '\r') · android $("$ADB" shell getprop ro.build.version.release | tr -d '\r') · dev_options=$("$ADB" shell settings get global development_settings_enabled | tr -d '\r') · adb_wifi=$("$ADB" shell settings get global adb_wifi_enabled | tr -d '\r') · peak_refresh=$("$ADB" shell settings get system peak_refresh_rate | tr -d '\r') min_refresh=$("$ADB" shell settings get system min_refresh_rate | tr -d '\r') · zen=$("$ADB" shell settings get global zen_mode | tr -d '\r') · display: $("$ADB" shell dumpsys display 2>/dev/null | tr -d '\r' | grep -m1 -oE 'renderFrameRate [0-9.]+|mActiveRenderFrameRate=[0-9.]+|fps=[0-9.]+' )"
echo "installed: $("$ADB" shell dumpsys package $PKG 2>/dev/null | tr -d '\r' | grep -m2 -E 'versionName|lastUpdateTime' | sed 's/^ *//' | tr '\n' ' ') base.apk md5 $("$ADB" shell 'md5sum $(pm path '$PKG' | head -1 | cut -d: -f2)' 2>/dev/null | tr -d '\r' | awk '{print $1}') vs disk $(md5 -q "$APK")"
echo "other pkgs with our name running: $("$ADB" shell pidof $PKG 2>/dev/null | tr -d '\r')"

# 4. Gates: lock/screen → stop at once (adb can't fix them); thermal/battery → wait up to GATE_MAX
# CC M2/B2 (energy runs): settings that only the author can fix stop at once — auto-brightness must be off, DND on, and the
# screen timeout long enough to outlast the touch gate + 60-s idle check (>= 5 min)
if [ "${ENERGY:-0}" = 1 ]; then
  for _ in 1 2 3; do
    AUTO=$("$ADB" shell settings get system screen_brightness_mode 2>/dev/null | tr -d '\r'); ZEN=$("$ADB" shell settings get global zen_mode 2>/dev/null | tr -d '\r')
    SOT=$("$ADB" shell settings get system screen_off_timeout 2>/dev/null | tr -d '\r')
    [ -n "$AUTO" ] && [ -n "$ZEN" ] && [ -n "$SOT" ] && break; sleep 2; done
  [ "$AUTO" = 0 ] || { echo "STOP: auto-brightness is on (screen_brightness_mode=$AUTO): switch it off"; exit 3; }
  [ -n "$ZEN" ] && [ "$ZEN" != 0 ] && [ "$ZEN" != null ] || { echo "STOP: Do Not Disturb is off (zen_mode=$ZEN): switch it on"; exit 3; }
  [[ "$SOT" =~ ^[0-9]+$ ]] && [ "$SOT" -ge 300000 ] || { echo "STOP: screen timeout $SOT ms < 5 min: set Sleep to 10 min"; exit 3; }
  # CC-20261128-2 M3: nothing holds the screen on between launches; the gate wait + 60-s idle check + launch must end
  # before the screen timeout (counted from the last app exit), so the gate wait is capped at timeout - 150 s
  # CC-20261203-3 F4: battery saver stops before anything is spent, not only at launch end
  LP0=""; for _ in 1 2 3; do LP0=$("$ADB" shell settings get global low_power 2>/dev/null | tr -d '\r'); [ -n "$LP0" ] && break; sleep 2; done
  [ "$LP0" = 0 ] || [ "$LP0" = null ] || { echo "STOP: battery saver on or unreadable (low_power=$LP0)"; exit 3; }
  # 2026-12-03: an app left in front draws power through the idle check and may go on in the background, so
  # an energy launch starts from the home screen. Front app logged as found; if it is not HOME, one HOME intent, then gate.
  front() { "$ADB" shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -m1 topResumedActivity | grep -oE '[A-Za-z0-9_.]+/' | head -1 | tr -d /; }
  # CC-20261203-3 F7: screen asleep/locked is reported as such (the gate loop below does), not as "front unreadable"
  if [ "$LOCK" != unlocked ] || [ "$WAKE" != Awake ]; then state; echo "STOP: screen $WAKE / $LOCK — the Poco can't be woken or unlocked over adb"; exit 3; fi
  HOMECOMP=""; HOMEPKG=""; for _ in 1 2 3; do
    HOMECOMP=$("$ADB" shell "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME" 2>/dev/null | tr -d '\r' | awk 'NF{l=$0} END{print l}')
    [[ "$HOMECOMP" =~ ^[A-Za-z0-9_.]+/[A-Za-z0-9_.$]+$ ]] && break; HOMECOMP=""; sleep 2; done
  # CC-20261203-3 F1: a chooser/resolver is never HOME (it would sit over the old app)
  case "$HOMECOMP" in ""|android/*|com.android.intentresolver/*|*ResolverActivity*|*FallbackHome*) echo "STOP: HOME app unreadable or not set ('$HOMECOMP')"; exit 3 ;; esac
  HOMEPKG="${HOMECOMP%%/*}"
  FRONT=$(front || true); echo "front as found: ${FRONT:-unreadable} (home: $HOMEPKG)"
  SENT_HOME=0
  for _ in 1 2 3; do
    [ "$FRONT" = "$HOMEPKG" ] && break
    "$ADB" shell am start -a android.intent.action.MAIN -c android.intent.category.HOME >/dev/null 2>&1 || true; SENT_HOME=1; sleep 2
    FRONT=$(front || true); done
  [ "$FRONT" = "$HOMEPKG" ] || { echo "STOP: front app is ${FRONT:-unreadable}, not the home screen ($HOMEPKG)"; exit 3; }
  [ "$SENT_HOME" = 1 ] && sleep 10   # CC-20261203-3 F5: let the displaced app finish onStop and freeze before the idle check
  echo "front: home screen"
  CAP=$(( SOT / 1000 - 150 )); [ "$GATE_MAX" -gt "$CAP" ] && { echo "gate wait capped at $CAP s by the screen timeout"; GATE_MAX=$CAP; }
fi
T0=$(date +%s)
while :; do
  state >/dev/null
  if [ "$LOCK" != unlocked ] || [ "$WAKE" != Awake ]; then
    "$ADB" shell input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true   # a no-op on the Poco; harmless
    state; echo "STOP: screen $WAKE / $LOCK — the Poco can't be woken or unlocked over adb"; exit 3; fi
  # CC M2: an unplugged battery below BATT_MIN cannot recover by waiting: stop at once
  if [ -n "$LEVEL" ] && [ "$PLUGGED" = 0 ] && [ "$LEVEL" -lt "$BATT_MIN" ]; then state; echo "STOP: battery ${LEVEL:-?} % < $BATT_MIN % on battery"; exit 3; fi
  if [ "${THERMAL:-9}" = 0 ] && [ "${LEVEL:-0}" -ge "$BATT_MIN" ] && [ "$TOUCH_S" -ge "$IDLE_TOUCH" ] && { [ "$PLUGGED_REQ" = 0 ] || [ "$PLUGGED" = 1 ]; } \
     && { [ "${ENERGY:-0}" != 1 ] || [ "$PLUGGED" = 0 ]; }; then state; echo "$(ts) gates passed"; break; fi
  state; echo "waiting (thermal $THERMAL, battery $LEVEL vs $BATT_MIN, plugged $PLUGGED (required $PLUGGED_REQ), last touch ${TOUCH_S}s vs $IDLE_TOUCH) … $(( $(date +%s) - T0 )) s of $GATE_MAX"
  [ $(( $(date +%s) - T0 )) -lt "$GATE_MAX" ] || { echo "STOP: gate timeout"; exit 3; }
  LEFT=$(( GATE_MAX - ($(date +%s) - T0) )); [ "$LEFT" -gt 30 ] && LEFT=30; [ "$LEFT" -lt 1 ] && LEFT=1; sleep "$LEFT"   # CC-20261203-2 B2
done
# CC-20261203-3 F2: the gate wait can be minutes; the home screen must still be in front when it ends
if [ "${ENERGY:-0}" = 1 ]; then FRONT=$(front || true); [ "$FRONT" = "$HOMEPKG" ] || { echo "STOP: front changed to ${FRONT:-unreadable} during the gate wait"; exit 3; }; fi
[ "$DRY" = 1 ] && { echo "DRY=1: stopping before install/run"; exit 0; }

# CC-20261203-2 M4: no stale trace or app may run into a launch
"$ADB" shell "pkill -f '[n]eonswarm_gpufreq'" >/dev/null 2>&1 || true
# 5. Install the prebuilt APK + run the 9 jobs under the clock trace (android_run.sh: NO_BUILD=1 installs, PRIMER=1 as the SERIAL sweep)
stop_app || { echo "STOP: our app is still running"; exit 4; }
echo "$(ts) RUN start"
# NO_INSTALL=1 (2026-11-24): adb install is blocked on the post-reset POCO; the APK goes in through the Files app.
# PIN_BRIGHTNESS=<float> (energy runs): re-set brightness every 3 s if the slider moves; logged to $LOG.
WATCH_PID=""
# CC M1: any exit or signal kills the brightness watcher and stops the app
trap '[ -n "$WATCH_PID" ] && kill "$WATCH_PID" 2>/dev/null; stop_app >/dev/null 2>&1 || true' EXIT; trap 'exit 130' INT TERM
ls "$ROOT/results/android/NeonSwarmResults" 2>/dev/null > "${TMPDIR:-/tmp}/poco_s53c_before.$$" || true
if [ -n "${PIN_BRIGHTNESS:-}" ]; then
  PIN_SLIDER=""; for _ in 1 2 3; do "$ADB" shell cmd display set-brightness "$PIN_BRIGHTNESS" >/dev/null 2>&1; sleep 1
    PIN_SLIDER=$("$ADB" shell settings get system screen_brightness 2>/dev/null | tr -d '\r'); [[ "$PIN_SLIDER" =~ ^[0-9]+$ ]] && { [ "$PIN_BRIGHTNESS" != 0.227 ] || { [ "$PIN_SLIDER" -ge 58 ] && [ "$PIN_SLIDER" -le 60 ]; }; } && break
    PIN_SLIDER=""; sleep 2; done
  [ -n "$PIN_SLIDER" ] || { echo "STOP: brightness pin not confirmed (CC-20261203-2 M2)"; exit 3; }
  echo "$(ts) brightness pinned at $PIN_BRIGHTNESS (slider $PIN_SLIDER, auto=$("$ADB" shell settings get system screen_brightness_mode | tr -d '\r'))"
  ( while :; do v=$("$ADB" shell settings get system screen_brightness 2>/dev/null | tr -d '\r')
      [ -n "$v" ] && [ "$v" != "$PIN_SLIDER" ] && { echo "$(ts) brightness drifted to $v: re-set"; "$ADB" shell cmd display set-brightness "$PIN_BRIGHTNESS" >/dev/null 2>&1; }
      sleep 3; done ) & WATCH_PID=$!
fi
if [ "${NO_INSTALL:-0}" = 1 ]; then INST="NO_INSTALL=1"; else INST="NO_BUILD=1"; fi
# CC-20261128-2 M3: a screen that slept/locked before am start (android_run exit 3) is a gate stop (RC 3), not a failed run
if env $INST PRIMER=1 REPEATS="${REPEATS:-1}" "$ROOT/tools/android_gpufreq_trace.sh" "$SUITE"; then echo "$(ts) RUN ok"; RC=0
else TR=$?; if [ "$TR" = 3 ]; then echo "$(ts) RUN STOPPED at the screen check"; RC=3; else echo "$(ts) RUN FAILED (rc $TR)"; RC=4; fi; fi
[ -n "$WATCH_PID" ] && kill "$WATCH_PID" 2>/dev/null
stop_app || true
echo "--- end state"; state

# 6. Readout
# CC M3: only runs that appeared during THIS launch (none after a failure that pulled nothing)
for NEW in $(ls "$ROOT/results/android/NeonSwarmResults" | grep -E '^20' | grep -vxF -f "${TMPDIR:-/tmp}/poco_s53c_before.$$"); do
echo "run: $NEW"
[ -f "$ROOT/results/android/NeonSwarmResults/$NEW/gpufreq.txt" ] && { echo "--- gpufreq.txt"; cat "$ROOT/results/android/NeonSwarmResults/$NEW/gpufreq.txt"; }
python3 "$ROOT/tools/summarize.py" "$ROOT/results/android/NeonSwarmResults/$NEW" 2>&1 | head -40
done
LP_END=""; for _ in 1 2 3; do LP_END=$("$ADB" shell settings get global low_power 2>/dev/null | tr -d '\r'); [ -n "$LP_END" ] && break; sleep 2; done
echo "end: low_power=$LP_END last_touch=${TOUCH_S}s"
if [ "${ENERGY:-0}" = 1 ] && { { [ "$LP_END" != 0 ] && [ "$LP_END" != null ]; } || [ "${PLUGGED:-0}" != 0 ] || [ -z "${LEVEL:-}" ]; }; then   # CC-20261128-2 m2, CC-20261203-3 F9: battery saver came on during an energy launch
  for NEW in $(ls "$ROOT/results/android/NeonSwarmResults" | grep -E '^20' | grep -vxF -f "${TMPDIR:-/tmp}/poco_s53c_before.$$"); do
    python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["rejected"]=d.get("rejected") or "battery saver on or unreadable, or plugged in, at launch end"; json.dump(d,open(p,"w"),indent=2,sort_keys=True)' "$ROOT/results/android/NeonSwarmResults/$NEW/run.json" && echo "$NEW marked rejected: battery saver on/unreadable or plugged at launch end"
  done; RC=3
fi
rm -f "${TMPDIR:-/tmp}/poco_s53c_before.$$"
echo "=== done $(ts) rc=$RC"
exit $RC
