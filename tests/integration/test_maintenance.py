import sqlite3
import struct
import wave
import zipfile

import pytest

from auralith.core.errors import Invalid
from auralith.providers.fake import FakeProvider
from auralith.storage import maintenance
from auralith.storage import store as store_mod
from auralith.storage.db import Database

TEMPO = {"summary": "Tempoyu 150 yapar", "operations": [{"type": "set_tempo", "bpm": 150}]}
FASTER = {"summary": "Tempoyu 160 yapar", "operations": [{"type": "set_tempo", "bpm": 160}]}


def critic_on(st):
    cfg = st.http.get("/v1/config").json()
    cfg["execution"]["critic_review"] = True
    cfg["models"]["critic"]["provider"] = "codex"
    assert st.http.put("/v1/config", json=cfg).status_code == 200


def test_critic_requests_one_fix_then_user_decides(studio):
    critic = FakeProvider({"must_fix": ["150 değil 160 istendi"], "notes": []}, id="codex")
    st = studio(TEMPO, FASTER, codex=critic)
    critic_on(st)
    run = st.run("Tempoyu 160 yap")
    assert run["status"] == "awaiting_approval" and run["plan"]["diff"][0]["after"] == 160
    assert "160 istendi" in st.model.prompts[1] and len(critic.prompts) == 1 and run["calls_used"] == 3


def test_missing_or_malformed_second_opinion_is_visible(studio):
    st = studio(TEMPO, codex=FakeProvider("tamam bence", id="codex"))
    critic_on(st)
    run = st.run()
    assert run["status"] == "awaiting_approval"
    assert any("alınamadı" in u for u in run["plan"]["proposal"]["uncertainties"])


def test_backup_restores_records_notes_and_keeps_current_data(studio, tmp_path):
    st = studio(TEMPO)
    st.decide(st.run())
    note = st.s.vault.root / "02-MusicKnowledge" / "not.md"
    note.write_text("ilk", encoding="utf-8")
    archive = st.s.backup()
    note.write_text("sonraki", encoding="utf-8")
    home = tmp_path / "yeni"
    home.mkdir()
    Database(home / "auralith.db").close()
    aside = maintenance.restore(home, archive)
    assert (aside / "auralith.db").is_file()
    assert (home / "ProducerVault/02-MusicKnowledge/not.md").read_text(encoding="utf-8") == "ilk"
    db = Database(home / "auralith.db")
    assert db.one("SELECT COUNT(*) FROM operations WHERE status='applied'")[0] == 1
    db.close()


def test_hostile_or_broken_backup_changes_nothing(tmp_path):
    home = tmp_path / "h"
    home.mkdir()
    (home / "auralith.db").write_bytes(b"mevcut")
    for name, data in (("../kacak.md", b"x"), ("ProducerVault/../../kacak.md", b"x"), ("auralith.db", b"bozuk" * 200)):
        z = tmp_path / "y.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr(name, data)
        with pytest.raises(Invalid):
            maintenance.restore(home, z)
    assert [p.name for p in home.iterdir()] == ["auralith.db"] and (home / "auralith.db").read_bytes() == b"mevcut"
    assert not (tmp_path / "kacak.md").exists()


def test_upgrade_keeps_a_copy(tmp_path, monkeypatch):
    from auralith.storage import db as db_mod
    Database(tmp_path / "a.db").close()
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "001_init.sql").write_text("SELECT 1;")
    (folder / "002_x.sql").write_text("CREATE TABLE yeni(a);")
    monkeypatch.setattr(db_mod, "MIGRATIONS", folder)
    Database(tmp_path / "a.db").close()
    [copy] = tmp_path.glob("a-v1-*.db")
    c = sqlite3.connect(copy)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1
    c.close()


def test_delete_project_previews_then_removes_everything(studio):
    st = studio(TEMPO)
    run = st.decide(st.run())
    pid = run["project_id"]
    rev = st.s.store.project(pid)["active_revision_id"]
    f = st.http.post("/v1/feedback", json={"revision_id": rev, "decision": "revise", "comment": "davul az"}).json()
    seen = st.http.post(f"/v1/projects/{pid}/delete", json={"confirm": False}).json()
    assert not seen["deleted"] and seen["feedback"] == 1 and seen["preferences_affected"] == 1 and seen["bytes"]
    assert st.http.get(f"/v1/projects/{pid}/revisions").status_code == 200
    assert st.http.post(f"/v1/projects/{pid}/delete", json={"confirm": True}).json()["deleted"]
    assert st.http.get(f"/v1/projects/{pid}/revisions").status_code == 404
    assert not (st.s.home / "artifacts" / pid).exists()
    assert not (st.s.vault.root / "06-Feedback" / f"{f['id']}.md").exists()
    assert st.http.get("/v1/status").json()["project"] is None


def test_full_disk_stops_before_writing(studio, monkeypatch):
    monkeypatch.setattr(store_mod, "MIN_FREE", 1 << 62)
    st = studio(TEMPO)
    run = st.decide(st.run())
    assert run["status"] == "failed" and "500 MB" in run["error"] and st.s.daw.writes == 0


def test_project_card_needs_permission_and_never_changes_source(studio, tmp_path):
    st, folder = studio(), tmp_path / "arsiv"
    folder.mkdir()
    src = folder / "eski.wav"
    with wave.open(str(src), "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<hh", v, v) for v in (int(8000 * (i % 100 / 50 - 1)) for i in range(88200))))
    before = src.read_bytes()
    body = {"path": str(src), "genre": ["trap"], "comment": "Bas kuvvetli kalsın", "rights": "user_authorized"}
    assert st.http.post("/v1/import/card", json=body).status_code == 403
    cfg = st.http.get("/v1/config").json()
    cfg["privacy"]["allowed_asset_roots"] = [str(folder)]
    st.http.put("/v1/config", json=cfg)
    r = st.http.post("/v1/import/card", json=body)
    assert r.status_code == 200 and not r.json()["conflict"], r.text
    text = (st.s.vault.root / r.json()["note"]).read_text(encoding="utf-8")
    assert "LUFS" in text and "cloud_audio: deny" in text and src.read_bytes() == before
    assert st.http.get("/v1/memory/search", params={"q": "bas kuvvetli"}).json()


def test_update_endpoints_need_consent_and_an_idle_service(studio, monkeypatch):
    from auralith import update
    st, spawned = studio(TEMPO), []
    monkeypatch.setattr(update, "latest", lambda url=None: "v99.0.0")
    monkeypatch.setattr(update, "unsupported", lambda root=None: "")
    monkeypatch.setattr(update, "spawn", lambda *a: spawned.append(a))
    assert st.http.get("/v1/update").json()["available"] is False
    assert st.http.post("/v1/update/check", json={}).json()["available"] is True
    assert st.http.post("/v1/update/install", json={"confirm": False}).status_code == 403
    run = st.run()
    assert st.http.post("/v1/update/install", json={"confirm": True}).status_code == 409 and not spawned
    st.decide(run, "reject")
    r = st.http.post("/v1/update/install", json={"confirm": True})
    assert r.status_code == 202 and r.json()["backup"].endswith(".zip") and spawned[0][1] == "v99.0.0"
    assert st.s.stopping.is_set() and st.http.post("/v1/runs", json={"prompt": "x"}).status_code == 409
