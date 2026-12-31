import numpy as np
import pytest

from wavedotz.audio.ab import match_gains
from wavedotz.audio.analysis import analyze
from wavedotz.audio.masking import masking_candidates
from wavedotz.audio.mastering import DeliveryProfile, master
from wavedotz.audio.midi import export_midi, import_midi, validate_notes
from wavedotz.audio.render_qa import check_render
from wavedotz.audio.wav import write_wav
from wavedotz.core.contracts import Note


def test_render(tmp_path):
    p = tmp_path/"test.wav"
    assert not check_render(p)["ok"]
    p.touch()
    assert not check_render(p)["ok"]
    write_wav(p, np.zeros(50), 48000, overwrite=True)
    assert not check_render(p)["ok"]
    write_wav(p, np.ones((48000, 2))*.25, 48000, overwrite=True)
    assert check_render(p, 1, 48000)["ok"]
    result = check_render(p, 2, 44100, expected_channels=1)
    assert {c["name"] for c in result["checks"] if not c["ok"]} == {
        "sample_rate", "duration", "channels"}
    p.write_bytes(p.read_bytes()[:-20])
    assert not check_render(p)["ok"]


def test_master(tmp_path):
    p, out = tmp_path/"src.wav", tmp_path/"out.wav"
    x = .1*np.sin(2*np.pi*997*np.arange(96000)/48000)
    write_wav(p, x, 48000, "32f")
    profile = DeliveryProfile(name="test", sample_rate=44100, bit_depth=16, target_lufs=-16)
    original = p.read_bytes()
    result = master(p, out, profile)
    assert result["ok"] and result["dither"] and result["metrics"] == analyze(out)
    gains = match_gains(analyze(p), result["metrics"])
    assert gains["a_gain_db"] == 0 and gains["b_gain_db"] == pytest.approx(-7, abs=.1)
    with pytest.raises(FileExistsError):
        master(p, out, profile)
    with pytest.raises(FileExistsError):
        master(p, p, profile)
    assert p.read_bytes() == original


def test_peak_budget(tmp_path):
    p = tmp_path/"pulse.wav"
    x = .02*np.sin(2*np.pi*997*np.arange(96000)/48000)
    x[48000] = .98
    write_wav(p, x, 48000, 24)
    profile = DeliveryProfile(name="test", sample_rate=48000, bit_depth=24, target_lufs=-12)
    report = master(p, tmp_path/"output.wav", profile)
    assert not report["ok"] and not report["target_met"]
    assert report["gain_reduction_db"] == pytest.approx(4)
    assert report["metrics"]["peaks"]["true_peak_dbtp"] <= -1


def test_masking(tmp_path):
    stems = {}
    for name, hz in [("A", 1000), ("B", 1050), ("C", 120)]:
        stems[name] = tmp_path/f"{name}.wav"
        write_wav(stems[name], .1*np.sin(2*np.pi*hz*np.arange(48000)/48000), 48000)
    candidates = masking_candidates(stems)
    assert candidates[0]["stems"] == ["A", "B"] and candidates[0]["band"] == "mid"


def test_midi(tmp_path):
    p = tmp_path/"notes.mid"
    notes = [Note(pitch=60, start_beat=0, length_beat=2),
             Note(pitch=60, start_beat=.25, length_beat=.5, velocity=.5)]
    assert {i["code"] for i in validate_notes(notes+[notes[0], Note(
        pitch=120, start_beat=1, length_beat=1)])} == {"duplicate", "range", "overlap"}
    export_midi(p, 123, {"Üst": notes})
    bpm, tracks = import_midi(p)
    assert bpm == pytest.approx(123, abs=.001)
    for a, b in zip(notes, tracks["Üst"], strict=True):
        assert a.pitch == b.pitch and a.start_beat == b.start_beat and a.length_beat == b.length_beat
        assert a.velocity == pytest.approx(b.velocity, abs=1/127)
