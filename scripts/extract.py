"""Extract DAK decision tables into structured JSON, one per entry in tables.json.

Input : the CCC DAK v1.0.0 decision-support logic and core data dictionary (.xlsx)
Output: build/<key>/decision-table.json  - rules, parsed conditions, outputs, provenance
        build/<key>/source-findings.json - problems found in the source while extracting

Nothing is hand-coded about the rules: inputs and outputs are parsed from the cell text, merged
cells are followed, and data-element labels are resolved against the dictionary. The one
hand-written mapping is "Age", a calculated element in the DAK.

Usage: python3 scripts/extract.py [key ...]
"""
import json
import re
import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
LOGIC = ROOT / "sources/dak/decision-support-logic.xlsx"
DICT = ROOT / "sources/dak/core-data-dictionary.xlsx"
CONFIG = json.loads((ROOT / "tables.json").read_text())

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
            get = lambda k: cells[hdr[k]] if k in hdr and hdr[k] < len(cells) else None
            de_id = get("id")
            if not de_id or not re.match(r"CHE\.", de_id):
                continue
            entry = {"id": de_id, "label": get("label"), "type": get("type"),
                     "options": get("options"), "sheet": ws.title}
            by_id[de_id] = entry
            if entry["label"]:
                by_label.setdefault(norm(entry["label"]), []).append(entry)
    return by_id, by_label


# ---------------------------------------------------------------- cell parsing

COND_RE = re.compile(r'^"?(?P<label>[^"=!<>]+?)"?\s*(?P<op>!=|=|<=|>=|<|>)\s*(?P<value>.+)$', re.S)
AGE_RE = re.compile(r"(?P<cmp>≥|>=|>|<=|≤|<)\s*(?P<n>\d+)\s*'?(?P<unit>hours?|days?|months?)")
ANSWER_TYPES = ("Codes", "Code")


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


def answer_option(question, value, by_label):
    prefix = question["id"].split(".DE")[0]
    opts = [e for e in by_label.get(norm(value), []) if e["type"] in ANSWER_TYPES
            and e["id"].split(".DE")[0] == prefix]
    return opts[0] if opts else None


def parse_condition(text, where, dictionary):
    m = COND_RE.match(text.strip())
    if not m:
        finding("unparsed-condition", where, text)
        return {"cell": where, "text": text, "type": "unknown"}
    label, op, raw_value = m["label"].strip(), m["op"], m["value"].strip()
    value = raw_value.strip("'\" ").strip()
    cond = {"cell": where, "text": re.sub(r"\s+", " ", text.strip()), "label": label, "op": op}
    if label == "Age":
        # the operator may sit outside the quotes ('"Age" <7 'days'') or inside ('"Age" = "<21 days"')
        expr = value if op == "=" else op + value
        cond.update(element=AGE_ELEMENT["id"], type="age", band=parse_age(expr, where))
        return cond
    if norm(label) == "classification":
        # "Classification" != "X": refers to another output of the same block (checked later)
        cond.update(type="exclusion" if op == "!=" else "classification-equals", value=value)
        return cond
    by_id, by_label = dictionary
    hits = sorted(by_label.get(norm(label), []), key=lambda e: e["type"] in ANSWER_TYPES)
    if not hits:
        finding("label-not-in-dictionary", where, f'"{label}"')
        cond.update(element=None, type="unknown", value=value)
        return cond
    de = hits[0]
    if de["type"] in ANSWER_TYPES:
        # the label is an answer option of a multi-select question, e.g. "Ear problem" is one of
        # the options of "Symptoms"; "= TRUE" means the option was selected
        parents = [e for e in by_id.values() if e["sheet"] == de["sheet"] and e["type"] == "Coding"
                   and e["options"] and norm(f"- {label}") in norm(e["options"])]
        if not parents or value.upper() != "TRUE":
            finding("unmapped-answer-option", where, text)
            cond.update(element=None, type="unknown", value=value)
            return cond
        q = parents[0]
        cond.update(element=q["id"], elementLabel=q["label"], type="option",
                    value={"code": de["id"], "display": de["label"]})
        return cond
    cond["element"], cond["elementLabel"] = de["id"], de["label"]
    if de["type"] == "Boolean" and value.upper() in ("TRUE", "FALSE"):
        cond.update(type="boolean", value=value.upper() == "TRUE")
    elif de["type"] in ("Coding", "Boolean"):
        opt = answer_option(de, value, by_label)
        if de["type"] == "Boolean":
            finding("dictionary-type-mismatch", where,
                    f'{de["id"]} "{de["label"]}" is typed Boolean in the dictionary, but the table '
                    f'compares it with "{value}"' + (f", which is its answer option {opt['id']}" if opt else ""))
        if not opt:
            finding("answer-not-in-dictionary", where, f'"{label}" = "{value}"')
            cond.update(type="coding", value={"code": None, "display": value})
        else:
            cond.update(type="coding", value={"code": opt["id"], "display": opt["label"]})
    else:
        finding("unsupported-type", where, f'{de["id"]} has type {de["type"]}')
        cond.update(type=de["type"], value=value)
    return cond


OUTPUT_RE = re.compile(r'"Classification(?P<q>\s*[–-]\s*Qualifier)?"\s*=\s*"(?P<code>CHE\.B23\.DE\d+)\s*[–-]\s*'
                       r'(?P<label>[^"\n]+?)\s*(?P<close>"|\n|$)')


def parse_output(text, where, dictionary):
    by_id, by_label = dictionary
    out = []
    for m in OUTPUT_RE.finditer(text):
        written, label = m["code"], m["label"].strip()
        if m["close"] != '"':
            finding("unclosed-quote", where, f'output "{written} – {label}" has no closing quote')
        role = "qualifier" if m["q"] else "classification"
        cands = [e for e in by_label.get(norm(label), []) if e["id"].startswith("CHE.B23.")]
        resolved = cands[0]["id"] if cands else None
        if written not in by_id:
            finding("output-code-not-in-dictionary", where,
                    f'{written} ("{label}") does not exist; the label matches {resolved}')
        elif norm(by_id[written]["label"]) != norm(label):
            finding("output-code-label-mismatch", where,
                    f'{written} is "{by_id[written]["label"]}" in the dictionary, but the table labels it '
                    f'"{label}"; the label matches {resolved}')
        if resolved is None:
            finding("output-label-not-in-dictionary", where, label)
        out.append({"role": role, "codeAsWritten": written,
                    "label": by_id[resolved]["label"] if resolved else label, "code": resolved})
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


def header_value(ws, name):
    for row in ws.iter_rows(min_row=1, max_row=6):
        cells = [c for c in row if clean(c.value)]
        for i, c in enumerate(cells):
            if clean(c.value) == name and i + 1 < len(cells):
                return clean(cells[i + 1].value)
    return None


def extract(cfg, dictionary, wb):
    findings.clear()
    ws = wb[cfg["sheet"]]
    owner = merged_lookup(ws)
    sheet = cfg["sheet"]

    def cell(coord):
        src = owner.get(coord, coord)
        return clean(ws[src].value), src

    hdr = {"decisionId": header_value(ws, "Decision ID"), "businessRule": header_value(ws, "Business rule"),
           "trigger": header_value(ws, "Trigger")}
    if hdr["decisionId"] != cfg["decisionId"]:
        sys.exit(f"{cfg['key']}: expected {cfg['decisionId']}, found {hdr['decisionId']}")
    first_in = cfg["inputCols"][0]
    nxt = chr(ord(first_in) + 1)
    if clean(ws[f"{first_in}6"].value) is None and clean(ws[f"{nxt}6"].value) == "Input(s) (IF)":
        finding("header-offset", f"{sheet}!6",
                f"Header row labels inputs from column {nxt}, but every rule row starts its first input in column {first_in}")

    scope_text = clean(ws[cfg["scopeCell"]].value)
    scope = {"cell": cfg["scopeCell"], "text": scope_text, "element": AGE_ELEMENT["id"], "type": "age",
             "band": parse_age(scope_text, cfg["scopeCell"])}

    rows = {clean(ws[f"A{r}"].value): r for r in range(1, ws.max_row + 1) if clean(ws[f"A{r}"].value)}
    rules = []
    for n in range(cfg["firstRule"], cfg["lastRule"] + 1):
        rid = f"{cfg['decisionId']}.CL{n:02d}"
        r = rows[rid]
        conds = []
        for col in cfg["inputCols"]:
            text, src = cell(f"{col}{r}")
            if text:
                c = parse_condition(text, f"{col}{r}", dictionary)
                if src != f"{col}{r}":
                    c["mergedFrom"] = src
                conds.append(c)
        out_text, out_src = cell(f"{cfg['outputCol']}{r}")
        rules.append({
            "id": rid, "row": r, "conditions": conds,
            "outputCell": out_src, "outputText": out_text,
            "outputs": parse_output(out_text or "", out_src, dictionary),
            "action": cell(f"{cfg['actionCol']}{r}")[0],
            "annotation": cell(f"{cfg['annotationCol']}{r}")[0],
            "reference": cell(f"{cfg['referenceCol']}{r}")[0],
        })
    ref = next((r["reference"] for r in rules if r["reference"]), None)
    if not ref:  # the reference is often given once, on the first rule of the sheet
        ref = next((clean(c.value) for c in ws[cfg["referenceCol"]] if clean(c.value or "").startswith("http")), None)
    for r in rules:
        r["reference"] = r["reference"] or ref

    # exclusions must name an output of this block
    labels = {norm(o["label"]): o["label"] for r in rules for o in r["outputs"]}
    for r in rules:
        for c in r["conditions"]:
            if c["type"] == "exclusion":
                if norm(c["value"]) in labels:
                    c["value"] = labels[norm(c["value"])]
                else:
                    finding("exclusion-not-an-output", c["cell"], c["text"])

    # the same classification code used for two different outputs
    seen = {}
    for rule in rules:
        for o in rule["outputs"]:
            seen.setdefault(o["codeAsWritten"], set()).add(o["label"])
    for code, ls in seen.items():
        if len(ls) > 1:
            finding("output-code-reused", code, f"{code} is used for: " + "; ".join(sorted(ls)))

    # rows giving the same output should exclude the same other outputs
    by_out = {}
    for rule in rules:
        excl = tuple(sorted(c["value"] for c in rule["conditions"] if c["type"] == "exclusion"))
        for o in rule["outputs"]:
            by_out.setdefault(o["label"], {}).setdefault(excl, []).append(rule["id"].split(".")[-1])
    for label, variants in by_out.items():
        if len(variants) > 1:
            parts = [f"{', '.join(ids)} exclude {', '.join(e) if e else 'nothing'}" for e, ids in variants.items()]
            finding("inconsistent-exclusions", label, f'Rows for "{label}" differ: ' + "; ".join(parts))

    out_dir = ROOT / "build" / cfg["key"]
    out_dir.mkdir(parents=True, exist_ok=True)
    table = {
        "key": cfg["key"], "library": cfg["library"], "title": cfg["title"], "ageGroup": cfg["ageGroup"],
        "source": {
            "dak": "WHO SMART Guidelines DAK - Clinical Care in Crisis (CCC), v1.0.0",
            "file": "https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx",
            "dictionary": "https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx",
            "sheet": sheet, "block": cfg["block"],
        },
        **hdr, "ageElement": AGE_ELEMENT, "scope": scope, "rules": rules,
    }
    (out_dir / "decision-table.json").write_text(json.dumps(table, indent=2, ensure_ascii=False) + "\n")
    (out_dir / "source-findings.json").write_text(json.dumps(findings, indent=2, ensure_ascii=False) + "\n")
    print(f"{cfg['key']}: {len(rules)} rules, {sum(len(r['conditions']) for r in rules)} conditions, "
          f"{len(findings)} source findings")
    for f in findings:
        print(f"  [{f['kind']}] {f['where']}: {f['text']}")


def main():
    keys = sys.argv[1:]
    dictionary = load_dictionary()
    wb = openpyxl.load_workbook(LOGIC)
    for cfg in CONFIG:
        if not keys or cfg["key"] in keys:
            extract(cfg, dictionary, wb)


if __name__ == "__main__":
    main()
