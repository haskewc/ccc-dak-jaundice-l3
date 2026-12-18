"""Generate CQL, a FHIR Library and a FHIR PlanDefinition from build/decision-table.json.

Outputs:
  output/cql/CCCYoungInfantJaundice.cql
  output/fhir/Library-CCCYoungInfantJaundice.json      (CQL, plus ELM if output/elm has it)
  output/fhir/PlanDefinition-CCCYoungInfantJaundice.json

Generation rules (one-to-one with the DAK table, so each line can be traced back to a cell):
  - one CQL definition per DAK rule row, named by the rule ID (e.g. "Rule CHE.DT.02.CL21");
    conditions in a row are joined with AND, the sheet scope ("<2 months") is ANDed in;
  - one CQL definition per output (classification or qualifier) = OR over the rows that produce it;
  - a missing input never fires a rule (null-safe "is true" tests);
  - output codes come from the data dictionary match on the label, not the code typed in the table
    (two typed codes are wrong; see build/source-findings.json).

Usage: python3 scripts/generate.py
"""
import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = json.loads((ROOT / "build/decision-table.json").read_text())

LIB_NAME = "CCCYoungInfantJaundice"
VERSION = "0.1.0"
# This project's own canonical base (not a WHO canonical; the DAK publishes no FHIR CodeSystem).
CANONICAL = "https://haskewc.github.io/ccc-dak-jaundice-l3"
CODESYSTEM = f"{CANONICAL}/CodeSystem/dak-data-elements"
BIRTH_TIME_EXT = "http://hl7.org/fhir/StructureDefinition/patient-birthTime"
OBS_STATUSES = "{'final', 'amended', 'corrected', 'preliminary'}"


def q(s):
    """CQL quoted identifier."""
    return '"' + s.replace('"', '\\"') + '"'


def sq(s):
    return "'" + s.replace("'", "\\'") + "'"


def code_name(code, display):
    return f"{code} {display}"


# ---------------------------------------------------------------- collect elements and codes

elements, answer_codes, output_codes = {}, {}, {}
for rule in TABLE["rules"]:
    for c in rule["conditions"]:
        if c["type"] in ("boolean", "coding"):
            elements[c["element"]] = {"label": c["elementLabel"], "type": c["type"]}
        if c["type"] == "coding":
            answer_codes[c["value"]["code"]] = c["value"]["display"]
    for o in rule["outputs"]:
        output_codes[o["code"]] = {"label": o["label"], "role": o["role"]}

AGE_UNITS = {"hours": "Age in hours", "days": "Age in days", "months": "Age in months"}


def age_expr(band):
    parts = []
    if "low" in band:
        lo = band["low"]
        parts.append(f'{q(AGE_UNITS[lo["unit"]])} {">=" if lo["inclusive"] else ">"} {lo["value"]}')
    if "high" in band:
        hi = band["high"]
        parts.append(f'{q(AGE_UNITS[hi["unit"]])} {"<=" if hi["inclusive"] else "<"} {hi["value"]}')
    return " and ".join(parts)


def cond_expr(c):
    if c["type"] == "age":
        return age_expr(c["band"])
    name = q(c["elementLabel"])
    if c["type"] == "boolean":
        return f"{name} is {'true' if c['value'] else 'false'}" if c["op"] == "=" else \
               f"not ({name} is {'true' if c['value'] else 'false'})"
    if c["type"] == "coding":
        test = f"{name} ~ {q(code_name(c['value']['code'], c['value']['display']))}"
        return test if c["op"] == "=" else f"not ({test})"
    raise ValueError(f"cannot generate condition {c}")


def rule_def(rid):
    return q(f"Rule {rid}")


def comment(text):
    return text.replace("*/", "* /").replace("\n", " ")


# ---------------------------------------------------------------- CQL

def build_cql():
    L = []
    L.append(f"/*\n  {TABLE['decisionId']} {TABLE['businessRule']} - {TABLE['source']['block']} block")
    L.append(f"  Generated from: {TABLE['source']['dak']}")
    L.append(f"    {TABLE['source']['file']} (sheet \"{TABLE['source']['sheet']}\")")
    L.append(f"    {TABLE['source']['dictionary']}")
    L.append(f"  Trigger: {TABLE['trigger']}")
    L.append("  Do not edit by hand: regenerate with scripts/generate.py.\n*/")
    L.append(f"library {LIB_NAME} version {sq(VERSION)}\n")
    L.append("using FHIR version '4.0.1'\n")
    L.append("include FHIRHelpers version '4.0.1' called FHIRHelpers\n")
    L.append(f"codesystem \"DAK data elements\": {sq(CODESYSTEM)}\n")
    for de, e in sorted(elements.items()):
        L.append(f'code {q(code_name(de, e["label"]))}: {sq(de)} from "DAK data elements" display {sq(e["label"])}')
    for code, disp in sorted(answer_codes.items()):
        L.append(f'code {q(code_name(code, disp))}: {sq(code)} from "DAK data elements" display {sq(disp)}')
    for code, o in sorted(output_codes.items()):
        L.append(f'code {q(code_name(code, o["label"]))}: {sq(code)} from "DAK data elements" display {sq(o["label"])}')
    L.append("\ncontext Patient\n")

    L.append("// ---- Age (DAK CHE.A.DE07, calculated from date of birth CHE.A.DE05 and time of birth CHE.A.DE06)")
    L.append("// Time of birth is carried in the FHIR patient-birthTime extension on Patient.birthDate.")
    L.append('define "Birth time":')
    L.append(f"  FHIRHelpers.ToDateTime(First(Patient.birthDate.extension E where E.url = {sq(BIRTH_TIME_EXT)} return E.value as FHIR.dateTime))\n")
    L.append("// Without a time of birth, age in hours is only known from day 2 on (a lower bound, enough for")
    L.append("// the DAK's 24-hour cut-off); on the day of birth and day 1 it stays null and hour-based rules cannot fire.")
    L.append('define "Age in hours":')
    L.append('  if "Birth time" is not null then hours between "Birth time" and Now()')
    L.append('  else if "Age in days" >= 2 then "Age in days" * 24')
    L.append("  else null\n")
    L.append("// Date arithmetic, as the DAK defines age (visit date - date of birth). AgeInDays() is not used:")
    L.append("// it compares a day-precision birth date with Now() and returns an uncertainty (e.g. 20..21 on day 21),")
    L.append("// so a '>= 21 days' test is null on the boundary day.")
    L.append('define "Age in days":\n  days between Patient.birthDate and Today()\n')
    L.append('define "Age in months":\n  months between Patient.birthDate and Today()\n')

    L.append("// ---- Inputs: the visit's observations, coded with DAK data element IDs")
    for de, e in sorted(elements.items()):
        cast = "FHIR.boolean" if e["type"] == "boolean" else "FHIR.CodeableConcept"
        conv = "ToBoolean" if e["type"] == "boolean" else "ToConcept"
        L.append(f"// {de} ({e['type']})")
        L.append(f"define {q(e['label'])}:")
        L.append(f"  FHIRHelpers.{conv}(First([Observation: {q(code_name(de, e['label']))}] O")
        L.append(f"    where O.status in {OBS_STATUSES}).value as {cast})\n")

    sc = TABLE["scope"]
    L.append(f"// ---- Sheet scope ({sc['cell']}: \"{sc['text']}\"), applied to every rule")
    L.append(f'define "In scope":\n  {age_expr(sc["band"])}\n')

    L.append("// ---- One definition per DAK rule row")
    for r in TABLE["rules"]:
        srcs = " AND ".join(f'{c["text"]}' + (f' [merged from {c["mergedFrom"]}]' if c.get("mergedFrom") else "")
                            for c in r["conditions"])
        outs = "; ".join(f'{o["role"]} {o["code"]} {o["label"]}' for o in r["outputs"])
        L.append(f"/* {r['id']} (row {r['row']}): {comment(srcs)}\n   -> {comment(outs)} */")
        L.append(f"define {rule_def(r['id'])}:")
        body = ['"In scope"'] + [cond_expr(c) for c in r["conditions"]]
        L.append("  " + "\n    and ".join(body) + "\n")

    L.append("// ---- One definition per output: true if any rule producing it fired")
    for code, o in sorted(output_codes.items()):
        rids = [r["id"] for r in TABLE["rules"] if any(x["code"] == code for x in r["outputs"])]
        L.append(f"// {o['role']} {code} {o['label']}: {', '.join(rids)}")
        L.append(f"define {q(o['label'])}:")
        L.append("  " + "\n    or ".join(f"{rule_def(rid)} is true" for rid in rids) + "\n")

    L.append("// ---- Summary, for the PlanDefinition and for tests")
    L.append('define "Classifications":')
    items = ",\n    ".join(f"if {q(o['label'])} then {q(code_name(c, o['label']))} else null"
                           for c, o in sorted(output_codes.items()))
    L.append(f"  ({{\n    {items}\n  }}) C where C is not null\n")
    L.append('define "Rules fired":')
    items = ",\n    ".join(f"if {rule_def(r['id'])} is true then {sq(r['id'])} else null" for r in TABLE["rules"])
    L.append(f"  ({{\n    {items}\n  }}) R where R is not null\n")
    return "\n".join(L)


# ---------------------------------------------------------------- FHIR resources

def narrative(*paras):
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = "".join(f"<p>{esc(p)}</p>" for p in paras)
    return {"status": "generated", "div": f'<div xmlns="http://www.w3.org/1999/xhtml">{body}</div>'}


def build_codesystem():
    concepts = [{"code": de, "display": e["label"]} for de, e in sorted(elements.items())]
    concepts += [{"code": c, "display": d} for c, d in sorted(answer_codes.items())]
    concepts += [{"code": c, "display": o["label"]} for c, o in sorted(output_codes.items())]
    return {
        "resourceType": "CodeSystem",
        "id": "dak-data-elements",
        "text": narrative("CCC DAK v1.0.0 data element IDs used by the young-infant jaundice logic: "
                          + "; ".join(f"{c['code']} {c['display']}" for c in concepts) + "."),
        "url": CODESYSTEM,
        "version": VERSION,
        "name": "CCCDAKDataElements",
        "title": "CCC DAK data elements (jaundice subset)",
        "status": "draft",
        "experimental": True,
        "description": "Data element IDs from the WHO CCC DAK v1.0.0 core data dictionary, limited to the "
                       "codes this jaundice logic uses. The DAK does not publish a FHIR CodeSystem.",
        "caseSensitive": True,
        "content": "fragment",
        "concept": concepts,
    }


def build_library(cql_text):
    content = [{"contentType": "text/cql", "data": base64.b64encode(cql_text.encode()).decode()}]
    elm = ROOT / f"output/elm/{LIB_NAME}.json"
    if elm.exists():
        content.append({"contentType": "application/elm+json",
                        "data": base64.b64encode(elm.read_bytes()).decode()})
    return {
        "resourceType": "Library",
        "id": LIB_NAME,
        "text": narrative(f"CQL library {LIB_NAME} {VERSION}: jaundice classification for young infants "
                          "(<2 months), generated from WHO CCC DAK v1.0.0 decision table CHE.DT.02, rules CL21-CL27.",
                          "Content: CQL source and compiled ELM."),
        "url": f"{CANONICAL}/Library/{LIB_NAME}",
        "version": VERSION,
        "name": LIB_NAME,
        "title": f"{TABLE['decisionId']} {TABLE['businessRule']} - jaundice",
        "status": "draft",
        "experimental": True,
        "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/library-type",
                             "code": "logic-library"}]},
        "description": "Jaundice classification for young infants (<2 months), generated from the "
                       "WHO CCC DAK v1.0.0 decision table CHE.DT.02, rules CL21-CL27.",
        "relatedArtifact": [
            {"type": "depends-on", "resource": "http://fhir.org/guides/cqf/common/Library/FHIRHelpers|4.0.1"},
            {"type": "derived-from", "display": "CCC DAK decision-support logic v1.0.0",
             "url": TABLE["source"]["file"]},
        ],
        "dataRequirement": [
            {"type": "Patient", "profile": ["http://hl7.org/fhir/StructureDefinition/Patient"]},
        ] + [
            {"type": "Observation", "codeFilter": [{"path": "code", "code": [
                {"system": CODESYSTEM, "code": de, "display": e["label"]}]}]}
            for de, e in sorted(elements.items())
        ],
        "content": content,
    }


def build_plandefinition():
    first = TABLE["rules"][0]
    actions = []
    for code, o in sorted(output_codes.items()):
        rules = [r for r in TABLE["rules"] if any(x["code"] == code for x in r["outputs"])]
        written = sorted({x["codeAsWritten"] for r in rules for x in r["outputs"] if x["code"] == code})
        a = {
            "id": re.sub(r"[^A-Za-z0-9\-.]", "-", code),
            "title": f"{'Qualifier' if o['role'] == 'qualifier' else 'Classification'}: {o['label']}",
            "description": f"{o['role'].capitalize()} {code} {o['label']} (DAK rules {', '.join(r['id'] for r in rules)}).",
            "textEquivalent": rules[0]["annotation"],
            "code": [{"coding": [{"system": CODESYSTEM, "code": code, "display": o["label"]}]}],
            "condition": [{"kind": "applicability", "expression": {
                "description": " OR ".join(r["id"] for r in rules),
                "language": "text/cql-identifier", "expression": o["label"]}}],
        }
        if written != [code]:
            a["description"] += f" The DAK table types this code as {', '.join(written)}; corrected from the data dictionary."
        if rules[0]["action"]:
            a["documentation"] = [{"type": "documentation", "display": rules[0]["action"],
                                   "url": rules[0]["reference"]}]
        actions.append(a)
    return {
        "resourceType": "PlanDefinition",
        "id": LIB_NAME,
        "text": narrative(f"ECA rule for {TABLE['decisionId']} {TABLE['businessRule']} (jaundice, rules CL21-CL27).",
                          "When the infant is under 2 months, show each classification whose CQL condition is true: "
                          + "; ".join(f"{c} {o['label']}" for c, o in sorted(output_codes.items())) + "."),
        "url": f"{CANONICAL}/PlanDefinition/{LIB_NAME}",
        "version": VERSION,
        "name": LIB_NAME,
        "title": f"{TABLE['decisionId']} {TABLE['businessRule']} - jaundice",
        "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/plan-definition-type",
                             "code": "eca-rule"}]},
        "status": "draft",
        "experimental": True,
        "description": f"Business rule: {TABLE['businessRule']}. Rules CL21-CL27 (jaundice) of {TABLE['decisionId']}.",
        "relatedArtifact": [{"type": "derived-from", "display": "CCC DAK decision-support logic v1.0.0",
                             "url": TABLE["source"]["file"]},
                            {"type": "citation", "url": first["reference"]}],
        "library": [f"{CANONICAL}/Library/{LIB_NAME}"],
        "action": [{
            "id": "classify-jaundice",
            "title": "Classify jaundice (young infant)",
            "description": f"Trigger: {TABLE['trigger']}",
            "trigger": [{"type": "named-event", "name": TABLE["trigger"]}],
            "condition": [{"kind": "applicability", "expression": {
                "description": TABLE["scope"]["text"],
                "language": "text/cql-identifier", "expression": "In scope"}}],
            "selectionBehavior": "any",
            "action": actions,
        }],
    }


def main():
    cql = build_cql()
    (ROOT / "output/cql").mkdir(parents=True, exist_ok=True)
    (ROOT / "output/fhir").mkdir(parents=True, exist_ok=True)
    (ROOT / f"output/cql/{LIB_NAME}.cql").write_text(cql)
    for res in (build_library(cql), build_plandefinition(), build_codesystem()):
        path = ROOT / f"output/fhir/{res['resourceType']}-{res['id']}.json"
        path.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote output/cql/{LIB_NAME}.cql ({cql.count(chr(10))} lines), Library, PlanDefinition, CodeSystem")


if __name__ == "__main__":
    main()
