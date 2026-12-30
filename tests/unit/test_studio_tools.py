"""Ses kaydı, dinletme ve dosya kopyası. Köprü ve sağlayıcı taklittir; gerçek FL Studio kanıtı değildir."""
import threading

import numpy as np
import pytest

from auralith.audio.mastering import PROFILES
from auralith.audio.wav import write_wav
from auralith.core.contracts import Proposal
from auralith.core.errors import Conflict, Invalid
from auralith.daw.base import DawError
from auralith.daw.flmcp import FlMcpDaw
from auralith.providers.base import Completion
from auralith.providers.cli import Agy

pytest.importorskip("fl_studio_mcp")
from auralith.daw import flp_file  # noqa: E402

NOTE = {"pitch": 60, "start_beat": 1, "length_beat": 0.5}


# --- ses kaydı ------------------------------------------------------------
class Transport:
    def __init__(self, playing=False):
        self.playing, self.mode, self.calls, self.ticks = playing, "pattern", [], 0

    def call(self, action, **p):
        self.calls.append(action)
        if action == "transport.status":
            return {"is_playing": self.playing, "is_recording": False, "loop_mode": self.mode,
                    "position_ticks": self.ticks}
        if action == "transport.setPosition":
            self.ticks = (p["position"] - 1) * 384
        if action in ("transport.start", "transport.stop"):
            self.playing = action.endswith("start")
        if action == "transport.setLoopMode":
            self.mode = p["mode"]
        return {"ok": True}


def recorder(silent=False, fail=False):
    def record(seconds, path):
        if fail:
            raise RuntimeError("ses aygıtı yok")
        write_wav(path, np.zeros((100, 2)), 48_000)
        return {"ok": True, "silent_capture": silent}
    return record


def daw(bridge, record):
    d = FlMcpDaw(None, bridge, None, lambda: "a.flp", lambda n: [], recorder=record)
    d._open = "a.flp"
    return d


def test_capture_plays_from_the_bar_and_puts_everything_back(tmp_path):
    b = Transport()
    assert daw(b, recorder()).capture(tmp_path / "k.wav", 5, 9) == 9
    assert (b.playing, b.mode) == (False, "pattern") and (tmp_path / "k.wav").is_file()


def test_capture_never_touches_a_song_the_user_is_playing(tmp_path):
    b = Transport(playing=True)
    daw(b, recorder()).capture(tmp_path / "k.wav", 5, 9)
    assert b.playing and set(b.calls) == {"transport.status"}


@pytest.mark.parametrize("record", [recorder(fail=True), recorder(silent=True)])
def test_failed_capture_stops_playback_and_is_reported(tmp_path, record):
    b = Transport()
    with pytest.raises(DawError, match="kaydedilemedi|ses yok"):
        daw(b, record).capture(tmp_path / "k.wav", 5, 1)
    assert (b.playing, b.mode) == (False, "pattern") and not (tmp_path / "k.wav").exists()


LISTEN = {"summary": "Önce dinleyeyim", "listen": {"start_bar": 3, "seconds": 5}, "operations": []}
ANSWER = {"summary": "Bas biraz önde.", "operations": []}


def allow(st):
    cfg = st.http.get("/v1/config").json()
    cfg["privacy"]["cloud_audio"] = True
    assert st.http.put("/v1/config", json=cfg).status_code == 200


def test_model_hears_the_song_in_the_same_chat_message(studio):
    st, heard = studio(LISTEN, ANSWER), []

    def listen(folder, prompt, model, timeout, cancel):
        heard.append([f.name for f in folder.iterdir()])
        return Completion("Kick altta kalıyor.")
    st.model.listen = listen
    allow(st)
    run = st.run("mix nasıl")
    assert run["status"] == "done" and run["summary"] == "Bas biraz önde." and heard == [["mix.wav"]]
    assert "DİNLEME:" in st.model.prompts[0] and "DİNLEME:" not in st.model.prompts[1]
    assert "Kick altta kalıyor." in st.model.prompts[1] and "audio.capture" in st.types(run)
    [art] = [a for a in st.s.store.artifacts(run["project_id"]) if a["kind"] == "render"]
    m = art["analysis"]["metrics"]
    assert (m["kayıt"]["başlangıç_ölçüsü"], m["kayıt"]["saniye"]) == (3, 5)
    assert m["peaks"]["sample_peak_dbfs"] == pytest.approx(-1, abs=.05)  # Windows ses düzeyi sonucu değiştirmesin
    with pytest.raises(Conflict, match="kısa"):
        st.s.master(art["id"], next(iter(PROFILES.values())))


def test_audio_stays_on_this_computer_without_permission(studio):
    st = studio(LISTEN, ANSWER)
    st.model.listen = lambda *a: pytest.fail("izinsiz gönderildi")
    assert st.run("mix nasıl")["status"] == "done"
    assert "gönderilmesi kapalı" in st.model.prompts[1] and '"bands"' in st.model.prompts[1]


def test_model_cannot_keep_listening_forever(studio):
    st, count = studio(LISTEN, LISTEN, LISTEN), []
    st.model.listen = lambda *a: count.append(1) or Completion("x")
    allow(st)
    assert st.run("mix nasıl")["status"] == "done" and len(count) == 1 and len(st.model.prompts) == 2


def test_failed_capture_is_explained_by_the_model(studio, monkeypatch):
    st = studio(LISTEN, ANSWER)

    def silent(*a):
        raise DawError("Kayıtta ses yok.")
    monkeypatch.setattr(st.s.daw, "capture", silent)
    assert st.run("mix nasıl")["status"] == "done" and "Kayıtta ses yok." in st.model.prompts[1]


def test_antigravity_listens_in_the_given_folder(tmp_path, monkeypatch):
    agy, seen = Agy(tmp_path), {}
    monkeypatch.setattr(agy, "exe", lambda: "agy")
    monkeypatch.setattr(agy, "_run", lambda cmd, cwd, *a: seen.update(cmd=cmd, cwd=cwd) or Completion("x"))
    agy.listen(tmp_path / "ses", "dinle", "", 5, threading.Event())
    assert seen["cwd"] == tmp_path / "ses" and "--dangerously-skip-permissions" in seen["cmd"]


# --- plan akışı -------------------------------------------------------------
def offline(st):
    st.s.daw.unsupported -= {"sample.load", "playlist.write"}


CLIPS = {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 8}]}


def test_arrangement_changes_the_open_project_after_approval(studio):
    st = studio({"summary": "Dizer", "operations": [CLIPS]}, {"summary": "Geri", "verdict": "undo", "operations": []})
    offline(st)
    st.s.daw.state.dirty = True
    waiting = st.run("patternleri diz")
    assert waiting["status"] == "awaiting_approval" and st.s.daw.state.dirty  # onaydan önce kaydedilmez
    assert "yeniden yüklenir" in waiting["plan"]["diff"][0]["after"]
    run = st.decide(waiting)
    assert run["status"] == "done" and run["result_revision_id"] and not st.s.daw.state.dirty
    assert "file.ready" in st.types(run) and "Son değişiklik geri alındı" in st.run("geri al")["summary"]


@pytest.mark.parametrize("extra,why", [
    ({"type": "set_tempo", "bpm": 150}, "aynı planda"),
    ({"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 8},
                                          {"pattern": 1, "track": 1, "start_bar": 4, "bars": 4}]}, "üst üste"),
    ({"type": "add_sample_channel", "channel": 2, "sample": "x", "name": "Clap", "mixer_track": 1}, "kimlikli ses yok"),
])
def test_bad_file_plan_goes_back_to_the_model(studio, tmp_path, extra, why):
    st = studio({"summary": "x", "operations": [CLIPS, extra]}, {"summary": "tamam", "operations": []})
    offline(st)
    assert st.run("diz")["status"] == "done"
    assert why in st.model.prompts[1]


# --- gerçek .flp biçimi ------------------------------------------------------
@pytest.fixture
def song(tmp_path):
    from fl_studio_mcp.flp_builder import build_flp
    wav = tmp_path / "ses.wav"
    write_wav(wav, np.full((4410, 1), 0.1), 44_100)
    src = tmp_path / "sarki.flp"
    build_flp(src, channels=[{"name": n, "kind": "sampler", "sample_path": str(wav), "mixer_track": i + 1}
                             for i, n in enumerate(("Kick", "808"))],
              patterns=[{"index": 1, "name": "A", "notes": [
                  {"channel": 0, "midi": 60, "position_ticks": 0, "length_ticks": 24, "velocity": .8, "release": 9},
                  {"channel": 1, "midi": 48, "position_ticks": 1200, "length_ticks": 900, "velocity": .7}]}],
              placements=[{"pattern": 1, "track": 1, "start_bar": 1, "length_bars": 4}], dry_run=False)
    return src, wav


def ops(*rows):
    return Proposal.model_validate({"summary": "x", "operations": list(rows)}).operations


def test_copy_gets_channel_notes_and_playlist_and_source_is_untouched(song, tmp_path):
    src, wav = song
    before, out = src.read_bytes(), tmp_path / "yeni.flp"
    todo = ops({"type": "add_sample_channel", "channel": 2, "sample": "s1", "name": "Clap", "mixer_track": 3},
               {"type": "create_pattern", "pattern": 2, "name": "B"},
               {"type": "write_notes", "pattern": 2, "channel": 2, "notes": [NOTE]},
               {"type": "write_notes", "pattern": 1, "channel": 1, "notes": [NOTE]},
               {"type": "set_mixer_volume", "track": 3, "volume_db": -3},
               {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 2},
                                                     {"pattern": 2, "track": 2, "start_bar": 3, "bars": 3}]})
    flp_file.prepare(src, out, todo, 2, lambda i: wav, dry_run=True)
    assert not out.exists()
    flp_file.prepare(src, out, todo, 2, lambda i: wav, dry_run=False)
    assert src.read_bytes() == before
    seen = flp_file.layout(out)
    assert seen["playlist"] == {1: [["pattern 1", 1, 1], ["pattern 1", 2, 1]],
                                2: [["pattern 2", 3, 1], ["pattern 2", 4, 1], ["pattern 2", 5, 1]]}
    assert seen["patternler"][2]["kanallar"] == {"2": [[60, 1, .5, .78]]}
    kick = next(n for n in flp_file._full_notes(out.read_bytes())[1] if n["channel"] == 0)
    assert kick["release"] == 9  # dokunulmayan kanalın notası bütün alanlarıyla durur
    with pytest.raises(FileExistsError):
        flp_file.prepare(src, out, todo, 2, lambda i: wav, dry_run=False)


def test_clips_can_be_added_without_touching_the_existing_ones(song, tmp_path):
    src, wav = song
    add = {"type": "arrange_patterns", "keep": True, "clips": [{"pattern": 1, "track": 2, "start_bar": 5, "bars": 4}]}
    flp_file.prepare(src, tmp_path / "yeni.flp", ops(add), 2, lambda i: wav, dry_run=False)
    assert flp_file.layout(tmp_path / "yeni.flp")["playlist"] == {1: [["pattern 1", 1, 4]], 2: [["pattern 1", 5, 4]]}
    add["clips"][0] |= {"track": 1, "start_bar": 3}
    with pytest.raises(DawError, match="başka satır"):
        flp_file.prepare(src, tmp_path / "y.flp", ops(add), 2, lambda i: wav, dry_run=False)


def test_long_tail_does_not_stretch_the_pattern(song):
    assert flp_file.layout(song[0])["patternler"][1]["ölçü"] == 4  # son nota 4. ölçüde başlar, 6.'ya sarkar


def test_unsaved_or_different_project_is_not_copied(song, tmp_path):
    src, wav = song
    with pytest.raises(DawError, match="aynı değil"):
        flp_file.prepare(src, tmp_path / "y.flp", ops(CLIPS), 5, lambda i: wav, dry_run=False)
    src.write_bytes(b"FLhd-bozuk")
    with pytest.raises(DawError, match="okunam"):
        flp_file.prepare(src, tmp_path / "y.flp", ops(CLIPS), 2, lambda i: wav, dry_run=False)


def test_too_many_channels_or_effects_are_refused_whatever_the_model_says(studio, tmp_path):
    add = [{"type": "add_sample_channel", "channel": 5 + i, "sample": "x", "name": "Ses", "mixer_track": 1}
           for i in range(17)]
    fx = [{"type": "load_effect", "track": 1, "plugin": "X"}] * 10
    from auralith.core.contracts import Scope
    from auralith.daw.ops import review
    st = studio()
    offline(st)
    for rows in (add, fx):
        with pytest.raises(Invalid, match="en çok"):
            review(st.s.daw.state, Proposal(summary="x", operations=rows), Scope(), st.s.daw.capabilities())


def limited(st, **budget):
    c = st.http.get("/v1/config").json()
    c["execution"]["budget"].update(budget)
    assert st.http.put("/v1/config", json=c).status_code == 200


def test_listening_respects_the_run_budget(studio, monkeypatch):
    st = studio(LISTEN, ANSWER)
    allow(st)
    st.model.listen = lambda *a: pytest.fail("çağrı sınırı aşıldı")
    limited(st, max_calls=1)
    monkeypatch.setattr(st.s.daw, "capture", lambda *a: pytest.fail("bütçesiz kayıt"))
    assert st.run("mix nasıl")["status"] == "awaiting_human"


def test_last_model_call_is_kept_for_the_answer(studio):
    st = studio(LISTEN, ANSWER)
    allow(st)
    st.model.listen = lambda *a: pytest.fail("yanıt için çağrı kalmadı")
    limited(st, max_calls=2)
    assert st.run("mix nasıl")["status"] == "done"


def test_another_project_is_never_recorded(studio, monkeypatch):
    st = studio()
    monkeypatch.setattr(st.s.daw, "capture", lambda *a: pytest.fail("yanlış proje çalındı"))
    with pytest.raises(Conflict):
        st.s.gateway.capture(5, 1, "p_baska")


def test_model_history_has_file_names_without_folders():
    from auralith.orchestrator.engine import _names
    said = "Hazır: C:\\Users\\Ad Soyad\\Müzik\\a (Auralith 1).flp\n\nAç."
    assert _names(said) == "Hazır: a (Auralith 1).flp\n\nAç."
    assert _names("bas/kick oranı 1/2") == "bas/kick oranı 1/2"


def test_undo_by_message_returns_to_the_state_before_the_last_change(studio):
    st = studio({"summary": "Hız", "operations": [{"type": "set_tempo", "bpm": 150}]},
                {"summary": "Geri", "verdict": "undo", "operations": []},
                {"summary": "Geri", "verdict": "undo", "operations": []})
    st.decide(st.run("hızlandır"))
    assert st.s.daw.state.tempo_bpm == 150
    assert "geri alındı" in st.run("geri al")["summary"] and st.s.daw.state.tempo_bpm == 140
    assert "bulamadım" in st.run("geri al")["summary"]
