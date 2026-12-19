"""Read the DAK data dictionary's terminology columns (ICD-11, ICD-10, LOINC, SNOMED CT).

For each data element the dictionary gives, per terminology: the code(s), a title, a "concept map
equivalence" (Equivalent, Inexact, Broader, Narrower, Unmatched ...) and comments. This module returns
them as structured mappings, and decides which are safe to put on records:

  - a mapping goes onto a record (Questionnaire item.code -> Observation.code, PlanDefinition
    action.code -> Condition.code) only if the DAK calls it Equivalent and gives one code;
  - everything else (inexact, broader, several alternative codes) stays in the ConceptMap only,
    because a coding on a record claims to mean the same thing as the DAK code.

Used by scripts/generate.py and scripts/questionnaire.py.
"""
import re
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
DICT = ROOT / "sources/dak/core-data-dictionary.xlsx"

SYSTEMS = {
    "ICD-11": {"url": "http://id.who.int/icd/release/11/mms", "title": "entity title"},
    "ICD-10": {"url": "http://hl7.org/fhir/sid/icd-10", "title": "code title"},
    "LOINC": {"url": "http://loinc.org", "title": "long common name"},
    "SNOMED CT": {"url": "http://snomed.info/sct", "title": "fully specified name"},
}
# DAK wording -> FHIR R4 ConceptMap equivalence
EQUIV = {"equivalent": "equivalent", "inexact": "inexact", "broader": "wider", "wider": "wider",
         "narrower": "narrower", "best fit": "relatedto", "related": "relatedto", "unmatched": "unmatched"}
EMPTY = {"", "none", "n/a", "not classifiable", "not applicable"}


def _columns(hdr):
    """Find, per terminology, the code / title / equivalence / comments columns by header text."""
    cols = {}
    for name, meta in SYSTEMS.items():
        key = name.split()[0].lower()  # icd-11, icd-10, loinc, snomed
        title = next((i for i, h in enumerate(hdr) if key in h.lower() and meta["title"][:12] in h.lower()), None)
        if title is None:
            continue
        eq = next((i for i, h in enumerate(hdr) if i > title and key in h.lower() and ("equivalence" in h.lower() or "concept mapping" in h.lower())), None)
        com = next((i for i, h in enumerate(hdr) if i > title and key in h.lower() and "comment" in h.lower()), None)
        cols[name] = {"code": title - 1, "title": title, "equiv": eq, "comment": com}
    return cols


def load():
    """{data element ID: {terminology: {codes, title, equivalence, dakEquivalence, comment}}}"""
    wb = openpyxl.load_workbook(DICT, data_only=True)
    out = {}
    for ws in wb.worksheets:
        hdr, cols, idcol = None, None, None
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c).strip() for c in row]
            if hdr is None:
                if any("Data element ID" in c for c in cells):
                    hdr = [c.replace("\n", " ") for c in cells]
                    cols = _columns(hdr)
                    idcol = next(i for i, h in enumerate(hdr) if "Data element ID" in h)
                continue
            de = cells[idcol] if idcol < len(cells) else ""
            if not de.startswith("CHE."):
                continue
            maps = {}
            for name, c in cols.items():
                get = lambda i: cells[i] if i is not None and i < len(cells) else ""
                raw = get(c["code"])
                dak_eq = get(c["equiv"])
                if raw.lower() in EMPTY:
                    if dak_eq.lower() == "unmatched" or raw.lower() == "not classifiable":
                        maps[name] = {"codes": [], "dakEquivalence": dak_eq or "Unmatched", "equivalence": "unmatched",
                                      "comment": get(c["comment"]) if get(c["comment"]).lower() not in EMPTY else ""}
                    continue
                # "ME10.1 & XS25, KA87.Z & XS25" -> ["ME10.1&XS25", "KA87.Z&XS25"] (ICD-11 postcoordination uses &)
                codes = [re.sub(r"\s*&\s*", "&", x.strip()) for x in re.split(r"[,;\n]| or ", raw) if x.strip()]
                maps[name] = {"codes": codes, "title": get(c["title"]), "dakEquivalence": dak_eq,
                              "equivalence": EQUIV.get(dak_eq.lower(), "relatedto"),
                              "comment": get(c["comment"]) if get(c["comment"]).lower() not in EMPTY else ""}
            if maps:
                out[de] = maps
    return out


# Where the DAK's title (ICD-11 2022-02) differs from the code system's current display, as reported by
# the HL7 validator against tx.fhir.org. The code is the DAK's; only the display text is updated.
DISPLAY_NOW = {("http://id.who.int/icd/release/11/mms", "AB11.3"): "Mastoiditis, unspecified as acute or chronic"}


def clean_title(t):
    """First line of the DAK's title, without synonym or index-term notes."""
    t = (t or "").split("\n")[0]
    return re.sub(r"\s*\((index term|synonym)[^)]*\)", "", t, flags=re.I).strip()


def record_codings(maps, systems):
    """Codings safe to put on a record: DAK says Equivalent and gives exactly one code."""
    out = []
    for name in systems:
        m = maps.get(name)
        if m and m["equivalence"] == "equivalent" and len(m["codes"]) == 1:
            url, code = SYSTEMS[name]["url"], m["codes"][0]
            out.append({"system": url, "code": code, "display": DISPLAY_NOW.get((url, code), clean_title(m["title"]))})
    return out


def why_not(m):
    """Plain reason a mapping is not put on the record."""
    if not m or not m["codes"]:
        return "No code in the DAK (not classifiable / unmatched)"
    if m["equivalence"] != "equivalent":
        return f"DAK says the match is {m['dakEquivalence'].lower() or 'not exact'}"
    if len(m["codes"]) > 1:
        return f"DAK gives {len(m['codes'])} alternative codes"
    return ""


if __name__ == "__main__":
    import json
    t = load()
    for de in ("CHE.B23.DE90", "CHE.B23.DE91", "CHE.B23.DE33", "CHE.B19S2.DE01", "CHE.B13S1.DE02", "CHE.A.DE02"):
        print(de, json.dumps(t.get(de), ensure_ascii=False)[:600])
