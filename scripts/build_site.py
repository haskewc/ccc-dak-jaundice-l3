"""Build docs/data/<key>.json, the data the interactive page (docs/index.html) reads.

Everything on the page comes from the pipeline's own outputs: the extracted table, the generated
CQL and PlanDefinition, the check results and the recorded PlanDefinition/$apply runs.

Usage: python3 scripts/build_site.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "tables.json").read_text())
REPO = "https://github.com/haskewc/ccc-dak-jaundice-l3/blob/main"


def read(p):
    return json.loads((ROOT / p).read_text())


def cql_defines(cql):
    """Map 'define "Name":' -> full text of that definition (with the comment block above it)."""
    out, blocks = {}, re.split(r"\n(?=(?:/\*|//|define ))", cql)
    pending = []
    for b in blocks:
        if b.startswith("define "):
            name = re.match(r'define "((?:[^"\\]|\\.)*)"', b).group(1)
            out[name] = ("\n".join(pending) + "\n" if pending else "") + b.rstrip()
            pending = []
        elif b.startswith("/*"):
            pending = [b.rstrip()]
        else:
            pending = []
    return out


def slim_elm(o):
    """ELM without annotations, locators and local IDs: the browser engine does not need them."""
    if isinstance(o, dict):
        return {k: slim_elm(v) for k, v in o.items() if k not in ("annotation", "locator", "localId")}
    if isinstance(o, list):
        return [slim_elm(i) for i in o]
    return o


def tx_notes():
    """What the HL7 validator (against tx.fhir.org) said about specific codes, from check/VALIDATION.txt."""
    notes = {}
    path = ROOT / "check/VALIDATION.txt"
    if not path.exists():
        return notes
    for line in path.read_text().splitlines():
        m = re.search(r"The concept '([^']+)' has a status of inactive", line)
        if m:
            notes[m.group(1)] = "Inactive in current SNOMED CT (validator: its use should be reviewed)"
        m = re.search(r"Target Code System (\S+) doesn't have all content", line)
        if m:
            notes[m.group(1)] = "The terminology server cannot check codes in this system"
        m = re.search(r"The codes (\S+) and (\S+) are both mapped to (\S+) as 'equivalent'", line)
        if m:
            notes[f"{m.group(1)}|{m.group(3)}"] = f"{m.group(2)} is mapped to the same code as 'equivalent'"
            notes[f"{m.group(2)}|{m.group(3)}"] = f"{m.group(1)} is mapped to the same code as 'equivalent'"
    return notes


def band_for(output, rules):
    if output["role"] == "qualifier":
        return "yellow"
    if output["label"].lower().startswith("no "):
        return "green"
    ann = " ".join(r["annotation"] or "" for r in rules if any(o["code"] == output["code"] for o in r["outputs"]))
    return "pink" if "referred" in ann.lower() else "yellow"


def main():
    out_dir = ROOT / "docs/data"
    (out_dir / "elm").mkdir(parents=True, exist_ok=True)
    for name in ["FHIRHelpers"] + [c["library"] for c in CONFIG]:
        (out_dir / f"elm/{name}.json").write_text(json.dumps(slim_elm(read(f"output/elm/{name}.json")), separators=(",", ":")))
    index = []
    for cfg in CONFIG:
        key, lib = cfg["key"], cfg["library"]
        t = read(f"build/{key}/decision-table.json")
        cql = (ROOT / f"output/cql/{lib}.cql").read_text()
        defs = cql_defines(cql)
        pd = read(f"output/fhir/PlanDefinition-{lib}.json")
        cases = read(f"build/{key}/cases.json")["cases"]
        actual = {a["id"]: a for a in read(f"build/{key}/actual.json")}
        apply = read(f"build/{key}/apply.json")

        inputs = {}
        for r in t["rules"]:
            for c in r["conditions"]:
                if c["type"] in ("boolean", "coding", "option"):
                    e = inputs.setdefault(c["element"], {"id": c["element"], "label": c["elementLabel"],
                                                        "type": c["type"], "options": []})
                    if c["type"] in ("coding", "option") and c["value"] not in e["options"]:
                        e["options"].append(c["value"])
        outputs = {}
        for r in t["rules"]:
            for o in r["outputs"]:
                outputs.setdefault(o["code"], {"code": o["code"], "label": o["label"], "role": o["role"],
                                               "band": band_for(o, t["rules"]),
                                               "cql": defs.get(o["label"], "")})
        uses_hours = any(c["type"] == "age" and any(b and b["unit"] == "hours" for b in (c["band"].get("low"), c["band"].get("high")))
                         for r in t["rules"] for c in r["conditions"])
        presets = []
        for c in cases:
            if c["kind"] == "rule":
                presets.append({"label": f"{c['rule'].split('.')[-1]} example", "rule": c["rule"],
                                "ageHours": c["describe"]["ageHours"],
                                "values": {k: v for k, v in c["describe"].items() if k.startswith("CHE.")}})
        mism = sum(1 for c in cases if sorted(c["expectRules"]) != actual[c["id"]]["rules"]
                   or c["expectOutputs"] != actual[c["id"]]["outputs"])
        quals = {f'{o["code"]} {o["label"]}' for o in outputs.values() if o["role"] == "qualifier"}
        full = [c for c in cases if c["kind"] == "grid" and c["inScope"]
                and all(v is not None for k, v in c["describe"].items() if k.startswith("CHE."))]
        data = {
            "key": key, "library": lib, "title": cfg["title"], "ageGroup": cfg["ageGroup"],
            "decisionId": t["decisionId"], "businessRule": t["businessRule"], "trigger": t["trigger"],
            "sheet": t["source"]["sheet"], "block": t["source"]["block"],
            "ruleRange": f"{t['rules'][0]['id'].split('.')[-1]}-{t['rules'][-1]['id'].split('.')[-1]}",
            "scope": t["scope"], "usesHours": uses_hours,
            "inputs": list(inputs.values()),
            "outputs": sorted(outputs.values(), key=lambda o: o["code"]),
            "rules": [{"id": r["id"], "row": r["row"], "conditions": r["conditions"],
                       "outputs": [o["code"] for o in r["outputs"]], "cql": defs[f"Rule {r['id']}"]}
                      for r in t["rules"]],
            "cqlInputs": "\n\n".join(defs[n] for n in ["Age in hours", "Age in days", "Age in months", "In scope"]
                                     + [e["label"] for e in inputs.values()] if n in defs),
            "presets": presets,
            "findings": read(f"build/{key}/source-findings.json"),
            "check": {"cases": len(cases), "mismatches": mism, "fullyRecorded": len(full),
                      "gaps": sum(1 for c in full if not c["expectOutputs"]),
                      "multi": sum(1 for c in cases if c["kind"] == "grid"
                                   and len([o for o in c["expectOutputs"] if o not in quals]) > 1)},
            "apply": {"summary": apply["summary"],
                      "runs": [r for r in apply["results"] if r["kind"] == "rule"]},
            "planDefinition": pd,
            "questionnaire": read(f"output/fhir/Questionnaire-{lib}.json"),
            "terminology": read(f"build/{key}/terminology.json"),
            "terminologyChecks": tx_notes(),
            "formFindings": read(f"build/{key}/form-findings.json"),
            "elm": f"data/elm/{lib}.json",
            "files": {"cql": f"{REPO}/output/cql/{lib}.cql",
                      "planDefinition": f"{REPO}/output/fhir/PlanDefinition-{lib}.json",
                      "library": f"{REPO}/output/fhir/Library-{lib}.json",
                      "report": f"{REPO}/check/REPORT-{key}.md",
                      "questionnaire": f"{REPO}/output/fhir/Questionnaire-{lib}.json"},
        }
        (out_dir / f"{key}.json").write_text(json.dumps(data, ensure_ascii=False))
        index.append({"key": key, "title": cfg["title"], "ageGroup": cfg["ageGroup"]})
        print(f"docs/data/{key}.json ({(out_dir / f'{key}.json').stat().st_size // 1024} KB)")
    (out_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False))


if __name__ == "__main__":
    main()
