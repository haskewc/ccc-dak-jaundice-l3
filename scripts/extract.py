"""Extract one DAK decision table into a structured JSON file.

Input : the CCC DAK v1.0.0 decision-support logic and core data dictionary (.xlsx)
Output: build/decision-table.json  - rules, parsed conditions, outputs, provenance
        build/source-findings.json - problems found in the source while extracting

The table extracted is CHE.DT.02 "Classify - Young infant", jaundice block (rules CL21-CL27).
Nothing is hand-coded about the rules themselves: inputs and outputs are parsed from the cell
text, merged cells are followed, and data-element labels are resolved against the dictionary.
The only hand-written mapping is for "Age", which is a calculated element in the DAK.

Usage: python3 scripts/extract.py
"""
import json
import re
import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
LOGIC = ROOT / "sources/dak/decision-support-logic.xlsx"
DICT = ROOT / "sources/dak/core-data-dictionary.xlsx"
OUT = ROOT / "build"

SHEET = "CHE.B23.Classifications <2m"
DECISION_ID = "CHE.DT.02"
RULES = [f"CHE.DT.02.CL{n}" for n in range(21, 28)]  # the jaundice block
INPUT_COLS = "BCDEF"  # data rows put inputs in B-F (the header row labels C-F; see findings)
OUT_COL, ACTION_COL, ANNOT_COL, REF_COL = "G", "H", "I", "J"

# "Age" is a calculated element (CHE.A.DE07, from date of birth CHE.A.DE05 and time of birth
# CHE.A.DE06). Its conditions are written as free-text ranges, parsed by parse_age().
AGE_ELEMENT = {"id": "CHE.A.DE07", "label": "Age", "type": "Quantity",
               "derivedFrom": ["CHE.A.DE05 Date of birth", "CHE.A.DE06 Time of birth"]}

findings = []


def finding(kind, where, text):
    f = {"kind": kind, "where": where, "text": text}
    if f not in findings:  # merged cells are read once per row they span
        findings.append(f)


def clean(v):
    if v is None:
        return None
    s = str(v).replace(" ", " ").strip()
    return s or None


def norm(s):
    return re.sub(r"\s+", " ", s.strip().lower().replace("’", "'"))


# ---------------------------------------------------------------- data dictionary

def load_dictionary():
    wb = openpyxl.load_workbook(DICT, data_only=True)
    by_id, by_label = {}, {}
    for ws in wb.worksheets:
        hdr = None
        for row in ws.iter_rows(values_only=True):
            cells = [clean(c) for c in row]
            if hdr is None:
                if any(c and "Data element ID" in c for c in cells):
                    hdr = {}
                    for i, c in enumerate(cells):
                        if not c:
                            continue
                        lc = c.lower()
                        if "data element id" in lc: hdr["id"] = i
                        elif lc == "data element label": hdr["label"] = i
                        elif lc == "data type": hdr["type"] = i
                        elif lc.startswith("input options"): hdr["options"] = i
                continue
            de_id = cells[hdr["id"]] if hdr["id"] < len(cells) else None
            if not de_id or not re.match(r"CHE\.", de_id):
                continue
            entry = {"id": de_id, "label": cells[hdr["label"]], "type": cells[hdr.get("type", 0)],
                     "sheet": ws.title}
            by_id[de_id] = entry
            if entry["label"]:
                by_label.setdefault(norm(entry["label"]), []).append(entry)
    return by_id, by_label


# ---------------------------------------------------------------- cell parsing

COND_RE = re.compile(r'^"(?P<label>[^"]+)"\s*(?P<op>!=|=|<=|>=|<|>)\s*(?P<value>.+)$', re.S)
AGE_RE = re.compile(r"(?P<cmp>≥|>=|>|<=|≤|<)\s*(?P<n>\d+)\s*'?(?P<unit>hours?|days?|months?)")


def parse_age(text, where):
    """'<21 days' -> {high: 21 days exclusive}; '≥24 hours to <21 days' -> low+high."""
    band = {}
    for m in AGE_RE.finditer(text):
        unit = m["unit"].rstrip("s") + "s"
        q = {"value": int(m["n"]), "unit": unit}
        if m["cmp"] in ("<", "<=", "≤"):
            band["high"] = {**q, "inclusive": m["cmp"] != "<"}
        else:
            band["low"] = {**q, "inclusive": m["cmp"] != ">"}
    if not band:
        finding("unparsed-age", where, text)
    return band


def parse_condition(text, where, dictionary):
    m = COND_RE.match(text.strip())
    if not m:
        finding("unparsed-condition", where, text)
        return {"cell": where, "text": text, "parsed": False}
    label, op, raw_value = m["label"].strip(), m["op"], m["value"].strip()
    value = raw_value.strip("'\" ").strip()
    cond = {"cell": where, "text": text.strip(), "label": label, "op": op}
    if label == "Age":
        # the operator may sit outside the quotes ('"Age" <7 'days'') or inside ('"Age" = "<21 days"')
        expr = value if op == "=" else op + value
        cond.update(element=AGE_ELEMENT["id"], type="age", band=parse_age(expr, where))
        return cond
    _, by_label = dictionary
    hits = by_label.get(norm(label), [])
    # prefer the data-element (question) entry over an answer option with the same label
    hits = sorted(hits, key=lambda e: e["type"] in ("Codes",))
    if not hits:
        finding("label-not-in-dictionary", where, f'"{label}"')
        cond.update(element=None, type="unknown", value=value)
        return cond
    de = hits[0]
    cond["element"], cond["elementLabel"] = de["id"], de["label"]
    if de["type"] == "Boolean":
        if value.upper() not in ("TRUE", "FALSE"):
            finding("bad-boolean", where, text)
        cond.update(type="boolean", value=value.upper() == "TRUE")
    elif de["type"] == "Coding":
        opts = [e for e in by_label.get(norm(value), []) if e["type"] == "Codes"
                and e["id"].split(".DE")[0] == de["id"].split(".DE")[0]]
        if not opts:
            finding("answer-not-in-dictionary", where, f'"{label}" = "{value}"')
            cond.update(type="coding", value={"code": None, "display": value})
        else:
            cond.update(type="coding", value={"code": opts[0]["id"], "display": opts[0]["label"]})
            if opts[0]["label"] != value:
                finding("answer-label-differs", where,
                        f'table says "{value}", dictionary says "{opts[0]["label"]}"')
    else:
        cond.update(type=de["type"], value=value)
    return cond


OUTPUT_RE = re.compile(r'"Classification(?P<q>\s*[–-]\s*Qualifier)?"\s*=\s*"(?P<code>CHE\.B23\.DE\d+)\s*[–-]\s*(?P<label>[^"]+)"')


def parse_output(text, where, dictionary):
    by_id, by_label = dictionary
    out = []
    for m in OUTPUT_RE.finditer(text):
        written, label = m["code"], m["label"].strip()
        role = "qualifier" if m["q"] else "classification"
        cands = [e for e in by_label.get(norm(label), []) if e["id"].startswith("CHE.B23.")]
        resolved = cands[0]["id"] if cands else None
        entry = {"role": role, "codeAsWritten": written, "label": label, "code": resolved}
        if written not in by_id:
            finding("output-code-not-in-dictionary", where,
                    f'{written} ("{label}") does not exist; the label matches {resolved}')
        elif norm(by_id[written]["label"]) != norm(label):
            finding("output-code-label-mismatch", where,
                    f'{written} is "{by_id[written]["label"]}" in the dictionary, but the table labels it '
                    f'"{label}"; the label matches {resolved}')
        if resolved is None:
            finding("output-label-not-in-dictionary", where, label)
        out.append(entry)
    if not out:
        finding("unparsed-output", where, text)
    return out


# ---------------------------------------------------------------- sheet walking

def merged_lookup(ws):
    """Map every cell inside a merged range to the range's top-left cell."""
    owner = {}
    for rng in ws.merged_cells.ranges:
        for row in ws.iter_rows(min_row=rng.min_row, max_row=rng.max_row,
                                min_col=rng.min_col, max_col=rng.max_col):
            for c in row:
                owner[c.coordinate] = f"{rng.start_cell.column_letter}{rng.min_row}"
    return owner


def main():
    dictionary = load_dictionary()
    wb = openpyxl.load_workbook(LOGIC)
    ws = wb[SHEET]
    owner = merged_lookup(ws)

    def cell(coord):
        src = owner.get(coord, coord)
        return clean(ws[src].value), src

    hdr = {k: clean(ws[f"C{r}"].value) for k, r in (("decisionId", 3), ("businessRule", 4), ("trigger", 5))}
    if hdr["decisionId"] != DECISION_ID:
        sys.exit(f"expected {DECISION_ID} in C3, found {hdr['decisionId']}")
    if clean(ws["B6"].value) is None and clean(ws["C6"].value) == "Input(s) (IF)":
        finding("header-offset", f"{SHEET}!6",
                "Header row labels inputs from column C, but every rule row starts its first input in column B")

    # the sheet's own scope line (C7) applies to every rule in it, e.g. CL26 has no upper age bound
    scope_text = clean(ws["C7"].value)
    scope = {"cell": "C7", "text": scope_text, "element": AGE_ELEMENT["id"], "type": "age",
             "band": parse_age(scope_text, "C7")}

    rows = {clean(ws[f"A{r}"].value): r for r in range(1, ws.max_row + 1) if clean(ws[f"A{r}"].value)}
    rules = []
    for rid in RULES:
        r = rows[rid]
        conds = []
        for col in INPUT_COLS:
            text, src = cell(f"{col}{r}")
            if text:
                c = parse_condition(text, f"{col}{r}", dictionary)
                if src != f"{col}{r}":
                    c["mergedFrom"] = src
                conds.append(c)
        out_text, out_src = cell(f"{OUT_COL}{r}")
        rules.append({
            "id": rid, "row": r, "conditions": conds,
            "outputCell": out_src, "outputText": out_text,
            "outputs": parse_output(out_text or "", out_src, dictionary),
            "action": cell(f"{ACTION_COL}{r}")[0],
            "annotation": cell(f"{ANNOT_COL}{r}")[0],
            "reference": cell(f"{REF_COL}{r}")[0] or clean(ws[f"{REF_COL}9"].value),
        })

    # the same classification code used for two different outputs
    seen = {}
    for rule in rules:
        for o in rule["outputs"]:
            seen.setdefault(o["codeAsWritten"], set()).add(o["label"])
    for code, labels in seen.items():
        if len(labels) > 1:
            finding("output-code-reused", code, f"{code} is used for: " + "; ".join(sorted(labels)))

    OUT.mkdir(exist_ok=True)
    table = {
        "source": {
            "dak": "WHO SMART Guidelines DAK - Clinical Care in Crisis (CCC), v1.0.0",
            "file": "https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx",
            "dictionary": "https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx",
            "sheet": SHEET, "block": "Jaundice",
        },
        **hdr, "ageElement": AGE_ELEMENT, "scope": scope, "rules": rules,
    }
    (OUT / "decision-table.json").write_text(json.dumps(table, indent=2, ensure_ascii=False) + "\n")
    (OUT / "source-findings.json").write_text(json.dumps(findings, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(rules)} rules, {sum(len(r['conditions']) for r in rules)} conditions, {len(findings)} source findings")
    for f in findings:
        print(f"  [{f['kind']}] {f['where']}: {f['text']}")


if __name__ == "__main__":
    main()
