"""Score the published L3's jaundice logic against the DAK on the same test grid.

The L3 jaundice logic cannot be executed: its Library resources carry no CQL or ELM, and the CQL
source does not compile (see compare/l3-compile.txt). This script therefore encodes the L3 logic
*as written* in the source, one line per L3 element, and runs it on the grid cases from
check/make_cases.py. The reading is ours; where the L3 is ambiguous the note says so.

Writes compare/l3-vs-dak.json. Usage: python3 compare/l3_reading.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
cases = json.loads((ROOT / "build/jaundice/cases.json").read_text())["cases"]
SKIN, PALMS = "CHE.B19S2.DE01", "CHE.B19S2.DE02"

# L3 source: input/cql/Cccb23classificationm.cql and Questionnaire Ccc.b23.classification.m (commit 73cfeb5)
#   DL-G-CL2-13-14  '"Yellow Skin" = true'                      -> item Ccc.B23.DE87 "Severe Jaundice"
#   DL-G-CL2-15-43  '"Yellow Palms or Yellow Soles" = false'    -> item Ccc.B23.DE88 "Jaundice"
#   DL-G-CL2-17     '"Yellow Skin" = false and "Yellow Palms or Yellow Soles" = false'
#                                                               -> item Ccc.B23.DE89 "No Jaundice"
#   DL-G-CL2-13a    '"ageindays" < 1' and DL-G-CL2-14 are declared but not combined with anything.
#   Onset (Ccc.B19S2.DE04) is asked only for 2-20 days, yellow skin, no yellow palms/soles, and is
#   not used by any classification. There is no "Prolonged jaundice".
# The classification page applies to all <2 months (PlanDefinition action Cccdt12: AgeInMonths() < 2).
L3_TO_DAK = {"Severe Jaundice": "CHE.B23.DE90 Severe jaundice", "Jaundice": "CHE.B23.DE91 Jaundice",
             "No Jaundice": "CHE.B23.DE93 No jaundice"}


def l3(obs):
    out = []
    if obs.get(SKIN) is True:
        out.append("Severe Jaundice")
    if obs.get(PALMS) is False:
        out.append("Jaundice")
    if obs.get(SKIN) is False and obs.get(PALMS) is False:
        out.append("No Jaundice")
    return sorted(L3_TO_DAK[x] for x in out)


rows = []
for c in cases:
    d = c["describe"]
    if c["kind"] != "grid" or d["age"] == "70d" or not d["birthTime"]:
        continue
    if any(v is None for k, v in d.items() if k.startswith("CHE.")):
        continue  # every jaundice input recorded
    dak = sorted(o for o in c["expectOutputs"] if "Prolonged" not in o)
    got = l3(d)
    rows.append({"case": c["id"], "inputs": d, "dak": c["expectOutputs"], "l3": got, "agree": got == dak})

agree = sum(r["agree"] for r in rows)
summary = {"points": len(rows), "agree": agree, "disagree": len(rows) - agree,
           "note": "agree ignores the DAK 'Prolonged jaundice' qualifier, which the L3 does not have"}
(ROOT / "compare/l3-vs-dak.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
print(summary)
seen = set()
for r in rows:
    if not r["agree"]:
        key = (tuple(r["dak"]), tuple(r["l3"]))
        if key not in seen:
            seen.add(key)
            print(" ", r["inputs"], "\n    DAK:", r["dak"], "\n    L3: ", r["l3"])
