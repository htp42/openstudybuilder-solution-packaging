import csv

from src.scripts.import_scripts.cdisc_bc import dataset_specializations as dss
from src.scripts.import_scripts.cdisc_bc import load_cdisc_bcs as loader

PACKAGE_DIR = "src/container_booting/packages/cdisc_bcs"

with open(f"{PACKAGE_DIR}/dataset_specializations.csv", encoding="utf-8-sig") as _f:
    # The fixture rows below use the real COSMoS header, so they cannot drift from it.
    COLUMNS = next(csv.reader(_f))


def dss_row(group, variable, **values):
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        package_date="2026-05-26",
        bc_id="C25298",
        sdtmig_start_version="3-2",
        domain="VS",
        vlm_source="VS.VSTESTCD",
        vlm_group_id=group,
        short_name="Systolic Blood Pressure",
        sdtm_variable=variable,
        nsv_flag="N",
        mandatory_variable="N",
        mandatory_value="N",
    )
    row.update(values)
    return row


SYSBP = [
    dss_row(
        "SYSBP",
        "VSTESTCD",
        role="Topic",
        codelist="C66741",
        assigned_term="C25298",
        assigned_value="SYSBP",
        subject="VSTESTCD",
        predicate_term="IS_DECODED_BY",
        object="VSTEST",
        mandatory_variable="Y",
    ),
    dss_row(
        "SYSBP",
        "VSTEST",
        role="Qualifier",
        subject="VSTEST",
        predicate_term="DECODES",
        object="VSTESTCD",
    ),
    dss_row(
        "SYSBP",
        "VSORRES",
        dec_id="C70856",
        data_type="integer",
        length="3.0",
        significant_digits="",
        vlm_target="Y",
        subject="VSORRES",
        predicate_term="IS_RESULT_OF",
        object="VSTESTCD",
    ),
    dss_row(
        "SYSBP",
        "VSPOS",
        dec_id="C62164",
        codelist="C71148",
        value_list="SITTING; STANDING;SUPINE",
        comparator="IN",
        subject="VSPOS",
        predicate_term="IS_SUBJECT_STATE_FOR",
        object="VSSPDEVID",
    ),
]


def test_variable_class_strips_the_domain_prefix_first():
    assert dss.variable_class_candidates("LBORRES", "LB") == ["--ORRES", "LBORRES"]
    # Not prefixed by its domain: the variable is its own class.
    assert dss.variable_class_candidates("AGE", "DM") == ["AGE"]
    # MIDS in MI is prefixed by accident; --DS is tried, MIDS is the fallback.
    assert dss.variable_class_candidates("MIDS", "MI") == ["--DS", "MIDS"]
    # A variable equal to its domain code has nothing to strip.
    assert dss.variable_class_candidates("VS", "VS") == ["VS"]


def test_specializations_are_one_per_vlm_group_id():
    rows = SYSBP + [dss_row("SYSBP_EXT", "VSTESTCD", sdtmig_end_version="3-4")]
    specializations = {s["uid"]: s for s in dss.build_dataset_specializations(rows)}
    assert set(specializations) == {"SYSBP", "SYSBP_EXT"}
    assert specializations["SYSBP"]["bc_uid"] == "C25298"
    assert specializations["SYSBP"]["sdtmig_end_version"] is None
    assert specializations["SYSBP_EXT"]["sdtmig_end_version"] == "3-4"


def test_variables_keep_order_and_typed_values():
    variables = {
        v["sdtm_variable"]: v for v in dss.build_specialization_variables(SYSBP)
    }
    assert [v["order"] for v in variables.values()] == [1, 2, 3, 4]
    assert variables["VSTESTCD"]["uid"] == "SYSBP.VSTESTCD"
    assert variables["VSTESTCD"]["mandatory_variable"] is True
    assert variables["VSTESTCD"]["assigned_term_uid"] == "C25298"
    assert variables["VSORRES"]["length"] == 3
    assert variables["VSORRES"]["significant_digits"] is None
    assert variables["VSORRES"]["vlm_target"] is True
    assert variables["VSTEST"]["vlm_target"] is None
    assert variables["VSORRES"]["codelist_uid"] is None
    assert variables["VSPOS"]["value_list"] == ["SITTING", "STANDING", "SUPINE"]


def test_relations_stay_inside_their_specialization():
    variables = dss.build_specialization_variables(SYSBP)
    relations, outside = dss.build_variable_relations(variables)
    assert {(r["from_uid"], r["predicate"], r["to_uid"]) for r in relations} == {
        ("SYSBP.VSTESTCD", "IS_DECODED_BY", "SYSBP.VSTEST"),
        ("SYSBP.VSTEST", "DECODES", "SYSBP.VSTESTCD"),
        ("SYSBP.VSORRES", "IS_RESULT_OF", "SYSBP.VSTESTCD"),
    }
    # VSPOS points at VSSPDEVID, which this specialization does not define.
    assert outside == 1


def test_allowed_terms_need_a_codelist_to_resolve_in():
    rows = SYSBP + [
        dss_row("SYSBP", "VSLOINC", value_list="8480-6"),  # no codelist: property only
    ]
    allowed = dss.build_allowed_terms(dss.build_specialization_variables(rows))
    assert allowed == [
        {"uid": "SYSBP.VSPOS", "codelist_uid": "C71148", "submission_value": v}
        for v in ["SITTING", "STANDING", "SUPINE"]
    ]


def test_package_specializations_build_cleanly():
    rows = loader.read_csv(f"{PACKAGE_DIR}/dataset_specializations.csv")
    specializations = dss.build_dataset_specializations(rows)
    variables = dss.build_specialization_variables(rows)
    assert len(variables) == len(rows)
    assert len({v["uid"] for v in variables}) == len(variables)
    assert {v["specialization_uid"] for v in variables} == {
        s["uid"] for s in specializations
    }
    relations, _ = dss.build_variable_relations(variables)
    assert relations
