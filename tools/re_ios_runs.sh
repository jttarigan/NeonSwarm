#!/bin/bash
# RE-20261201-1 research runs on an iPhone (docs/re/RE-20261201-1/PROTOCOL_RE_RUNS_20261201.md, part A).
# One app launch per tools/ios_device_run.sh call, so every launch is gated (PRIMER thermal state + Low Power Mode)
# and the deadline is checked before it. Start under ONE caffeinate for the whole slot, in full wake:
#   HARD_END=<epoch s> DEVICE=<UDID> caffeinate -is tools/re_ios_runs.sh
# Env: HARD_END (required, absolute epoch s) · DEVICE (required) · PHASES (default "P1 P2 P3") · P3_RUNS (default "0 1 2") · DRY=1 (build +
#      install + one PRIMER-only gate launch, no measured job). Exit: 0 ok · 2 setup stop · 3 gate stop · 4 launch failed.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/results/ios/NeonSwarmResults"; mkdir -p "$OUT"
LOG="$ROOT/results/ios/re_ios_runs-$(date -u +%Y%m%dT%H%M%SZ).log"
exec > >(tee -a "$LOG") 2>&1
BUNDLE_ID=com.neonswarm.research
PHASES="${PHASES:-P1 P2 P3}"
# iOS FG configs are *-coreml (frameGenMode COREML); *-fgnet are the Android NNAPI twins (12-01 13:3x: two launches
# with -fgnet ran without FG and were rejected by gate_ok)
N01=S2P2-E4-k64,S2P2-E4-k256,S2P2-E4-k64-r30p60-coreml,S2P2-E4-k256-r30p60-coreml
N02=S2P2-r30p60-coreml,S2P2-E3-r30p60-coreml,S2P2-r30p60-coreml-async,S2P2-E3-r30p60-coreml-async
ts() { date -u +%H:%M:%SZ; }
[[ "${HARD_END:-}" =~ ^[0-9]{10}$ ]] || { echo "STOP: HARD_END=<epoch seconds> is required"; exit 2; }
[ -n "${DEVICE:-}" ] || { echo "STOP: DEVICE=<UDID> is required"; exit 2; }
echo "=== re_ios_runs $(date -u +%Y-%m-%dT%H:%M:%SZ) phases: $PHASES · device $DEVICE · hard end $(date -r "$HARD_END" '+%Y-%m-%d %H:%M WIB') ($HARD_END)"

# Mac state (logged, not Mac-measured): caffeinate ancestor, full wake, Wi-Fi network
anc=$$; cafe=0; while [ "$anc" -gt 1 ]; do c=$(ps -o command= -p "$anc" 2>/dev/null); [[ "$c" == *caffeinate* ]] && cafe=1; anc=$(ps -o ppid= -p "$anc" 2>/dev/null | tr -d ' '); [ -n "$anc" ] || break; done
[ "$cafe" = 1 ] || { echo "STOP: not running under caffeinate (start with: caffeinate -is $0)"; exit 2; }
pmset -g systemstate | grep -q Graphics || { echo "STOP: the Mac is not in full wake"; exit 2; }
echo "Mac: full wake, under caffeinate, Wi-Fi $(ipconfig getifaddr en0 2>/dev/null | cut -d. -f1-3).x, macOS $(sw_vers -productVersion) ($(sw_vers -buildVersion))"

TMP="$(mktemp -d -t re-ios)"
# Terminate our app on any exit and check it is gone (LAB: an app left in front looks like a frozen device)
app_pids() {
  local j="$TMP/procs.json" t
  for t in 1 2 3; do
    xcrun devicectl device info processes --device "$DEVICE" --json-output "$j" >/dev/null 2>&1 && break
    [ "$t" = 3 ] && { echo "UNREADABLE"; return 1; }; sleep 5; done
  python3 -c 'import json,sys
for p in json.load(open(sys.argv[1]))["result"]["runningProcesses"]:
    if "NeonSwarm.app/" in (p.get("executable") or ""): print(p["processIdentifier"])' "$j"
}
cleanup() {
  local p left
  for p in $(app_pids); do [ "$p" = UNREADABLE ] && break
    xcrun devicectl device process terminate --device "$DEVICE" --pid "$p" >/dev/null 2>&1 || true; done
  sleep 2; left=$(app_pids)
  if [ -z "$left" ]; then echo "$(ts) app not running on the phone (checked)"
  else echo "$(ts) WARNING: app still listed or process list unreadable ($left): terminate by hand"; fi
  rm -rf "$TMP"
}
trap cleanup EXIT; trap 'exit 130' INT TERM

# Gate from a launch's own summaries (CC-20261201-1 C04/C10/C11): PRIMER thermal 0 at start and end and Low Power Mode
# off; every job of the suite wrote a summary.json; build.gitSha = the app built in this slot; FG jobs: backend
# available, model from the app bundle, compute units as requested. Prints one state line (+ output backing).
gate_ok() {  # $1 run dir, $2 suite (comma list), $3 expected compute units or "", $4 1 = -fgProfile expected
  python3 - "$1" "$2" "$3" "$(cut -d' ' -f1 "$ROOT/build/ios-device/provenance.txt" 2>/dev/null)" "${4:-0}" <<'PY2'
import json, sys, os, glob
run, suite, cu, sha, prof = sys.argv[1], sys.argv[2].split(","), sys.argv[3], sys.argv[4], sys.argv[5] == "1"
why = []
try: d = json.load(open(os.path.join(run, "00-PRIMER", "summary.json")))
except Exception as e: print(f"gate: no PRIMER summary ({e}) → FAIL"); sys.exit(1)
m, s0, s1 = d.get("measure", {}), d.get("stateStart", {}), d.get("stateEnd", {})
if not (m.get("thermalStateStart") == 0 and m.get("thermalStateEnd") == 0): why.append("thermal")
if not (s0.get("lowPowerMode") is False and s1.get("lowPowerMode") is False): why.append("lowPower")
backs = []
for job in suite:
    f = glob.glob(os.path.join(run, f"[0-9][0-9]-{job}", "summary.json"))
    if len(f) != 1: why.append(f"missing {job}"); continue
    j = json.load(open(f[0]))
    if not sha or j.get("build", {}).get("gitSha") != sha: why.append(f"build {j.get('build',{}).get('gitSha','?')[:7]} != {sha[:7] or '?'}")
    fb = j.get("frameGenBackend") or {}
    if "coreml" in job:
        if fb.get("available") is not True: why.append(f"{job}: FG unavailable")
        if fb.get("modelOrigin") != "bundle": why.append(f"{job}: model {fb.get('modelOrigin')}")
        if cu and fb.get("computeUnits") != cu: why.append(f"{job}: units {fb.get('computeUnits')} != {cu}")
        if prof and not fb.get("gpuProfileMs"): why.append(f"{job}: no gpuProfileMs")   # CC-20261201-6 F1
        backs.append(f"{job.split('-r30')[0]}:{fb.get('computeUnits')}/{fb.get('outputBacking')}")
print(f"gate: battery {m.get('batteryLevelStart')} {s0.get('batteryState')} · thermal {m.get('thermalStateStart')}→{m.get('thermalStateEnd')} · lowPower {s0.get('lowPowerMode')} · FG {' '.join(backs) or '-'} → {'OK' if not why else 'FAIL: ' + '; '.join(why)}")
sys.exit(0 if not why else 1)
PY2
}
reject() {  # $1 run dir, $2 reason
  python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["rejected"]=sys.argv[2]; json.dump(d,open(p,"w"),indent=2,sort_keys=True)' "$1/run.json" "$2" \
    && echo "$(ts) $(basename "$1") marked rejected: $2"
}

BUILT=0; STREAK=0
# One launch. $1 label, $2 est. minutes, $3 suite (already rotated), $4 app args
launch() {
  local label="$1" est="$2" suite="$3" args="$4" now new rc
  now=$(date +%s)
  if [ $(( HARD_END - now )) -lt $(( est * 60 + 60 )) ]; then
    echo "$(ts) SKIP $label: needs ~$est min, only $(( (HARD_END - now) / 60 )) min left"; return 10; fi
  ls "$OUT" > "$TMP/before.txt"
  echo "$(ts) --- $label: $suite ${args:+[$args]} (est. $est min)"
  NO_BUILD=$BUILT NO_FALLBACK_PULL=1 DEVICE="$DEVICE" PRIMER=1 REPEATS=1 APP_ARGS="$args" "$ROOT/tools/ios_device_run.sh" "$suite"; rc=$?
  BUILT=1
  new=$(ls "$OUT" | grep -vxF -f "$TMP/before.txt" | sort)
  if [ "$rc" != 0 ] || [ -z "$new" ]; then
    echo "$(ts) --- $label FAILED (rc $rc, run dirs: ${new:-none})"
    for r in $new; do reject "$OUT/$r" "launch failed rc $rc"; done; return 4; fi
  if [ "$(echo "$new" | grep -c .)" != 1 ]; then
    echo "$(ts) --- $label: expected one new run dir, got: $new"; for r in $new; do reject "$OUT/$r" "ambiguous launch"; done; return 4; fi
  python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["rePhase"]=sys.argv[2]; json.dump(d,open(p,"w"),indent=2,sort_keys=True)' "$OUT/$new/run.json" "$label"
  local cu=""; [[ "$args" == *fgComputeUnits* ]] && cu=${args##* }; [ -z "$cu" ] && [[ "$suite" == *coreml* ]] && cu=cpuAndNeuralEngine
  local pf=0; [[ "$args" == *fgProfile* ]] && pf=1
  if gate_ok "$OUT/$new" "$(sed 's/^PRIMER,//' <<<"$suite")" "$cu" "$pf"; then STREAK=0; echo "$(ts) --- $label ok: $new"; python3 "$ROOT/tools/summarize.py" "$OUT/$new" 2>&1 | head -20; return 0; fi
  reject "$OUT/$new" "gate failed (reason in the driver log)"; STREAK=$((STREAK + 1))
  [ "$STREAK" -ge 2 ] && { echo "$(ts) STOP: two gate failures in a row"; exit 3; }
  echo "$(ts) waiting 120 s to cool"; sleep 120; return 5
}
rot() {  # $1 comma list, $2 shift → rotated comma list
  python3 -c 'import sys; j=sys.argv[1].split(","); k=int(sys.argv[2])%len(j); print(",".join(j[k:]+j[:k]))' "$1" "$2"; }
go() {
  launch "$@"; local rc=$?
  if [ "$rc" = 5 ]; then echo "$(ts) retrying $1 once"; launch "$1-retry" "${@:2}"; rc=$?; fi
  case $rc in
    0) return 0 ;;
    5) echo "$(ts) $1: rejected twice, going on (the cell is short one launch)"; return 0 ;;
    10) echo "$(ts) out of time: slot ends here"; exit 0 ;;
    *) echo "$(ts) STOP (rc $rc)"; exit $rc ;;
  esac
}

if [ "${DRY:-0}" = 1 ]; then
  ls "$OUT" > "$TMP/dry_before.txt"; launch DRY 2 PRIMER "" ; rc=$?
  for r in $(ls "$OUT" | grep -vxF -f "$TMP/dry_before.txt"); do reject "$OUT/$r" "DRY gate launch, not a measurement"; done
  echo "DRY=1: build, install and gate launch done (rc $rc)"; exit $rc
fi
for ph in $PHASES; do
  case "$ph" in
    P1) for r in 0 1; do go "P1-N01-r$r" 6 "$(rot $N01 $r)" "-fgProfile 1"; done ;;
    P2) i=0; for cu in cpuAndGPU cpuAndNeuralEngine cpuAndNeuralEngine cpuAndGPU; do
          SH=(0 0 2 2); sh=${SH[$i]}   # rotation per launch: GPU 0, ANE 0, ANE 2, GPU 2 (CC-20261201-1 C07)
          go "P2-N02-$cu-$i" 6 "$(rot $N02 $sh)" "-fgComputeUnits $cu"; i=$((i + 1)); done ;;
    P3) for r in ${P3_RUNS:-0 1 2}; do go "P3-N08-r$r" 6 "$(rot $N01 $((r + 2)))" ""; done ;;
    *) echo "unknown phase $ph"; exit 2 ;;
  esac
done
echo "$(ts) slot end: tell Main 'done ip12' after the cleanup line below"
