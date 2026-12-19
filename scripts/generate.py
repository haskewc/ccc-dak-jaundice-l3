"""Generate CQL, FHIR Libraries, PlanDefinitions and one CodeSystem from build/<key>/decision-table.json.

Outputs (for each table in tables.json):
  output/cql/<Library>.cql
  output/fhir/Library-<Library>.json          (CQL, plus ELM if output/elm has it)
  output/fhir/PlanDefinition-<Library>.json
  output/fhir/Questionnaire-<Library>.json    (the consultation form, from the DAK data dictionary)
and, shared by all tables:
  output/fhir/CodeSystem-dak-data-elements.json

Generation rules (one-to-one with the DAK table, so each line can be traced back to a cell):
  - one CQL definition per DAK rule row, named "Rule <rule ID>"; conditions in a row are joined with
    AND, and the sheet's age scope is ANDed in;
  - one CQL definition per output (classification or qualifier) = OR over the rows that produce it;
  - "Classification" != "X" becomes `not "X"` (X is another output of the same block);
  - a missing input never fires a rule (null-safe "is true" tests);
  - output codes come from the data dictionary match on the label, not the code typed in the table.

Usage: python3 scripts/generate.py
"""
import base64
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import questionnaire as Q  # noqa: E402
import terminology as TERM  # noqa: E402

TERMS = TERM.load()

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "tables.json").read_text())

VERSION = "0.1.0"
# This project's own canonical base (not a WHO canonical; the DAK publishes no FHIR CodeSystem).
CANONICAL = "https://haskewc.github.io/ccc-dak-jaundice-l3"
CODESYSTEM = f"{CANONICAL}/CodeSystem/dak-data-elements"
BIRTH_TIME_EXT = "http://hl7.org/fhir/StructureDefinition/patient-birthTime"
OBS_STATUSES = "{'final', 'amended', 'corrected', 'preliminary'}"
AGE_UNITS = {"hours": "Age in hours", "days": "Age in days", "months": "Age in months"}


def q(s):
    """CQL quoted identifier."""
    return '"' + s.replace('"', '\\"') + '"'


def sq(s):
    return "'" + s.replace("'", "\\'") + "'"


def code_name(code, display):
    return f"{code} {display}"


def rule_def(rid):
    return q(f"Rule {rid}")


def comment(text):
    return text.replace("*/", "* /").replace("\n", " ")


def rule_range(table):
    ids = [r["id"].split(".")[-1] for r in table["rules"]]
    return f"{ids[0]}-{ids[-1]}"


def collect(table):
    """Elements (inputs), answer codes and outputs used by one table."""
    elements, answers, outputs = {}, {}, {}
    for rule in table["rules"]:
        for c in rule["conditions"]:
            if c["type"] in ("boolean", "coding", "option"):
                elements[c["element"]] = {"label": c["elementLabel"], "type": c["type"]}
            if c["type"] in ("coding", "option"):
                answers[c["value"]["code"]] = c["value"]["display"]
        for o in rule["outputs"]:
            outputs[o["code"]] = {"label": o["label"], "role": o["role"]}
    clash = {e["label"] for e in elements.values()} & {o["label"] for o in outputs.values()}
    if clash:
        raise SystemExit(f"output label equals an input label: {clash}")
    return elements, answers, outputs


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
    t = c["type"]
    if t == "age":
        return age_expr(c["band"])
    if t == "exclusion":
        return f"not {q(c['value'])}"
    name = q(c["elementLabel"])
    if t == "boolean":
        test = f"{name} is {'true' if c['value'] else 'false'}"
    elif t == "coding":
        test = f"{name} ~ {q(code_name(c['value']['code'], c['value']['display']))}"
    elif t == "option":
        test = f"exists ({name} A where A ~ {q(code_name(c['value']['code'], c['value']['display']))})"
    else:
        raise ValueError(f"cannot generate condition {c}")
    return test if c["op"] == "=" else f"not ({test})"


# ---------------------------------------------------------------- CQL

def build_cql(table):
    elements, answers, outputs = collect(table)
    L = [f"/*\n  {table['decisionId']} {table['businessRule']} - {table['source']['block']} block "
         f"(rules {rule_range(table)})",
         f"  Generated from: {table['source']['dak']}",
         f"    {table['source']['file']} (sheet \"{table['source']['sheet']}\")",
         f"    {table['source']['dictionary']}",
         f"  Trigger: {table['trigger']}",
         "  Do not edit by hand: regenerate with scripts/generate.py.\n*/",
         f"library {table['library']} version {sq(VERSION)}\n",
         "using FHIR version '4.0.1'\n",
         "include FHIRHelpers version '4.0.1' called FHIRHelpers\n",
         f"codesystem \"DAK data elements\": {sq(CODESYSTEM)}\n"]
    for code, label in [(de, e["label"]) for de, e in sorted(elements.items())] + sorted(answers.items()) + \
                       [(c, o["label"]) for c, o in sorted(outputs.items())]:
        L.append(f'code {q(code_name(code, label))}: {sq(code)} from "DAK data elements" display {sq(label)}')
    L.append("\ncontext Patient\n")

    L.append("// ---- Age (DAK CHE.A.DE07, calculated from date of birth CHE.A.DE05 and time of birth CHE.A.DE06)")
    L.append("// Time of birth is carried in the FHIR patient-birthTime extension on Patient.birthDate.")
    L.append('define "Birth time":')
    L.append(f"  FHIRHelpers.ToDateTime(First(Patient.birthDate.extension E where E.url = {sq(BIRTH_TIME_EXT)} return E.value as FHIR.dateTime))\n")
    L.append("// Without a time of birth, age in hours is only known from day 2 on (a lower bound, enough for")
    L.append("// a 24-hour cut-off); on the day of birth and day 1 it stays null and hour-based rules cannot fire.")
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
        obs = f"[Observation: {q(code_name(de, e['label']))}] O\n    where O.status in {OBS_STATUSES}"
        L.append(f"// {de} ({e['type']})")
        L.append(f"define {q(e['label'])}:")
        if e["type"] == "boolean":
            L.append(f"  FHIRHelpers.ToBoolean(First({obs}).value as FHIR.boolean)\n")
        elif e["type"] == "coding":
            L.append(f"  FHIRHelpers.ToConcept(First({obs}).value as FHIR.CodeableConcept)\n")
        else:  # multi-select: every answer recorded for the question
            L.append(f"  ({obs}) O\n    return FHIRHelpers.ToConcept(O.value as FHIR.CodeableConcept)\n")

    sc = table["scope"]
    L.append(f"// ---- Sheet scope ({sc['cell']}: \"{comment(sc['text'])}\"), applied to every rule")
    L.append(f'define "In scope":\n  {age_expr(sc["band"])}\n')

    L.append("// ---- One definition per DAK rule row")
    for r in table["rules"]:
        srcs = " AND ".join(c["text"] + (f' [merged from {c["mergedFrom"]}]' if c.get("mergedFrom") else "")
                            for c in r["conditions"])
        outs = "; ".join(f'{o["role"]} {o["code"]} {o["label"]}' for o in r["outputs"])
        L.append(f"/* {r['id']} (row {r['row']}): {comment(srcs)}\n   -> {comment(outs)} */")
        L.append(f"define {rule_def(r['id'])}:")
        body = ['"In scope"'] + [cond_expr(c) for c in r["conditions"]]
        L.append("  " + "\n    and ".join(body) + "\n")

    L.append("// ---- One definition per output: true if any rule producing it fired")
    for code, o in sorted(outputs.items()):
        rids = [r["id"] for r in table["rules"] if any(x["code"] == code for x in r["outputs"])]
        L.append(f"// {o['role']} {code} {o['label']}: {', '.join(rids)}")
        L.append(f"define {q(o['label'])}:")
        L.append("  " + "\n    or ".join(f"{rule_def(rid)} is true" for rid in rids) + "\n")

    L.append("// ---- Summary, for the PlanDefinition and for tests")
    L.append('define "Classifications":')
    items = ",\n    ".join(f"if {q(o['label'])} then {q(code_name(c, o['label']))} else null"
                           for c, o in sorted(outputs.items()))
    L.append(f"  ({{\n    {items}\n  }}) C where C is not null\n")
    L.append('define "Rules fired":')
    items = ",\n    ".join(f"if {rule_def(r['id'])} is true then {sq(r['id'])} else null" for r in table["rules"])
    L.append(f"  ({{\n    {items}\n  }}) R where R is not null\n")
    return "\n".join(L)


# ---------------------------------------------------------------- FHIR resources

def narrative(*paras):
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = "".join(f"<p>{esc(p)}</p>" for p in paras)
    return {"status": "generated", "div": f'<div xmlns="http://www.w3.org/1999/xhtml">{body}</div>'}


def describe(table):
    return (f"{table['source']['block']} classification for children {table['ageGroup']}, generated from the "
            f"WHO CCC DAK v1.0.0 decision table {table['decisionId']}, rules {rule_range(table)}.")


def build_library(table, cql_text):
    elements, _, _ = collect(table)
    lib = table["library"]
    content = [{"contentType": "text/cql", "data": base64.b64encode(cql_text.encode()).decode()}]
    elm = ROOT / f"output/elm/{lib}.json"
    if elm.exists():
        content.append({"contentType": "application/elm+json",
                        "data": base64.b64encode(elm.read_bytes()).decode()})
    return {
        "resourceType": "Library",
        "id": lib,
        "text": narrative(f"CQL library {lib} {VERSION}. {describe(table)}", "Content: CQL source and compiled ELM."),
        "url": f"{CANONICAL}/Library/{lib}",
        "version": VERSION,
        "name": lib,
        "title": f"{table['decisionId']} {table['businessRule']} - {table['source']['block']}",
        "status": "draft",
        "experimental": True,
        "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/library-type",
                             "code": "logic-library"}]},
        "description": describe(table),
        "relatedArtifact": [
            {"type": "depends-on", "resource": "http://fhir.org/guides/cqf/common/Library/FHIRHelpers|4.0.1"},
            {"type": "derived-from", "display": "CCC DAK decision-support logic v1.0.0",
             "url": table["source"]["file"]},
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


def build_plandefinition(table):
    _, _, outputs = collect(table)
    lib = table["library"]
    actions = []
    for code, o in sorted(outputs.items()):
        rules = [r for r in table["rules"] if any(x["code"] == code for x in r["outputs"])]
        wrong = sorted({f"{x['codeAsWritten']} in {r['id'].split('.')[-1]}" for r in rules for x in r["outputs"]
                        if x["code"] == code and x["codeAsWritten"] != code})
        a = {
            "id": re.sub(r"[^A-Za-z0-9\-.]", "-", code),
            "title": f"{'Qualifier' if o['role'] == 'qualifier' else 'Classification'}: {o['label']}",
            "description": f"{o['role'].capitalize()} {code} {o['label']} (DAK rules {', '.join(r['id'] for r in rules)}).",
            "textEquivalent": rules[0]["annotation"],
            # DAK code first; then SNOMED CT / ICD-11 / ICD-10 codes the DAK calls equivalent (they reach the Condition)
            "code": [{"coding": [{"system": CODESYSTEM, "code": code, "display": o["label"]}]
                      + TERM.record_codings(TERMS.get(code, {}), ["SNOMED CT", "ICD-11", "ICD-10"])}],
            "condition": [{"kind": "applicability", "expression": {
                "description": " OR ".join(r["id"] for r in rules),
                "language": "text/cql-identifier", "expression": o["label"]}}],
        }
        if wrong:
            a["description"] += f" The DAK table types this code as {', '.join(wrong)}; corrected from the data dictionary."
        if rules[0]["action"]:
            a["documentation"] = [{"type": "documentation", "display": rules[0]["action"],
                                   "url": rules[0]["reference"]}]
        actions.append(a)
    first = table["rules"][0]
    return {
        "resourceType": "PlanDefinition",
        "id": lib,
        "text": narrative(f"ECA rule for {table['decisionId']} {table['businessRule']} "
                          f"({table['source']['block']}, rules {rule_range(table)}).",
                          f"When the child is in scope ({table['scope']['text']}), show each classification whose "
                          "CQL condition is true: " + "; ".join(f"{c} {o['label']}" for c, o in sorted(outputs.items())) + "."),
        "url": f"{CANONICAL}/PlanDefinition/{lib}",
        "version": VERSION,
        "name": lib,
        "title": f"{table['decisionId']} {table['businessRule']} - {table['source']['block']}",
        "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/plan-definition-type",
                             "code": "eca-rule"}]},
        "status": "draft",
        "experimental": True,
        "description": f"Business rule: {table['businessRule']}. {describe(table)}",
        "relatedArtifact": [{"type": "derived-from", "display": "CCC DAK decision-support logic v1.0.0",
                             "url": table["source"]["file"]},
                            {"type": "citation", "url": first["reference"]}],
        "library": [f"{CANONICAL}/Library/{lib}"],
        "action": [{
            "id": f"classify-{table['key']}",
            "title": f"Classify: {table['source']['block']} ({table['ageGroup']})",
            "description": f"Trigger: {table['trigger']}",
            "trigger": [{"type": "named-event", "name": table["trigger"]}],
            "condition": [{"kind": "applicability", "expression": {
                "description": table["scope"]["text"],
                "language": "text/cql-identifier", "expression": "In scope"}}],
            "selectionBehavior": "any",
            "action": actions,
        }],
    }


def build_codesystem(tables, extra=None):
    concepts = dict(extra or {})
    for t in tables:
        elements, answers, outputs = collect(t)
        for de, e in elements.items():
            concepts[de] = e["label"]
        concepts.update(answers)
        for c, o in outputs.items():
            concepts[c] = o["label"]
    concepts = [{"code": c, "display": d} for c, d in sorted(concepts.items())]
    return {
        "resourceType": "CodeSystem",
        "id": "dak-data-elements",
        "text": narrative("CCC DAK v1.0.0 data element IDs used by the generated logic: "
                          + "; ".join(f"{c['code']} {c['display']}" for c in concepts) + "."),
        "url": CODESYSTEM,
        "version": VERSION,
        "name": "CCCDAKDataElements",
        "title": "CCC DAK data elements (subset used here)",
        "status": "draft",
        "experimental": True,
        "description": "Data element IDs from the WHO CCC DAK v1.0.0 core data dictionary, limited to the "
                       "codes the generated logic uses. The DAK does not publish a FHIR CodeSystem.",
        "caseSensitive": True,
        "content": "fragment",
        "concept": concepts,
    }


def build_conceptmap(codes):
    """DAK data element -> ICD-11 / ICD-10 / LOINC / SNOMED CT, as the DAK data dictionary states it."""
    groups = []
    for name, meta in TERM.SYSTEMS.items():
        elements = []
        for code, display in sorted(codes.items()):
            m = TERMS.get(code, {}).get(name)
            if not m:
                continue
            targets = [{"code": c, **({"display": TERM.clean_title(m["title"])} if len(m["codes"]) == 1 and m.get("title") else {}),
                        "equivalence": m["equivalence"]} for c in m["codes"]] or [{"equivalence": "unmatched"}]
            for t in targets:
                note = "; ".join(x for x in [m.get("comment"), f"DAK equivalence: {m['dakEquivalence']}" if m.get("dakEquivalence") else ""] if x)
                if len(m["codes"]) > 1:
                    note = "; ".join(x for x in [note, f"DAK gives {len(m['codes'])} alternative codes"] if x)
                if note:
                    t["comment"] = note
            elements.append({"code": code, "display": display, "target": targets})
        if elements:
            groups.append({"source": CODESYSTEM, "target": meta["url"], "element": elements})
    return {
        "resourceType": "ConceptMap",
        "id": "dak-to-standard-terminologies",
        "text": narrative("Mappings from the CCC DAK data element codes used here to ICD-11, ICD-10, LOINC and SNOMED CT, "
                          "with the equivalence and comments stated in the DAK core data dictionary."),
        "url": f"{CANONICAL}/ConceptMap/dak-to-standard-terminologies",
        "version": VERSION,
        "name": "DAKToStandardTerminologies",
        "title": "CCC DAK codes to ICD-11, ICD-10, LOINC and SNOMED CT",
        "status": "draft",
        "experimental": True,
        "description": "Taken from the terminology columns of the CCC DAK v1.0.0 core data dictionary. Only mappings the DAK "
                       "calls equivalent, with a single code, are also put on records (Questionnaire item codes, "
                       "PlanDefinition action codes).",
        "group": groups,
    }


def terminology_report(table, form_codes):
    """Per table: what the DAK maps each classification and question to, and what reaches the record."""
    _, _, outputs = collect(table)
    def row(code, label, systems, on_record_systems, not_used_note):
        maps = TERMS.get(code, {})
        out = {}
        for name in systems:
            m = maps.get(name)
            ok = bool(m) and name in on_record_systems and bool(TERM.record_codings({name: m}, [name]))
            why = "" if ok else (not_used_note if (m and m.get("codes") and name not in on_record_systems) else TERM.why_not(m))
            out[name] = {**(m or {}), "title": TERM.clean_title((m or {}).get("title")), "onRecord": ok, "why": why}
        return {"code": code, "label": label, "systems": out}
    return {"outputs": [row(c, o["label"], ["SNOMED CT", "ICD-11", "ICD-10", "LOINC"], ["SNOMED CT", "ICD-11", "ICD-10"],
                            "LOINC answer codes are not used as Condition codes") for c, o in sorted(outputs.items())],
            "questions": [row(c, l, ["LOINC", "SNOMED CT", "ICD-11", "ICD-10"], ["LOINC", "SNOMED CT"],
                              "ICD codes classify diagnoses; not used as Observation codes") for c, l in sorted(form_codes.items())]}


def write(res):
    path = ROOT / f"output/fhir/{res['resourceType']}-{res['id']}.json"
    path.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")


def main():
    (ROOT / "output/cql").mkdir(parents=True, exist_ok=True)
    (ROOT / "output/fhir").mkdir(parents=True, exist_ok=True)
    tables = [json.loads((ROOT / f"build/{c['key']}/decision-table.json").read_text()) for c in CONFIG]
    form_codes = {}
    for cfg, t in zip(CONFIG, tables):
        cql = build_cql(t)
        (ROOT / f"output/cql/{t['library']}.cql").write_text(cql)
        write(build_library(t, cql))
        write(build_plandefinition(t))
        q, codes, findings = Q.questionnaire(cfg, t, CANONICAL, CODESYSTEM, VERSION, narrative)
        write(q)
        form_codes.update(codes)
        qcodes = {i["linkId"]: i["text"] for g in q["item"] for i in g["item"] if i["linkId"].startswith("CHE.") and "." not in i["linkId"][4:].split(".DE")[-1]}
        (ROOT / f"build/{t['key']}/terminology.json").write_text(json.dumps(terminology_report(t, qcodes), indent=2, ensure_ascii=False) + "\n")
        (ROOT / f"build/{t['key']}/form-findings.json").write_text(json.dumps(findings, indent=2, ensure_ascii=False) + "\n")
        print(f"{t['key']}: output/cql/{t['library']}.cql ({cql.count(chr(10))} lines), Library, PlanDefinition, "
              f"Questionnaire ({len(findings)} form findings)")
    write(build_codesystem(tables, form_codes))
    all_codes = dict(form_codes)
    for t in tables:
        all_codes.update({c: o["label"] for c, o in collect(t)[2].items()})
    write(build_conceptmap(all_codes))
    print("ConceptMap-dak-to-standard-terminologies")
    print("CodeSystem-dak-data-elements")


if __name__ == "__main__":
    main()
