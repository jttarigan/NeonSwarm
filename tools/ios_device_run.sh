#!/bin/bash
# Build, install and launch the iOS app on a paired physical iPhone through CoreDevice (devicectl).
# Usage: tools/ios_device_run.sh                      # Game Mode
#        tools/ios_device_run.sh S2P2,S2P2-r30p60     # Research Mode suite, exits when done, pulls results
# Env:   DEVICE=<CoreDevice identifier|UDID|name>     # pick this device instead of the first connected iPhone
#        REPEATS=3   # launch the suite N times (each launch = one app process = one <runId>); job order is
#                    # rotated by one per repeat so no test is always first/last
#        PRIMER=0    # default 1: prepend a throw-away 15 s PRIMER job to every launch — the first job of a
#                    # process lands in the "late-callback" pacing regime (docs/HANDOFF.md); aggregate.py skips it
#        EXTRA_SECONDS=900   # added to the per-launch time cap (e.g. -fgLatencySweep runs before the suite)
#        APP_ARGS="-fgDumpFrom 400 -fgDumpCount 2"   # extra app launch arguments (recorded in run.json), e.g. the
#                    # frame-generation verification dump or -fgComputeUnits all|cpuAndNeuralEngine|cpuAndGPU|cpuOnly
# Unlike android_run.sh there is no host-side thermal sampler: iOS exposes no temperature sensors to the
# host (no dumpsys equivalent), so the only thermal signal is the in-app ProcessInfo thermal_state column.
# The "device: … via wired|localNetwork" line records whether the phone was on the cable (USB charging
# contaminates battery readings — run energy tests over Wi-Fi).
# iOS refuses to launch an app while the screen is locked; the script waits (up to 5 min) for an unlock.
# The app disables the idle timer, so the phone stays awake for the rest of the suite.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DERIVED="$ROOT/build/ios-device"
BUNDLE_ID=com.neonswarm.research
BENCH="${1:-}"
TMP="$(mktemp -d -t neonswarm-ios)"; trap 'rm -rf "$TMP"' EXIT

# Fail fast on a mistyped suite name: the app would fall back to Game Mode and never exit.
SUITE_SECONDS=0
if [ -n "$BENCH" ]; then
  for n in ${BENCH//,/ }; do
    CFG="$ROOT/configs/bench-$n.json"
    [ -f "$CFG" ] || { echo "unknown benchmark '$n' (no $CFG)"; exit 1; }
    SUITE_SECONDS=$(( SUITE_SECONDS + $(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(int(d.get("warmupSeconds",0))+int(d.get("durationSeconds",0)))' "$CFG") ))
  done
fi

# Pick the device before building so a missing phone fails in seconds, not after a multi-minute build.
xcrun devicectl list devices --json-output "$TMP/devices.json" >/dev/null
PICK=$(python3 - "$TMP/devices.json" "${DEVICE:-}" <<'PY'
import json, sys
want = sys.argv[2]
for d in json.load(open(sys.argv[1]))["result"]["devices"]:
    c, p, h = d.get("connectionProperties", {}), d.get("deviceProperties", {}), d.get("hardwareProperties", {})
    if want and want not in {d.get("identifier"), h.get("udid"), p.get("name")}: continue
    if not want and h.get("platform") != "iOS": continue
    if c.get("tunnelState") == "unavailable": continue   # "disconnected" = "available (paired)": reachable, the tunnel opens on first use
    print(d["identifier"], f"{p.get('name')} ({h.get('productType')}, iOS {p.get('osVersionNumber')}) via {c.get('transportType')}")
    break
PY
)
if [ -z "$PICK" ]; then
  echo "no connected iPhone${DEVICE:+ matching DEVICE=$DEVICE}: plug it in or put it on the same Wi-Fi, and unlock it;"
  echo "CoreDevice can take ~1-2 min after plug-in — State must read 'connected'."
  xcrun devicectl list devices
  exit 1
fi
DEV="${PICK%% *}"; echo "device: ${PICK#* }"

# Build provenance → C++ core macros (neon_core_build_info → BuildInfo.swift → summary.json "build").
GIT_SHA=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)
GIT_BRANCH=$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
GIT_DIRTY=$([ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no 2>/dev/null)" ] && echo 1 || echo 0)
BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
PROVENANCE=(GCC_PREPROCESSOR_DEFINITIONS="\$(inherited) NEON_GIT_SHA=\\\"$GIT_SHA\\\" NEON_GIT_BRANCH=\\\"$GIT_BRANCH\\\" NEON_GIT_DIRTY=$GIT_DIRTY NEON_BUILD_TIME=\\\"$BUILD_TIME\\\"")
mkdir -p "$DERIVED"; LOG="$DERIVED/xcodebuild.log"
APP="$DERIVED/Build/Products/Release-iphoneos/NeonSwarm.app"
# NO_BUILD=1 (RE runs 12-01): reuse the app this driver built and installed earlier in the same slot; the provenance
# above would then describe HEAD, not the app, so it is read back from the built app's BuildInfo instead.
if [ "${NO_BUILD:-0}" = 1 ]; then
  [ -d "$APP" ] || { echo "NO_BUILD=1 but no built app at $APP"; exit 1; }
  read -r GIT_SHA GIT_DIRTY BUILD_TIME < "$DERIVED/provenance.txt" || { echo "NO_BUILD=1 but no $DERIVED/provenance.txt"; exit 1; }
  echo "NO_BUILD=1: app of $GIT_SHA (dirty $GIT_DIRTY, built $BUILD_TIME), not reinstalled"
else
rm -f "$DERIVED/provenance.txt"
xcodebuild -project "$ROOT/ios/NeonSwarm.xcodeproj" -scheme NeonSwarm -configuration Release \
  -destination 'generic/platform=iOS' -derivedDataPath "$DERIVED" "${PROVENANCE[@]}" \
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration build > "$LOG" 2>&1 \
  || { grep -E "error:|BUILD FAILED" "$LOG" | head -20; echo "build failed — full log: $LOG"; exit 1; }
grep -E "BUILD SUCCEEDED" "$LOG"
xcrun devicectl device install app --device "$DEV" "$APP" --quiet
echo "$GIT_SHA $GIT_DIRTY $BUILD_TIME" > "$DERIVED/provenance.txt"
fi

# SpringBoard denies launches while the screen is locked ("RequestDenied … Locked"); poll until unlocked.
wait_unlocked() {
  local fails=0
  for i in $(seq 1 100); do
    # LAB review 11-16 + CC-20261201-1 C06: an unreadable or unparsable lock state is a failure, never "unlocked"
    # (STRICT_LOCK=0 restores the old "just try"); 3 consecutive unreadable reads stop.
    local st=0
    xcrun devicectl device info lockState --device "$DEV" --json-output "$TMP/lock.json" >/dev/null 2>&1 || st=2
    if [ "$st" = 0 ]; then
      st=0; python3 - "$TMP/lock.json" <<'PY2' || st=$?
import json, sys
try:
    r = json.load(open(sys.argv[1])).get("result", {})
    v = r.get("passcodeRequired", r.get("lockState", {}).get("passcodeRequired"))
except Exception: sys.exit(2)
if not isinstance(v, bool): sys.exit(2)
sys.exit(1 if v else 0)
PY2
    fi
    case $st in
      0) return 0 ;;
      2) [ "${STRICT_LOCK:-1}" = 0 ] && return 0
         fails=$((fails + 1)); [ "$fails" -ge 3 ] && { echo "lock state unreadable 3 times in a row: stopping"; return 1; } ;;
      *) fails=0; [ "$i" = 1 ] && echo "phone is locked — unlock it to launch (waiting up to 5 min) …" ;;
    esac
    sleep 3
  done
  echo "still locked after 5 min; giving up"; return 1
}

launch() {   # $@ = extra devicectl flags + args; prints app stdout when --console is used
  set +e
  xcrun devicectl device process launch --device "$DEV" --terminate-existing "$@" 2>&1 | tee "$TMP/launch.log"
  local st=${PIPESTATUS[0]}
  set -e
  if grep -q "failed to launch" "$TMP/launch.log"; then
    echo "launch denied — locked phone, Developer Mode off, or untrusted developer profile (Settings → General → VPN & Device Management)"
    return 1
  fi
  return "$st"
}

if [ -n "$BENCH" ]; then
  # Overall cap per launch = 3× the suite's warm-up+measure time (+ primer) plus start-up slack.
  LIMIT=$(( (SUITE_SECONDS + 15) * 3 + 180 + ${EXTRA_SECONDS:-0} ))
  echo "running $BENCH (≈${SUITE_SECONDS}s of measurement per repeat, cap ${LIMIT}s) … app stdout follows"
  # `--` is required: without it devicectl parses -benchmark as one of its own options. It is a parser
  # terminator, not forwarded, so the app still sees plain `-benchmark <suite> -exitWhenDone 1`.
  OUT="$ROOT/results/ios/NeonSwarmResults"; mkdir -p "$OUT" "$TMP/pull"
  ls "$OUT" > "$TMP/before.txt" 2>/dev/null || true
  REPEATS="${REPEATS:-1}"; PRIMER="${PRIMER:-1}"
  read -r -a EXTRA <<< "${APP_ARGS:-}"
  IFS=, read -r -a JOBS <<< "$BENCH"
  for ((rep = 0; rep < REPEATS; rep++)); do
    # Rotate the order by `rep` and prepend the primer, so every repeat is its own process.
    ROT=(); for ((i = 0; i < ${#JOBS[@]}; i++)); do ROT+=("${JOBS[$(( (i + rep) % ${#JOBS[@]} ))]}"); done
    SUITE=$(IFS=,; echo "${ROT[*]}"); [ "$PRIMER" = 1 ] && SUITE="PRIMER,$SUITE"
    [ "$REPEATS" -gt 1 ] && echo "--- repeat $((rep + 1))/$REPEATS: $SUITE ---"
    wait_unlocked || exit 1
    launch --console --timeout "$LIMIT" "$BUNDLE_ID" -- -benchmark "$SUITE" -exitWhenDone 1 ${EXTRA[@]+"${EXTRA[@]}"} \
      || { [ $? = 1 ] && grep -q "failed to launch" "$TMP/launch.log" && exit 1
           # The console XPC link can drop mid-suite (CoreDeviceError 3 / Mercury 1001) while the app keeps
           # running; poll the process list until the app exits (or the cap) before pulling.
           echo "warning: console link ended early — waiting for the app to exit (cap ${LIMIT}s) …"
           for ((t = 0; t < LIMIT; t += 10)); do
             rm -f "$TMP/procs.json"
             xcrun devicectl device info processes --device "$DEV" --json-output "$TMP/procs.json" >/dev/null 2>&1 \
               || { echo "process list unreadable (t=${t}s): retrying"; sleep 10; continue; }   # CC-20261201-1 C04
             python3 -c 'import json,sys; sys.exit(0 if any("NeonSwarm.app/" in (p.get("executable") or "") for p in json.load(open(sys.argv[1]))["result"]["runningProcesses"]) else 1)' "$TMP/procs.json" 2>/dev/null || break
             sleep 10
           done; }
    cat "$TMP/launch.log" >> "$TMP/console-all.log" 2>/dev/null || true
    [ "$rep" -lt $((REPEATS - 1)) ] && sleep 5   # let the phone idle briefly between processes
  done
  # Pull only this invocation's run directories (the app prints each id at suite start), one devicectl copy
  # each, into a staging dir that is merged so runs land in results/ios/NeonSwarmResults/<runId>/ (mirroring
  # Android). Copying the whole Documents/NeonSwarmResults drags every old run across the link: on 2026-10-13
  # a 426 MB FGV dump set from 10-05 took 12 min over Wi-Fi and devicectl's session dropped (CoreDeviceError
  # 7000 / remoteservices 11004) although the files had arrived — the old "nothing to pull" message was a
  # misdiagnosis. Falls back to the whole directory when no id was seen (console link dropped early).
  RUN_IDS=$(grep -o "NeonSwarmResults/[0-9T-]*" "$TMP/console-all.log" 2>/dev/null | sed 's|NeonSwarmResults/||' | sort -u || true)
  pull_one() {   # $1 = path inside the app container, $2 = local destination (exists); one retry
    local try
    for try in 1 2; do
      xcrun devicectl device copy from --device "$DEV" --domain-type appDataContainer --domain-identifier "$BUNDLE_ID" \
        --source "$1" --destination "$2" --quiet 2> "$TMP/pull.err" && return 0
      cat "$TMP/pull.err"; echo "copy of $1 failed (attempt $try of 2)"; sleep 5
    done
    return 1
  }
  if [ -n "$RUN_IDS" ]; then
    for RID in $RUN_IDS; do
      mkdir -p "$TMP/pull/$RID"
      pull_one "Documents/NeonSwarmResults/$RID" "$TMP/pull/$RID" || exit 1
      # devicectl may copy the directory itself or its contents into --destination; flatten the former.
      [ -d "$TMP/pull/$RID/$RID" ] && { mv "$TMP/pull/$RID/$RID"/* "$TMP/pull/$RID/"; rmdir "$TMP/pull/$RID/$RID"; }
    done
    SRC="$TMP/pull"
  else
    [ "${NO_FALLBACK_PULL:-0}" = 1 ] && { echo "no run id seen in the console output: NO_FALLBACK_PULL=1, nothing pulled (CC-20261201-1 C05)"; exit 1; }
    echo "no run id seen in the console output — pulling the whole results directory (slow while old runs sit on the phone)"
    pull_one Documents/NeonSwarmResults "$TMP/pull" \
      || { grep -q "error 7000" "$TMP/pull.err" && echo "(error 7000 is also what an app that never wrote Documents/NeonSwarmResults gives)"; exit 1; }
    SRC="$TMP/pull"; [ -d "$SRC/NeonSwarmResults" ] && SRC="$SRC/NeonSwarmResults"
  fi
  rsync -a "$SRC/" "$OUT/"
  # Host-side manifest in every run directory this invocation created: what launched it, from which tree, over which link.
  ls "$OUT" | grep -vxF -f "$TMP/before.txt" > "$TMP/new.txt" || true
  REP=0
  while read -r RID; do
    RUN_DIR="$OUT/$RID"; [ -d "$RUN_DIR" ] || continue
    APP_ARGS="${APP_ARGS:-}" python3 - "$RUN_DIR/run.json" "$0" "$BENCH" "$DEV" "${PICK#* }" "$GIT_SHA" "$GIT_BRANCH" "$GIT_DIRTY" "$BUILD_TIME" "$REPEATS" "$REP" "$PRIMER" <<'PY'
import json, os, platform, subprocess, sys
p, script, suite, dev, devline, sha, branch, dirty, built, repeats, rep, primer = sys.argv[1:13]
xc = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True).stdout.split()
json.dump({"script": script.split("/")[-1], "suite": suite.split(","), "repeats": int(repeats), "repeatIndex": int(rep), "rotatedBy": int(rep),
           "primer": primer == "1", "launchArgs": ["-benchmark", "<rotated suite>", "-exitWhenDone", "1"] + os.environ.get("APP_ARGS", "").split(),
           "device": dev, "deviceLine": devline, "transport": devline.split(" via ")[-1] if " via " in devline else "unknown",
           "toolsGitSha": sha, "toolsGitBranch": branch, "toolsGitDirty": dirty == "1", "buildTimeUtc": built,
           "host": platform.node(), "hostOS": platform.mac_ver()[0], "xcode": " ".join(xc[:4]), "hudEnabled": False},
          open(p, "w"), indent=2, sort_keys=True)
PY
    cp "$TMP/console-all.log" "$RUN_DIR/console.log" 2>/dev/null || true
    REP=$((REP + 1))
  done < <(sort "$TMP/new.txt")
  echo "results: $OUT"; { ls -r "$OUT" | head -3 || true; }     # runIds are UTC timestamps: reverse lexical = newest first
else
  launch "$BUNDLE_ID"
  echo "launched Game Mode (stdout not attached; see Console.app or Xcode → Devices for logs)"
fi
