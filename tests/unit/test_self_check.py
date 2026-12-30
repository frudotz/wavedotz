"""Değişikliğin eski ve yeni hâlini dinletip düzeltme; işlerin modellere dağıtımı."""
import json

import pytest

from auralith.core.config import Config
from auralith.core.contracts import Role
from auralith.orchestrator import routing
from auralith.providers.base import Completion

NOTE = {"pitch": 60, "start_beat": 0, "length_beat": 1, "velocity": 0.8}


def beat(velocity=0.8, pattern=1, **more):
    return {"summary": "Ritim", "operations": [
        {"type": "write_notes", "pattern": pattern, "channel": 0, "notes": [{**NOTE, "velocity": velocity}]}], **more}


@pytest.fixture
def hearing(studio):
    def make(verdicts, *answers, cloud=True):
        st = studio(*answers)
        cfg = st.http.get("/v1/config").json()
        cfg["privacy"]["cloud_audio"] = cloud
        assert st.http.put("/v1/config", json=cfg).status_code == 200
        st.seen = []

        def listen(folder, prompt, *a):
            st.seen.append((sorted(f.name for f in folder.iterdir()), prompt))
            return Completion(verdicts.pop(0))
        st.model.listen = listen
        return st
    return make


def finish(st, run):
    return st.decide(run) if run["status"] == "awaiting_approval" else run


def test_old_and_new_are_compared_and_a_weak_change_is_fixed(hearing):
    st = hearing(["KARAR: DÜZELT\nKick zayıf.", "KARAR: GEÇER\nİyi."], beat(), beat(1.0))
    run = finish(st, st.run("ritmi sertleştir"))
    assert run["status"] == "done" and [s[0] for s in st.seen] == [["eski.wav", "yeni.wav"]] * 2
    assert "Kick zayıf." in st.model.prompts[1] and "before the change" in st.seen[0][1]
    assert [t for t in st.types(run) if t in ("approval.requested", "beat.heard")].count("beat.heard") == 2
    assert st.types(run).count("approval.requested") <= 1  # düzeltme için yeniden sorulmaz
    first = [r for r in st.s.store.runs(run["project_id"]) if r["id"] == run["id"]][0]
    assert first["base_revision"] == 1  # "geri al" en baştaki hâle döner
    takes = [e.data["takes"] for e in st.s.store.events(run["id"]) if e.type == "beat.heard"][-1]
    assert set(takes) == {"old", "new"} and len(takes["new"]["peaks"]) == 32
    got = st.http.get(f"/v1/artifacts/{takes['old']['id']}/audio")
    assert got.status_code == 200 and got.content[:4] == b"RIFF"
    listed = st.http.get("/v1/artifacts", params={"project_id": run["project_id"]}).json()
    assert "take" not in {a["kind"] for a in listed}  # ses arşivini doldurmaz
    st.s.store.drop_takes(run["project_id"], 1)
    assert st.http.get(f"/v1/artifacts/{takes['new']['id']}/audio").status_code == 404
    assert len(list((st.s.store.home / "artifacts" / run["project_id"]).glob("take*.wav"))) == 1


def test_matter_of_taste_is_asked(hearing):
    st = hearing(["KARAR: SOR\nEskisi daha yumuşaktı."], beat())
    run = finish(st, st.run("ritmi değiştir"))
    assert run["status"] == "done" and "Eskisi daha yumuşaktı." in run["summary"] and "geri mi alayım" in run["summary"]
    assert len(st.model.prompts) == 1


def test_fixing_stops_after_two_rounds_and_tells_the_user(hearing):
    st = hearing(["KARAR: DÜZELT\nx"] * 9, beat(), beat(0.9), beat(1.0), beat(0.7))
    run = finish(st, st.run("ritmi değiştir"))
    assert run["status"] == "done" and "emin olamadım" in run["summary"] and len(st.model.prompts) == 3 and len(st.seen) == 3


def test_fix_outside_the_change_needs_approval(hearing):
    far = {"summary": "Hız", "operations": [{"type": "set_tempo", "bpm": 90}, *beat()["operations"]]}
    st = hearing(["KARAR: DÜZELT\nx"], beat(), far)
    run = st.run("ritmi değiştir")
    if run["status"] == "awaiting_approval" and len(st.model.prompts) == 1:
        run = st.decide(run)
    assert run["status"] == "awaiting_approval" and st.s.daw.state.tempo_bpm == 140


def test_nothing_is_recorded_without_permission(hearing, monkeypatch):
    st = hearing([], beat(), cloud=False)
    monkeypatch.setattr(st.s.daw, "capture", lambda *a: pytest.fail("izinsiz kayıt"))
    assert finish(st, st.run("ritmi değiştir"))["status"] == "done" and not st.seen


ALL = ["claude", "codex", "agy"]


@pytest.mark.parametrize("text,role,used,first", [
    ("karanlık bir beat yap", Role.PRODUCER, {}, "agy"), ("mix'i düzelt", Role.MIX, {}, "codex"),
    ("pattern 3'ü 17. ölçüye taşı", Role.PRODUCER, {}, "claude"), ("bu kiti yükle", Role.PRODUCER, {}, "claude"),
    ("beat yap", Role.PRODUCER, {"agy": 9, "codex": 2, "claude": 5}, "codex")])
def test_work_goes_to_its_owner_until_calls_drift_apart(text, role, used, first):
    order = routing.share(text, role, ALL, used)
    assert order[0] == first and sorted(order) == sorted(ALL)


def test_share_uses_only_connected_and_respects_the_users_choice():
    c = Config()
    assert routing.share("mix", Role.MIX, ["agy"], {}) == ["agy"]
    assert [m.provider for m in routing.models_for(c, Role.MIX, None, ["codex", "agy"])] == ["codex", "agy"]
    assert [m.provider for m in routing.models_for(c, Role.MIX, "claude", ["codex", "agy"])] == ["claude"]
    c = Config.model_validate({"models": {"producer": {"provider": "claude"}}})
    assert [m.provider for m in routing.models_for(c, Role.PRODUCER, None, ["codex", "agy"])] == ["claude"]


def test_recent_calls_are_counted(studio):
    st = studio({"summary": "x", "operations": []})
    st.run("merhaba")
    assert st.s.store.recent_calls() == {"agy": 1} and json.dumps(st.s.connected()) in ('["agy"]', "[]")


def test_model_sees_the_notes_it_wrote_until_they_are_undone(studio):
    st = studio(beat(0.77), {"summary": "Geri", "verdict": "undo", "operations": []}, {"summary": "x", "operations": []})
    finish(st, st.run("ritim yaz"))
    assert "geri alındı" in st.run("geri al")["summary"]
    st.run("merhaba")
    said = ["YAZDIĞIN NOTALAR (" in p for p in st.model.prompts]
    assert said == [False, True, False] and '{"1":{"0":[[60,0.0,1.0,0.77]]}}' in st.model.prompts[1]
