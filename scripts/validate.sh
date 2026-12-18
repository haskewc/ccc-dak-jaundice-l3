#!/usr/bin/env bash
# Validate the generated FHIR resources with the HL7 FHIR validator (R4), in a Java container.
# Downloads validator_cli.jar 7.0.8 (~200 MB) once into .cache/. Writes check/VALIDATION.txt.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .cache
[ -f .cache/validator_cli.jar ] || curl -sSfL -o .cache/validator_cli.jar \
  https://github.com/hapifhir/org.hl7.fhir.core/releases/download/7.0.8/validator_cli.jar
docker run --rm -v "$PWD/.cache:/v:ro" -v "$PWD/output/fhir:/in:ro" eclipse-temurin:21-jre \
  java -jar /v/validator_cli.jar \
    /in/CodeSystem-dak-data-elements.json /in/Library-CCCYoungInfantJaundice.json \
    /in/PlanDefinition-CCCYoungInfantJaundice.json \
    -version 4.0.1 -ig /in/CodeSystem-dak-data-elements.json > .cache/validate.log 2>&1 || status=$?
grep -E "^FHIR Validation tool|^-- |^Success|^\*FAILURE|Error @|Warning @|Information @" .cache/validate.log \
  | sed -E 's/\(Git# [0-9a-f]+\)\. Built .*$//' > check/VALIDATION.txt
cat check/VALIDATION.txt
exit "${status:-0}"
