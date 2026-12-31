from pathlib import Path
import pytest

from wavedotz.core.errors import Invalid
from wavedotz.storage.db import Database
from wavedotz.evaluation.suite import (
    GATES, add_case, blind_pairs, compare, evaluate, record_result, weighted_score,
)


def test_cases(tmp_path: Path) -> None:
    db = Database(tmp_path/"eval.db")
    try:
        id = add_case(db, "holdout", "Song", "a", {})
        add_case(db, "holdout", "song", "b", {})
        with pytest.raises(Invalid):
            add_case(db, "personalization", " Song ", "c", {})
        record_result(db, id, "1", "2", dict.fromkeys(GATES, True), {"sound": 4})
        assert db.one("SELECT human_score FROM eval_results")[0] == 4
    finally:
        db.close()


def test_gates_and_weights() -> None:
    gates = dict.fromkeys(GATES, True)
    assert weighted_score({"originality": 5, "technical": 1, "mix_master": None}) == 4.2
    assert weighted_score({}) is None
    assert evaluate(gates, {"sound": 5})["passed"]
    for gate in GATES:
        failed = evaluate({**gates, gate: False}, {"sound": 6})
        assert not failed["passed"] and failed["score"] is None
    assert not evaluate({}, {})["passed"]


def test_blind() -> None:
    pairs = [(f"baseline{i}", f"candidate{i}") for i in range(11)]
    public, key = blind_pairs(pairs, 42)
    assert (public, key) == blind_pairs(pairs, 42)
    assert "baseline" not in str(public) and "candidate" not in str(public)
    assert sum(key[p["A"]].startswith("baseline") for p in public) in {5, 6}
    assert compare([1, 2], [4, 5])["note"] == "Örneklem yetersiz"
