# Protocol eCS-DS-001 → OpenStudyBuilder

Loads protocol eCS-DS-001 (Lumavant in PD-L1-positive advanced NSCLC, synthetic
demonstration protocol v0.2) into OSB with the existing importers. It follows the
route in section 4 of the *Export and re-import guide*. `build_dataset.py` writes
the files that `export/` would have produced, and the `mockdatajson` step loads
them through the API. Everything is matched by name on the target, and the import
is additive and cannot be undone.

## Run

Run everything from `import_sponsor_data/`. Set `API_BASE_URL`, and the
authentication variables if OAuth is enabled, in `import.env` first.

```bash
uv sync
uv run python protocol_imports/eCS-DS-001/build_dataset.py      # --study-number to change 001
../db/export_db_backup.sh <container> <database>                # back up the target
uv run python protocol_imports/eCS-DS-001/fixups.py prepare     # add --dry-run to only read
uv run python protocol_imports/eCS-DS-001/preflight.py          # read-only; must report MISSING: 0, PREPARE: 0
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_import_compounds
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_import_mockdatajson
uv run python protocol_imports/eCS-DS-001/fixups.py activities
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_import_activities --limit ActivityInstances
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_update_activity_instance_activity_items
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_import_crfs
uv run python protocol_imports/eCS-DS-001/fixups.py finish
uv run python protocol_imports/eCS-DS-001/fixups.py version     # lock v1.0, draft amendment
```

- `fixups.py prepare` creates the library content the dataset relies on: the
  `years` unit (or repairs it, e.g. one created in the UI without the
  template-parameter flag) and the Objective / Endpoint Category terms.
- The compounds step creates the Lumavant medicinal product that the study
  compound needs (`mockdatajson` cannot create it).
- The two activity instance steps create the instances of `instances.py`
  (below), then their activity items.
- `fixups.py prepare` also creates the sponsor terms those instances use
  (Lumavant in ECTRT/EXTRT and PCTESTCD/PCTEST, two CMCAT terms, one MHCAT term)
  and the 12 sponsor codelists the CRFs use (`crfs.CODELISTS`, submission
  values starting with `ECS`): a term with an NCIt code is that CDISC term,
  the others are sponsor terms (a Sponsor term with the same name is reused).
  Terms of these codelists that `crfs.py` no longer defines are removed.
  It also adds the Data Supplier Type terms the study's suppliers need (IRT
  System, Imaging Data Exchange Files, Safety Database).
- `fixups.py activities` marks the dataset's activities as collecting data
  (a new approved version where they say otherwise): OSB links activity
  instances only to activities that do. The mockdatajson importer now carries
  `is_data_collected` from the export, so a fresh import needs no new version.
- The CRF step loads the CRF library of `crfs.py` (below).
- `fixups.py finish` sets what the importer drops on API 3.0.x (below), marks every
  study criterion as a key criterion, attaches the SoA footnotes and sets the
  template categories, then sets the study extras (below; `fixups.py extras`
  does only these, for a study imported before they existed). It then verifies the study (`fixups.py verify` on its own):
  every item in `exported/` must be on the study, every endpoint linked to an
  objective, every activity instance of `instances.py` selected on its study
  activity, and every form, item group and item of `crfs/` in the library with
  its activity instance links, since the importers only log what the API
  rejects.

- `fixups.py version` locks the study as protocol version 1.0 and unlocks it
  for Amendment 1 (12-lead ECGs added at Cycle 2 and Cycle 4), left in draft,
  so Study Comparison has two versions to compare. It does nothing once the
  study has a locked version.

The `fixups.py` steps read first and change only what differs, so they can be
re-run.

`sh protocol_imports/import_protocols.sh eCS-DS-001` runs the same steps after
the backup, in order, and stops at the first one that fails.

## Extended database image

The `extended` variant of the database image includes this study. For that
variant, the build-and-push workflow sets the `PROTOCOL_IMPORTS` build arg to
`eCS-DS-001`. `db/Dockerfile` then runs `import_protocols.sh` against the API it
starts during the build, after the sponsor data. The build fails if the preflight
finds a missing name or the verification finds the study incomplete. The standard
image leaves `PROTOCOL_IMPORTS` empty and does not include it.

The extended variant also sets `IMPORT_CDISC_BCS=true`, which loads the CDISC
Biomedical Concepts package (`import_standards/src/container_booting/packages/cdisc_bcs`)
after the protocol datasets.

To build it locally, from the repository root:

```bash
CDISC_CT_DIR_NAME=cdisc_ct_extended PROTOCOL_IMPORTS=eCS-DS-001 IMPORT_CDISC_BCS=true docker compose build database
```

`db/` has no `.dockerignore`, so build from a clean checkout: local `.venv`
folders would otherwise be copied over the image's own.

In the import log, `Could not find …` or `Unable to find …` means a name is missing
on the target. Fix the cause, restore the backup and run again. Do not re-run
against a target that already has the study: study activities, schedules and
design cells are not de-duplicated.

## What is loaded

| Area | Content |
|---|---|
| Programme / project | Lighthouse Program / `ECS-DS` (Lumavant NSCLC) → study ID `ECS-DS-001`. OSB uppercases project numbers, so the protocol's lower-case "e" cannot be kept. |
| Study metadata | Title, interventional, Phase 2, open label, parallel, randomised, stratification factor, drug study, intent Treatment, both sexes, minimum age 18 years, no maximum age, adults only, patients |
| Population terms | SNOMED Non-small cell lung cancer, Malignant tumor of lung, Malignant neoplastic disease (added to the dictionary if missing) |
| Design | 3 epochs, 2 arms (Lumavant regimen A / B, investigational), 4 elements, design matrix |
| Visits | Screening, Cycle 1–9 Day 1 (21-day cycles), end of treatment, 30-day safety follow-up, survival follow-up |
| SoA | 66 study activities, 490 scheduled cells, from protocol section 7 |
| Library activities | 23 created in the Sponsor library (ECOG, physical examination, 12-lead ECG, ECHO/MUGA, pregnancy test, RECIST lesions and response, PK/PD samples, Lumavant administration, QoL, survival status, …), plus 12 groups and 16 subgroups. Existing baseline activities are reused (consent, demography, vital signs, labs, AE, randomisation, …). |
| Objectives / endpoints | 7 objectives (1 primary, 5 secondary, 1 exploratory), 21 endpoints with level and category |
| Criteria | 10 inclusion, 9 exclusion, all key criteria |
| Compound | Lumavant: active substance, pharmaceutical product (intravenous), compound and alias, medicinal product, study compound (investigational product) |
| Activity instances | 47 instances with their activity items, for the 23 new activities and 7 baseline ones the baseline library leaves without instances, selected on the study activities (see below) |
| CRF library | CRF collection `ECS-DS-001 CRF (Lumavant NSCLC)`: 36 forms, 45 item groups, 274 items, from the eCS demo EDC build trimmed to the protocol, items linked to the activity instances (see below) |

## Activity instances

A CRF item reaches a study through the activity instance it collects, and the
SDTM specification, the BC mapping and the USDM export start from instances too.
`instances.py` defines them, and `build_dataset.py` writes them to
`activity_instances/` in the format of `datafiles/sponsor_library/activity/`.

- Each instance follows a CDISC SDTM dataset specialization where there is one
  (its definition names it) and carries the CDISC test code, so `map_cdisc_bcs`
  maps it to its BC by code in the extended image.
- The activity items cover every collected field of the matching form in the
  eClinical demo EDC build (Rave views of eCS-DS-001), so CRF items can be
  linked to them. Response lists are linked as whole codelists (`NY`, `ONCRSR`,
  `ECOG101OR`, `TRPROPRS`, `SSTATRS`, `NCOMPLT`, `OUT`, `ACN`, …).
- Seven baseline activities the study reuses have no instance in the baseline
  library: their rows in `activity_instance.csv` use DISPOSITION, ADVERSE EVENT
  and MEDICAL HISTORY as the class, which are not activity instance classes, so
  the activities importer skips them. They are defined here as Events (Date of
  Birth as a textual finding), with their baseline names, topic codes and
  groupings.
- The instances are created after the study, so `fixups.py finish` selects them
  on the study activities, filling the empty placeholder OSB created.

| Activity | Instances (SDTM domain) |
|---|---|
| Informed Consent Obtained, Eligibility Criteria Met, Randomized, Last Date on Trial Product | one Events instance each (DS) |
| Date of Birth | Date of Birth (DM) |
| Medical History/Concomitant Illness, Adverse Event | Events (MH, AE) |
| Disease History | Primary Diagnosis of NSCLC (MH), AJCC Anatomic Stage (RS): the stratification factor |
| Prior Systemic Anticancer Therapy, Subsequent Anticancer Therapy, Concomitant Medication | Interventions (CM) |
| Prior Radiotherapy, Concomitant Procedure, Tumour Imaging | Interventions (PR) |
| Smoking History | Tobacco History (SU) |
| Target Lesions | identification (TU), longest diameter, short axis, state (TR) |
| Non-target Lesions, New Lesions | identification (TU), state (TR) |
| Overall Tumour Response | target, non-target, new lesion progression, overall response (RS) |
| ECOG Performance Status | ECOG1-Performance Status (RS) |
| Physical Examination | significant findings (PE) |
| 12-Lead ECG | mean heart rate, PR, QRS, QT, QTcF, QTcB, interpretation (EG) |
| ECHO/MUGA | Left Ventricular Ejection Fraction (CV) |
| Pregnancy Test | Choriogonadotropin Beta, Urine (LB) |
| Lumavant PK Blood Sample | Lumavant Concentration, Serum (PC) |
| PD Blood Sample | sample collection (LB); one instance per marker once the laboratory manual names them |
| Lumavant Administration | exposure as collected (EC) |
| Study Drug Dispensation | dispensed amount (DA) |
| Quality of Life Questionnaire | completion status (QS); the instrument is not chosen yet |
| Survival Status | survival status, information source (SS), primary cause of death (DD) |

Labs, vital signs, sex, race and ethnicity reuse the baseline instances.

## CRF library

`crfs.py` defines the CRF library, and `build_dataset.py` writes it to `crfs/`
in the format of `datafiles/libraries/concepts/crfs/`, for `run_import_crfs`.

Source: the Rave clinical views of the eClinical demo EDC build of eCS-DS-001
(form and field OIDs, prompts, data types, lengths, response values in use).
Its metadata only: no subject data is copied. The build was adapted from a
multiple myeloma study, and its visits follow weekly dosing, so the forms are
trimmed to the protocol:

- Left out: bone marrow biopsy, FISH, FACT-MM questionnaire (a myeloma
  instrument under licence), central laboratory transfer, limited chemistry,
  pre-dose-only PK, cycle continuation and unscheduled assessment forms.
- Myeloma fields left out of the forms that stay: disease history (active
  myeloma stage, beta-2 microglobulin, immunoglobulin and light chain type,
  bone marrow, FISH), IMWG best response, 30-day follow-up myeloma status.
  Weekly dosing fields left out of the dosing form (one infusion per 21-day
  cycle).
- Laboratory forms keep the analytes of the Schedule of Activities.
- Added where the protocol needs them, and flagged as such in the design
  notes: NSCLC histology, stage at study entry (the stratification factor),
  respiratory rate, GGT, eGFR, the urine dipstick panel, the date of the
  response assessment, infusion end time, questionnaire completion.
- Two-drug fields (DRUG_1, DRUG_2) are merged: each participant receives one
  regimen, recorded on the dosing form.

What each object carries:

- OIDs `F.ECS.<form>`, `G.ECS.<group>`, `I.ECS.<form>.<field>`; field names
  are the Rave field OIDs and SAS field names, with an alias
  `eCS EDC::<Rave form>.<Rave field>`. Log forms are a non-repeating question
  ("any adverse events?") and a repeating item group.
- Each form's design notes say where it comes from, at which visits it is
  collected (from the Schedule of Activities) and what was trimmed.
- Response lists are CDISC codelists where one fits, even where that
  departs from the EDC build's own list (NY, SEX, RACE, ETHNIC, LOC, METHOD,
  UNIT, ROUTE, FREQ, ACN, OUT, NCOMPLT, ONCRSR, TRPROPRS, SSTATRS, ECOG101STR,
  NCF, TRTSET, STENRF, TPCATRS, NORMABNM, LBSTRESC, EVAL), with the subset of
  terms the form offers. Otherwise one of 12 sponsor codelists (relationship,
  CTCAE grade, therapy type, indication, sampling timepoint, Lumavant regimen,
  dose modification reason, imaging quality, cause of death, NSCLC histology,
  AJCC v7 stage, cigarettes per day), which hold the CDISC term where a CDISC
  concept exists (Other, Unknown, Adverse Event, Not Applicable, …).
- Stages follow AJCC v7, the edition CDISC CT covers (values of the dataset
  specialization AJCCV7_AJCC104, `1A`/`1B` as COSMoS spells them). v7 has no
  Stage IIIC, so the stratification factor reads Stage IIIB vs Stage IV.
- The ECG form records QTcF and QTcB as two items and the interpretation as
  NORMAL/ABNORMAL plus clinical significance, as SDTM does, instead of the
  build's single QTc with a formula and a three-way interpretation.
- Each collected item is linked to the activity instance and activity item
  class it feeds (197 links), so a study CRF can be derived from the Schedule
  of Activities. Randomisation and drug dispensation have no form: they come
  from IRT.
- Form logic (edit checks, derivations, conditional fields) is not in the
  export and is not modelled.

Time and boolean items carry no length: OSB accepts a length only on text,
string, integer and float items. The CRF importer links items to activity
instances with a PATCH body built for the current API (it used to send the
GET representation back, which API 3.0 rejects).

## Syntax templates

Where the protocol text has a variable part (the compound, the disease, an
activity, a number), it becomes a reusable **Sponsor** template with parameters,
filled in for this study. Text that is a fixed definition (PFS, ORR, the
data-reconciliation endpoints, most exclusions) stays study-specific
**User Defined** free text. The values are matched by name against
`/template-parameters/{type}/terms`.

| Template | Values |
|---|---|
| To assess antitumor activity of [Compound] by delaying progression or death | Lumavant |
| To assess tumor response and clinical benefit of [Compound] | Lumavant |
| To characterize the safety and tolerability of [Compound] | Lumavant |
| To characterize [Compound] exposure | Lumavant |
| To evaluate immune and biomarker activity of [Compound] | Lumavant |
| To evaluate health status and symptoms in participants with [DiseaseDisorder] | Non-small cell lung cancer |
| Number of participants with at least one treatment-emergent [Activity] | Adverse Event |
| Number of participants with at least one serious [Activity] | Adverse Event |
| Number of participants with at least one [Activity] of special interest, including immune-mediated events | Adverse Event |
| Number of participants with laboratory abnormalities in [ActivitySubGroup] | Haematology, Biochemistry, Coagulation Parameters and Urinalysis |
| Number of participants with dose modifications of [Compound] | Lumavant |
| Concentration-time profiles of [Compound] using protocol-defined pre-dose and post-dose timepoints | Lumavant |
| Blood-based pharmacodynamic markers measured in [Activity] | PD Blood Sample |
| Responses to [Activity] | Quality of Life Questionnaire |
| Age [NumericValue] [Age Unit] or above at the time of signing the informed consent. | 18, years (existing OSB Sponsor template, reused) |
| Histologically or cytologically confirmed advanced, unresectable, recurrent, or metastatic [DiseaseDisorder]. | Non-small cell lung cancer |
| At least [NumericValue] measurable lesion by RECIST v1.1. | 1 |
| ECOG performance status of [NumericValue] or [NumericValue] at screening, with ECOG [NumericValue] permitted only by sponsor waiver if clinically justified. | 0, 1, 2 |
| For participants of childbearing potential, negative [Activity] and agreement to use protocol-defined contraception. | Pregnancy Test |
| Prior severe hypersensitivity to checkpoint inhibitor therapy or any component of [Compound]. | Lumavant |

## SoA footnotes

The footnote templates (type *SoA Footnote*) are created by the import, with the
other templates. The importer cannot create study footnotes, so `fixups.py finish`
creates one per template and attaches it to its SoA rows, columns or epoch. A
footnote already on the study is skipped. The definitions are `FOOTNOTES` in
`build_dataset.py`: generic wording goes to the Sponsor library, protocol-specific
wording to User Defined.

| Footnote | Attached to |
|---|---|
| Update as needed during treatment. | Medical history, disease history, prior therapy and radiotherapy rows |
| Disease stage at study entry is the stratification factor: recorded in EDC Disease History, assigned independently in IRT at enrollment/randomization, and reconciled between the two sources. | Disease history and randomisation rows |
| Every [6] weeks for the first [24] weeks, then every [9] weeks. | RECIST 1.1 subgroup |
| Also at end of treatment as clinically indicated, and progression status during survival follow-up. | RECIST 1.1 subgroup |
| Images are also submitted for blinded independent central review. Central-reader results are reconciled against site-entered RECIST data (TL, NTL, TA, NL, RA). | Tumour imaging row |
| Also at selected treatment cycles. | QoL questionnaire row |
| Symptom-directed or per cycle. | Physical examination row |
| At the 30-day safety follow-up, as clinically indicated. | Haematology, biochemistry, coagulation and urinalysis subgroups |
| During treatment cycles, per local requirements. | Pregnancy test row |
| During treatment cycles, as clinically indicated. | 12-lead ECG row |
| When clinically indicated or required for cardiac assessment. | ECHO/MUGA row |
| Collected from informed consent. During survival follow-up, only serious adverse events related to study drug. | Adverse event row |
| Serious adverse events are reconciled against the external Safety system (e.g. Argus). | Adverse event row |
| During survival follow-up, as related. | Concomitant medication and procedure rows |
| At protocol-defined pre-dose and post-dose timepoints in Cycle 1, then at selected cycles and timepoints. | PK and PD sample rows |
| One visit per [21]-day cycle. Cycles continue beyond Cycle [9] until treatment discontinuation. | Treatment epoch |
| Occurs at treatment discontinuation; the timing shown is nominal. | End-of-treatment visit |
| Periodic contact; the timing shown is nominal. | Survival follow-up visit |

To add footnotes to a study imported before they existed, run the template step
only, then `finish`. The template step skips templates that already exist and
does not touch the study.

```bash
uv run --env-file protocol_imports/eCS-DS-001/import.env python -m importers.run_import_mockdatajson --limit Templates
uv run python protocol_imports/eCS-DS-001/fixups.py finish
```

## Endpoint links

Endpoints are linked to their objective by the objective's rendered text, which OSB
builds from the values' sentence-case names. `build_dataset.py` renders it the same
way, and the preflight simulation checks that every endpoint finds its objective.

## Assumptions (not stated in the protocol)

- Visit timing: Screening is set at Day -28. Cycles are modelled to Cycle 9, which
  covers the 24-week window of 6-weekly imaging. End of treatment is set at Day 189,
  and survival follow-up at end of treatment + 90 days. All of these are nominal
  and say so in the visit description. Visit windows (`VISIT_WINDOWS`): screening
  Day -28 to -1, cycles ±3 days, end of treatment +7 days, safety follow-up
  ±7 days, survival follow-up ±14 days.
- The labs use the baseline library's Haematology, Biochemistry, Coagulation and
  Urinalysis panels as they are, because the protocol does not list analytes.
- "Selected cycles" cells follow the eCS demo EDC build, trimmed to Cycle 9:
  PK at Cycles 1, 2, 3, 5, 7, 9 and end of treatment; PD at Cycles 1, 3, 5, 7, 9
  and end of treatment; QoL at screening, every cycle and end of treatment;
  ECHO/MUGA at screening and end of treatment.
- Randomisation is placed at Cycle 1 Day 1.
- Patient-reported outcomes are an exploratory objective, because the synopsis
  does not list them as secondary.

## Study extras

Set by `fixups.py finish` (or `extras`) from the settings in `build_dataset.py`:

- Population strata: the study source variable is Stratum (disease stage from
  IRT at randomisation), with two study design populations, Stage IIIB and
  Stage IV (`STRATA`; AJCC v7, as in CDISC CT).
- Age rules: age at baseline from the randomisation date (Age at Baseline
  Rule 2), no age grouping (`AGE_RULES`).
- Study standard versions: SDTM CT and CDASH CT pinned to the latest package
  on the target (`STANDARD_CATALOGUES`).
- Data suppliers (`DATA_SUPPLIERS`, fictional names): EDC, IRT, bioanalytical
  laboratory, central imaging and safety database, created in the library when
  missing and selected on the study. Each study activity instance gets its
  supplier: IRT for the randomisation date and the dispensed amount, the
  bioanalytical laboratory for PK and PD, the EDC for the rest. Central
  imaging and the safety database supply no instance; they stand for the
  reconciliation rows of the SoA.
- Visit windows and SoA cells added to the dataset after a study was imported
  are applied to that study (a fresh import carries them).

## Set by fixups.py finish rather than the importer

On API 3.0.x the importer sends some study fields under names the API has since
renamed (`trial_types_codes`, `disease_conditions_or_indications_codes`,
`diagnosis_groups_codes`), and its patch template has no expected participants or
short title. The study PATCH ignores these without error. `fixups.py finish` sets
them under the current names. It also resends the minimum age with its unit, since
a population patch is merged with the current values, which read the age back
without its unit.

## Not loaded

- The three data-reconciliation rows of the SoA (IRT stage, central imaging reader,
  SAE vs safety system) are not activities. They are covered by the data-integrity
  objective, by footnotes on the related rows and by the study data suppliers.
- Dose, dosage form and dosing frequency, which the protocol does not specify,
  so no compound dosings either. Disease milestones are not loaded for the same
  reason: any value would be invented.
