"""
Check OSB ActivityInstances against the CDISC Dataset Specialization they map to.

Run after `map_cdisc_bcs`. It compares the activity items of each activity
instance with the variables of every specialization it maps to (rejected
mappings aside). The summary and CSV cover the mapping that counts for the
instance: the confirmed one, else the rank-1 suggestion. Both sides meet on the SDTM variable class:

    (:ActivityItemClassRoot)-[:MAPS_VARIABLE_CLASS]->(:VariableClass)
        <-[:IS_VARIABLE_CLASS]-(:DatasetSpecializationVariable)

Each specialization variable gets one status:

    conforms      the instance has the item and its value agrees (or there is
                  no value to compare)
    not_set       the instance has the item but no value, while CDISC assigns
                  one or restricts it to a list: CDISC could fill it in
    sponsor_value the instance uses its own value where CDISC suggests one
                  outside controlled terminology (--CAT: CHEMISTRY vs
                  BIOCHEMISTRY); a convention, not an error
    differs       the instance's value is not the one CDISC assigns or allows,
                  or its result is numeric where CDISC's is not (or the reverse)
    missing       a mandatory variable the instance has no item for, although
                  its activity instance class allows one
    not_modelled  a mandatory variable no item class of the instance's class
                  (or its parents) maps to

Timing variables (the schedule supplies them) and derived ones are not checked.
Instance items whose variable class the specialization does not define are
reported as `extra`.

Writes a CSV with one row per instance and variable to reports/. With --write
it also stores the result on every checked MAPS_TO_DATASET_SPECIALIZATION, as
parallel lists (conformance_variables, _classes, _statuses, _expected, _actual)
plus conformance_issues and conformance_checked_at, for the NeoDash dashboard.

Usage (from import_standards/):
    uv run poe check_cdisc_bc_conformance [--write]
"""

import argparse
import csv
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from os import makedirs, path

from src.scripts.import_scripts.cdisc_bc.map_activity_instances import (
    NEO4J_MDR_DATABASE,
    REPORTS_DIR,
    result_kind,
    results_agree,
)
from src.scripts.utils import get_mdr_neo4j_driver

STATUSES = [
    "conforms",
    "not_set",
    "sponsor_value",
    "differs",
    "missing",
    "not_modelled",
    "extra",
]
ISSUES = {"differs", "missing", "not_modelled"}

# OSB result item classes and the kind of result they hold.
ITEM_RESULT_KINDS = {
    "numeric_finding_original_result": "numeric",
    "categoric_finding_original_result": "categoric",
    "textual_finding_original_result": "text",
}

# --------------------------------------------------------------------------
# Checks (pure, unit-tested)
# --------------------------------------------------------------------------


@dataclass
class Item:
    item_class: str
    variable_classes: list[str]
    terms: set[str] = field(default_factory=set)
    values: set[str] = field(default_factory=set)
    # term uid -> codelists it currently belongs to
    codelists: dict[str, set[str]] = field(default_factory=dict)


@dataclass
class Variable:
    name: str
    variable_class: str | None
    role: str | None = None
    origin_type: str | None = None
    mandatory: bool = False
    data_type: str | None = None
    codelist: str | None = None
    assigned_term: str | None = None
    assigned_value: str | None = None
    allowed_terms: set[str] = field(default_factory=set)
    value_list: list[str] = field(default_factory=list)


@dataclass
class Finding:
    variable: str
    variable_class: str | None
    status: str
    expected: str = ""
    actual: str = ""


def item_from_record(record: dict) -> Item:
    codelists = defaultdict(set)
    for m in record["memberships"]:
        codelists[m["term"]].add(m["codelist"])
    return Item(
        item_class=record["item_class"],
        variable_classes=record["variable_classes"],
        terms=set(record["terms"]) | set(record["unit_terms"]),
        values={v for v in record["values"] if v},
        codelists=dict(codelists),
    )


def variable_from_record(record: dict) -> Variable:
    return Variable(
        name=record["name"],
        variable_class=record["variable_class"],
        role=record["role"],
        origin_type=record["origin_type"],
        mandatory=bool(record["mandatory"]),
        data_type=record["data_type"],
        codelist=record["codelist"],
        assigned_term=record["assigned_term"],
        assigned_value=record["assigned_value"],
        allowed_terms=set(record["allowed_terms"]),
        value_list=record["value_list"] or [],
    )


def is_checked(variable: Variable) -> bool:
    return variable.role != "Timing" and variable.origin_type != "Derived"


def _show(values) -> str:
    return ", ".join(sorted(values))


def check_values(variable: Variable, items: list[Item]) -> Finding:
    """Status of a variable the instance has at least one item for."""
    terms = set().union(*(i.terms for i in items))
    values = set().union(*(i.values for i in items))
    actual = _show(values) or _show(terms)

    def finding(status, expected=""):
        return Finding(variable.name, variable.variable_class, status, expected, actual)

    if variable.variable_class == "--ORRES":
        spec_kind = result_kind(variable.data_type, variable.codelist)
        kinds = {ITEM_RESULT_KINDS.get(i.item_class) for i in items} - {None}
        if spec_kind and kinds and not any(results_agree(spec_kind, k) for k in kinds):
            return Finding(
                variable.name,
                variable.variable_class,
                "differs",
                f"{spec_kind} result",
                _show(f"{k} result" for k in kinds),
            )

    if variable.assigned_term or variable.assigned_value:
        expected = variable.assigned_value or variable.assigned_term
        if not terms and not values:
            return finding("not_set", expected)
        if variable.assigned_term:
            ok = terms == {variable.assigned_term}
        else:
            ok = {v.upper() for v in values} == {variable.assigned_value.upper()}
        if ok:
            return finding("conforms", expected)
        return finding("differs" if variable.codelist else "sponsor_value", expected)

    if variable.allowed_terms or variable.value_list:
        expected = "one of " + (
            ", ".join(variable.value_list) or _show(variable.allowed_terms)
        )
        if not terms and not values:
            return finding("not_set", expected)
        if variable.allowed_terms and terms:
            ok = terms <= variable.allowed_terms
        else:
            ok = {v.upper() for v in values} <= {v.upper() for v in variable.value_list}
        return finding("conforms" if ok else "differs", expected)

    if variable.codelist and terms:
        expected = f"a term of codelist {variable.codelist}"
        outside = {
            t
            for t in terms
            if not any(variable.codelist in i.codelists.get(t, ()) for i in items)
        }
        return finding("differs" if outside else "conforms", expected)

    return finding("conforms")


def check_instance(
    instance_domain: str | None,
    spec_domain: str,
    items: list[Item],
    variables: list[Variable],
    allowed_classes: set[str],
) -> list[Finding]:
    """allowed_classes: variable classes the instance's activity instance class
    (or a parent) has an item class for."""
    by_class = defaultdict(list)
    for item in items:
        for variable_class in item.variable_classes:
            by_class[variable_class].append(item)

    findings = [
        Finding(
            "DOMAIN",
            "DOMAIN",
            "conforms" if instance_domain == spec_domain else "differs",
            spec_domain,
            instance_domain or "",
        )
    ]
    for variable in variables:
        if not is_checked(variable):
            continue
        matched = by_class.get(variable.variable_class, [])
        if matched:
            findings.append(check_values(variable, matched))
        elif variable.mandatory:
            status = (
                "missing"
                if variable.variable_class in allowed_classes
                else "not_modelled"
            )
            findings.append(Finding(variable.name, variable.variable_class, status))

    defined = {v.variable_class for v in variables} | {"DOMAIN"}
    for item in items:
        if item.variable_classes and not defined & set(item.variable_classes):
            findings.append(
                Finding(
                    item.item_class,
                    _show(item.variable_classes),
                    "extra",
                    actual=_show(item.values) or _show(item.terms),
                )
            )
    return findings


# --------------------------------------------------------------------------
# Database access
# --------------------------------------------------------------------------

MAPPINGS_QUERY = """
MATCH (ir:ActivityInstanceRoot)-[m:MAPS_TO_DATASET_SPECIALIZATION]->(s:DatasetSpecialization)
WHERE m.status IN ['confirmed', 'suggested']
WITH ir, collect({m: m, s: s}) AS maps
WITH ir, maps, any(x IN maps WHERE x.m.status = 'confirmed') AS has_confirmed
UNWIND maps AS x
WITH ir, x.m AS m, x.s AS s,
     CASE WHEN has_confirmed THEN x.m.status = 'confirmed'
          ELSE x.m.status = 'suggested' AND x.m.rank = 1 END AS chosen
MATCH (ir)-[:LATEST]->(iv:ActivityInstanceValue)
CALL (iv) {
  OPTIONAL MATCH (iv)-[:ACTIVITY_INSTANCE_CLASS]->(:ActivityInstanceClassRoot)
        -[:PARENT_CLASS*0..]->(:ActivityInstanceClassRoot)-[:HAS_ITEM_CLASS]->
        (:ActivityItemClassRoot)-[:MAPS_VARIABLE_CLASS]->(vc:VariableClass)
  RETURN collect(DISTINCT vc.uid) AS allowed_classes
}
CALL (iv) {
  MATCH (iv)-[:CONTAINS_ACTIVITY_ITEM]->(ai:ActivityItem)
        <-[:HAS_ACTIVITY_ITEM]-(aicr:ActivityItemClassRoot)-[:LATEST]->(aic)
  OPTIONAL MATCH (aicr)-[:MAPS_VARIABLE_CLASS]->(vc:VariableClass)
  WITH ai, aic, collect(DISTINCT vc.uid) AS variable_classes
  OPTIONAL MATCH (ai)-[:HAS_CT_TERM]->(ctx:CTTermContext)-[:HAS_SELECTED_TERM]->(t:CTTermRoot)
  OPTIONAL MATCH (ctx)-[:HAS_SELECTED_CODELIST]->(:CTCodelistRoot)-[:HAS_TERM]->
        (ct:CTCodelistTerm)-[:HAS_TERM_ROOT]->(t)
  WITH ai, aic, variable_classes, collect(DISTINCT t.uid) AS terms,
       collect(DISTINCT ct.submission_value) AS values
  OPTIONAL MATCH (ai)-[:HAS_UNIT_DEFINITION]->(:UnitDefinitionRoot)-[:LATEST]->
        (uv:UnitDefinitionValue)-[:HAS_CT_UNIT]->(:CTTermContext)-[:HAS_SELECTED_TERM]->(ut:CTTermRoot)
  WITH ai, aic, variable_classes, terms, values, collect(DISTINCT uv.name) AS unit_names,
       collect(DISTINCT ut.uid) AS unit_terms
  CALL (terms, unit_terms) {
    UNWIND terms + unit_terms AS term
    MATCH (cl:CTCodelistRoot)-[ht:HAS_TERM WHERE ht.end_date IS NULL]->
          (:CTCodelistTerm)-[:HAS_TERM_ROOT]->(:CTTermRoot {uid: term})
    RETURN collect(DISTINCT {term: term, codelist: cl.uid}) AS memberships
  }
  RETURN collect({item_class: aic.name, variable_classes: variable_classes,
                  terms: terms, unit_terms: unit_terms, values: values + unit_names,
                  memberships: memberships}) AS items
}
CALL (s) {
  MATCH (s)-[hv:HAS_VARIABLE]->(v:DatasetSpecializationVariable)
  OPTIONAL MATCH (v)-[:IS_VARIABLE_CLASS]->(vc:VariableClass)
  OPTIONAL MATCH (v)-[:HAS_CODELIST]->(cl:CTCodelistRoot)
  OPTIONAL MATCH (v)-[:HAS_ASSIGNED_TERM]->(at:CTTermRoot)
  OPTIONAL MATCH (v)-[:ALLOWS_TERM]->(al:CTTermRoot)
  WITH hv, v, vc, cl, at, collect(DISTINCT al.uid) AS allowed_terms
  ORDER BY hv.order
  RETURN collect({name: v.sdtm_variable, variable_class: vc.uid, role: v.role,
                  origin_type: v.origin_type, mandatory: v.mandatory_variable,
                  data_type: v.data_type, codelist: cl.uid,
                  assigned_term: at.uid, assigned_value: v.assigned_value,
                  allowed_terms: allowed_terms, value_list: v.value_list}) AS variables
}
RETURN ir.uid AS uid, iv.topic_code AS topic_code, iv.name AS name,
       s.uid AS specialization, s.short_name AS specialization_name,
       s.domain AS spec_domain, m.status AS status, m.method AS method, chosen,
       allowed_classes, items, variables
ORDER BY uid, specialization
"""

CLEAR_CONFORMANCE = """
MATCH ()-[m:MAPS_TO_DATASET_SPECIALIZATION]->()
WHERE m.conformance_checked_at IS NOT NULL
REMOVE m.conformance_variables, m.conformance_classes, m.conformance_statuses,
       m.conformance_expected, m.conformance_actual, m.conformance_issues,
       m.conformance_checked_at
"""

WRITE_CONFORMANCE = """
UNWIND $rows AS row
MATCH (:ActivityInstanceRoot {uid: row.instance_uid})
      -[m:MAPS_TO_DATASET_SPECIALIZATION]->(:DatasetSpecialization {uid: row.specialization})
SET m.conformance_variables = row.variables, m.conformance_classes = row.classes,
    m.conformance_statuses = row.statuses, m.conformance_expected = row.expected,
    m.conformance_actual = row.actual, m.conformance_issues = row.issues,
    m.conformance_checked_at = datetime()
RETURN count(m) AS count
"""


def conformance_properties(findings: list[Finding]) -> dict:
    """The check result as parallel lists, so a dashboard can unwind them."""
    return {
        "variables": [f.variable for f in findings],
        "classes": [f.variable_class or "" for f in findings],
        "statuses": [f.status for f in findings],
        "expected": [f.expected for f in findings],
        "actual": [f.actual for f in findings],
        "issues": sum(1 for f in findings if f.status in ISSUES),
    }


def instance_domain(items: list[Item]) -> str | None:
    return next(
        (v for i in items if "DOMAIN" in i.variable_classes for v in sorted(i.values)),
        None,
    )


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------


def print_status_table(rows: list[dict]):
    by_class = defaultdict(Counter)
    for row in rows:
        by_class[row["variable_class"] or row["variable"]][row["status"]] += 1
    print(f"\n  {'variable class':<16}" + "".join(f"{s:>13}" for s in STATUSES))
    for variable_class, counts in sorted(
        by_class.items(), key=lambda kv: -sum(kv[1].values())
    ):
        print(
            f"  {variable_class:<16}"
            + "".join(f"{counts.get(s, '') or '':>13}" for s in STATUSES)
        )


def check(write: bool = False):
    start = time.time()
    driver = get_mdr_neo4j_driver()
    try:
        records, _, _ = driver.execute_query(
            MAPPINGS_QUERY, database_=NEO4J_MDR_DATABASE
        )
        if not records:
            print("== No mapped activity instances: run map_cdisc_bcs first")
            return
        stored = report(records)
        if write:
            with driver.session(database=NEO4J_MDR_DATABASE) as session:
                session.execute_write(lambda tx: tx.run(CLEAR_CONFORMANCE).consume())
                written = session.execute_write(
                    lambda tx: tx.run(WRITE_CONFORMANCE, rows=stored).single()["count"]
                )
            print(f"\n== Stored the result on {written} mappings")
    finally:
        driver.close()
    print(f"== Done in {round(time.time() - start, 1)} s")


def report(records) -> list[dict]:
    """Print the summary, write the CSV, and return what --write stores."""
    rows, per_instance, stored = [], [], []
    for record in records:
        items = [item_from_record(i) for i in record["items"]]
        variables = [variable_from_record(v) for v in record["variables"]]
        findings = check_instance(
            instance_domain(items),
            record["spec_domain"],
            items,
            variables,
            set(record["allowed_classes"]),
        )
        stored.append(
            {
                "instance_uid": record["uid"],
                "specialization": record["specialization"],
                **conformance_properties(findings),
            }
        )
        if not record["chosen"]:
            continue
        per_instance.append((record, Counter(f.status for f in findings)))
        for f in findings:
            rows.append(
                {
                    "instance_uid": record["uid"],
                    "topic_code": record["topic_code"],
                    "name": record["name"],
                    "specialization": record["specialization"],
                    "specialization_name": record["specialization_name"],
                    "mapping_status": record["status"],
                    "method": record["method"],
                    "variable": f.variable,
                    "variable_class": f.variable_class,
                    "status": f.status,
                    "expected": f.expected,
                    "actual": f.actual,
                }
            )

    print(
        f"== {len(per_instance)} activity instances checked against their "
        f"specialization: {dict(Counter(r['status'] for r, _ in per_instance))}"
    )
    print(f"== Findings by status: {dict(Counter(r['status'] for r in rows))}")
    print_status_table(rows)

    print("\n== Instances by method: no issue / with an issue")
    for method in sorted({r["method"] for r, _ in per_instance}):
        mine = [c for r, c in per_instance if r["method"] == method]
        clean = sum(1 for c in mine if not ISSUES & set(c))
        print(f"  {method:<10}{clean:>4} / {len(mine) - clean}")

    print("\n== Most frequent differences (variable class: expected <- actual)")
    differences = Counter(
        (r["variable_class"], r["expected"], r["actual"])
        for r in rows
        if r["status"] == "differs"
    )
    for (variable_class, expected, actual), n in differences.most_common(15):
        print(f"  {n:>4}  {variable_class}: {expected} <- {actual}")

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    file_path = path.join(REPORTS_DIR, f"cdisc_bc_conformance_{stamp}.csv")
    makedirs(REPORTS_DIR, exist_ok=True)
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n== Report: {file_path}")
    return stored


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--write",
        action="store_true",
        help="store the result on each MAPS_TO_DATASET_SPECIALIZATION",
    )
    check(parser.parse_args().write)


if __name__ == "__main__":
    main()
