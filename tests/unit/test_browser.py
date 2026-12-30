"""Tarayıcıdan ses ekleme. FL taklittir; gerçek FL Studio kanıtı değildir."""
import pytest

from auralith.core.contracts import Proposal, Scope
from auralith.daw import browser, ops
from auralith.daw.base import DawError


class FakeFL:
    """Köprü ve pencereler birlikte: yazılan ad tek sonuç verir, menünün ikinci satırı kanal açar."""

    def __init__(self, files, leftover="", playing=False, works=True):
        self.files, self.box, self.playing, self.works = files, leftover, playing, works
        self.channels, self.menu, self.keys, self.steps, self.refreshed = [{"name": "Kick"}], [], [], 0, 0

    def call(self, action, **p):
        if action == "transport.status":
            return {"is_playing": self.playing}
        if action == "channels.all":
            return {"channels": list(self.channels)}
        if action == "ui.browserNavigate":
            self.steps += p["direction"] != 0
            hit = next((f for f in self.files if self.box and f.startswith(self.box)), None)
            return {"caption": hit or "User data", "file_type": browser.AUDIO if hit else -100}
        if action == "ui.browserSelect":
            self.menu = [1]
        return {"ok": True}

    def refresh(self):
        self.refreshed += 1

    def type(self, text):
        self.box += text

    def clear(self):
        assert self.box, "boş kutuda düğme başka iş yapar"
        self.box = ""

    def menus(self):
        return list(self.menu)

    def press(self, menu, *keys):
        self.keys += keys
        self.menu = []
        if keys == (browser.DOWN, browser.DOWN, browser.ENTER) and self.works:
            self.channels.append({"name": next(f for f in self.files if f.startswith(self.box)).removesuffix(".wav")})


def loader(fl):
    return browser.SampleLoader(fl.call, fl, lambda _: None)


def test_sound_is_searched_not_browsed():
    fl = FakeFL(["auralithabc Clap.wav", "auralithxyz Snare.wav"])
    assert loader(fl).load("auralithabc")["name"] == "auralithabc Clap"
    assert fl.steps == 0 and fl.box == "" and len(fl.channels) == 2


def test_text_left_in_the_search_box_is_cleared_once():
    fl = FakeFL(["auralithabc Clap.wav"], leftover="kick")
    loader(fl).load("auralithabc")
    assert len(fl.channels) == 2


def test_wrong_selection_never_opens_a_menu():
    fl = FakeFL([])
    with pytest.raises(DawError, match="bulunamadı"):
        loader(fl).load("auralithabc")
    assert not fl.keys and len(fl.channels) == 1


def test_nothing_is_touched_while_the_song_plays():
    fl = FakeFL(["auralithabc Clap.wav"], playing=True)
    with pytest.raises(DawError, match="durdur"):
        loader(fl).load("auralithabc")
    assert fl.box == "" and not fl.keys


def test_missing_channel_is_reported():
    with pytest.raises(DawError, match="açmadı"):
        loader(FakeFL(["auralithabc Clap.wav"], works=False)).load("auralithabc")


def test_staged_copy_is_made_once_and_source_stays(tmp_path):
    src = tmp_path / "Benim $ Clap.WAV"
    src.write_bytes(b"ses")
    assert browser.stage([src, src], tmp_path / "fl") and not browser.stage([src], tmp_path / "fl")
    [copy] = (tmp_path / "fl" / browser.FOLDER).iterdir()
    assert copy.name.startswith(browser.token(src) + " ") and copy.suffix == ".wav" and src.read_bytes() == b"ses"


def test_adding_a_sound_edits_the_open_project_unless_the_playlist_changes():
    add = {"type": "add_sample_channel", "channel": 2, "sample": "x", "name": "Clap", "mixer_track": 1}
    clips = {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 1}]}
    live = Proposal.model_validate({"summary": "x", "operations": [add]})
    assert not ops.file_plan(live)
    assert ops.file_plan(Proposal.model_validate({"summary": "x", "operations": [add, clips]}))
    with pytest.raises(Exception, match="bütün projeyi"):
        ops.check_scope(live.operations[0], Scope(channels=[1]))
