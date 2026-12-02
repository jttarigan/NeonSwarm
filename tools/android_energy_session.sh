#!/bin/bash
# Energy session on an Android phone (Poco X6 Pro, 2026-10-05): one ENERGY=1 launch per listed NNAPI-preference variant,
# exactly like tools/android_nnapi_ablation.sh (variant → preference/burst, job order alternating per launch, PRIMER,
# NO_INSTALL=1: the APK already on the phone), plus what that night needed:
#  - a launch whose idle gate fails (a background app is busy) waits 120 s and is retried, max 3 tries; then the session
#    STOPS — it never goes on to anything else;
#  - a host-side watcher logs the pids of Photos, Xiaomi app finder and Gmail plus the brightness setting every 3 s (one
#    adb call) into results/android/photos_watch_<UTC>.csv, and re-sets brightness to 0.227 (slider 59) whenever it
#    is not 59 (it once dropped to 1/255 between launches) — the brightness_reset column says when;
#  - before every launch a wake key (restarts the screen-off timeout); a locked phone stops the session.
# Set the phone up first (PROJECT_STATE plan 4, "Energy setup"): unplugged, home Wi-Fi, auto-brightness off, DND, Photos /
# app finder / Gmail restricted (restore afterwards). Judge every launch with tools/energy_rule.py.
# Usage: ANDROID_SERIAL=<ip:port> tools/android_energy_session.sh <fg job[,fg job…]> "<variant> <variant> …"
#   variants: sustained (default PREFER_SUSTAINED_SPEED + burst), lowpower, fast, burstoff (sustained, no burst)
#   e.g. tools/android_energy_session.sh S2P2-r30p60-fg-async,S2P2-r30p60-fg "lowpower sustained lowpower lowpower"
#   SOLO=1: launch the job alone (no S2P2-r30p60 partner); SHORT_SLEEP_OK=1 on the Poco (no "Never" Sleep); PIN_BRIGHTNESS=0: no reset
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ $# -eq 2 ] || { sed -n '2,16p' "$0"; exit 2; }
[ -n "${ANDROID_SERIAL:-}" ] || { echo "set ANDROID_SERIAL=<ip:port>"; exit 2; }
cd "$ROOT"
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
FGJOB="$1"; VARIANTS="$2"
# The wake key below needs input injection, which HyperOS refuses ("INJECT_EVENTS", 2026-10-09) unless "USB debugging
# (Security settings)" is on. Then nothing restarts the 10-min Sleep and the phone locks mid-session → require Never.
if "$ADB" shell input keyevent KEYCODE_WAKEUP 2>&1 | grep -q "INJECT_EVENTS"; then
  t=$("$ADB" shell settings get system screen_off_timeout | tr -d '\r')
  # SHORT_SLEEP_OK=1 (2026-10-16): HyperOS offers no "Never" and refuses `settings put system` (WRITE_SETTINGS) → run on
  # the 10-min Sleep, relying on FLAG_KEEP_SCREEN_ON (its wake lock restarts the timeout on release) + the lock check below.
  [ "${t:-0}" -ge 3600000 ] 2>/dev/null || [ "${SHORT_SLEEP_OK:-0}" = 1 ] || { echo "== STOP: the phone refuses the wake key and Sleep is ${t} ms — ask the author for Settings → Lock screen → Sleep → Never (back to 10 min afterwards)"; exit 1; }
  echo "wake key refused by the phone; Sleep is ${t} ms, so the screen stays on without it"
fi
WATCH=results/android/photos_watch_$(date -u +%Y-%m-%dT%H-%M-%SZ).csv
mkdir -p results/android
echo "utc_time,photos_pid,appfinder_pid,gmail_pid,brightness,brightness_reset" > "$WATCH"
( while :; do
    v=$("$ADB" shell 'echo "$(pidof com.google.android.apps.photos),$(pidof com.mi.appfinder),$(pidof com.google.android.gm),$(settings get system screen_brightness)"' 2>/dev/null | tr -d '\r')
    # PIN_BRIGHTNESS=0 (2026-10-24): log only, never re-set (auto-brightness left on as found; adb can't switch it off).
    fix=0; [ "${PIN_BRIGHTNESS:-1}" = 1 ] && case "$v" in *,59) ;; *,*) "$ADB" shell cmd display set-brightness 0.227 >/dev/null 2>&1; fix=1 ;; esac
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ),$v,$fix" >> "$WATCH"; sleep 3
  done ) &
WPID=$!
trap 'kill $WPID 2>/dev/null' EXIT
echo "watcher → $WATCH"
n=0
for v in $VARIANTS; do
  case "$v" in sustained) pref=sustained; burst=true ;; lowpower) pref=lowpower; burst=true ;;
               fast) pref=fast; burst=true ;; burstoff) pref=sustained; burst=false ;;
               *) echo "unknown variant '$v'"; exit 2 ;; esac
  # SOLO=1 (§7 sustained sessions, 2026-10-24): the job alone, no S2P2-r30p60 partner (a 25-min session must not double).
  if [ "${SOLO:-0}" = 1 ]; then suite=$FGJOB; else [ $((n % 2)) = 0 ] && suite=$FGJOB,S2P2-r30p60 || suite=S2P2-r30p60,$FGJOB; fi
  n=$((n + 1))
  for try in 1 2 3; do
    # The screen-off timeout (10 min on the Poco) can run out during the idle gate; a launch behind the lock screen
    # logs "interruption: background" and never finishes (2026-10-05). The wake key also restarts that timeout.
    "$ADB" shell input keyevent KEYCODE_WAKEUP >/dev/null 2>&1   # a no-op where refused (checked above)
    "$ADB" shell dumpsys window | grep -q "isKeyguardShowing=true" && { echo "== STOP $(date -u +%H:%M:%S): the phone is locked — unlock it and restart"; exit 1; }
    echo "=== $n: $v (preference $pref, burst $burst) $suite — try $try $(date -u +%H:%M:%S)"
    env NO_INSTALL=1 ENERGY=1 REPEATS=1 FG_PREFERENCE="$pref" FG_BURST="$burst" "$ROOT/tools/android_run.sh" "$suite" && break
    [ "$try" = 3 ] && { echo "== STOP $(date -u +%H:%M:%S): launch $n failed 3 times"; exit 1; }
    echo "launch failed (idle gate?) — waiting 120 s"; sleep 120
  done
done
echo "== done $(date -u +%H:%M:%S); brightness resets: $(awk -F, 'NR>1 && $6==1' "$WATCH" | wc -l | tr -d ' '), photos/gmail samples with a pid: $(awk -F, 'NR>1 && $2!=""' "$WATCH" | wc -l | tr -d ' ')/$(awk -F, 'NR>1 && $4!=""' "$WATCH" | wc -l | tr -d ' ') of $(($(wc -l < "$WATCH") - 1)) — judge with tools/energy_rule.py"
