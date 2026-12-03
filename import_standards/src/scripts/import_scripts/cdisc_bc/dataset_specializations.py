"""
CDISC SDTM Dataset Specializations (COSMoS) as a reference layer over the BCs.

A dataset specialization (`vlm_group_id`, e.g. SYSBP, CREATSERPL) is one way to
represent a BC in an SDTM domain: one row per SDTM variable, with the codelist,
assigned term or allowed values, role and relationships of that variable. It is
the CDISC counterpart of an OSB ActivityInstance, and its variables are the
counterparts of ActivityItems.

    (:DatasetSpecialization {uid: vlm_group_id, ...})-[:SPECIALIZES]->(:BC)
    (:DatasetSpecialization)-[:HAS_VARIABLE {order}]->(:DatasetSpecializationVariable {uid: "<vlm_group_id>.<sdtm_variable>", ...})
    (:DatasetSpecializationVariable)
        -[:REALIZES]->(:BCDataElementConcept)                      dec_id
        -[:IS_VARIABLE_CLASS]->(:VariableClass)                    LBORRES -> --ORRES, AGE -> AGE
        -[:IS_DATASET_VARIABLE]->(:DatasetVariable)                LBORRES (SDTMIG)
        -[:HAS_CODELIST]->(:CTCodelistRoot)                        codelist
        -[:HAS_ASSIGNED_TERM]->(:CTTermRoot)                       assigned_term
        -[:ALLOWS_TERM]->(:CTTermRoot)                             value_list, by submission value in the codelist
        -[:RELATES_TO {predicate, linking_phrase}]->(:DatasetSpecializationVariable)

Everything on the right-hand side already exists in the MDR database (CT and
data models). What it does not hold - a newer codelist or term, a variable of
an SDTMIG version that was not imported - stays as a property on the variable,
and the load reports how much resolved.

The variables of a specialization are owned by it: a load deletes and recreates
them, so a variable dropped by a newer COSMoS package disappears. Nothing points
into them from the OSB library; the item-level comparison with ActivityItems is
derived through VariableClass, not stored.
"""

from src.scripts.import_scripts.cdisc_bc.embeddings import split_semicolons


def _int(value: str) -> int | None:
    """COSMoS writes lengths and digit counts as '20.0'."""
    return int(float(value)) if value else None


def _flag(value: str) -> bool | None:
    return {"Y": True, "N": False}.get(value)


def _text(value: str) -> str | None:
    return value or None


def variable_class_candidates(sdtm_variable: str, domain: str) -> list[str]:
    """
    VariableClass uids to try, most specific first: LBORRES in LB is --ORRES.
    A variable that does not start with its domain (AGE, EPOCH) is its own
    class, and so is one whose stripped form is not a class (MIDS in MI is not
    --DS): the loader takes the first candidate that exists.
    """
    candidates = []
    if domain and sdtm_variable.startswith(domain) and len(sdtm_variable) > len(domain):
        candidates.append("--" + sdtm_variable[len(domain) :])
    candidates.append(sdtm_variable)
    return candidates


def variable_uid(vlm_group_id: str, sdtm_variable: str) -> str:
    return f"{vlm_group_id}.{sdtm_variable}"


def build_dataset_specializations(
    rows: list[dict], embeddings: dict[str, list[float]] | None = None
) -> list[dict]:
    embeddings = embeddings or {}
    specializations = {}
    for row in rows:
        uid = row["vlm_group_id"]
        if uid and uid not in specializations:
            specializations[uid] = {
                "uid": uid,
                "bc_uid": row["bc_id"],
                "short_name": row["short_name"],
                "domain": row["domain"],
                "vlm_source": _text(row["vlm_source"]),
                "sdtmig_start_version": _text(row["sdtmig_start_version"]),
                "sdtmig_end_version": _text(row["sdtmig_end_version"]),
                "package_date": row["package_date"],
                "embedding": embeddings.get(uid),
            }
    return list(specializations.values())


def build_specialization_variables(rows: list[dict]) -> list[dict]:
    variables, order = [], {}
    for row in rows:
        group, name = row["vlm_group_id"], row["sdtm_variable"]
        if not (group and name):
            continue
        order[group] = order.get(group, 0) + 1
        variables.append(
            {
                "uid": variable_uid(group, name),
                "specialization_uid": group,
                "order": order[group],
                "sdtm_variable": name,
                "domain": row["domain"],
                "role": _text(row["role"]),
                "nsv": _flag(row["nsv_flag"]),
                "dec_uid": _text(row["dec_id"]),
                "codelist_uid": _text(row["codelist"]),
                "codelist_submission_value": _text(row["codelist_submission_value"]),
                "subset_codelist": _text(row["subset_codelist"]),
                "value_list": split_semicolons(row["value_list"]),
                "assigned_term_uid": _text(row["assigned_term"]),
                "assigned_value": _text(row["assigned_value"]),
                "predicate_term": _text(row["predicate_term"]),
                "linking_phrase": _text(row["linking_phrase"]),
                "object_variable": _text(row["object"]),
                "data_type": _text(row["data_type"]),
                "length": _int(row["length"]),
                "format": _text(row["format"]),
                "significant_digits": _int(row["significant_digits"]),
                "mandatory_variable": _flag(row["mandatory_variable"]),
                "mandatory_value": _flag(row["mandatory_value"]),
                "origin_type": _text(row["origin_type"]),
                "origin_source": _text(row["origin_source"]),
                "comparator": _text(row["comparator"]),
                "vlm_target": _flag(row["vlm_target"]),
                "variable_class_candidates": variable_class_candidates(
                    name, row["domain"]
                ),
            }
        )
    return variables


def build_variable_relations(variables: list[dict]) -> tuple[list[dict], int]:
    """
    RELATES_TO links whose object is a variable of the same specialization,
    and the number of predicates pointing outside it (kept as properties).
    """
    names = {(v["specialization_uid"], v["sdtm_variable"]) for v in variables}
    relations, outside = [], 0
    for v in variables:
        if not (v["predicate_term"] and v["object_variable"]):
            continue
        if (v["specialization_uid"], v["object_variable"]) in names:
            relations.append(
                {
                    "from_uid": v["uid"],
                    "to_uid": variable_uid(
                        v["specialization_uid"], v["object_variable"]
                    ),
                    "predicate": v["predicate_term"],
                    "linking_phrase": v["linking_phrase"],
                }
            )
        else:
            outside += 1
    return relations, outside


def build_allowed_terms(variables: list[dict]) -> list[dict]:
    """One row per value-list entry that can be looked up in a codelist."""
    return [
        {"uid": v["uid"], "codelist_uid": v["codelist_uid"], "submission_value": value}
        for v in variables
        if v["codelist_uid"]
        for value in v["value_list"]
    ]


UNIQUE_CONSTRAINTS = [
    ("dataset_specialization_uid", "DatasetSpecialization"),
    ("dataset_specialization_variable_uid", "DatasetSpecializationVariable"),
]

VECTOR_INDEXES = [
    ("dataset_specialization_embedding_vector", "DatasetSpecialization", "embedding"),
]

FULLTEXT_INDEXES = [
    (
        "dataset_specialization_short_name_fulltext",
        "DatasetSpecialization",
        "short_name",
    ),
]

CLEAR_SPECIALIZATIONS = """
UNWIND $rows AS row
MATCH (s:DatasetSpecialization {uid: row.uid})
OPTIONAL MATCH (s)-[:HAS_VARIABLE]->(v:DatasetSpecializationVariable)
WITH s, collect(v) AS variables
OPTIONAL MATCH (s)-[r:SPECIALIZES]->()
DELETE r
WITH s, variables
FOREACH (v IN variables | DETACH DELETE v)
RETURN count(s) AS count
"""

MERGE_SPECIALIZATIONS = """
UNWIND $rows AS row
MERGE (s:DatasetSpecialization {uid: row.uid})
SET s.short_name = row.short_name,
    s.domain = row.domain,
    s.vlm_source = row.vlm_source,
    s.sdtmig_start_version = row.sdtmig_start_version,
    s.sdtmig_end_version = row.sdtmig_end_version,
    s.package_date = row.package_date,
    s.embedding = row.embedding
WITH s, row
MATCH (b:BC {uid: row.bc_uid})
MERGE (s)-[:SPECIALIZES]->(b)
RETURN count(s) AS count
"""

CREATE_VARIABLES = """
UNWIND $rows AS row
MATCH (s:DatasetSpecialization {uid: row.specialization_uid})
MERGE (v:DatasetSpecializationVariable {uid: row.uid})
SET v += row {
        .sdtm_variable, .domain, .role, .nsv, .codelist_submission_value,
        .subset_codelist, .value_list, .assigned_value, .predicate_term,
        .linking_phrase, .object_variable, .data_type, .length, .format,
        .significant_digits, .mandatory_variable, .mandatory_value,
        .origin_type, .origin_source, .comparator, .vlm_target,
        codelist: row.codelist_uid, assigned_term: row.assigned_term_uid,
        dec_id: row.dec_uid
    }
MERGE (s)-[r:HAS_VARIABLE]->(v)
SET r.order = row.order
RETURN count(v) AS count
"""

LINK_DECS = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
MATCH (d:BCDataElementConcept {uid: row.dec_uid})
MERGE (v)-[:REALIZES]->(d)
RETURN count(*) AS count
"""

LINK_VARIABLE_CLASSES = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
CALL (row) {
    UNWIND range(0, size(row.variable_class_candidates) - 1) AS i
    MATCH (c:VariableClass {uid: row.variable_class_candidates[i]})
    RETURN c ORDER BY i LIMIT 1
}
MERGE (v)-[:IS_VARIABLE_CLASS]->(c)
RETURN count(*) AS count
"""

LINK_DATASET_VARIABLES = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
MATCH (d:DatasetVariable {uid: row.sdtm_variable})
MERGE (v)-[:IS_DATASET_VARIABLE]->(d)
RETURN count(*) AS count
"""

LINK_CODELISTS = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
MATCH (c:CTCodelistRoot {uid: row.codelist_uid})
MERGE (v)-[:HAS_CODELIST]->(c)
RETURN count(*) AS count
"""

LINK_ASSIGNED_TERMS = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
MATCH (t:CTTermRoot {uid: row.assigned_term_uid})
MERGE (v)-[:HAS_ASSIGNED_TERM]->(t)
RETURN count(*) AS count
"""

# A term's membership of a codelist is current when its HAS_TERM has no end_date.
LINK_ALLOWED_TERMS = """
UNWIND $rows AS row
MATCH (v:DatasetSpecializationVariable {uid: row.uid})
MATCH (:CTCodelistRoot {uid: row.codelist_uid})-[ht:HAS_TERM]->
      (:CTCodelistTerm {submission_value: row.submission_value})-[:HAS_TERM_ROOT]->(t:CTTermRoot)
WHERE ht.end_date IS NULL
WITH v, row, collect(DISTINCT t) AS terms
WITH v, row, head(terms) AS t
MERGE (v)-[r:ALLOWS_TERM {submission_value: row.submission_value}]->(t)
RETURN count(r) AS count
"""

LINK_RELATIONS = """
UNWIND $rows AS row
MATCH (a:DatasetSpecializationVariable {uid: row.from_uid})
MATCH (b:DatasetSpecializationVariable {uid: row.to_uid})
MERGE (a)-[r:RELATES_TO {predicate: row.predicate}]->(b)
SET r.linking_phrase = row.linking_phrase
RETURN count(r) AS count
"""


def load_dataset_specializations(
    session,
    rows: list[dict],
    run_batched,
    embeddings: dict[str, list[float]] | None = None,
) -> dict:
    """Write the specializations; return how many links resolved per kind."""
    specializations = build_dataset_specializations(rows, embeddings)
    variables = build_specialization_variables(rows)
    relations, outside = build_variable_relations(variables)

    def having(key):
        return [v for v in variables if v[key]]

    run_batched(
        session,
        CLEAR_SPECIALIZATIONS,
        specializations,
        "previous specializations cleared",
    )
    run_batched(
        session, MERGE_SPECIALIZATIONS, specializations, "DatasetSpecialization nodes"
    )
    run_batched(
        session, CREATE_VARIABLES, variables, "DatasetSpecializationVariable nodes"
    )

    resolved = {
        "REALIZES": (
            run_batched(session, LINK_DECS, having("dec_uid"), "REALIZES (DEC)"),
            len(having("dec_uid")),
        ),
        "IS_VARIABLE_CLASS": (
            run_batched(
                session, LINK_VARIABLE_CLASSES, variables, "IS_VARIABLE_CLASS resolved"
            ),
            len(variables),
        ),
        "IS_DATASET_VARIABLE": (
            run_batched(
                session,
                LINK_DATASET_VARIABLES,
                variables,
                "IS_DATASET_VARIABLE (SDTMIG) resolved",
            ),
            len(variables),
        ),
        "HAS_CODELIST": (
            run_batched(
                session, LINK_CODELISTS, having("codelist_uid"), "HAS_CODELIST resolved"
            ),
            len(having("codelist_uid")),
        ),
        "HAS_ASSIGNED_TERM": (
            run_batched(
                session,
                LINK_ASSIGNED_TERMS,
                having("assigned_term_uid"),
                "HAS_ASSIGNED_TERM resolved",
            ),
            len(having("assigned_term_uid")),
        ),
    }
    allowed = build_allowed_terms(variables)
    resolved["ALLOWS_TERM"] = (
        run_batched(
            session,
            LINK_ALLOWED_TERMS,
            allowed,
            "ALLOWS_TERM resolved (value-list entries in a codelist)",
        ),
        len(allowed),
    )
    resolved["RELATES_TO"] = (
        run_batched(session, LINK_RELATIONS, relations, "RELATES_TO"),
        len(relations),
    )
    if outside:
        print(
            f"==  * {outside} predicates point to a variable outside their "
            "specialization (kept as object_variable)"
        )
    return resolved
