"""
Suggest CDISC Dataset Specializations for OSB ActivityInstances, and BCs for
OSB Activities.

Run after `import_cdisc_bcs_into_mdr` (which loads the BCs, specializations and
embeddings). Two stages per activity instance:

1. code      The instance's test code CT term is a BC (CDISC uses the NCIt code
             of the test as the BC id). Its specializations are the candidates,
             ranked by compatibility: SDTM domain, specimen, units, result type.
2. embedding For the rest: cosine similarity of the instance name to every BC
             name and every specialization name, fused, plus the same
             compatibility signals. Kept only above --threshold.

Each activity gets the BC most of its instances map to, else its own nearest BC
by name.

Suggestions are relationships on the ROOT nodes, so they survive new versions:

    (:ActivityInstanceRoot)-[:MAPS_TO_DATASET_SPECIALIZATION]->(:DatasetSpecialization)
    (:ActivityRoot)-[:MAPS_TO_BC]->(:BC)

with method, score, rank, status ('suggested'), mapped_at, mapped_by and the
signals behind the score. A re-run replaces only 'suggested' relationships; one
a person set to 'confirmed' or 'rejected' is never touched or duplicated.

--evaluate writes nothing. It takes the instances whose test code identifies
their BC (and, when unambiguous, their specialization) as ground truth, hides
the code, runs the embedding stage alone and reports how often it finds them,
per signal and per domain, and how its scores separate right from wrong.

Usage (from import_standards/):
    uv run poe map_cdisc_bcs [author_id] [--threshold 0.75] [--dry-run]
    uv run poe evaluate_cdisc_bc_mapping
"""

import argparse
import csv
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from operator import mul
from os import environ, makedirs, path

from src.scripts.utils import get_mdr_neo4j_driver

NEO4J_MDR_DATABASE = environ.get("NEO4J_MDR_DATABASE", "neo4j")
REPORTS_DIR = "reports"
MAX_SUGGESTIONS = 3
DEFAULT_THRESHOLD = 0.75
# How the instance-to-BC and instance-to-specialization similarities combine.
# "mean" puts the right specialization in the top 3 more often than "max" (see
# --evaluate); suggestions are reviewed as a top 3, so that is what counts.
DEFAULT_FUSION = "mean"

# Added to the fused cosine. Each signal is +1 (agrees), -1 (contradicts) or 0
# (unknown on either side). See --evaluate for what each one is worth.
DEFAULT_WEIGHTS = {"domain": 0.05, "specimen": 0.08, "units": 0.04, "result": 0.02}

# Sponsor-defined SDTM domains start with X, Y or Z; their CDISC counterpart
# lives in a standard domain, so a mismatch there says nothing.
SPONSOR_DOMAIN = re.compile(r"^[XYZ][A-Z]$")
STOP_WORDS = {"OR", "AND", "OF", "IN", "THE", "FOR", "TO", "WITH"}

INSTANCE_RESULT_KINDS = {
    "NumericFindings": "numeric",
    "CategoricFindings": "categoric",
    "TextualFindings": "text",
}

# --------------------------------------------------------------------------
# Features (pure, unit-tested)
# --------------------------------------------------------------------------


# Abbreviations OSB topic codes use for a specimen ("GLUC_UR").
SPECIMEN_ABBREVIATIONS = {"UR": "URINE", "BLD": "BLOOD"}


def words(*texts: str) -> set[str]:
    found = {
        w
        for text in texts
        if text
        for w in re.split(r"[^A-Z0-9]+", text.upper())
        if w and w not in STOP_WORDS
    }
    return found | {
        SPECIMEN_ABBREVIATIONS[w] for w in found & SPECIMEN_ABBREVIATIONS.keys()
    }


@dataclass
class Instance:
    uid: str
    topic_code: str
    name: str
    domain: str | None
    test_code_term: str | None
    unit_terms: set[str]
    result_kind: str | None
    activity_uids: list[str]
    vector: list[float] | None
    text_words: set[str] = field(default_factory=set)


@dataclass
class Specialization:
    uid: str
    bc_uid: str
    domain: str
    short_name: str
    specimen_words: set[str]
    unit_terms: set[str]
    result_kind: str | None
    vector: list[float] | None


def instance_from_record(record: dict) -> Instance:
    items = record["items"]
    by_class = defaultdict(list)
    for item in items:
        by_class[item["item_class"]].append(item)
    domain = next(
        (i["submission_value"] for i in by_class["domain"] if i["submission_value"]),
        None,
    )
    test_code = next((i["term"] for i in by_class["test_code"] if i["term"]), None)
    return Instance(
        uid=record["uid"],
        topic_code=record["topic_code"] or "",
        name=record["name"] or "",
        domain=domain,
        test_code_term=test_code,
        unit_terms={i["unit_term"] for i in items if i["unit_term"]},
        result_kind=INSTANCE_RESULT_KINDS.get(record["instance_class"]),
        activity_uids=record["activity_uids"],
        vector=record["vector"],
        text_words=words(record["topic_code"], record["name"]),
    )


def result_kind(data_type: str | None, codelist: str | None) -> str | None:
    """Result kind of a specialization's --ORRES variable."""
    if codelist:
        return "categoric"
    if data_type in ("float", "integer"):
        return "numeric"
    if data_type == "text":
        return "text"
    return None


def results_agree(left: str, right: str) -> bool:
    """Only numeric against non-numeric is a conflict: CDISC types many coded
    results (the "...PRES" presence tests) as free text without a codelist."""
    return (left == "numeric") == (right == "numeric")


def specialization_from_record(record: dict) -> Specialization:
    specimen, units, kind = set(), set(), None
    for v in record["variables"]:
        if v["class"] == "--SPEC":
            specimen |= words(v["assigned_value"], *(v["value_list"] or []))
        elif v["class"] in ("--ORRESU", "--STRESU"):
            units |= set(v["terms"])
        elif v["class"] == "--ORRES":
            kind = result_kind(v["data_type"], v["codelist"])
    return Specialization(
        uid=record["uid"],
        bc_uid=record["bc_uid"],
        domain=record["domain"],
        short_name=record["short_name"],
        specimen_words=specimen,
        unit_terms=units,
        result_kind=kind,
        vector=record["vector"],
    )


def _agreement(left: set, right: set) -> int:
    if not left or not right:
        return 0
    return 1 if left & right else -1


def signals(instance: Instance, spec: Specialization, specimen_vocabulary: set[str]):
    """+1 / 0 / -1 per compatibility signal between an instance and a specialization."""
    if not instance.domain or SPONSOR_DOMAIN.match(instance.domain):
        domain = 0
    else:
        domain = 1 if instance.domain == spec.domain else -1
    if instance.result_kind and spec.result_kind:
        result = 1 if results_agree(instance.result_kind, spec.result_kind) else -1
    else:
        result = 0
    return {
        "domain": domain,
        # OSB keeps the specimen in the topic code and name ("CREATININE_SERUM"),
        # not in an item, so it is read from there.
        "specimen": _agreement(
            instance.text_words & specimen_vocabulary, spec.specimen_words
        ),
        "units": _agreement(instance.unit_terms, spec.unit_terms),
        "result": result,
    }


def compatibility(sig: dict, weights: dict) -> float:
    return sum(weights.get(name, 0.0) * value for name, value in sig.items())


def cosine(a: list[float], b: list[float]) -> float:
    # All vectors are L2-normalised when computed, so the dot product is the cosine.
    return sum(map(mul, a, b))


def fuse(sim_bc: float | None, sim_dss: float | None, how: str) -> float:
    available = [s for s in (sim_bc, sim_dss) if s is not None]
    if not available:
        return 0.0
    if how == "bc":
        return sim_bc if sim_bc is not None else 0.0
    if how == "dss":
        return sim_dss if sim_dss is not None else 0.0
    if how == "mean":
        return sum(available) / len(available)
    return max(available)


@dataclass
class Candidate:
    spec: Specialization
    score: float
    sim_bc: float | None
    sim_dss: float | None
    signals: dict


def rank_by_code(
    instance: Instance,
    specs_by_bc: dict[str, list[Specialization]],
    specimen_vocabulary: set[str],
    weights: dict,
) -> list[Candidate]:
    candidates = [
        Candidate(spec, 1.0 + compatibility(sig, weights), None, None, sig)
        for spec in specs_by_bc.get(instance.test_code_term or "", [])
        for sig in [signals(instance, spec, specimen_vocabulary)]
    ]
    return sorted(candidates, key=lambda c: (-c.score, c.spec.uid))


def rank_by_embedding(
    instance: Instance,
    specs: list[Specialization],
    bc_vectors: dict[str, list[float]],
    specimen_vocabulary: set[str],
    weights: dict,
    fusion: str = DEFAULT_FUSION,
) -> list[Candidate]:
    if not instance.vector:
        return []
    bc_sims = {uid: cosine(instance.vector, v) for uid, v in bc_vectors.items()}
    candidates = []
    for spec in specs:
        sim_bc = bc_sims.get(spec.bc_uid)
        sim_dss = cosine(instance.vector, spec.vector) if spec.vector else None
        sig = signals(instance, spec, specimen_vocabulary)
        score = fuse(sim_bc, sim_dss, fusion) + compatibility(sig, weights)
        candidates.append(Candidate(spec, score, sim_bc, sim_dss, sig))
    return sorted(candidates, key=lambda c: (-c.score, c.spec.uid))


def is_unambiguous(candidates: list[Candidate]) -> bool:
    return len(candidates) == 1 or (
        len(candidates) > 1 and candidates[0].score > candidates[1].score
    )


def activity_bcs(
    instance_choices: dict[str, str],
    instances: list[Instance],
) -> dict[str, tuple[str, float]]:
    """Activity uid -> (BC uid, share of its mapped instances that agree)."""
    votes = defaultdict(Counter)
    for instance in instances:
        bc_uid = instance_choices.get(instance.uid)
        if bc_uid:
            for activity_uid in instance.activity_uids:
                votes[activity_uid][bc_uid] += 1
    result = {}
    for activity_uid, counter in votes.items():
        (bc_uid, n), *_ = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
        result[activity_uid] = (bc_uid, n / sum(counter.values()))
    return result


# --------------------------------------------------------------------------
# Database access
# --------------------------------------------------------------------------

INSTANCES_QUERY = """
MATCH (ir:ActivityInstanceRoot)-[:LATEST]->(iv:ActivityInstanceValue)
OPTIONAL MATCH (iv)-[:ACTIVITY_INSTANCE_CLASS]->(:ActivityInstanceClassRoot)-[:LATEST]->(cls)
OPTIONAL MATCH (ir)-[:HAS_GROUPING_ROOT]->(:ActivityInstanceGroupingRoot)-[:LATEST]->
      (:ActivityInstanceGroupingValue)-[:HAS_ACTIVITY]->(:ActivityGrouping)
      <-[:HAS_GROUPING]-(:ActivityValue)<-[:LATEST]-(ar:ActivityRoot)
WITH ir, iv, cls, collect(DISTINCT ar.uid) AS activity_uids
CALL (iv) {
  OPTIONAL MATCH (iv)-[:CONTAINS_ACTIVITY_ITEM]->(ai:ActivityItem)
        <-[:HAS_ACTIVITY_ITEM]-(:ActivityItemClassRoot)-[:LATEST]->(aic)
  OPTIONAL MATCH (ai)-[:HAS_CT_TERM]->(ctx:CTTermContext)-[:HAS_SELECTED_TERM]->(t:CTTermRoot)
  OPTIONAL MATCH (ctx)-[:HAS_SELECTED_CODELIST]->(:CTCodelistRoot)-[:HAS_TERM]->
        (ct:CTCodelistTerm)-[:HAS_TERM_ROOT]->(t)
  OPTIONAL MATCH (ai)-[:HAS_UNIT_DEFINITION]->(:UnitDefinitionRoot)-[:LATEST]->
        (:UnitDefinitionValue)-[:HAS_CT_UNIT]->(:CTTermContext)-[:HAS_SELECTED_TERM]->(ut:CTTermRoot)
  RETURN collect(DISTINCT {item_class: aic.name, term: t.uid,
                           submission_value: ct.submission_value, unit_term: ut.uid}) AS items
}
RETURN ir.uid AS uid, iv.topic_code AS topic_code, iv.name AS name,
       cls.name AS instance_class, activity_uids, items,
       iv.embedding_no_def AS vector
ORDER BY uid
"""

SPECIALIZATIONS_QUERY = """
MATCH (s:DatasetSpecialization)-[:SPECIALIZES]->(b:BC)
OPTIONAL MATCH (s)-[:HAS_VARIABLE]->(v:DatasetSpecializationVariable)-[:IS_VARIABLE_CLASS]->(vc:VariableClass)
WHERE vc.uid IN ['--SPEC', '--ORRESU', '--STRESU', '--ORRES']
OPTIONAL MATCH (v)-[:HAS_ASSIGNED_TERM|ALLOWS_TERM]->(t:CTTermRoot)
WITH s, b, v, vc, collect(DISTINCT t.uid) AS terms
WITH s, b, collect(CASE WHEN v IS NULL THEN NULL ELSE {
        class: vc.uid, assigned_value: v.assigned_value, value_list: v.value_list,
        data_type: v.data_type, codelist: v.codelist, terms: terms} END) AS variables
RETURN s.uid AS uid, b.uid AS bc_uid, s.domain AS domain, s.short_name AS short_name,
       s.embedding AS vector, variables
ORDER BY uid
"""

BC_VECTORS_QUERY = """
MATCH (b:BC) WHERE b.embedding_no_def IS NOT NULL
RETURN b.uid AS uid, b.short_name AS short_name, b.embedding_no_def AS vector
"""

ACTIVITIES_QUERY = """
MATCH (ar:ActivityRoot)-[:LATEST]->(av:ActivityValue)
RETURN ar.uid AS uid, av.name AS name, av.embedding AS vector
"""

CLEAR_INSTANCE_SUGGESTIONS = """
UNWIND $uids AS uid
MATCH (:ActivityInstanceRoot {uid: uid})-[m:MAPS_TO_DATASET_SPECIALIZATION]->()
WHERE m.status = 'suggested'
DELETE m
RETURN count(m) AS count
"""

CLEAR_ACTIVITY_SUGGESTIONS = """
UNWIND $uids AS uid
MATCH (:ActivityRoot {uid: uid})-[m:MAPS_TO_BC]->()
WHERE m.status = 'suggested'
DELETE m
RETURN count(m) AS count
"""

WRITE_INSTANCE_SUGGESTIONS = """
UNWIND $rows AS row
MATCH (r:ActivityInstanceRoot {uid: row.from_uid})
MATCH (s:DatasetSpecialization {uid: row.to_uid})
WHERE NOT EXISTS { (r)-[:MAPS_TO_DATASET_SPECIALIZATION]->(s) }
CREATE (r)-[m:MAPS_TO_DATASET_SPECIALIZATION]->(s)
SET m = row.properties, m.status = 'suggested', m.mapped_at = datetime(),
    m.mapped_by = $author
RETURN count(m) AS count
"""

WRITE_ACTIVITY_SUGGESTIONS = """
UNWIND $rows AS row
MATCH (r:ActivityRoot {uid: row.from_uid})
MATCH (b:BC {uid: row.to_uid})
WHERE NOT EXISTS { (r)-[:MAPS_TO_BC]->(b) }
CREATE (r)-[m:MAPS_TO_BC]->(b)
SET m = row.properties, m.status = 'suggested', m.mapped_at = datetime(),
    m.mapped_by = $author
RETURN count(m) AS count
"""


def fetch(driver) -> dict:
    def run(query):
        records, _, _ = driver.execute_query(query, database_=NEO4J_MDR_DATABASE)
        return [r.data() for r in records]

    instances = [instance_from_record(r) for r in run(INSTANCES_QUERY)]
    specs = [specialization_from_record(r) for r in run(SPECIALIZATIONS_QUERY)]
    bcs = run(BC_VECTORS_QUERY)
    return {
        "instances": instances,
        "specs": specs,
        "bc_vectors": {r["uid"]: r["vector"] for r in bcs},
        "bc_names": {r["uid"]: r["short_name"] for r in bcs},
        "activities": run(ACTIVITIES_QUERY),
    }


# --------------------------------------------------------------------------
# Mapping
# --------------------------------------------------------------------------


@dataclass
class Suggestion:
    instance: Instance
    method: str
    candidates: list[Candidate]


def suggest(data: dict, threshold: float, weights: dict) -> list[Suggestion]:
    specs = data["specs"]
    specs_by_bc = defaultdict(list)
    for spec in specs:
        specs_by_bc[spec.bc_uid].append(spec)
    vocabulary = set().union(*(s.specimen_words for s in specs))

    suggestions = []
    for instance in data["instances"]:
        by_code = rank_by_code(instance, specs_by_bc, vocabulary, weights)
        if by_code:
            suggestions.append(Suggestion(instance, "code", by_code[:MAX_SUGGESTIONS]))
            continue
        by_embedding = [
            c
            for c in rank_by_embedding(
                instance, specs, data["bc_vectors"], vocabulary, weights
            )[:MAX_SUGGESTIONS]
            if c.score >= threshold
        ]
        suggestions.append(Suggestion(instance, "embedding", by_embedding))
    return suggestions


def suggest_activities(
    data: dict, suggestions: list[Suggestion], threshold: float
) -> list[dict]:
    choices = {
        s.instance.uid: s.candidates[0].spec.bc_uid for s in suggestions if s.candidates
    }
    voted = activity_bcs(choices, data["instances"])
    rows = []
    for activity in data["activities"]:
        if activity["uid"] in voted:
            bc_uid, share = voted[activity["uid"]]
            rows.append(
                {
                    "from_uid": activity["uid"],
                    "to_uid": bc_uid,
                    "name": activity["name"],
                    "properties": {"method": "instances", "score": share, "rank": 1},
                }
            )
        elif activity["vector"]:
            sims = sorted(
                (
                    (cosine(activity["vector"], v), uid)
                    for uid, v in data["bc_vectors"].items()
                ),
                reverse=True,
            )
            score, bc_uid = sims[0]
            if score >= threshold:
                rows.append(
                    {
                        "from_uid": activity["uid"],
                        "to_uid": bc_uid,
                        "name": activity["name"],
                        "properties": {
                            "method": "embedding",
                            "score": score,
                            "rank": 1,
                        },
                    }
                )
    return rows


def suggestion_rows(suggestions: list[Suggestion]) -> list[dict]:
    rows = []
    for s in suggestions:
        for rank, c in enumerate(s.candidates, start=1):
            properties = {
                "method": s.method,
                "score": round(c.score, 4),
                "rank": rank,
                **{f"signal_{k}": v for k, v in c.signals.items()},
            }
            if c.sim_bc is not None:
                properties["similarity_bc"] = round(c.sim_bc, 4)
            if c.sim_dss is not None:
                properties["similarity_specialization"] = round(c.sim_dss, 4)
            rows.append(
                {
                    "from_uid": s.instance.uid,
                    "to_uid": c.spec.uid,
                    "properties": properties,
                }
            )
    return rows


def write_review_csv(
    suggestions: list[Suggestion], bc_names: dict[str, str], file_path: str
):
    makedirs(path.dirname(file_path), exist_ok=True)
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        header = ["instance_uid", "topic_code", "name", "domain", "method"]
        for rank in range(1, MAX_SUGGESTIONS + 1):
            header += [
                f"specialization_{rank}",
                f"name_{rank}",
                f"bc_{rank}",
                f"score_{rank}",
            ]
        writer.writerow(header)
        for s in suggestions:
            row = [
                s.instance.uid,
                s.instance.topic_code,
                s.instance.name,
                s.instance.domain,
                s.method,
            ]
            for c in s.candidates:
                row += [
                    c.spec.uid,
                    c.spec.short_name,
                    bc_names.get(c.spec.bc_uid, c.spec.bc_uid),
                    round(c.score, 3),
                ]
            writer.writerow(row)
    print(f"== Review file: {file_path}")


def map_instances(author_id: str, threshold: float, dry_run: bool):
    start = time.time()
    driver = get_mdr_neo4j_driver()
    try:
        data = fetch(driver)
        suggestions = suggest(data, threshold, DEFAULT_WEIGHTS)
        activity_rows = suggest_activities(data, suggestions, threshold)
        instance_rows = suggestion_rows(suggestions)

        methods = Counter(s.method if s.candidates else "none" for s in suggestions)
        print(f"== {len(suggestions)} activity instances: {dict(methods)}")
        print(
            f"== {len(activity_rows)} of {len(data['activities'])} activities get a BC: "
            f"{dict(Counter(r['properties']['method'] for r in activity_rows))}"
        )
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        write_review_csv(
            suggestions,
            data["bc_names"],
            path.join(REPORTS_DIR, f"cdisc_bc_mapping_{stamp}.csv"),
        )
        if dry_run:
            print("== Dry run: nothing written")
            return
        instance_uids = [i.uid for i in data["instances"]]
        activity_uids = [a["uid"] for a in data["activities"]]
        with driver.session(database=NEO4J_MDR_DATABASE) as session:
            cleared = session.execute_write(
                lambda tx: tx.run(
                    CLEAR_INSTANCE_SUGGESTIONS, uids=instance_uids
                ).single()["count"]
            ) + session.execute_write(
                lambda tx: tx.run(
                    CLEAR_ACTIVITY_SUGGESTIONS, uids=activity_uids
                ).single()["count"]
            )
            written = session.execute_write(
                lambda tx: tx.run(
                    WRITE_INSTANCE_SUGGESTIONS, rows=instance_rows, author=author_id
                ).single()["count"]
            )
            written_bc = session.execute_write(
                lambda tx: tx.run(
                    WRITE_ACTIVITY_SUGGESTIONS, rows=activity_rows, author=author_id
                ).single()["count"]
            )
        print(
            f"== Cleared {cleared} previous suggestions; wrote {written} "
            f"MAPS_TO_DATASET_SPECIALIZATION and {written_bc} MAPS_TO_BC"
        )
    finally:
        driver.close()
    print(f"== Done in {round(time.time() - start, 1)} s")


# --------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------


def gold_standard(data: dict, weights: dict) -> list[tuple[Instance, str, str | None]]:
    """(instance, BC uid, specialization uid or None) for code-identified instances."""
    specs_by_bc = defaultdict(list)
    for spec in data["specs"]:
        specs_by_bc[spec.bc_uid].append(spec)
    vocabulary = set().union(*(s.specimen_words for s in data["specs"]))
    gold = []
    for instance in data["instances"]:
        if instance.test_code_term in data["bc_vectors"]:
            ranked = rank_by_code(instance, specs_by_bc, vocabulary, weights)
            spec_uid = ranked[0].spec.uid if is_unambiguous(ranked) else None
            gold.append((instance, instance.test_code_term, spec_uid))
    return gold


def rank_of(target: str, ordered: list[str]) -> int | None:
    try:
        return ordered.index(target) + 1
    except ValueError:
        return None


def metrics(ranks: list[int | None]) -> dict:
    n = len(ranks) or 1
    return {
        "n": len(ranks),
        "top1": sum(1 for r in ranks if r == 1) / n,
        "top3": sum(1 for r in ranks if r and r <= 3) / n,
        "top10": sum(1 for r in ranks if r and r <= 10) / n,
        "mrr": sum(1 / r for r in ranks if r) / n,
    }


def print_table(title: str, rows: list[tuple[str, dict]]):
    print(f"\n{title}")
    print(f"  {'variant':<44}{'n':>4}{'top1':>8}{'top3':>8}{'top10':>8}{'MRR':>7}")
    for label, m in rows:
        print(
            f"  {label:<44}{m['n']:>4}{m['top1']:>8.1%}{m['top3']:>8.1%}"
            f"{m['top10']:>8.1%}{m['mrr']:>7.3f}"
        )


def evaluate():
    driver = get_mdr_neo4j_driver()
    try:
        data = fetch(driver)
    finally:
        driver.close()
    specs = data["specs"]
    vocabulary = set().union(*(s.specimen_words for s in specs))
    gold = gold_standard(data, DEFAULT_WEIGHTS)
    gold_spec = [(i, bc, s) for i, bc, s in gold if s]
    print(
        f"== Ground truth: {len(gold)} instances whose test code is a BC; "
        f"{len(gold_spec)} of them with one unambiguous specialization"
    )
    print(f"   domains: {dict(Counter(i.domain for i, _, _ in gold))}")

    no_weights = dict.fromkeys(DEFAULT_WEIGHTS, 0.0)
    variants = {
        "BC name only": ("bc", no_weights),
        "specialization name only": ("dss", no_weights),
        "max(BC, specialization)": ("max", no_weights),
        "mean(BC, specialization)": ("mean", no_weights),
        "max + all signals": ("max", DEFAULT_WEIGHTS),
        "mean + all signals (default)": ("mean", DEFAULT_WEIGHTS),
    }
    for signal in DEFAULT_WEIGHTS:
        variants[f"mean + all signals except {signal}"] = (
            "mean",
            {**DEFAULT_WEIGHTS, signal: 0.0},
        )

    bc_rows, spec_rows, rankings = [], [], {}
    for label, (fusion, weights) in variants.items():
        bc_ranks, spec_ranks = [], []
        for instance, bc_uid, spec_uid in gold:
            ranked = rank_by_embedding(
                instance, specs, data["bc_vectors"], vocabulary, weights, fusion
            )
            rankings[(label, instance.uid)] = ranked
            bc_order = list(dict.fromkeys(c.spec.bc_uid for c in ranked))
            bc_ranks.append(rank_of(bc_uid, bc_order))
            if spec_uid:
                spec_ranks.append(rank_of(spec_uid, [c.spec.uid for c in ranked]))
        bc_rows.append((label, metrics(bc_ranks)))
        spec_rows.append((label, metrics(spec_ranks)))

    print_table("== Finding the right BC (embedding stage alone, code hidden)", bc_rows)
    print_table("== Finding the right specialization", spec_rows)

    default = "mean + all signals (default)"
    per_domain = defaultdict(list)
    for instance, _, spec_uid in gold_spec:
        order = [c.spec.uid for c in rankings[(default, instance.uid)]]
        per_domain[instance.domain].append(rank_of(spec_uid, order))
    print_table(
        "== Right specialization per domain (default)",
        [
            (d or "-", metrics(r))
            for d, r in sorted(per_domain.items(), key=lambda kv: kv[0] or "")
        ],
    )

    # Calibration: does the rank-1 score tell right from wrong?
    right, wrong = [], []
    for instance, _, spec_uid in gold_spec:
        top = rankings[(default, instance.uid)][0]
        (right if top.spec.uid == spec_uid else wrong).append(top.score)
    others = [
        rank_by_embedding(i, specs, data["bc_vectors"], vocabulary, DEFAULT_WEIGHTS)
        for i in data["instances"]
        if i.test_code_term not in data["bc_vectors"]
    ]
    other_tops = [r[0].score for r in others if r]
    print("\n== Rank-1 score by threshold (default variant)")
    print(
        f"  {'threshold':>10}{'gold kept':>11}{'precision':>11}"
        f"{'non-gold kept':>15}  (non-gold: {len(other_tops)} instances, no code match)"
    )
    for threshold in (0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9):
        kept_right = sum(1 for s in right if s >= threshold)
        kept_wrong = sum(1 for s in wrong if s >= threshold)
        kept = kept_right + kept_wrong
        print(
            f"  {threshold:>10.2f}{kept:>6} / {len(right) + len(wrong):<3}"
            f"{(kept_right / kept if kept else 0):>10.1%}"
            f"{sum(1 for s in other_tops if s >= threshold):>9} / {len(other_tops)}"
        )

    # Misses, for reading
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    file_path = path.join(REPORTS_DIR, f"cdisc_bc_mapping_evaluation_{stamp}.csv")
    makedirs(REPORTS_DIR, exist_ok=True)
    with open(file_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "instance_uid",
                "topic_code",
                "name",
                "domain",
                "gold_bc",
                "gold_specialization",
                "rank_of_gold",
                "top1",
                "top1_name",
                "top1_score",
                "top2",
                "top3",
            ]
        )
        for instance, bc_uid, spec_uid in gold:
            ranked = rankings[(default, instance.uid)]
            order = [c.spec.uid for c in ranked]
            writer.writerow(
                [
                    instance.uid,
                    instance.topic_code,
                    instance.name,
                    instance.domain,
                    bc_uid,
                    spec_uid,
                    rank_of(spec_uid, order) if spec_uid else "",
                    ranked[0].spec.uid,
                    ranked[0].spec.short_name,
                    round(ranked[0].score, 3),
                    ranked[1].spec.uid,
                    ranked[2].spec.uid,
                ]
            )
    print(f"\n== Per-instance evaluation: {file_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("author_id", nargs="?", default="CDISC_BC_MAPPING")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    if args.evaluate:
        evaluate()
    else:
        map_instances(args.author_id, args.threshold, args.dry_run)


if __name__ == "__main__":
    main()
