# CCC DAK decision table → CQL and FHIR PlanDefinition: young-infant jaundice

One decision table from the WHO SMART Guidelines **Clinical Care in Crisis (CCC) DAK**, turned into
executable CQL and a FHIR R4 PlanDefinition, checked against the source, and compared with the
published CCC L3 implementation guide.

**Try it:** <https://haskewc.github.io/ccc-dak-jaundice-l3/>. An interactive page where you set a baby's age and signs and see which DAK rule fires, with how the logic was built and checked. Source: [`docs/index.html`](docs/index.html).

## The problem

A DAK (L2) states decision logic as spreadsheet rows: IF these inputs, THEN this classification. The
L3 implementation guide is supposed to carry the same logic as computable artefacts (CQL in FHIR
Libraries, PlanDefinitions). The questions here are whether a DAK table can be converted to L3
mechanically and with every step traceable, how to show the result matches the source, and how it
compares with the L3 that WHO has published.

## Sources (all public)

| | |
|---|---|
| DAK (L2) v1.0.0 | <https://smart.who.int/dak-ccc/> - [decision-support logic.xlsx](https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx), [core data dictionary.xlsx](https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx); repo [smart-dak-ccc](https://github.com/WorldHealthOrganization/smart-dak-ccc) |
| L3 IG (CI build, 19 Nov 2026) | <https://worldhealthorganization.github.io/smart-ccc/> ("IMCI in emergencies", `smart.who.int.ccc#0.1.0`); repo [smart-ccc](https://github.com/WorldHealthOrganization/smart-ccc) @ `73cfeb5`. No formal release exists at `smart.who.int/ccc`. |

The table: **CHE.DT.02 "Classify – Young infant"**, sheet `CHE.B23.Classifications <2m`, the jaundice
block, rules **CL21-CL27** (7 rules, 21 conditions, 4 classifications). It is small enough to check by
hand. It still has age bands in hours, days and months, a coded input, merged cells, and an output
with a qualifier.

## Approach

```
DAK xlsx ──extract.py──▶ build/decision-table.json ──generate.py──▶ output/cql/*.cql
   │                     (+ build/source-findings.json)              output/fhir/Library-*.json (CQL + ELM)
   └─ data dictionary ─┘                                             output/fhir/PlanDefinition-*.json
                                                                     output/fhir/CodeSystem-*.json
                                                                          │
scripts/validate.sh ── HL7 FHIR validator 7.0.8 (R4) on output/fhir ──────────────▶ check/VALIDATION.txt
check/make_cases.py ── 475 synthetic infants + expected result ──▶ cql-execution ──▶ check/REPORT.md
compare/            ── L3 CQL compiled; L3 logic scored on the same cases ─────────▶ compare/COMPARISON.md
```

1. **Extract** (`scripts/extract.py`). The rules are parsed from the cell text. Nothing is
   hand-coded per rule. Merged cells are followed: CL25 inherits CL24's first three inputs, and
   CL21-CL23 share one output cell. Input labels are resolved to DAK data element IDs through the
   core data dictionary (`"Yellow skin"` → `CHE.B19S2.DE01`). Output codes are checked against the
   dictionary. Age is the one hand-mapped element: it is calculated in the DAK (`CHE.A.DE07`, from
   date of birth `DE05` and time of birth `DE06`).
2. **Generate** (`scripts/generate.py`):
   - one CQL definition per DAK row, named by rule ID, with the original cell text in a comment above it;
   - one definition per output, the OR of the rows that produce it;
   - a missing input never fires a rule;
   - the PlanDefinition is an `eca-rule` with one action per classification, whose applicability
     condition is the CQL definition, and the DAK annotation as `textEquivalent`;
   - the Library carries the CQL and the compiled ELM;
   - a CodeSystem lists the 10 DAK data element IDs the logic uses, so every code can be validated.
3. **Check** (`check/`). Two sets of synthetic infants are generated from the extracted table. The
   first has one infant per rule, built to satisfy that rule. The second is a grid of 9 ages × yellow
   skin × palms/soles × onset, including "not recorded", with and without a time of birth. A small
   Python reading of the table gives the expected classification. The generated CQL is compiled
   (CQL translator 4.7.0) and run in `cql-execution`, and the two are diffed.
4. **Compare with the L3** (`compare/`). The L3's CQL is compiled with the same translator. Its
   jaundice rules, as written, are scored on the same grid.

## Results

- **Generated CQL vs DAK table: 475 of 475 cases agree.** The CQL compiles with 0 errors and 0 warnings, and every rule fires somewhere in the grid. See [`check/REPORT.md`](check/REPORT.md).
- **FHIR validation: 0 errors, 0 warnings** on the CodeSystem, Library and PlanDefinition (HL7 FHIR
  validator 7.0.8, FHIR R4, terminology checked against tx.fhir.org). One information note remains: the
  validator cannot find a definition for the FHIRHelpers library canonical, which is not part of base
  FHIR. Output: [`check/VALIDATION.txt`](check/VALIDATION.txt).

  The first run reported 7 errors, all "Example URLs are not allowed": the codes used a placeholder
  `http://example.org` code system. There were also 2 warnings for missing narrative. Fixed by moving
  the canonicals to this project's own base (`https://haskewc.github.io/ccc-dak-jaundice-l3`),
  generating a real CodeSystem for the DAK codes, and adding narrative to each resource.
- **The DAK table itself has errors** (`build/source-findings.json`):
  - CL24/25 output code `CHE.B23.DE9` does not exist; the label "Jaundice" is `DE91`.
  - CL27 output "No jaundice" is coded `CHE.B23.DE92`, which the dictionary defines as "Prolonged jaundice"; "No jaundice" is `DE93`.
  - `DE92` is therefore used for two different outputs.
  - The header row labels inputs from column C, but the rows start their inputs in column B.

  The generator takes the code from the dictionary match on the label, and says so in the
  PlanDefinition.
- **Coverage.** With a time of birth recorded, every combination of the four jaundice inputs is
  classified exactly once. Without one, a jaundiced infant on day 0-1 whose onset is not "<24 h" falls
  through every rule. The DAK has a time-of-birth element, but the tables don't say what to do when it
  is missing.

## What worked

- Treating the spreadsheet as data. Following merged cells and resolving labels through the
  dictionary removed all hand transcription of rules, and it is what exposed the wrong codes.
- One CQL definition per DAK row, named by rule ID. Each CQL line can be traced to a cell, and the
  engine can report which rows fired.
- Testing against an independent reading of the table over a full grid, not a few hand-picked cases.
  It found one real bug (below) that the per-rule cases missed.
- Public tooling only, all pinned: the CQF translator in Docker, `cql-execution` 3.3.2 and
  `cql-exec-fhir` 2.1.6 in Node.

## What failed or needed fixing

- **`AgeInDays()` at the 21-day boundary.** The first version used CQL's `AgeInDays()`. The translator
  expands it to `CalculateAge(ToDateTime(birthDate))` against `Now()`. A day-precision birth date
  measured against a timestamp gives an *uncertainty* (20..21 on day 21), so `>= 21` is null and
  CL26 (prolonged jaundice) silently fails to fire on the boundary day. The grid caught it (4
  mismatches). The fix is date arithmetic (`days between Patient.birthDate and Today()`), which is
  also how the DAK defines age. Worth knowing for any DAK with day cut-offs.
- **Hours.** "<24 hours" needs a time of birth. FHIR `Patient.birthDate` is a date, so the CQL reads
  the `patient-birthTime` extension (DAK `CHE.A.DE06`). Without it, age in hours is left null on
  day 0-1 instead of guessed.
- **No DAK code system.** The DAK has data element IDs but publishes no FHIR CodeSystem. This repo
  generates its own (`CodeSystem-dak-data-elements.json`, a fragment with only the codes used) under
  this project's canonical base. A real L3 needs a WHO canonical one.
- **Not done here:**
  - The PlanDefinition has not been `$apply`-ed on a FHIR server. The check runs the CQL directly.
  - Only the jaundice block of one table was converted. The extractor is general for this sheet
    format, but other blocks (e.g. "Classification != ..." rules) need operators it does not yet map.
- The check proves the CQL matches *the extracted table*. Whether the extraction matches the
  authors' intent was checked by hand against the cells (the cell text is printed beside each rule in
  the CQL). The test cannot prove that.

## Run it

Needs Python 3, Node 18+ and Docker.

```sh
./run.sh
```

This fetches the sources (the DAK files are checksum-pinned), starts the CQL translator container,
extracts, generates, compiles, runs the 475 cases, writes `check/REPORT.md`, compiles the L3 CQL, and
scores it. Committed outputs: `build/decision-table.json`, `build/source-findings.json`, `output/`,
`check/REPORT.md`, `check/VALIDATION.txt`, `compare/`.

To validate the FHIR resources (downloads the ~200 MB validator once into `.cache/`):

```sh
./scripts/validate.sh
```

## Licence

The DAK and IG content are © World Health Organization, under
[CC BY-NC-SA 3.0 IGO](https://creativecommons.org/licenses/by-nc-sa/3.0/igo/). The files derived from
them here (`build/decision-table.json`, `output/`) are adaptations under the same licence. This is not
a WHO product, and WHO does not endorse it.
