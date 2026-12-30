#!/bin/bash
# POCO block 2026-12-03 (docs/ks/PROTOCOL_POCO_20261203.md): one phone state for the paper. One launch per
# tools/poco_s53c.sh call (its gates: APK, single adb device, screen awake + unlocked, thermal 0, battery, no touch
# 120 s, energy settings). Modelled on tools/n03_poco.sh (CC-20261201-2/-4/-5/-7). Start under ONE caffeinate, full wake:
#   HARD_END=<epoch s> POCO_SERIAL=<adb devices name> caffeinate -is tools/onestate_poco.sh
# Env: HARD_END (required) · POCO_SERIAL (required) · ITEMS (default: slot 1 below; "NAME:ROT" list, e.g. to resume or
#      for replacements; slot 2 = "SA:0 SLA:0 SLA2:0") · BATT_FIRST=95 (first launch's battery gate; 40 to resume) ·
#      STARTGATE=1 (0 = no start-temperature wait, to resume) · STARTGATE_C=32.0 (start-gate battery °C) · STARTGATE_MAX=900 (s) · WAKE=1 (0 = no tap request) · DRY=1 (gates of the first item only).
# Exit: 0 all items done or skipped (time) · 2 setup stop · 3 gate stop (needs the author).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="onestate-$(date -u +%Y%m%d)"; mkdir -p "$ROOT/results/android"; LOG="$ROOT/results/android/poco_${TAG}-driver.log"
exec > >(tee -a "$LOG") 2>&1
# nothing from the calling shell may change a launch
unset FG_ABLATION FG_PREFERENCE FG_BURST FG_DEVICE APP_ARGS ROT0 REPEATS PRIMER VK_VALIDATION FRAMETIMELINE MAX_RUN_S IDLE_MAX IDLE_SECONDS SUITE
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
PKG=com.neonswarm.research
APK="$ROOT/android/app/build/outputs/apk/release/app-release.apk"
APK_MD5=228b984cdcc2297c4479de934c9f2b5c
RES="$ROOT/results/android/NeonSwarmResults"
CTL=S2P2-r30p60
SLOT1="PAIR:0 PAIR:3 PAIR:6 W2:0 W3:0 W1:0 W4:0 W5:0 W2:1 W3:1 W1:1 W4:1 W5:1 W2:2 W3:2 W1:0 W4:0 W5:0 PRES:0 PRES:1 PRES:2 SWEEP:0 SWEEP:1 SWEEP:2 PAIRFT:1"
ITEMS="${ITEMS:-$SLOT1}"
ts() { date -u +%H:%M:%SZ; }
[[ "${HARD_END:-}" =~ ^[0-9]{10}$ ]] || { echo "STOP: HARD_END=<epoch seconds> is required"; exit 2; }
echo "=== onestate_poco $(date -u +%Y-%m-%dT%H:%M:%SZ) items: $ITEMS · hard end $(date -r "$HARD_END" '+%Y-%m-%d %H:%M WIB') ($HARD_END)"

# Item table: sets SUITE_, EST (min), ENV_ (array of env assignments)
item() {
  local n="$1"; ENV_=(); MAXS=3600
  case "$n" in
    PAIR|PAIRFT) SUITE_=S2P2,S2P2-E3,S2P2-r30p60-fgnet,S2P2-r30p60-fgnet-async,S2P2-r30p60-fgnet-async2,S2P2-E3-r30p60-fgnet,S2P2-E3-r30p60-fgnet-async,S2P2-E3-r30p60-fgnet-async2
                 EST=13; if [ "$n" = PAIRFT ]; then ENV_=(FRAMETIMELINE=1); EST=15; fi ;;
    W1) SUITE_=$CTL,S2P2-r30p60-fg; EST=6; ENV_=(FG_ABLATION=copies) ;;
    W2) SUITE_=$CTL,S2P2-r30p60-fg,S2P2-r30p60-fg-async,S2P2-r30p60-fgnet; EST=8; ENV_=(FG_PREFERENCE=sustained FG_BURST=true) ;;
    W3) SUITE_=$CTL,S2P2-r30p60-fg,S2P2-r30p60-fg-async; EST=8; ENV_=(FG_PREFERENCE=lowpower FG_BURST=true) ;;
    W4) SUITE_=$CTL,S2P2-r30p60-fg; EST=6; ENV_=(FG_PREFERENCE=fast FG_BURST=true) ;;
    W5) SUITE_=$CTL,S2P2-r30p60-fg; EST=6; ENV_=(FG_PREFERENCE=sustained FG_BURST=false) ;;
    PRES) SUITE_=S0P0,S1P1,S2P2,S3P3,S2P4; EST=10 ;;
    SWEEP) SUITE_=S2P2-E4-k192-r30p60-fgnet,S2P2-E4-k512,S2P2-E4-k512-r30p60-fgnet,S2P2-E4-k512-r30p60-fgnet-async,S2P2-E4-k512-r30p60-fgnet-async2; EST=12 ;;
    SA) SUITE_=S2P2-E4-sched256-r30p60-fgnet-async; EST=35; MAXS=4200; ENV_=(FG_PREFERENCE=sustained FG_BURST=true) ;;
    SLA) SUITE_=S2P2-E4-sched256-r30p60-fgnet-async; EST=55; MAXS=4200; ENV_=(FG_PREFERENCE=lowpower FG_BURST=true) ;;
    SLA2) SUITE_=S2P2-E4-sched256-r30p60-fgnet-async2; EST=42; MAXS=4200; ENV_=(FG_PREFERENCE=lowpower FG_BURST=true) ;;
    # 2026-12-05 DA-20261205-1 RQ4 runs (the author's go 12-05): display check at 740 MHz and two cool-start sessions
    FTK) SUITE_=S2P2-E4-k192,S2P2-E4-k192-r30p60-fgnet-async2; EST=7; ENV_=(FRAMETIMELINE=1 FG_PREFERENCE=sustained FG_BURST=true) ;;
    FTW) SUITE_=$CTL,S2P2-r30p60-fg,S2P2-r30p60-fg-async; EST=9; ENV_=(FRAMETIMELINE=1 FG_PREFERENCE=lowpower FG_BURST=true) ;;
    S60) SUITE_=S2P2-E4-sched256; EST=32; MAXS=4200 ;;
    SA2) SUITE_=S2P2-E4-sched256-r30p60-fgnet-async2; EST=35; MAXS=4200; ENV_=(FG_PREFERENCE=sustained FG_BURST=true) ;;
    *) return 1 ;;
  esac
}
for it in $ITEMS; do
  [[ "$it" =~ ^[A-Z0-9]+:[0-7]$ ]] && item "${it%%:*}" || { echo "STOP: bad item '$it'"; exit 2; }; done

anc=$$; cafe=0; while [ "$anc" -gt 1 ]; do c=$(ps -o command= -p "$anc" 2>/dev/null); [[ "$c" == *caffeinate* ]] && cafe=1; anc=$(ps -o ppid= -p "$anc" 2>/dev/null | tr -d ' '); [ -n "$anc" ] || break; done
[ "$cafe" = 1 ] || { echo "STOP: not running under caffeinate (start with: caffeinate -is $0)"; exit 2; }
pmset -g systemstate | grep -q Graphics || { echo "STOP: the Mac is not in full wake"; exit 2; }
pmset -g batt | grep -q "AC Power" || { echo "STOP: the Mac is not on AC power"; exit 2; }
echo "Mac: full wake, under caffeinate, nice $(ps -o nice= -p $$ | tr -d ' '), $(pmset -g | grep -oE 'powermode +[0-9]+' | tr -s ' '), AC, Wi-Fi $(ipconfig getifaddr en0 2>/dev/null | cut -d. -f1-3).x"

[ "$(md5 -q "$APK")" = "$APK_MD5" ] || { echo "STOP: APK on disk is not afc7521 ($APK_MD5)"; exit 2; }
export ANDROID_SERIAL="${POCO_SERIAL:-}"
[ -n "$ANDROID_SERIAL" ] || { echo "STOP: POCO_SERIAL is required (adb connect <ip:port> first)"; exit 2; }
for _ in 1 2 3; do
  PHONE_MD5=$("$ADB" shell 'p=$(pm path '$PKG' | head -1 | cut -d: -f2); [ -n "$p" ] && md5sum "$p" || echo NOT_INSTALLED' 2>/dev/null | tr -d '\r' | awk '{print $1}')
  [ -n "$PHONE_MD5" ] && break; sleep 3; done
[ -n "$PHONE_MD5" ] || { echo "STOP: could not read the installed APK over adb"; exit 2; }
trap '"$ADB" shell am force-stop '$PKG' >/dev/null 2>&1; "$ADB" shell "pkill -f [n]eonswarm_gpufreq" >/dev/null 2>&1; sleep 2; [ -z "$("$ADB" shell pidof '$PKG' 2>/dev/null | tr -d "\r")" ] && echo "$(ts) driver exit: $PKG stopped (pidof empty)" || echo "$(ts) driver exit: WARNING $PKG pid still present or adb lost"' EXIT
trap 'exit 130' INT TERM
[ "$PHONE_MD5" = "$APK_MD5" ] || { echo "STOP: installed APK md5 '${PHONE_MD5:-none}' != afc7521: install it first (adb install -r $APK)"; exit 2; }
INSTALL_ENV="NO_INSTALL=1"; echo "$(ts) installed APK = afc7521: no install"

# Battery temperature in °C (dumpsys battery, tenths); empty if unreadable after 3 tries
batt_temp() { local b=""; for _ in 1 2 3; do b=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r' | LC_ALL=C awk '/^ *temperature:/{printf "%.1f", $2/10; exit}'); [ -n "$b" ] && break; sleep 2; done; echo "$b"; }
le() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= float(sys.argv[2]) else 1)' "$1" "$2"; }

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
launch() {  # $1 item name, $2 rotation
  local label="$1:$2" rot="$2" est suite idle=120 now gate rc bmin lp before envs
  item "$1" || { echo "$(ts) STOP: unknown item $1"; return 2; }; est=$EST; suite=$SUITE_; envs=("ROT0=$rot" "MAX_RUN_S=$MAXS" ${ENV_[@]+"${ENV_[@]}"})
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
  # CC-20261203-2 B2: 180 s = gate overshoot + adb calls + 60-s idle drain; the cap below must stay live
  win=$(( sot / 1000 - scr / 1000 - 180 ))
  [ "$win" -lt "$gate" ] && gate=$win
  if [ "$gate" -lt $(( rem + 30 )) ]; then echo "$(ts) STOP $label: the screen would time out before the launch (last activity $(( scr / 1000 ))s ago): needs a fresh wake"; return 3; fi
  lp=""; for _ in 1 2 3; do lp=$("$ADB" shell settings get global low_power 2>/dev/null | tr -d '\r'); [ -n "$lp" ] && break; sleep 2; done
  [ "$lp" = 0 ] || [ "$lp" = null ] || { echo "$(ts) STOP $label: battery saver on or unreadable (low_power='$lp')"; return 3; }
  bmin=$BMIN
  before=$(ls "$RES" 2>/dev/null | sort)
  echo "$(ts) --- $label: $suite ${envs[*]} (est. $est min, battery $(batt_temp) °C)"
  env "${envs[@]}" $INSTALL_ENV TAG="$TAG" POCO_SERIAL="$ANDROID_SERIAL" IDLE_TOUCH=$idle ENERGY=1 FORCE=1 PLUGGED_REQ=0 PIN_BRIGHTNESS=0.227 \
      BATT_MIN=$bmin SUITE="$suite" GATE_MAX=$gate HARD_END="$HARD_END" DRY="${DRY:-0}" "$ROOT/tools/poco_s53c.sh"
  rc=$?
  echo "$(ts) --- $label rc=$rc"
  LAST=$(comm -13 <(echo "$before") <(ls "$RES" | sort) | grep -E '^20' | tail -1)
  if [ -n "$LAST" ]; then
    # CC M4(2)/m2 + CC-20261203-2 M5: flags go into run.json; a failed launch is marked; rc 0 with a rejected or unstamped run is a failure
    if ! python3 -c 'import json,sys; p,ph,rc,fl=sys.argv[1:5]; d=json.load(open(p)); was=d.get("rejected"); d["rePhase"]=ph; d["reFlag"]=fl or None
if rc!="0": d["rejected"]=was or f"onestate launch rc {rc}"
json.dump(d,open(p,"w"),indent=2,sort_keys=True); sys.exit(1 if rc=="0" and was else 0)' "$RES/$LAST/run.json" "$label" "$rc" "$FLAG"; then
      echo "$(ts) $label: run.json unstamped or already rejected"; [ "$rc" = 0 ] && rc=4; fi
    echo "$(ts) $label run $LAST (rc $rc)"
    [ "$rc" = 0 ] || LAST=""
  elif [ "$rc" = 0 ] && [ "${DRY:-0}" != 1 ]; then echo "$(ts) $label: rc 0 but no run folder"; rc=4; fi
  return $rc
}

bt=""; so=""; for _ in 1 2 3; do
  bt=$("$ADB" shell dumpsys battery 2>/dev/null | tr -d '\r'); so=$("$ADB" shell settings get system screen_off_timeout 2>/dev/null | tr -d '\r')
  grep -q "AC powered:" <<<"$bt" && [ -n "$so" ] && break; sleep 2; done
grep -q "AC powered:" <<<"$bt" || { echo "STOP: dumpsys battery unreadable"; exit 3; }
grep -qE "(AC|USB|Wireless|Dock) powered: true" <<<"$bt" && { echo "STOP: the POCO is on a charger: unplug it"; exit 3; }
[[ "$so" =~ ^[0-9]+$ ]] && [ "$so" -ge 600000 ] || { echo "STOP: screen timeout '$so' ms < 10 min"; exit 3; }
# CC-20261203-2 B1: with WAKE=0 nobody can wake the phone, so the start gate never waits (warm start is flagged)
SGC="${STARTGATE_C:-32.0}"; [[ "$SGC" =~ ^[2-4][0-9](\.[0-9])?$ ]] || { echo "STOP: STARTGATE_C='$SGC' is not a battery temperature (20-49.9 °C)"; exit 2; }
SGMAX="${STARTGATE_MAX:-900}"; [[ "$SGMAX" =~ ^[0-9]+$ ]] || { echo "STOP: STARTGATE_MAX='$SGMAX' is not whole seconds"; exit 2; }
[ "${WAKE:-1}" = 0 ] && SGMAX=0
# CC-20261205-1 F2: the wait ends early (flagged warm start) once the first item would no longer fit before HARD_END
item "${ITEMS%%:*}"; SGEND=$(( HARD_END - EST * 60 - 300 ))
if [ "${STARTGATE:-1}" = 1 ]; then
  t0=$(date +%s); while :; do "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
    T=$(batt_temp); [ -n "$T" ] || { echo "STOP: battery temperature unreadable"; exit 3; }
    if le "$T" "$SGC"; then echo "$(ts) start gate: battery $T °C <= $SGC"; break; fi
    [ "${DRY:-0}" = 1 ] && { echo "DRY=1: battery $T °C, no start-gate wait"; break; }
    if [ $(( $(date +%s) - t0 )) -ge "$SGMAX" ] || [ "$(date +%s)" -ge "$SGEND" ]; then echo "$(ts) WARM START: battery $T °C > $SGC after $(( $(date +%s) - t0 )) s (flagged)"; FLAG="warm start $T C"; break; fi
    echo "$(ts) battery $T °C > $SGC: waiting (the screen may sleep)"; sleep 30; done
fi
# WAKE=0 (12-03, user away): no tap asked; launch() and poco_s53c still stop on a sleeping or locked screen
[ "${DRY:-0}" = 1 ] || [ "${WAKE:-1}" = 0 ] || wake_user "slot start"
BMIN=${BATT_FIRST:-95}; DONE=""; BAD=""; SKIPPED=""
ARR=($ITEMS); N=${#ARR[@]}
for ((k = 0; k < N; k++)); do it="${ARR[$k]}"
  "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
  launch "${it%%:*}" "${it##*:}"; rc=$?
  [ "${DRY:-0}" = 1 ] && { echo "DRY=1: stop after the first gate check (rc $rc)"; exit "$rc"; }
  case "$rc" in
    0)  DONE="$DONE $it=$LAST"; FLAG=""; BMIN=40 ;;
    10) SKIPPED="$SKIPPED $it" ;;   # a shorter later item may still fit
    4)  BAD="$BAD $it"; echo "$(ts) launch failed (rc 4): logged; going on"; "$ADB" connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
        "$ADB" shell am force-stop $PKG >/dev/null 2>&1; "$ADB" shell "pkill -f '[n]eonswarm_gpufreq'" >/dev/null 2>&1 ;;   # CC M4
    *)  echo "$(ts) GATE STOP at $it (item $((k + 1)) of $N, rc $rc). done:$DONE | failed:$BAD | skipped:$SKIPPED"
        if [ -n "$DONE" ]; then SG=0; else SG=1; fi
        echo "$(ts) resume: ITEMS=\"${ARR[*]:$k}\" BATT_FIRST=$BMIN STARTGATE=$SG STARTGATE_C=$SGC STARTGATE_MAX=${STARTGATE_MAX:-900} HARD_END=$HARD_END POCO_SERIAL=$ANDROID_SERIAL WAKE=1"; exit 3 ;;
  esac
done
echo "$(ts) slot end. done:$DONE | failed:$BAD | skipped:$SKIPPED"
echo "$(ts) next: python3 tools/energy_rule.py over the done runs; replacements per protocol; then restore brightness/auto-brightness, DND, Sleep as found (the author)"
