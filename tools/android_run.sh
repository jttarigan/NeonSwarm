#!/bin/bash
# Build (Release: optimised native code — Debug is -O0 and not reportable), install and launch the Android app on a connected device (USB debugging on).
# Usage: tools/android_run.sh                      # Game Mode
#        tools/android_run.sh S2P2,S2P2-r30p60     # Research Mode suite, exits when done, pulls results
# Env:   REPEATS=5  # launch the suite N times (one process = one <runId>), job order rotated by one per repeat
#        ROT0=2     # start the rotation at this offset (one launch per invocation, e.g. a deadline check between launches)
#        PRIMER=0   # default 1: prepend a throw-away 15 s PRIMER job to every launch (first-job effects; aggregate.py skips it)
#        FG_ABLATION=copies  # frame-generation jobs run the NNAPI hand-off without the NPU compute (energy attribution)
#        NO_INSTALL=1  # skip build + install and launch the APK already on the phone (records its build facts anyway)
#        NO_BUILD=1    # install the APK already built (a second phone in parallel: two Gradle builds of one tree collide)
# Two phones at once: one invocation per phone, each with its own ANDROID_SERIAL (temp files, the thermal log and the
# run IDs taken from the phone's own results folder are per invocation).
#        APP_ARGS="--ei fgDumpFrom 400 --ei fgDumpCount 4"   # extra `am start` extras (recorded in run.json), e.g. the
#                   # FUSION verification dump or --ez fgLatencySweep true (tools/android_fg_sweep.sh)
#        FG_PREFERENCE=lowpower|fast|sustained  FG_BURST=false   # NNAPI execution-preference ablation (energy attribution)
#        FG_DEVICE=<name substring>       # pin the NNAPI FG device (e.g. qti-default, qti-gpu); default = non-router accelerators only
#        VK_VALIDATION=1   # correctness run: build with the Khronos validation layer (tools/fetch_vk_validation.sh first)
#                   # and launch with --ez vkValidation true; messages land in <run>/logcat.txt ("VVL"). Not for timing.
#        IDLE_SECONDS=60 IDLE_MAX=0.3 FORCE=1   # energy runs first measure the idle background drain and abort when
#                   # another app is busy (another app's backup added ~1 W on 2026-09-15); FORCE=1 measures anyway
#        ENERGY=1   # energy session: refuse to launch while the phone is plugged in (charging contaminates
#                   # battery current) — use Wi-Fi adb: `adb tcpip 5555 && adb connect <ip>:5555`, then unplug;
#                   # set ANDROID_SERIAL=<ip>:5555 when both transports are listed
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export JAVA_HOME="${JAVA_HOME:-$(ls -d "$HOME"/tools/jdk-17*/Contents/Home | head -1)}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="$ANDROID_HOME/platform-tools/adb"
[ "${VK_VALIDATION:-0}" = 1 ] && export APP_ARGS="${APP_ARGS:-} --ez vkValidation true"
PKG=com.neonswarm.research
# A Wi-Fi adb drop must not read as "app exited" (it would end the row early and the caller force-stops a live run):
# RUN/GONE come only from a working adb; no answer → retry for up to 3 min, then give up loudly.
app_alive() {
  local r i
  for i in $(seq 1 90); do
    r=$("$ADB" shell "pidof $PKG >/dev/null && echo RUN || echo GONE" 2>/dev/null | tr -d '\r')
    [ "$i" -gt 1 ] && [ -n "$r" ] && echo "$(date -u +%H:%M:%SZ) adb answered again after $(( (i - 1) * 2 )) s" >&2
    case "$r" in RUN) return 0 ;; GONE) return 1 ;; esac
    [ "$i" = 1 ] && echo "$(date -u +%H:%M:%SZ) adb did not answer while waiting for $PKG: retrying up to 3 min" >&2
    sleep 2
  done
  # CC-20261128-1 B1: an adb loss is not an app exit (rc 2); the caller fails the launch
  echo "$(date -u +%H:%M:%SZ) adb lost > 3 min while waiting for $PKG" >&2; return 2
}
BENCH="${1:-}"
DEV_RESULTS=/sdcard/Android/data/$PKG/files/NeonSwarmResults
TMP="$(mktemp -d -t neonswarm-android)"; SAMPLER=; trap '[ -n "$SAMPLER" ] && kill "$SAMPLER" 2>/dev/null; rm -rf "$TMP"' EXIT

"$ADB" get-state >/dev/null 2>&1 || { echo "no device (or more than one — set ANDROID_SERIAL): enable Developer options → USB debugging, plug in, accept the prompt"; "$ADB" devices; exit 1; }
SERIAL="$("$ADB" get-serialno)"
if [ "${NO_INSTALL:-0}" = 1 ]; then
  echo "NO_INSTALL=1: using the APK already installed ($("$ADB" shell dumpsys package $PKG | grep -m1 lastUpdateTime | sed 's/^ *//'))"
else
  [ "${NO_BUILD:-0}" = 1 ] || (cd "$ROOT/android" && ./gradlew --no-daemon -q assembleRelease ${VK_VALIDATION:+-PvkValidation})
  "$ADB" install -r "$ROOT/android/app/build/outputs/apk/release/app-release.apk" >/dev/null
fi
"$ADB" shell am force-stop $PKG
"$ADB" logcat -c
if [ -n "$BENCH" ]; then
  REPEATS="${REPEATS:-1}"; PRIMER="${PRIMER:-1}"
  IFS=, read -r -a JOBS <<< "$BENCH"
  # New runs = run IDs that appear in THIS phone's results folder (a host-side listing would also catch another
  # phone's runs pulled in parallel).
  OUT="$ROOT/results/android/NeonSwarmResults"; mkdir -p "$OUT"
  # CC-20261128-1 B3: an adb glitch must not leave an empty "before" list (every old run would count as new and be
  # overwritten); the listing ends with a marker, a missing results folder is an empty list, anything else stops.
  dev_ls() { "$ADB" shell "if [ -d '$DEV_RESULTS' ]; then ls '$DEV_RESULTS'; fi; echo __LS_OK__" </dev/null 2>/dev/null | tr -d '\r' || true; }
  L=$(dev_ls); grep -qx __LS_OK__ <<<"$L" || { sleep 3; L=$(dev_ls); }
  grep -qx __LS_OK__ <<<"$L" || { echo "STOP: could not list $DEV_RESULTS on the phone (adb)"; exit 5; }
  grep -vx __LS_OK__ <<<"$L" > "$TMP/before.txt" || true
  ls "$OUT" > "$TMP/host_before.txt"
  # Host-side per-block temperature sampling (CPU/GPU/NPU/skin/battery are not readable in-app on
  # HyperOS). Timestamps are host wall-clock; align with summary.json startedAt/endedAt (both UTC).
  # One file for the whole invocation (all repeats); a copy lands in every run directory.
  THERM="$ROOT/results/android/host_thermal_$(date -u +%Y-%m-%dT%H-%M-%SZ)_$(echo "$SERIAL" | tr -c 'A-Za-z0-9.\n-' _).csv"
  echo "utc_time,sensor,temp_c,status" > "$THERM"
  # Energy sessions: no other app may be working, or its draw lands in every variant's power column.
  IDLE_JSON="$TMP/idle.json"
  if [ "${ENERGY:-0}" = 1 ]; then
    python3 "$ROOT/tools/android_idle_check.py" --adb "$ADB" --seconds "${IDLE_SECONDS:-60}" \
        --max-mah-per-min "${IDLE_MAX:-0.3}" --exempt "$PKG" --out "$IDLE_JSON" \
      || { [ "${FORCE:-0}" = 1 ] && echo "FORCE=1: measuring anyway (results are not comparable)" || exit 1; }
  fi
  FAILED=""
  for ((rep = 0; rep < REPEATS; rep++)); do
  if [ "${ENERGY:-0}" = 1 ]; then
    BAT=""; for _ in 1 2 3; do BAT=$("$ADB" shell dumpsys battery 2>/dev/null || true); [ -n "$BAT" ] && break; sleep 2; done
    [ -n "$BAT" ] || { echo "STOP: could not read the battery state (adb)"; exit 1; }
    PLUGGED=$(awk '/(AC|USB|Wireless) powered: true/{f=1} END{print f+0}' <<<"$BAT")
    [ "$PLUGGED" = 0 ] || { echo "ENERGY=1 but the phone is plugged in — unplug it (Wi-Fi adb) and retry"; exit 1; }
  fi
  # CC B2: the 60-s idle check runs on the home screen; re-check screen awake + unlocked right before the launch
  W=$("$ADB" shell dumpsys power 2>/dev/null | tr -d '\r' | grep -m1 -oE "mWakefulness=[A-Za-z]+" | cut -d= -f2 || true)
  K=$("$ADB" shell dumpsys window 2>/dev/null | tr -d '\r' | grep -m1 -oE "(is|m)KeyguardShowing=(true|false)" | cut -d= -f2 || true)
  [ "$W" = Awake ] && [ "$K" = false ] || { echo "STOP: screen ${W:-?} / keyguard ${K:-?} right before am start"; exit 3; }
  ROT=(); for ((i = 0; i < ${#JOBS[@]}; i++)); do ROT+=("${JOBS[$(( (i + rep + ${ROT0:-0}) % ${#JOBS[@]} ))]}"); done
  SUITE=$(IFS=,; echo "${ROT[*]}"); [ "$PRIMER" = 1 ] && SUITE="PRIMER,$SUITE"
  [ "$REPEATS" -gt 1 ] && echo "--- repeat $((rep + 1))/$REPEATS: $SUITE ---"
  "$ADB" shell am start -n $PKG/.MainActivity --es benchmark "$SUITE" --ez exitWhenDone true ${FG_ABLATION:+--es fgAblation "$FG_ABLATION"} ${FG_PREFERENCE:+--es fgPreference "$FG_PREFERENCE"} ${FG_BURST:+--ez fgBurst "$FG_BURST"} ${FG_DEVICE:+--es fgDevice "$FG_DEVICE"} ${APP_ARGS:-} >/dev/null
  echo "running $SUITE … (waiting for the process to exit)"
  sleep 3
  ( while app_alive; do
      T=$(date -u +%Y-%m-%dT%H:%M:%SZ)
      # Only the "Current temperatures from HAL" block; the "Cached temperatures" block above it is stale.
      "$ADB" shell dumpsys thermalservice 2>/dev/null | awk '/^Current temperatures from HAL:/{on=1; next} /^[A-Za-z]/{on=0} on' \
        | sed -E "s/.*mValue=([0-9.]+), mType=[0-9]+, mName=([A-Za-z0-9_]+), mStatus=([0-9]+).*/$T,\\2,\\1,\\3/" >> "$THERM" || true
      sleep 2
    done ) &
  SAMPLER=$!
  # CC B2: bounded by MAX_RUN_S (default 3600 s) and HARD_END (epoch); on timeout the app is stopped and the launch fails
  LIMIT=$(( $(date +%s) + ${MAX_RUN_S:-3600} )); [ -n "${HARD_END:-}" ] && [ "$HARD_END" -lt "$LIMIT" ] && LIMIT=$HARD_END
  ALIVE_RC=0
  while :; do if app_alive; then ALIVE_RC=0; else ALIVE_RC=$?; fi; [ $ALIVE_RC = 0 ] || break
    [ "$(date +%s)" -lt "$LIMIT" ] || { ALIVE_RC=3; break; }; sleep 2; done
  # CC-20261130-2 F1: stop the app BEFORE waiting for the sampler (it loops while the app lives, so waiting first hung
  # on a time-limit stop), and kill the sampler rather than wait on it
  if [ $ALIVE_RC = 3 ]; then echo "STOP: run exceeded its time limit: force-stopping $PKG"; "$ADB" shell am force-stop $PKG; FAILED="time limit"; fi
  kill "$SAMPLER" 2>/dev/null || true; wait $SAMPLER 2>/dev/null || true; SAMPLER=
  if [ $ALIVE_RC = 2 ]; then FAILED="adb lost > 3 min"; fi
  "$ADB" logcat -d -s NeonSwarm NeonSwarmVk AndroidRuntime >> "$TMP/logcat.txt" 2>/dev/null || true
  if [ -n "$FAILED" ]; then break; fi
  [ "$rep" -lt $((REPEATS - 1)) ] && { "$ADB" logcat -c; sleep 5; }
  done
  L=$(dev_ls); grep -qx __LS_OK__ <<<"$L" || { sleep 5; L=$(dev_ls); }
  grep -qx __LS_OK__ <<<"$L" || { echo "STOP: could not list the phone's results after the run (adb); nothing pulled"; exit 5; }
  grep -E '^20' <<<"$L" | grep -vxF -f "$TMP/before.txt" | grep -vxF -f "$TMP/host_before.txt" > "$TMP/new.txt" || true
  [ "$(grep -c . "$TMP/new.txt")" -le "$REPEATS" ] || { echo "STOP: $(grep -c . "$TMP/new.txt") new runs for $REPEATS launches: refusing to pull"; cat "$TMP/new.txt"; exit 5; }
  # A Wi-Fi adb pull can stall indefinitely (2026-10-02: 19 min, then the host task was killed) — 3 tries of 120 s each.
  while read -r RID; do
    for try in 1 2 3; do
      rm -rf "$OUT/$RID"
      perl -e 'alarm shift; exec @ARGV' 120 "$ADB" pull "$DEV_RESULTS/$RID" "$OUT/" </dev/null >/dev/null && break
      echo "pull of $RID failed or stalled (try $try/3)"; [ "$try" = 3 ] && exit 1
    done
  done < "$TMP/new.txt"
  REP=0
  while read -r RID; do RUN_DIR="$OUT/$RID"; [ -d "$RUN_DIR" ] || continue
    # Host-side manifest + the app's logcat lines (fg accelerator, refresh-rate pin result) + the host thermal log.
    cp "$TMP/logcat.txt" "$RUN_DIR/logcat.txt" 2>/dev/null || true
    cp "$THERM" "$RUN_DIR/host_thermal.csv" 2>/dev/null || true
    cp "$IDLE_JSON" "$RUN_DIR/idle_baseline.json" 2>/dev/null || true
    # Who else drew power while this session ran (accounting was reset by the idle check) — makes a
    # contaminated session auditable after the fact instead of only visible as odd watts.
    # </dev/null: adb shell reads stdin, which here is the run-ID list — without it only the first run got a manifest.
    "$ADB" shell dumpsys batterystats --charged </dev/null 2>/dev/null | sed -n '/Estimated power use/,/All partial/p' \
      | grep -E "^  UID|Computed drain" > "$RUN_DIR/background_drain.txt" 2>/dev/null || true
    case "$SERIAL" in *:*|*_adb-tls-connect*) TRANSPORT=wifi ;; *) TRANSPORT=usb ;; esac
    python3 - "$RUN_DIR/run.json" "$0" "$BENCH" "$TRANSPORT" "$SERIAL" "$ROOT" "$REPEATS" "$REP" "$PRIMER" <<'PY'
import json, platform, subprocess, sys
p, script, suite, transport, serial, root, repeats, rep, primer = sys.argv[1:10]
git = lambda *a: subprocess.run(["git", "-C", root, *a], capture_output=True, text=True).stdout.strip()
json.dump({"script": script.split("/")[-1], "suite": suite.split(","), "repeats": int(repeats), "repeatIndex": int(rep), "rotatedBy": int(rep) + int(__import__("os").environ.get("ROT0", "0")), "primer": primer == "1",
           "launchArgs": ["--es", "benchmark", "<rotated suite>", "--ez", "exitWhenDone", "true"] + __import__("os").environ.get("APP_ARGS", "").split(),
           "device": serial, "transport": transport, "toolsGitSha": git("rev-parse", "HEAD"), "toolsGitBranch": git("rev-parse", "--abbrev-ref", "HEAD"),
           "toolsGitDirty": bool(git("status", "--porcelain", "--untracked-files=no")), "host": platform.node(), "hostOS": platform.mac_ver()[0],
           "hudEnabled": False, "energySession": __import__("os").environ.get("ENERGY") == "1", "fgAblation": __import__("os").environ.get("FG_ABLATION") or None, "fgPreference": __import__("os").environ.get("FG_PREFERENCE") or None, "fgBurst": __import__("os").environ.get("FG_BURST") or None, "fgDevice": __import__("os").environ.get("FG_DEVICE") or None}, open(p, "w"), indent=2, sort_keys=True)
PY
    # CC B1: every expected job must be there with summary.json + frames.csv, and no crash / device-lost line in logcat
    NJOB=$(( ${#JOBS[@]} + (PRIMER == 1 ? 1 : 0) )); NOK=0
    for d in "$RUN_DIR"/[0-9]*/; do [ -s "$d/summary.json" ] && [ -s "$d/frames.csv" ] && NOK=$((NOK + 1)); done
    WHY="$FAILED"
    [ "$NOK" -ge "$NJOB" ] || WHY="${WHY:+$WHY; }incomplete: $NOK of $NJOB jobs"
    grep -qE "FATAL EXCEPTION|VK_ERROR_DEVICE_LOST|DEVICE_LOST" "$RUN_DIR/logcat.txt" 2>/dev/null && WHY="${WHY:+$WHY; }crash or device lost in logcat"
    if [ -n "$WHY" ]; then
      python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["rejected"]="launch failed: "+sys.argv[2]; json.dump(d,open(p,"w"),indent=2,sort_keys=True)' "$RUN_DIR/run.json" "$WHY"
      echo "LAUNCH FAILED $RID: $WHY (run.json marked rejected)"; LAUNCH_BAD=1
    fi
    REP=$((REP + 1))
  done < <(sort "$TMP/new.txt")
  [ -n "$FAILED" ] && [ ! -s "$TMP/new.txt" ] && { echo "LAUNCH FAILED: $FAILED, no run pulled"; exit 6; }
  [ "$REP" -lt "$REPEATS" ] && { echo "LAUNCH FAILED: $REP of $REPEATS runs created on the phone"; exit 6; }
  [ "${LAUNCH_BAD:-0}" = 1 ] && exit 6
  echo "results: $OUT  (host thermal log: $THERM)"; sort -r "$TMP/new.txt" | head -3
else
  "$ADB" shell am start -n $PKG/.MainActivity >/dev/null
  echo "launched; tailing logcat (Ctrl-C to stop)"; "$ADB" logcat -s NeonSwarm NeonSwarmVk AndroidRuntime
fi
