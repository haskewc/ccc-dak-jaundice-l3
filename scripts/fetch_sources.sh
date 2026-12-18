#!/usr/bin/env bash
# Download the public sources this repo works from, pinned by version and checksum.
#   - CCC DAK v1.0.0 (L2): decision-support logic and core data dictionary, from smart.who.int
#   - CCC FHIR IG CI build (L3): package.tgz and qa.txt, from worldhealthorganization.github.io
#   - CCC FHIR IG source (L3 CQL as authored), from GitHub at a pinned commit
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p sources/dak sources/l3

DAK=https://smart.who.int/dak-ccc/v1.0.0
fetch() { curl -sSfL -o "$2" "$1"; }

fetch "$DAK/CCC%20DAK_decision-support%20logic.xlsx" "sources/dak/decision-support-logic.xlsx"
fetch "$DAK/CCC%20DAK_core%20data%20dictionary.xlsx"  "sources/dak/core-data-dictionary.xlsx"

IG=https://worldhealthorganization.github.io/smart-ccc
fetch "$IG/package.tgz" sources/l3/package.tgz
fetch "$IG/qa.txt"      sources/l3/qa.txt
rm -rf sources/l3/package && mkdir -p sources/l3/package
tar -xzf sources/l3/package.tgz -C sources/l3/package --strip-components=1

# L3 CQL as authored (the published Library resources carry no CQL; see README)
L3_COMMIT=73cfeb55d91d60f93851781e94a45ce80bf4979a
RAW=https://raw.githubusercontent.com/WorldHealthOrganization/smart-ccc/$L3_COMMIT/input/cql
mkdir -p sources/l3/cql
for lib in Cccb23classificationm Cccbase Cccobservation Cccvalueset Ccczscore Ccccombineddataelements \
           anthrobase WHOCommon FHIRCommon WeightForAge WeightForHeight WeightForLength; do
  fetch "$RAW/$lib.cql" "sources/l3/cql/$lib.cql" || echo "missing upstream: $lib.cql"
done

# The DAK files are checksum-pinned: a silent upstream change should stop the pipeline.
shasum -a 256 -c <<'EOF'
c8b59dd68144f8e4d33b85a8ee75d1ae389ce507ed1725ad9af416787b23a389  sources/dak/decision-support-logic.xlsx
b3a318d0735ff2089aaea62e08913b73c236a03901b9e2ccb6976b3e8ca8e225  sources/dak/core-data-dictionary.xlsx
EOF
echo "IG CI build date: $(python3 -c "import json;print(json.load(open('sources/l3/package/package.json')).get('date','?'))")"
