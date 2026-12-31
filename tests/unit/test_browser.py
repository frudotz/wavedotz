"""Tarayıcıdan ses ekleme. FL taklittir; gerçek FL Studio kanıtı değildir."""
import struct

import pytest
from fl_studio_mcp import flp_parser, flp_writer

from wavedotz.core.contracts import Proposal, Scope
from wavedotz.daw import browser, ops
from wavedotz.daw.base import DawBusy, DawError


class FakeFL:
    """Köprü ve pencereler birlikte. Kayıt, tarayıcı yenilenene kadar aramada çıkmaz."""

    def __init__(self, leftover="", playing=False, works=True, wrong_menu=False, indexed=False):
        self.box, self.playing, self.works, self.wrong, self.indexed = leftover, playing, works, wrong_menu, indexed
        self.channels, self.menu, self.keys, self.steps, self.front, self.refreshed = [{"name": "Kick"}], [], [], 0, "", 0

    def call(self, action, **p):
        if action == "transport.status":
            return {"is_playing": self.playing}
        if action == "channels.all":
            return {"channels": list(self.channels)}
        if action == "ui.showWindow":
            self.front = p["name"]
        if action == "ui.browserNavigate":
            self.steps += p["direction"] != 0
            return {"caption": f"{browser.HELPER}.fst" if self.indexed and self.box == browser.HELPER else ""}
        if action == "ui.browserSelect":
            self.menu = ["item" if self.front == "browser" and not self.wrong else "FILE"]
        return {"ok": True}

    def refresh(self):
        self.refreshed, self.indexed = self.refreshed + 1, True

    def type(self, text):
        self.box += text

    def clear(self):
        assert self.box, "boş kutuda düğme başka iş yapar"
        self.box = ""

    def menus(self):
        return list(self.menu)

    def beside_browser(self, menu):
        return menu == "item"

    def press(self, menu, *keys):
        self.keys.append((menu, *keys))
        self.menu = []
        if keys == (browser.HOME, browser.DOWN, browser.ENTER) and self.works:
            self.channels.append({"name": browser.HELPER})
            self.front = "channel"  # FL eklenen kanalın penceresini öne getirir


def loader(fl, root):
    return browser.ChannelLoader(fl.call, root, fl, lambda _: None)


def test_two_channels_need_one_refresh_and_no_browsing(tmp_path):
    fl = FakeFL()
    run = loader(fl, tmp_path)
    run.load(b"bir")
    fl.channels[-1]["name"] = "Clap"
    run.load(b"iki")
    assert len(fl.channels) == 3 and fl.refreshed == 1 and fl.steps == 0 and fl.box == ""
    assert [f.name for f in (tmp_path / browser.FOLDER).iterdir()] == ["wavedotzkanal.fst"] and run.file.read_bytes() == b"iki"


def test_text_left_in_the_search_box_is_cleared(tmp_path):
    fl = FakeFL(leftover="kick", indexed=True)
    loader(fl, tmp_path).load(b"x")
    assert len(fl.channels) == 2


def test_no_choice_is_made_in_another_menu(tmp_path):
    fl = FakeFL(wrong_menu=True, indexed=True)
    with pytest.raises(DawError, match="hiçbir şey seçilmedi"):
        loader(fl, tmp_path).load(b"x")
    assert fl.keys == [("FILE", browser.ESC)] and len(fl.channels) == 1


def test_nothing_is_touched_while_the_song_plays(tmp_path):
    fl = FakeFL(playing=True)
    with pytest.raises(DawError, match="durdur"):
        loader(fl, tmp_path).load(b"x")
    assert fl.box == "" and not fl.keys and not list(tmp_path.iterdir())


def test_missing_channel_is_reported(tmp_path):
    with pytest.raises(DawError, match="açmadı"):
        loader(FakeFL(works=False, indexed=True), tmp_path).load(b"x")


def test_instrument_that_gets_its_name_late_is_not_a_failure(tmp_path):
    fl, polls = FakeFL(indexed=True), []

    def call(action, **p):
        r = fl.call(action, **p)
        if action == "channels.all" and len(fl.channels) == 2:
            polls.append(1)
            if len(polls) < 4:  # FL Slayer: kanal var, adı henüz bizim kaydımızınki değil
                r["channels"][-1] = {"name": "FL Slayer"}
        return r
    made = browser.ChannelLoader(call, tmp_path, fl, lambda _: None).load(b"x")
    assert made["name"] == browser.HELPER and len(polls) == 4


def test_preset_points_to_the_original_sound(tmp_path):
    enc = flp_writer._encode_event
    body = enc(199, b"11.0.4\0") + enc(21, 0) + enc(132, 0) + enc(192, b"Sampler\0")
    template = b"FLhd" + struct.pack("<IHHH", 6, 0x20, 1, 96) + b"FLdt" + struct.pack("<I", len(body)) + body
    out = browser.sampler(template, tmp_path / "Şarkı Clap.wav", 16, True)
    events = {k: bytes(raw) for k, _, raw in flp_parser._iter_raw_events(memoryview(out[22:]))}
    assert struct.unpack("<I", out[18:22])[0] == len(out) - 22 and events[132] == enc(132, 17 << 16 | 17)
    assert f"{tmp_path / 'Şarkı Clap.wav'}".encode("utf-16-le") in events[196] and 192 not in events
    with pytest.raises(DawError):
        browser.sampler(b"bozuk", tmp_path, 0, True)


def test_adding_a_sound_edits_the_open_project_unless_the_playlist_changes():
    add = {"type": "add_sample_channel", "channel": 2, "sample": "x", "name": "Clap", "mixer_track": 1}
    clips = {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 1}]}
    live = Proposal.model_validate({"summary": "x", "operations": [add]})
    assert not ops.file_plan(live)
    assert ops.file_plan(Proposal.model_validate({"summary": "x", "operations": [add, clips]}))
    with pytest.raises(Exception, match="bütün projeyi"):
        ops.check_scope(live.operations[0], Scope(channels=[1]))


def test_script_menu_is_counted_from_the_end_whatever_the_mouse_points_at():
    from fl_studio_mcp import fl_windows

    from wavedotz.daw.flmcp import _count_from_the_end
    up, end, enter, esc = browser.UP, browser.END, browser.ENTER, browser.ESC
    assert browser.from_the_end([up, up, up, enter]) == [end, up, up, enter]
    assert browser.from_the_end([up, enter]) == [end, enter] and browser.from_the_end([esc]) == [esc]
    _count_from_the_end()
    _count_from_the_end()
    sent = []
    screen = type("U", (), {"PostMessageW": lambda self, h, m, vk, x: m == fl_windows.WM_KEYDOWN and sent.append(vk)})()
    fl_windows._post_keys(screen, 1, [up, up, enter])
    assert sent == [end, up, enter]


def test_our_own_script_menu_is_waited_out_but_the_users_is_reported(tmp_path):
    fl, waits = FakeFL(), []
    fl.menu = ["betik"]

    def wait(seconds):
        waits.append(seconds)
        if sum(waits) >= 0.8:
            fl.menu = []
    browser.ChannelLoader(fl.call, tmp_path, fl, wait).ready()
    fl.menu = ["kullanıcının"]
    with pytest.raises(DawBusy, match="menü"):
        loader(fl, tmp_path).ready()
    assert not fl.keys
