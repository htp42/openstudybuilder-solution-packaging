import pytest

from src.scripts.import_scripts.cdisc_bc import load_cdisc_bcs as loader
from src.scripts.import_scripts.cdisc_bc.embeddings import (
    EMBEDDING_DIMENSIONS,
    bc_text,
    decode_embedding,
    encode_embedding,
)

PACKAGE_DIR = "src/container_booting/packages/cdisc_bcs"


def bc_row(bc_id, dec_id="", **overrides):
    row = {
        "package_date": "2025-07-01",
        "short_name": f"BC {bc_id}",
        "bc_id": bc_id,
        "ncit_code": bc_id,
        "parent_bc_id": "",
        "bc_categories": "",
        "synonyms": "",
        "result_scales": "",
        "definition": "",
        "system": "",
        "system_name": "",
        "code": "",
        "dec_id": dec_id,
        "ncit_dec_code": dec_id,
        "dec_label": f"DEC {dec_id}",
        "data_type": "",
        "example_set": "",
    }
    row.update(overrides)
    return row


def test_embedding_round_trips_exactly_at_float32():
    vector = [i / 7 for i in range(EMBEDDING_DIMENSIONS)]
    decoded = decode_embedding(encode_embedding(vector))
    assert decoded == pytest.approx(vector, rel=1e-6)
    assert decode_embedding(encode_embedding(decoded)) == decoded
    assert decode_embedding("") is None


def test_embedding_rejects_wrong_dimension():
    with pytest.raises(ValueError):
        encode_embedding([0.0] * 3)


def test_bc_text_matches_original_recipe():
    assert bc_text("Albumin", "ALB; Microalbumin;", "A protein.", True) == (
        "Albumin ALB Microalbumin A protein."
    )
    assert bc_text("Albumin", "ALB", "A protein.", False) == "Albumin ALB"


def test_parse_hierarchy_string_takes_last_parenthesised_id():
    assert loader.parse_hierarchy_string(
        "Clinical or Research Assessment Question (C91102); "
        "Glucose (Fasting) Measurement (C12345)"
    ) == ["C91102", "C12345"]
    assert loader.parse_hierarchy_string("") == []


def test_data_type_and_examples_belong_to_the_bc_dec_link():
    rows = [
        bc_row("C1", "C70856", data_type="decimal", example_set="1.5"),
        bc_row("C2", "C70856", data_type="string", example_set="N;Y"),
        bc_row("C3"),
    ]
    decs = loader.build_data_element_concepts(rows, {})
    assert [d["uid"] for d in decs] == ["C70856"]
    assert "data_type" not in decs[0]

    links = {l["bc_uid"]: l for l in loader.build_bc_dec_links(rows)}
    assert links["C1"]["data_type"] == "decimal"
    assert links["C2"]["data_type"] == "string"
    assert links["C2"]["example_set"] == ["N", "Y"]
    assert "C3" not in links


def test_hierarchy_links_child_to_immediate_parent():
    pairs, levels = loader.build_hierarchy(
        [
            {
                "bc_id": "C3",
                "bc_hierarchy_level": "2",
                "bc_hierarchy_full": "A (C1); B (C2); C (C3)",
            },
            {"bc_id": "C1", "bc_hierarchy_level": "0", "bc_hierarchy_full": "A (C1)"},
        ]
    )
    assert pairs == [{"child_uid": "C3", "parent_uid": "C2"}]
    assert {"uid": "C1", "level": 0} in levels


# --- integrity of the committed package --------------------------------------


@pytest.fixture(scope="module")
def package():
    bc_rows = loader.read_csv(f"{PACKAGE_DIR}/biomedical_concepts.csv")
    return {
        "bc_rows": bc_rows,
        "bc_ids": {r["bc_id"] for r in bc_rows},
        "dec_ids": {r["dec_id"] for r in bc_rows if r["dec_id"]},
        "categories": {
            c["uid"]
            for c in loader.build_categories(
                loader.read_csv(f"{PACKAGE_DIR}/categories.csv")
            )
        },
        "hierarchy": loader.build_hierarchy(
            loader.read_csv(f"{PACKAGE_DIR}/hierarchy.csv")
        ),
    }


def test_package_every_bc_and_dec_has_embeddings(package):
    bc_vectors = loader.read_embeddings(
        f"{PACKAGE_DIR}/embeddings/biomedical_concepts.csv",
        "bc_id",
        ["embedding", "embedding_no_def"],
    )
    dec_vectors = loader.read_embeddings(
        f"{PACKAGE_DIR}/embeddings/data_element_concepts.csv", "dec_id", ["embedding"]
    )
    assert set(bc_vectors) == package["bc_ids"]
    assert set(dec_vectors) == package["dec_ids"]
    for vectors in [*bc_vectors.values(), *dec_vectors.values()]:
        for vector in vectors.values():
            assert vector is not None and len(vector) == EMBEDDING_DIMENSIONS


def test_package_references_resolve(package):
    linked = {
        l["category_uid"] for l in loader.build_bc_category_links(package["bc_rows"])
    }
    assert linked <= package["categories"]
    pairs, _ = package["hierarchy"]
    assert pairs, "hierarchy.csv produced no parent links"
    assert {p["parent_uid"] for p in pairs} <= package["bc_ids"]
    assert {p["child_uid"] for p in pairs} <= package["bc_ids"]


@pytest.mark.parametrize(
    "file_name,key,columns",
    [
        ("osb_activity_instances.csv", "topic_code", ["embedding", "embedding_no_def"]),
        ("osb_activities.csv", "name", ["embedding"]),
        ("osb_activity_item_classes.csv", "activity_item_class", ["embedding"]),
    ],
)
def test_package_osb_embedding_files_decode(file_name, key, columns):
    rows = loader.osb_embedding_rows(
        f"{PACKAGE_DIR}/embeddings/{file_name}", key, columns
    )
    assert rows
    assert all(len(r[c]) == EMBEDDING_DIMENSIONS for r in rows for c in columns)


def test_package_dataset_specializations_reference_the_bc_package(package):
    rows = loader.read_csv(f"{PACKAGE_DIR}/dataset_specializations.csv")
    assert rows
    assert {r["bc_id"] for r in rows} <= package["bc_ids"]
    assert {r["dec_id"] for r in rows if r["dec_id"]} <= package["dec_ids"]
    # vlm_group_id identifies a specialization: one BC, domain and SDTMIG range.
    owners = {}
    for r in rows:
        owner = (r["bc_id"], r["domain"], r["sdtmig_start_version"])
        assert owners.setdefault(r["vlm_group_id"], owner) == owner
    variables = [(r["vlm_group_id"], r["sdtm_variable"]) for r in rows]
    assert len(variables) == len(set(variables))


def test_package_records_its_cosmos_commit():
    import json

    with open(f"{PACKAGE_DIR}/cosmos_source.json", encoding="utf-8") as f:
        source = json.load(f)
    assert len(source["commit"]) == 40
    assert {
        "biomedical_concepts.csv",
        "hierarchy.csv",
        "dataset_specializations.csv",
    } <= set(source["files"])
