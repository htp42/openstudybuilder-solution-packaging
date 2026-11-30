# CDISC Biomedical Concepts package

CDISC Biomedical Concepts (BCs) with their Data Element Concepts (DECs), plus
precomputed embeddings for the BCs and for part of the OSB activity library, so
the two can be compared by meaning rather than by name.

Loaded by `uv run poe import_cdisc_bcs_into_mdr` (from `import_standards/`), and
into the `extended` database image by `db/Dockerfile` when `IMPORT_CDISC_BCS=true`.
Run it after the sponsor data import: the OSB-side embeddings only attach to
nodes that already exist.

## Files

| File | Content |
|---|---|
| `biomedical_concepts.csv` | One row per BC × DEC (a BC with no DEC has one row with an empty `dec_id`). Same columns as the CDISC COSMoS BC export, packages 2024-12-17 to 2025-11-18. |
| `categories.csv` | Every BC category used in `bc_categories`. |
| `hierarchy.csv` | One row per BC, with its full path to the root in `bc_hierarchy_full` and its depth in `bc_hierarchy_level`. |
| `embeddings/biomedical_concepts.csv` | `bc_id` → `embedding` (short name, synonyms and definition) and `embedding_no_def` (short name and synonyms). |
| `embeddings/data_element_concepts.csv` | `dec_id` → `embedding` of the DEC label. |
| `embeddings/osb_activity_instances.csv` | `topic_code` → `embedding` (name and definition) and `embedding_no_def` (name). |
| `embeddings/osb_activities.csv` | Activity `name` → `embedding`. |
| `embeddings/osb_activity_item_classes.csv` | Activity item class `name` → `embedding` of its display label. |

The vectors come from `NeuML/pubmedbert-base-embeddings-matryoshka`, truncated
to its first 256 dimensions and L2-normalised, with cosine vector indexes. This
is the model and size OpenStudyBuilder uses for its own semantic search, so BC
and library vectors are comparable. Each vector is stored as base64 of 256
little-endian float32s. The exact text behind each vector is defined in
`src/scripts/import_scripts/cdisc_bc/embeddings.py`.

The `osb_*` files were computed from the activity library of the `extended`
database image. Nodes they do not cover (another sponsor library, or values
edited after the load) are left without an embedding.

## Regenerating the embeddings

```shell
uv run poe compute_cdisc_bc_embeddings                         # fill missing vectors only
uv run poe compute_cdisc_bc_embeddings --all                   # recompute everything
uv run poe compute_cdisc_bc_embeddings --refresh-osb-from-db   # rebuild osb_* from the MDR DB in .env
```

This pulls sentence-transformers and torch into a temporary environment, and
downloads the model on first use. Nothing it needs is in `uv.lock` or the image.

## Resulting graph

```
(:BC {uid, short_name, ncit_code, synonyms[], result_scales[], definition,
      package_date, system, system_name, code, hierarchy_level,
      embedding, embedding_no_def})
(:BC)-[:HAS_PARENT]->(:BC)
(:BC)-[:HAS_CATEGORY]->(:BCCategory {uid})
(:BC)-[:HAS_DATA_ELEMENT {data_type, example_set[]}]->(:BCDataElementConcept {uid, ncit_dec_code, dec_label, embedding})
```

`data_type` and `example_set` sit on the relationship because they describe how a
given BC uses a DEC: C70856 "Observation Result" is a decimal for one BC and a
string for another.

The BC nodes are unversioned and invisible to the API. They are reference data
for exploring how CDISC BCs line up with the OSB activity library, not library
items.

The load is additive: re-running it is safe, but BCs, links or categories that
a newer package drops are not removed.

A `--build-context cdiscdata=…` override of the CDISC packages in `db/Dockerfile`
replaces this directory along with the rest of `packages/`.

## Example: candidate BCs for an activity instance

```cypher
MATCH (ai:ActivityInstanceValue {topic_code: 'ALBUMIN_SERUM'})
CALL db.index.vector.queryNodes('bc_embedding_vector', 10, ai.embedding)
YIELD node AS bc, score
RETURN bc.uid, bc.short_name, round(score, 3) AS score
ORDER BY score DESC
```
