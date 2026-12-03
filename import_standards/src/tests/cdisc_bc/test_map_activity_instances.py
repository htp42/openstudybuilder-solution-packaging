import pytest

from src.scripts.import_scripts.cdisc_bc import map_activity_instances as m
from src.scripts.import_scripts.cdisc_bc.embeddings import model_input

VOCABULARY = {"SERUM", "PLASMA", "URINE", "BLOOD"}


def unit(*values):
    norm = sum(v * v for v in values) ** 0.5
    return [v / norm for v in values]


def instance(**overrides):
    values = {
        "uid": "ActivityInstance_1",
        "topic_code": "CREATININE_SERUM",
        "name": "Creatinine, Biochemistry",
        "domain": "LB",
        "test_code_term": "C64547",
        "unit_terms": {"C67015"},
        "result_kind": "numeric",
        "activity_uids": ["Activity_1"],
        "vector": unit(1.0, 0.0, 0.0),
    }
    values.update(overrides)
    values["text_words"] = m.words(values["topic_code"], values["name"])
    return m.Instance(**values)


def spec(uid, bc_uid="C64547", **overrides):
    values = {
        "uid": uid,
        "bc_uid": bc_uid,
        "domain": "LB",
        "short_name": uid,
        "specimen_words": set(),
        "unit_terms": set(),
        "result_kind": None,
        "vector": None,
    }
    values.update(overrides)
    return m.Specialization(**values)


CREATSERPL = spec(
    "CREATSERPL",
    specimen_words={"SERUM", "PLASMA"},
    unit_terms={"C67015"},
    result_kind="numeric",
    vector=unit(0.9, 0.1, 0.0),
)
CREATURIN = spec(
    "CREATURIN",
    specimen_words={"URINE"},
    unit_terms={"C67015"},
    result_kind="numeric",
    vector=unit(0.9, 0.0, 0.1),
)


def test_words_drop_stop_words_and_punctuation():
    assert m.words("SERUM OR PLASMA", "Creatinine, in-Urine") == {
        "SERUM",
        "PLASMA",
        "CREATININE",
        "URINE",
    }


def test_words_expand_specimen_abbreviations():
    assert m.words("GLUC_UR") == {"GLUC", "UR", "URINE"}


def test_signals_read_specimen_from_topic_code_and_name():
    signals = m.signals(instance(), CREATSERPL, VOCABULARY)
    assert signals == {"domain": 1, "specimen": 1, "units": 1, "result": 1}
    assert m.signals(instance(), CREATURIN, VOCABULARY)["specimen"] == -1


def test_signals_are_neutral_when_one_side_is_unknown():
    unknown = instance(
        topic_code="CREATININE", name="Creatinine", unit_terms=set(), result_kind=None
    )
    assert m.signals(unknown, CREATURIN, VOCABULARY) == {
        "domain": 1,
        "specimen": 0,
        "units": 0,
        "result": 0,
    }


def test_coded_and_free_text_results_agree_numeric_does_not():
    presence = spec("CREATURINPRES", specimen_words={"URINE"}, result_kind="text")
    dipstick = instance(topic_code="CREAT_UR", result_kind="categoric")
    assert m.signals(dipstick, presence, VOCABULARY)["result"] == 1
    assert m.signals(dipstick, CREATURIN, VOCABULARY)["result"] == -1


def test_sponsor_domains_say_nothing_about_the_cdisc_domain():
    assert m.signals(instance(domain="ZA"), CREATSERPL, VOCABULARY)["domain"] == 0
    assert m.signals(instance(domain="FA"), CREATSERPL, VOCABULARY)["domain"] == -1


@pytest.mark.parametrize(
    "how,expected",
    [("bc", 0.8), ("dss", 0.6), ("max", 0.8), ("mean", 0.7)],
)
def test_fuse(how, expected):
    assert m.fuse(0.8, 0.6, how) == pytest.approx(expected)


def test_fuse_with_one_side_missing():
    assert m.fuse(None, 0.6, "mean") == pytest.approx(0.6)
    assert m.fuse(None, None, "max") == 0.0


def test_code_stage_ranks_the_specimen_that_matches_first():
    ranked = m.rank_by_code(
        instance(),
        {"C64547": [CREATURIN, CREATSERPL]},
        VOCABULARY,
        m.DEFAULT_WEIGHTS,
    )
    assert [c.spec.uid for c in ranked] == ["CREATSERPL", "CREATURIN"]
    assert m.is_unambiguous(ranked)


def test_code_stage_is_ambiguous_when_nothing_tells_siblings_apart():
    plain = instance(topic_code="CREATININE", name="Creatinine")
    ranked = m.rank_by_code(
        plain, {"C64547": [CREATURIN, CREATSERPL]}, VOCABULARY, m.DEFAULT_WEIGHTS
    )
    assert not m.is_unambiguous(ranked)
    assert m.rank_by_code(instance(test_code_term="C999"), {}, VOCABULARY, {}) == []


def test_embedding_stage_combines_similarity_and_signals():
    bc_vectors = {"C64547": unit(1.0, 0.0, 0.0), "C00001": unit(0.0, 1.0, 0.0)}
    other = spec("OTHER", bc_uid="C00001", vector=unit(0.0, 1.0, 0.0))
    ranked = m.rank_by_embedding(
        instance(test_code_term=None),
        [other, CREATURIN, CREATSERPL],
        bc_vectors,
        VOCABULARY,
        m.DEFAULT_WEIGHTS,
        "mean",
    )
    assert [c.spec.uid for c in ranked] == ["CREATSERPL", "CREATURIN", "OTHER"]
    top = ranked[0]
    assert top.sim_bc == pytest.approx(1.0)
    assert top.score == pytest.approx(
        (1.0 + top.sim_dss) / 2 + sum(m.DEFAULT_WEIGHTS.values())
    )
    assert (
        m.rank_by_embedding(
            instance(vector=None), [CREATSERPL], bc_vectors, VOCABULARY, {}
        )
        == []
    )


def test_activity_takes_the_bc_most_of_its_instances_map_to():
    instances = [
        instance(uid="I1", activity_uids=["A1"]),
        instance(uid="I2", activity_uids=["A1"]),
        instance(uid="I3", activity_uids=["A1", "A2"]),
    ]
    choices = {"I1": "C1", "I2": "C1", "I3": "C2"}
    assert m.activity_bcs(choices, instances) == {
        "A1": ("C1", pytest.approx(2 / 3)),
        "A2": ("C2", 1.0),
    }


def test_metrics():
    result = m.metrics([1, 2, None, 11])
    assert result["n"] == 4
    assert result["top1"] == 0.25
    assert result["top3"] == 0.5
    assert result["top10"] == 0.5
    assert result["mrr"] == pytest.approx((1 + 1 / 2 + 1 / 11) / 4)
    assert m.rank_of("b", ["a", "b"]) == 2
    assert m.rank_of("z", ["a"]) is None


def test_single_token_texts_are_repeated_before_encoding():
    assert model_input("Leukocytes", 1) == "Leukocytes (Leukocytes)"
    assert model_input("Systolic Blood Pressure", 3) == "Systolic Blood Pressure"
