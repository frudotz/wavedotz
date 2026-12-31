import json
import random
from collections.abc import Iterable, Mapping, Sequence
from statistics import mean
from typing import Any

from wavedotz.core.contracts import new_id, now
from wavedotz.core.errors import Invalid
from wavedotz.storage.db import Database

GATES = {"source_preserved", "authorized", "export_verified", "project_opens", "delivery_ok"}
WEIGHTS = {"originality": 20, "groove_harmony": 15, "sound": 15, "arrangement": 15,
           "mix_master": 20, "brief": 10, "technical": 5}


def add_case(db: Database, split: str, song_group: str, fixture: str,
             constraints: Mapping[str, Any], case_id: str | None = None) -> str:
    group = song_group.strip().casefold()
    if not group or split not in {"personalization", "holdout"}:
        raise Invalid("Geçersiz grup veya küme")
    id = case_id or new_id("case")
    with db.tx() as conn:
        if db.one("SELECT 1 FROM eval_cases WHERE song_group=? AND split<>?", (group, split)):
            raise Invalid("Aynı şarkı iki kümeye ayrılamaz")
        conn.execute("INSERT INTO eval_cases VALUES(?,?,?,?,?)",
                     (id, split, group, fixture, json.dumps(dict(constraints))))
    return id


def weighted_score(ratings: Mapping[str, float | None]) -> float | None:
    total = weight = 0
    for name, value in ratings.items():
        if value is None:
            continue
        if name not in WEIGHTS or isinstance(value, bool) or not 1 <= value <= 5:
            raise Invalid("Geçersiz rubrik puanı")
        total += value * WEIGHTS[name]
        weight += WEIGHTS[name]
    return total / weight if weight else None


def evaluate(gates: Mapping[str, bool], ratings: Mapping[str, float | None]) -> dict[str, Any]:
    failed = sorted(k for k in GATES.union(gates) if gates.get(k) is not True)
    return {"passed": not failed, "failed_gates": failed,
            "score": None if failed else weighted_score(ratings)}


def record_result(db: Database, case_id: str, suite_version: str, policy_version: str,
                  gates: dict[str, bool], ratings: dict[str, float | None],
                  metrics: dict[str, Any] | None = None) -> str:
    result = evaluate(gates, ratings)
    id = new_id("eval")
    with db.tx() as conn:
        if not db.one("SELECT 1 FROM eval_cases WHERE id=?", (case_id,)):
            raise Invalid("Değerlendirme vakası yok")
        data = dict(metrics or {}, gates=gates, ratings=ratings)
        conn.execute("INSERT INTO eval_results VALUES(?,?,?,?,?,?,?,?)",
                     (id, suite_version, policy_version, case_id, json.dumps(data),
                      result["passed"], result["score"], now()))
    return id


def blind_pairs(pairs: Iterable[tuple[str, str]], seed: int) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Kör listede yalnız kodlar bulunur. Kaynaklar ayrı anahtarla çözülür."""
    rng = random.Random(seed)
    items = list(pairs)
    rng.shuffle(items)
    flips = [bool(i % 2) for i in range(len(items))]
    if len(items) % 2:
        flips[-1] = bool(rng.getrandbits(1))
    rng.shuffle(flips)
    public, key = [], {}
    for i, (pair, flip) in enumerate(zip(items, flips)):
        a, b = f"{i+1:04}A", f"{i+1:04}B"
        key[a], key[b] = pair[::-1] if flip else pair
        public.append({"A": a, "B": b})
    return public, key


def compare(baseline: Sequence[float], candidate: Sequence[float]) -> dict[str, Any]:
    if len(baseline) != len(candidate):
        raise Invalid("Eşleşmiş ölçüm gerekli")
    n = len(baseline)
    delta = mean(b-a for a, b in zip(baseline, candidate)) if n else None
    return {"n": n, "baseline": mean(baseline) if n else None,
            "candidate": mean(candidate) if n else None, "delta": delta,
            "note": "Örneklem yetersiz" if n < 20 else "Betimsel fark, kör tekrar gerekli"}
