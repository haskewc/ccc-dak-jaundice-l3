"""Build test patients from the extracted DAK table, with the expected result for each.

Two sets:
  rule-*  one infant per DAK rule row, built to satisfy that row (expected: that row's outputs)
  grid-*  every combination of age x yellow skin x palms/soles x onset, including "not recorded";
          the expected result comes from evaluate() below, a direct reading of the parsed table
          that does not use the generated CQL.

Writes build/cases.json. Usage: python3 check/make_cases.py
"""
import itertools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = json.loads((ROOT / "build/decision-table.json").read_text())
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)  # fixed evaluation time, passed to the engine
CODESYSTEM = "https://haskewc.github.io/ccc-dak-jaundice-l3/CodeSystem/dak-data-elements"
BIRTH_TIME_EXT = "http://hl7.org/fhir/StructureDefinition/patient-birthTime"


# ---------------------------------------------------------------- reference reading of the table

def months_between(b, n):
    m = (n.year - b.year) * 12 + n.month - b.month
    return m - 1 if n.day < b.day else m


def ages(birth, have_birth_time=True):
    days = (NOW.date() - birth.date()).days
    if have_birth_time:
        hours = int((NOW - birth).total_seconds() // 3600)
    else:  # same fallback the CQL documents: day 2+ only, as a lower bound
        hours = days * 24 if days >= 2 else None
    return {"hours": hours, "days": days, "months": months_between(birth.date(), NOW.date())}


def in_band(band, a):
    for side, ok in (("low", lambda v, x, inc: v >= x if inc else v > x),
                     ("high", lambda v, x, inc: v <= x if inc else v < x)):
        if side in band:
            b = band[side]
            v = a[b["unit"]]
            if v is None or not ok(v, b["value"], b["inclusive"]):
                return False
    return True


def evaluate(a, obs):
    """Rules that fire for ages a and observations obs {element: value or None}."""
    if not in_band(TABLE["scope"]["band"], a):
        return []
    fired = []
    for r in TABLE["rules"]:
        ok = True
        for c in r["conditions"]:
            if c["type"] == "age":
                ok = in_band(c["band"], a)
            else:
                v = obs.get(c["element"])
                want = c["value"]["code"] if c["type"] == "coding" else c["value"]
                ok = v is not None and v == want
            if not ok:
                break
        if ok:
            fired.append(r["id"])
    return fired


def outputs_for(fired):
    codes = []
    for r in TABLE["rules"]:
        if r["id"] in fired:
            codes += [f'{o["code"]} {o["label"]}' for o in r["outputs"]]
    return sorted(set(codes))


# ---------------------------------------------------------------- FHIR test data

def bundle(case_id, birth, obs, have_birth_time=True):
    patient = {"resourceType": "Patient", "id": case_id, "birthDate": birth.date().isoformat()}
    if have_birth_time:
        patient["_birthDate"] = {"extension": [{"url": BIRTH_TIME_EXT,
                                                "valueDateTime": birth.isoformat().replace("+00:00", "Z")}]}
    entries = [{"resource": patient}]
    for i, (de, v) in enumerate(sorted(obs.items())):
        if v is None:
            continue
        o = {"resourceType": "Observation", "id": f"{case_id}-o{i}", "status": "final",
             "subject": {"reference": f"Patient/{case_id}"},
             "code": {"coding": [{"system": CODESYSTEM, "code": de}]},
             "effectiveDateTime": NOW.isoformat().replace("+00:00", "Z")}
        if isinstance(v, bool):
            o["valueBoolean"] = v
        else:
            o["valueCodeableConcept"] = {"coding": [{"system": CODESYSTEM, "code": v}]}
        entries.append({"resource": o})
    return {"resourceType": "Bundle", "type": "collection", "entry": entries}


def representative_age(band):
    """A birth time well inside the band (intersected with the sheet scope)."""
    to_h = {"hours": 1, "days": 24, "months": 24 * 30}
    lo = band.get("low", {"value": 0, "unit": "hours"})
    hi = band.get("high", TABLE["scope"]["band"]["high"])
    lo_h, hi_h = lo["value"] * to_h[lo["unit"]], min(hi["value"] * to_h[hi["unit"]], 59 * 24)
    return NOW - timedelta(hours=(lo_h + hi_h) / 2)


def main():
    cases = []
    # one case per rule row
    for r in TABLE["rules"]:
        band = next((c["band"] for c in r["conditions"] if c["type"] == "age"), TABLE["scope"]["band"])
        birth = representative_age(band)
        obs = {c["element"]: (c["value"]["code"] if c["type"] == "coding" else c["value"])
               for c in r["conditions"] if c["type"] != "age"}
        fired = evaluate(ages(birth), obs)
        assert r["id"] in fired, f"case builder could not satisfy {r['id']}"
        cases.append({"id": f"rule-{r['id']}", "kind": "rule", "rule": r["id"],
                      "expectRules": fired, "expectOutputs": outputs_for(fired),
                      "describe": {"ageHours": ages(birth)["hours"], **obs},
                      "bundle": bundle(f"rule-{r['id'].split('.')[-1]}", birth, obs)})

    # the full grid
    elements = {}
    for r in TABLE["rules"]:
        for c in r["conditions"]:
            if c["type"] == "boolean":
                elements.setdefault(c["element"], [True, False, None])
            elif c["type"] == "coding":
                elements.setdefault(c["element"], [None])
                if c["value"]["code"] not in elements[c["element"]]:
                    elements[c["element"]].append(c["value"]["code"])
    age_points = {"6h": timedelta(hours=6), "23h": timedelta(hours=23), "25h": timedelta(hours=25),
                  "10d": timedelta(days=10), "20d": timedelta(days=20, hours=1),
                  "21d": timedelta(days=21, hours=1), "40d": timedelta(days=40), "58d": timedelta(days=58),
                  "70d": timedelta(days=70)}
    names = sorted(elements)
    n = 0
    for (alabel, delta), have_bt in itertools.product(age_points.items(), (True, False)):
        if not have_bt and alabel not in ("6h", "23h", "25h", "10d"):
            continue  # without birth time only the first days differ
        birth = NOW - delta
        for values in itertools.product(*(elements[e] for e in names)):
            obs = dict(zip(names, values))
            fired = evaluate(ages(birth, have_bt), obs)
            n += 1
            cases.append({"id": f"grid-{n:04d}", "kind": "grid",
                          "describe": {"age": alabel, "birthTime": have_bt, **obs},
                          "expectRules": fired, "expectOutputs": outputs_for(fired),
                          "bundle": bundle(f"grid-{n:04d}", birth, obs, have_bt)})
    out = {"now": NOW.isoformat(), "cases": cases}
    (ROOT / "build/cases.json").write_text(json.dumps(out, indent=1))
    print(f"{len(cases)} cases ({len(TABLE['rules'])} rule cases, {n} grid cases)")


if __name__ == "__main__":
    main()
