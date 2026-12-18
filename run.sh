#!/usr/bin/env bash
# End to end: fetch sources, extract the DAK table, generate CQL/FHIR, compile, test, compare with the L3.
# Needs: python3, node >= 18, docker. See README.
set -euo pipefail
cd "$(dirname "$0")"

[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip -q install openpyxl==3.1.5; }
[ -d check/node_modules ] || (cd check && npm ci --silent --no-audit --no-fund)

if ! curl -s -o /dev/null http://127.0.0.1:18080/cql/translator; then
  docker run -d --rm --name cqlts -p 127.0.0.1:18080:8080 cqframework/cql-translation-service@sha256:11b1b14c6179c9e9a515ed0295e2394ecb93747076ce8e7ae89150c25ed679af >/dev/null
  until curl -s -o /dev/null -X POST -H 'Content-Type: application/cql' --data "library T version '1'" \
        http://127.0.0.1:18080/cql/translator; do sleep 2; done
fi

./scripts/fetch_sources.sh
curl -sSfL -o sources/FHIRHelpers-4.0.1.cql \
  https://raw.githubusercontent.com/cqframework/clinical_quality_language/v5.8.0/quick/src/main/resources/org/hl7/fhir/FHIRHelpers-4.0.1.cql

.venv/bin/python -I scripts/extract.py
python3 scripts/generate.py                       # CQL first (no ELM yet)
python3 scripts/compile.py output/elm output/cql/CCCYoungInfantJaundice.cql sources/FHIRHelpers-4.0.1.cql
python3 scripts/generate.py                       # again, to embed the ELM in the Library
python3 check/make_cases.py
node check/run_cql.mjs
python3 check/compare.py

# L3: compile the published CQL (expected to fail; output kept for the comparison) and score its logic
python3 scripts/compile.py compare/l3-elm sources/l3/cql/Cccb23classificationm.cql \
  sources/l3/cql/{Cccbase,Cccobservation,Cccvalueset,Ccczscore,Ccccombineddataelements,anthrobase,WHOCommon,FHIRCommon,WeightForAge,WeightForHeight,WeightForLength}.cql \
  sources/FHIRHelpers-4.0.1.cql > compare/l3-compile.txt || true
python3 compare/l3_reading.py
