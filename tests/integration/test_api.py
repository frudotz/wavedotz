import json
import threading

import pytest

from auralith.core.config import Config
from auralith.providers.base import ProviderBusy, ProviderCancelled, ProviderError
from auralith.providers.fake import FakeProvider

TEMPO = {"summary": "Tempoyu 150 yapar", "operations": [{"type": "set_tempo", "bpm": 150}]}
QUIET = {"summary": "Kick'i kısar", "operations": [{"type": "set_mixer_volume", "track": 1, "volume_db": -2}]}


def test_auth_host_origin_and_csp(studio):
    c = studio().http
    assert c.get("/v1/health", headers={"X-Auralith-Token": ""}).status_code == 200
    r = c.get("/v1/status", headers={"X-Auralith-Token": "yanlış".encode()})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    assert c.get("/v1/health", headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/v1/projects/sync", json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert "default-src 'none'" in c.get("/v1/health").headers["content-security-policy"]
    assert c.get("/..%2f..%2fpyproject.toml").status_code == 404


def test_plan_approval_apply_and_event_replay(studio):
    st = studio(TEMPO)
    run = st.run()
    assert run["status"] == "awaiting_approval" and st.s.daw.state.tempo_bpm == 140
    run = st.decide(run)
    assert run["status"] == "done" and st.s.daw.state.tempo_bpm == 150
    body = st.http.get(f"/v1/runs/{run['id']}/events").text
    seqs = [json.loads(x[6:])["seq"] for x in body.splitlines() if x.startswith("data: {\"seq")]
    assert seqs == list(range(1, len(seqs) + 1)) and body.rstrip().endswith("event: end\ndata: {}")
    tail = st.http.get(f"/v1/runs/{run['id']}/events?after={seqs[-2]}").text
    assert tail.count("id: ") == 1
    assert st.types(run)[-1] == "run.completed"


def test_low_risk_applies_without_question(studio):
    st = studio(QUIET)
    assert st.run("Kick seviyesini düşür")["status"] == "done"
    assert st.s.daw.state.mixer[1].volume_db == -2


def test_read_only_never_writes(studio):
    st = studio(QUIET)
    run = st.run(mode="read_only")
    assert run["status"] == "done" and "uygulanmadı" in run["summary"] and st.s.daw.writes == 0


def test_reject_and_double_decision(studio):
    st = studio(TEMPO)
    waiting = st.run()
    assert st.decide(waiting, "reject")["status"] == "cancelled" and st.s.daw.writes == 0
    r = st.http.post(f"/v1/runs/{waiting['id']}/approve", json={
        "plan_id": waiting["plan"]["id"], "revision": 1, "decision": "approve"})
    assert r.status_code == 409


def test_manual_change_before_approval_blocks_plan(studio):
    st = studio(TEMPO)
    run = st.run()
    st.s.daw.state.channels[0].volume = 0.1
    run = st.decide(run)
    assert run["status"] == "failed" and "değişti" in run["error"] and st.s.daw.writes == 0


def test_bad_output_is_repaired_then_bounded(studio):
    st = studio("sohbet metni", {"summary": "x", "operations": [{"type": "exec", "code": "1"}]}, QUIET)
    assert st.run()["status"] == "done"
    assert "UYGULANAMADI" in st.model.prompts[1]
    bad = studio(*["bozuk"] * 9)
    run = bad.run()
    assert run["status"] == "awaiting_human" and run["calls_used"] == 3
    assert "budget.limit" in bad.types(run)


def test_429_retry_is_bounded_and_call_budget_holds(studio):
    st = studio(ProviderBusy("429"), QUIET)
    assert st.run()["status"] == "done"
    st2 = studio(*[ProviderBusy("429")] * 9)
    run = st2.run()
    assert run["status"] == "failed" and run["calls_used"] == 2
    run = st2.run(budget={"max_calls": 1})
    assert run["status"] == "awaiting_human" and run["calls_used"] == 1


def test_fallback_only_when_configured_and_not_explicit(studio):
    other = FakeProvider(QUIET, id="codex")
    st = studio(ProviderError("giriş yok"), ProviderError("giriş yok"), codex=other)
    assert st.run(provider="agy")["status"] == "failed" and not other.prompts
    cfg = Config.model_validate({"models": {"fallbacks": [{"provider": "codex"}]}})
    assert st.http.put("/v1/config", json=cfg.model_dump(mode="json")).status_code == 200
    assert st.run()["status"] == "done" and other.prompts


def test_stop_while_model_is_thinking(studio):
    st, entered = studio(), threading.Event()

    def slow(prompt, model, timeout, cancel):
        entered.set()
        assert cancel.wait(10)
        raise ProviderCancelled("dur")
    st.model.complete = slow
    rid = st.http.post("/v1/runs", json={"prompt": "x"}).json()["id"]
    assert entered.wait(5)
    st.http.post(f"/v1/runs/{rid}/cancel")
    assert st.settle(rid)["status"] == "cancelled" and st.s.daw.writes == 0


def test_answer_without_operations_changes_nothing(studio):
    st = studio({"summary": "Proje 140 BPM."})
    run = st.run("Tempo kaç?")
    assert run["status"] == "done" and run["summary"] == "Proje 140 BPM." and st.s.daw.writes == 0


def test_autonomous_renders_and_measures(studio):
    st = studio(TEMPO)
    run = st.run(mode="autonomous")
    assert run["status"] == "done", run
    assert {"render.ready", "analysis.ready"} <= set(st.types(run))
    art = st.http.get("/v1/artifacts", params={"project_id": run["project_id"]}).json()
    render = next(a for a in art if a["kind"] == "render")
    assert render["analysis"]["metrics"]["loudness"]["integrated_lufs"] < 0
    assert st.http.get(f"/v1/artifacts/{render['id']}/audio").content[:4] == b"RIFF"


def test_autonomous_is_refused_without_render(studio):
    st = studio()
    st.s.daw.unsupported.add("render")
    assert st.http.post("/v1/runs", json={"prompt": "x", "mode": "autonomous"}).status_code == 403


def test_master_ab_and_restore(studio):
    st = studio(TEMPO)
    project = st.http.post("/v1/projects/sync", json={}).json()
    first = project["active_revision_id"]
    render = st.http.post(f"/v1/revisions/{first}/render", json={}).json()
    m = st.http.post(f"/v1/artifacts/{render['id']}/master", json={
        "name": "t", "target_lufs": -20, "sample_rate": 44100, "bit_depth": 16})
    assert m.status_code == 200, m.text
    gains = st.http.post("/v1/ab", json={"a_artifact_id": render["id"], "b_artifact_id": m.json()["id"]}).json()
    assert gains["a_gain_db"] <= 0 and gains["b_gain_db"] <= 0
    st.decide(st.run())
    assert st.http.post(f"/v1/revisions/{first}/restore", json={"confirm": False}).status_code == 403
    assert st.http.post(f"/v1/revisions/{first}/restore", json={"confirm": True}).status_code == 200
    assert st.s.daw.state.tempo_bpm == 140


def test_feedback_becomes_candidate_and_only_user_confirms(studio):
    st = studio(QUIET, QUIET)
    rev = st.http.post("/v1/projects/sync", json={}).json()["active_revision_id"]
    f = st.http.post("/v1/feedback", json={"revision_id": rev, "decision": "revise", "genre": "trap",
                                           "target": "drums", "comment": "Hi-hat yoğunluğu azalsın",
                                           "ratings": {"groove": 3}}).json()
    assert f["candidate"]["status"] == "candidate"
    st.run("Hi-hat düzenle")
    assert f["candidate"]["id"] in st.model.prompts[0] and "candidate]" in st.model.prompts[0]
    r = st.http.post(f"/v1/memory/preferences/{f['candidate']['id']}/review", json={"decision": "confirm"})
    assert r.json()["status"] == "confirmed"
    assert st.http.get("/v1/memory/search", params={"q": 'hat" OR NEAR('}).status_code == 200
    assert st.http.post("/v1/feedback", json={"revision_id": "yok", "decision": "approve"}).status_code == 404


def test_config_validation_import_consent_and_backup(studio, tmp_path):
    st = studio()
    cfg = st.http.get("/v1/config").json()
    assert cfg["privacy"]["cloud_audio"] is False
    cfg["models"]["producer"]["model"] = "--dangerously-skip-permissions"
    assert st.http.put("/v1/config", json=cfg).status_code == 422
    assert st.http.post("/v1/import/scan", json={"roots": [str(tmp_path)]}).status_code == 403
    assert st.http.post("/v1/backup", json={}).json()["path"].endswith(".zip")


@pytest.mark.parametrize("body", [{"prompt": ""}, {"prompt": "x", "shell": "dir"}, {"prompt": "x", "mode": "god"}])
def test_invalid_requests(studio, body):
    assert studio().http.post("/v1/runs", json=body).status_code == 422


def test_liked_change_saves_and_disliked_does_not(studio):
    import json
    change = {"summary": "Tempo", "operations": [{"type": "set_tempo", "bpm": 150}]}

    def say(verdict):
        return json.dumps({"summary": "Tamam", "verdict": verdict, "operations": []})
    st = studio(say("liked"), json.dumps(change), say("disliked"), say("liked"))
    saves, daw = [], st.s.daw
    daw.save = lambda: (saves.append(1), setattr(daw.state, "dirty", False))
    daw.state.dirty = True
    st.run("çok iyi")
    assert not saves  # ortada beğenilecek bir değişiklik yok
    run = st.run("Tempoyu değiştir")
    if run["status"] == "awaiting_approval":
        run = st.decide(run)
    daw.state.dirty = True
    st.run("beğenmedim")
    assert run["status"] == "done" and not saves
    fid = {"revision_id": st.s.store.project(run["project_id"])["active_revision_id"], "decision": "approve"}
    assert "kaydedildi" in st.http.post("/v1/feedback", json=fid).json()["saved"] and len(saves) == 1


def test_praise_right_after_a_change_saves(studio):
    import json
    st = studio(json.dumps({"summary": "Tempo", "operations": [{"type": "set_tempo", "bpm": 150}]}),
                json.dumps({"summary": "Sevindim", "verdict": "liked", "operations": []}))
    run = st.run("Tempoyu değiştir")
    if run["status"] == "awaiting_approval":
        run = st.decide(run)
    st.s.daw.state.dirty = True
    run = st.run("çok iyi oldu")
    assert "kaydedildi" in run["summary"] and "project.saved" in st.types(run) and not st.s.daw.state.dirty


def test_chat_comments_teach_the_next_request(studio):
    change = {"summary": "808'i kısar", "operations": [{"type": "set_mixer_volume", "track": 4, "volume_db": -2}]}
    st = studio(change, {"summary": "Anladım", "verdict": "disliked", "operations": []}, {"summary": "x", "operations": []},
                {"summary": "x", "verdict": "liked", "operations": []})
    st.run("808 seviyesini düşür")
    run = st.run("beğenmedim, bas çok ölmüş")
    assert "memory.learned" in st.types(run)
    st.run("bambaşka bir beat yap")  # sözcükleri tutmasa da son yorumlar hatırlanır

    def memory(prompt):
        return prompt.partition("HAFIZA (confirmed")[2].partition("\n\n")[0]
    assert "bas çok ölmüş" in memory(st.model.prompts[2])
    [p] = st.http.get("/v1/memory/preferences").json()
    assert p["status"] == "candidate" and "808'i kısar" in p["claim"]
    assert any("bas çok ölmüş" in f.read_text(encoding="utf-8") for f in (st.s.home / "ProducerVault").rglob("*.md"))
    st.http.post(f"/v1/memory/preferences/{p['id']}/review", json={"decision": "reject"})
    st.run("genel bir övgü")  # son çalışma projeyi değiştirmedi: öğrenilecek bir şey yok
    assert "bas çok ölmüş" not in memory(st.model.prompts[3])
    assert len(st.http.get("/v1/memory/preferences").json()) == 1
