"""Build test patients from an extracted DAK table, with the expected result for each.

Two sets per table:
  rule-*  one child per DAK rule row, built to satisfy that row (expected: whatever the table gives)
  grid-*  every combination of the table's inputs (including "not recorded") at a set of ages;
          the expected result comes from evaluate() below, a direct reading of the parsed table
          that does not use the generated CQL.

Each case carries the exact FHIR R4 Bundle (Patient + Observations) the engine is given.

Writes build/<key>/cases.json. Usage: python3 check/make_cases.py [key ...]
"""
import itertools
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {c["key"]: c for c in json.loads((ROOT / "tables.json").read_text())}
FIXED_NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)  # evaluation time passed to the engine
CODESYSTEM = "https://haskewc.github.io/ccc-dak-jaundice-l3/CodeSystem/dak-data-elements"
BIRTH_TIME_EXT = "http://hl7.org/fhir/StructureDefinition/patient-birthTime"


def load_table(key):
    return json.loads((ROOT / f"build/{key}/decision-table.json").read_text())


# ---------------------------------------------------------------- reference reading of the table

def months_between(b, n):
    m = (n.year - b.year) * 12 + n.month - b.month
    return m - 1 if n.day < b.day else m


def ages(birth, now, have_birth_time=True):
    days = (now.date() - birth.date()).days
    if have_birth_time:
        hours = int((now - birth).total_seconds() // 3600)
    else:  # same fallback the CQL documents: day 2+ only, as a lower bound
        hours = days * 24 if days >= 2 else None
    return {"hours": hours, "days": days, "months": months_between(birth.date(), now.date())}


def in_band(band, a):
    for side, ok in (("low", lambda v, x, inc: v >= x if inc else v > x),
                     ("high", lambda v, x, inc: v <= x if inc else v < x)):
        if side in band:
            b = band[side]
            v = a[b["unit"]]
            if v is None or not ok(v, b["value"], b["inclusive"]):
                return False
    return True


def evaluate(table, a, obs):
    """Rules that fire for ages a and observations obs {element: value or None}.
    Rules are read in sheet order, so an exclusion sees the outputs of the rows above it."""
    if not in_band(table["scope"]["band"], a):
        return []
    fired, outputs = [], set()
    for r in table["rules"]:
        ok = True
        for c in r["conditions"]:
            t = c["type"]
            if t == "age":
                ok = in_band(c["band"], a)
            elif t == "exclusion":
                ok = c["value"] not in outputs
            else:
                v = obs.get(c["element"])
                want = c["value"]["code"] if t in ("coding", "option") else c["value"]
                ok = v is not None and v == want
            if not ok:
                break
        if ok:
            fired.append(r["id"])
            outputs |= {o["label"] for o in r["outputs"]}
    # an exclusion must not name an output produced only by a later row
    order = [o["label"] for r in table["rules"] for o in r["outputs"]]
    for r in table["rules"]:
        for c in r["conditions"]:
            if c["type"] == "exclusion":
                assert order.index(c["value"]) < order.index(r["outputs"][0]["label"]), "exclusion order"
    return fired


def outputs_for(table, fired):
    codes = []
    for r in table["rules"]:
        if r["id"] in fired:
            codes += [f'{o["code"]} {o["label"]}' for o in r["outputs"]]
    return sorted(set(codes))


# ---------------------------------------------------------------- FHIR test data

def iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


def bundle(case_id, birth, obs, now, have_birth_time=True):
    patient = {"resourceType": "Patient", "id": case_id, "birthDate": birth.date().isoformat()}
    if have_birth_time:
        patient["_birthDate"] = {"extension": [{"url": BIRTH_TIME_EXT, "valueDateTime": iso(birth)}]}
    entries = [{"fullUrl": f"Patient/{case_id}", "resource": patient}]
    for i, (de, v) in enumerate(sorted(obs.items())):
        if v is None:
            continue
        o = {"resourceType": "Observation", "id": f"{case_id}-o{i}", "status": "final",
             "subject": {"reference": f"Patient/{case_id}"},
             "code": {"coding": [{"system": CODESYSTEM, "code": de}]},
             "effectiveDateTime": iso(now)}
        if isinstance(v, bool):
            o["valueBoolean"] = v
        else:
            o["valueCodeableConcept"] = {"coding": [{"system": CODESYSTEM, "code": v}]}
        entries.append({"fullUrl": f"Observation/{o['id']}", "resource": o})
    return {"resourceType": "Bundle", "type": "collection", "entry": entries}


def representative_age(table, band, now):
    """A birth time well inside the band, intersected with the sheet scope (30-day months)."""
    to_h = {"hours": 1, "days": 24, "months": 24 * 30}
    scope = table["scope"]["band"]
    lo = max([b["value"] * to_h[b["unit"]] for b in (band.get("low"), scope.get("low")) if b] or [0])
    hi = min(b["value"] * to_h[b["unit"]] for b in (band.get("high"), scope.get("high")) if b)
    return now - timedelta(hours=(lo + hi) / 2)


def input_values(table):
    values = {}
    for r in table["rules"]:
        for c in r["conditions"]:
            if c["type"] == "boolean":
                values.setdefault(c["element"], [True, False, None])
            elif c["type"] in ("coding", "option"):
                values.setdefault(c["element"], [None])
                if c["value"]["code"] not in values[c["element"]]:
                    values[c["element"]].append(c["value"]["code"])
    return values


def build_cases(key, now=FIXED_NOW, grid=True):
    table, cfg = load_table(key), CONFIG[key]
    cases = []
    for r in table["rules"]:
        band = next((c["band"] for c in r["conditions"] if c["type"] == "age"), {})
        birth = representative_age(table, band, now)
        obs = {c["element"]: (c["value"]["code"] if c["type"] in ("coding", "option") else c["value"])
               for c in r["conditions"] if c["type"] not in ("age", "exclusion")}
        fired = evaluate(table, ages(birth, now), obs)
        assert r["id"] in fired, f"case builder could not satisfy {r['id']}"
        short = r["id"].split(".")[-1]
        cases.append({"id": f"rule-{short}", "kind": "rule", "rule": r["id"],
                      "expectRules": fired, "expectOutputs": outputs_for(table, fired),
                      "describe": {"ageHours": ages(birth, now)["hours"], **obs},
                      "bundle": bundle(f"{key}-rule-{short}", birth, obs, now)})
    if not grid:
        return table, cases
    values = input_values(table)
    names = sorted(values)
    n = 0
    for (alabel, hours), have_bt in itertools.product(cfg["gridAgesHours"].items(), (True, False)):
        if not have_bt and alabel not in cfg["noBirthTimeAges"]:
            continue
        birth = now - timedelta(hours=hours)
        a = ages(birth, now, have_bt)
        for combo in itertools.product(*(values[e] for e in names)):
            obs = dict(zip(names, combo))
            fired = evaluate(table, a, obs)
            n += 1
            cases.append({"id": f"grid-{n:04d}", "kind": "grid",
                          "inScope": in_band(table["scope"]["band"], a),
                          "describe": {"age": alabel, "birthTime": have_bt, **obs},
                          "expectRules": fired, "expectOutputs": outputs_for(table, fired),
                          "bundle": bundle(f"{key}-grid-{n:04d}", birth, obs, now, have_bt)})
    return table, cases


def main():
    for key in sys.argv[1:] or list(CONFIG):
        table, cases = build_cases(key)
        out = {"key": key, "library": table["library"], "now": FIXED_NOW.isoformat(), "cases": cases}
        (ROOT / f"build/{key}/cases.json").write_text(json.dumps(out, indent=1))
        n_rule = sum(c["kind"] == "rule" for c in cases)
        print(f"{key}: {len(cases)} cases ({n_rule} rule cases, {len(cases) - n_rule} grid cases)")


if __name__ == "__main__":
    main()
