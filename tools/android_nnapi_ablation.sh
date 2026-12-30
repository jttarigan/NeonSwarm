#!/bin/bash
# NNAPI execution-preference ablation (energy attribution of the 2-op blend FG, measurement log 2026-09-15): one
# energy launch (ENERGY=1, idle check, PRIMER) of the blend FG + control per listed variant, in the order given — list
# the variants interleaved so battery drift cannot pass for a variant effect. The job order alternates per launch.
# Variants: sustained (the app's default, PREFER_SUSTAINED_SPEED + burst), lowpower, fast, burstoff (sustained, no burst).
# Usage: ANDROID_SERIAL=<ip:port> tools/android_nnapi_ablation.sh "sustained lowpower fast burstoff sustained …"
# FG_JOB=S2P2-r30p60-fg-async runs the variants with frameGenPipeline ASYNC (the NPU across the slot boundary).
# Uses the APK already installed (NO_INSTALL=1); set the phone up as for any energy session (on battery, brightness
# 0.227 via `cmd display set-brightness`, DND, background apps restricted) — tools/android_run.sh refuses a plugged-in phone.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ $# -eq 1 ] || { sed -n '2,9p' "$0"; exit 2; }
fgjob="${FG_JOB:-S2P2-r30p60-fg}"
n=0
for v in $1; do
  case "$v" in
    sustained) pref=sustained; burst=true ;;
    lowpower)  pref=lowpower;  burst=true ;;
    fast)      pref=fast;      burst=true ;;
    burstoff)  pref=sustained; burst=false ;;
    *) echo "unknown variant '$v'"; exit 2 ;;
  esac
  [ $((n % 2)) = 0 ] && suite=$fgjob,S2P2-r30p60 || suite=S2P2-r30p60,$fgjob
  n=$((n + 1))
  echo "=== $n: $v (preference $pref, burst $burst) $suite $(date -u +%H:%M:%S)"
  env NO_INSTALL=1 ENERGY=1 REPEATS=1 FG_PREFERENCE="$pref" FG_BURST="$burst" "$ROOT/tools/android_run.sh" "$suite"
done
echo "=== done $(date -u +%H:%M:%S) — judge with tools/energy_rule.py, then tools/aggregate.py --runs <ids>"
