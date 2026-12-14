"""CRF library for protocol eCS-DS-001.

The forms come from the eClinical demo EDC build of eCS-DS-001 (Rave clinical
views: form and field OIDs, prompts, data types, lengths and the response
values in use), trimmed to the protocol. That build was adapted from a
multiple myeloma study, so:

* forms with no place in the protocol are left out: bone marrow biopsy, FISH,
  FACT-MM questionnaire, central laboratory transfer, limited chemistry,
  pre-dose-only PK, cycle continuation, unscheduled assessment forms;
* myeloma fields are left out of the forms that stay (disease history,
  prior therapy best response by IMWG, 30-day follow-up "MM status"), and
  weekly dosing fields are left out of the dosing form (21-day cycles);
* laboratory forms keep the analytes the Schedule of Activities lists;
* a few fields the protocol needs and the build lacks are added and flagged as
  such in their design notes (NSCLC histology, stage at study entry,
  respiratory rate, GGT, eGFR, urine dipstick, date of response assessment,
  QTcB, ECG clinical significance, questionnaire completion).

Response lists use CDISC codelists where one fits (NY, SEX, RACE, ETHNIC,
LOC, METHOD, UNIT, ROUTE, FREQ, ACN, OUT, NCOMPLT, ONCRSR, TRPROPRS, SSTATRS,
ECOG101STR, NCF, TRTSET, STENRF, TPCATRS, NORMABNM, LBSTRESC, EVAL), even
where the EDC build had its own list; the others are sponsor codelists in
CODELISTS, created by `fixups.py prepare`, which reuse CDISC terms where a
CDISC concept exists. Stages follow AJCC v7, the edition CDISC covers. Field OIDs stay the Rave ones (an alias records the Rave
form and field), item OIDs are I.ECS.<form>.<field>. Every collected item is
linked to the activity instance and activity item class it feeds, so a study
CRF can be derived from the Schedule of Activities. Form logic (edit checks,
derivations, conditional display) is not part of the export and is not
modelled.

build_dataset.py writes the CSVs of `importers.run_import_crfs` to crfs/.
"""

import csv
from pathlib import Path
from typing import NamedTuple

import instances

# Fields whose OID differs from the Rave field OID: (form key, OID) -> Rave
# field OID, or "" when the field has no single Rave counterpart.
RENAMED = {
    ("DM", "RACE"): "",
    ("EX", "EXCYCLE"): "EXCYCEL",
    ("EG", "EGQTCF"): "EGQTC",
    ("EO", "EOINTP"): "INTERP",
    ("SFU", "SFUPROG"): "SFUDISPRO",
    ("LBURIN", "URBC"): "URBC_",
    ("LBURIN", "UWBC"): "UWBC_",
}

COLLECTION_OID = "T.ECSDS001"
COLLECTION_NAME = "ECS-DS-001 CRF (Lumavant NSCLC)"
COLLECTION_DATE = "2026-12-14"
RAVE = "eCS EDC"  # alias context: <Rave form OID>.<Rave field OID>
ADDED = "Added for protocol eCS-DS-001; not in the eCS demo EDC build."


# --------------------------------------------------------------------------
# Sponsor codelists, for the lists CDISC CT has no codelist for: submission
# value -> (name, definition, [(term submission value, sponsor preferred
# name[, NCIt code])]). A term with an NCIt code is the CDISC term of that code,
# under one of its CDISC submission values; the others are sponsor terms. No
# term submission value may contain "_": the CRF importer cuts terms at the
# first underscore.
# --------------------------------------------------------------------------
CODELISTS = {
    "ECSREL": (
        "Relationship to Study Drug",
        "Investigator assessment of the relationship of an adverse event to study drug.",
        [
            ("NOT RELATED", "Not Related"),
            ("UNLIKELY RELATED", "Unlikely Related"),
            ("POSSIBLY RELATED", "Possibly Related"),
            ("RELATED", "Related"),
        ],
    ),
    "ECSGRADE": (
        "CTCAE Grade",
        "Common Terminology Criteria for Adverse Events grade.",
        [(str(n), f"Grade {n}") for n in range(1, 6)],
    ),
    "ECSTRTTP": (
        "Type of Anticancer Therapy",
        "Class of a systemic anticancer therapy.",
        [
            ("CHEMOTHERAPY", "Chemotherapy", "C15632"),
            ("IMMUNOTHERAPY", "Immunotherapy", "C15262"),
            ("TARGETED THERAPY", "Targeted Therapy"),
            ("BIOLOGICAL THERAPY", "Biological Therapy"),
            ("OTHER", "Other", "C17649"),
        ],
    ),
    "ECSINDC": (
        "Indication for Concomitant Therapy",
        "Reason a concomitant medication or procedure was given.",
        [
            ("ADVERSE EVENT", "Adverse Event", "C41331"),
            ("MEDICAL HISTORY", "Medical History"),
            ("PROPHYLAXIS", "Prophylaxis"),
            ("BEST SUPPORTIVE CARE", "Best Supportive Care"),
            ("OTHER", "Other", "C17649"),
        ],
    ),
    "ECSTPT": (
        "PK/PD Sampling Timepoint",
        "Planned sampling timepoint relative to the Lumavant infusion.",
        [
            ("PRE-DOSE", "Pre-dose"),
            ("END OF INFUSION", "End of infusion"),
            ("1 HOUR POST-DOSE", "1 hour post-dose"),
            ("2 HOURS POST-DOSE", "2 hours post-dose"),
            ("4 HOURS POST-DOSE", "4 hours post-dose"),
        ],
    ),
    "ECSARM": (
        "Lumavant Regimen",
        "Lumavant regimen administered (DRUG_1 and DRUG_2 in the EDC build).",
        [("REGIMEN A", "Lumavant Regimen A"), ("REGIMEN B", "Lumavant Regimen B")],
    ),
    "ECSACNRS": (
        "Reason for Dose Modification",
        "Reason a Lumavant dose was reduced, interrupted, delayed or discontinued.",
        [
            ("ADVERSE EVENT", "Adverse Event", "C41331"),
            ("MISSED DOSE", "Missed Dose"),
            ("OTHER", "Other", "C17649"),
            ("NOT APPLICABLE", "Not Applicable", "C48660"),
        ],
    ),
    "ECSIMGQ": (
        "Technical Quality of Assessment",
        "Technical quality of an echocardiogram or MUGA scan.",
        [("GOOD", "Good"), ("FAIR", "Fair"), ("POOR", "Poor")],
    ),
    "ECSDTHC": (
        "Primary Cause of Death",
        "Primary cause of death as reported by the investigator.",
        [
            ("PROGRESSION", "Disease Progression", "C17747"),
            ("ADVERSE EVENT", "Adverse Event", "C41331"),
            ("OTHER", "Other", "C17649"),
            ("UNKNOWN", "Unknown", "C17998"),
        ],
    ),
    "ECSHIST": (
        "NSCLC Histology",
        "Histological subtype of non-small cell lung cancer.",
        [
            ("ADENOCARCINOMA", "Adenocarcinoma"),
            ("SQUAMOUS CELL CARCINOMA", "Squamous Cell Carcinoma"),
            ("LARGE CELL CARCINOMA", "Large Cell Carcinoma"),
            ("NSCLC NOS", "NSCLC, Not Otherwise Specified"),
            ("OTHER", "Other", "C17649"),
        ],
    ),
    "ECSSTAGE": (
        "AJCC v7 Anatomic Stage",
        "AJCC 7th edition anatomic stage group, with the values of the CDISC dataset "
        "specialization AJCCV7_AJCC104 (RSORRES value list).",
        [
            (value, f"AJCC v7 Stage {value}")
            for value in ("Occult", "0", "1A", "1B", "IIA", "IIB", "IIIA", "IIIB", "IV")
        ]
        + [("Stage unknown", "AJCC v7 Stage Unknown")],
    ),
    "ECSCIGPD": (
        "Cigarettes per Day",
        "Usual number of cigarettes smoked per day.",
        [
            ("1-4", "1 to 4"),
            ("5-10", "5 to 10"),
            ("11-20", "11 to 20"),
            ("MORE THAN 20", "More than 20"),
            ("UNKNOWN", "Unknown", "C17998"),
        ],
    ),
}


def term_values(codelist):
    """Term submission values of a sponsor codelist, in order."""
    return [term[0] for term in CODELISTS[codelist][2]]


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------
class Link(NamedTuple):
    instance: str
    item_class: str
    primary: bool = False
    condition: str = ""


class Field(NamedTuple):
    oid: str  # Rave field OID, also the SAS field name (8 characters at most)
    prompt: str
    datatype: str = "string"
    length: int | None = None
    digits: int | None = None
    codelist: str | None = None
    terms: tuple = ()
    units: tuple = ()
    sdtm: str | None = None
    links: tuple = ()
    mandatory: bool = True
    note: str | None = None
    added: bool = False


class Group(NamedTuple):
    key: str
    name: str
    domains: tuple
    fields: list
    repeating: bool = False


class Form(NamedTuple):
    key: str  # also the Rave form OID, unless rave says otherwise
    name: str
    groups: list
    note: str | None = None
    rave: str | None = None  # Rave form OID when it differs from key


def link(instance, item_class, primary=False, condition=""):
    return Link(instance, item_class, primary, condition)


def text(oid, prompt, length=200, **kw):
    return Field(oid, prompt, "string", length, **kw)


def date(oid, prompt, **kw):
    return Field(oid, prompt, "date", **kw)


def clock(oid, prompt, **kw):
    # OSB accepts a length only on text, string, integer and float items.
    return Field(oid, prompt, "time", **kw)


def integer(oid, prompt, length=3, **kw):
    return Field(oid, prompt, "integer", length, **kw)


def number(oid, prompt, length=8, digits=2, **kw):
    return Field(oid, prompt, "float", length, digits, **kw)


def flag(oid, prompt, **kw):
    """A Rave checkbox."""
    return Field(oid, prompt, "boolean", **kw)


def choice(oid, prompt, codelist, *terms, **kw):
    if not terms and codelist in CODELISTS:
        terms = tuple(term_values(codelist))
    length = max((len(t) for t in terms), default=200)
    return Field(oid, prompt, "string", length, codelist=codelist, terms=terms, **kw)


def yn(oid, prompt, *terms, **kw):
    return choice(oid, prompt, "NY", *(terms or ("Y", "N")), **kw)


def lab(oid, prompt, instance, unit, sdtm="LBORRES", **kw):
    return number(
        oid,
        prompt,
        length=10,
        digits=3,
        units=(unit,),
        sdtm=sdtm,
        links=(link(instance, "numeric_finding_original_result", True),),
        **kw,
    )


def dipstick(oid, prompt, instance, **kw):
    return text(
        oid,
        prompt,
        length=10,
        sdtm="LBORRES",
        links=(link(instance, "categoric_finding_original_result", True),),
        note="Dipstick result as read (e.g. NEGATIVE, TRACE, 1+, 2+, 3+).",
        **kw,
    )


# Instance names used more than once.
AE = "Adverse Event"
MH = "Medical History/Concomitant Illness"
CM = "Concomitant Medication"
PR = "Concomitant Procedure"
PST = "Prior Systemic Anticancer Therapy"
PRT = "Prior Radiotherapy"
SAT = "Subsequent Anticancer Therapy"
TL_ID, TL_LD, TL_SA, TL_ST = (
    "Target Lesion Identification (RECIST 1.1)",
    "Target Lesion Longest Diameter (RECIST 1.1)",
    "Target Lesion Short Axis (RECIST 1.1)",
    "Target Lesion State (RECIST 1.1)",
)
NTL_ID, NTL_ST = (
    "Non-target Lesion Identification (RECIST 1.1)",
    "Non-target Lesion State (RECIST 1.1)",
)
NL_ID, NL_ST = (
    "New Lesion Identification (RECIST 1.1)",
    "New Lesion State (RECIST 1.1)",
)
ECG_NUMERIC = [
    "ECG Mean Heart Rate",
    "ECG PR Interval",
    "ECG QRS Duration",
    "ECG QT Interval",
    "ECG QTcF Interval",
    "ECG QTcB Interval",
]
ECG_ALL = [*ECG_NUMERIC, "ECG Interpretation"]
SURV = "Survival Status"
DTH = "Primary Cause of Death"
LUM = "Lumavant Administration"
PK = "Lumavant Concentration, Serum"
PD = "PD Blood Sample Collection"
LOCATIONS = (
    "LUNG",
    "PLEURA",
    "LYMPH NODE",
    "LIVER",
    "ADRENAL GLAND",
    "BONE",
    "BRAIN",
    "CHEST WALL",
    "KIDNEY",
    "SPLEEN",
    "SKIN",
    "MUSCLE",
)
MODALITIES = (
    "CT SCAN",
    "CT SCAN WITHOUT CONTRAST",
    "MRI",
    "MRI WITHOUT CONTRAST",
    "PET/CT SCAN",
    "PET/MRI SCAN",
)
RESPONSES = ("CR", "PR", "SD", "PD", "NE")
DOSE_UNITS = (
    "mg",
    "g",
    "ug",
    "mL",
    "IU",
    "%",
    "TABLET",
    "PACKET",
    "PATCH",
    "PUFF",
    "BAG",
)
ROUTES = (
    "ORAL",
    "INTRAVENOUS",
    "SUBCUTANEOUS",
    "INTRAMUSCULAR",
    "TOPICAL",
    "TRANSDERMAL",
    "SUBLINGUAL",
    "RESPIRATORY (INHALATION)",
    "OPHTHALMIC",
    "RECTAL",
)
FREQUENCIES = (
    "ONCE",
    "QD",
    "BID",
    "TID",
    "QID",
    "QOD",
    "EVERY WEEK",
    "2 TIMES PER WEEK",
    "EVERY 3 WEEKS",
    "QM",
    "PRN",
)


def on_all(instance_names, item_class, primary=False):
    return tuple(link(name, item_class, primary) for name in instance_names)


# --------------------------------------------------------------------------
# Forms, in CRF order
# --------------------------------------------------------------------------
FORMS = [
    Form(
        "SV",
        "Date of Visit",
        [
            Group(
                "SV",
                "Date of Visit",
                ("SV",),
                [
                    yn("SVYN", "Was the visit missed?"),
                    text(
                        "SVREAS",
                        "If yes, reason the visit was missed",
                        50,
                        mandatory=False,
                    ),
                    date("SVSTDTC", "Date of visit", sdtm="SVSTDTC"),
                ],
            )
        ],
        note="Every visit.",
    ),
    Form(
        "DM",
        "Informed Consent and Demographics",
        [
            Group(
                "DMIC",
                "Informed Consent",
                ("DS",),
                [
                    date(
                        "ICDAT",
                        "Informed consent date",
                        sdtm="DSSTDTC",
                        links=(
                            link(
                                "Informed Consent Obtained Date",
                                "observation_start_datetime",
                                True,
                            ),
                        ),
                    ),
                ],
            ),
            Group(
                "DM",
                "Demographics",
                ("DM",),
                [
                    date(
                        "BRTHDAT",
                        "Date of birth",
                        sdtm="BRTHDTC",
                        links=(
                            link(
                                "Date of Birth", "textual_finding_original_result", True
                            ),
                        ),
                    ),
                    integer(
                        "AGE",
                        "Age",
                        sdtm="AGE",
                        note="Age in years at informed consent.",
                    ),
                    choice(
                        "SEX",
                        "Sex",
                        "SEX",
                        "M",
                        "F",
                        sdtm="SEX",
                        links=(link("Sex", "categoric_finding_original_result", True),),
                    ),
                    yn(
                        "CHBRP",
                        "Is the subject of childbearing potential?",
                        sdtm="RPORRES",
                    ),
                    choice(
                        "ETHNIC",
                        "Ethnicity",
                        "ETHNIC",
                        "HISPANIC OR LATINO",
                        "NOT HISPANIC OR LATINO",
                        "NOT REPORTED",
                        "UNKNOWN",
                        sdtm="ETHNIC",
                        links=(
                            link(
                                "Ethnicity", "categoric_finding_original_result", True
                            ),
                        ),
                    ),
                    choice(
                        "RACE",
                        "Race",
                        "RACE",
                        "AMERICAN INDIAN OR ALASKA NATIVE",
                        "ASIAN",
                        "BLACK OR AFRICAN AMERICAN",
                        "NATIVE HAWAIIAN OR OTHER PACIFIC ISLANDER",
                        "WHITE",
                        "OTHER",
                        "NOT REPORTED",
                        sdtm="RACE",
                        links=(
                            link("Race", "categoric_finding_original_result", True),
                        ),
                        note="One race per subject here; the EDC build collects one checkbox per race (RACEAIAN, RACEASIA, RACEBLAC, RACENHPI, RACEWHIT, RACEOTH).",
                    ),
                    text("RACEOTSP", "If other, specify", 199, mandatory=False),
                ],
            ),
        ],
        rave="DM",
    ),
    Form(
        "IE",
        "Eligibility",
        [
            Group(
                "IE",
                "Eligibility",
                ("DS", "IE"),
                [
                    yn(
                        "IEYN",
                        "Did the subject meet all eligibility criteria?",
                        links=(
                            link(
                                "Subject Eligible to Continue the Trial",
                                "event_occurred",
                                True,
                            ),
                        ),
                    ),
                    yn(
                        "IENWAIV",
                        "If no, was a waiver granted by the sponsor?",
                        mandatory=False,
                    ),
                    text(
                        "IEWIND",
                        "Name of individual granting the waiver",
                        50,
                        mandatory=False,
                    ),
                    date("IEWDAT", "Waiver date", mandatory=False),
                ],
            ),
            Group(
                "IENM",
                "Criteria Not Met",
                ("IE",),
                [
                    text(
                        "IETESTCD",
                        "Criterion identifier",
                        8,
                        sdtm="IETESTCD",
                        note="Protocol criterion number, e.g. INCL03 or EXCL07.",
                    ),
                    text("IETEST", "Criterion", 200, sdtm="IETEST"),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "MH",
        "Medical/Surgical History",
        [
            Group(
                "MHYN",
                "Any Medical History",
                ("MH",),
                [
                    yn(
                        "MHYN",
                        "Does the subject have any relevant medical or surgical history?",
                    )
                ],
            ),
            Group(
                "MH",
                "Medical/Surgical History",
                ("MH",),
                [
                    text(
                        "MHTERM",
                        "Medical history condition or event",
                        199,
                        sdtm="MHTERM",
                        links=(link(MH, "term", True),),
                        note="Coded with MedDRA.",
                    ),
                    choice(
                        "MHGRADE",
                        "CTCAE grade",
                        "ECSGRADE",
                        "1",
                        "2",
                        "3",
                        "4",
                        sdtm="MHTOXGR",
                        mandatory=False,
                        links=(link(MH, "toxicity_grade"),),
                    ),
                    date(
                        "MHSTDAT",
                        "Start date",
                        sdtm="MHSTDTC",
                        links=(link(MH, "observation_start_datetime"),),
                    ),
                    date(
                        "MHENDAT",
                        "End date",
                        sdtm="MHENDTC",
                        mandatory=False,
                        links=(link(MH, "observation_end_datetime"),),
                    ),
                    flag(
                        "MHONGO",
                        "Ongoing",
                        sdtm="MHENRTPT",
                        links=(link(MH, "continuing"),),
                    ),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "DH",
        "Disease History",
        [
            Group(
                "DH",
                "Disease History",
                ("MH", "RS"),
                [
                    date(
                        "DHDIADAT",
                        "Date of initial diagnosis",
                        sdtm="MHSTDTC",
                        links=(
                            link(
                                "Primary Diagnosis of NSCLC",
                                "observation_start_datetime",
                                True,
                            ),
                        ),
                    ),
                    choice(
                        "DHHIST",
                        "Histology",
                        "ECSHIST",
                        sdtm="MHTERM",
                        links=(link("Primary Diagnosis of NSCLC", "term"),),
                        added=True,
                    ),
                    choice(
                        "DHDIASTG",
                        "Disease stage at initial diagnosis (AJCC v7)",
                        "ECSSTAGE",
                        sdtm="RSORRES",
                    ),
                    choice(
                        "DHCSTAGE",
                        "Disease stage at study entry (AJCC v7)",
                        "ECSSTAGE",
                        sdtm="RSORRES",
                        links=(
                            link(
                                "AJCC Anatomic Stage",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                        note="Stratification factor: Stage IIIB vs Stage IV (AJCC v7, the edition CDISC CT covers, has no Stage IIIC). Must match the stage entered in IRT.",
                    ),
                ],
            )
        ],
        note="NSCLC fields only: the myeloma fields of the build (stage of active myeloma, beta-2 microglobulin, albumin, immunoglobulin and light chain type, bone marrow, FISH) are left out.",
    ),
    Form(
        "PT",
        "Prior Systemic Anticancer Therapy",
        [
            Group(
                "PT",
                "Prior Systemic Anticancer Therapy",
                ("CM",),
                [
                    integer("PTRMNO", "Regimen number", 2, sdtm="CMGRPID"),
                    text(
                        "PTTRT",
                        "Treatment",
                        200,
                        sdtm="CMTRT",
                        links=(link(PST, "treatment", True),),
                    ),
                    choice("PTTYPE", "Type of treatment", "ECSTRTTP", sdtm="CMCLAS"),
                    text("PTTYPESP", "If other, specify", 199, mandatory=False),
                    choice(
                        "PTSET",
                        "Setting",
                        "TRTSET",
                        "NEO-ADJUVANT",
                        "ADJUVANT",
                        "LOCALLY ADVANCED",
                        "METASTATIC",
                        "MAINTENANCE",
                        "UNKNOWN",
                        added=True,
                    ),
                    date(
                        "PTSTDTC",
                        "Start date",
                        sdtm="CMSTDTC",
                        links=(link(PST, "observation_start_datetime"),),
                    ),
                    date(
                        "PTENDTC",
                        "Stop date",
                        sdtm="CMENDTC",
                        links=(link(PST, "observation_end_datetime"),),
                    ),
                    number(
                        "PTDOSE",
                        "Dose",
                        11,
                        4,
                        sdtm="CMDOSE",
                        mandatory=False,
                        links=(link(PST, "dose"),),
                    ),
                    choice(
                        "PTDOSU",
                        "Dose unit",
                        "UNIT",
                        *DOSE_UNITS,
                        sdtm="CMDOSU",
                        mandatory=False,
                        links=(link(PST, "dose_unit"),),
                    ),
                    choice(
                        "PTFREQ",
                        "Frequency",
                        "FREQ",
                        *FREQUENCIES,
                        sdtm="CMDOSFRQ",
                        mandatory=False,
                        links=(link(PST, "frequency"),),
                    ),
                    yn(
                        "PTINTOL", "Was this treatment discontinued due to intolerance?"
                    ),
                    text(
                        "PTINTSP",
                        "If yes, specify",
                        199,
                        mandatory=False,
                        links=(link(PST, "treatment_discontinuation_reason"),),
                    ),
                    choice("PTORRES", "Best response", "ONCRSR", *RESPONSES),
                    choice(
                        "PTPROG",
                        "Did the disease progress or relapse during or after treatment?",
                        "STENRF",
                        "DURING",
                        "AFTER",
                        "UNKNOWN",
                        mandatory=False,
                    ),
                    date(
                        "PTPRDAT",
                        "Date of disease progression or relapse",
                        mandatory=False,
                    ),
                ],
                repeating=True,
            )
        ],
        note="Myeloma fields left out: indication (MM), weekly schedule, IMWG response (replaced by RECIST response).",
    ),
    Form(
        "PRP",
        "Prior Radiotherapy",
        [
            Group(
                "PRPYN",
                "Any Prior Radiotherapy",
                ("PR",),
                [
                    yn(
                        "PRPYN",
                        "Did the subject have prior radiotherapy?",
                        links=(link(PRT, "intervention_occurred", True),),
                    )
                ],
            ),
            Group(
                "PRP",
                "Prior Radiotherapy",
                ("PR",),
                [
                    choice(
                        "PRPSITE",
                        "Site of radiotherapy",
                        "LOC",
                        *LOCATIONS,
                        sdtm="PRLOC",
                        links=(link(PRT, "location"),),
                    ),
                    yn("PTTDYN", "Is the total cumulative dose known?"),
                    number(
                        "PTTOTDOS",
                        "Total cumulative dose (Gy)",
                        8,
                        2,
                        sdtm="PRDOSTOT",
                        mandatory=False,
                        links=(link(PRT, "dose"),),
                    ),
                    choice(
                        "PTSET",
                        "Setting",
                        "TRTSET",
                        "NEO-ADJUVANT",
                        "ADJUVANT",
                        "LOCALLY ADVANCED",
                        "METASTATIC",
                        "MAINTENANCE",
                        "UNKNOWN",
                    ),
                    date(
                        "PRPSDAT",
                        "Start date",
                        sdtm="PRSTDTC",
                        links=(link(PRT, "observation_start_datetime"),),
                    ),
                    date(
                        "PRPEDAT",
                        "End date",
                        sdtm="PRENDTC",
                        links=(link(PRT, "observation_end_datetime"),),
                    ),
                    yn(
                        "PRINTOL", "Was this treatment discontinued due to intolerance?"
                    ),
                    text("PRINTSP", "If yes, specify", 199, mandatory=False),
                    choice("PRBRESP", "Best response", "ONCRSR", *RESPONSES),
                    choice(
                        "PRPROGDA",
                        "Did the disease progress or relapse during or after treatment?",
                        "STENRF",
                        "DURING",
                        "AFTER",
                        "UNKNOWN",
                        mandatory=False,
                    ),
                    date(
                        "PRPRODAT",
                        "Date of disease progression or relapse",
                        mandatory=False,
                    ),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "SU",
        "Smoking History",
        [
            Group(
                "SU",
                "Smoking History",
                ("SU",),
                [
                    yn(
                        "SUYN",
                        "Has tobacco ever been used?",
                        sdtm="SUOCCUR",
                        links=(link("Tobacco History", "intervention_occurred", True),),
                    ),
                    choice(
                        "SUSTAT",
                        "Tobacco use",
                        "NCF",
                        "NEVER",
                        "FORMER",
                        "CURRENT",
                        sdtm="SUNCF",
                    ),
                    choice(
                        "SUTYPE",
                        "Type",
                        "TPCATRS",
                        "CIGARETTES",
                        "CIGARS",
                        "PIPE TOBACCO PRODUCTS",
                        "ELECTRONIC NICOTINE DELIVERY SYSTEMS (ENDS)",
                        "SMOKELESS TOBACCO PRODUCTS",
                        sdtm="SUTRT",
                        mandatory=False,
                        links=(link("Tobacco History", "treatment"),),
                    ),
                    date(
                        "SUSTDAT",
                        "Start date",
                        sdtm="SUSTDTC",
                        mandatory=False,
                        links=(link("Tobacco History", "observation_start_datetime"),),
                    ),
                    choice("SUFREQ", "Cigarettes per day", "ECSCIGPD", mandatory=False),
                    date(
                        "SUENDAT",
                        "Quit date",
                        sdtm="SUENDTC",
                        mandatory=False,
                        links=(link("Tobacco History", "observation_end_datetime"),),
                    ),
                    integer(
                        "SUNUM",
                        "Number of pack-years",
                        3,
                        mandatory=False,
                        links=(link("Tobacco History", "dose"),),
                    ),
                ],
            )
        ],
    ),
    Form(
        "EC",
        "ECOG Performance Status",
        [
            Group(
                "EC",
                "ECOG Performance Status",
                ("RS",),
                [
                    yn(
                        "ECYN",
                        "Was ECOG performance status assessed?",
                        sdtm="RSSTAT",
                        links=(link("ECOG Performance Status", "completion_status"),),
                    ),
                    date(
                        "ECDTC",
                        "Assessment date",
                        sdtm="RSDTC",
                        links=(link("ECOG Performance Status", "collection_datetime"),),
                    ),
                    choice(
                        "ECSTRESN",
                        "ECOG performance status",
                        "ECOG101STR",
                        "0",
                        "1",
                        "2",
                        "3",
                        "4",
                        sdtm="RSSTRESN",
                        links=(
                            link(
                                "ECOG Performance Status",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                ],
            )
        ],
        rave="EC",
    ),
    Form(
        "PE",
        "Physical Examination",
        [
            Group(
                "PE",
                "Physical Examination",
                ("PE",),
                [
                    yn(
                        "PEPERF",
                        "Was a physical examination performed?",
                        sdtm="PESTAT",
                        links=(
                            link(
                                "Physical Examination Significant Findings",
                                "completion_status",
                            ),
                        ),
                    ),
                    date(
                        "PEDAT",
                        "Date of examination",
                        sdtm="PEDTC",
                        links=(
                            link(
                                "Physical Examination Significant Findings",
                                "collection_datetime",
                            ),
                        ),
                    ),
                    yn(
                        "PEFIND",
                        "Were there any clinically significant findings?",
                        links=(
                            link(
                                "Physical Examination Significant Findings",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                        note="Record clinically significant findings as medical history at screening, as adverse events afterwards.",
                    ),
                ],
            )
        ],
        rave="PE2",
    ),
    Form(
        "VS",
        "Vital Signs",
        [
            Group(
                "VS",
                "Vital Signs",
                ("VS",),
                [
                    yn(
                        "VSYN", "Was a vital signs assessment performed?", sdtm="VSSTAT"
                    ),
                    date("VSDAT", "Date of assessment", sdtm="VSDTC"),
                    integer(
                        "VSBPS",
                        "Systolic blood pressure",
                        3,
                        units=("mmHg",),
                        sdtm="VSORRES",
                        links=(
                            link(
                                "Systolic Blood Pressure",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "VSBPD",
                        "Diastolic blood pressure",
                        3,
                        units=("mmHg",),
                        sdtm="VSORRES",
                        links=(
                            link(
                                "Diastolic Blood Pressure",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "VSHRATE",
                        "Pulse rate",
                        3,
                        units=("beats/min",),
                        sdtm="VSORRES",
                        links=(link("Pulse", "numeric_finding_original_result", True),),
                    ),
                    integer(
                        "VSRESP",
                        "Respiratory rate",
                        3,
                        units=("breaths/min",),
                        sdtm="VSORRES",
                        links=(
                            link(
                                "Respiratory Rate",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                        added=True,
                    ),
                    number(
                        "VSTEMP",
                        "Temperature",
                        5,
                        1,
                        units=("C",),
                        sdtm="VSORRES",
                        links=(
                            link(
                                "Body Temperature",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                ],
            )
        ],
        note="Weight, height and pulse oximetry are left out (not in the Schedule of Activities).",
    ),
    Form(
        "LBHEME",
        "Haematology",
        [
            Group(
                "LBHEME",
                "Haematology",
                ("LB",),
                [
                    yn("LBYN", "Was a haematology sample collected?", sdtm="LBSTAT"),
                    date("LBDAT", "Sample date", sdtm="LBDTC"),
                    clock("LBTIM", "Sample time", mandatory=False),
                    lab("RBC", "Erythrocytes (RBC count)", "Erythrocytes", "10^12/L"),
                    lab("WBC", "Leukocytes (WBC count)", "Leukocytes", "10^9/L"),
                    lab("PLATELET", "Platelets", "Thrombocytes", "10^9/L"),
                    lab(
                        "EOSABS",
                        "Eosinophils (absolute count)",
                        "Eosinophils Blood",
                        "10^9/L",
                    ),
                ],
            )
        ],
        rave="LB_HEME",
        note="Analytes of the Schedule of Activities only; the build's other haematology analytes are left out.",
    ),
    Form(
        "LBCHEM",
        "Biochemistry",
        [
            Group(
                "LBCHEM",
                "Biochemistry",
                ("LB",),
                [
                    yn("LBYN", "Was a biochemistry sample collected?", sdtm="LBSTAT"),
                    date("LBDAT", "Sample date", sdtm="LBDTC"),
                    clock("LBTIM", "Sample time", mandatory=False),
                    lab(
                        "ALT",
                        "Alanine aminotransferase (ALT)",
                        "Alanine Aminotransferase, Biochemistry",
                        "U/L",
                    ),
                    lab(
                        "AST",
                        "Aspartate aminotransferase (AST)",
                        "Aspartate Aminotransferase, Biochemistry",
                        "U/L",
                    ),
                    lab(
                        "ALKPH",
                        "Alkaline phosphatase",
                        "Alkaline Phosphatase, Biochemistry",
                        "U/L",
                    ),
                    lab(
                        "BILITOT",
                        "Total bilirubin",
                        "Bilirubin, Biochemistry",
                        "umol/L",
                    ),
                    lab(
                        "GGT",
                        "Gamma glutamyl transferase (GGT)",
                        "GGT",
                        "U/L",
                        added=True,
                    ),
                    lab("ALBUMIN", "Albumin", "Albumin, g/dL", "g/dL"),
                    lab("PROTOT", "Total protein", "Total Protein, g/dL", "g/dL"),
                    lab("CREAT", "Creatinine", "Creatinine, Biochemistry", "umol/L"),
                    lab(
                        "EGFR",
                        "eGFR (CKD-EPI)",
                        "eGFR Using CKD-EPI Formula",
                        "mL/min/1.73m2",
                        added=True,
                    ),
                    lab("SODIUM", "Sodium", "Sodium, Biochemistry", "mmol/L"),
                    lab("POTAS", "Potassium", "Potassium, Biochemistry", "mmol/L"),
                    lab("AMYLASE", "Amylase", "Amylase, Biochemistry", "U/L"),
                    lab("LIPASE", "Lipase", "Lipase, Biochemistry", "U/L"),
                    lab(
                        "CRP", "C-reactive protein", "C-Reactive Protein Plasma", "mg/L"
                    ),
                ],
            )
        ],
        rave="LB_CHEM",
        note="Analytes of the Schedule of Activities only; GGT and eGFR are added.",
    ),
    Form(
        "LBCOAG",
        "Coagulation",
        [
            Group(
                "LBCOAG",
                "Coagulation",
                ("LB",),
                [
                    yn("LBYN", "Was a coagulation sample collected?", sdtm="LBSTAT"),
                    date("LBDAT", "Sample date", sdtm="LBDTC"),
                    clock("LBTIM", "Sample time", mandatory=False),
                    lab("PT", "Prothrombin time", "Prothrombin Time, Plasma", "s"),
                    lab("INR", "International normalised ratio (INR)", "INR", "ratio"),
                ],
            )
        ],
        rave="LB_COAG",
    ),
    Form(
        "LBURIN",
        "Urinalysis",
        [
            Group(
                "LBURIN",
                "Urinalysis (Dipstick)",
                ("LB",),
                [
                    yn(
                        "LBYN",
                        "Was a urine sample collected?",
                        sdtm="LBSTAT",
                        added=True,
                    ),
                    date("LBUMDAT", "Sample date", sdtm="LBDTC"),
                    clock("LBUMTIM", "Sample time", mandatory=False),
                    dipstick("UPH", "pH", "PH Dipstick", added=True),
                    dipstick("UPROT", "Protein", "Protein Urine, Stick", added=True),
                    dipstick("UGLUC", "Glucose", "Glucose Dipstick", added=True),
                    dipstick(
                        "URBC",
                        "Erythrocytes (blood)",
                        "Erythrocytes in Urine, Urinalysis",
                    ),
                    dipstick("UWBC", "Leukocytes", "Leukocytes in Urine, Urinalysis"),
                    dipstick("UNITRIT", "Nitrite", "Nitrite, Urinalysis", added=True),
                    dipstick("UBILI", "Bilirubin", "Bilirubin Urine", added=True),
                    dipstick(
                        "UUROBIL", "Urobilinogen", "Urobilinogen Urine", added=True
                    ),
                ],
            )
        ],
        rave="LB_UM",
        note="Rebuilt from the build's empty urine microscopy form (RBC, WBC, casts) as the dipstick panel of the Schedule of Activities.",
    ),
    Form(
        "LBPG",
        "Pregnancy Test",
        [
            Group(
                "LBPG",
                "Urine Pregnancy Test",
                ("LB",),
                [
                    yn(
                        "LBYN",
                        "Was a urine pregnancy test performed?",
                        sdtm="LBSTAT",
                        links=(
                            link("Choriogonadotropin Beta, Urine", "completion_status"),
                        ),
                    ),
                    date(
                        "LBDAT",
                        "Date of assessment",
                        sdtm="LBDTC",
                        links=(
                            link(
                                "Choriogonadotropin Beta, Urine", "collection_datetime"
                            ),
                        ),
                    ),
                    choice(
                        "LBORRES",
                        "Result",
                        "LBSTRESC",
                        "NEGATIVE",
                        "POSITIVE",
                        sdtm="LBORRES",
                        links=(
                            link(
                                "Choriogonadotropin Beta, Urine",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                ],
            )
        ],
        rave="LB_PG",
        note="For participants of childbearing potential.",
    ),
    Form(
        "EG",
        "12-Lead ECG",
        [
            Group(
                "EG",
                "12-Lead ECG",
                ("EG",),
                [
                    yn(
                        "EGSTAT",
                        "Was a 12-lead ECG performed?",
                        sdtm="EGSTAT",
                        links=on_all(ECG_NUMERIC, "completion_status"),
                    ),
                    date(
                        "EGDAT",
                        "Date of 12-lead ECG",
                        sdtm="EGDTC",
                        links=on_all(ECG_ALL, "collection_datetime"),
                    ),
                    clock("EGTIM", "Time of 12-lead ECG", mandatory=False),
                    integer(
                        "EGHR",
                        "Heart rate",
                        3,
                        units=("beats/min",),
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG Mean Heart Rate",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "EGPR",
                        "PR interval",
                        4,
                        units=("msec",),
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG PR Interval",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "EGQRS",
                        "QRS duration",
                        4,
                        units=("msec",),
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG QRS Duration",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "EGQT",
                        "QT interval",
                        4,
                        units=("msec",),
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG QT Interval",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "EGQTCF",
                        "QTcF interval (Fridericia)",
                        4,
                        units=("msec",),
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG QTcF Interval",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    integer(
                        "EGQTCB",
                        "QTcB interval (Bazett)",
                        4,
                        units=("msec",),
                        sdtm="EGORRES",
                        mandatory=False,
                        links=(
                            link(
                                "ECG QTcB Interval",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                        added=True,
                    ),
                    choice(
                        "EGINTP",
                        "Overall interpretation",
                        "NORMABNM",
                        "NORMAL",
                        "ABNORMAL",
                        sdtm="EGORRES",
                        links=(
                            link(
                                "ECG Interpretation",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    yn(
                        "EGCLSIG",
                        "If abnormal, is it clinically significant?",
                        sdtm="EGCLSIG",
                        mandatory=False,
                        links=(link("ECG Interpretation", "clinically_significant"),),
                        added=True,
                    ),
                    text(
                        "EGOTHSP",
                        "If abnormal, specify",
                        199,
                        mandatory=False,
                        links=(
                            link("ECG Interpretation", "finding_original_result_text"),
                        ),
                    ),
                ],
            )
        ],
    ),
    Form(
        "EO",
        "ECHO/MUGA",
        [
            Group(
                "EO",
                "ECHO/MUGA",
                ("CV",),
                [
                    yn(
                        "EOYN",
                        "Was an echocardiogram or MUGA scan performed?",
                        sdtm="CVSTAT",
                        links=(
                            link(
                                "Left Ventricular Ejection Fraction",
                                "completion_status",
                            ),
                        ),
                    ),
                    date(
                        "EODAT",
                        "Date of assessment",
                        sdtm="CVDTC",
                        links=(
                            link(
                                "Left Ventricular Ejection Fraction",
                                "collection_datetime",
                            ),
                        ),
                    ),
                    choice(
                        "EOTOA",
                        "Type of assessment",
                        "METHOD",
                        "ECHOCARDIOGRAPHY",
                        "MUGA",
                        sdtm="CVMETHOD",
                        links=(link("Left Ventricular Ejection Fraction", "method"),),
                    ),
                    choice("EOTQA", "Technical quality of assessment", "ECSIMGQ"),
                    number(
                        "EOLVEFP",
                        "Left ventricular ejection fraction",
                        5,
                        1,
                        units=("%",),
                        sdtm="CVORRES",
                        links=(
                            link(
                                "Left Ventricular Ejection Fraction",
                                "numeric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    text("EOINTP", "Overall interpretation", 200, mandatory=False),
                ],
            )
        ],
        note="When clinically indicated or required for cardiac assessment.",
    ),
    Form(
        "TA",
        "Tumour Assessment",
        [
            Group(
                "TA",
                "Tumour Assessment",
                ("PR",),
                [
                    yn(
                        "TAYN",
                        "Was a tumour assessment performed at this visit?",
                        links=(link("Tumour Imaging", "intervention_occurred", True),),
                    ),
                    text(
                        "TAYNSP",
                        "If no, provide reason",
                        200,
                        mandatory=False,
                        links=(link("Tumour Imaging", "reason_not_done"),),
                    ),
                ],
            )
        ],
        note="CT or MRI of disease sites, same modality when feasible; images also go to blinded independent central review.",
    ),
    Form(
        "TL",
        "Target Lesions (RECIST 1.1)",
        [
            Group(
                "TL",
                "Target Lesion Assessment",
                ("TU", "TR"),
                [
                    integer(
                        "TLNO",
                        "Lesion number",
                        1,
                        sdtm="TULNKID",
                        links=on_all((TL_ID, TL_LD, TL_SA, TL_ST), "link_id"),
                    ),
                    choice(
                        "TLLOC",
                        "Anatomical location",
                        "LOC",
                        *LOCATIONS,
                        sdtm="TULOC",
                        links=(link(TL_ID, "location", True),),
                    ),
                    text("TLLOCSP", "Location detail", 200, mandatory=False),
                    date(
                        "TLDAT",
                        "Scan date",
                        sdtm="TRDTC",
                        links=on_all(
                            (TL_ID, TL_LD, TL_SA, TL_ST), "collection_datetime"
                        ),
                    ),
                    choice(
                        "TLMTH",
                        "Modality",
                        "METHOD",
                        *MODALITIES,
                        sdtm="TRMETHOD",
                        links=on_all((TL_ID, TL_LD, TL_SA), "method"),
                    ),
                    choice(
                        "TLSTAT",
                        "Lesion state",
                        "TRPROPRS",
                        "PRESENT",
                        "ABSENT",
                        "NE",
                        sdtm="TRORRES",
                        links=(link(TL_ST, "categoric_finding_original_result", True),),
                    ),
                    text("TLDESC", "Lesion description", 200, mandatory=False),
                    yn("TLMERGYN", "Has the lesion merged or split?", "Y", "N", "NA"),
                    integer("TLMERGE", "Merged with lesion number", 1, mandatory=False),
                    number(
                        "TLLADIA",
                        "Longest diameter (non-nodal lesions)",
                        7,
                        2,
                        units=("mm",),
                        sdtm="TRORRES",
                        mandatory=False,
                        links=(link(TL_LD, "numeric_finding_original_result", True),),
                    ),
                    number(
                        "TLSADIA",
                        "Short axis (nodal lesions)",
                        7,
                        2,
                        units=("mm",),
                        sdtm="TRORRES",
                        mandatory=False,
                        links=(link(TL_SA, "numeric_finding_original_result", True),),
                    ),
                ],
                repeating=True,
            )
        ],
        note="Up to 5 target lesions (2 per organ) identified at screening and measured at each tumour assessment.",
    ),
    Form(
        "NTL",
        "Non-target Lesions (RECIST 1.1)",
        [
            Group(
                "NTL",
                "Non-target Lesion Assessment",
                ("TU", "TR"),
                [
                    integer(
                        "NTLNO",
                        "Lesion number",
                        2,
                        sdtm="TULNKID",
                        links=on_all((NTL_ID, NTL_ST), "link_id"),
                    ),
                    choice(
                        "NTLLOC",
                        "Anatomical location",
                        "LOC",
                        *LOCATIONS,
                        sdtm="TULOC",
                        links=(link(NTL_ID, "location", True),),
                    ),
                    text("NTLLCSP", "Location detail", 200, mandatory=False),
                    date(
                        "NTLSDAT",
                        "Scan date",
                        sdtm="TRDTC",
                        links=on_all((NTL_ID, NTL_ST), "collection_datetime"),
                    ),
                    choice(
                        "NTLMTH",
                        "Modality",
                        "METHOD",
                        *MODALITIES,
                        sdtm="TRMETHOD",
                        links=(link(NTL_ID, "method"),),
                    ),
                    choice(
                        "NTLSTAT",
                        "Lesion state",
                        "TRPROPRS",
                        "PRESENT",
                        "ABSENT",
                        "UNEQUIVOCAL",
                        "NE",
                        sdtm="TRORRES",
                        links=(
                            link(NTL_ST, "categoric_finding_original_result", True),
                        ),
                        note="UNEQUIVOCAL: unequivocal progression.",
                    ),
                ],
                repeating=True,
            )
        ],
        note="Non-target lesions are followed, not measured: the build's measurement fields are left out.",
    ),
    Form(
        "NL",
        "New Lesions (RECIST 1.1)",
        [
            Group(
                "NLYN",
                "Any New Lesions",
                ("TU",),
                [yn("NLYN", "Were any new lesions identified at this assessment?")],
            ),
            Group(
                "NL",
                "New Lesion Assessment",
                ("TU", "TR"),
                [
                    integer(
                        "NLNUM",
                        "Lesion number",
                        2,
                        sdtm="TULNKID",
                        links=on_all((NL_ID, NL_ST), "link_id"),
                    ),
                    choice(
                        "NLLOC",
                        "Anatomical location",
                        "LOC",
                        *LOCATIONS,
                        sdtm="TULOC",
                        links=(link(NL_ID, "location", True),),
                    ),
                    text("NLLOCSP", "Location detail", 200, mandatory=False),
                    date(
                        "NLDAT",
                        "Scan date",
                        sdtm="TRDTC",
                        links=on_all((NL_ID, NL_ST), "collection_datetime"),
                    ),
                    choice(
                        "NLMTH",
                        "Modality",
                        "METHOD",
                        *MODALITIES,
                        sdtm="TRMETHOD",
                        links=(link(NL_ID, "method"),),
                    ),
                    choice(
                        "NLSTAT",
                        "Lesion state",
                        "TRPROPRS",
                        "EQUIVOCAL",
                        "UNEQUIVOCAL",
                        "NE",
                        sdtm="TRORRES",
                        links=(link(NL_ST, "categoric_finding_original_result", True),),
                    ),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "RA",
        "RECIST 1.1 Response Assessment",
        [
            Group(
                "RA",
                "RECIST 1.1 Response Assessment",
                ("RS",),
                [
                    yn("RAYN", "Was a response assessment performed?", sdtm="RSSTAT"),
                    text("RASPEC", "If no, specify", 200, mandatory=False),
                    date(
                        "RADAT",
                        "Date of response assessment",
                        sdtm="RSDTC",
                        links=on_all(
                            [
                                f"{n} (RECIST 1.1)"
                                for n in (
                                    "Target Response",
                                    "Non-target Response",
                                    "New Lesion Progression",
                                    "Overall Response",
                                )
                            ],
                            "collection_datetime",
                        ),
                        added=True,
                    ),
                    choice(
                        "RATL",
                        "Evaluation of target lesions",
                        "ONCRSR",
                        *RESPONSES,
                        sdtm="RSORRES",
                        links=(
                            link(
                                "Target Response (RECIST 1.1)",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    choice(
                        "RANTL",
                        "Evaluation of non-target lesions",
                        "ONCRSR",
                        "CR",
                        "NON-CR/NON-PD",
                        "PD",
                        "NE",
                        sdtm="RSORRES",
                        links=(
                            link(
                                "Non-target Response (RECIST 1.1)",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    yn(
                        "RANLSIN",
                        "Were there new lesions since baseline?",
                        sdtm="RSORRES",
                        links=(
                            link(
                                "New Lesion Progression (RECIST 1.1)",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    choice(
                        "RAOVER",
                        "Overall response",
                        "ONCRSR",
                        *RESPONSES,
                        sdtm="RSORRES",
                        links=(
                            link(
                                "Overall Response (RECIST 1.1)",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                ],
            )
        ],
    ),
    Form(
        "QS",
        "Quality of Life Questionnaire",
        [
            Group(
                "QS",
                "Questionnaire Completion",
                ("QS",),
                [
                    yn(
                        "QSYN",
                        "Was the questionnaire completed?",
                        sdtm="QSSTAT",
                        links=(
                            link(
                                "Quality of Life Questionnaire Completion",
                                "completion_status",
                                True,
                            ),
                        ),
                        added=True,
                    ),
                    date(
                        "QSDAT",
                        "Date of completion",
                        sdtm="QSDTC",
                        links=(
                            link(
                                "Quality of Life Questionnaire Completion",
                                "collection_datetime",
                            ),
                        ),
                        added=True,
                    ),
                    text(
                        "QSREASND",
                        "If not completed, reason",
                        200,
                        sdtm="QSREASND",
                        mandatory=False,
                        links=(
                            link(
                                "Quality of Life Questionnaire Completion",
                                "reason_not_done",
                            ),
                        ),
                        added=True,
                    ),
                ],
            )
        ],
        note="Completion only: the instrument is not chosen yet. The build's FACT-MM (a myeloma questionnaire under licence) is left out.",
    ),
    Form(
        "EX",
        "Lumavant Administration",
        [
            Group(
                "EX",
                "Lumavant Administration",
                ("EC",),
                [
                    integer("EXCYCLE", "Cycle", 2, sdtm="ECSPID"),
                    choice(
                        "EXDRUG",
                        "Study drug",
                        "ECSARM",
                        sdtm="ECTRT",
                        links=(link(LUM, "dose_regimen"),),
                        note="Regimen A is DRUG_1 and regimen B is DRUG_2 in the EDC build.",
                    ),
                    yn(
                        "EXOCCUR",
                        "Was Lumavant administered?",
                        sdtm="ECOCCUR",
                        links=(link(LUM, "intervention_occurred"),),
                        added=True,
                    ),
                    date(
                        "EXSTDAT",
                        "Date of infusion",
                        sdtm="ECSTDTC",
                        links=(link(LUM, "observation_start_datetime"),),
                    ),
                    clock("EXSTTIM", "Infusion start time"),
                    clock(
                        "EXENTIM",
                        "Infusion end time",
                        links=(link(LUM, "observation_end_datetime"),),
                        added=True,
                    ),
                    number(
                        "EXDOSE",
                        "Dose administered",
                        6,
                        1,
                        sdtm="ECDOSE",
                        links=(link(LUM, "dose", True),),
                    ),
                    yn("EXACND", "Was the infusion interrupted or the dose withheld?"),
                    text("EXACSP", "If yes, specify", 200, mandatory=False),
                    choice(
                        "EXACTION",
                        "Action taken with study drug",
                        "ACN",
                        "DOSE NOT CHANGED",
                        "DOSE REDUCED",
                        "DRUG INTERRUPTED",
                        "DRUG WITHDRAWN",
                        sdtm="ECADJ",
                    ),
                    choice(
                        "EXREAS",
                        "Reason for action",
                        "ECSACNRS",
                        mandatory=False,
                        links=(link(LUM, "reason_for_dose_ajdustment"),),
                    ),
                    text("EXREASSP", "If other, specify", 199, mandatory=False),
                    text(
                        "EXAE", "Associated adverse event number", 199, mandatory=False
                    ),
                ],
                repeating=True,
            )
        ],
        note="One intravenous infusion per 21-day cycle: the build's weekly dosing fields (dose week, once/twice weekly regimen, prescribed dose level) are left out.",
    ),
    Form(
        "PC",
        "Lumavant PK Blood Sample",
        [
            Group(
                "PC",
                "Pharmacokinetic Blood Sample",
                ("PC",),
                [
                    date("PCEXDAT", "Date of dose prior to PK sampling"),
                    clock(
                        "PCEXTIM", "Time of dose prior to PK sampling", mandatory=False
                    ),
                    choice(
                        "PCTPT",
                        "Timepoint",
                        "ECSTPT",
                        sdtm="PCTPT",
                        links=(link(PK, "time_point", True),),
                    ),
                    flag(
                        "PCND",
                        "Not done",
                        sdtm="PCSTAT",
                        links=(link(PK, "completion_status"),),
                    ),
                    text(
                        "PCREAS",
                        "Reason not done",
                        200,
                        sdtm="PCREASND",
                        mandatory=False,
                        links=(link(PK, "reason_not_done"),),
                    ),
                    date(
                        "PCDAT",
                        "Date of sampling",
                        sdtm="PCDTC",
                        links=(link(PK, "collection_datetime"),),
                    ),
                    clock("PCTIM", "Time of sampling"),
                ],
                repeating=True,
            )
        ],
        note="The concentration comes from the bioanalytical laboratory.",
    ),
    Form(
        "PD",
        "PD Blood Sample",
        [
            Group(
                "PD",
                "Pharmacodynamic Blood Sample",
                ("LB",),
                [
                    date("PDEXDAT", "Date of dose prior to PD sampling"),
                    clock(
                        "PDEXTIM", "Time of dose prior to PD sampling", mandatory=False
                    ),
                    choice(
                        "PDTPT",
                        "Timepoint",
                        "ECSTPT",
                        "PRE-DOSE",
                        "4 HOURS POST-DOSE",
                        sdtm="LBTPT",
                        links=(link(PD, "time_point", True),),
                    ),
                    flag(
                        "PDND",
                        "Not done",
                        sdtm="LBSTAT",
                        links=(link(PD, "completion_status"),),
                    ),
                    text(
                        "PDRSNND",
                        "Reason not done",
                        200,
                        sdtm="LBREASND",
                        mandatory=False,
                        links=(link(PD, "reason_not_done"),),
                    ),
                    date(
                        "PDDTC",
                        "Date of sampling",
                        sdtm="LBDTC",
                        links=(link(PD, "collection_datetime"),),
                    ),
                    clock("PDTIME", "Time of sampling"),
                ],
                repeating=True,
            )
        ],
    ),
    Form(
        "AE",
        "Adverse Events",
        [
            Group(
                "AEYN",
                "Any Adverse Events",
                ("AE",),
                [yn("AEYN", "Did the subject have any adverse events?")],
            ),
            Group(
                "AE",
                "Adverse Events",
                ("AE",),
                [
                    text(
                        "AETERM",
                        "Adverse event",
                        200,
                        sdtm="AETERM",
                        links=(link(AE, "term", True),),
                        note="Coded with MedDRA.",
                    ),
                    date(
                        "AESTDAT",
                        "Start date",
                        sdtm="AESTDTC",
                        links=(link(AE, "observation_start_datetime"),),
                    ),
                    date(
                        "AEENDAT",
                        "End date",
                        sdtm="AEENDTC",
                        mandatory=False,
                        links=(link(AE, "observation_end_datetime"),),
                    ),
                    flag(
                        "AEONGO",
                        "Ongoing",
                        sdtm="AEENRTPT",
                        links=(link(AE, "continuing"),),
                    ),
                    choice(
                        "AETOXGR",
                        "CTCAE grade",
                        "ECSGRADE",
                        sdtm="AETOXGR",
                        links=(link(AE, "toxicity_grade"),),
                    ),
                    yn(
                        "AESER",
                        "Serious event",
                        sdtm="AESER",
                        links=(link(AE, "serious"),),
                    ),
                    flag(
                        "AESDTH",
                        "Serious: results in death",
                        sdtm="AESDTH",
                        links=(link(AE, "death"),),
                    ),
                    flag(
                        "AESLIFE",
                        "Serious: life-threatening",
                        sdtm="AESLIFE",
                        links=(link(AE, "life_threatening"),),
                    ),
                    flag(
                        "AESHOSP",
                        "Serious: requires or prolongs hospitalisation",
                        sdtm="AESHOSP",
                        links=(link(AE, "hospitalisation"),),
                    ),
                    flag(
                        "AESDISAB",
                        "Serious: persistent or significant disability or incapacity",
                        sdtm="AESDISAB",
                        links=(link(AE, "disability"),),
                    ),
                    flag(
                        "AESCONG",
                        "Serious: congenital anomaly or birth defect",
                        sdtm="AESCONG",
                        links=(link(AE, "congenital"),),
                    ),
                    flag(
                        "AESMIE",
                        "Serious: other medically important event",
                        sdtm="AESMIE",
                        links=(link(AE, "medically_imp_serious_event"),),
                    ),
                    date("AEHSTDAT", "Date of hospital admission", mandatory=False),
                    date("AEHENDAT", "Date of hospital discharge", mandatory=False),
                    choice(
                        "AEREL",
                        "Relationship to Lumavant",
                        "ECSREL",
                        sdtm="AEREL",
                        links=(link(AE, "causality"),),
                    ),
                    choice(
                        "AEACN",
                        "Action taken with Lumavant",
                        "ACN",
                        "DOSE NOT CHANGED",
                        "DOSE REDUCED",
                        "DRUG INTERRUPTED",
                        "DRUG WITHDRAWN",
                        "NOT APPLICABLE",
                        "UNKNOWN",
                        sdtm="AEACN",
                        links=(link(AE, "action_taken"),),
                    ),
                    flag(
                        "AEACN2",
                        "Other action: concomitant medication given",
                        sdtm="AECONTRT",
                    ),
                    text(
                        "AEACNCM",
                        "Concomitant medication numbers",
                        199,
                        mandatory=False,
                    ),
                    flag("AEACN3", "Other action: concomitant procedure performed"),
                    text(
                        "AEACNCP", "Concomitant procedure numbers", 199, mandatory=False
                    ),
                    choice(
                        "AEOUT",
                        "Outcome",
                        "OUT",
                        "RECOVERED/RESOLVED",
                        "RECOVERING/RESOLVING",
                        "NOT RECOVERED/NOT RESOLVED",
                        "RECOVERED/RESOLVED WITH SEQUELAE",
                        "FATAL",
                        "UNKNOWN",
                        sdtm="AEOUT",
                        links=(link(AE, "outcome"),),
                    ),
                    yn("AEDIS", "Did the adverse event cause study discontinuation?"),
                ],
                repeating=True,
            ),
        ],
        note="From informed consent; during survival follow-up only serious adverse events related to study drug. The build's second drug fields (relationship and action for DRUG_2) are merged: each participant receives one regimen.",
    ),
    Form(
        "CM",
        "Concomitant Medications",
        [
            Group(
                "CMYN",
                "Any Concomitant Medications",
                ("CM",),
                [yn("CMYN", "Did the subject take any concomitant medications?")],
            ),
            Group(
                "CM",
                "Concomitant Medications",
                ("CM",),
                [
                    text(
                        "CMTRT",
                        "Medication or therapy name",
                        200,
                        sdtm="CMTRT",
                        links=(link(CM, "treatment", True),),
                        note="Coded with WHODrug.",
                    ),
                    choice(
                        "CMINDC",
                        "Indication",
                        "ECSINDC",
                        sdtm="CMINDC",
                        links=(link(CM, "primary_indication"),),
                    ),
                    text(
                        "CMEVNO",
                        "Adverse event or medical history number",
                        20,
                        mandatory=False,
                    ),
                    text("CMINDSP", "Indication, specify", 100, mandatory=False),
                    date(
                        "CMSTDAT",
                        "Start date",
                        sdtm="CMSTDTC",
                        links=(link(CM, "observation_start_datetime"),),
                    ),
                    date(
                        "CMENDAT",
                        "End date",
                        sdtm="CMENDTC",
                        mandatory=False,
                        links=(link(CM, "observation_end_datetime"),),
                    ),
                    flag(
                        "CMONGO",
                        "Ongoing",
                        sdtm="CMENRTPT",
                        links=(link(CM, "continuing"),),
                    ),
                    number(
                        "CMDSTXT",
                        "Dose",
                        11,
                        4,
                        sdtm="CMDOSE",
                        links=(link(CM, "dose"),),
                    ),
                    choice(
                        "CMDOSU",
                        "Dose unit",
                        "UNIT",
                        *DOSE_UNITS,
                        sdtm="CMDOSU",
                        links=(link(CM, "dose_unit"),),
                    ),
                    choice(
                        "CMROUTE",
                        "Route",
                        "ROUTE",
                        *ROUTES,
                        sdtm="CMROUTE",
                        links=(link(CM, "route"),),
                    ),
                    choice(
                        "CMDOSFRQ",
                        "Frequency",
                        "FREQ",
                        *FREQUENCIES,
                        sdtm="CMDOSFRQ",
                        links=(link(CM, "frequency"),),
                    ),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "CP",
        "Concomitant Procedures",
        [
            Group(
                "CPYN",
                "Any Concomitant Procedures",
                ("PR",),
                [yn("CPYN", "Did the subject have any concomitant procedures?")],
            ),
            Group(
                "CP",
                "Concomitant Procedures",
                ("PR",),
                [
                    text(
                        "CPTRT",
                        "Procedure",
                        199,
                        sdtm="PRTRT",
                        links=(link(PR, "treatment", True),),
                        note="Coded with MedDRA.",
                    ),
                    choice(
                        "CPINDC",
                        "Indication",
                        "ECSINDC",
                        "ADVERSE EVENT",
                        "MEDICAL HISTORY",
                        "BEST SUPPORTIVE CARE",
                        "OTHER",
                        sdtm="PRINDC",
                        links=(link(PR, "primary_indication"),),
                    ),
                    text("CPINDCSP", "Indication, specify", 199, mandatory=False),
                    text("CPMH", "Associated medical history", 199, mandatory=False),
                    text("CPAE", "Associated adverse event", 199, mandatory=False),
                    date(
                        "CPSTDAT",
                        "Start date",
                        sdtm="PRSTDTC",
                        links=(link(PR, "observation_start_datetime"),),
                    ),
                    flag(
                        "CPONGO",
                        "Ongoing",
                        sdtm="PRENRTPT",
                        links=(link(PR, "continuing"),),
                    ),
                    date(
                        "CPENDAT",
                        "End date",
                        sdtm="PRENDTC",
                        mandatory=False,
                        links=(link(PR, "observation_end_datetime"),),
                    ),
                ],
                repeating=True,
            ),
        ],
    ),
    Form(
        "EOT",
        "End of Treatment",
        [
            Group(
                "EOT",
                "End of Treatment",
                ("DS",),
                [
                    date(
                        "DSSTDAT",
                        "Date of discontinuation",
                        sdtm="DSSTDTC",
                        links=(
                            link(
                                "Last Date on Trial Product",
                                "observation_start_datetime",
                            ),
                        ),
                    ),
                    choice(
                        "DSREAS2",
                        "Primary reason for discontinuation",
                        "NCOMPLT",
                        "PROGRESSIVE DISEASE",
                        "ADVERSE EVENT",
                        "WITHDRAWAL BY SUBJECT",
                        "PHYSICIAN DECISION",
                        "PREGNANCY",
                        "DEATH",
                        "LOST TO FOLLOW-UP",
                        sdtm="DSDECOD",
                        links=(link("Last Date on Trial Product", "decod", True),),
                        note="Toxicity to study drug is ADVERSE EVENT.",
                    ),
                    text("DSTERM3", "If adverse event, specify", 199, mandatory=False),
                    text(
                        "DSTERM2",
                        "Specify",
                        200,
                        sdtm="DSTERM",
                        mandatory=False,
                        links=(link("Last Date on Trial Product", "term"),),
                    ),
                    yn(
                        "DSFUP",
                        "Is the subject willing to continue into survival follow-up?",
                    ),
                ],
            )
        ],
        rave="DS2",
    ),
    Form(
        "SFU30",
        "30-Day Safety Follow-up",
        [
            Group(
                "SFU30",
                "30-Day Safety Follow-up",
                ("DS",),
                [
                    date("DSFDAT", "Date of 30-day safety follow-up"),
                    yn("DSFYN", "Was the subject contacted?"),
                    yn(
                        "DSFATYN",
                        "Were any anticancer therapies taken since the last dose of study drug?",
                    ),
                    yn("SVAE", "Were any adverse events reported?"),
                ],
            )
        ],
        rave="SFU_30",
        note="About 30 days after the last dose. Myeloma status left out. New anticancer therapy goes on the subsequent anticancer therapy form, adverse events on the adverse event form.",
    ),
    Form(
        "NPT",
        "Subsequent Anticancer Therapy",
        [
            Group(
                "NPTYN",
                "Any Subsequent Anticancer Therapy",
                ("CM",),
                [
                    yn(
                        "NPTYN",
                        "Did the subject receive any anticancer therapy after the end of treatment?",
                    )
                ],
            ),
            Group(
                "NPT",
                "Subsequent Anticancer Therapy",
                ("CM",),
                [
                    text(
                        "NPTTERM",
                        "Anticancer agent name",
                        199,
                        sdtm="CMTRT",
                        links=(link(SAT, "treatment", True),),
                    ),
                    choice("NPTTYPE", "Type of therapy", "ECSTRTTP", sdtm="CMCLAS"),
                    text("NPTTYSP", "If other, specify", 199, mandatory=False),
                    choice(
                        "NPTSET",
                        "Setting",
                        "TRTSET",
                        "NEO-ADJUVANT",
                        "ADJUVANT",
                        "LOCALLY ADVANCED",
                        "METASTATIC",
                        "MAINTENANCE",
                        "UNKNOWN",
                    ),
                    date(
                        "NPTSTDAT",
                        "Start date",
                        sdtm="CMSTDTC",
                        links=(link(SAT, "observation_start_datetime"),),
                    ),
                    date(
                        "NPTENDAT",
                        "End date",
                        sdtm="CMENDTC",
                        mandatory=False,
                        links=(link(SAT, "observation_end_datetime"),),
                    ),
                    flag("NPTONGO", "Ongoing", sdtm="CMENRTPT"),
                ],
                repeating=True,
            ),
        ],
        note="The build's dose, route and frequency fields are left out.",
    ),
    Form(
        "SFU",
        "Survival Follow-up",
        [
            Group(
                "SFU",
                "Survival Follow-up",
                ("SS",),
                [
                    date(
                        "SFUDAT",
                        "Date of follow-up",
                        sdtm="SSDTC",
                        links=on_all(
                            (SURV, "Information Source for Survival Status"),
                            "collection_datetime",
                        ),
                    ),
                    yn("SFUYN", "Was the subject contacted?"),
                    choice(
                        "SFUSTAT",
                        "Subject status",
                        "SSTATRS",
                        "ALIVE",
                        "DEAD",
                        "UNKNOWN",
                        sdtm="SSORRES",
                        links=(link(SURV, "categoric_finding_original_result", True),),
                    ),
                    choice(
                        "SFUSTPR",
                        "Who provided the subject's status?",
                        "EVAL",
                        "STUDY SUBJECT",
                        "FAMILY MEMBER",
                        "CAREGIVER",
                        "HEALTH CARE PROFESSIONAL",
                        sdtm="SSORRES",
                        links=(
                            link(
                                "Information Source for Survival Status",
                                "categoric_finding_original_result",
                                True,
                            ),
                        ),
                    ),
                    yn(
                        "SFUPROG",
                        "Has the subject's disease progressed?",
                        "Y",
                        "N",
                        "U",
                    ),
                    date("SFUPRODT", "If yes, date of progression", mandatory=False),
                ],
                repeating=True,
            )
        ],
        note="Field SFUDISPRO of the build is SFUPROG here (SAS names have 8 characters at most).",
    ),
    Form(
        "DD",
        "Death Report",
        [
            Group(
                "DD",
                "Death Report",
                ("DD", "DS"),
                [
                    date(
                        "DSDTHDAT",
                        "Date of death",
                        sdtm="DTHDTC",
                        links=(link(DTH, "collection_datetime"),),
                    ),
                    choice(
                        "DSDTHCAU",
                        "Primary cause of death",
                        "ECSDTHC",
                        sdtm="DDORRES",
                        links=(link(DTH, "categoric_finding_original_result", True),),
                    ),
                    text("DTHCAUSP", "If other, specify", 199, mandatory=False),
                    yn("DSDTHAUT", "Was an autopsy performed?"),
                    date("DSAUTDAT", "If yes, date of autopsy", mandatory=False),
                    text("DSDCOMM", "Any pertinent findings", 199, mandatory=False),
                ],
            )
        ],
        rave="DS_D",
        note="Information source checkboxes of the build are left out.",
    ),
    Form(
        "DS",
        "End of Study",
        [
            Group(
                "DS",
                "End of Study",
                ("DS",),
                [
                    date(
                        "DSSTDAT",
                        "Date of completion or discontinuation",
                        sdtm="DSSTDTC",
                    ),
                    choice(
                        "DSDECODE",
                        "Subject study disposition",
                        "NCOMPLT",
                        "COMPLETED",
                        "SCREEN FAILURE",
                        "DEATH",
                        "WITHDRAWAL BY SUBJECT",
                        "LOST TO FOLLOW-UP",
                        "PHYSICIAN DECISION",
                        "STUDY TERMINATED BY SPONSOR",
                        sdtm="DSDECOD",
                    ),
                    text("DSTERM", "Specify", 200, sdtm="DSTERM", mandatory=False),
                ],
            )
        ],
        note="End of study participation. Not a Schedule of Activities row: every subject has one.",
    ),
]


# --------------------------------------------------------------------------
# CSV files for importers.run_import_crfs
# --------------------------------------------------------------------------
COLUMNS = {
    "odm_vendor_namespaces.csv": ["name", "prefix", "url"],
    "odm_vendor_attributes.csv": [
        "namespace",
        "name",
        "compatible_types",
        "data_type",
        "value_regex",
        "element_name",
    ],
    "odm_vendor_elements.csv": ["namespace", "name", "compatible_types"],
    "odm_study_events.csv": [
        "oid",
        "name",
        "effective_date",
        "retired_date",
        "description",
        "display_in_tree",
    ],
    "odm_forms.csv": [
        "oid",
        "name",
        "repeating",
        "sdtm_version",
        "translated_texts",
        "aliases",
    ],
    "odm_item_groups.csv": [
        "oid",
        "name",
        "repeating",
        "is_reference_data",
        "sas_dataset_name",
        "origin",
        "purpose",
        "comment",
        "sdtm_domains",
        "translated_texts",
        "aliases",
    ],
    "odm_items.csv": [
        "oid",
        "name",
        "prompt",
        "datatype",
        "length",
        "significant_digits",
        "sas_field_name",
        "sds_var_name",
        "origin",
        "comment",
        "unit_definitions",
        "external_question",
        "codelist_submission_value",
        "terms",
        "translated_texts",
        "aliases",
    ],
    "odm_forms_to_odm_study_events.csv": [
        "form_oid",
        "study_event_oid",
        "order_number",
        "mandatory",
        "locked",
        "collection_exception_condition_oid",
    ],
    "odm_item_groups_to_odm_forms.csv": [
        "item_group_oid",
        "form_oid",
        "order_number",
        "mandatory",
        "collection_exception_condition_oid",
    ],
    "odm_items_to_odm_item_groups.csv": [
        "item_oid",
        "item_group_oid",
        "order_number",
        "mandatory",
        "key_sequence",
        "method_oid",
        "imputation_method_oid",
        "role",
        "role_codelist_oid",
        "collection_exception_condition_oid",
    ],
    "odm_items_to_activity_instances.csv": [
        "item_oid",
        "activity_instance_name",
        "activity_item_class_name",
        "order",
        "primary",
        "preset_response_value",
        "value_condition",
        "value_dependent_map",
    ],
}


def form_oid(form):
    return f"F.ECS.{form.key}"


def group_oid(group):
    return f"G.ECS.{group.key}"


def item_oid(form, field):
    return f"I.ECS.{form.key}.{field.oid}"


def _texts(*pairs):
    """translated_texts cell: (type, text) pairs, English."""
    for _kind, value in pairs:
        assert "||" not in value and "::" not in value, value
    return "||".join(f"{kind}::en::{value}" for kind, value in pairs if value)


def yes(value):
    return "Yes" if value else "No"


def _visit_label(keys, visits):
    """'Screening, Cycle 1-9 Day 1, End of treatment' from visit keys."""
    keys = [v["key"] for v in visits if v["key"] in keys]
    cycles = [k for k in keys if k[0] == "C" and k[1:].isdigit()]
    labels, done = [], False
    names = {
        "SCR": "Screening",
        "EOT": "End of treatment",
        "SFU": "30-day safety follow-up",
        "SURV": "Survival follow-up",
    }
    for key in keys:
        if key in cycles:
            if done:
                continue
            done = True
            numbers = sorted(int(k[1:]) for k in cycles)
            runs, start = [], numbers[0]
            for previous, current in zip(numbers, numbers[1:] + [None]):
                if current != previous + 1:
                    runs.append(
                        str(start) if start == previous else f"{start}-{previous}"
                    )
                    start = current
            labels.append(f"Cycle {', '.join(runs)} Day 1")
        else:
            labels.append(names.get(key, key))
    return ", ".join(labels)


def schedule(form, study_activities, visits, activity_of):
    """Where the form is collected, from the activities its items feed."""
    activities = {a: v for a, _g, _s, _soa, v in study_activities}
    keys = set()
    for group in form.groups:
        for field in group.fields:
            for item_link in field.links:
                keys.update(activities.get(activity_of[item_link.instance], []))
    return _visit_label(keys, visits) if keys else None


def build_files(study_activities, visits, baseline_activities):
    """Rows of the run_import_crfs CSVs, keyed by file name.
    baseline_activities: baseline instance name -> its activity, for the
    baseline instances the forms link to (labs, vital signs, demography)."""
    activity_of = {
        **baseline_activities,
        **{i.name: i.activity for i in instances.INSTANCES},
    }
    rows = {name: [] for name in COLUMNS}
    rows["odm_study_events.csv"].append(
        {
            "oid": COLLECTION_OID,
            "name": COLLECTION_NAME,
            "effective_date": COLLECTION_DATE,
            "retired_date": "",
            "description": "CRF of protocol eCS-DS-001, from the eCS demo EDC build trimmed to the protocol.",
            "display_in_tree": "True",
        }
    )
    oids = set()

    def unique(oid):
        assert oid not in oids, f"duplicate OID {oid}"
        oids.add(oid)
        return oid

    for form_order, form in enumerate(FORMS, start=1):
        rave_form = form.rave or form.key
        when = schedule(form, study_activities, visits, activity_of)
        design = " ".join(
            part
            for part in (
                (
                    f"From Rave form {rave_form} of the eCS demo EDC build."
                    if form.key != "QS"
                    else ADDED
                ),
                f"Collected at: {when}." if when else None,
                form.note,
            )
            if part
        )
        rows["odm_forms.csv"].append(
            {
                "oid": unique(form_oid(form)),
                "name": form.name,
                "repeating": "No",
                "sdtm_version": "",
                "translated_texts": _texts(
                    ("Description", form.name), ("osb:DesignNotes", design)
                ),
                "aliases": f"{RAVE}::{rave_form}",
            }
        )
        rows["odm_forms_to_odm_study_events.csv"].append(
            {
                "form_oid": form_oid(form),
                "study_event_oid": COLLECTION_OID,
                "order_number": form_order,
                "mandatory": "Yes",
                "locked": "No",
                "collection_exception_condition_oid": "",
            }
        )
        for group_order, group in enumerate(form.groups, start=1):
            rows["odm_item_groups.csv"].append(
                {
                    "oid": unique(group_oid(group)),
                    "name": group.name,
                    "repeating": yes(group.repeating),
                    "is_reference_data": "No",
                    "sas_dataset_name": group.key[:8],
                    "origin": "Collected Value",
                    "purpose": "Tabulation",
                    "comment": "",
                    "sdtm_domains": "||".join(group.domains),
                    "translated_texts": _texts(("Description", group.name)),
                    "aliases": "",
                }
            )
            rows["odm_item_groups_to_odm_forms.csv"].append(
                {
                    "item_group_oid": group_oid(group),
                    "form_oid": form_oid(form),
                    "order_number": group_order,
                    "mandatory": "Yes",
                    "collection_exception_condition_oid": "",
                }
            )
            for item_order, field in enumerate(group.fields, start=1):
                assert len(field.oid) <= 8, f"SAS name too long: {field.oid}"
                if field.codelist in CODELISTS:
                    known = set(term_values(field.codelist))
                    assert (
                        set(field.terms) <= known
                    ), f"{field.oid}: {set(field.terms) - known}"
                assert not any("_" in t for t in field.terms), field.oid
                oid = unique(item_oid(form, field))
                rave_field = RENAMED.get((form.key, field.oid), field.oid)
                if field.added:
                    design = ADDED
                elif rave_field:
                    design = f"From Rave field {rave_form}.{rave_field} of the eCS demo EDC build."
                else:
                    design = f"Restructured from Rave form {rave_form} of the eCS demo EDC build."
                rows["odm_items.csv"].append(
                    {
                        "oid": oid,
                        "name": f"{form.name}: {field.prompt}",
                        "prompt": field.prompt,
                        "datatype": field.datatype,
                        "length": field.length or "",
                        "significant_digits": field.digits or "",
                        "sas_field_name": field.oid,
                        "sds_var_name": field.sdtm or "",
                        "origin": "Collected Value",
                        "comment": "",
                        "unit_definitions": "||".join(field.units),
                        "external_question": "",
                        "codelist_submission_value": field.codelist or "",
                        "terms": "||".join(field.terms),
                        "translated_texts": _texts(
                            ("Description", field.prompt),
                            ("Question", field.prompt),
                            ("osb:CompletionInstructions", field.note or ""),
                            ("osb:DesignNotes", design),
                        ),
                        "aliases": (
                            f"{RAVE}::{rave_form}.{rave_field}"
                            if rave_field and not field.added
                            else ""
                        ),
                    }
                )
                rows["odm_items_to_odm_item_groups.csv"].append(
                    {
                        "item_oid": oid,
                        "item_group_oid": group_oid(group),
                        "order_number": item_order,
                        "mandatory": yes(field.mandatory),
                        "key_sequence": "",
                        "method_oid": "",
                        "imputation_method_oid": "",
                        "role": "",
                        "role_codelist_oid": "",
                        "collection_exception_condition_oid": "",
                    }
                )
                for link_order, item_link in enumerate(field.links, start=1):
                    assert (
                        item_link.instance in activity_of
                    ), f"{oid}: unknown instance {item_link.instance}"
                    rows["odm_items_to_activity_instances.csv"].append(
                        {
                            "item_oid": oid,
                            "activity_instance_name": item_link.instance,
                            "activity_item_class_name": item_link.item_class,
                            "order": link_order,
                            "primary": yes(item_link.primary),
                            "preset_response_value": "",
                            "value_condition": item_link.condition,
                            "value_dependent_map": "",
                        }
                    )
    return {name: (COLUMNS[name], content) for name, content in rows.items()}


def write_files(directory, files):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (columns, rows) in files.items():
        with open(Path(directory) / name, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def env_paths(prefix):
    """MDR_MIGRATION_ODM_* settings for run_import_crfs, for import.env."""
    names = {
        "VENDOR_NAMESPACES": "odm_vendor_namespaces.csv",
        "VENDOR_ATTRIBUTES": "odm_vendor_attributes.csv",
        "VENDOR_ELEMENTS": "odm_vendor_elements.csv",
        "STUDY_EVENTS": "odm_study_events.csv",
        "FORMS": "odm_forms.csv",
        "ITEM_GROUPS": "odm_item_groups.csv",
        "ITEMS": "odm_items.csv",
        "FORMS_TO_ODM_STUDY_EVENTS": "odm_forms_to_odm_study_events.csv",
        "ITEM_GROUPS_TO_ODM_FORMS": "odm_item_groups_to_odm_forms.csv",
        "ITEMS_TO_ODM_ITEM_GROUPS": "odm_items_to_odm_item_groups.csv",
        "ITEMS_TO_ACTIVITY_INSTANCES": "odm_items_to_activity_instances.csv",
    }
    return {
        f"MDR_MIGRATION_ODM_{key}": f"{prefix}/{file}" for key, file in names.items()
    }
