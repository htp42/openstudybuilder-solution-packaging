"""
Compute the embeddings committed next to the CDISC BC package.

This is an authoring-time step, not part of the load: it needs
sentence-transformers (and torch with it), which the image and the uv lock
deliberately do not carry. The poe task pulls them in ad hoc:

    uv run poe compute_cdisc_bc_embeddings [options]

By default only rows that have no vector yet are computed: new BCs or DECs in
biomedical_concepts.csv, or new rows in the OSB files. `--all` recomputes
everything (after changing the model or a text recipe in embeddings.py).

`--refresh-osb-from-db` first rewrites the three osb_*.csv files from the latest
ActivityInstance / Activity / ActivityItemClass values in the MDR database at
hand, keeping the vectors of rows whose text did not change. The committed OSB
files describe one particular sponsor library; refresh them when the library
you load the BCs next to is a different one.
"""

import argparse
import csv
import hashlib
import sys
from os import environ, path

from src.scripts.import_scripts.cdisc_bc.embeddings import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    EMBEDDINGS_SUBDIR,
    activity_instance_text,
    activity_item_class_text,
    activity_text,
    bc_text,
    dec_text,
    decode_embedding,
    encode_embedding,
    model_input,
    specialization_text,
)
from src.scripts.import_scripts.cdisc_bc.load_cdisc_bcs import CDISC_BCS_DIR, read_csv

csv.field_size_limit(sys.maxsize)

NEO4J_MDR_DATABASE = environ.get("NEO4J_MDR_DATABASE", "neo4j")

_model = None


def get_model():
    global _model
    if _model is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            sys.exit(
                "sentence-transformers is not installed. Run this through "
                "`uv run poe compute_cdisc_bc_embeddings`, which adds it."
            )
        print(f"== Loading embedding model {EMBEDDING_MODEL}")
        _model = SentenceTransformer(EMBEDDING_MODEL, truncate_dim=EMBEDDING_DIMENSIONS)
    return _model


def write_csv(file_path: str, fieldnames: list[str], rows: list[dict]):
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"==  * wrote {len(rows)} rows to {file_path}")


def fill(rows: list[dict], column: str, text_of, recompute_all: bool):
    """Compute `column` for rows that lack it (or all rows), in place."""
    todo = [r for r in rows if recompute_all or not r.get(column)]
    if not todo:
        return
    print(f"==  * computing {len(todo)} '{column}' vectors")
    model = get_model()
    texts = [text_of(r) for r in todo]
    texts = [model_input(t, len(model.tokenizer.tokenize(t))) for t in texts]
    vectors = model.encode(texts, show_progress_bar=True)
    for row, vector in zip(todo, vectors):
        # Normalise after the Matryoshka truncation, so dot product == cosine.
        norm = float((vector**2).sum()) ** 0.5 or 1.0
        row[column] = encode_embedding((vector / norm).tolist())


def existing(file_path: str, key: str) -> dict[str, dict]:
    if not path.exists(file_path):
        return {}
    return {r[key]: r for r in read_csv(file_path)}


def bc_text_hash(row: dict) -> str:
    texts = [
        bc_text(row["short_name"], row["synonyms"], row["definition"], flag)
        for flag in (True, False)
    ]
    return hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()[:16]


def compute_bc_side(package_dir: str, recompute_all: bool):
    bc_rows = read_csv(path.join(package_dir, "biomedical_concepts.csv"))
    out_dir = path.join(package_dir, EMBEDDINGS_SUBDIR)

    bc_file = path.join(out_dir, "biomedical_concepts.csv")
    previous = existing(bc_file, "bc_id")
    bcs, sources = [], {}
    for row in bc_rows:
        if row["bc_id"] and row["bc_id"] not in sources:
            sources[row["bc_id"]] = row
            digest = bc_text_hash(row)
            old = previous.get(row["bc_id"], {})
            # A newer COSMoS package may reword a BC: reuse its vectors only
            # when the text they were computed from is unchanged.
            unchanged = old.get("text_hash") == digest
            bcs.append(
                {
                    "bc_id": row["bc_id"],
                    "text_hash": digest,
                    "embedding": old.get("embedding", "") if unchanged else "",
                    "embedding_no_def": (
                        old.get("embedding_no_def", "") if unchanged else ""
                    ),
                }
            )

    def text(with_definition):
        def of(r):
            s = sources[r["bc_id"]]
            return bc_text(
                s["short_name"], s["synonyms"], s["definition"], with_definition
            )

        return of

    fill(bcs, "embedding", text(True), recompute_all)
    fill(bcs, "embedding_no_def", text(False), recompute_all)
    write_csv(bc_file, ["bc_id", "text_hash", "embedding", "embedding_no_def"], bcs)

    dec_file = path.join(out_dir, "data_element_concepts.csv")
    previous = existing(dec_file, "dec_id")
    decs, seen = [], set()
    for row in bc_rows:
        if row["dec_id"] and row["dec_id"] not in seen:
            seen.add(row["dec_id"])
            old = previous.get(row["dec_id"], {})
            unchanged = old.get("dec_label") == row["dec_label"]
            decs.append(
                {
                    "dec_id": row["dec_id"],
                    "dec_label": row["dec_label"],
                    "embedding": old.get("embedding", "") if unchanged else "",
                }
            )
    fill(
        decs,
        "embedding",
        lambda r: dec_text(r["dec_label"], r["dec_id"]),
        recompute_all,
    )
    write_csv(dec_file, ["dec_id", "dec_label", "embedding"], decs)

    # Specialization names often carry what the BC name does not - the specimen
    # ("Creatinine in Urine") - so they are embedded too, from the name alone.
    dss_path = path.join(package_dir, "dataset_specializations.csv")
    if path.exists(dss_path):
        dss_file = path.join(out_dir, "dataset_specializations.csv")
        previous = existing(dss_file, "vlm_group_id")
        specializations, seen = [], set()
        for row in read_csv(dss_path):
            uid = row["vlm_group_id"]
            if uid and uid not in seen:
                seen.add(uid)
                old = previous.get(uid, {})
                unchanged = old.get("short_name") == row["short_name"]
                specializations.append(
                    {
                        "vlm_group_id": uid,
                        "short_name": row["short_name"],
                        "embedding": old.get("embedding", "") if unchanged else "",
                    }
                )
        fill(
            specializations,
            "embedding",
            lambda r: specialization_text(r["short_name"]),
            recompute_all,
        )
        write_csv(
            dss_file, ["vlm_group_id", "short_name", "embedding"], specializations
        )


OSB_FILES = {
    "osb_activity_instances.csv": {
        "key": "topic_code",
        "text_columns": ["topic_code", "name", "definition"],
        "vectors": {
            "embedding": lambda r: activity_instance_text(
                r["name"], r["definition"], r["topic_code"], True
            ),
            "embedding_no_def": lambda r: activity_instance_text(
                r["name"], r["definition"], r["topic_code"], False
            ),
        },
        "query": """
            MATCH (:ActivityInstanceRoot)-[:LATEST]->(v:ActivityInstanceValue)
            WHERE v.topic_code IS NOT NULL
            RETURN DISTINCT v.topic_code AS topic_code, v.name AS name,
                   coalesce(v.definition, '') AS definition
            ORDER BY topic_code
        """,
    },
    "osb_activities.csv": {
        "key": "name",
        "text_columns": ["name"],
        "vectors": {"embedding": lambda r: activity_text(r["name"])},
        "query": """
            MATCH (:ActivityRoot)-[:LATEST]->(v:ActivityValue)
            RETURN DISTINCT v.name AS name ORDER BY name
        """,
    },
    "osb_activity_item_classes.csv": {
        "key": "activity_item_class",
        "text_columns": ["activity_item_class", "display_label", "nci_c_code"],
        "vectors": {
            "embedding": lambda r: activity_item_class_text(
                r["display_label"], r["activity_item_class"]
            )
        },
        "query": """
            MATCH (:ActivityItemClassRoot)-[:LATEST]->(v:ActivityItemClassValue)
            // The loader matches by name, so keep one row per name: a few
            // names are shared by item classes of different instance classes.
            WITH v.name AS activity_item_class,
                 min(coalesce(v.label, '')) AS display_label,
                 min(coalesce(v.nci_concept_id, '')) AS nci_c_code
            RETURN activity_item_class, display_label, nci_c_code
            ORDER BY activity_item_class
        """,
    },
}


def read_osb_rows_from_db(spec) -> list[dict]:
    from src.scripts.utils import get_mdr_neo4j_driver

    driver = get_mdr_neo4j_driver()
    try:
        records, _, _ = driver.execute_query(
            spec["query"], database_=NEO4J_MDR_DATABASE
        )
    finally:
        driver.close()
    return [
        {col: record[col] or "" for col in spec["text_columns"]} for record in records
    ]


def compute_osb_side(package_dir: str, recompute_all: bool, refresh_from_db: bool):
    for file_name, spec in OSB_FILES.items():
        file_path = path.join(package_dir, EMBEDDINGS_SUBDIR, file_name)
        previous = existing(file_path, spec["key"])
        if refresh_from_db:
            rows = read_osb_rows_from_db(spec)
            print(f"== {file_name}: {len(rows)} rows in the database")
            for row in rows:
                old = previous.get(row[spec["key"]])
                same_text = old and all(
                    old.get(c, "") == row[c] for c in spec["text_columns"]
                )
                for column in spec["vectors"]:
                    row[column] = old.get(column, "") if same_text else ""
        else:
            rows = list(previous.values())
        for column, text_of in spec["vectors"].items():
            fill(rows, column, text_of, recompute_all)
        write_csv(file_path, spec["text_columns"] + list(spec["vectors"]), rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("package_dir", nargs="?", default=CDISC_BCS_DIR)
    parser.add_argument("--all", action="store_true", help="recompute every vector")
    parser.add_argument(
        "--refresh-osb-from-db",
        action="store_true",
        help="rebuild the osb_*.csv files from the MDR database first",
    )
    parser.add_argument(
        "--skip-bcs", action="store_true", help="leave the BC-side files alone"
    )
    args = parser.parse_args()

    if not args.skip_bcs:
        compute_bc_side(args.package_dir, args.all)
    compute_osb_side(args.package_dir, args.all, args.refresh_osb_from_db)

    # Cheap self-check: everything written must decode at the model's size.
    for file_name in [
        "biomedical_concepts.csv",
        "data_element_concepts.csv",
        "dataset_specializations.csv",
        *OSB_FILES,
    ]:
        if not path.exists(path.join(args.package_dir, EMBEDDINGS_SUBDIR, file_name)):
            continue
        for row in read_csv(path.join(args.package_dir, EMBEDDINGS_SUBDIR, file_name)):
            for column in ("embedding", "embedding_no_def"):
                if row.get(column):
                    decode_embedding(row[column])


if __name__ == "__main__":
    main()
