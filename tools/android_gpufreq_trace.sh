#!/bin/bash
# GPU-clock trace around an Android suite, no root: Perfetto's ftrace event power/gpu_frequency is readable unrooted
# on the Poco (HyperOS / Android 16, 2026-10-05) while every sysfs clock node is permission-denied
# (/sys/class/devfreq/13000000.mali/cur_freq, /sys/kernel/ged/hal/*; the Tab's kgsl gpuclk too). Starts a background
# trace on the phone, runs tools/android_run.sh with the given suite and environment (NO_INSTALL, APP_ARGS, REPEATS,
# PRIMER, …), stops the trace when the suite exits, pulls it to results/android/perfetto/gpufreq_<first new runId>.pftrace
# and writes the time-weighted GPU clock per job (tools/gpufreq_by_job.py) to <run>/gpufreq.txt of every new run.
# The trace costs nothing measurable (2026-10-05: profile identical to an untraced run within 0.1 ms). The DRAM clock is
# NOT in it (no devfreq event reaches ftrace on the Poco). trace_processor is fetched into build/perfetto/ on first use
# (get.perfetto.dev wrapper; it downloads the native binary on its first run, ~50 MB).
# Usage: ANDROID_SERIAL=<ip:port> [NO_INSTALL=1 APP_ARGS=…] tools/android_gpufreq_trace.sh <suite>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ $# -eq 1 ] || { sed -n '2,11p' "$0"; exit 2; }
ADB="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb"
TP="${TRACE_PROCESSOR:-$ROOT/build/perfetto/trace_processor}"
if [ ! -x "$TP" ]; then mkdir -p "$(dirname "$TP")"; curl -sSL -o "$TP" https://get.perfetto.dev/trace_processor; chmod +x "$TP"; fi
OUT="$ROOT/results/android/NeonSwarmResults"; mkdir -p "$OUT" "$ROOT/results/android/perfetto"
TMP="$(mktemp -d -t neonswarm-gpufreq)"
ls "$OUT" > "$TMP/before.txt" 2>/dev/null || true
# CC-20261128-2 M4: one trace file per launch on the phone; removed only after it was pulled (a failed pull keeps it)
DEV_TRACE=/data/misc/perfetto-traces/neonswarm_gpufreq_$(date -u +%Y%m%dT%H%M%SZ).pftrace
# duration_ms is only the safety net; the trace is stopped by SIGTERM when the suite exits. write_into_file keeps the
# data on the phone if the host dies mid-run. `--background` prints the perfetto pid — that is the process we stop.
# FRAMETIMELINE=1 (KS R4, 2026-11-24): also record SurfaceFlinger's FrameTimeline (expected/actual present per frame of
# our layer) so Android pacing can be checked at the display, not only at the app's callbacks. Bigger buffer with it.
FT_SRC=""; BUF_KB=65536
if [ "${FRAMETIMELINE:-0}" = 1 ]; then FT_SRC='data_sources { config { name: "android.surfaceflinger.frametimeline" } }'; BUF_KB=262144; fi
PID=$(printf '%s\n' "buffers { size_kb: $BUF_KB fill_policy: DISCARD }" \
  'data_sources { config { name: "linux.ftrace" ftrace_config { ftrace_events: "power/gpu_frequency" ftrace_events: "power/cpu_frequency" atrace_categories: "freq" } } }' \
  "$FT_SRC" 'write_into_file: true' 'file_write_period_ms: 2500' 'duration_ms: 7200000' \
  | "$ADB" shell perfetto --txt -c - --background -o "$DEV_TRACE" | tr -d '\r' | tail -1)
[[ "$PID" =~ ^[0-9]+$ ]] || { echo "perfetto did not start: $PID"; exit 1; }
echo "perfetto pid $PID — trace started $(date -u +%H:%M:%SZ)"
STOPPED=0
stop_trace() {
  [ "$STOPPED" = 1 ] && return 0; STOPPED=1
  "$ADB" shell kill -TERM "$PID" 2>/dev/null || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do "$ADB" shell pidof perfetto 2>/dev/null | tr -d '\r' | grep -qw "$PID" || break; sleep 1; done
}
# CC-20261128-1 M1: any exit or signal stops the phone's trace (it would otherwise run for 2 h)
trap 'stop_trace; rm -rf "$TMP"' EXIT; trap 'exit 130' INT TERM
"$ROOT/tools/android_run.sh" "$1" || { RRC=$?; echo "suite failed (rc $RRC) — stopping the trace"; stop_trace; exit $RRC; }
stop_trace
NEW=$(ls "$OUT" | grep -E '^20' | grep -vxF -f "$TMP/before.txt" || true)
[ -n "$NEW" ] || { echo "no new run was pulled — trace left on the phone at $DEV_TRACE"; exit 1; }
TRACE="$ROOT/results/android/perfetto/gpufreq_$(echo "$NEW" | head -1).pftrace"
# CC M3: a Wi-Fi pull can stall; 3 tries of 300 s, and a failed pull keeps the (already pulled) run valid
for try in 1 2 3; do
  perl -e 'alarm shift; exec @ARGV' 300 "$ADB" pull "$DEV_TRACE" "$TRACE" </dev/null >/dev/null && break
  echo "trace pull failed or stalled (try $try/3)"; rm -f "$TRACE"
done
[ -s "$TRACE" ] || { echo "TRACE NOT PULLED: left on the phone at $DEV_TRACE; clock analysis skipped"; exit 0; }
"$ADB" shell rm -f "$DEV_TRACE" || true
for RID in $NEW; do   # the run is already pulled — a device without the gpufreq event must not fail the suite
  TRACE_PROCESSOR="$TP" python3 "$ROOT/tools/gpufreq_by_job.py" "$TRACE" "$OUT/$RID" 2>&1 | tee "$OUT/$RID/gpufreq.txt" \
    || echo "gpufreq analysis failed for $RID (see $OUT/$RID/gpufreq.txt); the trace is kept"
done
if [ "${FRAMETIMELINE:-0}" = 1 ]; then   # KS R4: display-level pacing beside the callbacks, per job of every new run
  TRACE_PROCESSOR="$TP" python3 "$ROOT/tools/frametimeline_by_job.py" "$TRACE" $(for RID in $NEW; do echo "$OUT/$RID"; done) 2>&1 \
    | tee "$ROOT/results/android/perfetto/frametimeline_$(echo "$NEW" | head -1).txt" || echo "frametimeline analysis failed; the trace is kept"
  # CC M4: display evenness in time order, with coverage (protocol AS05)
  TRACE_PROCESSOR="$TP" python3 "$ROOT/tools/display_evenness.py" "$TRACE" $(for RID in $NEW; do echo "$OUT/$RID"; done) 2>&1 \
    | tee "$ROOT/results/android/perfetto/evenness_$(echo "$NEW" | head -1).txt" || echo "evenness analysis failed; the trace is kept"
fi
echo "trace: $TRACE"
