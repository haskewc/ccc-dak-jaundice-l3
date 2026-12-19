# CCC DAK decision tables → CQL and FHIR PlanDefinitions

Two decision tables from the WHO SMART Guidelines **Clinical Care in Crisis (CCC) DAK**, each turned
into executable CQL and a FHIR R4 PlanDefinition. Each is checked against the source spreadsheet, run
through `PlanDefinition/$apply` on a real FHIR server, and validated. The jaundice table is also
compared with the published CCC L3 implementation guide.

**Try it:** <https://haskewc.github.io/ccc-dak-jaundice-l3/>. An interactive page where you pick a table and describe a child. It shows which DAK rows fire, the exact FHIR Bundle an app would send, the `$apply` request, and the CarePlan that comes back. It also explains how CQL and PlanDefinitions divide the work. Source: [`docs/index.html`](docs/index.html).

**Consultation emulator:** <https://haskewc.github.io/ccc-dak-jaundice-l3/emulator.html>. A tablet app of the kind a health worker would use during a consultation, built from the same DAK artefacts. A panel beside it shows what happens behind each tap. See [the emulator section](#consultation-emulator) below.

## The problem

A DAK (L2) states decision logic as spreadsheet rows: IF these inputs, THEN this classification. The
L3 implementation guide is supposed to carry the same logic as computable artefacts (CQL in FHIR
Libraries, PlanDefinitions). The questions here are:

- whether a DAK table can be converted to L3 mechanically, with every step traceable;
- how to show the result matches the source, both as CQL and when a FHIR server applies it;
- how it compares with the L3 that WHO has published.

## Sources (all public)

| | |
|---|---|
| DAK (L2) v1.0.0 | <https://smart.who.int/dak-ccc/> - [decision-support logic.xlsx](https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx), [core data dictionary.xlsx](https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx); repo [smart-dak-ccc](https://github.com/WorldHealthOrganization/smart-dak-ccc) |
| L3 IG (CI build, 19 Nov 2026) | <https://worldhealthorganization.github.io/smart-ccc/> ("IMCI in emergencies", `smart.who.int.ccc#0.1.0`); repo [smart-ccc](https://github.com/WorldHealthOrganization/smart-ccc) @ `73cfeb5`. No formal release exists at `smart.who.int/ccc`. |

The tables (listed in [`tables.json`](tables.json)), from two different tabs of the workbook:

| Key | Table | Tab | Rules | Why it is a useful test |
|---|---|---|---|---|
| `jaundice` | CHE.DT.02 "Classify – Young infant", Jaundice block | `CHE.B23.Classifications <2m` | CL21-CL27 (7 rules, 4 outputs) | Age bands in hours, days and months; a coded input; an output with a qualifier |
| `ear` | CHE.DT.01 "Classify >=2 months to 59 months", Ear problem block | `CHE.B23.Classifications ≥2m` | CL169-CL175 (7 rules, 4 outputs) | Rules that exclude other classifications (`Classification != "Mastoiditis"`); an input that is one option of a multi-select question; a different column layout |

## How CQL and the PlanDefinition fit together

- **The CQL Library holds the logic.** It has one definition per DAK row (`"Rule CHE.DT.01.CL170"`) and one per
  classification (`"Acute ear infection"`), and it answers "is this true for this patient?".
- **The PlanDefinition holds the workflow.** It defines a "Classify" action for the age group, with one child
  action per classification. Each child carries the classification code and the DAK's advice text.
  Each condition is simply the name of a CQL definition.
- **What a FHIR server does with them.** An app stores the child's data as a Patient plus one
  Observation per answer, coded with the DAK data element IDs. It then calls
  `GET [base]/PlanDefinition/<id>/$apply?subject=Patient/<id>`. The server reads the PlanDefinition,
  runs its CQL Library against that patient's data, and returns a **CarePlan** whose **RequestGroup**
  keeps only the actions whose conditions are true. Those are the classifications to show.

## Approach

```
DAK xlsx ─extract.py─▶ build/<key>/decision-table.json ─generate.py─▶ output/cql/<Lib>.cql
  └ data dictionary ┘  build/<key>/source-findings.json               output/fhir/Library-<Lib>.json (CQL + ELM)
                                                                      output/fhir/PlanDefinition-<Lib>.json
                                                                      output/fhir/CodeSystem-dak-data-elements.json
check/make_cases.py ─ test children (FHIR Bundles) + expected result ─┬▶ cql-execution ─▶ check/REPORT-<key>.md
                                                                      └▶ HAPI FHIR $apply ─▶ check/APPLY.md
scripts/validate.sh ─ HL7 FHIR validator 7.0.8 (R4) ─▶ check/VALIDATION.txt
scripts/questionnaire.py ─ data dictionary ─▶ output/fhir/Questionnaire-<Lib>.json (the consultation form)
scripts/build_site.py ─▶ docs/data/ (+ slim ELM) ─▶ docs/index.html, docs/emulator.html (GitHub Pages)
compare/ ─ L3 CQL compiled; L3 jaundice logic scored on the same cases ─▶ compare/COMPARISON.md
```

1. **Extract** (`scripts/extract.py`). Rules are parsed from the cell text, with nothing hand-coded
   per rule. The extractor:
   - follows merged cells;
   - resolves input labels to DAK data element IDs through the core data dictionary;
   - when a label turns out to be an answer option of a multi-select question, maps it to that
     question ("Ear problem" = TRUE means *Symptoms* (`CHE.B10S1.DE05`) includes Ear problem);
   - checks output codes against the dictionary.

   Age is the one hand-mapped element: the DAK calculates it (`CHE.A.DE07`) from date and time of birth.
2. **Generate** (`scripts/generate.py`):
   - one CQL definition per DAK row, with the original cell text in a comment above it;
   - one definition per output, the OR of its rows;
   - `Classification != "X"` becomes `not "X"`;
   - a missing input never fires a rule;
   - an `eca-rule` PlanDefinition per table and a shared CodeSystem for the DAK codes used.
3. **Check the logic** (`check/make_cases.py`, `run_cql.mjs`, `compare.py`). Each table gets a full
   grid of ages × every input value, including "not recorded", plus one child per rule. A small Python
   reading of the table gives the expected classification. The compiled CQL runs in `cql-execution`.
4. **Run on a FHIR server** (`check/apply.py`). Every test child is loaded into a HAPI FHIR server
   (v8.12.0, clinical reasoning on) and goes through `PlanDefinition/$apply`. The actions returned
   must equal the expected classifications.
5. **Validate** (`scripts/validate.sh`) with the HL7 FHIR validator.
6. **Compare with the L3** (`compare/`, jaundice only).

## Results

| | Jaundice (CHE.DT.02) | Ear problem (CHE.DT.01) |
|---|---|---|
| Test children | 475 | 2,437 |
| Generated CQL vs DAK table | **475 / 475** agree | **2,437 / 2,437** agree |
| `PlanDefinition/$apply` on HAPI FHIR vs DAK table | **475 / 475** agree | **2,437 / 2,437** agree |
| CQL compile (translator 4.7.0) | 0 errors, 0 warnings | 0 errors, 0 warnings |
| Problems found in the DAK source | 4 | 4 |
| Fully recorded combinations with no classification | 6 (only when time of birth is missing) | 0 |
| Fully recorded combinations with two classifications | 0 | 21 |

Reports: [`check/REPORT-jaundice.md`](check/REPORT-jaundice.md), [`check/REPORT-ear.md`](check/REPORT-ear.md),
[`check/APPLY.md`](check/APPLY.md). The recorded server requests and responses for one test child
per rule are in `build/<key>/apply.json` and on the page.

- **FHIR validation: 0 errors, 0 warnings** on the CodeSystem, both Libraries, both
  PlanDefinitions and both Questionnaires. This used HL7 FHIR validator 7.0.8 on FHIR R4, with terminology checked against
  tx.fhir.org. One information note remains: the validator cannot find a definition for the
  FHIRHelpers library canonical, which is not part of base FHIR. Output:
  [`check/VALIDATION.txt`](check/VALIDATION.txt).

  The first run reported 7 errors, all "Example URLs are not allowed": the codes used a placeholder
  `http://example.org` code system. There were also 2 warnings for missing narrative. The fixes:
  - moved the canonicals to this project's own base (`https://haskewc.github.io/ccc-dak-jaundice-l3`);
  - generated a real CodeSystem for the DAK codes;
  - added narrative to each resource.
- **Errors in the DAK source, jaundice** (`build/jaundice/source-findings.json`):
  - CL24/25 output code `CHE.B23.DE9` does not exist; the label "Jaundice" is `DE91`.
  - CL27 "No jaundice" is coded `CHE.B23.DE92`, which the dictionary defines as "Prolonged jaundice";
    "No jaundice" is `DE93`. So `DE92` is used for two outputs.
  - The header row labels inputs from column C, but the rows start their inputs in column B.

  The generator takes each code from the dictionary match on the label, and says so in the
  PlanDefinition.
- **Errors in the DAK source, ear problem** (`build/ear/source-findings.json`):
  - "Ear discharge for how long?" (`CHE.B13S1.DE04`) is typed Boolean in the dictionary, but its
    answers are coded ("Less than 14 days", "14 days or more").
  - The output cell for CL173/174 is missing its closing quote.
  - The two "Chronic ear infection" rows disagree: CL174 excludes Mastoiditis and CL173 does not.
- **Coverage, jaundice.** With a time of birth recorded, every combination of the four inputs is
  classified exactly once. Without one, a jaundiced infant on day 0-1 whose onset is not "<24 h" falls
  through every rule.
- **Coverage, ear problem.** 21 fully recorded combinations get two classifications:
  - Mastoiditis and Chronic ear infection, because of the CL173/CL174 difference above;
  - Acute and Chronic ear infection, when the two duration questions disagree. The rules use both
    "Pus seen draining from the ear for how long?" (a sign) and "Ear discharge for how long?" (a symptom).

## Consultation emulator

[`docs/emulator.html`](docs/emulator.html) shows how the artefacts behave in use. It has two halves
side by side:

- **Left:** a tablet (or phone) app taking a health worker through a consultation.
- **Right: "behind the scenes"**, one step at a time:
  - a fixed strip of eight stages, each with its own colour:
    - **the form:** Questionnaire → QuestionnaireResponse;
    - **the record:** Patient/Encounter/Observation;
    - **decision support:** PlanDefinition → CQL → CarePlan → Condition;
    - **sync:** the FHIR server;
  - one plain sentence saying what just happened, with the check that ran;
  - the FHIR JSON or logic for that step, with what changed highlighted. CQL rows show
    true/false/unknown, and PlanDefinition actions show kept ✓ or dropped ✗.

"Pace" sets the speed: step by step (press "Next step"), slow, normal or fast. While "Play it through"
runs, **Pause** (next to the Play button or in the narration box, or the Space bar) holds the current
step until you press Continue. The tablet waits while
the steps play, so each tap lines up with what it causes. "All steps so far" lets you go back to any
step.

### The form comes from the DAK

`scripts/questionnaire.py` builds an SDC **Questionnaire** per table from the DAK core data
dictionary (`output/fhir/Questionnaire-*.json`). It takes:

- the question wording and help text;
- the answer options, with their DAK codes;
- the required/optional/conditional flags;
- the dictionary's "Conditional logic", which becomes `enableWhen`. Age conditions use hidden age
  items for the DAK's calculated element `CHE.A.DE07`.
- the name validation rule, which becomes a regex.

The app renders this Questionnaire and does not hard-code any question. The Questionnaire also marks
how answers become FHIR resources:
- registration fields go into **Patient** (definition-based extraction);
- each clinical answer becomes an **Observation** coded with its DAK data element ID
  (observation-based extraction).

Those Observations are exactly what the CQL reads.

### A consultation, step by step

1. **Answer entered.** The form engine (SDC) checks it: required, type, allowed options, regex. It
   updates the in-memory QuestionnaireResponse, and shows or hides dependent questions (`enableWhen`).
   Nothing is saved yet.
2. **Screen saved.** The QuestionnaireResponse is checked against the Questionnaire. The answers are
   extracted to Patient/Encounter or Observations and written to the on-device FHIR store, with a
   change queued for sync. In on-tablet mode the CQL then re-runs in the background as a preview, so
   you can watch rules move from "unknown" (missing data) to true/false.
3. **Classification.** The PlanDefinition is applied, and **where depends on the setting**:
   - **On the tablet** (the Android FHIR SDK pattern): the workflow library applies it to the local
     data. This works offline.
   - **On the server:** the tablet must first sync, then call `PlanDefinition/$apply` over the
     network. Offline, classification fails.

   Either way, the CQL decides which actions hold and a CarePlan (with a RequestGroup) comes back.
4. **Confirmation.** Each confirmed classification becomes a **Condition**, coded with its DAK
   classification code, with the Observations as evidence. The CarePlan is stored.
5. **Finish.** The Encounter is closed and the queued changes go to the server as one transaction
   Bundle. The server validates and stores them. Offline, they wait on the tablet until "Sync now".

### Is the FHIR server the Android FHIR SDK?

No. They are different pieces, and the emulator shows both:

- **Android FHIR SDK (on the device):**
  - the form engine is its *SDC library*;
  - the local FHIR store is its *FHIR Engine*, a database on the tablet;
  - its *workflow library* runs CQL and `PlanDefinition/$apply` on the device;
  - it syncs to a server when it can.
- **FHIR server (e.g. HAPI FHIR):** the shared record that devices sync to. With its clinical
  reasoning module it can also run `$apply`. The repository's tests used a HAPI FHIR server
  (`check/apply.py`, 2,912 test children). The emulator's tablet path was not tested on an Android
  device.

### What is real and what is simulated

- **Real:**
  - the Questionnaires, CQL (compiled ELM), PlanDefinitions and CodeSystem are the generated
    artefacts;
  - the CQL runs in the page using `cql-execution` 3.3.2 and `cql-exec-fhir` 2.1.6, bundled into
    `docs/vendor/cql-engine.js` from `check/engine-entry.cjs`;
  - in the browser, that engine gives the expected classification for all 2,912 test children.
- **Simulated in memory:** the device store, the network and the server. Real HAPI FHIR `$apply` runs
  are in `check/APPLY.md`; the emulator builds its CarePlans in the same shape.

### Checks

- **All 10 example consultations end with the expected classification and finish synced.** This was
  tested by driving the page in headless Chromium. The test also covered server mode offline
  (classification refused), server mode online, and tablet mode offline (classified, changes queued).
- **All generated resources validate with 0 errors:** both Questionnaires (with SDC
  3.0.0 loaded), the CodeSystem, both Libraries and both PlanDefinitions.
- **The resources the emulator creates were validated too** ([`check/EMULATOR-VALIDATION.txt`](check/EMULATOR-VALIDATION.txt)):
  - Patient, Encounter, Observations, Conditions and the QuestionnaireResponse (checked against its
    Questionnaire) have 0 errors. The only warnings are best-practice ones: no narrative, no
    Observation performer.
  - **The CarePlan fails FHIR invariant rqg-1** ("must have resource or action but not both"). This is
    the same shape HAPI's `$apply` returns. The PlanDefinition's classification actions have no
    ActivityDefinition, so the RequestGroup's leaf actions carry neither a resource nor sub-actions.
    The emulator shows it as a warning at the server-validation checkpoint. The proper fix is an
    ActivityDefinition per classification, so `$apply` creates a resource for each action.
  - The CPG extension `$apply` adds was not recognised because the CPG implementation guide was not
    loaded for this check.

### More DAK findings from building the form

These are in `build/<key>/form-findings.json`:
- The jaundice onset question's conditional logic refers to "Yellow palms or soles". The element is
  "Yellow palms or yellow soles".
- "Pus seen draining from the ear for how long?" lists the option "Fewer than 14 days", but that
  option's own row is labelled "Less than 14 days".
- The Symptoms option "Fever reported" has no row of its own in the dictionary.
- The dictionary's conditional logic resolves one earlier finding. "Pus seen draining… for how long?"
  is only asked when the caregiver did **not** report ear discharge, so in a real form the two
  duration questions cannot both be answered. The "Acute + Chronic" double classification therefore
  cannot occur, but "Mastoiditis + Chronic" still can (example "DAK edge case" in the emulator).
- Date of birth is optional in the DAK. The emulator requires it, because the decision tables need
  age; the DAK's estimated-age alternative is not modelled.

## Terminology: SNOMED CT, ICD-11, ICD-10, LOINC

The DAK data dictionary maps every data element to ICD-11, ICD-10, LOINC and SNOMED CT. For each
mapping it gives the code(s), a title, a stated equivalence ("Equivalent", "Inexact", "Unmatched")
and comments. `scripts/terminology.py` reads these columns, and the generator then:

- publishes all of them as **`ConceptMap-dak-to-standard-terminologies`**, including inexact and
  ambiguous matches;
- puts a code **on the records** only when the DAK calls it *equivalent* and gives a single code:
  - LOINC and SNOMED CT codes go into the Questionnaire's `item.code`, so each extracted
    Observation carries them next to the DAK ID;
  - SNOMED CT, ICD-11 and ICD-10 codes go into the PlanDefinition's action `code`, so they reach
    the CarePlan from `$apply` (HAPI returns them) and then the Condition.

What the classifications end up with:

| Classification | Codes on the Condition | Why not more |
|---|---|---|
| Mastoiditis | SNOMED 52404001, ICD-11 AB11.3, ICD-10 H70.9 | — |
| Acute ear infection | SNOMED 3110003, ICD-11 AB00, ICD-10 H66.9 | — |
| Chronic ear infection | SNOMED 21186006, ICD-11 AB01, ICD-10 H66.9 | — |
| Severe jaundice | DAK code only | No SNOMED in the DAK; ICD-11 has two alternatives (ME10.1&XS25, KA87.Z&XS25); ICD-10 P59.9 and LOINC are inexact |
| Jaundice | DAK code only | No SNOMED; ICD-11 and ICD-10 each give two codes |
| Prolonged jaundice, No jaundice, No ear infection | DAK code only | No mapping in the DAK / not classifiable |

The HL7 validator checked the codes against tx.fhir.org ([`check/VALIDATION.txt`](check/VALIDATION.txt)).
These are DAK mapping findings:

- **SNOMED CT 16001004** (the DAK's code for "Ear pain") is **inactive** in current SNOMED CT.
- **ICD-11 AB11.3:** the DAK's title ("Mastoiditis, not elsewhere classified", ICD-11 2022-02) no
  longer matches the current display. The generator uses the current one.
- The DAK calls mappings **equivalent** that cannot all be equivalent:
  - Acute and Chronic ear infection share **ICD-10 H66.9** (the DAK's comment acknowledges it).
  - "Jaundice" has two ICD-11 and two ICD-10 codes.
  - "Yellow skin" and the "Jaundice" classification share **LOINC LA7450-5** (an answer code).
  - "Yellow skin" is also mapped to a LOINC answer *list* (LL3918-1).
- **ICD-10 and ICD-11 codes could not be checked**, because tx.fhir.org does not hold their content.
  SNOMED CT and LOINC codes were checked.

All 9 generated resources pass with 0 errors. These findings remain as warnings on the ConceptMap and
on the ear Questionnaire (the inactive code).

The emulator shows this in a **Codes (ConceptMap)** stage. When a classification is confirmed, a
table shows, per terminology, what the DAK maps it to, the DAK's equivalence and comment, the
terminology server's notes, and whether the code goes on the Condition and why not. The Condition then
appears with the codes highlighted. Observations with standard codes are shown the same way.

## What worked

- **Treating the spreadsheet as data.** Following merged cells and resolving labels through the
  dictionary removed all hand transcription of rules. It is also what exposed the wrong codes and
  types.
- **Adding the second table was mostly configuration.** It needed a `tables.json` entry and three
  general extensions: exclusion rules, multi-select options, and a dictionary type that doesn't
  match its answers. The jaundice CQL logic did not change.
- **One CQL definition per DAK row, named by rule ID.** Each CQL line can be traced to a cell, and the
  engine can report which rows fired.
- **Testing against an independent reading of the table over a full grid, not a few hand-picked cases.**
  It found one real bug (below), and the double classifications in the ear table.
- **Running the PlanDefinition on a real server.** HAPI FHIR's `$apply` worked first time with the
  generated resources. All 2,912 test children returned exactly the expected actions.
- **Public tooling only, all pinned:** the CQF translator and HAPI FHIR in Docker, and
  `cql-execution` 3.3.2 and `cql-exec-fhir` 2.1.6 in Node.

## What failed or needed fixing

- **`AgeInDays()` at the 21-day boundary.** The first version used CQL's `AgeInDays()`, which the
  translator expands to `CalculateAge(ToDateTime(birthDate))` against `Now()`. A day-precision birth
  date measured against a timestamp gives an *uncertainty* (20..21 on day 21). So `>= 21` is null,
  and CL26 (prolonged jaundice) silently fails to fire on the boundary day.
  - The grid caught it (4 mismatches).
  - The fix is date arithmetic (`days between Patient.birthDate and Today()`), which is also how the
    DAK defines age.
- **Hours.** "<24 hours" needs a time of birth. FHIR `Patient.birthDate` is a date, so the CQL reads
  the `patient-birthTime` extension (DAK `CHE.A.DE06`). Without it, age in hours is left null on
  day 0-1 instead of guessed.
- **No DAK code system.** The DAK has data element IDs but publishes no FHIR CodeSystem. This repo
  generates its own (`CodeSystem-dak-data-elements.json`, a fragment with only the codes used) under
  this project's canonical base. A real L3 needs a WHO canonical one.
- **Server clock.** `$apply` evaluates age against the server's clock, so `check/apply.py` rebuilds
  the test children relative to the time of the run. A run that straddles midnight UTC could shift
  a boundary case by a day.
- **Not done here:**
  - Only two blocks were converted. Blocks with numeric thresholds or calculated inputs (e.g. the
    malnutrition z-scores) would need more condition types.
  - The PlanDefinition's actions carry the classification code and advice text. They do not create
    resources (e.g. a Condition) through `definitionCanonical`/`dynamicValue`.
- **What the checks prove.** They show the CQL and the server match *the extracted table*. Whether
  the extraction matches the authors' intent was checked by hand against the cells (the cell text is
  printed beside each rule in the CQL). The tests cannot prove that.

## Run it

Needs Python 3, Node 18+ and Docker.

```sh
./run.sh
```

`run.sh` does the following:

- fetches the sources (the DAK files are checksum-pinned);
- starts the CQL translator and HAPI FHIR containers;
- extracts, generates and compiles both tables;
- runs every test child through the CQL engine and through `$apply`;
- compiles and scores the L3;
- rebuilds `docs/data/` and the browser CQL engine (`docs/vendor/cql-engine.js`).

Committed outputs: `build/<key>/decision-table.json`, `build/<key>/source-findings.json`,
`build/<key>/apply.json`, `output/`, `check/*.md`, `check/VALIDATION.txt`, `compare/`, `docs/`.

To validate the FHIR resources (downloads the ~200 MB validator once into `.cache/`):

```sh
./scripts/validate.sh
```

To add another table, add an entry to `tables.json`. It needs the sheet, the decision ID, the rule
range, the column letters, the cell that states the age range, and the ages to test. Then rerun
`./run.sh`.

## Licence

The DAK and IG content are © World Health Organization, under
[CC BY-NC-SA 3.0 IGO](https://creativecommons.org/licenses/by-nc-sa/3.0/igo/). The files derived from
them here (`build/`, `output/`, `docs/data/`) are adaptations under the same licence. This is not a
WHO product, and WHO does not endorse it.
