"""Summarise Neural Engine activity from an Instruments trace. Copied from Beatflow (tools/device/ane_intervals.py,
2973917) on 2026-10-13; NeonSwarm addition: prediction labels that don't follow the <name>_fp16 pattern are listed too.
Driven by tools/ios_ane_trace.sh.

    xcrun xctrace export --input ne.trace \
        --xpath '/trace-toc/run[@number="1"]/data/table[@schema="ane-hw-intervals"]' > ne_ane.xml
    python ane_intervals.py ne_ane.xml

Rows are labelled "<model>_<program> Load: …", "<model>_<program> Prediction", "Neural Engine Compile …"
or "Neural Engine Prediction". The A14 compiled the decoder into numbered programs (b2_fp16_0 … b2_fp16_54);
the A19 Pro compiles one program (b2_fp16_main__Op2_AneInference) and dispatches it several times per call.
A model call is a run of consecutive predictions of that model, so both cases count the same way.
Prints totals per kind and, per model, the programs, the calls, the Neural Engine dispatches per call
and the Neural Engine busy time per call.
"""

import collections
import re
import sys
import xml.etree.ElementTree as ET


def rows(path):
    ids = {}

    def value(el):
        if "ref" in el.attrib:
            return ids[el.attrib["ref"]]
        for c in el.iter():
            if "id" in c.attrib and c.attrib["id"] not in ids:
                ids[c.attrib["id"]] = (c.attrib.get("fmt", c.text), c.text)
        return ids.get(el.attrib.get("id"), (el.attrib.get("fmt", el.text), el.text))

    for row in ET.parse(path).getroot().iter("row"):
        cells = list(row)
        yield int(value(cells[0])[1]), int(value(cells[1])[1]), value(cells[4])[0]


def main():
    data = list(rows(sys.argv[1]))
    kinds = collections.defaultdict(lambda: [0, 0])
    programs = collections.defaultdict(set)
    calls = collections.defaultdict(list)  # model -> [[dispatches, busy ns], …]
    previous = None
    for _, duration, label in sorted(data):
        kind = "Compile" if "Compile" in label else "Load" if "Load" in label else "Prediction"
        kinds[kind][0] += 1
        kinds[kind][1] += duration
        m = re.match(r"(\S+?_fp(?:16|32))_(\S+) Prediction", label)
        if m:
            model = m.group(1)
            programs[model].add(m.group(2))
            if model != previous:
                calls[model].append([0, 0])
            calls[model][-1][0] += 1
            calls[model][-1][1] += duration
            previous = model
    print("Neural Engine events:")
    for kind, (n, d) in kinds.items():
        print(f"  {kind:10s} n={n:5d} total={d / 1e6:10.1f} ms")
    for model, model_calls in sorted(calls.items()):
        dispatches = sorted({n for n, _ in model_calls})
        busy = [d / 1e6 for _, d in model_calls]
        print(f"  {model}: {len(programs[model])} program(s), {len(model_calls)} calls, "
              f"{'/'.join(map(str, dispatches))} dispatches per call, Neural Engine busy per call "
              f"mean {sum(busy) / len(busy):.1f} ms (min {min(busy):.1f}, max {max(busy):.1f})")
    other = collections.Counter(label for _, _, label in data if "Prediction" in label and label != "Neural Engine Prediction"
                                and not re.match(r"\S+?_fp(?:16|32)_\S+ Prediction", label))
    for label, n in other.most_common(10):   # a model whose name doesn't end in _fp16/_fp32 (e.g. our fusion core)
        print(f"  prediction label {label!r}: n={n}")
    unnamed = [d for _, d, label in data if label == "Neural Engine Prediction"]
    if unnamed:
        print(f"  unnamed 'Neural Engine Prediction': n={len(unnamed)}, mean {sum(unnamed) / len(unnamed) / 1e6:.2f} ms")


if __name__ == "__main__":
    main()
