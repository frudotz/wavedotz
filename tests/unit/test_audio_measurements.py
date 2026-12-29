import json
import re
import shutil
import struct
import subprocess

import numpy as np
import pytest
from scipy.io import wavfile

from auralith.audio.analysis import analyze, problems
from auralith.audio.loudness import measure, peaks
from auralith.audio.wav import AudioError, read_wav, write_wav


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_reference(sr):
    s = np.sin(2*np.pi*997*np.arange(sr*4)/sr)
    result = measure(np.column_stack((s, s*0)), sr)
    for key in ("integrated_lufs", "momentary_max_lufs", "short_term_max_lufs"):
        assert result[key] == pytest.approx(-3.01, abs=.03)
    assert result["lra_lu"] < .01


def test_intersample_peak():
    x = np.sin(np.arange(48000)*np.pi/2 + np.pi/4)
    p = peaks(x)
    assert p["sample_peak_dbfs"] == pytest.approx(-3.01, abs=.01)
    # Zero extension adds a small edge transient.
    assert p["true_peak_dbtp"] == pytest.approx(0, abs=.15)


def test_gates_and_range():
    sr = 48000
    x = .5*np.sin(2*np.pi*997*np.arange(sr*10)/sr)
    assert measure(x*.00001, sr)["integrated_lufs"] is None
    gated = measure(np.r_[x, x*.01, x*0], sr)
    assert gated["integrated_lufs"] == pytest.approx(-9.03, abs=.12)
    assert gated["lra_lu"] < 6
    assert measure(np.r_[x, x*.1], sr)["lra_lu"] == pytest.approx(20, abs=.1)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg yok")
def test_ffmpeg(tmp_path):
    p = tmp_path/"noise.wav"
    x = np.random.default_rng(2).normal(0, .07, (44100*5, 2))
    write_wav(p, x, 44100, "32f")
    run = subprocess.run(["ffmpeg", "-nostdin", "-i", str(p), "-af", "ebur128",
                          "-f", "null", "-"], capture_output=True, check=True)
    reference = float(re.findall(rb"I:\s*(-?[\d.]+) LUFS", run.stderr)[-1])
    assert analyze(p)["loudness"]["integrated_lufs"] == pytest.approx(reference, abs=.1)


@pytest.mark.parametrize("depth", [16, 24, "32f"])
def test_roundtrip(tmp_path, depth):
    p = tmp_path/"test.wav"
    x = np.linspace(-1, 1, 101)
    write_wav(p, x, 48000, depth)
    y, sr = read_wav(p)
    assert sr == 48000 and y.dtype == np.float64 and y.shape == (101, 1)
    np.testing.assert_allclose(y[:, 0], x, atol=6e-8 if depth == "32f" else 2**(1-depth))
    with pytest.raises(FileExistsError):
        write_wav(p, x, sr)
    write_wav(p, x, sr, overwrite=True)
    p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(AudioError):
        read_wav(p)


@pytest.mark.parametrize("dtype", [np.int32, np.float64])
def test_external_wav(tmp_path, dtype):
    path = tmp_path/"external.wav"
    wavfile.write(path, 44100, np.array([-1, 0, 1], dtype=dtype))
    x, _ = read_wav(path)
    np.testing.assert_allclose(x[:, 0], np.array([-1, 0, 1])/(2**31 if dtype == np.int32 else 1))


def test_extensible(tmp_path):
    p = tmp_path/"ext.wav"
    fmt = struct.pack("<HHIIHHHHII", 65534, 2, 48000, 288000, 6, 24, 22, 24, 3, 1)
    fmt += bytes.fromhex("00001000800000aa00389b71")
    p.write_bytes(struct.pack("<4sI8sI", b"RIFF", 66, b"WAVEfmt ", 40) + fmt
                  + struct.pack("<4sI", b"data", 6) + bytes.fromhex("000080000040"))
    np.testing.assert_equal(read_wav(p)[0], [[-1., .5]])


def test_stereo_and_silence(tmp_path):
    p = tmp_path/"stereo.wav"
    x = .5*np.sin(2*np.pi*997*np.arange(48000)/48000)
    write_wav(p, np.column_stack((x, -x)), 48000)
    m = analyze(p)
    assert m["stereo_correlation"] == pytest.approx(-1)
    assert m["mid_side_energy_ratio"] == 0 and m["loudness"]["mono_lufs"] is None
    assert m["bands"]["mid"]["ratio"] > .99
    assert m["crest_factor_db"] == pytest.approx(3.01, abs=.01)
    assert all(i["severity"] != "error" for i in problems(m))
    write_wav(p, x*0, 48000, overwrite=True)
    m = analyze(p)
    json.dumps(m, allow_nan=False)
    assert all(v is None for v in m["loudness"].values())
    assert m["tempo"]["value"] is m["key"]["value"] is None
    assert problems(m)[0]["code"] == "silence"


def test_clicks(tmp_path):
    p = tmp_path/"click.wav"
    x = np.zeros(48000*6)
    x[::24000] = .8
    write_wav(p, x, 48000)
    assert analyze(p)["tempo"]["value"] == pytest.approx(120)


def test_tonal_estimate(tmp_path):
    t = np.arange(48000*4)/48000
    chord = sum(.2*np.sin(2*np.pi*f*t) for f in (261.63, 329.63, 392.))
    p = tmp_path/"chord.wav"
    write_wav(p, chord, 48000)
    m = analyze(p)
    assert m["key"]["value"] == "C maj"
    assert 0 < m["key"]["confidence"] <= 1
    assert m["tempo"]["value"] is None


def test_dither(tmp_path):
    x = np.zeros(48000)
    p = tmp_path/"dither.wav"
    write_wav(p, x, 48000, 16, dither=True)
    noise = read_wav(p)[0]*32768
    assert set(np.unique(noise)) == {-1., 0., 1.}
    assert noise.std() == pytest.approx(.5, abs=.01)
    write_wav(p, x, 48000, "32f", dither=True, overwrite=True)
    assert not read_wav(p)[0].any()
