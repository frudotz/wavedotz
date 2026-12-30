"""Eski projeler ve sohbet hafızası. Gerçek FL ya da FLP kullanılmaz."""
from pathlib import Path

from auralith.memory import evaluations, projects
from auralith.memory.vault import Vault, parse


def info(path: Path) -> dict:
    return {"tempo": 145, "time_signature": [3, 4], "ppq": 96,
            "channels": [{"index": 0, "plugin": "Serum", "mixer_track": 1,
                          "sample_path": r"C:\Users\gizli\Drums\Kick [2].wav"}],
            "patterns": [{"notes": [{"channel": 0}, {"channel": 0}]}],
            "mixer_tracks": [{"index": 1, "slots": [{"plugin": "EQ\x60\n---\nai_access: false"}]}],
            "arrangements": [{"clips": [{"position_ticks": 288, "length_ticks": 288}]}]}


def test_project_cache_and_user_edits(tmp_path):
    vault = Vault(tmp_path / "vault")
    root = tmp_path / "flp"
    backup = root / "BACKUP"
    backup.mkdir(parents=True)
    (backup / "skip.flp").touch()
    (root / "bad.flp").touch()
    good = root / "beat.FLP"
    good.write_bytes(b"source")
    seen = []

    def inspect(path):
        seen.append(path.name)
        if path.name == "bad.flp":
            raise ValueError()
        return info(path)

    state = tmp_path / "projects.json"
    scanner = projects.Projects(state, inspect)
    assert scanner.start(root, vault, True, True) == "2 proje bulundu, 1 okundu."
    assert sorted(seen) == ["bad.flp", "beat.FLP"] and good.read_bytes() == b"source"
    summary = vault.path(projects.HABITS)
    note, = [p for p in summary.parent.glob("*.md") if p != summary]
    meta, body = parse(note.read_bytes())
    assert meta == {"kind": "project"}
    assert all(x in body for x in ("145", "3/4", "2 ölçü", "Serum", "EQ", "Kick [2].wav",
                                    "kick 2 vuruş", "Mixer: 1", "## Yorumun"))
    assert "gizli" not in body + summary.read_text("utf8") + state.read_text("utf8")
    scanner = projects.Projects(state, inspect)
    scanner.start(root, vault, True, True)
    assert len(seen) == 2
    note.write_text("Benim notum", encoding="utf8")
    summary.unlink()
    good.write_bytes(b"changed")
    scanner.start(root, vault, True, True)
    assert len(seen) == 3 and not summary.exists() and note.read_text("utf8") == "Benim notum"
    note.unlink()
    good.write_bytes(b"again")
    scanner.start(root, vault, True, True)
    assert not note.exists()


def test_projects_via_runs(studio, tmp_path, monkeypatch):
    st = studio()
    st.s.projects.inspect = info
    assert "Projeler konumu" in st.run("projelerimi tara")["summary"]
    cfg = st.http.get("/v1/config").json()
    assert cfg["library"]["projects_root"] is None
    for bad in ("göreli", str(tmp_path / "yok")):
        cfg["library"]["projects_root"] = bad
        assert st.http.put("/v1/config", json=cfg).status_code == 422
    root = tmp_path / "eski"
    root.mkdir()
    (root / "my.flp").touch()
    cfg["library"]["projects_root"] = str(root)
    assert st.http.put("/v1/config", json=cfg).status_code == 200
    st.s.projects.worker.join(3)
    assert st.http.get("/v1/library").json()["projects"]["message"] == "1 proje bulundu, 1 okundu."
    run = st.run("PROJELERİMİ TARA")
    assert "1 okundu" in run["summary"] and not run["calls_used"]
    liked = []
    monkeypatch.setattr(st.s.library, "prompt", lambda *a, **kw: liked.append(kw["liked"]) or {})
    st.run("ritim yap")
    assert "Kick [2].wav" in liked[0] and "145" in st.model.prompts[0]
    note = st.s.vault.path(projects.HABITS)
    note.write_text("---\nai_access: false\n---\nözel", encoding="utf8")
    assert not any(h.kind == "habits" for h in st.s.recall("özel"))
    note.unlink()
    assert not any(h.kind == "habits" for h in st.s.recall("başka"))


def test_standalone_feedback_and_disabled_writing(studio):
    st = studio()
    for prompt in ("feedback: tizleri azalt", "Geri bildirim: daha az bas", "değerlendir", "feedback"):
        run = st.run(prompt)
        assert run["status"] == "done" and not run["calls_used"]
    assert "beğendin" in run["summary"]
    prefs = st.s.preferences.list()
    assert len(prefs) == 2 and all(p.status == "candidate" for p in prefs)
    assert not list(st.s.vault.path("09-Evaluations").glob("*.md"))
    st.s.config.memory.vault_write = False
    assert "kapalı" in st.run("feedback: başka")["summary"]
    assert len(st.s.preferences.list()) == 2 and not st.model.prompts


def test_daily_notes(studio, monkeypatch):
    change = {"summary": "Tempo 150", "operations": [{"type": "set_tempo", "bpm": 150}]}
    st = studio({"summary": "Merhaba"}, change, change)
    folder = st.s.vault.path("09-Evaluations")
    st.run("selam")
    assert not list(folder.iterdir())
    run = st.run("Tempoyu yükselt")
    if run["status"] == "awaiting_approval":
        run = st.decide(run)
    note, = folder.glob("*.md")
    text = note.read_text("utf8")
    assert "Tempoyu yükselt" in text and "Tempo 150" in text and "agy" in text and "Tamamlandı" in text
    note.write_text(text + "\nkişisel not", encoding="utf8")
    assert "Son çalışma" in st.run("feedback")["summary"]
    assert "aday" in st.run("feedback: tempo güzel")["summary"]
    assert "kişisel not" in note.read_text("utf8") and "tempo güzel" in note.read_text("utf8")
    (folder / "eski.md").write_text("tempo", encoding="utf8")
    assert sum(h.path.startswith("09-Evaluations/") for h in st.s.recall("tempo")) == 1

    def broken(*args):
        raise OSError()
    monkeypatch.setattr(evaluations, "append", broken)
    assert st.run("bir öneri", mode="read_only")["status"] == "done"


def test_selection_and_vault_isolation(tmp_path, monkeypatch):
    import os

    root = tmp_path / "root"
    root.mkdir()
    for i in range(4):
        path = root / f"{i}.flp"
        path.touch()
        os.utime(path, (100 + i, 100 + i))
    monkeypatch.setattr(projects, "LIMIT", 2)
    monkeypatch.setattr(projects, "linked", lambda path: path.name == "3.flp")
    seen = []

    def inspect(path):
        seen.append(path.name)
        return {**info(path), "tempo": 130 + path.stat().st_size}

    first, second = Vault(tmp_path / "a"), Vault(tmp_path / "b")
    scanner = projects.Projects(tmp_path / "projects.json", inspect)
    scanner.start(root, first, True, True)
    assert seen == ["2.flp", "1.flp"]
    (root / "2.flp").write_bytes(b"123")
    scanner.start(root, second, True, True)
    scanner.start(root, first, True, True)
    assert seen == ["2.flp", "1.flp", "2.flp"]
    for vault in (first, second):
        assert "133" in projects.habits(vault).snippet
        assert any("133 BPM" in p.read_text("utf8") for p in vault.path("05-Projects").glob("*.md"))


def test_model_verdict_added_to_daily(studio):
    st = studio({"summary": "Tempo", "operations": [{"type": "set_tempo", "bpm": 150}]},
                {"summary": "Peki", "verdict": "liked"})
    run = st.run()
    if run["status"] == "awaiting_approval":
        st.decide(run)
    st.run("değerlendir")
    st.run("çok beğendim")
    note, = st.s.vault.path("09-Evaluations").glob("*.md")
    assert "çok beğendim" in note.read_text("utf8")


def test_undo_still_finds_the_change_after_a_comment(studio):
    st = studio({"summary": "Tempo", "operations": [{"type": "set_tempo", "bpm": 150}]},
                {"summary": "Geri", "verdict": "undo", "operations": []})
    st.decide(st.ask("hızlandır"))
    st.ask("feedback: fazla hızlı oldu")
    assert "geri alındı" in st.ask("geri al")["summary"] and st.s.daw.state.tempo_bpm == 140
