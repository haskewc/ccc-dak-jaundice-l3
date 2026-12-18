#!/usr/bin/env bash
# End to end, for every table in tables.json: fetch sources, extract, generate CQL/FHIR, compile, test the
# CQL directly, run every test case through PlanDefinition/$apply on a FHIR server, compare with the L3,
# and build the data the interactive page (docs/) reads. Needs: python3, node >= 18, docker. See README.
set -euo pipefail
cd "$(dirname "$0")"
KEYS=$(python3 -c "import json;print(' '.join(t['key'] for t in json.load(open('tables.json'))))")

[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip -q install openpyxl==3.1.5; }
[ -d check/node_modules ] || (cd check && npm ci --silent --no-audit --no-fund)

if ! curl -s -o /dev/null http://127.0.0.1:18080/cql/translator; then
  docker run -d --rm --name cqlts -p 127.0.0.1:18080:8080 \
    cqframework/cql-translation-service@sha256:11b1b14c6179c9e9a515ed0295e2394ecb93747076ce8e7ae89150c25ed679af >/dev/null
  until curl -s -o /dev/null -X POST -H 'Content-Type: application/cql' --data "library T version '1'" \
        http://127.0.0.1:18080/cql/translator; do sleep 2; done
fi
if ! curl -sf -o /dev/null http://127.0.0.1:18090/fhir/metadata; then
  docker run -d --rm --name hapi -p 127.0.0.1:18090:8080 -e hapi.fhir.cr.enabled=true -e hapi.fhir.fhir_version=R4 \
    hapiproject/hapi@sha256:0ff86aac4c7bd13a1ee226444a70263bb46ed1c28ef543c30a44f865b80ca04e >/dev/null
fi

./scripts/fetch_sources.sh
curl -sSfL -o sources/FHIRHelpers-4.0.1.cql \
  https://raw.githubusercontent.com/cqframework/clinical_quality_language/v5.8.0/quick/src/main/resources/org/hl7/fhir/FHIRHelpers-4.0.1.cql

.venv/bin/python -I scripts/extract.py
.venv/bin/python -I scripts/generate.py                       # CQL first (no ELM yet)
for lib in $(python3 -c "import json;print(' '.join(t['library'] for t in json.load(open('tables.json'))))"); do
  python3 scripts/compile.py output/elm output/cql/$lib.cql sources/FHIRHelpers-4.0.1.cql
done
.venv/bin/python -I scripts/generate.py                       # again, to embed the ELM in each Library
python3 check/make_cases.py
for k in $KEYS; do node check/run_cql.mjs $k; python3 check/compare.py $k; done

until curl -sf -o /dev/null http://127.0.0.1:18090/fhir/metadata; do sleep 5; done
python3 check/apply.py

# L3 (jaundice only): compile the published CQL (expected to fail; output kept) and score its logic
python3 scripts/compile.py compare/l3-elm sources/l3/cql/Cccb23classificationm.cql \
  sources/l3/cql/{Cccbase,Cccobservation,Cccvalueset,Ccczscore,Ccccombineddataelements,anthrobase,WHOCommon,FHIRCommon,WeightForAge,WeightForHeight,WeightForLength}.cql \
  sources/FHIRHelpers-4.0.1.cql > compare/l3-compile.txt || true
python3 compare/l3_reading.py

python3 scripts/build_site.py
# the CQL engine for the emulator page: the same cql-execution/cql-exec-fhir the tests use, bundled for the browser
(cd check && npx esbuild engine-entry.cjs --bundle --minify --platform=browser --format=iife --alias:fs=./empty.cjs \
  --alias:timers=timers-browserify --alias:stream=stream-browserify --inject:./node-globals.js --log-level=warning \
  --outfile=../docs/vendor/cql-engine.js)
