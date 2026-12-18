/*
  CHE.DT.02 Classify – Young infant - Jaundice block (rules CL21-CL27)
  Generated from: WHO SMART Guidelines DAK - Clinical Care in Crisis (CCC), v1.0.0
    https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx (sheet "CHE.B23.Classifications <2m")
    https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx
  Trigger: "Health prevention" Completed
  Do not edit by hand: regenerate with scripts/generate.py.
*/
library CCCYoungInfantJaundice version '0.1.0'

using FHIR version '4.0.1'

include FHIRHelpers version '4.0.1' called FHIRHelpers

codesystem "DAK data elements": 'https://haskewc.github.io/ccc-dak-jaundice-l3/CodeSystem/dak-data-elements'

code "CHE.B19S2.DE01 Yellow skin": 'CHE.B19S2.DE01' from "DAK data elements" display 'Yellow skin'
code "CHE.B19S2.DE02 Yellow palms or yellow soles": 'CHE.B19S2.DE02' from "DAK data elements" display 'Yellow palms or yellow soles'
code "CHE.B19S2.DE04 When did the jaundice first appear?": 'CHE.B19S2.DE04' from "DAK data elements" display 'When did the jaundice first appear?'
code "CHE.B19S2.DE05 Within less than 24 hours of birth": 'CHE.B19S2.DE05' from "DAK data elements" display 'Within less than 24 hours of birth'
code "CHE.B19S2.DE06 24 hours or more after birth": 'CHE.B19S2.DE06' from "DAK data elements" display '24 hours or more after birth'
code "CHE.B19S2.DE07 Unknown when jaundice first appeared": 'CHE.B19S2.DE07' from "DAK data elements" display 'Unknown when jaundice first appeared'
code "CHE.B23.DE90 Severe jaundice": 'CHE.B23.DE90' from "DAK data elements" display 'Severe jaundice'
code "CHE.B23.DE91 Jaundice": 'CHE.B23.DE91' from "DAK data elements" display 'Jaundice'
code "CHE.B23.DE92 Prolonged jaundice": 'CHE.B23.DE92' from "DAK data elements" display 'Prolonged jaundice'
code "CHE.B23.DE93 No jaundice": 'CHE.B23.DE93' from "DAK data elements" display 'No jaundice'

context Patient

// ---- Age (DAK CHE.A.DE07, calculated from date of birth CHE.A.DE05 and time of birth CHE.A.DE06)
// Time of birth is carried in the FHIR patient-birthTime extension on Patient.birthDate.
define "Birth time":
  FHIRHelpers.ToDateTime(First(Patient.birthDate.extension E where E.url = 'http://hl7.org/fhir/StructureDefinition/patient-birthTime' return E.value as FHIR.dateTime))

// Without a time of birth, age in hours is only known from day 2 on (a lower bound, enough for
// a 24-hour cut-off); on the day of birth and day 1 it stays null and hour-based rules cannot fire.
define "Age in hours":
  if "Birth time" is not null then hours between "Birth time" and Now()
  else if "Age in days" >= 2 then "Age in days" * 24
  else null

// Date arithmetic, as the DAK defines age (visit date - date of birth). AgeInDays() is not used:
// it compares a day-precision birth date with Now() and returns an uncertainty (e.g. 20..21 on day 21),
// so a '>= 21 days' test is null on the boundary day.
define "Age in days":
  days between Patient.birthDate and Today()

define "Age in months":
  months between Patient.birthDate and Today()

// ---- Inputs: the visit's observations, coded with DAK data element IDs
// CHE.B19S2.DE01 (boolean)
define "Yellow skin":
  FHIRHelpers.ToBoolean(First([Observation: "CHE.B19S2.DE01 Yellow skin"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.boolean)

// CHE.B19S2.DE02 (boolean)
define "Yellow palms or yellow soles":
  FHIRHelpers.ToBoolean(First([Observation: "CHE.B19S2.DE02 Yellow palms or yellow soles"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.boolean)

// CHE.B19S2.DE04 (coding)
define "When did the jaundice first appear?":
  FHIRHelpers.ToConcept(First([Observation: "CHE.B19S2.DE04 When did the jaundice first appear?"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.CodeableConcept)

// ---- Sheet scope (C7: "<2 months"), applied to every rule
define "In scope":
  "Age in months" < 2

// ---- One definition per DAK rule row
/* CHE.DT.02.CL21 (row 30): "Age" = "<21 days" AND "Yellow skin" = "TRUE" AND "When did the jaundice first appear?" = "Within less than 24 hours of birth"
   -> classification CHE.B23.DE90 Severe jaundice */
define "Rule CHE.DT.02.CL21":
  "In scope"
    and "Age in days" < 21
    and "Yellow skin" is true
    and "When did the jaundice first appear?" ~ "CHE.B19S2.DE05 Within less than 24 hours of birth"

/* CHE.DT.02.CL22 (row 31): "Age" = "<24 hours" AND "Yellow skin" = "TRUE"
   -> classification CHE.B23.DE90 Severe jaundice */
define "Rule CHE.DT.02.CL22":
  "In scope"
    and "Age in hours" < 24
    and "Yellow skin" is true

/* CHE.DT.02.CL23 (row 32): "Age" = "<2 months" AND "Yellow palms or yellow soles" = "TRUE"
   -> classification CHE.B23.DE90 Severe jaundice */
define "Rule CHE.DT.02.CL23":
  "In scope"
    and "Age in months" < 2
    and "Yellow palms or yellow soles" is true

/* CHE.DT.02.CL24 (row 33): "Age" = "≥24 hours to <21 days" AND "Yellow skin" = "TRUE" AND "Yellow palms or yellow soles" = "FALSE" AND "When did the jaundice first appear?" = "24 hours or more after birth"
   -> classification CHE.B23.DE91 Jaundice */
define "Rule CHE.DT.02.CL24":
  "In scope"
    and "Age in hours" >= 24 and "Age in days" < 21
    and "Yellow skin" is true
    and "Yellow palms or yellow soles" is false
    and "When did the jaundice first appear?" ~ "CHE.B19S2.DE06 24 hours or more after birth"

/* CHE.DT.02.CL25 (row 34): "Age" = "≥24 hours to <21 days" [merged from B33] AND "Yellow skin" = "TRUE" [merged from C33] AND "Yellow palms or yellow soles" = "FALSE" [merged from D33] AND "When did the jaundice first appear?" = "Unknown when jaundice first appeared"
   -> classification CHE.B23.DE91 Jaundice */
define "Rule CHE.DT.02.CL25":
  "In scope"
    and "Age in hours" >= 24 and "Age in days" < 21
    and "Yellow skin" is true
    and "Yellow palms or yellow soles" is false
    and "When did the jaundice first appear?" ~ "CHE.B19S2.DE07 Unknown when jaundice first appeared"

/* CHE.DT.02.CL26 (row 35): "Age" = "≥21 days" AND "Yellow skin" = "TRUE" AND "Yellow palms or yellow soles" = "FALSE"
   -> classification CHE.B23.DE91 Jaundice; qualifier CHE.B23.DE92 Prolonged jaundice */
define "Rule CHE.DT.02.CL26":
  "In scope"
    and "Age in days" >= 21
    and "Yellow skin" is true
    and "Yellow palms or yellow soles" is false

/* CHE.DT.02.CL27 (row 36): "Age" = "<2 months" AND "Yellow skin" = "FALSE" AND "Yellow palms or yellow soles" = "FALSE"
   -> classification CHE.B23.DE93 No jaundice */
define "Rule CHE.DT.02.CL27":
  "In scope"
    and "Age in months" < 2
    and "Yellow skin" is false
    and "Yellow palms or yellow soles" is false

// ---- One definition per output: true if any rule producing it fired
// classification CHE.B23.DE90 Severe jaundice: CHE.DT.02.CL21, CHE.DT.02.CL22, CHE.DT.02.CL23
define "Severe jaundice":
  "Rule CHE.DT.02.CL21" is true
    or "Rule CHE.DT.02.CL22" is true
    or "Rule CHE.DT.02.CL23" is true

// classification CHE.B23.DE91 Jaundice: CHE.DT.02.CL24, CHE.DT.02.CL25, CHE.DT.02.CL26
define "Jaundice":
  "Rule CHE.DT.02.CL24" is true
    or "Rule CHE.DT.02.CL25" is true
    or "Rule CHE.DT.02.CL26" is true

// qualifier CHE.B23.DE92 Prolonged jaundice: CHE.DT.02.CL26
define "Prolonged jaundice":
  "Rule CHE.DT.02.CL26" is true

// classification CHE.B23.DE93 No jaundice: CHE.DT.02.CL27
define "No jaundice":
  "Rule CHE.DT.02.CL27" is true

// ---- Summary, for the PlanDefinition and for tests
define "Classifications":
  ({
    if "Severe jaundice" then "CHE.B23.DE90 Severe jaundice" else null,
    if "Jaundice" then "CHE.B23.DE91 Jaundice" else null,
    if "Prolonged jaundice" then "CHE.B23.DE92 Prolonged jaundice" else null,
    if "No jaundice" then "CHE.B23.DE93 No jaundice" else null
  }) C where C is not null

define "Rules fired":
  ({
    if "Rule CHE.DT.02.CL21" is true then 'CHE.DT.02.CL21' else null,
    if "Rule CHE.DT.02.CL22" is true then 'CHE.DT.02.CL22' else null,
    if "Rule CHE.DT.02.CL23" is true then 'CHE.DT.02.CL23' else null,
    if "Rule CHE.DT.02.CL24" is true then 'CHE.DT.02.CL24' else null,
    if "Rule CHE.DT.02.CL25" is true then 'CHE.DT.02.CL25' else null,
    if "Rule CHE.DT.02.CL26" is true then 'CHE.DT.02.CL26' else null,
    if "Rule CHE.DT.02.CL27" is true then 'CHE.DT.02.CL27' else null
  }) R where R is not null
