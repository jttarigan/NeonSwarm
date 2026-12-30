# F19: OS build and GPU driver per device, from the logs

Serves the revision plan of 2026-12-01, item F19 (Table 1 / Supplement A versions). Generated 2026-12-01 by `tools/f19_versions.py`
from the "device" block of every summary.json under `results/android/NeonSwarmResults/` and
`results/ios/NeonSwarmResults/` (simulator runs skipped). One row per device and distinct (OS, driver) pair.

**Result.**
- POCO X6 Pro: HyperOS `OS3.0.302.0.WNLIDXM` (osBuild BP2A.250605.031.A3, Android 16 / API 36, security patch
  2026-08-01), Mali-G615 MC6 driver 184553472, Vulkan 1.3, **identical in every logged job before and after the
  2026-11-11 factory reset** (2026-09-09 … 2026-12-01; the five earliest launches, 09-01 … 09-08, logged no OS build but
  the same driver). Confirms the plan.
- iPhone 12 (A14): iOS 26.6.1 in every paper run (2026-09-08 … 10-21); the 12-01 RE runs (N01/N02/N08) ran on iOS
  27.0.1 — a different OS from the paper's A14 data.
- iPhone 17 Pro Max (A19 Pro): iOS 26.6.2 (10-03 … 10-18). iPhone 15 Pro (A17 Pro): iOS 27.2.1 (11-13).
- Galaxy Tab S7+ (SM8250, Adreno 650 driver 2149539840, Vulkan 1.1): `T975XXS7DXH2`, Android 13, patch 2024-08-01.
- Galaxy Tab S6 Lite (Exynos 9611, Mali-G72 driver 159387648, Vulkan 1.1): `P615XXSAFYD1`, Android 13, patch 2025-04-01.
- Galaxy Z Fold 8 (SM8850, Adreno 840 driver 2150932499, Vulkan 1.4): `F971BXXS2AZH7`, Android 17 / API 37, patch 2026-08-05.
- iOS: the app logs only the iOS version (no build number); the Metal driver ships with iOS, so there is no separate
  driver version to report. `npu_probe.json` carries no device block (the probe's device is identified elsewhere).

All match the plan's F19 list (POCO, A14 26.6.1, A19 Pro 26.6.2, A17 Pro 27.2.1, Tab S7+, Tab S6 Lite, Fold 8).

| device | SoC / GPU | OS build (Android: osIncremental; iOS: version) | osBuild | Android / API | security patch | GPU (driver, API) | first run | last run | launches | jobs |
|---|---|---|---|---|---|---|---|---|---|---|
| Galaxy Tab S6 Lite | Exynos 9611 | P615XXSAFYD1 | TP1A.220624.014.P615XXSAFYD1 | 13 (API 33) | 2025-04-01 | Mali-G72 (driver 159387648, api 1.1) | 2026-10-14T13-46-33Z | 2026-10-14T14-14-24Z | 8 | 34 |
| Galaxy Tab S7+ | SM8250 | T975XXS7DXH2 | TP1A.220624.014.T975XXS7DXH2 | 13 (API 33) | 2024-08-01 | Adreno (TM) 650 (driver 2149539840, api 1.1) | 2026-10-02T12-03-36Z | 2026-10-16T01-24-26Z | 23 | 126 |
| Galaxy Z Fold 8 | SM8850 | F971BXXS2AZH7 | CP2A.260605.016.F971BXXS2AZH7 | 17 (API 37) | 2026-08-05 | Adreno (TM) 840 (driver 2150932499, api 1.4) | 2026-10-20T12-57-28Z | 2026-10-20T13-43-19Z | 2 | 13 |
| POCO X6 Pro | MT6897 | – | – | 16 (API 36) | – | Mali-G615 MC6 (driver 184553472, api 1.3) | 2026-09-01T05-38-54Z | 2026-09-08T05-57-55Z | 5 | 8 |
| POCO X6 Pro | MT6897 | OS3.0.302.0.WNLIDXM | BP2A.250605.031.A3 | 16 (API 36) | 2026-08-01 | Mali-G615 MC6 (driver 184553472, api 1.3) | 2026-09-09T11-18-51Z | 2026-12-01T07-17-57Z | 123 | 520 |
| iPhone 12 | Apple A14 GPU | iOS 26.6.1 | – | – | – | – | 2026-09-08T03-53-41 | 2026-10-21T06-40-52 | 49 | 227 |
| iPhone 12 | Apple A14 GPU | iOS 27.0.1 | – | – | – | – | 2026-12-01T06-15-32 | 2026-12-01T10-06-34 | 13 | 62 |
| iPhone 15 Pro | Apple A17 Pro GPU | iOS 27.2.1 | – | – | – | – | 2026-11-13T01-47-12 | 2026-11-13T07-27-11 | 7 | 32 |
| iPhone 17 Pro Max | Apple A19 Pro GPU | iOS 26.6.2 | – | – | – | – | 2026-10-03T16-47-32 | 2026-10-18T17-11-22 | 20 | 93 |

POCO X6 Pro across the 2026-11-11 factory reset (distinct (osIncremental, securityPatch, vulkanDevice) logged):
- pre-reset: ('OS3.0.302.0.WNLIDXM', '2026-08-01', 'Mali-G615 MC6 (driver 184553472, api 1.3)'); (None, None, 'Mali-G615 MC6 (driver 184553472, api 1.3)')
- post-reset: ('OS3.0.302.0.WNLIDXM', '2026-08-01', 'Mali-G615 MC6 (driver 184553472, api 1.3)')
- identical before and after (ignoring the early runs that logged no osIncremental): yes

npu_probe.json device fields: {"model": "conv3x3 stack (8\u2192Cmid\u2026\u21924) NHWC, random constant weights; fp16 (relaxed) or QUANT8_ASYMM with INT32 bias"}
