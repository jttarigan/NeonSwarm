#!/bin/bash
# DA-20261126-1 runs M1 + M3 on the POCO X6 Pro (docs/ks/PROTOCOL_POCO_20261129.md). One launch per poco_s53c.sh
# invocation, so every launch passes the gates again (screen, lock, thermal 0, no touch for 120 s, battery) and the
# deadline is checked before it. Start under ONE caffeinate for the whole slot, in full wake:
#   HARD_END=<epoch s> POCO_SERIAL=<ip:port> caffeinate -is tools/m1m3_poco.sh
# Env: HARD_END (required, absolute epoch seconds) · POCO_SERIAL (adb serial after `adb connect`) · PHASES (default
#      "P1 P2 P3 P4"; e.g. PHASES="P3 P4" to resume) · P1_FROM=0|1|2 (first P1 rotation, to resume P1) · BATT_FIRST=95
#      (battery gate of this invocation's first launch; 40 when resuming) · DRY=1 (gates + state of the first launch
#      only, no run). Exit codes of a launch: 10 = skipped (time), 3 = gate stop (needs the author), 4 = run failed.
# Logs: results/android/poco_m1m3-<UTC date>.log (this driver) + poco_s53c's own log under the same tag.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="m1m3-$(date -u +%Y%m%d)"; mkdir -p "$ROOT/results/android"; LOG="$ROOT/results/android/poco_${TAG}-driver.log"
exec > >(tee -a "$LOG") 2>&1
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
PKG=com.neonswarm.research
APK="$ROOT/android/app/build/outputs/apk/release/app-release.apk"
APK_MD5=228b984cdcc2297c4479de934c9f2b5c
SUITE4=S2P2-E4-k192,S2P2-E4-k192-r30p60-fgnet-async2,S2P2-E4-k256,S2P2-E4-k256-r30p60-fgnet-async2
PHASES="${PHASES:-P1 P2 P3 P4}"
ts() { date -u +%H:%M:%SZ; }
[[ "${HARD_END:-}" =~ ^[0-9]{10}$ ]] || { echo "STOP: HARD_END=<epoch seconds> is required"; exit 2; }
echo "=== m1m3_poco $(date -u +%Y-%m-%dT%H:%M:%SZ) phases: $PHASES · hard end $(date -r "$HARD_END" '+%Y-%m-%d %H:%M WIB') ($HARD_END)"

# Mac state (logged, not Mac-measured): caffeinate ancestor, full wake, nice of this shell
anc=$$; cafe=0; while [ "$anc" -gt 1 ]; do c=$(ps -o command= -p "$anc" 2>/dev/null); [[ "$c" == *caffeinate* ]] && cafe=1; anc=$(ps -o ppid= -p "$anc" 2>/dev/null | tr -d ' '); [ -n "$anc" ] || break; done
[ "$cafe" = 1 ] || { echo "STOP: not running under caffeinate (start with: caffeinate -is $0)"; exit 2; }
pmset -g systemstate | grep -q Graphics || { echo "STOP: the Mac is not in full wake (pmset -g systemstate lacks Graphics)"; exit 2; }
echo "Mac: full wake, under caffeinate, nice $(ps -o nice= -p $$ | tr -d ' ')"

# APK on disk must be afc7521 (md5 fixed by the protocol)
[ "$(md5 -q "$APK")" = "$APK_MD5" ] || { echo "STOP: APK on disk is not afc7521 ($APK_MD5)"; exit 2; }
export ANDROID_SERIAL="${POCO_SERIAL:-}"
[ -n "$ANDROID_SERIAL" ] || { echo "STOP: POCO_SERIAL is required (adb connect <ip:port> first)"; exit 2; }
# CC-20261128-1 M2: an adb blip must not read as "not installed"
for _ in 1 2 3; do
  PHONE_MD5=$("$ADB" shell 'p=$(pm path '$PKG' | head -1 | cut -d: -f2); [ -n "$p" ] && md5sum "$p" || echo NOT_INSTALLED' 2>/dev/null | tr -d '\r' | awk '{print $1}')
  [ -n "$PHONE_MD5" ] && break; sleep 3; done
[ -n "$PHONE_MD5" ] || { echo "STOP: could not read the installed APK over adb"; exit 2; }
trap '"$ADB" shell am force-stop '$PKG' >/dev/null 2>&1; echo "$(ts) driver exit: $PKG force-stopped"' EXIT
trap 'exit 130' INT TERM
if [ "$PHONE_MD5" = "$APK_MD5" ]; then INSTALL_ENV="NO_INSTALL=1"; echo "$(ts) installed APK = afc7521: no install"
else INSTALL_ENV="NO_INSTALL=0"; echo "$(ts) installed APK md5 '${PHONE_MD5:-none}' != afc7521: android_run.sh installs it"; fi

# One launch. $1 phase, $2 est. minutes, then env assignments for poco_s53c.sh.
launch() {
  local ph="$1" est="$2"; shift 2
  local now gate; now=$(date +%s)
  # CC M1: the gate wait (thermal cool-down, charger) is capped so that the run still ends before HARD_END
  gate=$(( HARD_END - now - est * 60 )); [ "$gate" -gt 900 ] && gate=900
  if [ "$gate" -lt 30 ]; then
    echo "$(ts) SKIP $ph: needs ~$est min + gates, only $(( (HARD_END - now) / 60 )) min left before the hard end"; return 10; fi
  local lp=""; for _ in 1 2 3; do lp=$("$ADB" shell settings get global low_power 2>/dev/null | tr -d '\r'); [ -n "$lp" ] && break; sleep 2; done
  if [ "$ph" != P4 ]; then [ "$lp" = 0 ] || [ "$lp" = null ] || { echo "$(ts) STOP $ph: battery saver is on or unreadable (low_power='$lp')"; return 11; }; fi
  echo "$(ts) --- $ph launch: $* (est. $est min)"
  env $INSTALL_ENV TAG="$TAG" POCO_SERIAL="$ANDROID_SERIAL" IDLE_TOUCH=120 "$@" GATE_MAX=$gate HARD_END="$HARD_END" "$ROOT/tools/poco_s53c.sh"
  local rc=$?
  echo "$(ts) --- $ph launch rc=$rc"
  # CC-20261128-2 M1: NO_INSTALL only once the phone really holds afc7521 (a failed install must not run a stale APK)
  if [ "$INSTALL_ENV" != "NO_INSTALL=1" ]; then
    local pm5; pm5=$("$ADB" shell 'p=$(pm path '$PKG' | head -1 | cut -d: -f2); [ -n "$p" ] && md5sum "$p"' 2>/dev/null | tr -d '\r' | awk '{print $1}')
    if [ "$pm5" = "$APK_MD5" ]; then INSTALL_ENV="NO_INSTALL=1"; else echo "$(ts) STOP: installed APK md5 '${pm5:-?}' is still not afc7521"; exit 2; fi
  fi
  return $rc
}
BATT=(ENERGY=1 FORCE=1 PLUGGED_REQ=0 PIN_BRIGHTNESS=0.227)
FIRST=1
# a failed run (4) is logged and the slot goes on (the next launch's gates catch a lost phone); a gate stop (3) ends it
ok_rc() { case "$1" in 10) return 0 ;; 4) echo "$(ts) launch failed (rc 4): logged, run marked rejected if pulled; going on"; return 0 ;; *) return 1 ;; esac; }
for ph in $PHASES; do
  case "$ph" in
    P1) for r in $(seq "${P1_FROM:-0}" 2); do
          if [ "$FIRST" = 1 ]; then BMIN=${BATT_FIRST:-95}; else BMIN=40; fi
          launch P1 9 "${BATT[@]}" BATT_MIN=$BMIN SUITE="$SUITE4" ROT0=$r DRY="${DRY:-0}" || { rc=$?; ok_rc $rc || exit $rc; }
          FIRST=0; [ "${DRY:-0}" = 1 ] && { echo "DRY=1: stop after the first gate check"; exit 0; }
        done ;;
    P2) if [ "$FIRST" = 1 ]; then BMIN=${BATT_FIRST:-95}; else BMIN=40; fi
        launch P2 10 "${BATT[@]}" BATT_MIN=$BMIN SUITE="$SUITE4" ROT0=3 FRAMETIMELINE=1 || { rc=$?; ok_rc $rc || exit $rc; }; FIRST=0 ;;
    P3) if [ "$FIRST" = 1 ]; then BMIN=${BATT_FIRST:-95}; else BMIN=40; fi
        launch P3 32 "${BATT[@]}" BATT_MIN=$BMIN SUITE=S2P2-E4-sched256 || { rc=$?; ok_rc $rc || exit $rc; }
        launch P3 30 "${BATT[@]}" BATT_MIN=40 SUITE=S2P2-E4-sched256-r30p60-fgnet-async2 || { rc=$?; ok_rc $rc || exit $rc; }; FIRST=0 ;;
    P4) echo "$(ts) P4: plug the WALL charger into the POCO now (gate waits up to 15 min, capped by the hard end)"
        launch P4 9 PLUGGED_REQ=1 BATT_MIN=0 PIN_BRIGHTNESS=0.227 SUITE="$SUITE4" ROT0=0 || { rc=$?; [ $rc = 3 ] || ok_rc $rc || exit $rc; } ;;
    *) echo "unknown phase $ph"; exit 2 ;;
  esac
done
"$ADB" shell am force-stop $PKG; sleep 2
[ -z "$("$ADB" shell pidof $PKG 2>/dev/null | tr -d '\r')" ] && echo "$(ts) $PKG stopped (pidof empty)" || echo "$(ts) WARNING: $PKG still running"
echo "$(ts) slot end: restore brightness/auto-brightness, DND, Stay awake as found (the author); tell Main 'done'"
echo "Energy E2 over the slot: python3 tools/energy_rule.py --units <battery run dirs of this slot>"
