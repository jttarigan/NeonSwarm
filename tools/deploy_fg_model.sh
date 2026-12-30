#!/bin/bash
# Deploys an exported frame-generation run to the apps:  tools/deploy_fg_model.sh [run]   (default: pilot)
#
# Copies training/runs/<run>/fusion_core.{mlpackage,json,bin,md} + fusion_core_testvec.bin into models/fg/,
# the one place both apps bundle the model from (iOS: synchronized Xcode group "models" → fusion_core.mlmodelc;
# Android: APK assets fg/fusion_core.json + .bin). Re-run `python -m nsfg.export --run runs/<run>` first if the
# run has no export yet. models/fg/fusion_core_source.json records which run and export the apps carry.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="${1:-pilot}"
SRC="$ROOT/training/runs/$RUN"
DST="$ROOT/models/fg"
for f in fusion_core.mlpackage fusion_core.json fusion_core.bin fusion_core.md fusion_core_testvec.bin; do
    [ -e "$SRC/$f" ] || { echo "missing $SRC/$f — run: (cd training && .venv/bin/python -m nsfg.export --run runs/$RUN)" >&2; exit 1; }
done
grep -q '"contract"' "$SRC/fusion_core.json" || { echo "$SRC/fusion_core.json has no \"contract\" block — re-export with the current nsfg.export" >&2; exit 1; }
rm -rf "$DST"; mkdir -p "$DST"
cp -R "$SRC/fusion_core.mlpackage" "$DST/"
cp "$SRC/fusion_core.json" "$SRC/fusion_core.bin" "$SRC/fusion_core.md" "$SRC/fusion_core_testvec.bin" "$DST/"
# Other frame sizes (nsfg.export --w/--h, heavy scenes at native resolution): iOS needs each size's Core ML model + its
# manifest; Android builds its NNAPI graph for any size from fusion_core.json/.bin, so nothing else ships there.
for p in "$SRC"/fusion_core_*x*.mlpackage; do
    [ -e "$p" ] || continue
    s="$(basename "$p" .mlpackage)"; cp -R "$p" "$DST/"; cp "$SRC/$s.json" "$DST/"
    echo "  + $s (iOS)"
done
# The commit of the export the apps carry (json = NNAPI, mlpackage = Core ML); "uncommitted" if either differs from it.
SHA="$(git -C "$ROOT" log -1 --format=%h -- "training/runs/$RUN/fusion_core.json" "training/runs/$RUN/fusion_core.mlpackage" 2>/dev/null || true)"
[ -z "$(git -C "$ROOT" status --porcelain -- "training/runs/$RUN/fusion_core.json" "training/runs/$RUN/fusion_core.mlpackage" 2>/dev/null)" ] || SHA=""
BIN_SHA256="$(shasum -a 256 "$DST/fusion_core.bin" | cut -d' ' -f1)"
cat > "$DST/fusion_core_source.json" <<EOF
{
  "run": "$RUN",
  "exportCommit": "${SHA:-uncommitted}",
  "deployedAtUtc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "weightsSha256": "$BIN_SHA256"
}
EOF
echo "deployed training/runs/$RUN → models/fg/ ($(du -sh "$DST" | cut -f1)); rebuild the apps to ship it"
