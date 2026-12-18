# Generated CQL vs the published CCC L3: young-infant jaundice

L3 compared: the CCC FHIR IG CI build at <https://worldhealthorganization.github.io/smart-ccc/>
(package `smart.who.int.ccc#0.1.0`, built 19 Nov 2026, source commit `73cfeb5`). There is no
formal release at `smart.who.int/ccc` (404), so the CI build is the published L3.

## Can the L3 jaundice logic run?

No.

| Check | Result |
|---|---|
| `Library/Cccb23classificationm` in the published package | `content` is empty: no CQL, no ELM. The IG's own QA reports `Unable to find Adjunct Binary Cccb23classificationm.cql` and an `ele-1` failure on `Library.content` (QA total: 601 errors). |
| The CQL source on GitHub, compiled with the CQL translator 4.7.0 (`compare/l3-compile.txt`) | `Cccb23classificationm`: 50 errors. 29 are `Identifier none is already in use` (every definition is named `"none"`); 18 are references to identifiers that are never defined (e.g. `"dl-g-cl2-13-14"`, the one "severe jaundice" points at); 3 are includes of `Cccbase`/`Ccczscore` version `build.457` when those files declare `build.156`. `Ccccombineddataelements`: 23 errors. `Ccczscore`: 9 errors (unit `'mnm'`, `ToDate(FHIR.date)`). |
| Where the logic is used | Questionnaire `Ccc.b23.classification.m`: hidden items take `initialExpression` from the CQL identifiers above; the classification items show when those are true. The PlanDefinition only gates the whole page on `AgeInMonths() < 2`. |

## What the L3 says, read from its source

| | DAK v1.0.0 (CHE.DT.02 CL21-CL27) | L3 (`Cccb23classificationm.cql`, Questionnaire) |
|---|---|---|
| Built from | DAK decision-support logic workbook | An Iraq XLSForm (`input/l2/xls_form_iraq_v1.xlsx`), with its own rule numbering `DL-G-CL2-nn` |
| Severe jaundice | <24 h with yellow skin; or <21 days with yellow skin first seen <24 h after birth; or yellow palms/soles at any age <2 months | `"Yellow Skin" = true` (`DL-G-CL2-13-14`). `DL-G-CL2-13a` (`ageindays < 1`) is declared but not combined with it |
| Jaundice | 24 h to <21 days, yellow skin, palms/soles not yellow, onset >=24 h or unknown; or >=21 days, yellow skin, palms/soles not yellow | `"Yellow Palms or Yellow Soles" = false` (`DL-G-CL2-15-43`) on its own |
| Prolonged jaundice | Qualifier on >=21 days jaundice (CL26) | Absent |
| No jaundice | Yellow skin and palms/soles both not yellow | Same (`DL-G-CL2-17`) |
| Onset question | Used by CL21, CL24, CL25 | Asked only for 2-20 days with yellow skin and palms/soles not yellow; not used by any classification |
| Data element codes | `CHE.B19S2.DE01/02/04` (+ answers DE05-07) | `Ccc.B19S2.DE01/02/04/05-07`: same numbers, different prefix and system (`https://smart.who.int/ccc/CodeSystem/Ccc-custom-codes`) |
| Classification codes | `CHE.B23.DE90` Severe jaundice, `DE91` Jaundice, `DE92` Prolonged jaundice, `DE93` No jaundice | `Ccc.B23.DE87` Severe Jaundice, `DE88` Jaundice, `DE89` No Jaundice. In the DAK, `DE87`-`DE89` are Pneumonia, Localized infection and Infection unlikely |

## Same test grid, both rule sets

`compare/l3_reading.py` encodes the L3 logic as written above and runs it on the 96 grid points
that are in scope (<2 months), have a time of birth, and have every jaundice input recorded. The
DAK side is the generated CQL, which matches the DAK table on all 475 test cases (`check/REPORT-jaundice.md`).

**The L3 agrees with the DAK on 24 of 96 points (25%).** The disagreements fall into four patterns:

| Inputs | DAK | L3 |
|---|---|---|
| Yellow skin, palms/soles not yellow, any age or onset | One of Severe jaundice / Jaundice (+ Prolonged), by age and onset | Severe jaundice **and** Jaundice, always |
| Yellow palms/soles, no yellow skin | Severe jaundice | Nothing |
| No yellow skin, palms/soles not yellow | No jaundice | No jaundice **and** Jaundice |
| >=21 days, yellow skin, palms/soles not yellow | Jaundice + Prolonged jaundice | Severe jaundice + Jaundice |

This scores the L3 as written. Some of it is probably a generator fault (the `"none"` names and the
dangling aliases) and not what the authors intended; but intended logic that isn't in the published
artefact can't run in any engine.
