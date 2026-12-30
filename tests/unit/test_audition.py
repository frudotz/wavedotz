"""Kütüphane seslerini seçmeden önce dinletme."""
import json
import struct

import pytest

from auralith.library import ears, samples
from auralith.providers.base import Completion, ProviderError

OGG = b"OggS" + bytes(22) + b"\1\3ses"  # tek sayfa, 3 bayt içerik
DONE = {"summary": "Seçtim.", "operations": []}


def chunk(tag, body):
    return tag + struct.pack("<I", len(body)) + body + b"\0" * (len(body) % 2)


def riff(*chunks):
    body = b"WAVE" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_ogg_inside_wav_is_sent_without_the_container(tmp_path):
    f = tmp_path / "a.wav"
    f.write_bytes(riff(chunk(b"fmt ", b"g" * 18), chunk(b"data", OGG), chunk(b"LIST", b"fazla")))
    assert ears.audio(f) == (OGG, ".ogg")
    f.write_bytes(riff(chunk(b"fmt ", b"g" * 18 + OGG + b"dolgu"), chunk(b"data", OGG)))
    assert ears.audio(f) == (OGG + OGG, ".ogg")
    first = b"OggS\0\2" + OGG[6:]
    f.write_bytes(riff(chunk(b"fmt ", b"g" * 18 + first), chunk(b"data", first + OGG)))
    assert ears.audio(f) == (first + OGG, ".ogg")  # başlık iki kez gitmez
    pcm = riff(chunk(b"fmt ", b"\1" * 16), chunk(b"data", b"\0" * 8))
    f.write_bytes(pcm)
    assert ears.audio(f) == (pcm, ".wav") and f.read_bytes() == pcm
    f.write_bytes(b"RIFF\0\0")
    ears.audio(f)  # bozuk dosya çökertmez
    (tmp_path / "a.wv").write_bytes(b"wvpk")
    assert ears.audio(tmp_path / "a.wv") is None


def test_only_the_sound_stream_of_a_mixed_ogg_is_sent(tmp_path):
    def page(serial, body):
        return b"OggS\0\0" + b"\0" * 8 + struct.pack("<I", serial) + b"\0" * 8 + bytes([1, len(body)]) + body
    f = tmp_path / "a.wav"
    f.write_bytes(riff(chunk(b"fmt ", b"g" * 18), chunk(b"data", page(0, b"ses") + page(16, b"ek") + page(0, b"son"))))
    assert ears.audio(f) == (page(0, b"ses") + page(0, b"son"), ".ogg")


def test_the_content_decides_the_format_not_the_extension(tmp_path):
    f = tmp_path / "a.wav"
    for raw, want in ((OGG, (OGG, ".ogg")), (b"fLaC1", (b"fLaC1", ".flac")), (b"wvpk", None), (b"", None)):
        f.write_bytes(raw)
        assert ears.audio(f) == want


@pytest.fixture
def kit(studio):
    def make(*answers, cloud=True):
        st = studio(*answers)
        root = st.s.home / "sesler"
        for rel in ("Kick/Trap Kick.wav", "Kick/Soft Kick.wav", "Kick/Eski.wv"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(rel.encode())
        st.s.library.refresh()
        st.s.daw.unsupported -= {"sample.load"}
        cfg = st.http.get("/v1/config").json()
        cfg["privacy"]["cloud_audio"] = cloud
        assert st.http.put("/v1/config", json=cfg).status_code == 200
        st.ids = {s["name"]: s["id"] for s in st.s.library.search("kick")}
        return st
    return make


def test_model_hears_candidates_once_and_remembers_them(kit):
    st, seen = kit(), []
    ask = {"summary": "Dinleyeyim", "audition": [*st.ids.values(), "uydurma"], "operations": []}
    st.model.answers = [json.dumps(x) for x in (ask, DONE, ask, DONE)]

    def listen(folder, prompt, model, timeout, cancel):
        names = sorted(f.name for f in folder.iterdir())
        seen.append({f.name: f.read_bytes() for f in folder.iterdir()})
        return Completion("```json\n" + json.dumps({names[0]: "koyu ve sert", names[1]: "ince", "x": "y"}) + "\n```")
    st.model.listen = listen
    run = st.run("beat yap, kick ekle")
    assert run["status"] == "done" and sorted(seen[0]) == ["01.wav", "02.wav"]
    assert "SES SEÇİMİ:" in st.model.prompts[0] and "SES SEÇİMİ:" not in st.model.prompts[1]
    assert "» koyu ve sert" in st.model.prompts[1]
    st.run("beat yap, kick ekle")
    assert len(seen) == 1 and "» koyu ve sert" in st.model.prompts[2]  # ikinci kez gönderilmez
    f = st.s.home / "sesler/Kick/Trap Kick.wav"
    f.write_bytes(b"baska bir ses")
    offered = {"sesler": {"kick": dict.fromkeys(st.ids.values(), "")}}
    again = st.s.library.to_hear([st.ids["Trap Kick.wav"], st.ids["Soft Kick.wav"]], offered)
    assert list(again.values()) == [f]  # dosya değişti: yalnız o yeniden dinlenir


def test_library_sounds_stay_here_without_permission(kit):
    st = kit(cloud=False)
    st.model.answers = [json.dumps({"summary": "Dinleyeyim", "audition": list(st.ids.values()), "operations": []})]
    st.model.listen = lambda *a: pytest.fail("izinsiz gönderildi")
    assert st.run("beat yap")["status"] == "done" and "SES SEÇİMİ:" not in st.model.prompts[0]


def test_failed_listening_falls_back_to_names(kit):
    st = kit()
    st.model.answers = [json.dumps(x) for x in (
        {"summary": "Dinleyeyim", "audition": list(st.ids.values()), "operations": []}, DONE)]

    def broken(*a):
        raise ProviderError("bozuk")
    st.model.listen = broken
    assert st.run("beat yap")["status"] == "done" and "adlarına göre seç" in st.model.prompts[1]
    assert not (st.s.home / "sounds.json").exists() or json.loads((st.s.home / "sounds.json").read_text()) == {}


def test_one_broken_file_does_not_silence_the_others(kit):
    st, sizes = kit(), []
    st.model.answers = [json.dumps(x) for x in (
        {"summary": "Dinleyeyim", "audition": list(st.ids.values()), "operations": []}, DONE)]

    def picky(folder, *a):
        got = {f.name: f.read_bytes() for f in folder.iterdir()}
        sizes.append(len(got))
        if any(b"Trap" in v for v in got.values()):
            raise ProviderError("bozuk dosya")
        return Completion(json.dumps({n: "tok" for n in got}))
    st.model.listen = picky
    assert st.run("beat yap")["status"] == "done"
    assert sizes == [2, 1, 1] and "Soft Kick.wav » tok" in st.model.prompts[1]


def test_liked_sounds_are_offered_again(tmp_path):
    for i in range(40):
        (tmp_path / f"Kick {chr(65 + i % 26)}{'x' * (i // 26)}.wav").write_bytes(b"x")
    found = samples.scan(tmp_path)[0]
    for seed in "abcde":
        names = [s.name for s in samples.suggest(found, "beat", seed, liked='beğendi (sesler: kick q.wav): "iyi"')["kick"]]
        assert "Kick Q.wav" in names


def test_comment_note_names_the_sounds(kit):
    st = kit()
    st.model.answers = [json.dumps(DONE)]
    st.run("merhaba")
    last = {"result_revision_id": st.s.store.db.one("SELECT id FROM revisions")["id"],
            "plan": {"proposal": {"summary": "Kick ekler", "operations": [{"file": "Trap Kick.wav"}, {"type": "x"}]}}}
    assert st.s.learn(last, "liked", "çok iyi")
    [p] = st.http.get("/v1/memory/preferences").json()
    assert 'beğendi (sesler: Trap Kick.wav): "çok iyi"' in p["claim"]
