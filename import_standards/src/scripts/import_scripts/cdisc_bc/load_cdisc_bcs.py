"""
Load CDISC Biomedical Concepts, with precomputed embeddings, and their SDTM
Dataset Specializations into the MDR database.

Reads the package directory ($CDISC_BCS_DIR, else $CDISC_DATA_DIR/cdisc_bcs if it
exists, else the committed src/container_booting/packages/cdisc_bcs):

    categories.csv                         -> (:BCCategory)
    biomedical_concepts.csv                -> (:BC), (:BCDataElementConcept) and
                                              (:BC)-[:HAS_CATEGORY]->(:BCCategory)
                                              (:BC)-[:HAS_DATA_ELEMENT]->(:BCDataElementConcept)
    hierarchy.csv                          -> (:BC)-[:HAS_PARENT]->(:BC), BC.hierarchy_level
    dataset_specializations.csv            -> (:DatasetSpecialization)-[:SPECIALIZES]->(:BC) and
                                              their (:DatasetSpecializationVariable)s, linked
                                              to CT, SDTM variable classes and DECs
                                              (see dataset_specializations.py)
    embeddings/biomedical_concepts.csv     -> BC.embedding, BC.embedding_no_def
    embeddings/data_element_concepts.csv   -> BCDataElementConcept.embedding
    embeddings/osb_activity_instances.csv  -> ActivityInstanceValue.embedding(_no_def), by topic_code
    embeddings/osb_activities.csv          -> ActivityValue.embedding, by name
    embeddings/osb_activity_item_classes.csv -> ActivityItemClassValue.embedding, by name

The BC nodes are plain, unversioned nodes: they are reference data for exploring
how CDISC BCs relate to the OSB library, not library items managed by the API.

`data_type` and `example_set` are properties of a BC's use of a data element
concept, not of the DEC itself (C70856 "Observation Result" is a decimal for one
BC and a string for another), so they sit on HAS_DATA_ELEMENT.

The OSB-side embeddings only land on nodes that already exist, so run this
after the sponsor data import. Nodes the files do not cover are left without an
embedding; `compute_embeddings.py --refresh-osb-from-db` rebuilds those files
from the database at hand.

Re-running is safe. Each BC in the package gets its outgoing HAS_PARENT,
HAS_CATEGORY and HAS_DATA_ELEMENT links replaced, so a newer package that moves
a BC in the hierarchy does not leave it with two parents. Relationships INTO a
BC (mappings from the OSB library) are never touched. BCs, DECs and categories
that a newer package dropped are kept, with their old links.

Usage (from import_standards/):
    uv run poe import_cdisc_bcs_into_mdr [author_id] [package_dir]
"""

import csv
import sys
import time
from os import environ, path

from src.scripts.import_scripts.cdisc_bc import dataset_specializations as dss
from src.scripts.import_scripts.cdisc_bc.embeddings import (
    EMBEDDING_DIMENSIONS,
    EMBEDDINGS_SUBDIR,
    decode_embedding,
    split_semicolons,
)
from src.scripts.utils import get_author_id, get_mdr_neo4j_driver

NEO4J_MDR_DATABASE = environ.get("NEO4J_MDR_DATABASE", "neo4j")
CDISC_DATA_DIR = environ.get("CDISC_DATA_DIR", "cdisc_data/packages")
# The package is committed under src/container_booting/packages, which is also
# $CDISC_DATA_DIR in the database image. Locally CDISC_DATA_DIR usually points at
# the git-ignored cdisc_data/packages, so fall back to the committed copy.
CDISC_BCS_DIR = environ.get("CDISC_BCS_DIR") or next(
    candidate
    for candidate in (
        path.join(CDISC_DATA_DIR, "cdisc_bcs"),
        "src/container_booting/packages/cdisc_bcs",
    )
    if path.isdir(candidate) or candidate.startswith("src/")
)
BATCH_SIZE = 500

# Embedding rows can be tens of kilobytes; the csv default limit is 128 KiB.
csv.field_size_limit(sys.maxsize)

UNIQUE_CONSTRAINTS = [
    ("bc_uid", "BC"),
    ("bc_category_uid", "BCCategory"),
    ("bc_dec_uid", "BCDataElementConcept"),
    *dss.UNIQUE_CONSTRAINTS,
]

FULLTEXT_INDEXES = [
    ("bc_short_name_fulltext", "BC", "short_name"),
    ("bc_dec_label_fulltext", "BCDataElementConcept", "dec_label"),
    ("activity_value_name_fulltext", "ActivityValue", "name"),
    ("activity_instance_value_name_fulltext", "ActivityInstanceValue", "name"),
    ("activity_item_class_value_name_fulltext", "ActivityItemClassValue", "name"),
    *dss.FULLTEXT_INDEXES,
]

VECTOR_INDEXES = [
    *dss.VECTOR_INDEXES,
    ("bc_embedding_vector", "BC", "embedding"),
    ("bc_embedding_no_def_vector", "BC", "embedding_no_def"),
    ("bc_dec_embedding_vector", "BCDataElementConcept", "embedding"),
    ("activity_value_embedding_vector", "ActivityValue", "embedding"),
    (
        "activity_instance_value_embedding_vector",
        "ActivityInstanceValue",
        "embedding",
    ),
    (
        "activity_instance_value_embedding_no_def_vector",
        "ActivityInstanceValue",
        "embedding_no_def",
    ),
    (
        "activity_item_class_value_embedding_vector",
        "ActivityItemClassValue",
        "embedding",
    ),
]


# --------------------------------------------------------------------------
# Reading the package (pure functions, unit-tested)
# --------------------------------------------------------------------------


def read_csv(file_path: str) -> list[dict]:
    if not path.exists(file_path):
        raise FileNotFoundError(f"Required file not found: {file_path}")
    with open(file_path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_hierarchy_string(bc_hierarchy_full: str) -> list[str]:
    """
    'Clinical or Research Assessment Question (C91102); 6MWT Functional Test Question (C115409)'
    -> ['C91102', 'C115409']

    The id is the LAST parenthesised group of each segment, so a name that
    itself contains parentheses does not shift the id.
    """
    ids = []
    for part in (bc_hierarchy_full or "").split(";"):
        part = part.strip()
        if part.endswith(")") and "(" in part:
            ids.append(part[part.rindex("(") + 1 : -1].strip())
    return ids


def build_categories(category_rows: list[dict]) -> list[dict]:
    return [{"uid": r["category"]} for r in category_rows if r.get("category")]


def build_biomedical_concepts(
    bc_rows: list[dict], embeddings_by_bc: dict[str, dict]
) -> list[dict]:
    bcs = {}
    for row in bc_rows:
        bc_id = row["bc_id"]
        if not bc_id or bc_id in bcs:
            continue
        vectors = embeddings_by_bc.get(bc_id, {})
        bcs[bc_id] = {
            "uid": bc_id,
            "package_date": row["package_date"],
            "short_name": row["short_name"],
            "ncit_code": row["ncit_code"],
            "synonyms": split_semicolons(row["synonyms"]),
            "result_scales": split_semicolons(row["result_scales"]),
            "definition": row["definition"],
            "system": row["system"] or None,
            "system_name": row["system_name"] or None,
            "code": row["code"] or None,
            "embedding": vectors.get("embedding"),
            "embedding_no_def": vectors.get("embedding_no_def"),
        }
    return list(bcs.values())


def build_data_element_concepts(
    bc_rows: list[dict], embeddings_by_dec: dict[str, list[float]]
) -> list[dict]:
    decs = {}
    for row in bc_rows:
        dec_id = row["dec_id"]
        if dec_id and dec_id not in decs:
            decs[dec_id] = {
                "uid": dec_id,
                "ncit_dec_code": row["ncit_dec_code"],
                "dec_label": row["dec_label"],
                "embedding": embeddings_by_dec.get(dec_id),
            }
    return list(decs.values())


def build_bc_dec_links(bc_rows: list[dict]) -> list[dict]:
    links = {}
    for row in bc_rows:
        if not (row["bc_id"] and row["dec_id"]):
            continue
        key = (row["bc_id"], row["dec_id"])
        link = links.setdefault(
            key,
            {
                "bc_uid": row["bc_id"],
                "dec_uid": row["dec_id"],
                "data_type": row["data_type"] or None,
                "example_set": [],
            },
        )
        for example in split_semicolons(row["example_set"]):
            if example not in link["example_set"]:
                link["example_set"].append(example)
    return list(links.values())


def build_bc_category_links(bc_rows: list[dict]) -> list[dict]:
    links = {}
    for row in bc_rows:
        for category in split_semicolons(row["bc_categories"]):
            links[(row["bc_id"], category)] = {
                "bc_uid": row["bc_id"],
                "category_uid": category,
            }
    return list(links.values())


def build_hierarchy(hierarchy_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (child->parent pairs, bc hierarchy levels)."""
    pairs, levels = {}, []
    for row in hierarchy_rows:
        bc_id = row["bc_id"]
        if not bc_id:
            continue
        if row.get("bc_hierarchy_level", "").isdigit():
            levels.append({"uid": bc_id, "level": int(row["bc_hierarchy_level"])})
        ids = parse_hierarchy_string(row["bc_hierarchy_full"])
        if len(ids) >= 2 and ids[-1] == bc_id:
            pairs[(bc_id, ids[-2])] = {"child_uid": bc_id, "parent_uid": ids[-2]}
    return list(pairs.values()), levels


def read_embeddings(
    file_path: str, key_column: str, vector_columns: list[str]
) -> dict[str, dict]:
    """Map key -> {vector column -> decoded vector} for one embeddings file."""
    result = {}
    for row in read_csv(file_path):
        key = row[key_column]
        if key:
            result[key] = {col: decode_embedding(row[col]) for col in vector_columns}
    return result


# --------------------------------------------------------------------------
# Writing to Neo4j
# --------------------------------------------------------------------------


def create_indexes(session):
    queries = [
        f"CREATE CONSTRAINT {name} IF NOT EXISTS FOR (n:{label}) REQUIRE n.uid IS UNIQUE"
        for name, label in UNIQUE_CONSTRAINTS
    ]
    queries += [
        f"CREATE FULLTEXT INDEX {name} IF NOT EXISTS FOR (n:{label}) ON EACH [n.{prop}]"
        for name, label, prop in FULLTEXT_INDEXES
    ]
    queries += [
        f"CREATE VECTOR INDEX {name} IF NOT EXISTS FOR (n:{label}) ON (n.{prop}) "
        f"OPTIONS {{indexConfig: {{`vector.dimensions`: {EMBEDDING_DIMENSIONS}, "
        f"`vector.similarity_function`: 'cosine'}}}}"
        for name, label, prop in VECTOR_INDEXES
    ]
    # A vector index built for another model size would silently skip every
    # vector we write, and IF NOT EXISTS would keep it: drop it first.
    ours = {name for name, _, _ in VECTOR_INDEXES}
    for record in session.run(
        "SHOW VECTOR INDEXES YIELD name, options "
        "RETURN name, options.indexConfig.`vector.dimensions` AS dimensions"
    ):
        if record["name"] in ours and record["dimensions"] != EMBEDDING_DIMENSIONS:
            print(
                f"==  * dropping {record['name']} "
                f"({record['dimensions']} -> {EMBEDDING_DIMENSIONS} dimensions)"
            )
            session.run(f"DROP INDEX {record['name']}").consume()
    # Schema changes cannot share a transaction with each other or with data writes.
    for query in queries:
        session.run(query).consume()
    session.run("CALL db.awaitIndexes(300)").consume()


def run_batched(session, query: str, rows: list[dict], label: str) -> int:
    total = 0
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        total += session.execute_write(
            lambda tx, b=batch: tx.run(query, rows=b).single()["count"]
        )
    print(f"==  * {label}: {total} of {len(rows)}")
    return total


CLEAR_BC_PACKAGE_LINKS = """
UNWIND $rows AS row
MATCH (b:BC {uid: row.uid})-[r:HAS_PARENT|HAS_CATEGORY|HAS_DATA_ELEMENT]->()
DELETE r
RETURN count(r) AS count
"""

MERGE_CATEGORIES = """
UNWIND $rows AS row
MERGE (c:BCCategory {uid: row.uid})
RETURN count(c) AS count
"""

MERGE_DECS = """
UNWIND $rows AS row
MERGE (d:BCDataElementConcept {uid: row.uid})
SET d.ncit_dec_code = row.ncit_dec_code,
    d.dec_label = row.dec_label,
    d.embedding = row.embedding
REMOVE d.data_type, d.example_set
RETURN count(d) AS count
"""

MERGE_BCS = """
UNWIND $rows AS row
MERGE (b:BC {uid: row.uid})
SET b.package_date = row.package_date,
    b.short_name = row.short_name,
    b.ncit_code = row.ncit_code,
    b.synonyms = row.synonyms,
    b.result_scales = row.result_scales,
    b.definition = row.definition,
    b.system = row.system,
    b.system_name = row.system_name,
    b.code = row.code,
    b.embedding = row.embedding,
    b.embedding_no_def = row.embedding_no_def
RETURN count(b) AS count
"""

MERGE_BC_CATEGORY_LINKS = """
UNWIND $rows AS row
MATCH (b:BC {uid: row.bc_uid})
MATCH (c:BCCategory {uid: row.category_uid})
MERGE (b)-[:HAS_CATEGORY]->(c)
RETURN count(*) AS count
"""

MERGE_BC_DEC_LINKS = """
UNWIND $rows AS row
MATCH (b:BC {uid: row.bc_uid})
MATCH (d:BCDataElementConcept {uid: row.dec_uid})
MERGE (b)-[r:HAS_DATA_ELEMENT]->(d)
SET r.data_type = row.data_type,
    r.example_set = row.example_set
RETURN count(r) AS count
"""

MERGE_HIERARCHY = """
UNWIND $rows AS row
MATCH (child:BC {uid: row.child_uid})
MATCH (parent:BC {uid: row.parent_uid})
MERGE (child)-[:HAS_PARENT]->(parent)
RETURN count(*) AS count
"""

SET_HIERARCHY_LEVELS = """
UNWIND $rows AS row
MATCH (b:BC {uid: row.uid})
SET b.hierarchy_level = row.level
RETURN count(b) AS count
"""

SET_ACTIVITY_INSTANCE_EMBEDDINGS = """
UNWIND $rows AS row
MATCH (a:ActivityInstanceValue {topic_code: row.key})
SET a.embedding = row.embedding,
    a.embedding_no_def = row.embedding_no_def
RETURN count(a) AS count
"""

SET_ACTIVITY_EMBEDDINGS = """
UNWIND $rows AS row
MATCH (a:ActivityValue {name: row.key})
SET a.embedding = row.embedding
RETURN count(a) AS count
"""

SET_ACTIVITY_ITEM_CLASS_EMBEDDINGS = """
UNWIND $rows AS row
MATCH (a:ActivityItemClassValue {name: row.key})
SET a.embedding = row.embedding
RETURN count(a) AS count
"""


def osb_embedding_rows(
    file_path: str, key_column: str, vector_columns: list[str]
) -> list[dict]:
    return [
        {"key": key, **vectors}
        for key, vectors in read_embeddings(
            file_path, key_column, vector_columns
        ).items()
    ]


def import_cdisc_bcs(author_id: str, package_dir: str | None = None):
    package_dir = package_dir or CDISC_BCS_DIR
    embeddings_dir = path.join(package_dir, EMBEDDINGS_SUBDIR)
    start_time = time.time()

    print("============================================")
    print("== Importing CDISC Biomedical Concepts")
    print(f"== Database: {NEO4J_MDR_DATABASE}")
    print(f"== Package directory: {package_dir}")
    print(f"== Author: {author_id}")
    print("============================================")

    # Read and validate everything before touching the database.
    bc_rows = read_csv(path.join(package_dir, "biomedical_concepts.csv"))
    categories = build_categories(read_csv(path.join(package_dir, "categories.csv")))
    hierarchy_pairs, hierarchy_levels = build_hierarchy(
        read_csv(path.join(package_dir, "hierarchy.csv"))
    )
    bc_embeddings = read_embeddings(
        path.join(embeddings_dir, "biomedical_concepts.csv"),
        "bc_id",
        ["embedding", "embedding_no_def"],
    )
    dec_embeddings = {
        key: vectors["embedding"]
        for key, vectors in read_embeddings(
            path.join(embeddings_dir, "data_element_concepts.csv"),
            "dec_id",
            ["embedding"],
        ).items()
    }
    bcs = build_biomedical_concepts(bc_rows, bc_embeddings)
    decs = build_data_element_concepts(bc_rows, dec_embeddings)
    bc_dec_links = build_bc_dec_links(bc_rows)
    bc_category_links = build_bc_category_links(bc_rows)
    activity_instance_rows = osb_embedding_rows(
        path.join(embeddings_dir, "osb_activity_instances.csv"),
        "topic_code",
        ["embedding", "embedding_no_def"],
    )
    activity_rows = osb_embedding_rows(
        path.join(embeddings_dir, "osb_activities.csv"), "name", ["embedding"]
    )
    activity_item_class_rows = osb_embedding_rows(
        path.join(embeddings_dir, "osb_activity_item_classes.csv"),
        "activity_item_class",
        ["embedding"],
    )

    # Optional, so a package from before COSMoS shipped specializations still loads.
    specializations_file = path.join(package_dir, "dataset_specializations.csv")
    specialization_rows = (
        read_csv(specializations_file) if path.exists(specializations_file) else []
    )
    specialization_embeddings_file = path.join(
        embeddings_dir, "dataset_specializations.csv"
    )
    specialization_embeddings = (
        {
            key: vectors["embedding"]
            for key, vectors in read_embeddings(
                specialization_embeddings_file, "vlm_group_id", ["embedding"]
            ).items()
        }
        if path.exists(specialization_embeddings_file)
        else {}
    )

    missing = [bc["uid"] for bc in bcs if bc["embedding"] is None]
    if missing:
        print(
            f"==  ! {len(missing)} BCs have no precomputed embedding "
            f"(e.g. {missing[:5]}); run compute_cdisc_bc_embeddings to fill them"
        )

    driver = get_mdr_neo4j_driver()
    try:
        with driver.session(database=NEO4J_MDR_DATABASE) as session:
            print("== Creating constraints and indexes")
            create_indexes(session)

            print("== Loading Biomedical Concepts")
            run_batched(session, MERGE_CATEGORIES, categories, "BCCategory nodes")
            run_batched(session, MERGE_DECS, decs, "BCDataElementConcept nodes")
            run_batched(session, MERGE_BCS, bcs, "BC nodes")
            run_batched(
                session,
                CLEAR_BC_PACKAGE_LINKS,
                [{"uid": bc["uid"]} for bc in bcs],
                "previous BC links cleared",
            )
            run_batched(
                session, MERGE_BC_CATEGORY_LINKS, bc_category_links, "HAS_CATEGORY"
            )
            run_batched(session, MERGE_BC_DEC_LINKS, bc_dec_links, "HAS_DATA_ELEMENT")
            run_batched(session, MERGE_HIERARCHY, hierarchy_pairs, "HAS_PARENT")
            run_batched(
                session, SET_HIERARCHY_LEVELS, hierarchy_levels, "BC hierarchy levels"
            )

            if specialization_rows:
                print("== Loading SDTM Dataset Specializations")
                resolved = dss.load_dataset_specializations(
                    session, specialization_rows, run_batched, specialization_embeddings
                )
                print("== Specialization links resolved against the MDR database:")
                for kind, (found, wanted) in resolved.items():
                    share = f"{100 * found / wanted:.1f}%" if wanted else "-"
                    print(f"==    {kind:<20} {found:>6} of {wanted:>6}  {share}")
            else:
                print("== No dataset_specializations.csv: skipping specializations")

            print("== Loading OSB library embeddings (existing nodes only)")
            run_batched(
                session,
                SET_ACTIVITY_INSTANCE_EMBEDDINGS,
                activity_instance_rows,
                "ActivityInstanceValue nodes matched by topic_code",
            )
            run_batched(
                session,
                SET_ACTIVITY_EMBEDDINGS,
                activity_rows,
                "ActivityValue nodes matched by name",
            )
            run_batched(
                session,
                SET_ACTIVITY_ITEM_CLASS_EMBEDDINGS,
                activity_item_class_rows,
                "ActivityItemClassValue nodes matched by name",
            )
    finally:
        driver.close()

    print("============================================")
    print(f"== CDISC BC import done in {round(time.time() - start_time, 1)} s")
    print("============================================")


if __name__ == "__main__":
    AUTHOR_ID = get_author_id(1, "CDISC_BC_IMPORT")
    PACKAGE_DIR = sys.argv[2] if len(sys.argv) > 2 else None
    import_cdisc_bcs(AUTHOR_ID, PACKAGE_DIR)
