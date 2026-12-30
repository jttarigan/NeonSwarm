# W1-W5 repeat on x6p: rules fixed before any repeat data (2026-12-03 12:03 WIB)
Written after the first W set was seen (original runs 2026-12-03T03-21-37Z ... 04-27-55Z and the idle-check comparison in
PROTOCOL_POCO_20261203.md Deviations), before any repeat launch exists. The author's yes to the repeat and to the slot is still open.
Frozen-protocol status: idle check is logged, not a gate, and mode - control is paired in the launch, so by the frozen rules
the originals stand. None is dropped. The repeat is an addition, not a correction of any value.

1. **Design:** all 15 W launches again (W2 W3 W1 W4 W5 in three rounds, ROT as slot 1, so no mixed session; W2:0 included),
   same binary, scripts (plus the front-app gate below, CC delta) and 60-s idle check; the other app closed, phone on the home screen.
   Replacements as the protocol (failed or burst-rejected, once, at the end). An idle check that is not clean = that launch
   is replaced once at the end; still not clean after that = kept, flagged, and the repeat set then does not qualify below.
2. **Primary set for the paper:** the repeat set if all 15 launches (after replacements) have a clean idle check.
   Otherwise the original set stays primary (frozen rules) and the repeat is the sensitivity check. No mixing of launches
   across sets in one cell, whichever is primary. Decided from idle checks only, before any power value is compared.
3. **The other set** goes in the supplement: same table, same columns, its idle flags, with and without its burst-rejected
   launches. The paper states both exist and why (another app in front during the originals).
4. **Metric of agreement:** whole-device power, mode - control paired within launch, per (W block, mode): the [min, max] over
   launches of each set. Also the LOW_POWER usable verdict (late <= 1 %, speed >= 0.99), which is not an energy quantity.
   **Agree** = the two ranges overlap, the two medians differ by < 0.10 W, and the medians have the same sign (the sign test
   is skipped when both medians are within +-0.06 W of zero, the original control spread: 1.22-1.28 W). **Disagree** = any
   fails. 0.10 W is a round figure a little under twice that control spread; it was picked knowing the original values (per-launch
   job medians, 12:01 WIB) and is fixed from here on. For modes whose whole effect is under 0.10 W (e.g. copies, W1) the
   range test decides in practice: the paper claims no difference there that is not above the control spread.
5. **If they disagree on a cell:** the primary set's number is in the main table, the supplement shows both, the text states
   the gap in watts, and any sentence in the paper that relies on the cell is written so both sets support it, or removed.
   No third set, no pooling, no dropping of the disagreeing launches.
6. **Not affected:** PAIR / PRES / SWEEP / PAIRFT (pacing and GPU data; the idle flag is recorded only), SA / SLA / SLA2 run
   once in slot 2 on the same clean-phone terms, not repeated.
