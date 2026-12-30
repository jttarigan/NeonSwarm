# Data

| File | Content |
|---|---|
| `jobs.csv` | one row per benchmark job, 1326 rows; input of `tools/reproduce_tables.py` |
| `summaries/<platform>/NeonSwarmResults/<run id>/<job>/summary.json` | the summary the app wrote for that job |
| `summaries/rejected_runs.tsv` | launches rejected as measurements, with the reason |
| `quality/table8_pilot_sums.json` | squared-error sums and pixel counts per test sequence, region and method |
| `quality/diagnose_born_regen.json` | the diagnosis of newly appeared pixels |
| `quality/heavy_20261224/` | quality with bloom, lights and the light loop on (2026-12-24): per capture (`CAP-<content>-<motion>-<seed>-<warm-up>-<load>.json`; load E0 = no effects, E3, H128/H192/H256 = E4 with that many lights per pixel) the error sums, PSNR and SSIM per region and method; `summary.txt` = the pooled table. The rule was fixed before the captures: the network keeps its lead over warp + blend if it is at least 1 dB over all triplets and positive in each of the five sequences |
| `analysis/` | derived tables of the analysis scripts; `f17_ssim.json` = SSIM per region |
| `policy/` | cost tables of the policy replay |

`jobs.csv` was computed from the per-frame logs and clock traces, which are not released. A run id is the UTC start time of one app launch.
An empty cell means the value was not measured or does not apply. Use rows with `status` = ok. Late = an interval longer than 1.5 present
periods. Clock columns exist only for launches with a clock trace, power only for battery launches.

## Columns of jobs.csv

| Column | Meaning |
|---|---|
| `run_id` | launch id = UTC start time (one process start of the app) |
| `job` | job folder in the launch: position-test |
| `platform` | android or ios |
| `device` | device model |
| `soc` | system on chip |
| `os` | OS version |
| `build` | source commit of the app (first 7 characters; + = uncommitted changes) |
| `status` | ok, rejected (whole launch), excluded (this job), warm-up (throw-away first job) or simulator |
| `reason` | why a launch or job is rejected or excluded |
| `reported` | table = behind a cell of a table that tools/reproduce_tables.py prints; text = its launch is cited elsewhere in the study; no = other summarised job |
| `tables` | those tables |
| `content` | enemy and particle preset, S0P0 to S3P3 |
| `motion` | motion preset |
| `effects` | render-cost preset E0 to E4 |
| `k` | light-loop length (lights per pixel); empty when it changes on a schedule |
| `k_schedule` | light-loop schedule, seconds:k, repeated |
| `render_w` | render width, px |
| `render_h` | render height, px |
| `render_hz` | render rate |
| `present_hz` | present rate |
| `mode` | native (every frame rendered), repeat (each rendered frame shown twice), fg (frame generation) or schedule (modes alternate) |
| `generator` | fusion (trained network), blend (two-frame average) or metalfx |
| `pipeline` | SERIAL, ASYNC or ASYNC2, for fg |
| `variant` | copies-only (buffers move, no NPU call), model-loaded (repeat with the network loaded but idle), generator-unavailable, profiled (per-pass timing, inflates GPU time), dump (frames were written out) |
| `nnapi_preference` | NNAPI execution preference (Android) |
| `nnapi_burst` | NNAPI burst object used (1/0) |
| `coreml_units` | Core ML compute units (iOS) |
| `power_source` | battery or charger at job start |
| `panel_hz` | active panel refresh rate |
| `brightness` | screen brightness 0 to 1 |
| `brightness_auto` | automatic brightness on (1/0) |
| `thermal_max` | highest OS thermal status during the measurement |
| `energy_session` | launch run under the energy protocol (1/0) |
| `idle_check` | idle-power check before the launch: clean, not clean or none |
| `late_signal` | presented = display timestamps (iOS); callback = frame-loop interval (Android) |
| `late_count` | intervals longer than 1.5 present periods |
| `late_n` | intervals judged |
| `late_pct` | late share, % |
| `long_callbacks` | frame-loop intervals longer than 1.5 periods (equals late_count on Android) |
| `longest_late_run` | longest run of consecutive late intervals |
| `sim_speed` | simulated seconds per wall second (1 = real time) |
| `frames` | presented frames in the measure phase |
| `wall_s` | length of the measure phase |
| `interval_mean_ms` | mean frame interval (wall time / frames) |
| `interval_p50_ms` | median interval, on late_signal |
| `interval_p99_ms` | 99th percentile, on late_signal |
| `presented_mean_ms` | mean interval between display timestamps (iOS) |
| `callback_mean_ms` | mean frame-loop interval |
| `callback_p99_ms` | 99th percentile of the frame-loop interval |
| `gpu_frame_p50_ms` | median GPU time of the draw that renders a frame (native: the frame) |
| `gpu_pair_p50_ms` | median GPU time per rendered frame including the draws until the next one (fg: per pair) |
| `gpu_mean_ms` | mean GPU time per presented frame |
| `npu_p50_ms` | median inference time per generated frame |
| `npu_p99_ms` | 99th percentile |
| `npu_max_ms` | maximum |
| `gpu_clock_mean_mhz` | time-weighted mean GPU clock (only launches with a clock trace) |
| `gpu_clock_p50_mhz` | time-weighted median GPU clock |
| `gpu_clock_ceiling_mhz` | highest clock step held for at least 1 % of the job |
| `clock_740_pct` | share of the job at 740 MHz |
| `clock_601_pct` | at 601 MHz |
| `clock_265_pct` | at 265 MHz (floor) |
| `clock_changes` | clock changes in the trace during the job |
| `power_w` | time-weighted mean whole-device battery power (battery jobs with power data) |
| `power_rule_w` | the same without the workload units the burst rule drops |
| `energy_mj` | energy per submitted frame, burst rule not applied |
| `energy_rule_mj` | energy per submitted frame after the burst rule; empty when the rule drops the job |
| `burst_units` | constant-workload units dropped by the burst rule / units |
| `launch_burst_rule` | launch-level burst rule on energy sessions: ok, or the test that failed |
| `battery_start_pct` | battery level at the start |
| `battery_end_pct` | at the end |
| `battery_temp_start_c` | battery temperature at the first measured frame |
| `battery_temp_max_c` | highest |
| `battery_temp_end_c` | last |
| `event_hash` | hash of all gameplay events; equal for equal content |
