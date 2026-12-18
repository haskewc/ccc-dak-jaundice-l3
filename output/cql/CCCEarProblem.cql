/*
  CHE.DT.01 Classify >=2 months to 59 months - Ear problem block (rules CL169-CL175)
  Generated from: WHO SMART Guidelines DAK - Clinical Care in Crisis (CCC), v1.0.0
    https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_decision-support%20logic.xlsx (sheet "CHE.B23.Classifications ≥2m")
    https://smart.who.int/dak-ccc/v1.0.0/CCC%20DAK_core%20data%20dictionary.xlsx
  Trigger: "Health Prevention" Completed
  Do not edit by hand: regenerate with scripts/generate.py.
*/
library CCCEarProblem version '0.1.0'

using FHIR version '4.0.1'

include FHIRHelpers version '4.0.1' called FHIRHelpers

codesystem "DAK data elements": 'https://haskewc.github.io/ccc-dak-jaundice-l3/CodeSystem/dak-data-elements'

code "CHE.B10S1.DE05 Symptoms": 'CHE.B10S1.DE05' from "DAK data elements" display 'Symptoms'
code "CHE.B13S1.DE02 Ear pain": 'CHE.B13S1.DE02' from "DAK data elements" display 'Ear pain'
code "CHE.B13S1.DE04 Ear discharge for how long?": 'CHE.B13S1.DE04' from "DAK data elements" display 'Ear discharge for how long?'
code "CHE.B13S2.DE01 Tender swelling behind the ear": 'CHE.B13S2.DE01' from "DAK data elements" display 'Tender swelling behind the ear'
code "CHE.B13S2.DE02 Pus seen draining from the ear": 'CHE.B13S2.DE02' from "DAK data elements" display 'Pus seen draining from the ear'
code "CHE.B13S2.DE03 Pus seen draining from the ear for how long?": 'CHE.B13S2.DE03' from "DAK data elements" display 'Pus seen draining from the ear for how long?'
code "CHE.B13S1.DE01 Ear problem": 'CHE.B13S1.DE01' from "DAK data elements" display 'Ear problem'
code "CHE.B13S1.DE05 Less than 14 days": 'CHE.B13S1.DE05' from "DAK data elements" display 'Less than 14 days'
code "CHE.B13S1.DE06 14 days or more": 'CHE.B13S1.DE06' from "DAK data elements" display '14 days or more'
code "CHE.B13S2.DE04 Less than 14 days": 'CHE.B13S2.DE04' from "DAK data elements" display 'Less than 14 days'
code "CHE.B13S2.DE05 14 days or more": 'CHE.B13S2.DE05' from "DAK data elements" display '14 days or more'
code "CHE.B23.DE33 Mastoiditis": 'CHE.B23.DE33' from "DAK data elements" display 'Mastoiditis'
code "CHE.B23.DE34 Acute ear infection": 'CHE.B23.DE34' from "DAK data elements" display 'Acute ear infection'
code "CHE.B23.DE35 Chronic ear infection": 'CHE.B23.DE35' from "DAK data elements" display 'Chronic ear infection'
code "CHE.B23.DE36 No ear infection": 'CHE.B23.DE36' from "DAK data elements" display 'No ear infection'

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
// CHE.B10S1.DE05 (option)
define "Symptoms":
  ([Observation: "CHE.B10S1.DE05 Symptoms"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}) O
    return FHIRHelpers.ToConcept(O.value as FHIR.CodeableConcept)

// CHE.B13S1.DE02 (boolean)
define "Ear pain":
  FHIRHelpers.ToBoolean(First([Observation: "CHE.B13S1.DE02 Ear pain"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.boolean)

// CHE.B13S1.DE04 (coding)
define "Ear discharge for how long?":
  FHIRHelpers.ToConcept(First([Observation: "CHE.B13S1.DE04 Ear discharge for how long?"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.CodeableConcept)

// CHE.B13S2.DE01 (boolean)
define "Tender swelling behind the ear":
  FHIRHelpers.ToBoolean(First([Observation: "CHE.B13S2.DE01 Tender swelling behind the ear"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.boolean)

// CHE.B13S2.DE02 (boolean)
define "Pus seen draining from the ear":
  FHIRHelpers.ToBoolean(First([Observation: "CHE.B13S2.DE02 Pus seen draining from the ear"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.boolean)

// CHE.B13S2.DE03 (coding)
define "Pus seen draining from the ear for how long?":
  FHIRHelpers.ToConcept(First([Observation: "CHE.B13S2.DE03 Pus seen draining from the ear for how long?"] O
    where O.status in {'final', 'amended', 'corrected', 'preliminary'}).value as FHIR.CodeableConcept)

// ---- Sheet scope (J177: "Complete "Treatment" for age ≥2 months to <60 months"), applied to every rule
define "In scope":
  "Age in months" >= 2 and "Age in months" < 60

// ---- One definition per DAK rule row
/* CHE.DT.01.CL169 (row 177): "Ear problem" = TRUE AND "Tender swelling behind the ear" = TRUE
   -> classification CHE.B23.DE33 Mastoiditis */
define "Rule CHE.DT.01.CL169":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Tender swelling behind the ear" is true

/* CHE.DT.01.CL170 (row 178): "Ear problem" = TRUE AND "Ear pain" = TRUE AND Classification != "Mastoiditis"
   -> classification CHE.B23.DE34 Acute ear infection */
define "Rule CHE.DT.01.CL170":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Ear pain" is true
    and not "Mastoiditis"

/* CHE.DT.01.CL171 (row 179): "Ear problem" = TRUE [merged from B178] AND "Pus seen draining from the ear" = TRUE AND "Pus seen draining from the ear for how long?" = "Less than 14 days" AND Classification != "Mastoiditis"
   -> classification CHE.B23.DE34 Acute ear infection */
define "Rule CHE.DT.01.CL171":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Pus seen draining from the ear" is true
    and "Pus seen draining from the ear for how long?" ~ "CHE.B13S2.DE04 Less than 14 days"
    and not "Mastoiditis"

/* CHE.DT.01.CL172 (row 180): "Ear problem" = TRUE [merged from B178] AND "Pus seen draining from the ear" = TRUE [merged from C179] AND "Ear discharge for how long?" = "Less than 14 days" AND Classification != "Mastoiditis" [merged from E179]
   -> classification CHE.B23.DE34 Acute ear infection */
define "Rule CHE.DT.01.CL172":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Pus seen draining from the ear" is true
    and "Ear discharge for how long?" ~ "CHE.B13S1.DE05 Less than 14 days"
    and not "Mastoiditis"

/* CHE.DT.01.CL173 (row 181): "Ear problem" = TRUE AND "Ear pain" = FALSE AND "Pus seen draining from the ear" = TRUE AND "Pus seen draining from the ear for how long?" = "14 days or more"
   -> classification CHE.B23.DE35 Chronic ear infection */
define "Rule CHE.DT.01.CL173":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Ear pain" is false
    and "Pus seen draining from the ear" is true
    and "Pus seen draining from the ear for how long?" ~ "CHE.B13S2.DE05 14 days or more"

/* CHE.DT.01.CL174 (row 182): "Ear problem" = TRUE [merged from B181] AND "Ear pain" = FALSE [merged from C181] AND "Pus seen draining from the ear" = TRUE [merged from D181] AND "Ear discharge for how long?" = "14 days or more" AND Classification != "Mastoiditis"
   -> classification CHE.B23.DE35 Chronic ear infection */
define "Rule CHE.DT.01.CL174":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and "Ear pain" is false
    and "Pus seen draining from the ear" is true
    and "Ear discharge for how long?" ~ "CHE.B13S1.DE06 14 days or more"
    and not "Mastoiditis"

/* CHE.DT.01.CL175 (row 183): "Ear problem" = TRUE AND "Classification" != "Mastoiditis" AND "Classification" != "Acute ear infection" AND "Classification" != "Chronic ear infection"
   -> classification CHE.B23.DE36 No ear infection */
define "Rule CHE.DT.01.CL175":
  "In scope"
    and exists ("Symptoms" A where A ~ "CHE.B13S1.DE01 Ear problem")
    and not "Mastoiditis"
    and not "Acute ear infection"
    and not "Chronic ear infection"

// ---- One definition per output: true if any rule producing it fired
// classification CHE.B23.DE33 Mastoiditis: CHE.DT.01.CL169
define "Mastoiditis":
  "Rule CHE.DT.01.CL169" is true

// classification CHE.B23.DE34 Acute ear infection: CHE.DT.01.CL170, CHE.DT.01.CL171, CHE.DT.01.CL172
define "Acute ear infection":
  "Rule CHE.DT.01.CL170" is true
    or "Rule CHE.DT.01.CL171" is true
    or "Rule CHE.DT.01.CL172" is true

// classification CHE.B23.DE35 Chronic ear infection: CHE.DT.01.CL173, CHE.DT.01.CL174
define "Chronic ear infection":
  "Rule CHE.DT.01.CL173" is true
    or "Rule CHE.DT.01.CL174" is true

// classification CHE.B23.DE36 No ear infection: CHE.DT.01.CL175
define "No ear infection":
  "Rule CHE.DT.01.CL175" is true

// ---- Summary, for the PlanDefinition and for tests
define "Classifications":
  ({
    if "Mastoiditis" then "CHE.B23.DE33 Mastoiditis" else null,
    if "Acute ear infection" then "CHE.B23.DE34 Acute ear infection" else null,
    if "Chronic ear infection" then "CHE.B23.DE35 Chronic ear infection" else null,
    if "No ear infection" then "CHE.B23.DE36 No ear infection" else null
  }) C where C is not null

define "Rules fired":
  ({
    if "Rule CHE.DT.01.CL169" is true then 'CHE.DT.01.CL169' else null,
    if "Rule CHE.DT.01.CL170" is true then 'CHE.DT.01.CL170' else null,
    if "Rule CHE.DT.01.CL171" is true then 'CHE.DT.01.CL171' else null,
    if "Rule CHE.DT.01.CL172" is true then 'CHE.DT.01.CL172' else null,
    if "Rule CHE.DT.01.CL173" is true then 'CHE.DT.01.CL173' else null,
    if "Rule CHE.DT.01.CL174" is true then 'CHE.DT.01.CL174' else null,
    if "Rule CHE.DT.01.CL175" is true then 'CHE.DT.01.CL175' else null
  }) R where R is not null
