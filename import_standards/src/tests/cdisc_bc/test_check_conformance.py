from src.scripts.import_scripts.cdisc_bc import check_conformance as c


def item(item_class, *classes, terms=(), values=(), codelists=None):
    return c.Item(
        item_class=item_class,
        variable_classes=list(classes),
        terms=set(terms),
        values=set(values),
        codelists=codelists or {},
    )


def var(name, variable_class, **values):
    return c.Variable(name=name, variable_class=variable_class, **values)


TESTCD = var(
    "LBTESTCD",
    "--TESTCD",
    mandatory=True,
    codelist="C65047",
    assigned_term="C105585",
    assigned_value="GLUC",
)
CAT = var("LBCAT", "--CAT", mandatory=True, assigned_value="CHEMISTRY")
ORRES = var("LBORRES", "--ORRES", mandatory=True, data_type="float")
ORRESU = var(
    "LBORRESU",
    "--ORRESU",
    mandatory=True,
    codelist="C71620",
    allowed_terms={"C42576", "C64387"},
    value_list=["mg/dL", "mmol/L"],
)
SPEC = var("LBSPEC", "--SPEC", mandatory=True, assigned_value="PLASMA")
FAST = var("LBFAST", "--FAST", codelist="C66742")
DTC = var("LBDTC", "--DTC", role="Timing", mandatory=True)
STRESN = var("LBSTRESN", "--STRESN", origin_type="Derived", mandatory=True)


def status(variable, *items):
    return c.check_values(variable, list(items)).status


def test_assigned_term_compares_term_uids():
    assert status(TESTCD, item("test_code", "--TESTCD", terms={"C105585"})) == (
        "conforms"
    )
    assert status(TESTCD, item("test_code", "--TESTCD", terms={"C999"})) == "differs"
    assert status(TESTCD, item("test_code", "--TESTCD")) == "not_set"


def test_uncontrolled_assigned_value_is_a_sponsor_convention():
    assert status(CAT, item("finding_category", "--CAT", values={"chemistry"})) == (
        "conforms"
    )
    assert status(CAT, item("finding_category", "--CAT", values={"BIOCHEMISTRY"})) == (
        "sponsor_value"
    )


def test_allowed_terms_accept_a_subset():
    assert status(ORRESU, item("unit", "--ORRESU", terms={"C64387"})) == "conforms"
    assert status(ORRESU, item("unit", "--ORRESU", terms={"C64387", "C1"})) == (
        "differs"
    )
    finding = c.check_values(ORRESU, [item("unit", "--ORRESU")])
    assert finding.status == "not_set"
    assert finding.expected == "one of mg/dL, mmol/L"


def test_codelist_only_checks_membership():
    member = item(
        "fasting_status", "--FAST", terms={"C49488"}, codelists={"C49488": {"C66742"}}
    )
    stranger = item("fasting_status", "--FAST", terms={"C1"}, codelists={})
    assert status(FAST, member) == "conforms"
    assert status(FAST, stranger) == "differs"
    assert status(FAST, item("fasting_status", "--FAST")) == "conforms"


def test_result_kind_conflict_is_numeric_against_the_rest():
    assert status(ORRES, item("categoric_finding_original_result", "--ORRES")) == (
        "differs"
    )
    assert status(ORRES, item("numeric_finding_original_result", "--ORRES")) == (
        "conforms"
    )
    # CDISC types presence tests as free text without a codelist.
    presence = var("LBORRES", "--ORRES", data_type="text")
    assert status(presence, item("categoric_finding_original_result", "--ORRES")) == (
        "conforms"
    )


def test_instance_check_skips_timing_and_derived_and_splits_missing():
    items = [
        item("domain", "DOMAIN", values={"LB"}),
        item("test_code", "--TESTCD", terms={"C105585"}),
        item("numeric_finding_original_result", "--ORRES"),
        item("loinc", "--LOINC"),
        item("unit_dimension"),
    ]
    findings = c.check_instance(
        "LB",
        "LB",
        items,
        [TESTCD, ORRES, ORRESU, SPEC, FAST, DTC, STRESN],
        allowed_classes={"--ORRESU", "--TESTCD", "--ORRES", "--LOINC"},
    )
    by_variable = {f.variable: f.status for f in findings}
    assert by_variable == {
        "DOMAIN": "conforms",
        "LBTESTCD": "conforms",
        "LBORRES": "conforms",
        "LBORRESU": "missing",  # the instance class allows it
        "LBSPEC": "not_modelled",  # it does not
        "loinc": "extra",
        # LBFAST is optional and absent; LBDTC is timing; LBSTRESN derived;
        # unit_dimension is no SDTM variable.
    }


def test_domain_mismatch():
    findings = c.check_instance("ZA", "FA", [], [], set())
    assert [(f.variable, f.status, f.expected, f.actual) for f in findings] == [
        ("DOMAIN", "differs", "FA", "ZA")
    ]


def test_conformance_properties_are_parallel_lists():
    findings = [
        c.Finding("LBTESTCD", "--TESTCD", "conforms", "GLUC", "GLUC"),
        c.Finding("LBSPEC", "--SPEC", "missing"),
        c.Finding("loinc", None, "extra"),
    ]
    assert c.conformance_properties(findings) == {
        "variables": ["LBTESTCD", "LBSPEC", "loinc"],
        "classes": ["--TESTCD", "--SPEC", ""],
        "statuses": ["conforms", "missing", "extra"],
        "expected": ["GLUC", "", ""],
        "actual": ["GLUC", "", ""],
        "issues": 1,
    }
