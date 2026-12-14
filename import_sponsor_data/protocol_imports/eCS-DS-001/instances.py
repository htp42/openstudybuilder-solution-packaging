"""Activity instances for protocol eCS-DS-001.

The study's activities need instances: a CRF item links to a study through the
activity instance it collects, and the SDTM specification, the BC mapping and
the USDM export all start from instances. The 23 activities this dataset adds
have none, and neither do seven baseline activities the study reuses (consent,
eligibility, randomisation, last date on trial product, medical history,
adverse event, date of birth): the baseline CSV gives them domain classes (DISPOSITION, ADVERSE
EVENT, MEDICAL HISTORY) that are not activity instance classes, so the
activities importer skips them. They are defined here under the SDTM
observation class they belong to (Events).

Each instance follows a CDISC SDTM dataset specialization where one exists
(named in its definition), and uses the CDISC test code, so that
`map_cdisc_bcs` maps it to its BC by code. Fields were checked against the
eClinical demo EDC build (eCS-DS-001 Rave views): every collected field of the
matching form has an activity item, so CRF items can be linked to them.

build_dataset.py writes two CSVs in the format of
datafiles/sponsor_library/activity/, loaded by
`importers.run_import_activities --limit ActivityInstances` (instances) and
`importers.run_update_activity_instance_activity_items` (their items). Terms are
`CODELIST_SUBMVAL:TERM_SUBMVAL[|TERM_SUBMVAL]`, units are unit definition
names, a `codelist` item links the whole codelist (the response list a CRF item
offers). The sponsor terms in TERMS_TO_CREATE are created by
`fixups.py prepare`; preflight.py checks every other name on the target.
"""

import csv
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
BASELINE_INSTANCES = (
    HERE.parents[1]
    / "datafiles"
    / "sponsor_library"
    / "activity"
    / "activity_instance.csv"
)

INSTANCE_COLUMNS = [
    "TOPIC_CD",
    "adam_param_code",
    "activity",
    "activity_instance",
    "legacy_description",
    "sub_domain_class",
    "molecular_weight",
    "Assm. group",
    "Assm. subgroup",
    "definition",
    "nci_concept_id",
    "is_required_for_activity",
    "is_default_selected_for_activity",
    "is_data_sharing",
    "is_legacy_usage",
]
ITEM_COLUMNS = [
    "ACTIVITY_INSTANCE_NAME",
    "ACTIVITY_ITEM_CLASS_NAME",
    "ACTIVITY_ITEM_TYPE",
    "ACTIVITY_ITEM_VALUE",
    "IS_ADAM_PARAM_SPECIFIC",
]

# Instance class names as the activities importer derives them from
# sub_domain_class (title case, spaces removed).
CLASS_LABELS = {
    "Events": "EVENTS",
    "Interventions": "INTERVENTIONS",
    "NumericFindings": "NUMERIC FINDINGS",
    "CategoricFindings": "CATEGORIC FINDINGS",
    "TextualFindings": "TEXTUAL FINDINGS",
}

# Sponsor terms the instances use that the baseline library lacks:
# sponsor preferred name -> {codelist submission value: term submission value}.
# fixups.py prepare creates each as one term in all its codelists.
TERMS_TO_CREATE = {
    "Lumavant": {"ECTRT": "LUMAVANT", "EXTRT": "LUMAVANT"},
    "Lumavant Concentration": {
        "PCTESTCD": "LUMAVANT",
        "PCTEST": "Lumavant Concentration",
    },
    "Primary Diagnosis": {"MHCAT": "PRIMARY DIAGNOSIS"},
    "Prior Anticancer Therapy": {"CMCAT": "PRIOR ANTICANCER THERAPY"},
    "Subsequent Anticancer Therapy": {"CMCAT": "SUBSEQUENT ANTICANCER THERAPY"},
}

PROPER_NOUNS = {"Lumavant"}


def sentence_case(name):
    return " ".join(
        word if word in PROPER_NOUNS else word.lower() for word in name.split(" ")
    )


class Item(NamedTuple):
    item_class: str
    type: str = ""
    value: str = ""


def domain(code):
    return Item("domain", "terms", f"DOMAIN:{code}")


def terms(item_class, codelist, *values):
    return Item(item_class, "terms", f"{codelist}:{'|'.join(values)}")


def codelist(item_class, submission_value):
    return Item(item_class, "codelist", submission_value)


def units(*names, item_class="standard_unit"):
    return Item(item_class, "units", "|".join(names))


def free(*item_classes):
    """Items collected on the CRF with no controlled value."""
    return [Item(item_class) for item_class in item_classes]


def test(codelist_cd, code, codelist_name, name):
    return [
        terms("test_code", codelist_cd, code),
        terms("test_name", codelist_name, name),
    ]


def numeric(dimension, *unit_names):
    return [
        Item("numeric_finding_original_result"),
        units(*unit_names),
        terms("unit_dimension", "UNITDIM", dimension),
    ]


class Instance(NamedTuple):
    name: str
    activity: str
    instance_class: str
    topic_code: str
    items: list
    definition: str | None = None
    nci_concept_id: str | None = None
    adam_param_code: str | None = None
    # Baseline instances re-defined here keep their baseline groupings.
    baseline: bool = False


def dss(identifier, text=None):
    """Definition naming the CDISC dataset specialization followed."""
    note = f"CDISC SDTM dataset specialization: {identifier}."
    return f"{text} {note}" if text else note


RECIST = "RECIST 1.1"
IMAGING_METHODS = terms(
    "method", "METHOD", "CT SCAN", "MRI", "PET/CT SCAN", "X-RAY", "PHOTOGRAPHY"
)
ASSESSMENT = [Item("collection_datetime"), codelist("evaluator", "EVAL")]


INSTANCES = [
    # -- Protocol milestones and disposition (baseline activities) ----------
    Instance(
        "Informed Consent Obtained Date",
        "Informed Consent Obtained",
        "Events",
        "INFORMED_CONSENT_DATE",
        [
            domain("DS"),
            terms("event_category", "DSCAT", "PROTOCOL MILESTONE"),
            terms("decod", "PROTMLST", "INFORMED CONSENT OBTAINED"),
            *free("term", "observation_start_datetime"),
        ],
        dss("CONSENT", "Date the participant signed the informed consent."),
        "C16735",
        baseline=True,
    ),
    Instance(
        "Subject Eligible to Continue the Trial",
        "Eligibility Criteria Met",
        "Events",
        "ELIGIBILITY CRITERIA MET",
        [
            domain("DS"),
            terms("event_category", "DSCAT", "PROTOCOL MILESTONE"),
            terms("decod", "PROTMLST", "ELIGIBILITY CRITERIA MET"),
            codelist("event_occurred", "NY"),
            *free("term", "observation_start_datetime"),
        ],
        dss(
            "ELIGMET",
            "Participant met all eligibility criteria, or a sponsor waiver was granted.",
        ),
        "C132447",
        baseline=True,
    ),
    Instance(
        "Randomisation Date",
        "Randomized",
        "Events",
        "RANDOMISATION_DATE",
        [
            domain("DS"),
            terms("event_category", "DSCAT", "PROTOCOL MILESTONE"),
            terms("decod", "PROTMLST", "RANDOMIZED"),
            *free("term", "observation_start_datetime"),
        ],
        dss("RAND", "Randomisation in IRT, stratified by disease stage."),
        "C114209",
        baseline=True,
    ),
    Instance(
        "Last Date on Trial Product",
        "Last Date on Trial Product",
        "Events",
        "LAST_TRIAL_PROD_DATE",
        [
            domain("DS"),
            terms("event_category", "DSCAT", "DISPOSITION EVENT"),
            codelist("decod", "NCOMPLT"),
            *free("term", "observation_start_datetime"),
        ],
        dss(
            "DSSTUDYTREATMENT",
            "End of treatment: date of the last dose and primary reason for discontinuation.",
        ),
        "C224899",
        baseline=True,
    ),
    # -- Subject information -----------------------------------------------
    Instance(
        "Date of Birth",
        "Date of Birth",
        "TextualFindings",
        "DATE_OF_BIRTH",
        [
            domain("DM"),
            terms("finding_category", "FINDCAT", "DEMOGRAPHY"),
            Item("textual_finding_original_result"),
        ],
        dss("BRTHDTC", "Date of birth, collected as given."),
        baseline=True,
    ),
    Instance(
        "Medical History/Concomitant Illness",
        "Medical History/Concomitant Illness",
        "Events",
        "MEDICAL_HISTORY",
        [
            domain("MH"),
            codelist("continuing", "NY"),
            *free(
                "term",
                "toxicity_grade",
                "observation_start_datetime",
                "observation_end_datetime",
            ),
        ],
        dss("MEDHISTFREE"),
        "C200145",
        baseline=True,
    ),
    Instance(
        "Primary Diagnosis of NSCLC",
        "Disease History",
        "Events",
        "NSCLC_PRIMARY_DIAGNOSIS",
        [
            domain("MH"),
            terms("event_category", "MHCAT", "PRIMARY DIAGNOSIS"),
            *free("term", "observation_start_datetime"),
        ],
        dss(
            "MEDHISTPRESP",
            "Histologically or cytologically confirmed NSCLC: date of initial diagnosis.",
        ),
        "C200145",
    ),
    Instance(
        "AJCC Anatomic Stage",
        "Disease History",
        "CategoricFindings",
        "AJCC_ANATOMIC_STAGE",
        [
            domain("RS"),
            terms("finding_category", "ONCRSCAT", "AJCC V7"),
            *test("AJCC1TC", "AJCC104", "AJCC1TN", "AJCC1-Anatomic Stage"),
            Item("categoric_finding_original_result"),
            *ASSESSMENT,
        ],
        dss(
            "AJCCV7_AJCC104",
            "Disease stage at study entry, the stratification factor: Stage IIIB vs "
            "Stage IV (AJCC v7, the edition CDISC CT covers, has no Stage IIIC).",
        ),
        "C141699",
    ),
    Instance(
        "Prior Systemic Anticancer Therapy",
        "Prior Systemic Anticancer Therapy",
        "Interventions",
        "PRIOR_SYSTEMIC_ANTICANCER_THERAPY",
        [
            domain("CM"),
            terms("intervention_category", "CMCAT", "PRIOR ANTICANCER THERAPY"),
            codelist("dose_unit", "UNIT"),
            codelist("frequency", "FREQ"),
            *free(
                "treatment",
                "dose",
                "primary_indication",
                "observation_start_datetime",
                "observation_end_datetime",
                "treatment_discontinuation_reason",
            ),
        ],
        dss(
            "CMFREE",
            "Regimen, dates, dose and best response of each prior line of therapy.",
        ),
        "C53630",
    ),
    Instance(
        "Prior Radiotherapy",
        "Prior Radiotherapy",
        "Interventions",
        "PRIOR_RADIOTHERAPY",
        [
            domain("PR"),
            codelist("location", "LOC"),
            codelist("dose_unit", "UNIT"),
            *free(
                "treatment",
                "intervention_occurred",
                "dose",
                "observation_start_datetime",
                "observation_end_datetime",
            ),
        ],
        dss(
            "PRFREE",
            "Site, setting, total cumulative dose and dates of prior radiotherapy.",
        ),
        "C25218",
    ),
    Instance(
        "Tobacco History",
        "Smoking History",
        "Interventions",
        "TOBACCO_HISTORY",
        [
            domain("SU"),
            terms(
                "intervention_category", "SUCAT", "TOBACCO AND NICOTINE PRODUCTS USE"
            ),
            codelist("intervention_occurred", "NY"),
            codelist("frequency", "FREQ"),
            *free(
                "treatment",
                "dose",
                "observation_start_datetime",
                "observation_end_datetime",
            ),
        ],
        dss(
            "TOBACCOHX",
            "Tobacco use status (never, former, current), type, start and quit dates, packs.",
        ),
        "C181760",
    ),
    # -- Efficacy: tumour assessment (RECIST 1.1) ------------------------
    Instance(
        "Tumour Imaging",
        "Tumour Imaging",
        "Interventions",
        "TUMOUR_IMAGING",
        [
            domain("PR"),
            codelist("intervention_occurred", "NY"),
            *free("treatment", "observation_start_datetime", "reason_not_done"),
        ],
        "Imaging procedure for the tumour assessment: performed or reason not done, "
        "scan date. The modality is recorded on each lesion. "
        "Images are also submitted for blinded independent central review.",
    ),
    Instance(
        "Target Lesion Identification (RECIST 1.1)",
        "Target Lesions",
        "CategoricFindings",
        "RECIST_TL_IDENT",
        [
            domain("TU"),
            *test("TUTESTCD", "TUMIDENT", "TUTEST", "Tumor Identification"),
            terms("categoric_finding_original_result", "TUIDRS", "TARGET"),
            codelist("location", "LOC"),
            codelist("laterality", "LAT"),
            IMAGING_METHODS,
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "TUMIDENT_RECIST1_1",
            "Lesion number (link ID), anatomical location and modality.",
        ),
        "C94523",
    ),
    Instance(
        "Target Lesion Longest Diameter (RECIST 1.1)",
        "Target Lesions",
        "NumericFindings",
        "RECIST_TL_LDIAM",
        [
            domain("TR"),
            *test("TRTESTCD", "LDIAM", "TRTEST", "Longest Diameter"),
            *numeric("LENGTH", "mm"),
            IMAGING_METHODS,
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss("LDIAM_RECIST1_1", "Longest diameter of a non-nodal target lesion."),
        "C96684",
    ),
    Instance(
        "Target Lesion Short Axis (RECIST 1.1)",
        "Target Lesions",
        "NumericFindings",
        "RECIST_TL_LPERP",
        [
            domain("TR"),
            *test("TRTESTCD", "LPERP", "TRTEST", "Longest Perpendicular"),
            *numeric("LENGTH", "mm"),
            IMAGING_METHODS,
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss("LPERP_RECIST1_1", "Short axis of a nodal target lesion."),
        "C96685",
    ),
    Instance(
        "Target Lesion State (RECIST 1.1)",
        "Target Lesions",
        "CategoricFindings",
        "RECIST_TL_STATE",
        [
            domain("TR"),
            *test("TRTESTCD", "TUMSTATE", "TRTEST", "Tumor State"),
            codelist("categoric_finding_original_result", "TRPROPRS"),
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "NONNODAL_TUMSTATE_RECIST1_1",
            "Lesion status when not measured (too small to measure, merged, split, not evaluable).",
        ),
        "C96643",
    ),
    Instance(
        "Non-target Lesion Identification (RECIST 1.1)",
        "Non-target Lesions",
        "CategoricFindings",
        "RECIST_NTL_IDENT",
        [
            domain("TU"),
            *test("TUTESTCD", "TUMIDENT", "TUTEST", "Tumor Identification"),
            terms("categoric_finding_original_result", "TUIDRS", "NON-TARGET"),
            codelist("location", "LOC"),
            codelist("laterality", "LAT"),
            IMAGING_METHODS,
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "TUMIDENT_RECIST1_1",
            "Lesion number (link ID), anatomical location and modality.",
        ),
        "C94523",
    ),
    Instance(
        "Non-target Lesion State (RECIST 1.1)",
        "Non-target Lesions",
        "CategoricFindings",
        "RECIST_NTL_STATE",
        [
            domain("TR"),
            *test("TRTESTCD", "TUMSTATE", "TRTEST", "Tumor State"),
            terms(
                "categoric_finding_original_result",
                "TRPROPRS",
                "PRESENT",
                "ABSENT",
                "UNEQUIVOCAL",
                "NE",
            ),
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "NONNODAL_TUMSTATE_RECIST1_1",
            "Status of a non-target lesion at each assessment.",
        ),
        "C96643",
    ),
    Instance(
        "New Lesion Identification (RECIST 1.1)",
        "New Lesions",
        "CategoricFindings",
        "RECIST_NL_IDENT",
        [
            domain("TU"),
            *test("TUTESTCD", "TUMIDENT", "TUTEST", "Tumor Identification"),
            terms("categoric_finding_original_result", "TUIDRS", "NEW"),
            codelist("location", "LOC"),
            codelist("laterality", "LAT"),
            IMAGING_METHODS,
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "TUMIDENT_RECIST1_1",
            "New lesion number (link ID), anatomical location and modality.",
        ),
        "C94523",
    ),
    Instance(
        "New Lesion State (RECIST 1.1)",
        "New Lesions",
        "CategoricFindings",
        "RECIST_NL_STATE",
        [
            domain("TR"),
            *test("TRTESTCD", "TUMSTATE", "TRTEST", "Tumor State"),
            terms(
                "categoric_finding_original_result",
                "TRPROPRS",
                "PRESENT",
                "EQUIVOCAL",
                "UNEQUIVOCAL",
            ),
            Item("link_id"),
            *ASSESSMENT,
        ],
        dss(
            "NEW_TUMSTATE_RECIST1_1",
            "Status of a new lesion (equivocal or unequivocal).",
        ),
        "C96643",
    ),
    *[
        Instance(
            f"{name} (RECIST 1.1)",
            "Overall Tumour Response",
            "CategoricFindings",
            f"RECIST_{code}",
            [
                domain("RS"),
                *test("ONCRTSCD", code, "ONCRTS", name),
                codelist(
                    "categoric_finding_original_result",
                    "NY" if code == "NEWLPROG" else "ONCRSR",
                ),
                *ASSESSMENT,
            ],
            dss(code, definition),
            nci,
        )
        for code, name, nci, definition in [
            (
                "TRGRESP",
                "Target Response",
                "C94534",
                "Investigator evaluation of target lesions.",
            ),
            (
                "NTRGRESP",
                "Non-target Response",
                "C94535",
                "Investigator evaluation of non-target lesions.",
            ),
            (
                "NEWLPROG",
                "New Lesion Progression",
                "C103420",
                "New lesions since baseline.",
            ),
            ("OVRLRESP", "Overall Response", "C96613", "Overall timepoint response."),
        ]
    ],
    Instance(
        "ECOG Performance Status",
        "ECOG Performance Status",
        "CategoricFindings",
        "ECOG_PS",
        [
            domain("RS"),
            *test("ECOG1TC", "ECOG101", "ECOG1TN", "ECOG1-Performance Status"),
            codelist("categoric_finding_original_result", "ECOG101OR"),
            codelist("completion_status", "ND"),
            *ASSESSMENT,
        ],
        dss("ECOG101", "ECOG performance status grade 0 to 5."),
        "C102408",
    ),
    Instance(
        "Quality of Life Questionnaire Completion",
        "Quality of Life Questionnaire",
        "CategoricFindings",
        "QOL_QUESTIONNAIRE",
        [
            domain("QS"),
            codelist("completion_status", "ND"),
            *free("reason_not_done", "collection_datetime"),
        ],
        "Questionnaire administered or not done. The instrument is not chosen yet; "
        "its item-level instances come from the instrument's QRS supplement once it "
        "is (licensed instruments: items are not reproduced here).",
    ),
    Instance(
        "Survival Status",
        "Survival Status",
        "CategoricFindings",
        "SURVIVAL_STATUS",
        [
            domain("SS"),
            *test("SSTESTCD", "SURVSTAT", "SSTEST", "Survival Status"),
            codelist("categoric_finding_original_result", "SSTATRS"),
            *ASSESSMENT,
        ],
        "Status at each survival follow-up contact: alive, dead or unknown.",
        "C25717",
    ),
    Instance(
        "Information Source for Survival Status",
        "Survival Status",
        "CategoricFindings",
        "SURVIVAL_STATUS_SOURCE",
        [
            domain("SS"),
            *test(
                "SSTESTCD",
                "INFOSCSS",
                "SSTEST",
                "Information Source for Survival Status",
            ),
            Item("categoric_finding_original_result"),
            Item("collection_datetime"),
        ],
        "Who provided the participant's status (participant, relative, physician, record).",
        "C204696",
    ),
    Instance(
        "Primary Cause of Death",
        "Survival Status",
        "CategoricFindings",
        "PRIMARY_CAUSE_OF_DEATH",
        [
            domain("DD"),
            *test("DTHDXCD", "PRCDTH", "DTHDX", "Primary Cause of Death"),
            Item("categoric_finding_original_result"),
            Item("collection_datetime"),
        ],
        dss("PRCDTH", "Date and primary cause of death, where applicable."),
        "C99531",
    ),
    # -- Safety -------------------------------------------------------------
    Instance(
        "Adverse Event",
        "Adverse Event",
        "Events",
        "ADVERSE EVENT",
        [
            domain("AE"),
            codelist("serious", "NY"),
            codelist("outcome", "OUT"),
            codelist("action_taken", "ACN"),
            codelist("continuing", "NY"),
            *free(
                "term",
                "observation_start_datetime",
                "observation_end_datetime",
                "toxicity_grade",
                "causality",
                "death",
                "hospitalisation",
                "life_threatening",
                "disability",
                "congenital",
                "medically_imp_serious_event",
            ),
        ],
        dss(
            "AE",
            "Treatment-emergent adverse events, CTCAE grade, seriousness criteria, causality, action and outcome.",
        ),
        "C41331",
        adam_param_code="AE",
        baseline=True,
    ),
    Instance(
        "Physical Examination Significant Findings",
        "Physical Examination",
        "CategoricFindings",
        "PE_SIGNIFICANT_FINDINGS",
        [
            domain("PE"),
            terms("finding_category", "FINDCAT", "PHYSICAL EXAMINATION"),
            terms("method", "METHOD", "PHYSICAL EXAMINATION"),
            codelist("categoric_finding_original_result", "NY"),
            codelist("completion_status", "ND"),
            Item("collection_datetime"),
        ],
        "Examination performed and whether there were any clinically significant "
        "findings (significant findings are reported as medical history or adverse events).",
    ),
    *[
        Instance(
            f"ECG {name}",
            "12-Lead ECG",
            "NumericFindings",
            f"ECG_{code}",
            [
                domain("EG"),
                *test("EGTESTCD", code, "EGTEST", test_name),
                *numeric(dimension, unit),
                terms("method", "EGMETHOD", "12 LEAD STANDARD"),
                codelist("completion_status", "ND"),
                Item("collection_datetime"),
            ],
            dss(code),
            nci,
        )
        for code, name, test_name, nci, dimension, unit in [
            (
                "EGHRMN",
                "Mean Heart Rate",
                "ECG Mean Heart Rate",
                "C119259",
                "BEAT RATE",
                "beats/min",
            ),
            (
                "PRAG",
                "PR Interval",
                "PR Interval, Aggregate",
                "C117773",
                "TIME",
                "msec",
            ),
            (
                "QRSAG",
                "QRS Duration",
                "QRS Duration, Aggregate",
                "C117779",
                "TIME",
                "msec",
            ),
            (
                "QTAG",
                "QT Interval",
                "QT Interval, Aggregate",
                "C117783",
                "TIME",
                "msec",
            ),
            (
                "QTCFAG",
                "QTcF Interval",
                "QTcF Interval, Aggregate",
                "C117786",
                "TIME",
                "msec",
            ),
            (
                "QTCBAG",
                "QTcB Interval",
                "QTcB Interval, Aggregate",
                "C117784",
                "TIME",
                "msec",
            ),
        ]
    ],
    Instance(
        "ECG Interpretation",
        "12-Lead ECG",
        "CategoricFindings",
        "ECG_INTP",
        [
            domain("EG"),
            *test("EGTESTCD", "INTP", "EGTEST", "Interpretation"),
            terms(
                "categoric_finding_original_result",
                "NORMABNM",
                "NORMAL",
                "ABNORMAL",
            ),
            terms("method", "EGMETHOD", "12 LEAD STANDARD"),
            *free(
                "finding_original_result_text",
                "clinically_significant",
                "collection_datetime",
            ),
        ],
        dss(
            "EGINTP",
            "Overall interpretation; if abnormal, specify and whether clinically significant.",
        ),
        "C41255",
    ),
    Instance(
        "Left Ventricular Ejection Fraction",
        "ECHO/MUGA",
        "NumericFindings",
        "LVEF",
        [
            domain("CV"),
            *test("CVTESTCD", "LVEF", "CVTEST", "Left Ventricular Ejection Fraction"),
            *numeric("PERCENTAGE", "%"),
            terms("method", "METHOD", "ECHOCARDIOGRAPHY", "MUGA"),
            codelist("completion_status", "ND"),
            Item("collection_datetime"),
        ],
        "Left ventricular ejection fraction by echocardiogram or MUGA scan.",
        "C99524",
    ),
    Instance(
        "Choriogonadotropin Beta, Urine",
        "Pregnancy Test",
        "CategoricFindings",
        "HCG_URINE",
        [
            domain("LB"),
            *test("LBTESTCD", "HCG", "LBTEST", "Choriogonadotropin Beta"),
            terms("finding_category", "FINDCAT", "PREGNANCY TEST"),
            terms("specimen", "SPECTYPE", "URINE"),
            Item("categoric_finding_original_result"),
            codelist("completion_status", "ND"),
            Item("collection_datetime"),
        ],
        dss(
            "HCGURIN",
            "Urine pregnancy test for participants of childbearing potential.",
        ),
        "C64851",
    ),
    # -- Pharmacokinetics and pharmacodynamics ---------------------------
    Instance(
        "Lumavant Concentration, Serum",
        "Lumavant PK Blood Sample",
        "NumericFindings",
        "LUMAVANT_PK_SERUM",
        [
            domain("PC"),
            *test("PCTESTCD", "LUMAVANT", "PCTEST", "Lumavant Concentration"),
            terms("specimen", "SPECTYPE", "SERUM"),
            *numeric("CONCENTRATION", "ug/mL"),
            codelist("completion_status", "ND"),
            *free("collection_datetime", "time_point", "reason_not_done"),
        ],
        "Serum Lumavant concentration at protocol-defined pre-dose and post-dose "
        "timepoints. The CRF records the sample and the preceding dose; the "
        "concentration comes from the bioanalytical laboratory.",
    ),
    Instance(
        "PD Blood Sample Collection",
        "PD Blood Sample",
        "CategoricFindings",
        "PD_BLOOD_SAMPLE",
        [
            domain("LB"),
            terms("finding_category", "FINDCAT", "BIOMARKER"),
            terms("specimen", "SPECTYPE", "BLOOD"),
            codelist("completion_status", "ND"),
            *free("collection_datetime", "time_point", "reason_not_done"),
        ],
        "Blood sample for pharmacodynamic markers. The markers are defined in the "
        "laboratory manual; add one instance per marker when they are.",
    ),
    # -- Trial material ---------------------------------------------------
    Instance(
        "Lumavant Administration",
        "Lumavant Administration",
        "Interventions",
        "LUMAVANT_ADMINISTRATION",
        [
            domain("EC"),
            terms("treatment", "ECTRT", "LUMAVANT"),
            terms("intervention_category", "ECCAT", "ADMINISTRATION OF TRIAL PRODUCT"),
            terms("route", "ROUTE", "INTRAVENOUS"),
            terms("dose_form", "FRM", "SOLUTION"),
            codelist("dose_unit", "UNIT"),
            codelist("intervention_occurred", "NY"),
            *free(
                "dose",
                "dose_regimen",
                "observation_start_datetime",
                "observation_end_datetime",
                "reason_for_dose_ajdustment",
            ),
        ],
        dss(
            "EXPOSCOLL",
            "Intravenous infusion of Lumavant regimen A or B: prescribed and actual "
            "dose, start and end, interruption and reason for dose change.",
        ),
        "C177924",
    ),
    Instance(
        "Study Drug Dispensed Amount",
        "Study Drug Dispensation",
        "NumericFindings",
        "LUMAVANT_DISPENSED",
        [
            domain("DA"),
            *test("DATESTCD", "DISPAMT", "DATEST", "Dispensed Amount"),
            *free(
                "numeric_finding_original_result", "reference_id", "collection_datetime"
            ),
        ],
        dss(
            "DISPAMT",
            "Kit dispensation and redispensation (kit number as reference ID).",
        ),
    ),
    Instance(
        "Concomitant Medication",
        "Concomitant Medication",
        "Interventions",
        "CONCOMITANT_MEDICATION",
        [
            domain("CM"),
            codelist("dose_unit", "UNIT"),
            codelist("route", "ROUTE"),
            codelist("frequency", "FREQ"),
            codelist("continuing", "NY"),
            *free(
                "treatment",
                "dose",
                "primary_indication",
                "observation_start_datetime",
                "observation_end_datetime",
            ),
        ],
        dss("CMFREE"),
        "C53630",
    ),
    Instance(
        "Concomitant Procedure",
        "Concomitant Procedure",
        "Interventions",
        "CONCOMITANT_PROCEDURE",
        [
            domain("PR"),
            codelist("continuing", "NY"),
            *free(
                "treatment",
                "primary_indication",
                "observation_start_datetime",
                "observation_end_datetime",
            ),
        ],
        dss("PRFREE"),
        "C25218",
    ),
    Instance(
        "Subsequent Anticancer Therapy",
        "Subsequent Anticancer Therapy",
        "Interventions",
        "SUBSEQUENT_ANTICANCER_THERAPY",
        [
            domain("CM"),
            terms("intervention_category", "CMCAT", "SUBSEQUENT ANTICANCER THERAPY"),
            *free(
                "treatment", "observation_start_datetime", "observation_end_datetime"
            ),
        ],
        dss("CMFREE", "Anticancer therapy started after the end of treatment."),
        "C53630",
    ),
]


def study_groupings(study_activities):
    """activity -> [(group, subgroup)] the study uses."""
    groupings = {}
    for activity, group, subgroup, _soa_group, _visits in study_activities:
        pair = (group, subgroup)
        if pair not in groupings.setdefault(activity, []):
            groupings[activity].append(pair)
    return groupings


def baseline_groupings():
    """(instance name, activity) -> [(group, subgroup)] in the baseline CSV."""
    groupings = {}
    with open(BASELINE_INSTANCES, encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["activity_instance"].strip(), row["activity"].strip())
            pair = (row["Assm. group"].strip(), row["Assm. subgroup"].strip())
            if pair not in groupings.setdefault(key, []):
                groupings[key].append(pair)
    return groupings


def baseline_instance_activities():
    """Baseline instance name -> its activity."""
    with open(BASELINE_INSTANCES, encoding="utf-8") as handle:
        return {
            row["activity_instance"].strip(): row["activity"].strip()
            for row in csv.DictReader(handle)
        }


def by_activity():
    """activity -> [instance names], in definition order."""
    result = {}
    for instance in INSTANCES:
        result.setdefault(instance.activity, []).append(instance.name)
    return result


def build_files(study_activities):
    """Rows of activity_instance.csv and activity_instance_activity_items.csv."""
    used = study_groupings(study_activities)
    baseline = baseline_groupings()
    names = [i.name for i in INSTANCES]
    topics = [i.topic_code for i in INSTANCES]
    for label, values in (("name", names), ("topic code", topics)):
        duplicates = {v for v in values if values.count(v) > 1}
        assert not duplicates, f"duplicate instance {label}: {duplicates}"

    instance_rows, item_rows = [], []
    for instance in INSTANCES:
        assert instance.activity in used, f"{instance.name}: activity not in the study"
        pairs = list(used[instance.activity])
        if instance.baseline:
            for pair in baseline.get((instance.name, instance.activity), []):
                if pair not in pairs:
                    pairs.append(pair)
        for group, subgroup in pairs:
            instance_rows.append(
                {
                    "TOPIC_CD": instance.topic_code,
                    "adam_param_code": instance.adam_param_code or "",
                    "activity": instance.activity,
                    "activity_instance": instance.name,
                    "legacy_description": "",
                    "sub_domain_class": CLASS_LABELS[instance.instance_class],
                    "molecular_weight": "",
                    "Assm. group": group,
                    "Assm. subgroup": subgroup,
                    "definition": instance.definition or "",
                    "nci_concept_id": instance.nci_concept_id or "",
                    "is_required_for_activity": "No",
                    "is_default_selected_for_activity": "Yes",
                    "is_data_sharing": "Yes",
                    "is_legacy_usage": "No",
                }
            )
        seen = set()
        for item in instance.items:
            assert (
                item.item_class not in seen
            ), f"{instance.name}: {item.item_class} twice"
            seen.add(item.item_class)
            item_rows.append(
                {
                    "ACTIVITY_INSTANCE_NAME": instance.name,
                    "ACTIVITY_ITEM_CLASS_NAME": item.item_class,
                    "ACTIVITY_ITEM_TYPE": item.type,
                    "ACTIVITY_ITEM_VALUE": item.value,
                    "IS_ADAM_PARAM_SPECIFIC": "",
                }
            )
    return {
        "activity_instance.csv": (INSTANCE_COLUMNS, instance_rows),
        "activity_instance_activity_items.csv": (ITEM_COLUMNS, item_rows),
    }


def write_files(directory, files):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (columns, rows) in files.items():
        with open(directory / name, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
