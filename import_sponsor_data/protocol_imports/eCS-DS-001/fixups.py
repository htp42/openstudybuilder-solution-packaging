"""Fix-ups for the eCS-DS-001 import, through the API.

Sets what the import tooling cannot carry on API 3.0.x. Every step reads the
target first and changes only what differs, so the script is safe to re-run.

  prepare  before the import: library content the dataset relies on
           - unit definitions in build_dataset.UNITS_TO_CREATE ("years"),
             copied from an existing unit
           - Objective Category and Endpoint Category terms the templates use.
             A term already in one category codelist is added to the other
             rather than duplicated.
           - sponsor CT terms the activity instances use
             (instances.TERMS_TO_CREATE), each one term in all its codelists
           - the sponsor codelists the CRFs use (crfs.CODELISTS), with their
             terms; a Sponsor term of the same name is reused
           - Data Supplier Type terms (build_dataset.DATA_SUPPLIER_TYPES)
  activities  after the study import, before the activity instance import:
           the activities of this dataset get is_data_collected (a new
           approved version where the importer left it False); OSB links
           instances only to activities that collect data
  finish   after the import: the study and its templates
           - study metadata the importer drops: trial types, indication,
             diagnosis group, expected participants, short title
           - key-criteria flag on every study criteria
           - SoA footnotes (build_dataset.FOOTNOTES): an instance of each
             footnote template, attached to its SoA rows, columns or epochs
           - categories on the objective, endpoint and criteria templates
           - the activity instances of instances.py on their study activities:
             they are created after the study, so the study activities still
             have an empty instance placeholder
           - study extras (also step "extras", for a study imported before
             they were added): visit windows and SoA cells added since the
             import, population strata, data suppliers (library and study,
             and on the activity instances they supply), CT package
             versions; age rules are part of the study metadata
           - then verify
  extras   only the study extras of finish, then verify
  version  after finish: lock the study as protocol version 1.0
           (build_dataset.VERSION_LOCK), unlock it and make the amendment of
           build_dataset.AMENDMENT, left in draft. Skipped once the study has a
           locked version; not part of "all".
  verify   read-only: the study holds every item exported/ lists, every
           endpoint is linked to an objective, every study activity
           instances.py defines instances for has them selected, and every
           CRF object of crfs/ is in the library with its activity instance
           links. Fails otherwise, since the importers only log the items the
           API rejects.
  all      prepare, activities and finish, in that order

Run from import_sponsor_data/ (settings come from import.env; variables
already set in the environment take precedence):
    uv run python protocol_imports/eCS-DS-001/fixups.py prepare|finish|extras|all [--dry-run]
"""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_env_file(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_env_file(HERE / "import.env")
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import build_dataset  # noqa: E402
import crfs  # noqa: E402
import instances  # noqa: E402

from importers.run_import_mockdatajson import MockdataJson  # noqa: E402
from importers.utils.metrics import Metrics  # noqa: E402

SPONSOR = build_dataset.SPONSOR
CATEGORY_CODELISTS = {
    "objective": "Objective Category",
    "endpoint": "Endpoint Category",
    "criteria": "Criteria Category",
}
TRIAL_TYPE_SUBMISSION_VALUE = "TTYPE"
# Study collections the import fills, each listed in exported/ under the same name.
STUDY_COLLECTIONS = [
    "study-epochs",
    "study-visits",
    "study-arms",
    "study-elements",
    "study-design-cells",
    "study-activities",
    "study-activity-schedules",
    "study-objectives",
    "study-endpoints",
    "study-criteria",
    "study-compounds",
]


def _filter(**fields):
    return {
        "filters": json.dumps({k: {"v": [v], "op": "eq"} for k, v in fields.items()})
    }


def _uids(items, key="term_uid"):
    return [item.get(key) or item.get("uid") for item in items or []]


class Fixups(MockdataJson):
    """Reuses the importer's lookups, including how it resolves (and, for
    numbers, creates) template parameter values."""

    logging_name = "fixups"

    def __init__(self, dry_run):
        super().__init__(metrics_inst=Metrics())
        self.dry_run = dry_run
        self.failures = 0

    # -- helpers -------------------------------------------------------------

    def get(self, path, **params):
        return self.api.get_all_from_api(path, params=params or None) or []

    def change(self, description, action):
        """Run a write, or only describe it in a dry run."""
        if self.dry_run:
            print(f"  would {description}")
            return None
        result = action()
        if result in (None, False):
            print(f"  FAILED to {description} (see the log above)")
            self.failures += 1
        else:
            print(f"  {description}")
        return result

    def post(self, path, body):
        return self.api.simple_post_to_api(path, body)

    def patch(self, path, body):
        return self.api.simple_patch(body, path, path)

    def find_unit(self, name):
        units = self.get("/concepts/unit-definitions", **_filter(name=name))
        return next((u for u in units if u["name"] == name), None)

    def find_codelist(self, name):
        codelists = self.get("/ct/codelists", **_filter(**{"name.name": name}))
        return codelists[0] if codelists else None

    def codelist_terms(self, codelist_uid):
        return {
            term["name"]["sponsor_preferred_name"]: term
            for term in self.get("/ct/terms", codelist_uid=codelist_uid)
        }

    # -- prepare -------------------------------------------------------------

    @staticmethod
    def unit_body(unit, name):
        """The writable fields of a unit, renamed."""
        return {
            "name": name,
            "convertible_unit": unit["convertible_unit"],
            "display_unit": unit["display_unit"],
            "master_unit": unit["master_unit"],
            "us_conventional_unit": unit["us_conventional_unit"],
            "use_complex_unit_conversion": unit.get(
                "use_complex_unit_conversion", False
            ),
            "use_molecular_weight": unit.get("use_molecular_weight", False),
            "ct_units": sorted(_uids(unit.get("ct_units"))),
            "unit_subsets": sorted(_uids(unit.get("unit_subsets"))),
            "ucum": (unit.get("ucum") or {}).get("term_uid"),
            "unit_dimension": (unit.get("unit_dimension") or {}).get("term_uid"),
            "conversion_factor_to_master": unit.get("conversion_factor_to_master"),
            "comment": unit.get("comment"),
            "order": unit.get("order"),
            "definition": unit.get("definition"),
            "template_parameter": unit.get("template_parameter", False),
        }

    def ensure_units(self):
        """Create each unit as a copy of its source unit, or repair an existing
        one that differs from it (e.g. created in the UI without the
        template-parameter flag, so templates cannot use it)."""
        print("Units")
        path = "/concepts/unit-definitions"
        for name, source_name in build_dataset.UNITS_TO_CREATE.items():
            source = self.find_unit(source_name)
            if source is None:
                print(f"  FAILED: no unit '{source_name}' to copy '{name}' from")
                self.failures += 1
                continue
            wanted = self.unit_body(source, name)
            existing = self.find_unit(name)
            if existing is None:
                body = {**wanted, "library_name": source["library_name"]}
                self.change(
                    f"create and approve unit '{name}' as a copy of '{source_name}'",
                    lambda body=body: (res := self.post(path, body))
                    and self.api.approve_item(res["uid"], path),
                )
                continue
            current = self.unit_body(existing, name)
            # Keep the unit's own definition and ordering; align the rest.
            for field in ("comment", "order", "definition"):
                wanted[field] = current[field]
            differences = sorted(f for f in wanted if wanted[f] != current[f])
            if not differences:
                print(f"  ok: unit '{name}' matches '{source_name}'")
                continue
            uid = existing["uid"]
            # A unit PATCH replaces every field, so the body is complete.
            body = {
                **wanted,
                "change_description": f"Align with '{source_name}': {', '.join(differences)}",
            }

            def repair(uid=uid, body=body):
                if existing["status"] != "Draft" and not self.post(
                    f"{path}/{uid}/versions", {}
                ):
                    return None
                # Activities are updated with PUT, not PATCH.
                return self.api.simple_put(
                    body, f"{path}/{uid}", path
                ) and self.api.approve_item(uid, path)

            self.change(
                f"align unit '{name}' with '{source_name}' (new version): {', '.join(differences)}",
                repair,
            )

    def ensure_category_terms(self):
        print("Category terms")
        wanted = {CATEGORY_CODELISTS[kind]: set() for kind in ("objective", "endpoint")}
        for kind, _item, category in build_dataset.syntax_items():
            if category and CATEGORY_CODELISTS[kind] in wanted:
                wanted[CATEGORY_CODELISTS[kind]].add(category)

        codelists = {name: self.find_codelist(name) for name in wanted}
        for name, codelist in codelists.items():
            if codelist is None:
                print(f"  FAILED: no codelist '{name}' on the target")
                self.failures += 1
                return
        terms = {
            name: self.codelist_terms(cl["codelist_uid"])
            for name, cl in codelists.items()
        }

        def next_order(codelist_name):
            orders = [
                entry.get("order") or 0
                for term in terms[codelist_name].values()
                for entry in term.get("codelists") or []
                if entry.get("codelist_uid") == codelists[codelist_name]["codelist_uid"]
            ]
            return max(orders, default=0) + 1

        for category in sorted(set().union(*wanted.values())):
            missing_in = [
                cl
                for cl, names in wanted.items()
                if category in names and category not in terms[cl]
            ]
            if not missing_in:
                print(
                    f"  ok: '{category}' in {sorted(cl for cl in wanted if category in wanted[cl])}"
                )
                continue
            existing = next(
                (terms[cl][category] for cl in terms if category in terms[cl]), None
            )
            if existing:
                for cl in missing_in:
                    body = {
                        "term_uid": existing["term_uid"],
                        "submission_value": category,
                        "order": next_order(cl),
                    }
                    path = f"/ct/codelists/{codelists[cl]['codelist_uid']}/terms"
                    self.change(
                        f"add existing term '{category}' ({existing['term_uid']}) to '{cl}'",
                        lambda path=path, body=body: self.post(path, body),
                    )
            else:
                catalogues = sorted(
                    {
                        c
                        for cl in missing_in
                        for c in codelists[cl].get("catalogue_names") or []
                    }
                )
                body = {
                    "catalogue_names": catalogues,
                    "codelists": [
                        {
                            "codelist_uid": codelists[cl]["codelist_uid"],
                            "submission_value": category,
                            "order": next_order(cl),
                        }
                        for cl in missing_in
                    ],
                    "nci_preferred_name": None,
                    "definition": category,
                    "sponsor_preferred_name": category,
                    "sponsor_preferred_name_sentence_case": category.lower(),
                    "library_name": SPONSOR,
                }
                self.change(
                    f"create and approve term '{category}' in {missing_in}",
                    lambda body=body: (res := self.post("/ct/terms", body))
                    and self.api.approve_item_names_and_attributes(
                        res["term_uid"], "/ct/terms"
                    ),
                )

    def find_codelist_by_submval(self, submission_value):
        params = {
            "filters": json.dumps(
                {"submission_value": {"v": [submission_value], "op": "eq"}}
            ),
            "page_size": 0,
        }
        found = self.api.get_all_from_api("/ct/codelists/attributes", params=params)
        found = [
            c for c in found or [] if c.get("submission_value") == submission_value
        ]
        # A sponsor codelist and a CDISC one can share a submission value.
        sponsor = [c for c in found if c.get("library_name") == SPONSOR]
        return (sponsor or found or [None])[0]

    @staticmethod
    def term_in_codelist(term, codelist_uid):
        return next(
            (
                entry
                for entry in term.get("codelists") or []
                if entry.get("codelist_uid") == codelist_uid
            ),
            None,
        )

    def find_sponsor_term(self, name):
        found = self.api.get_all_from_api(
            "/ct/terms",
            params={
                "filters": json.dumps(
                    {"name.sponsor_preferred_name": {"v": [name], "op": "eq"}}
                ),
                "library": SPONSOR,
            },
        )
        return next(
            (
                t
                for t in found or []
                if (t.get("name") or {}).get("sponsor_preferred_name") == name
            ),
            None,
        )

    def ensure_terms(self, wanted, planned_codelists=()):
        """wanted: sponsor preferred name -> {codelist submission value: term
        submission value}. Each name is one term in all its codelists: an
        existing term (in one of them, or a Sponsor term of that name) is
        added where it is missing, otherwise the term is created."""
        for name, entries in wanted.items():
            codelists = {}
            for cl_submval in entries:
                codelist = self.find_codelist_by_submval(cl_submval)
                if codelist is not None:
                    codelists[cl_submval] = codelist
                elif self.dry_run and cl_submval in planned_codelists:
                    print(f"  would add '{name}' to the new codelist {cl_submval}")
                else:
                    print(f"  FAILED: no codelist '{cl_submval}' on the target")
                    self.failures += 1
            if len(codelists) != len(entries):
                continue

            existing, missing, orders = None, [], {}
            for cl_submval, term_submval in entries.items():
                cl_uid = codelists[cl_submval]["codelist_uid"]
                terms = self.get("/ct/terms", codelist_uid=cl_uid)
                orders[cl_submval] = 1 + max(
                    (
                        (self.term_in_codelist(t, cl_uid) or {}).get("order") or 0
                        for t in terms
                    ),
                    default=0,
                )
                match = next(
                    (
                        t
                        for t in terms
                        if (self.term_in_codelist(t, cl_uid) or {}).get(
                            "submission_value"
                        )
                        == term_submval
                    ),
                    None,
                )
                if match:
                    existing = existing or match
                else:
                    missing.append(cl_submval)
            label = ", ".join(f"{cl}:{entries[cl]}" for cl in entries)
            if not missing:
                print(f"  ok: '{name}' ({label})")
                continue
            if existing:
                for cl_submval in missing:
                    cl_uid = codelists[cl_submval]["codelist_uid"]
                    body = {
                        "term_uid": existing["term_uid"],
                        "submission_value": entries[cl_submval],
                        "order": orders[cl_submval],
                    }
                    self.change(
                        f"add existing term '{name}' ({existing['term_uid']}) to {cl_submval}",
                        lambda cl_uid=cl_uid, body=body: self.post(
                            f"/ct/codelists/{cl_uid}/terms", body
                        ),
                    )
                continue
            # A term of that name elsewhere (a CDISC one accepts only its own
            # submission values): reuse it where the API allows, create a
            # sponsor term for the rest.
            namesake = self.find_sponsor_term(name)
            if namesake and not self.dry_run:
                still_missing = []
                for cl_submval in missing:
                    cl_uid = codelists[cl_submval]["codelist_uid"]
                    body = {
                        "term_uid": namesake["term_uid"],
                        "submission_value": entries[cl_submval],
                        "order": orders[cl_submval],
                    }
                    if self.api.simple_post_to_api(
                        f"/ct/codelists/{cl_uid}/terms", body
                    ):
                        print(
                            f"  add existing term '{name}' ({namesake['term_uid']}) to {cl_submval}"
                        )
                    else:
                        still_missing.append(cl_submval)
                if not still_missing:
                    continue
                print(
                    f"  '{name}' ({namesake['term_uid']}) not reusable; a sponsor term is created"
                )
                missing = still_missing
            elif namesake:
                print(f"  would try to reuse term '{name}' ({namesake['term_uid']})")
                continue
            catalogues = sorted(
                {
                    catalogue
                    for cl in missing
                    for catalogue in codelists[cl].get("catalogue_names")
                    or [codelists[cl].get("catalogue_name") or "SDTM CT"]
                }
            )
            body = {
                "catalogue_names": catalogues,
                "codelists": [
                    {
                        "codelist_uid": codelists[cl]["codelist_uid"],
                        "submission_value": entries[cl],
                        "order": orders[cl],
                    }
                    for cl in missing
                ],
                "nci_preferred_name": None,
                "definition": name,
                "sponsor_preferred_name": name,
                "sponsor_preferred_name_sentence_case": instances.sentence_case(name),
                "library_name": SPONSOR,
            }
            self.change(
                f"create and approve term '{name}' ({label})",
                lambda body=body: (res := self.post("/ct/terms", body))
                and self.api.approve_item_names_and_attributes(
                    res["term_uid"], "/ct/terms"
                ),
            )

    def ensure_supplier_types(self):
        print("Data supplier types")
        self.ensure_terms(
            {
                name: {"DATA_SUPPLIER_TYPE": submval}
                for name, submval in build_dataset.DATA_SUPPLIER_TYPES.items()
            }
        )

    def ensure_instance_terms(self):
        print("Activity instance terms")
        self.ensure_terms(instances.TERMS_TO_CREATE)

    def ensure_crf_codelists(self):
        """The sponsor codelists of crfs.CODELISTS, with their terms: a term
        with an NCIt code is that CDISC term, the others are sponsor terms.
        Terms of these codelists that crfs.py no longer defines are removed."""
        print("CRF codelists")
        for submission_value, (name, definition, _terms) in crfs.CODELISTS.items():
            if self.find_codelist_by_submval(submission_value):
                print(f"  ok: codelist {submission_value} ({name})")
                continue
            body = {
                "catalogue_names": ["SDTM CT"],
                "name": name,
                "submission_value": submission_value,
                "nci_preferred_name": None,
                "definition": definition,
                "extensible": True,
                "is_ordinal": False,
                "sponsor_preferred_name": name,
                "template_parameter": False,
                "terms": [],
                "library_name": SPONSOR,
            }
            self.change(
                f"create and approve codelist {submission_value} ({name})",
                lambda body=body: (res := self.post("/ct/codelists", body))
                and self.api.approve_item_names_and_attributes(
                    res["codelist_uid"], "/ct/codelists"
                ),
            )

        # First, so that a CDISC term can take a submission value an earlier
        # sponsor term held.
        self.remove_undefined_terms()
        print("CRF codelist terms (CDISC)")
        for submission_value, (_name, _definition, terms) in crfs.CODELISTS.items():
            codelist = self.find_codelist_by_submval(submission_value)
            for term in terms:
                if len(term) < 3:
                    continue
                term_submval, term_name, concept = term
                if codelist is None:
                    print(
                        f"  would add {concept} '{term_name}' to the new codelist {submission_value}"
                    )
                    continue
                cl_uid = codelist["codelist_uid"]
                current = self.get("/ct/terms", codelist_uid=cl_uid)
                if any(t["term_uid"] == concept for t in current):
                    print(f"  ok: {concept} '{term_name}' in {submission_value}")
                    continue
                order = 1 + max(
                    (
                        (self.term_in_codelist(t, cl_uid) or {}).get("order") or 0
                        for t in current
                    ),
                    default=0,
                )
                body = {
                    "term_uid": concept,
                    "submission_value": term_submval,
                    "order": order,
                }
                self.change(
                    f"add CDISC term {concept} '{term_name}' to {submission_value} as {term_submval}",
                    lambda cl_uid=cl_uid, body=body: self.post(
                        f"/ct/codelists/{cl_uid}/terms", body
                    ),
                )

        print("CRF codelist terms (sponsor)")
        wanted = {}
        for submission_value, (_name, _definition, terms) in crfs.CODELISTS.items():
            for term in terms:
                if len(term) < 3:
                    term_submval, term_name = term
                    wanted.setdefault(term_name, {})[submission_value] = term_submval
        self.ensure_terms(wanted, planned_codelists=set(crfs.CODELISTS))

    def remove_undefined_terms(self):
        """Terms of the crfs.CODELISTS codelists that crfs.py does not define
        (left by an earlier version of this dataset) are removed from them."""
        print("CRF codelist terms no longer defined")
        for submission_value, (_name, _definition, terms) in crfs.CODELISTS.items():
            codelist = self.find_codelist_by_submval(submission_value)
            if codelist is None:
                continue
            cl_uid = codelist["codelist_uid"]
            concepts = {term[0]: term[2] for term in terms if len(term) > 2}
            defined = {term[0] for term in terms}
            for term in self.get("/ct/terms", codelist_uid=cl_uid):
                entry = self.term_in_codelist(term, cl_uid) or {}
                value = entry.get("submission_value")
                if value is None or entry.get("end_date"):
                    continue  # already removed: the listing keeps ended memberships
                stale = value not in defined or (
                    value in concepts and term["term_uid"] != concepts[value]
                )
                if not stale:
                    continue
                self.change(
                    f"remove {term['term_uid']} ({value}) from {submission_value}",
                    lambda cl_uid=cl_uid, uid=term["term_uid"]: self.api.simple_delete(
                        f"/ct/codelists/{cl_uid}/terms/{uid}"
                    ),
                )

    # -- activities ------------------------------------------------------------

    def ensure_data_collected(self):
        """The activities of this dataset collect data, which OSB requires
        before it links activity instances to them. The importer of a version
        without is_data_collected in its activity template creates them with
        False: give those a new approved version with True."""
        print("Activities collecting data")
        path = "/concepts/activities/activities"
        fields = (
            "name",
            "name_sentence_case",
            "definition",
            "abbreviation",
            "library_name",
            "nci_concept_id",
            "nci_concept_name",
            "synonyms",
            "is_multiple_selection_allowed",
        )
        for name in build_dataset.NEW_ACTIVITIES:
            found = [
                a
                for a in self.get(path, **_filter(name=name))
                if a.get("name") == name and a.get("library_name") == SPONSOR
            ]
            if not found:
                print(f"  FAILED: activity '{name}' not found; import first")
                self.failures += 1
                continue
            activity = found[0]
            if activity.get("is_data_collected"):
                print(f"  ok: '{name}'")
                continue
            uid = activity["uid"]
            body = {key: activity.get(key) for key in fields}
            body["activity_groupings"] = [
                {
                    "activity_group_uid": g["activity_group_uid"],
                    "activity_subgroup_uid": g["activity_subgroup_uid"],
                }
                for g in activity.get("activity_groupings") or []
            ]
            body["is_data_collected"] = True
            body["change_description"] = "Activity collects data (activity instances)"

            def update(uid=uid, body=body, status=activity.get("status")):
                if status != "Draft" and not self.post(f"{path}/{uid}/versions", {}):
                    return None
                # Activities are updated with PUT, not PATCH.
                return self.api.simple_put(
                    body, f"{path}/{uid}", path
                ) and self.api.approve_item(uid, path)

            self.change(f"set '{name}' as collecting data (new version)", update)

    # -- finish --------------------------------------------------------------

    def find_study(self):
        listing = json.loads((build_dataset.EXPORT_DIR / "studies.json").read_text())
        study_id = listing[0]["current_metadata"]["identification_metadata"]["study_id"]
        studies = self.get(
            "/studies",
            **_filter(
                **{"current_metadata.identification_metadata.study_id": study_id}
            ),
        )
        if not studies:
            print(f"Study {study_id} not found on the target; import it first.")
            return None
        print(f"Study {study_id} ({studies[0]['uid']})")
        return studies[0]["uid"]

    def patch_study_metadata(self, study_uid):
        print("Study metadata")
        sections = ["high_level_study_design", "study_population", "study_description"]
        metadata = self.api.get_all_from_api(
            f"/studies/{study_uid}", params={"include_sections": sections}
        )["current_metadata"]
        design, population = (
            metadata["high_level_study_design"],
            metadata["study_population"],
        )

        def key(section, *names):
            # Field names changed between API versions; use the one present.
            return next((n for n in names if n in section), names[0])

        def term_refs(uids_by_name, names):
            refs = []
            for name in names:
                if uids_by_name.get(name):
                    refs.append({"term_uid": uids_by_name[name], "name": name})
                else:
                    print(f"  FAILED: '{name}' not found on the target")
                    self.failures += 1
            return refs

        patch = {}
        trial_type_key = key(design, "trial_type_codes", "trial_types_codes")
        codelist_uid = self.get_codelist_uid_from_submval(TRIAL_TYPE_SUBMISSION_VALUE)
        trial_types = (
            {
                name: term["term_uid"]
                for name, term in self.codelist_terms(codelist_uid).items()
            }
            if codelist_uid
            else {}
        )
        wanted = term_refs(trial_types, build_dataset.TRIAL_TYPES)
        if set(_uids(design.get(trial_type_key))) != set(_uids(wanted)):
            patch.setdefault("high_level_study_design", {})[trial_type_key] = wanted

        snomed = {
            name: self.lookup_dictionary_term_uid("SNOMED", name)
            for name in (build_dataset.INDICATION, build_dataset.DIAGNOSIS_GROUP)
        }
        for names, field in (
            (
                [build_dataset.INDICATION],
                key(
                    population,
                    "disease_condition_or_indication_codes",
                    "disease_conditions_or_indications_codes",
                ),
            ),
            (
                [build_dataset.DIAGNOSIS_GROUP],
                key(population, "diagnosis_group_codes", "diagnosis_groups_codes"),
            ),
        ):
            wanted = term_refs(snomed, names)
            if set(_uids(population.get(field))) != set(_uids(wanted)):
                patch.setdefault("study_population", {})[field] = wanted
        if (
            population.get("number_of_expected_subjects")
            != build_dataset.EXPECTED_SUBJECTS
        ):
            patch.setdefault("study_population", {})[
                "number_of_expected_subjects"
            ] = build_dataset.EXPECTED_SUBJECTS
        if "study_population" in patch:
            # A population patch is merged with the current values, which read
            # the minimum age back without its unit; resend it in full.
            value, unit_name = build_dataset.MINIMUM_AGE
            unit_uid = self.lookup_unit_uid(unit_name)
            patch["study_population"]["planned_minimum_age_of_subjects"] = {
                "duration_value": value,
                "duration_unit_code": {"uid": unit_uid, "name": unit_name},
            }

        for field, (codelist, name) in build_dataset.AGE_RULES.items():
            if (design.get(field) or {}).get("name") == name:
                continue
            uid = self.lookup_codelist_term_uid(codelist, name)
            if uid is None:
                print(f"  FAILED: no term '{name}' in '{codelist}' on the target")
                self.failures += 1
                continue
            patch.setdefault("high_level_study_design", {})[field] = {
                "term_uid": uid,
                "name": name,
            }

        description = metadata.get("study_description") or {}
        if description.get("study_short_title") != build_dataset.STUDY_SHORT_TITLE:
            patch["study_description"] = {
                "study_title": description.get("study_title")
                or build_dataset.STUDY_TITLE,
                "study_short_title": build_dataset.STUDY_SHORT_TITLE,
            }

        if not patch:
            print("  ok: nothing to change")
            return
        fields = sorted(f for section in patch.values() for f in section)
        self.change(
            f"patch study metadata: {', '.join(fields)}",
            lambda: self.patch(f"/studies/{study_uid}", {"current_metadata": patch}),
        )

    def mark_key_criteria(self, study_uid):
        print("Key criteria")
        criteria = self.get(f"/studies/{study_uid}/study-criteria")
        pending = [c for c in criteria if not c.get("key_criteria")]
        print(
            f"  {len(criteria) - len(pending)} of {len(criteria)} already key criteria"
        )
        for item in pending:
            name = (item.get("criteria") or {}).get("name_plain") or item[
                "study_criteria_uid"
            ]
            self.change(
                f"mark key criteria: {name[:70]}",
                lambda item=item: self.patch(
                    f"/studies/{study_uid}/study-criteria/{item['study_criteria_uid']}/key-criteria",
                    {"key_criteria": True},
                ),
            )

    def study_soa_items(self, study_uid):
        """SoA items a footnote can reference, keyed by (item type, name)."""
        items = {}
        for activity in self.get(f"/studies/{study_uid}/study-activities"):
            items[("StudyActivity", activity["activity"]["name"])] = activity[
                "study_activity_uid"
            ]
            subgroup = activity.get("study_activity_subgroup") or {}
            items[("StudyActivitySubGroup", subgroup.get("activity_subgroup_name"))] = (
                subgroup.get("study_activity_subgroup_uid")
            )
            group = activity.get("study_activity_group") or {}
            items[("StudyActivityGroup", group.get("activity_group_name"))] = group.get(
                "study_activity_group_uid"
            )
        for visit in self.get(f"/studies/{study_uid}/study-visits"):
            items[("StudyVisit", visit.get("description"))] = visit["uid"]
        for epoch in self.get(f"/studies/{study_uid}/study-epochs"):
            items[("StudyEpoch", epoch["epoch_name"])] = epoch["uid"]
        return items

    def attach_footnotes(self, study_uid):
        print("SoA footnotes")
        path = f"/studies/{study_uid}/study-soa-footnotes"
        existing = {
            (f.get("footnote") or {}).get("name")
            or (f.get("template") or {}).get("name")
            for f in self.get(path)
        }
        items = self.study_soa_items(study_uid)
        for item, references in build_dataset.FOOTNOTES:
            label = item.rendered()[:60]
            if build_dataset.html(item.rendered()) in existing:
                print(f"  ok: {label}")
                continue
            referenced = [
                {"item_uid": items.get(ref), "item_name": ref[1], "item_type": ref[0]}
                for ref in references
            ]
            missing = [r["item_name"] for r in referenced if not r["item_uid"]]
            templates = self.get(
                "/footnote-templates", **_filter(name=build_dataset.html(item.text))
            )
            if missing or not templates:
                reason = (
                    f"no SoA item {missing}"
                    if missing
                    else "no footnote template; import first"
                )
                print(f"  FAILED: {label}: {reason}")
                self.failures += 1
                continue

            def create(
                item=item, template_uid=templates[0]["uid"], referenced=referenced
            ):
                terms = build_dataset.parameter_terms(item)
                for parameter in terms:
                    for term in parameter["terms"]:
                        term["uid"] = self.lookup_or_create_parameter_value_uid(term)
                        if term["uid"] is None:
                            return None
                body = {
                    "footnote_data": {
                        "footnote_template_uid": template_uid,
                        "parameter_terms": terms,
                        "library_name": item.library,
                    },
                    "referenced_items": referenced,
                }
                return self.api.simple_post_to_api(
                    path, body, params={"create_footnote": "true"}
                )

            targets = ", ".join(r["item_name"] for r in referenced)
            self.change(f"add footnote on {targets}: {label}", create)
        print(f"  {len(build_dataset.FOOTNOTES)} footnotes defined")

    def assign_template_categories(self):
        print("Template categories")
        done = set()
        for kind, item, category in build_dataset.syntax_items():
            if not category:
                continue
            path = f"/{kind}-templates"
            name = build_dataset.html(item.text)
            templates = self.get(path, **_filter(name=name))
            if not templates:
                print(f"  FAILED: {kind} template not found: {item.text[:70]}")
                self.failures += 1
                continue
            template = templates[0]
            if template["uid"] in done:
                continue
            done.add(template["uid"])
            category_uid = self.lookup_codelist_term_uid(
                CATEGORY_CODELISTS[kind], category
            )
            if category_uid is None:
                print(
                    f"  FAILED: no '{category}' term in {CATEGORY_CODELISTS[kind]}; run prepare"
                )
                self.failures += 1
                continue
            current = _uids(template.get("categories"))
            if category_uid in current:
                continue
            body = {
                "indication_uids": _uids(template.get("indications")),
                "category_uids": [*current, category_uid],
            }
            if kind == "objective":
                body["is_confirmatory_testing"] = bool(
                    template.get("is_confirmatory_testing")
                )
            else:
                body["sub_category_uids"] = _uids(template.get("sub_categories"))
            self.change(
                f"set {kind} template category '{category}': {item.text[:60]}",
                lambda path=path, uid=template["uid"], body=body: self.patch(
                    f"{path}/{uid}/indexings", body
                ),
            )
        print(f"  {len(done)} templates checked")

    def library_instances(self):
        """name -> the Sponsor library activity instance of that name, or None."""
        found = {}
        for names in instances.by_activity().values():
            for name in names:
                matches = [
                    i
                    for i in self.get(
                        "/concepts/activities/activity-instances", **_filter(name=name)
                    )
                    if i.get("name") == name
                ]
                sponsor = [i for i in matches if i.get("library_name") == SPONSOR]
                found[name] = (sponsor or matches or [None])[0]
        return found

    def study_instance_selections(self, study_uid):
        """study activity uid -> its study activity instances."""
        selections = {}
        for item in self.get(f"/studies/{study_uid}/study-activity-instances"):
            selections.setdefault(item["study_activity_uid"], []).append(item)
        return selections

    def select_activity_instances(self, study_uid):
        """Put the instances of instances.py on the study activities. A study
        activity created before its activity had instances holds an empty
        placeholder: the first instance fills it, the others are added."""
        print("Study activity instances")
        wanted = instances.by_activity()
        library = self.library_instances()
        selections = self.study_instance_selections(study_uid)
        path = f"/studies/{study_uid}/study-activity-instances"
        count = 0
        for study_activity in self.get(f"/studies/{study_uid}/study-activities"):
            activity = study_activity["activity"]["name"]
            if activity not in wanted:
                continue
            sa_uid = study_activity["study_activity_uid"]
            current = selections.get(sa_uid, [])
            have = {(s.get("activity_instance") or {}).get("name") for s in current}
            placeholders = [s for s in current if not s.get("activity_instance")]
            for name in wanted[activity]:
                count += 1
                if name in have:
                    continue
                instance = library.get(name)
                if instance is None:
                    print(
                        f"  FAILED: no library instance '{name}'; run the instance import"
                    )
                    self.failures += 1
                    continue
                if placeholders:
                    placeholder = placeholders.pop(0)
                    self.change(
                        f"select '{name}' on '{activity}' (placeholder)",
                        lambda uid=placeholder[
                            "study_activity_instance_uid"
                        ], i=instance: self.patch(
                            f"{path}/{uid}",
                            {
                                "activity_instance_uid": i["uid"],
                                "study_activity_uid": sa_uid,
                            },
                        ),
                    )
                else:
                    self.change(
                        f"select '{name}' on '{activity}'",
                        lambda i=instance, sa_uid=sa_uid: self.post(
                            path,
                            {
                                "activity_instance_uid": i["uid"],
                                "study_activity_uid": sa_uid,
                            },
                        ),
                    )
        print(f"  {count} instance selections defined")

    def report_missing_instances(self, study_uid):
        wanted = instances.by_activity()
        selections = self.study_instance_selections(study_uid)
        missing = []
        activities = self.get(f"/studies/{study_uid}/study-activities")
        for study_activity in activities:
            activity = study_activity["activity"]["name"]
            have = {
                (s.get("activity_instance") or {}).get("name")
                for s in selections.get(study_activity["study_activity_uid"], [])
            }
            missing += [
                (activity, n) for n in wanted.get(activity, []) if n not in have
            ]
        empty = [
            a["activity"]["name"]
            for a in activities
            if not any(
                s.get("activity_instance")
                for s in selections.get(a["study_activity_uid"], [])
            )
        ]
        print(
            f"Activity instances: {len(activities) - len(empty)} of {len(activities)} "
            "study activities have one"
        )
        for activity, name in missing:
            print(f"  FAILED: '{name}' not selected on '{activity}'")
        for activity in empty:
            if activity not in wanted:
                print(f"  none on '{activity}' (no instance defined)")
        return len(missing)

    def report_crfs(self):
        """Every CRF object of crfs/ is in the library, and every item has
        the activity instance links crfs/ asks for."""
        print("CRF library")
        directory = build_dataset.CRFS_DIR

        def rows(name):
            with open(directory / name, encoding="utf-8") as handle:
                return list(csv.DictReader(handle))

        failures = 0
        found_items = {}
        for kind, path, name in (
            ("CRF collection", "/odms/study-events", "odm_study_events.csv"),
            ("form", "/odms/forms", "odm_forms.csv"),
            ("item group", "/odms/item-groups", "odm_item_groups.csv"),
            ("item", "/odms/items", "odm_items.csv"),
        ):
            wanted = [row["oid"] for row in rows(name)]
            found = {
                x["oid"]: x
                for x in self.api.get_all_from_api(
                    path, params={"filters": json.dumps({"oid": {"v": wanted}})}
                )
                or []
            }
            missing = [oid for oid in wanted if oid not in found]
            print(f"  {kind}s: {len(wanted) - len(missing)} of {len(wanted)}")
            for oid in missing:
                print(f"    FAILED: {kind} {oid} not in the library")
            failures += len(missing)
            if kind == "item":
                found_items = found
        expected = {}
        for row in rows("odm_items_to_activity_instances.csv"):
            expected[row["item_oid"]] = expected.get(row["item_oid"], 0) + 1
        short = [
            oid
            for oid, count in expected.items()
            if oid in found_items
            and len(found_items[oid].get("activity_instances") or []) < count
        ]
        print(
            f"  items linked to activity instances: {len(expected) - len(short)} of {len(expected)}"
        )
        for oid in short:
            print(f"    FAILED: {oid} lacks activity instance links")
        return failures + len(short)

    def report_unlinked_endpoints(self, study_uid):
        endpoints = self.get(f"/studies/{study_uid}/study-endpoints")
        unlinked = [e for e in endpoints if not e.get("study_objective")]
        print(
            f"Endpoints: {len(endpoints) - len(unlinked)} of {len(endpoints)} linked to an objective"
        )
        for endpoint in unlinked:
            print(f"  not linked: {(endpoint.get('endpoint') or {}).get('name_plain')}")
        return len(unlinked)

    # -- verify --------------------------------------------------------------

    def verify(self, study_uid):
        """The importer logs a rejected item and carries on, so check that the
        study holds everything exported/ asked for."""
        print("Study contents")
        exported_uid = json.loads(
            (build_dataset.EXPORT_DIR / "studies.json").read_text()
        )[0]["uid"]
        for collection in STUDY_COLLECTIONS:
            path = (
                build_dataset.EXPORT_DIR / f"studies.{exported_uid}.{collection}.json"
            )
            expected = len(json.loads(path.read_text()))
            actual = len(self.get(f"/studies/{study_uid}/{collection}"))
            if actual < expected:
                print(f"  FAILED: {collection}: {actual} of {expected}")
                self.failures += 1
            else:
                print(f"  {collection}: {actual}")
        self.failures += self.report_unlinked_endpoints(study_uid)
        self.failures += self.report_missing_instances(study_uid)
        self.failures += self.report_crfs()

    # -- study extras --------------------------------------------------------

    def exported(self, collection):
        exported_uid = json.loads(
            (build_dataset.EXPORT_DIR / "studies.json").read_text()
        )[0]["uid"]
        path = build_dataset.EXPORT_DIR / f"studies.{exported_uid}.{collection}.json"
        return json.loads(path.read_text())

    def ensure_visit_windows(self, study_uid):
        """Visit windows of exported/ on the study visits, matched by visit
        number; a visit is edited whole, from its current values."""
        print("Visit windows")
        wanted = {v["unique_visit_number"]: v for v in self.exported("study-visits")}
        changed = 0
        for visit in self.get(f"/studies/{study_uid}/study-visits"):
            want = wanted.get(visit.get("unique_visit_number"))
            if want is None:
                continue
            window = (want["min_visit_window_value"], want["max_visit_window_value"])
            if (
                visit.get("min_visit_window_value"),
                visit.get("max_visit_window_value"),
            ) == window and visit.get("visit_window_unit_uid"):
                continue
            body = self.visit_edit_body(visit)
            body["min_visit_window_value"], body["max_visit_window_value"] = window
            if not body.get("visit_window_unit_uid"):
                body["visit_window_unit_uid"] = self.caseless_dict_lookup(
                    self.all_study_times, want["visit_window_unit_name"]
                )
            changed += 1
            self.change(
                f"set the window of {visit['visit_name']} to {window[0]}/+{window[1]} days",
                lambda uid=visit["uid"], body=body: self.patch(
                    f"/studies/{study_uid}/study-visits/{uid}", body
                ),
            )
        if not changed:
            print("  ok: nothing to change")

    VISIT_EDIT_FIELDS = (
        "uid",
        "study_epoch_uid",
        "time_value",
        "time_unit_uid",
        "visit_sublabel_reference",
        "show_visit",
        "min_visit_window_value",
        "max_visit_window_value",
        "visit_window_unit_uid",
        "description",
        "start_rule",
        "end_rule",
        "visit_class",
        "visit_subclass",
        "is_global_anchor_visit",
        "is_soa_milestone",
        "unique_visit_number",
        "repeating_frequency_uid",
        "expected_time_value",
    )
    VISIT_TERM_FIELDS = (
        "visit_type",
        "time_reference",
        "visit_contact_mode",
        "epoch_allocation",
    )

    def visit_edit_body(self, visit):
        """A StudyVisitEditInput from a study visit as the API returns it.
        Visit names are derived, so they are left out."""
        body = {f: visit.get(f) for f in self.VISIT_EDIT_FIELDS if f in visit}
        for field in self.VISIT_TERM_FIELDS:
            term = visit.get(field) or {}
            body[field] = (
                {"term_uid": term["term_uid"]} if term.get("term_uid") else None
            )
        return body

    def ensure_schedules(self, study_uid):
        """SoA cells of exported/ missing on the study (cells added to the
        dataset after the study was imported)."""
        print("SoA cells")

        def key(study_activity):
            # Some activities sit in two subgroups (urinalysis and blood tests).
            subgroup = study_activity.get("study_activity_subgroup") or {}
            return (
                study_activity["activity"]["name"],
                subgroup.get("activity_subgroup_name"),
            )

        activities = {
            a["study_activity_uid"]: key(a) for a in self.exported("study-activities")
        }
        visits = {
            v["uid"]: v["unique_visit_number"] for v in self.exported("study-visits")
        }
        target_activities = {
            key(a): a["study_activity_uid"]
            for a in self.get(f"/studies/{study_uid}/study-activities")
        }
        target_visits = {
            v["unique_visit_number"]: v
            for v in self.get(f"/studies/{study_uid}/study-visits")
        }
        have = {
            (s["study_activity_uid"], s["study_visit_uid"])
            for s in self.get(f"/studies/{study_uid}/study-activity-schedules")
        }
        added = 0
        for cell in self.exported("study-activity-schedules"):
            name, _subgroup = activities[cell["study_activity_uid"]]
            sa_uid = target_activities.get(activities[cell["study_activity_uid"]])
            visit = target_visits.get(visits[cell["study_visit_uid"]])
            if sa_uid is None or visit is None:
                print(f"  FAILED: '{name}' or its visit is not in the study")
                self.failures += 1
                continue
            if (sa_uid, visit["uid"]) in have:
                continue
            added += 1
            self.change(
                f"schedule '{name}' at {visit['visit_name']}",
                lambda sa_uid=sa_uid, v=visit["uid"]: self.post(
                    f"/studies/{study_uid}/study-activity-schedules",
                    {"study_activity_uid": sa_uid, "study_visit_uid": v},
                ),
            )
        if not added:
            print("  ok: nothing to change")

    def ensure_strata(self, study_uid):
        print("Population strata")
        strata = build_dataset.STRATA
        source = (
            self.api.get_all_from_api(f"/studies/{study_uid}/study-source-variables")
            or {}
        )
        wanted = {
            "source_variable": strata["source_variable"],
            "source_variable_description": strata["description"],
        }
        if not source.get("source_variable"):
            self.change(
                f"set the study source variable to {strata['source_variable']}",
                lambda: self.post(
                    f"/studies/{study_uid}/study-source-variables", wanted
                ),
            )
        elif any(source.get(k) != v for k, v in wanted.items()):
            self.change(
                f"edit the study source variable ({strata['source_variable']})",
                lambda: self.api.simple_put(
                    wanted,
                    f"/studies/{study_uid}/study-source-variables",
                    f"/studies/{study_uid}/study-source-variables",
                ),
            )
        existing = {
            p.get("group_id") or p.get("name")
            for p in self.get(f"/studies/{study_uid}/study-design-populations")
        }
        for population in strata["populations"]:
            if population["group_id"] in existing:
                continue
            self.change(
                f"add the population {population['name']}",
                lambda p=population: self.post(
                    f"/studies/{study_uid}/study-design-populations", p
                ),
            )

    def ensure_standard_versions(self, study_uid):
        """Pin the study to the latest CT package of each catalogue."""
        print("Study standard versions")
        pinned = {
            (v.get("ct_package") or {}).get("catalogue_name")
            for v in self.get(f"/studies/{study_uid}/study-standard-versions")
        }
        for catalogue in build_dataset.STANDARD_CATALOGUES:
            if catalogue in pinned:
                print(f"  ok: {catalogue} already pinned")
                continue
            packages = self.get("/ct/packages", catalogue_name=catalogue)
            packages = [p for p in packages if p.get("catalogue_name") == catalogue]
            if not packages:
                print(f"  skipped: no {catalogue} package on the target")
                continue
            latest = max(packages, key=lambda p: (p["effective_date"], p["name"]))
            self.change(
                f"pin {catalogue} to {latest['name']}",
                lambda p=latest: self.post(
                    f"/studies/{study_uid}/study-standard-versions",
                    {"ct_package_uid": p["uid"]},
                ),
            )

    def ensure_data_suppliers(self, study_uid):
        """Library data suppliers, the study's selection of them, and the
        supplier of each study activity instance."""
        print("Data suppliers")
        types = {
            t["name"]["sponsor_preferred_name"]: t["term_uid"]
            for t in self.fetch_codelist_terms("Data Supplier Type") or []
        }
        sources = {
            t["name"]["sponsor_preferred_name"]: t["term_uid"]
            for t in self.fetch_codelist_terms("Origin Source") or []
        }
        origin_types = {
            t["name"]["sponsor_preferred_name"]: t["term_uid"]
            for t in self.fetch_codelist_terms("Origin Type") or []
        }
        library = {d["name"]: d for d in self.get("/data-suppliers")}
        order = max((d.get("order") or 0 for d in library.values()), default=0)
        uids = {}
        for supplier in build_dataset.DATA_SUPPLIERS:
            name = supplier["name"]
            if name in library:
                uids[name] = library[name]["uid"]
                continue
            if supplier["type"] not in types:
                if self.dry_run:
                    print(
                        f"  would create the supplier {name} (type {supplier['type']})"
                    )
                    continue
                print(
                    f"  FAILED: no Data Supplier Type '{supplier['type']}'; run prepare"
                )
                self.failures += 1
                continue
            order += 1
            body = {
                "name": name,
                "order": order,
                "supplier_type_uid": types[supplier["type"]],
                "description": supplier["description"],
                "api_base_url": None,
                "ui_base_url": None,
                "origin_source_uid": sources.get(supplier["origin_source"]),
                "origin_type_uid": origin_types.get(supplier["origin_type"]),
                "library_name": "Sponsor",
            }
            created = self.change(
                f"create the data supplier {name}",
                lambda body=body: self.post("/data-suppliers", body),
            )
            if created:
                uids[name] = created["uid"]

        path = f"/studies/{study_uid}/study-data-suppliers"
        current = self.get(path)
        selected = {s["data_supplier_uid"] for s in current}
        missing = [
            s
            for s in build_dataset.DATA_SUPPLIERS
            if s["name"] in uids and uids[s["name"]] not in selected
        ]
        if missing:
            suppliers = [
                {
                    "data_supplier_uid": s["data_supplier_uid"],
                    "study_data_supplier_type_uid": (
                        s.get("study_data_supplier_type") or {}
                    ).get("term_uid"),
                }
                for s in current
            ] + [
                {
                    "data_supplier_uid": uids[s["name"]],
                    "study_data_supplier_type_uid": types.get(s["type"]),
                }
                for s in missing
            ]
            self.change(
                "select the study data suppliers "
                + ", ".join(s["name"] for s in missing),
                lambda: self.api.simple_put(
                    {"suppliers": suppliers}, f"{path}/sync", f"{path}/sync"
                ),
            )
            current = [] if self.dry_run else self.get(path)
        study_supplier = {
            s["data_supplier_uid"]: s["study_data_supplier_uid"] for s in current
        }
        by_instance, default = {}, None
        for supplier in build_dataset.DATA_SUPPLIERS:
            uid = study_supplier.get(uids.get(supplier["name"]))
            if supplier["instances"] == "EDC":
                default = (supplier["name"], uid)
            else:
                for name in supplier["instances"]:
                    by_instance[name] = (supplier["name"], uid)
        if self.dry_run and not study_supplier:
            print("  would set the supplier of each study activity instance")
            return
        changed = 0
        for selection in self.get(f"/studies/{study_uid}/study-activity-instances"):
            instance = (selection.get("activity_instance") or {}).get("name")
            if not instance:
                continue
            name, uid = by_instance.get(instance, default)
            if uid is None or selection.get("study_data_supplier_uid") == uid:
                continue
            changed += 1
            self.change(
                f"supplier of '{instance}': {name}",
                lambda s=selection, uid=uid: self.patch(
                    f"/studies/{study_uid}/study-activity-instances/"
                    f"{s['study_activity_instance_uid']}",
                    {
                        "activity_instance_uid": s["activity_instance"]["uid"],
                        "study_activity_uid": s["study_activity_uid"],
                        "study_data_supplier_uid": uid,
                    },
                ),
            )
        print(f"  {changed} instance supplier(s) set")

    def extras(self, study_uid):
        self.ensure_visit_windows(study_uid)
        self.ensure_schedules(study_uid)
        self.ensure_strata(study_uid)
        self.ensure_standard_versions(study_uid)
        self.select_activity_instances(study_uid)
        self.ensure_data_suppliers(study_uid)

    # -- version history -----------------------------------------------------

    def locked_versions(self, study_uid):
        return [
            v
            for v in self.get(f"/studies/{study_uid}/snapshot-history")
            if (v.get("current_metadata") or {})
            .get("version_metadata", {})
            .get("study_status")
            == "LOCKED"
        ]

    def study_status(self, study_uid):
        study = self.api.get_all_from_api(f"/studies/{study_uid}") or {}
        return (
            study.get("current_metadata", {})
            .get("version_metadata", {})
            .get("study_status")
        )

    def lock_and_amend(self, study_uid):
        print("Version history")
        lock, amendment = build_dataset.VERSION_LOCK, build_dataset.AMENDMENT
        if not self.locked_versions(study_uid):
            reason = self.lookup_codelist_term_uid("Reason For Lock", lock["reason"])
            if reason is None:
                print(f"  FAILED: no Reason For Lock '{lock['reason']}'")
                self.failures += 1
                return
            major, minor = lock["protocol_header"]
            self.change(
                f"lock the study: {lock['description']}",
                lambda: self.post(
                    f"/studies/{study_uid}/locks",
                    {
                        "reason_for_change_uid": reason,
                        "change_description": lock["description"],
                        "protocol_header_major_version": major,
                        "protocol_header_minor_version": minor,
                    },
                ),
            )
        else:
            print("  ok: the study has a locked version")
        if self.dry_run or self.study_status(study_uid) == "LOCKED":
            reason = self.lookup_codelist_term_uid(
                "Reason For Unlock", amendment["unlock_reason"]
            )
            if reason is None:
                print(f"  FAILED: no Reason For Unlock '{amendment['unlock_reason']}'")
                self.failures += 1
                return
            self.change(
                f"unlock the study ({amendment['unlock_reason']})",
                lambda: self.post(
                    f"/studies/{study_uid}/unlocks", {"reason_for_change_uid": reason}
                ),
            )
        if self.dry_run:
            print(f"  would then make {amendment['description']}")
            return

        visit_numbers = {
            v["uid"].removeprefix("StudyVisit_"): v["unique_visit_number"]
            for v in self.exported("study-visits")
        }
        activities = {}
        for a in self.get(f"/studies/{study_uid}/study-activities"):
            activities.setdefault(a["activity"]["name"], a["study_activity_uid"])
        visits = {
            v["unique_visit_number"]: v
            for v in self.get(f"/studies/{study_uid}/study-visits")
        }
        have = {
            (s["study_activity_uid"], s["study_visit_uid"])
            for s in self.get(f"/studies/{study_uid}/study-activity-schedules")
        }
        print(f"  {amendment['description']}")
        for activity, visit_key in amendment["schedules"]:
            sa_uid = activities.get(activity)
            visit = visits.get(visit_numbers.get(visit_key))
            if sa_uid is None or visit is None:
                print(f"  FAILED: '{activity}' or visit {visit_key} not in the study")
                self.failures += 1
                continue
            if (sa_uid, visit["uid"]) in have:
                continue
            self.change(
                f"schedule '{activity}' at {visit['visit_name']}",
                lambda sa_uid=sa_uid, v=visit["uid"]: self.post(
                    f"/studies/{study_uid}/study-activity-schedules",
                    {"study_activity_uid": sa_uid, "study_visit_uid": v},
                ),
            )

    # -- entry points --------------------------------------------------------

    def prepare(self):
        self.ensure_units()
        self.ensure_category_terms()
        self.ensure_instance_terms()
        self.ensure_supplier_types()
        self.ensure_crf_codelists()

    def finish(self):
        study_uid = self.find_study()
        if study_uid is None:
            self.failures += 1
            return
        self.patch_study_metadata(study_uid)
        self.mark_key_criteria(study_uid)
        self.attach_footnotes(study_uid)
        self.assign_template_categories()
        self.extras(study_uid)
        self.verify(study_uid)


def main():
    parser = argparse.ArgumentParser(description="Fix-ups for the eCS-DS-001 import")
    parser.add_argument(
        "step",
        choices=[
            "prepare",
            "activities",
            "finish",
            "extras",
            "version",
            "verify",
            "all",
        ],
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="read only; print planned changes"
    )
    args = parser.parse_args()

    fixups = Fixups(dry_run=args.dry_run)
    if args.step in ("prepare", "all"):
        fixups.prepare()
    if args.step in ("activities", "all"):
        fixups.ensure_data_collected()
    if args.step in ("finish", "all"):
        fixups.finish()
    if args.step == "extras":
        study_uid = fixups.find_study()
        if study_uid is None:
            fixups.failures += 1
        else:
            fixups.patch_study_metadata(study_uid)
            fixups.extras(study_uid)
            fixups.verify(study_uid)
    if args.step == "version":
        study_uid = fixups.find_study()
        if study_uid is None:
            fixups.failures += 1
        else:
            fixups.lock_and_amend(study_uid)
    if args.step == "verify":
        study_uid = fixups.find_study()
        if study_uid is None:
            fixups.failures += 1
        else:
            fixups.verify(study_uid)
    if fixups.failures:
        print(f"{fixups.failures} step(s) failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
