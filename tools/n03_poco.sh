#!/bin/bash
# RE-20261201-1 N03 on the POCO X6 Pro: cold-to-warm clock trace (docs/re/RE-20261201-1/PROTOCOL_RE_RUNS_20261201.md,
# part B). One launch per tools/poco_s53c.sh call (its gates: screen, lock, thermal 0, no touch 120 s, battery,
# energy settings). Start under ONE caffeinate for the whole slot, in full wake:
#   HARD_END=<epoch s> POCO_SERIAL=<ip:port> caffeinate -is tools/n03_poco.sh
# Env: HARD_END (required) · POCO_SERIAL (required) · PHASES (default "A B") · DRY=1 (gates of the first launch only).
# Exit: 0 ok · 2 setup stop · 3 gate stop (needs the author) · 4 launch failed.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="n03-$(date -u +%Y%m%d)"; mkdir -p "$ROOT/results/android"; LOG="$ROOT/results/android/poco_${TAG}-driver.log"
exec > >(tee -a "$LOG") 2>&1
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
PKG=com.neonswarm.research
APK="$ROOT/android/app/build/outputs/apk/release/app-release.apk"
APK_MD5=228b984cdcc2297c4479de934c9f2b5c
SUITE2=S2P2-E4-k192,S2P2-E4-k192-r30p60-fgnet-async2
SUITE2R=S2P2-E4-k192-r30p60-fgnet-async2,S2P2-E4-k192
PHASES="${PHASES:-A B}"
RES="$ROOT/results/android/NeonSwarmResults"
ts() { date -u +%H:%M:%SZ; }
[[ "${HARD_END:-}" =~ ^[0-9]{10}$ ]] || { echo "STOP: HARD_END=<epoch seconds> is required"; exit 2; }
echo "=== n03_poco $(date -u +%Y-%m-%dT%H:%M:%SZ) phases: $PHASES · hard end $(date -r "$HARD_END" '+%Y-%m-%d %H:%M WIB') ($HARD_END)"

anc=$$; cafe=0; while [ "$anc" -gt 1 ]; do c=$(ps -o command= -p "$anc" 2>/dev/null); [[ "$c" == *caffeinate* ]] && cafe=1; anc=$(ps -o ppid= -p "$anc" 2>/dev/null | tr -d ' '); [ -n "$anc" ] || break; done
[ "$cafe" = 1 ] || { echo "STOP: not running under caffeinate (start with: caffeinate -is $0)"; exit 2; }
pmset -g systemstate | grep -q Graphics || { echo "STOP: the Mac is not in full wake"; exit 2; }
echo "Mac: full wake, under caffeinate, nice $(ps -o nice= -p $$ | tr -d ' '), Wi-Fi $(ipconfig getifaddr en0 2>/dev/null | cut -d. -f1-3).x"

[ "$(md5 -q "$APK")" = "$APK_MD5" ] || { echo "STOP: APK on disk is not afc7521 ($APK_MD5)"; exit 2; }
export ANDROID_SERIAL="${POCO_SERIAL:-}"
[ -n "$ANDROID_SERIAL" ] || { echo "STOP: POCO_SERIAL is required (adb connect <ip:port> first)"; exit 2; }
for _ in 1 2 3; do
  PHONE_MD5=$("$ADB" shell 'p=$(pm path '$PKG' | head -1 | cut -d: -f2); [ -n "$p" ] && md5sum "$p" || echo NOT_INSTALLED' 2>/dev/null | tr -d '\r' | awk '{print $1}')
  [ -n "$PHONE_MD5" ] && break; sleep 3; done
[ -n "$PHONE_MD5" ] || { echo "STOP: could not read the installed APK over adb"; exit 2; }
trap '"$ADB" shell am force-stop '$PKG' >/dev/null 2>&1; sleep 2; [ -z "$("$ADB" shell pidof '$PKG' 2>/dev/null | tr -d "\r")" ] && echo "$(ts) driver exit: $PKG stopped (pidof empty)" || echo "$(ts) driver exit: WARNING $PKG pid still present or adb lost"' EXIT
trap 'exit 130' INT TERM
# CC-20261201-2 M5: install afc7521 before the slot (adb install -r <APK>), never inside the warm-up timeline
[ "$PHONE_MD5" = "$APK_MD5" ] || { echo "STOP: installed APK md5 '${PHONE_MD5:-none}' != afc7521: install it first (adb install -r $APK)"; exit 2; }
INSTALL_ENV="NO_INSTALL=1"; echo "$(ts) installed APK = afc7521: no install"

# Battery temperature in °C (dumpsys battery, tenths); empty if unreadable after 3 tries
batt_temp() { local b=""; for _ in 1 2 3; do b=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r' | LC_ALL=C awk '/^ *temperature:/{printf "%.1f", $2/10; exit}'); [ -n "$b" ] && break; sleep 2; done; echo "$b"; }
le() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= float(sys.argv[2]) else 1)' "$1" "$2"; }

# Share of time at 740 MHz per job of a run (gpufreq.txt "top 740:NN%"); prints the max over the run's measured jobs
share740() {  # $1 run dir
  python3 - "$1/gpufreq.txt" <<'PY'
import re, sys
best, seen = 0.0, False
try:
    for line in open(sys.argv[1]):
        if "PRIMER" in line or " cover " not in line: continue
        seen = True
        m = re.search(r"\b740:(\d+(?:\.\d+)?)%", line); best = max(best, float(m.group(1)) if m else 0.0)
    print(f"{int(best)}" if seen else "NA")   # CC-20261201-5 E03(2): 4.6 % must stay < 5
except FileNotFoundError: print("NA")
PY
}

# Ask the author for a fresh wake: awake, unlocked AND touched within the last 45 s (CC-20261201-2 B2);
# adb reconnected each poll (CC-20261201-4 D03). Exit 3 after 10 min.
wake_user() {  # $1 phase label
  local ok=0 K W A
  echo "$(ts) >>> USER ($1): wake and unlock the POCO now (tap it even if it is on), then don't touch it for 2 min"
  for _ in $(seq 1 40); do
    "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
    K=$("$ADB" shell dumpsys window 2>/dev/null | tr -d '\r' | grep -m1 -oE "(is|m)KeyguardShowing=(true|false)" | cut -d= -f2)
    W=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "mWakefulness=[A-Za-z]+" | cut -d= -f2)
    A=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "lastUserActivityTime=[0-9]+ \([0-9]+ ms ago" | grep -oE "\([0-9]+" | tr -d '(')
    [ "$K" = false ] && [ "$W" = Awake ] && [ -n "$A" ] && [ "$A" -lt 45000 ] && { ok=1; break; }; sleep 15; done
  [ "$ok" = 1 ] || { echo "$(ts) STOP: the POCO was not woken within 10 min"; exit 3; }
  echo "$(ts) woken and touched ${A} ms ago"
}

LAST=""
FLAG=""   # reFlag stamped into run.json (warm start, capped cooling)
launch() {  # $1 label, $2 est. minutes, $3 suite, $4 IDLE_TOUCH (s)
  local label="$1" est="$2" suite="$3" idle="${4:-120}" now gate rc bmin lp before
  now=$(date +%s); gate=$(( HARD_END - now - est * 60 )); [ "$gate" -gt 900 ] && gate=900
  # CC-20261201-2 M3: the screen timeout counts from the last touch/app exit, not from poco_s53c's start
  local sot tch ncl wk pw_ scr rem win; sot=""; tch=""; ncl=""; wk=""
  for _ in 1 2 3; do   # CC-20261201-4 D01(2): retry, fail closed; one dumpsys power read per try (CC-20261201-5 E01)
    sot=$("$ADB" shell settings get system screen_off_timeout 2>/dev/null | tr -d '\r')
    pw_=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r')
    tch=$(grep -m1 -oE "lastUserActivityTime=[0-9]+ \([0-9]+ ms ago" <<<"$pw_" | grep -oE "\([0-9]+" | tr -d '(')
    ncl=$(grep -m1 -oE "lastUserActivityTimeNoChangeLights=[0-9]+ \([0-9]+ ms ago" <<<"$pw_" | grep -oE "\([0-9]+" | tr -d '(')
    wk=$(grep -m1 -oE "mWakefulness=[A-Za-z]+" <<<"$pw_" | cut -d= -f2)
    [[ "$sot" =~ ^[0-9]+$ ]] && [[ "$tch" =~ ^[0-9]+$ ]] && [ -n "$wk" ] && break; sleep 2; done
  [[ "$sot" =~ ^[0-9]+$ ]] && [ "$sot" -ge 600000 ] || { echo "$(ts) STOP $label: screen timeout '$sot' ms < 10 min (protocol) or unreadable"; return 3; }
  [[ "$tch" =~ ^[0-9]+$ ]] || { echo "$(ts) STOP $label: last touch time unreadable"; return 3; }
  [ "$wk" = Awake ] || { echo "$(ts) STOP $label: screen not awake ($wk): needs a fresh wake"; return 3; }
  # the screen timeout runs from the most recent user activity: a touch (tch) or an app exit releasing
  # FLAG_KEEP_SCREEN_ON (lastUserActivityTimeNoChangeLights, ncl); the no-touch gate uses touches only (tch)
  scr=$tch; [[ "$ncl" =~ ^[0-9]+$ ]] && [ "$ncl" -lt "$scr" ] && scr=$ncl
  # CC-20261201-4 D01(3): poco_s53c waits only the REMAINING no-touch time; the screen sleeps sot - tch from now
  rem=$(( idle - tch / 1000 )); [ "$rem" -lt 0 ] && rem=0
  if [ "$gate" -lt $(( rem + 60 )) ]; then echo "$(ts) SKIP $label: only ${gate}s before the hard end (needs ${rem}s idle + 60)"; return 10; fi
  win=$(( sot / 1000 - scr / 1000 - 90 )); [ "$win" -lt "$gate" ] && gate=$win
  if [ "$gate" -lt $(( rem + 30 )) ]; then echo "$(ts) STOP $label: the screen would time out before the launch (last activity $(( scr / 1000 ))s ago): needs a fresh wake"; return 3; fi
  lp=""; for _ in 1 2 3; do lp=$("$ADB" shell settings get global low_power 2>/dev/null | tr -d '\r'); [ -n "$lp" ] && break; sleep 2; done
  [ "$lp" = 0 ] || [ "$lp" = null ] || { echo "$(ts) STOP $label: battery saver on or unreadable (low_power='$lp')"; return 3; }
  if [ "$label" = A0 ]; then bmin=95; else bmin=40; fi   # CC M1: 95 % only for the first warm-up launch
  before=$(ls "$RES" 2>/dev/null | sort)
  echo "$(ts) --- $label: $suite (est. $est min, battery $(batt_temp) °C)"
  env $INSTALL_ENV TAG="$TAG" POCO_SERIAL="$ANDROID_SERIAL" IDLE_TOUCH=$idle ENERGY=1 FORCE=1 PLUGGED_REQ=0 PIN_BRIGHTNESS=0.227 \
      BATT_MIN=$bmin SUITE="$suite" GATE_MAX=$gate HARD_END="$HARD_END" DRY="${DRY:-0}" "$ROOT/tools/poco_s53c.sh"
  rc=$?
  echo "$(ts) --- $label rc=$rc"
  LAST=$(comm -13 <(echo "$before") <(ls "$RES" | sort) | grep -E '^20' | tail -1)
  if [ -n "$LAST" ]; then
    # CC M4(2)/m2: a failed launch is marked rejected; flags (warm start, capped cooling) go into run.json
    python3 -c 'import json,sys; p,ph,rc,fl=sys.argv[1:5]; d=json.load(open(p)); d["rePhase"]=ph; d["reFlag"]=fl or None
if rc not in ("0",): d["rejected"]=d.get("rejected") or f"n03 launch rc {rc}"
json.dump(d,open(p,"w"),indent=2,sort_keys=True)' "$RES/$LAST/run.json" "$label" "$rc" "$FLAG" 2>/dev/null
    echo "$(ts) $label run $LAST (rc $rc): max share at 740 MHz over its jobs = $(share740 "$RES/$LAST") %"
    [ "$rc" = 0 ] || LAST=""
  fi
  return $rc
}
ok_rc() { case "$1" in 0|10) return 0 ;; 4) echo "$(ts) launch failed (rc 4): logged; going on"; return 0 ;; *) return 1 ;; esac; }

for ph in $PHASES; do
  case "$ph" in
    A) # CC-20261201-4 D01(1): on battery and 10-min screen timeout are checked BEFORE the start-gate wait
       bt=""; so=""; for _ in 1 2 3; do   # CC-20261201-5 E03(1): retry, fail closed
         bt=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r'); so=$("$ADB" shell settings get system screen_off_timeout 2>/dev/null | tr -d '\r')
         grep -q "AC powered:" <<<"$bt" && [ -n "$so" ] && break; sleep 2; done
       grep -q "AC powered:" <<<"$bt" || { echo "STOP: dumpsys battery unreadable"; exit 3; }
       grep -qE "(AC|USB|Wireless|Dock) powered: true" <<<"$bt" && { echo "STOP: the POCO is on a charger (N03 runs on battery, as 11-25/11-29): unplug it"; exit 3; }
       [[ "$so" =~ ^[0-9]+$ ]] && [ "$so" -ge 600000 ] || { echo "STOP: screen timeout '$so' ms < 10 min"; exit 3; }
       # start gate: battery <= 32.0 °C, wait up to 6 min (the screen may sleep; the author wakes it after), then start flagged
       t0=$(date +%s); while :; do "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
         T=$(batt_temp); [ -n "$T" ] || { echo "STOP: battery temperature unreadable"; exit 3; }
         if le "$T" 32.0; then echo "$(ts) start gate: battery $T °C <= 32.0"; break; fi
         [ "${DRY:-0}" = 1 ] && { echo "DRY=1: battery $T °C, no start-gate wait"; break; }
         if [ $(( $(date +%s) - t0 )) -ge 360 ]; then echo "$(ts) WARM START: battery $T °C > 32.0 after 6 min (flagged)"; FLAG="warm start $T C"; break; fi
         echo "$(ts) battery $T °C > 32.0: waiting"; sleep 30; done
       [ "${DRY:-0}" = 1 ] || wake_user "Phase A"
       COLD=0; A_OK=0
       for i in 0 1 2 3 4 5; do
         if [ $((i % 2)) = 0 ]; then S=$SUITE2; else S=$SUITE2R; fi
         # CC B1: keep ~25 min for Phase B (cooling + one launch) unless only Phase A was asked for
         if [ "$i" -ge 2 ] && [[ "$PHASES" == *B* ]] && [ $(( HARD_END - $(date +%s) )) -lt 1500 ]; then
           echo "$(ts) Phase A ends at A$i: keeping the rest of the slot for Phase B"; break; fi
         if [ "$i" = 0 ]; then IT=120; else IT=5; fi   # CC M2: back-to-back warm-up, no 120-s gap after A0
         launch "A$i" 7 "$S" $IT; rc=$?; [ "$rc" = 0 ] && { FLAG=""; A_OK=$((A_OK + 1)); }; ok_rc $rc || exit $rc
         [ "${DRY:-0}" = 1 ] && { echo "DRY=1: stop after the first gate check"; exit 0; }
         [ "$rc" = 10 ] && break
         s=$( [ -n "$LAST" ] && share740 "$RES/$LAST" || echo NA )
         if [ "$s" = NA ]; then :            # failed or unreadable launch: the count stays (CC M4)
         elif [ "$s" -lt 5 ]; then COLD=$((COLD + 1)); else COLD=0; fi
         [ "$COLD" -ge 2 ] && { echo "$(ts) clock has fallen: two launches in a row with < 5 % at 740 MHz; Phase A ends"; break; }
       done ;;
    B) FLAG=""   # CC-20261201-7 F01
       [[ "$PHASES" == *A* ]] && [ "${A_OK:-0}" = 0 ] && { echo "$(ts) STOP: no Phase A launch succeeded, Phase B would start unwarmed"; exit 4; }
       [ $(( HARD_END - $(date +%s) )) -lt 900 ] && { echo "$(ts) SKIP Phase B: < 15 min left"; exit 0; }
       t0=$(date +%s); echo "$(ts) Phase B: cooling until the battery reads <= 33.0 °C (max 30 min; the screen may sleep)"
       while :; do
         "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true   # CC m1: Wi-Fi adb may drop while the screen sleeps
         T=$(batt_temp)
         [ -n "$T" ] && le "$T" 33.0 && { echo "$(ts) battery $T °C <= 33.0"; break; }
         [ $(( $(date +%s) - t0 )) -ge 1800 ] && { echo "$(ts) 30 min passed, battery ${T:-?} °C (flagged)"; FLAG="cooling capped 30 min, $T C"; break; }
         [ $(( HARD_END - $(date +%s) )) -le 780 ] && { echo "$(ts) cooling capped by the hard end, battery ${T:-?} °C (flagged)"; FLAG="cooling capped by hard end, $T C"; break; }
         echo "$(ts) battery ${T:-unreadable} °C"; sleep 60; done
       wake_user "Phase B"
       launch B0 7 "$SUITE2" 120; rc=$?; ok_rc $rc || exit $rc
       [ "$rc" = 0 ] || { echo "$(ts) B0 failed (rc $rc)"; exit "$rc"; } ;;   # CC-20261201-4 D05(3)
    *) echo "unknown phase $ph"; exit 2 ;;
  esac
done
echo "$(ts) slot end: restore brightness/auto-brightness, DND, Stay awake as found (the author); tell Main 'done x6p'"
