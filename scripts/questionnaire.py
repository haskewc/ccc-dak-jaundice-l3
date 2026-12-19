"""Build an SDC Questionnaire per table from the DAK core data dictionary.

Each table's "form" in tables.json lists pages and the DAK data elements on each. For every element
the dictionary gives the question text, help text, data type, answer options, required/optional/
conditional flag, conditional logic and validation condition. This module turns those into
Questionnaire items:

  - item.code = the DAK data element ID (system: this project's CodeSystem)
  - answerOption codes = the DAK IDs of the answer options
  - required: R -> true; C -> true while the item is shown; O -> false
  - enableWhen from the dictionary's "Conditional logic" text (simple "X" = TRUE/FALSE clauses,
    joined by "and"); "Age" clauses use hidden calculated age items (DAK CHE.A.DE07)
  - "Validation condition" for names -> the FHIR regex extension
  - SDC observation-based extraction on every clinical item; definition-based extraction for the
    Patient fields

Used by scripts/generate.py. Problems found while reading the dictionary are returned as findings.
"""
import json
import re
from pathlib import Path

import openpyxl

import terminology as TERM

ROOT = Path(__file__).resolve().parent.parent
DICT = ROOT / "sources/dak/core-data-dictionary.xlsx"
SDC = "http://hl7.org/fhir/uv/sdc/StructureDefinition"
EXT = "http://hl7.org/fhir/StructureDefinition"
AGE_HOURS, AGE_DAYS = "CHE.A.DE07.hours", "CHE.A.DE07.days"
PATIENT_DEF = {"CHE.A.DE02": "Patient.name.given", "CHE.A.DE04": "Patient.name.family",
               "CHE.A.DE05": "Patient.birthDate", "CHE.A.DE16": "Patient.gender"}


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower().replace("’", "'"))


def load():
    """Dictionary rows keyed by data element ID, with the columns a form needs."""
    wb = openpyxl.load_workbook(DICT, data_only=True)
    rows = {}
    for ws in wb.worksheets:
        hdr = None
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c).strip() for c in row]
            if hdr is None:
                if any("Data element ID" in c for c in cells):
                    hdr = {}
                    for i, h in enumerate(cells):
                        h1 = h.split("\n")[0].lower()
                        for key, test in (("id", lambda x: "data element id" in x), ("label", lambda x: x == "data element label"),
                                          ("help", lambda x: x.startswith("description and definition")),
                                          ("multi", lambda x: x.startswith("multiple choice")), ("type", lambda x: x == "data type"),
                                          ("options", lambda x: x.startswith("input options")),
                                          ("validation", lambda x: x.startswith("validation condition")),
                                          ("required", lambda x: x.startswith("required")),
                                          ("conditional", lambda x: x.startswith("conditional logic"))):
                            if test(h1) and key not in hdr:
                                hdr[key] = i
                continue
            get = lambda k: cells[hdr[k]] if k in hdr and hdr[k] < len(cells) else ""
            de = get("id")
            if de.startswith("CHE."):
                rows[de] = {k: get(k) for k in hdr} | {"sheet": ws.title}
    return rows


def options_of(rows, de):
    """Answer options of a coded question: the 'Codes' rows on the same sheet whose labels are listed."""
    q = rows[de]
    labels = [l.strip(" -") for l in q["options"].split("\n") if l.strip(" -")]
    out, missing, relabelled = [], [], []
    for lab in labels:
        cands = [r for r in rows.values() if r["type"] in ("Codes", "Code") and norm(r["label"]) == norm(lab)]
        if not cands:  # the option row may carry a different label from the option text, e.g. "Fewer"/"Less than"
            cands = [r for r in rows.values() if r["type"] in ("Codes", "Code") and norm(r["options"]) == norm(f"- {lab}")
                     and r["id"].split(".DE")[0] == de.split(".DE")[0]]
            if cands:
                relabelled.append((lab, cands[0]))
        same = [r for r in cands if r["id"].split(".DE")[0] == de.split(".DE")[0]] or \
               [r for r in cands if r["sheet"] == q["sheet"]] or cands
        if same:
            out.append({"code": same[0]["id"], "display": same[0]["label"]})
        else:
            missing.append(lab)
    return out, missing, relabelled


def by_label(rows, label):
    hits = [r for r in rows.values() if norm(r["label"]) == norm(label)]
    return sorted(hits, key=lambda r: r["type"] in ("Codes", "Code"))


AGE_RE = re.compile(r"\"Age\"\s*(≥|>=|>|<=|≤|<)\s*(\d+)\s*'?(hours?|days?|day)'?")


def enable_when(rows, de, findings):
    """Translate the dictionary's conditional logic into enableWhen clauses (all must hold)."""
    text = rows[de]["conditional"]
    if not text:
        return []
    if de == "CHE.A.DE06":
        # '"Age" <1 'day' OR "Date of birth" = Today OR "Date of birth" = Yesterday': born today or yesterday
        return [{"question": AGE_DAYS, "operator": "<=", "answerInteger": 1}]
    clauses, out = re.split(r"\s+and\s+", text.replace("\n", " "), flags=re.I), []
    for cl in clauses:
        cl = cl.strip()
        m = AGE_RE.search(cl)
        if m:
            op = {"≥": ">=", "≤": "<="}.get(m[1], m[1])
            unit = AGE_HOURS if m[3].startswith("hour") else AGE_DAYS
            out.append({"question": unit, "operator": op, "answerInteger": int(m[2])})
            continue
        m = re.match(r'"([^"]+)"\s*=\s*(TRUE|FALSE)$', cl, re.I)
        if not m:
            findings.append({"kind": "unparsed-conditional-logic", "where": de, "text": text.replace("\n", " ")})
            return None
        hits = by_label(rows, m[1])
        if not hits:
            # e.g. "Yellow palms or soles" when the element is labelled "Yellow palms or yellow soles"
            close = [r for r in rows.values() if r["sheet"] == rows[de]["sheet"] and r["type"] == "Boolean"
                     and set(norm(m[1]).split()) <= set(norm(r["label"]).split())]
            if not close:
                findings.append({"kind": "conditional-label-not-found", "where": de, "text": m[1]})
                return None
            findings.append({"kind": "conditional-label-differs", "where": de,
                             "text": f'Conditional logic refers to "{m[1]}"; the element is labelled "{close[0]["label"]}" ({close[0]["id"]})'})
            hits = close
        h = hits[0]
        if h["type"] in ("Codes", "Code"):  # an answer option of a multi-select question, e.g. "Ear problem"
            parent = next(r for r in rows.values() if r["type"] == "Coding" and r["sheet"].startswith("CHE.B10-14")
                          and norm(f"- {h['label']}") in norm(r["options"]))
            out.append({"question": parent["id"], "operator": "=", "answerCoding": None, "_code": h["id"], "_display": h["label"]})
        else:
            out.append({"question": h["id"], "operator": "=", "answerBoolean": m[2].upper() == "TRUE"})
    return out


def build(cfg, codesystem, findings):
    rows = load()
    terms = TERM.load()
    form = cfg["form"]
    q_items, used_codes = [], {}

    def coding(code, display):
        used_codes[code] = display
        return {"system": codesystem, "code": code, "display": display}

    def item_for(de):
        r = rows[de]
        typ = {"Boolean": "boolean", "Coding": "choice", "Date": "date", "Time": "time", "String": "string"}[r["type"]]
        # DAK code first; then LOINC / SNOMED CT codes the DAK calls equivalent (copied onto extracted Observations)
        it = {"linkId": de, "code": [coding(de, r["label"])] + TERM.record_codings(terms.get(de, {}), ["LOINC", "SNOMED CT"]),
              "text": r["label"], "type": typ,
              "required": r["required"] in ("R", "C")}
        if de == "CHE.A.DE05" and not it["required"]:
            # the decision tables need age; the DAK allows an estimated age instead, which is not modelled here
            it["required"] = True
            findings.append({"kind": "form-choice", "where": de,
                             "text": "Date of birth is optional in the DAK; required here because the decision tables need age"})
        if de in PATIENT_DEF:
            it["definition"] = f"http://hl7.org/fhir/StructureDefinition/Patient#{PATIENT_DEF[de]}"
        elif typ in ("boolean", "choice"):
            it["extension"] = [{"url": f"{SDC}/sdc-questionnaire-observationExtract", "valueBoolean": True}]
        if r["type"] == "Boolean" and re.search(r"less than|days", r["options"], re.I):
            # dictionary says Boolean but lists coded answers (e.g. "Ear discharge for how long?")
            findings.append({"kind": "dictionary-type-mismatch", "where": de,
                             "text": f'{de} "{r["label"]}" is typed Boolean but its options are coded; rendered as a choice'})
            it["type"] = typ = "choice"
            r = dict(r, type="Coding")
        if typ == "choice":
            opts, missing, relabelled = options_of(rows, de)
            for lab, r2 in relabelled:
                findings.append({"kind": "answer-label-differs", "where": de,
                                 "text": f'Option "{lab}" is the row {r2["id"]}, labelled "{r2["label"]}"'})
            if missing:
                findings.append({"kind": "answer-option-not-in-dictionary", "where": de, "text": ", ".join(missing)})
            it["answerOption"] = [{"valueCoding": coding(o["code"], o["display"])} for o in opts]
            if "select all" in r["multi"].lower():
                it["repeats"] = True
                it.setdefault("extension", []).append({"url": f"{EXT}/questionnaire-itemControl", "valueCodeableConcept": {
                    "coding": [{"system": "http://hl7.org/fhir/questionnaire-item-control", "code": "check-box"}]}})
        if "letters" in r["validation"].lower():
            it.setdefault("extension", []).append({"url": f"{EXT}/regex", "valueString": r"^[\p{L} .\-]+$"})
        ew = enable_when(rows, de, findings)
        if ew:
            for c in ew:
                if "_code" in c:
                    c["answerCoding"] = coding(c.pop("_code"), c.pop("_display"))
            it["enableWhen"] = ew
            if len(ew) > 1:
                it["enableBehavior"] = "all"
        if r["help"]:
            it["item"] = [{"linkId": f"{de}.help", "text": r["help"], "type": "display", "extension": [{
                "url": f"{EXT}/questionnaire-itemControl", "valueCodeableConcept": {
                    "coding": [{"system": "http://hl7.org/fhir/questionnaire-item-control", "code": "help"}]}}]}]
        return it

    for p_i, page in enumerate(form):
        # each top-level group is one screen (the R4 item-control code system has no "page" code)
        group = {"linkId": f"page-{p_i + 1}", "text": page["title"], "type": "group", "item": []}
        for de in page["items"]:
            group["item"].append(item_for(de))
            if de == "CHE.A.DE05":  # age, calculated by the app from date of birth (DAK CHE.A.DE07)
                for link, unit in ((AGE_HOURS, "hours"), (AGE_DAYS, "days")):
                    group["item"].append({"linkId": link, "code": [coding("CHE.A.DE07", "Age")],
                                          "text": f"Age in {unit} (calculated by the app from date and time of birth)",
                                          "type": "integer", "readOnly": True, "extension": [
                                              {"url": f"{EXT}/questionnaire-hidden", "valueBoolean": True}]})
        q_items.append(group)
    return q_items, used_codes


def questionnaire(cfg, table, canonical, codesystem, version, narrative):
    findings = []
    items, codes = build(cfg, codesystem, findings)
    lib = cfg["library"]
    q = {
        "resourceType": "Questionnaire",
        "id": lib,
        "meta": {"profile": [f"{SDC}/sdc-questionnaire-extr-defn", f"{SDC}/sdc-questionnaire-extr-obsn"]},
        "text": narrative(f"Consultation form for {table['source']['block']} ({cfg['ageGroup']}), built from the "
                          "WHO CCC DAK v1.0.0 core data dictionary: " + "; ".join(p["title"] for p in cfg["form"]) + "."),
        "extension": [{"url": f"{SDC}/sdc-questionnaire-itemExtractionContext",
                       "valueExpression": {"language": "application/x-fhir-query", "expression": "Patient"}}],
        "url": f"{canonical}/Questionnaire/{lib}",
        "version": version,
        "name": lib,
        "title": f"{table['source']['block']} consultation ({cfg['ageGroup']})",
        "status": "draft",
        "experimental": True,
        "subjectType": ["Patient"],
        "description": f"Questions for {table['decisionId']} {table['source']['block']}, from the CCC DAK data dictionary. "
                       f"Answers become Observations coded with DAK data element IDs, the input to "
                       f"PlanDefinition/{lib}. Each top-level group is one screen of the consultation.",
        "item": items,
    }
    return q, codes, findings


if __name__ == "__main__":
    print(json.dumps(load()["CHE.B19S2.DE04"], indent=1, ensure_ascii=False))
