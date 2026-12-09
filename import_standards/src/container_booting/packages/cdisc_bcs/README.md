# CDISC Biomedical Concepts package

CDISC Biomedical Concepts (BCs) with their Data Element Concepts (DECs), plus
precomputed embeddings for the BCs and for part of the OSB activity library, so
the two can be compared by meaning rather than by name.

Loaded by `uv run poe import_cdisc_bcs_into_mdr` (from `import_standards/`), and
into the `extended` database image by `db/Dockerfile` when `IMPORT_CDISC_BCS=true`.
That image also runs the mapping (`map_cdisc_bcs`), stores the conformance check
(`check_cdisc_bc_conformance --write`) and imports the review dashboard, so its
suggestions are there to review from the start.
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
| `embeddings/dataset_specializations.csv` | `vlm_group_id` → `embedding` of the specialization name, which often names the specimen ("Creatinine Concentration in Urine"). |
| `embeddings/osb_activity_instances.csv` | `topic_code` → `embedding` (name and definition) and `embedding_no_def` (name). |
| `embeddings/osb_activities.csv` | Activity `name` → `embedding`. |
| `embeddings/osb_activity_item_classes.csv` | Activity item class `name` → `embedding` of its display label. |

The vectors come from `NeuML/pubmedbert-base-embeddings-matryoshka`, truncated
to its first 256 dimensions and L2-normalised, with cosine vector indexes. This
is the model and size OpenStudyBuilder uses for its own semantic search, so BC
and library vectors are comparable. Each vector is stored as base64 of 256
little-endian float32s. The exact text behind each vector is defined in
`src/scripts/import_scripts/cdisc_bc/embeddings.py`.

The model maps many single-token texts to the same point: "Leukocytes", "Sex",
"Race" and "Height" have a cosine of 1.000 to each other, at 768 dimensions too
and on older library versions. A single-token text is therefore embedded as
"Leukocytes (Leukocytes)", which separates it without adding meaning. Anything
that embeds a query to compare with these vectors must do the same
(`model_input` in `embeddings.py`). OpenStudyBuilder's own semantic search will
meet the same behaviour if it embeds bare names.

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

## Mapping the OSB library

`uv run poe map_cdisc_bcs` suggests, for every activity instance, up to three
specializations, and for every activity a BC. It writes them on the root nodes,
so they survive new versions:

```
(:ActivityInstanceRoot)-[:MAPS_TO_DATASET_SPECIALIZATION {method, score, rank, status,
     signal_domain, signal_specimen, signal_units, signal_result,
     similarity_bc, similarity_specialization, mapped_at, mapped_by}]->(:DatasetSpecialization)
(:ActivityRoot)-[:MAPS_TO_BC {method, score, rank, status, ...}]->(:BC)
```

- **code**: the instance's test code CT term is the BC (CDISC uses the test's
  NCIt code as BC id). Its specializations are ranked by four signals: SDTM
  domain, specimen (read from the topic code and name, since OSB items do not
  carry a value for it; `UR` counts as urine), unit terms, and result type.
  Only numeric against non-numeric is a conflict: CDISC types coded results
  such as the urine presence tests (`...PRES`) as free text without codelist.
- **embedding**, for the rest: the mean of the cosine to the BC name and to the
  specialization name, plus the same signals, kept from `--threshold` (0.75).
- An activity takes the BC most of its instances map to (`method: instances`),
  else its nearest BC by name.

Every suggestion has `status: 'suggested'`. Set it to `confirmed` or `rejected`
to review it: a re-run replaces only suggestions and never touches or
duplicates a reviewed relationship. `--dry-run` writes only the review CSV
under `reports/`.

### Quality (extended image, COSMoS 41fdf29)

`uv run poe evaluate_cdisc_bc_mapping` hides the test code of the 90 instances
whose code identifies their BC and asks the embedding stage to find it again.
For 58 of them the code also singles out one specialization.

| | top 1 | top 3 | top 10 |
|---|---|---|---|
| Right BC, name similarity only (mean, no signals) | 82% | 96% | 98% |
| Right BC, default (mean + signals) | 88% | 98% | 98% |
| Right specialization, name similarity only | 66% | 91% | 100% |
| Right specialization, default | 83% | 100% | 100% |

The specimen signal is worth 14 points on the specialization (69% without it);
it also helped pick the 58 ground-truth specializations, so that gain is
partly circular. The misses are siblings: total vs direct bilirubin, HbA1c vs
the HbA1c/haemoglobin ratio, concentration vs presence in urine. They score
as high as the right answers, so no threshold removes them: review the top 3.

Of the 213 instances, 91 have a CDISC test code and 90 of those codes are a
BC (indirect bilirubin, C64483, has no BC). The code stage maps 88: Height
(C25347) and Weight (C25208) have no specialization of their own, only their
children Body Height and Body Weight do, and the code stage does not walk down
to children. The embedding stage finds both.

So 125 instances go to the embedding stage (mostly sponsor adjudication items
in FA and ZA). A hand review of their rank-1 suggestion:

| rank-1 score | instances | right |
|---|---|---|
| from 0.85 | 6 | 5 (the miss: cause of death → secondary cause, primary at rank 2) |
| 0.75 to 0.85 | 10 | 7 (misses: indirect bilirubin → urine bilirubin, undetermined death reason → secondary cause; "other symptom" → the generic Symptom) |
| 0.65 to 0.75 | 18 | 2 (alcohol consumption, MRI); 2 more only reach the generic Symptom |
| below 0.65 | 91 | about 1 (CT scan, 0.63) |

At the 0.75 threshold that keeps 16 suggestions, 12 of them right. Most of the
rest have no CDISC counterpart, so an empty answer is the right one for them.

## Checking instances against their specialization

`uv run poe check_cdisc_bc_conformance` takes each instance's
confirmed mapping, else its rank-1 suggestion, and compares its activity items
with the specialization's variables on their shared SDTM variable class
(`ActivityItemClassRoot-[:MAPS_VARIABLE_CLASS]->VariableClass<-[:IS_VARIABLE_CLASS]-DatasetSpecializationVariable`).
Timing and derived variables are skipped. Each variable gets a status:

| status | meaning |
|---|---|
| conforms | the item is there and its value agrees, or there is no value to compare |
| not_set | the item is there without a value, while CDISC assigns one or lists the allowed ones: CDISC could fill it in |
| sponsor_value | the instance uses its own value where CDISC suggests one outside controlled terminology (`--CAT`: CHEMISTRY vs BIOCHEMISTRY) |
| differs | the value is not the one CDISC assigns or allows, or the result is numeric on one side only |
| missing | a mandatory variable with no item, although the instance's class (or a parent) allows one |
| not_modelled | a mandatory variable no item class of the instance's class maps to |
| extra | an item whose variable class the specialization does not define |

The report goes to `reports/cdisc_bc_conformance_<timestamp>.csv`, one row per
instance and variable. With `--write`, the check also runs on every candidate
(not only the one that counts) and stores its result on each
`MAPS_TO_DATASET_SPECIALIZATION`, as parallel lists the dashboard unwinds:
`conformance_variables`, `_classes`, `_statuses`, `_expected`, `_actual`, plus
`conformance_issues` (differs + missing + not_modelled) and
`conformance_checked_at`.

On the extended image (104 mapped instances), 37 of the 88 code mappings and 3
of the 16 embedding mappings have no `differs`, `missing` or `not_modelled`.
What the rest show:

- **Standard units** (23 `differs`): CDISC assigns SI units (ukat/L, nmol/L,
  g/L) where the library uses conventional ones (U/L, mg/L, g/dL).
- **Specimen** (28 `missing`, 52 `not_set`): CDISC makes `--SPEC` mandatory;
  the library has the item on some instances, never with a value.
- **Original units and LOINC** (72 and 24 `not_set`): CDISC lists the allowed
  units or LOINC code the library could offer.
- **Wrong mappings**: a `--TESTCD` that differs on an embedding mapping means
  the name led somewhere the instance's own test code does not (BILIND, the
  indirect bilirubin, went to urine bilirubin). A result type that differs
  flags a wrong sibling: this is how the urine dipstick tests, first mapped to
  the numeric "Concentration in Urine" specializations, were found. pH and
  urobilinogen in urine remain: the library records them as categoric, and
  COSMoS has only a numeric specialization for them.
- **COSMoS data issue**: `UROBILURINPRES` ("Urobilinogen Presence in Urine")
  specializes the Nitrite BC (C64810), with LBTESTCD NITRITE.

## Reviewing in NeoDash

The "CDISC Biomedical Concepts Mapping" dashboard
(`db/neodash/cdisc_bc_reports/cdisc_bc_mapping.json`) needs the three steps
above, with `check_cdisc_bc_conformance --write`; the `extended` image comes
with all of it. Its pages:

- **Overview**: counts, instances by mapping method and status, the check
  result by variable class, and the most frequent differences.
- **Review instances**: click an instance to see its candidate
  specializations (with their signals), the check against the one shown, and
  that specialization's variables with the OSB item classes that could carry
  them. Two forms confirm or reject the mapping shown, or map the instance to
  any other specialization (`method: manual`, confirmed). Both stamp
  `reviewed_at` and `reviewed_by: 'NeoDash'`.
- **Activities → BCs**: each activity's BC, its instances' specializations,
  and the same two forms for `MAPS_TO_BC`.
- **Mapping graph**: the mapping of one activity drawn at every level, left
  (OSB) to right (CDISC). One graph shows activity → BC and every instance →
  its candidate specializations → BC; click an instance and the other shows
  its items → the specialization's variables (through item class → variable
  class, coloured by the check) → the BC's data element concepts. The nodes
  are APOC virtual nodes built by the query, so nothing is written.
- **Browse CDISC BCs**: category → BCs → their specializations and data
  element concepts, with what the OSB library already maps to each: the
  library CDISC would give when starting from an empty one.

The forms write, so the NeoDash user needs write access. A mapping made in the
dashboard has no check result until the check runs again with `--write`.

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
