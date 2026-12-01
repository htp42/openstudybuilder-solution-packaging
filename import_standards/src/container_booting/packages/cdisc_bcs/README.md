# CDISC Biomedical Concepts package

CDISC Biomedical Concepts (BCs) with their Data Element Concepts (DECs), plus
precomputed embeddings for the BCs and for part of the OSB activity library, so
the two can be compared by meaning rather than by name.

Loaded by `uv run poe import_cdisc_bcs_into_mdr` (from `import_standards/`), and
into the `extended` database image by `db/Dockerfile` when `IMPORT_CDISC_BCS=true`.
Run it after the sponsor data import: the OSB-side embeddings only attach to
nodes that already exist.

## Source

The CSVs come from [CDISC COSMoS](https://github.com/cdisc-org/COSMoS) `export/`,
pinned to one commit, which `cosmos_source.json` records along with a checksum
per file. COSMoS has no tags or releases, so the commit is the version. To move
to a newer COSMoS state:

```shell
uv run poe download_cosmos_package                  # latest main, or --ref <commit>
uv run poe compute_cdisc_bc_embeddings              # vectors for new or reworded BCs and DECs
uv run poe test                                     # package integrity checks
```

The `.xlsx` exports duplicate the CSVs and `export/archive` holds past packages;
neither is downloaded.

## Files

| File | Content |
|---|---|
| `biomedical_concepts.csv` | COSMoS `cdisc_biomedical_concepts_latest.csv`: one row per BC × DEC (a BC with no DEC has one row with an empty `dec_id`). |
| `hierarchy.csv` | COSMoS `cdisc_biomedical_concepts_hierarchy_latest.csv`: one row per BC, with its path to the root in `bc_hierarchy_full` and its depth in `bc_hierarchy_level`. |
| `dataset_specializations.csv` | COSMoS `cdisc_sdtm_dataset_specializations_latest.csv`: one row per SDTM variable of a dataset specialization (`vlm_group_id`). |
| `categories.csv` | Every BC category used in `bc_categories`, derived at download. |
| `cosmos_source.json` | COSMoS commit, date and file checksums. |
| `embeddings/biomedical_concepts.csv` | `bc_id` → `embedding` (short name, synonyms and definition) and `embedding_no_def` (short name and synonyms), with a hash of that text so a reworded BC gets a new vector. |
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
uv run poe compute_cdisc_bc_embeddings                         # new rows, or rows whose text changed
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

### SDTM Dataset Specializations

A dataset specialization (`SYSBP`, `CREATSERPL`, `CREATURIN`) represents a BC in
one SDTM domain: the CDISC counterpart of an OSB ActivityInstance. Its variables
are the counterparts of ActivityItems.

```
(:DatasetSpecialization {uid: vlm_group_id, short_name, domain, vlm_source,
                         sdtmig_start_version, sdtmig_end_version, package_date})
   -[:SPECIALIZES]->(:BC)
   -[:HAS_VARIABLE {order}]->(:DatasetSpecializationVariable {uid: "<vlm_group_id>.<sdtm_variable>",
        sdtm_variable, role, mandatory_variable, mandatory_value, value_list[],
        assigned_value, codelist, assigned_term, subset_codelist, data_type, length,
        origin_type, origin_source, comparator, vlm_target, ...})
        -[:REALIZES]->(:BCDataElementConcept)
        -[:IS_VARIABLE_CLASS]->(:VariableClass)          LBORRES -> --ORRES; AGE -> AGE
        -[:IS_DATASET_VARIABLE]->(:DatasetVariable)      LBORRES in the SDTMIG data model
        -[:HAS_CODELIST]->(:CTCodelistRoot)
        -[:HAS_ASSIGNED_TERM]->(:CTTermRoot)
        -[:ALLOWS_TERM {submission_value}]->(:CTTermRoot) value-list entries, looked up in the codelist
        -[:RELATES_TO {predicate, linking_phrase}]->(:DatasetSpecializationVariable)
```

The right-hand side nodes are the CT and data models already in the MDR database.
A code the database does not hold (newer CT, an SDTMIG domain that was not
imported) stays as a property, and the load prints how much resolved. Against
the `extended` image: DECs 100%, variable classes 99.7%, SDTMIG variables 98.9%
(the GI and HM domains are missing), codelists 99.9%, assigned terms 99.5%,
value-list terms 99.9%.

`IS_VARIABLE_CLASS` is the bridge to the OSB library: every ActivityItemClass
`MAPS_VARIABLE_CLASS` to the same nodes, so a specialization's variables line up
with an ActivityInstance's items without any stored mapping.

A load deletes and recreates the variables of every specialization in the
package, so a variable dropped by a newer COSMoS package disappears.

The BC nodes are unversioned and invisible to the API. They are reference data
for exploring how CDISC BCs line up with the OSB activity library, not library
items.

Re-running the load is safe. Every BC in the package has its outgoing
`HAS_PARENT`, `HAS_CATEGORY` and `HAS_DATA_ELEMENT` links replaced, so moving to a
newer package cannot leave a BC with two parents. Relationships into a BC, such as
mappings from the OSB library, are never touched. BCs that a newer package drops
are kept, with their old links.

A `--build-context cdiscdata=…` override of the CDISC packages in `db/Dockerfile`
replaces this directory along with the rest of `packages/`.

## Example: an OSB activity instance against a specialization

```cypher
// Item classes OSB would use for each SYSBP variable
MATCH (:DatasetSpecialization {uid: 'SYSBP'})-[h:HAS_VARIABLE]->(v)-[:IS_VARIABLE_CLASS]->(vc)
OPTIONAL MATCH (vc)<-[:MAPS_VARIABLE_CLASS]-(:ActivityItemClassRoot)-[:LATEST]->(aic)
RETURN h.order, v.sdtm_variable, v.mandatory_variable, vc.uid, collect(aic.name)
ORDER BY h.order
```

## Example: candidate BCs for an activity instance

```cypher
MATCH (ai:ActivityInstanceValue {topic_code: 'ALBUMIN_SERUM'})
CALL db.index.vector.queryNodes('bc_embedding_vector', 10, ai.embedding)
YIELD node AS bc, score
RETURN bc.uid, bc.short_name, round(score, 3) AS score
ORDER BY score DESC
```
