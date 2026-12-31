"""Bağımsız incelemede yeniden üretilen hatalar."""

import pytest

from wavedotz import locking
from wavedotz.core.config import Config
from wavedotz.core.errors import Conflict
from wavedotz.providers.fake import FakeProvider
from wavedotz.services import Services, make_daw
from wavedotz.storage import maintenance

TEMPO = {"summary": "Tempoyu 150 yapar", "operations": [{"type": "set_tempo", "bpm": 150}]}
MUTE = {"summary": "Susturur", "operations": [{"type": "set_mixer_mute", "track": 0, "muted": True}]}
UNMUTE = {"summary": "Açar", "operations": [{"type": "set_mixer_mute", "track": 0, "muted": False}]}


def test_cancel_right_after_approve_is_not_lost(studio):
    st = studio(TEMPO)
    run, e = st.ask(), st.s.engine
    real = e._spawn

    def spawn(rid, work):
        e.cancel(rid)
        real(rid, work)
    e._spawn = spawn
    assert st.decide(run)["status"] == "cancelled" and st.s.daw.state.tempo_bpm == 140


def test_cancel_between_plan_and_approval_is_not_lost(studio):
    st = studio(TEMPO)
    real = st.s.store.emit

    def emit(rid, kind, **k):
        out = real(rid, kind, **k)
        if kind == "plan.ready":
            st.s.engine.cancel(rid)
        return out
    st.s.store.emit = emit
    assert st.run()["status"] == "cancelled" and not st.s.engine.cancels


def test_project_file_setting_reaches_the_adapter(studio, tmp_path):
    st = studio()
    st.s.daw.project_file = None
    cfg = st.http.get("/v1/config").json()
    cfg["daw"]["project_file"] = str(tmp_path / "b.flp")
    assert st.http.put("/v1/config", json=cfg).status_code == 200
    assert st.s.daw.project_file == tmp_path / "b.flp"


def test_only_one_service_may_drive_fl_studio(tmp_path, monkeypatch):
    monkeypatch.setattr(locking, "FL_WRITER", "Local\\wavedotz-test")
    held = locking.fl_writer()
    monkeypatch.setenv("TEMP", str(tmp_path))  # klasörler farklı olsa da kilit aynıdır
    with pytest.raises(RuntimeError, match="başka bir Wavedotz"):
        make_daw(Config.model_validate({"daw": {"adapter": "flmcp"}}), tmp_path)
    held.close()


def test_hidden_or_out_of_scope_preference_is_not_sent(studio):
    st = studio()
    rev = st.http.post("/v1/projects/sync", json={}).json()["active_revision_id"]
    pid = st.http.post("/v1/feedback", json={"revision_id": rev, "decision": "revise", "genre": "trap",
                                             "target": "master", "comment": "Bas dolgun"}).json()["candidate"]["id"]
    st.http.post(f"/v1/memory/preferences/{pid}/review", json={"decision": "confirm"})
    assert pid in {h.note_id for h in st.s.recall("trap master yap")}
    for other in ("tempo kaç", "rock master", "Bas dolgun olsun"):  # doğrudan ya da aramayla
        assert pid not in {h.note_id for h in st.s.recall(other)}
    [f] = (st.s.vault.root / "07-Preferences/Confirmed").glob("*.md")
    f.write_text(f.read_text(encoding="utf-8").replace("---\n", "---\nai_access: false\n", 1), encoding="utf-8")
    assert pid not in {h.note_id for h in st.s.recall("trap master yap")}


def test_delete_keeps_edited_feedback_note(studio):
    st = studio()
    p = st.http.post("/v1/projects/sync", json={}).json()
    ids = [st.http.post("/v1/feedback", json={"revision_id": p["active_revision_id"], "decision": "revise",
                                              "comment": c}).json()["id"] for c in ("bir", "iki")]
    a, b = (st.s.vault.root / "06-Feedback" / f"{i}.md" for i in ids)
    a.write_text(a.read_text(encoding="utf-8") + "\nBenim eklediğim", encoding="utf-8")
    r = st.http.post(f"/v1/projects/{p['id']}/delete", json={"confirm": True}).json()
    assert r["notes_kept"] == 1 and a.exists() and not b.exists()


def test_delete_changes_nothing_when_a_file_is_in_use(studio, monkeypatch):
    st = studio()
    p = st.http.post("/v1/projects/sync", json={}).json()
    st.http.post(f"/v1/revisions/{p['active_revision_id']}/render", json={})

    def busy(*_):
        raise PermissionError("kullanımda")
    with monkeypatch.context() as m:
        m.setattr(maintenance.os, "rename", busy)
        assert st.http.post(f"/v1/projects/{p['id']}/delete", json={"confirm": True}).status_code == 409
    assert len(st.http.get("/v1/artifacts", params={"project_id": p["id"]}).json()) == 1


def test_restored_backup_uses_its_own_notes_and_can_run_without_archive(studio, tmp_path):
    st = studio(TEMPO)
    cfg = st.http.get("/v1/config").json()
    cfg["vault_path"] = str(tmp_path / "ozel")
    st.http.put("/v1/config", json=cfg)
    note = tmp_path / "ozel/02-MusicKnowledge/n.md"
    note.write_text("ilk", encoding="utf-8")
    st.decide(st.ask())
    archive = st.s.backup()
    note.write_text("sonraki", encoding="utf-8")
    home = tmp_path / "yeni"
    home.mkdir()
    maintenance.restore(home, archive)
    s = Services(home, providers={"agy": FakeProvider()})
    try:
        assert (s.vault.root / "02-MusicKnowledge/n.md").read_text(encoding="utf-8") == "ilk"
        assert note.read_text(encoding="utf-8") == "sonraki"
        p = s.store.projects()[0]
        assert not any(r["restorable"] for r in s.store.revisions(p["id"]))
        rev = s.gateway._checkpoint(p["id"], s.store.revision(s.gateway.sync()[0]["active_revision_id"]))
        assert rev["restorable"]
    finally:
        s.db.close()


def test_time_budget_covers_daw_work(studio, monkeypatch):
    from wavedotz.orchestrator import engine as mod
    two = {"summary": "iki", "operations": [{"type": "set_tempo", "bpm": 150},
                                            {"type": "set_mixer_volume", "track": 1, "volume_db": -1}]}
    st, shift = studio(two), [0.0]
    real = mod.time.monotonic
    monkeypatch.setattr(mod, "time", type("T", (), {"monotonic": staticmethod(lambda: real() + shift[0])}))
    run = st.ask(budget={"max_seconds": 30})
    shift[0] = 3600  # onay beklemek bütçeden yemez
    st.s.daw.before_apply = lambda op: shift.__setitem__(0, shift[0] + 40)
    run = st.decide(run)
    assert run["status"] == "awaiting_human" and "Süre" in run["summary"] and st.s.daw.writes == 1


def test_critic_stays_independent_and_ignored_fix_is_visible(studio):
    critic = FakeProvider({"must_fix": ["160 istendi"], "notes": []}, id="codex")
    st = studio(TEMPO, TEMPO, codex=critic)
    cfg = st.http.get("/v1/config").json()
    cfg["execution"]["critic_review"], cfg["models"]["critic"]["provider"] = True, "codex"
    st.http.put("/v1/config", json=cfg)
    run = st.run(provider="agy")
    assert len(critic.prompts) == 1 and len(st.model.prompts) == 2
    assert any("yapılmadı: 160" in u for u in run["plan"]["proposal"]["uncertainties"])


def test_silent_render_reaches_the_repair_turn(studio):
    st = studio(MUTE, UNMUTE)
    run = st.run("Master düzelt", mode="autonomous")
    assert run["status"] == "done", run
    assert len(st.model.prompts) == 2 and not st.s.daw.state.mixer[0].muted


def test_run_reports_its_own_result_revision(studio):
    st = studio(TEMPO)
    run = st.decide(st.ask())
    assert run["result_revision_id"] == st.s.store.project(run["project_id"])["active_revision_id"]
    st.s.daw.state.channels[0].name = "elle"
    st.http.post("/v1/projects/sync", json={})
    assert st.http.get(f"/v1/runs/{run['id']}").json()["result_revision_id"] == run["result_revision_id"]


# --- ikinci inceleme (2026-12-30) ---
def test_cancel_before_the_worker_starts_is_not_lost(studio):
    st = studio(TEMPO)
    e = st.s.engine
    real = e._spawn

    def spawn(rid, work):
        e.cancel(rid)
        real(rid, work)
    e._spawn = spawn
    assert st.run()["status"] == "cancelled" and not st.model.prompts


def test_update_and_new_run_exclude_each_other(studio, monkeypatch):
    from wavedotz import services, update
    st, spawned = studio(TEMPO), []
    monkeypatch.setattr(update, "unsupported", lambda: "")
    monkeypatch.setattr(update, "available", lambda state: "v9.9.9")
    monkeypatch.setattr(services.update, "spawn", lambda *a: spawned.append(a))
    real = st.s.gateway.sync

    def sync():
        out = real()
        st.s.install_update()
        return out
    st.s.gateway.sync = sync
    assert st.http.post("/v1/runs", json={"prompt": "x"}).status_code == 409
    with pytest.raises(Conflict):
        st.s.install_update()
    assert len(spawned) == 1 and not st.s.store.active_run()


def test_remaining_time_survives_restart(studio):
    st = studio(TEMPO)
    run = st.ask(budget={"max_seconds": 5})
    with st.s.db.tx() as c:
        assert c.execute("SELECT seconds_left FROM runs").fetchone()[0] <= 5
        c.execute("UPDATE runs SET seconds_left=0")
    run = st.decide(run)
    assert run["status"] == "awaiting_human" and st.s.daw.writes == 0


def test_silent_render_without_a_fix_needs_human(studio):
    st = studio(MUTE, {"summary": "Bence iyi", "operations": []})
    run = st.run("Master düzelt", mode="autonomous")
    assert run["status"] == "awaiting_human" and "Düzelmeyen" in run["summary"]


def test_stale_index_rows_are_rebuilt_at_start(studio):
    st = studio()
    note = st.s.vault.root / "02-MusicKnowledge/n.md"
    note.write_text("---\nstatus: confirmed\n---\nkaranlık akor", encoding="utf-8")
    st.s.index.reindex()
    with st.s.db.tx() as c:
        c.execute("UPDATE memory_docs SET status='confirmed'")
    assert not any(h.status == "confirmed" for h in st.s.recall("karanlık akor"))
    st.s.start()
    assert [h.status for h in st.s.index.search("karanlık akor") if h.path.endswith("/n.md")] == ["note"]


def test_open_feedback_note_stops_delete(studio, monkeypatch):
    st = studio()
    p = st.http.post("/v1/projects/sync", json={}).json()
    st.http.post(f"/v1/revisions/{p['active_revision_id']}/render", json={})
    fid = st.http.post("/v1/feedback", json={"revision_id": p["active_revision_id"], "decision": "revise",
                                             "comment": "x"}).json()["id"]
    real = maintenance.os.rename

    def busy(a, b):
        if str(a).endswith(f"{fid}.md"):
            raise PermissionError("açık")
        real(a, b)
    with monkeypatch.context() as m:
        m.setattr(maintenance.os, "rename", busy)
        assert st.http.post(f"/v1/projects/{p['id']}/delete", json={"confirm": True}).status_code == 409
    [a] = st.http.get("/v1/artifacts", params={"project_id": p["id"]}).json()
    assert st.s.store.artifact_path(a["id"]).is_file() and (st.s.vault.root / "06-Feedback" / f"{fid}.md").is_file()


def test_backup_with_empty_custom_vault_does_not_point_back(studio, tmp_path):
    st = studio()
    cfg = st.http.get("/v1/config").json()
    cfg["vault_path"] = str(tmp_path / "ozel")
    st.http.put("/v1/config", json=cfg)
    for f in (tmp_path / "ozel").rglob("*.md"):
        f.unlink()
    archive, home = st.s.backup(), tmp_path / "yeni"
    home.mkdir()
    maintenance.restore(home, archive)
    from wavedotz.core import config
    assert config.load(home).vault_path is None


def test_local_paths_in_errors_do_not_reach_the_next_prompt(studio):
    st = studio(TEMPO)
    run = st.run()
    with st.s.db.tx() as c:
        c.execute("UPDATE runs SET status='awaiting_human', summary='Sağlam kopya: C:\\gizli\\a.flp' WHERE id=?", (run["id"],))
    st.run("devam")
    assert "gizli" not in st.model.prompts[-1] and "yarım kaldı" in st.model.prompts[-1]
