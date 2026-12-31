"""FL adaptörünün köprü sözleşmesi. Köprü taklittir; gerçek FL Studio kanıtı değildir."""
import os
from pathlib import Path

import pytest

from auralith.core.contracts import Budget, Mode, Proposal, RunRequest, Scope
from auralith.core.errors import Conflict, Invalid, StaleRevision, Unavailable
from auralith.daw.base import DawDisconnected, DawError
from auralith.daw.flmcp import UNSAVED, FlMcpDaw
from auralith.daw.gateway import Gateway
from auralith.storage.db import Database
from auralith.storage.store import Store


class Bridge:
    def __init__(self):
        self.tempo, self.dirty, self.selected, self.up = 140.0, False, 1, True
        self.ch = [dict(index=i, name=n, volume=.78, pan=0.0, is_muted=False, fx_track=i + 1)
                   for i, n in enumerate(("Kick", "Bass"))]
        self.mx = [dict(index=i, name=f"Insert {i}" if i else "Master", volume_db=0.0, pan=0.0, is_muted=False,
                        sends=[0] if i else None, slots=[]) for i in range(127)]
        self.pats = {1: "Pattern 1"}
        self.notes = {(1, 0): [dict(midi=36, time_quarters=0.0, duration_quarters=1.0, velocity=.796875, pan=.2, color=3,
                                    slide=True, porta=False, muted=False, pitchofs=7, release=.4, fcut=.6, fres=.3)]}
        self.lie = False
        self.asleep = False
        self.roll_open, self.stuck, self.roll_channel = False, False, 0
        self.shown_as = "Pro-Q 3 (FabFilter)"
        self.log = []  # FL'nin geri alma geçmişi: yalnız yükleme ve kullanıcı düzenlemesi girer (26.2.3'te ölçüldü)
        self.db = {}  # (mixer/kanal, yuva) -> kazanç

    def is_connected(self):
        return self.up and not self.asleep

    def call(self, action, /, **p):
        if not self.up:
            raise RuntimeError(f"{action}: bridge unavailable")
        area, name = action.split(".")
        if action == "ui.hideWindow":
            self.roll_open = self.stuck
            return {"hidden": p["name"]}
        if action == "project.metadata":
            return {"tempo": self.tempo, "has_unsaved_changes": self.dirty, "selected_pattern": self.selected}
        if action == "transport.status":
            return {"is_playing": False}
        if action == "mixer.snapshot":
            return {"tracks": [dict(t) for t in self.mx]}
        if action == "channels.all":
            return {"channels": [dict(c) for c in self.ch]}
        if action == "patterns.list":
            return {"patterns": [{"index": i, "name": n} for i, n in sorted(self.pats.items())]}
        if action == "project.undoHistory":
            return {"count": len(self.log), "last": 0}
        if action == "plugins.name":
            return {"name": self.ch[p["index"]].get("plugin", "?")}
        if action == "plugins.params":
            rows = [{"name": "Gain", "value_string": f"{self.db.get((p['index'], p['slot']), 0):.1f}dB"}, {"name": "Type"}]
            return {"total": 2, "params": rows[p["offset"]:]}
        if action == "plugins.getParam":
            v = self.db.get((p["index"], p["slot"]), 0)
            return {"value": (v + 18) / 36, "value_string": f"{v:.1f}dB"}
        if action == "patterns.select":
            self.selected = p["index"]
            return {}
        if action == "project.save":
            self.on_save()
            self.dirty = False
            return {"ok": True}
        self.dirty = True
        if action == "transport.setTempo":
            self.tempo = p["bpm"]
        elif action == "patterns.rename":
            self.pats[p["index"]] = p["name"]
            if not p["name"] and not any(n for (i, _), n in self.notes.items() if i == p["index"]):
                del self.pats[p["index"]]
        elif action == "project.undo":
            if self.log:
                self.log.pop()()
        elif action == "plugins.setParam":
            self.db[p["index"], p["slot"]] = p["value"] * 36 - 18
            return {"value": p["value"], "value_string": f"{p['value'] * 36 - 18:.1f}dB"}
        elif action == "plugins.setParamValue":
            v = float(p["target"].split()[0])
            if abs(v) > 18:
                return {"value": 1, "verified": False, "clamped": True, "range": ["-18.0dB", "18.0dB"]}
            self.db[p["index"], p["slot"]] = v
            return {"value": (v + 18) / 36, "value_string": f"{v:.1f}dB", "verified": True}
        elif action == "mixer.loadEffect":
            slots = self.mx[p["track"]]["slots"]
            slots.append({"slot": len(slots), "name": self.shown_as})
            self.log = [slots.pop]
            return {"ok": True, "loaded": [slots[-1]]}
        else:
            row = (self.ch[p["index"]] if area == "channels" else self.mx[p["track"]])
            key, arg = {"setVolume": ("volume", "volume"), "setVolumeDb": ("volume_db", "db"), "setPan": ("pan", "pan"),
                        "mute": ("is_muted", "muted"), "setName": ("name", "name"),
                        "routeToMixer": ("fx_track", "mixer_track")}[name]
            row[key] = p[arg]
        return {"ok": True}

    def roll(self, actions, channel, pattern, **_):
        self.selected = pattern
        self.dirty = True  # gerçek FL 26.2.3 davranışı: okumak bile işaretler
        if not self.roll_open:  # gerçek FL 26.2.3: açık piyano rulosu seçilen kanala geçmez
            self.roll_open, self.roll_channel = True, channel
        key = (pattern, self.roll_channel)
        for a in actions:
            if a["action"] == "import_notes":
                assert a["clear_first"]
                plain = dict(pan=.5, color=0, slide=False, porta=False, muted=False, pitchofs=0, release=.5, fcut=.5,
                             fres=.5)
                self.notes[key] = [{**plain, **{k: v for k, v in n.items() if k not in ("time", "duration")},
                                    "midi": n["midi"] + self.lie, "time_quarters": n["time"],
                                    "duration_quarters": n["duration"]} for n in a["notes"]]
        out = {"ok": True, "state": {"notes": [dict(n) for n in self.notes.get(key, [])]}}
        for n in self.notes.get(key, []):  # gerçek FL 26.2.3: betik ham değeri, sonraki okuma 1/128 adımı görür
            if "velocity" in n:
                n["velocity"] = round(n["velocity"] * 128) / 128
        return out


@pytest.fixture
def fl(tmp_path):
    flp = tmp_path / "sarki.flp"
    flp.write_bytes(b"FLhd-v1")
    b = Bridge()
    home = tmp_path / "home"
    home.mkdir()
    store = Store(Database(home / "a.db"), home)
    b.on_save = lambda: flp.write_bytes(flp.read_bytes() + b"+")
    daw = FlMcpDaw(flp, b, b.roll, lambda: "sarki.flp", lambda name: [], roll_visible=lambda: b.roll_open)
    daw.pause = 0
    daw.reload = lambda path: False
    yield b, Gateway(store, daw), flp
    store.db.close()


def execute(gw, *operations):
    project, _ = gw.sync()
    run = gw.store.add_run(project["id"], project["active_revision"], RunRequest(prompt="x"), Budget())
    p = Proposal.model_validate({"summary": "s", "operations": list(operations)})
    plan = gw.plan(run["id"], project, p, Scope(), Mode.COLLABORATIVE)
    return gw.execute(plan, project["id"], Scope(), Mode.COLLABORATIVE, approved=True)


NOTES = {"type": "write_notes", "pattern": 1, "channel": 0,
         "notes": [{"pitch": 40, "start_beat": 0.5, "length_beat": 0.25, "velocity": 0.6}]}


def test_writes_and_never_touches_source_file(fl):
    b, gw, flp = fl
    out = execute(gw, {"type": "set_tempo", "bpm": 150}, {"type": "set_mixer_volume", "track": 2, "volume_db": -4},
                  {"type": "route_channel", "channel": 0, "mixer_track": 9}, NOTES)
    assert out.status == "applied", out
    assert (b.tempo, b.mx[2]["volume_db"], b.ch[0]["fx_track"]) == (150, -4, 9)
    [n] = b.notes[(1, 0)]
    assert (n["midi"], n["time_quarters"], n["duration_quarters"], n["velocity"]) == (40, .5, .25, 77 / 128) and flp.read_bytes() == b"FLhd-v1"


@pytest.mark.parametrize("name", ["bilinmeyen.flp", UNSAVED])
def test_project_without_a_known_file_is_edited_and_undone(fl, name):
    b, gw, flp = fl
    gw.daw.project_file, gw.daw.window_name = None, lambda: name
    old = [dict(n) for n in b.notes[(1, 0)]]
    out = execute(gw, {"type": "set_tempo", "bpm": 150}, NOTES)
    project, manual = gw.sync()
    assert out.status == "applied" and b.tempo == 150 and not manual and gw.daw.snapshot().path is None
    gw.undo(project["id"], 1)
    assert b.tempo == 140 and b.notes[(1, 0)] == old and flp.read_bytes() == b"FLhd-v1"
    with pytest.raises(Unavailable, match="dosyası belirlenemedi"):  # kaydetmek için dosya gerekir
        b.dirty = True
        gw.save(project["id"])


def test_file_found_while_a_plan_waits_does_not_block_it(fl):
    b, gw, flp = fl
    known = gw.sync()[0]["id"]  # dosyanın kendi kaydı önceki oturumdan var
    gw.last_project = gw.last_snap = None
    gw.daw.project_file, gw.daw._proven = None, None
    run = planned(gw, {"type": "set_tempo", "bpm": 150})
    here = gw.last_project
    gw.daw.project_file = flp  # onay beklerken bulundu
    assert run().status == "applied" and b.tempo == 150
    assert gw.sync()[0]["id"] == here != known and gw.daw.snapshot().path == str(flp)


def test_other_project_is_told_apart_without_files(fl):
    b, gw, _ = fl
    gw.daw.project_file, gw.daw.window_name = None, lambda: UNSAVED
    run = planned(gw, {"type": "set_tempo", "bpm": 150})
    first = gw.last_project
    gw.daw.window_name = lambda: "baska.flp"
    with pytest.raises(StaleRevision):
        run()
    assert b.tempo == 140 and gw.last_project != first
    gw.daw.window_name = lambda: UNSAVED  # aynı adsız pencere, bu kez başka içerik
    run = planned(gw, {"type": "set_tempo", "bpm": 150})
    b.ch[0]["name"], b.ch[1]["name"] = "Piyano", "Keman"
    with pytest.raises(StaleRevision):
        run()
    assert b.tempo == 140


def test_steps_of_a_closed_fl_studio_are_not_undone(fl):
    b, gw, _ = fl
    gw.daw.project_file, gw.daw.process = None, lambda: 1
    execute(gw, {"type": "set_tempo", "bpm": 150})
    gw.daw.process = lambda: 2
    with pytest.raises(Unavailable, match="yeniden açıldı"):
        gw.undo(gw.sync()[0]["id"], 1)
    assert b.tempo == 150


def test_unexpected_notes_after_write_need_human(fl):
    b, gw, _ = fl
    before = [dict(n) for n in b.notes[(1, 0)]]
    real = gw.daw.piano_roll

    def lie_once(actions, **k):
        b.lie = any(n["midi"] == 40 for a in actions for n in a.get("notes", []))
        return real(actions, **k)
    gw.daw.piano_roll = lie_once
    out = execute(gw, {"type": "set_tempo", "bpm": 150}, NOTES)
    # fark kullanıcının notası da olabilir: kendiliğinden silinmez
    assert out.status == "needs_human" and b.notes[(1, 0)] != before, out


def test_ambiguous_project_name_is_never_guessed(fl):
    _, gw, flp = fl
    gw.daw.project_file = None
    gw.daw.find = lambda name: [flp, flp.parent / "x" / "sarki.flp"]
    assert gw.daw.snapshot().path is None
    gw.daw.project_file = flp  # ayar da hangisinin açık olduğunu kanıtlamaz
    assert gw.daw.snapshot().path is None
    gw.daw.project_file = None
    gw.daw.find = lambda name: [flp]
    assert gw.daw.snapshot().path == str(flp)


def test_open_project_is_the_file_whose_content_matches(fl, monkeypatch):
    b, gw, flp = fl
    daw, looks = gw.daw, {}
    monkeypatch.setattr("auralith.daw.flp_file.look", lambda path: looks[path])
    looks[flp] = (["Baska"], 0)
    live = daw.snapshot()
    names, tempo = [c.name for c in live.channels], live.tempo_bpm
    old, open_, unlisted = (flp.parent / d / "sarki.flp" for d in ("eski", "acik", "yeni"))
    for f in (old, open_, unlisted):
        f.parent.mkdir()
        f.write_bytes(b"FLhd")
    looks |= {old: (names, tempo + 5), open_: (names, tempo), unlisted: (names, tempo)}
    find = daw._project_path
    daw.project_file, daw.find = None, lambda name: [flp, old, open_]
    assert find(names, tempo, False) == open_
    # kaydedilmemiş değişiklik: kanıtlanmış dosya korunur
    assert find([*names, "Yeni kanal"], tempo + 9, True) == open_
    # aynı adlı tek dosya bile içeriği uymuyorsa açık proje sayılmaz
    daw._proven, daw.find = None, lambda name: [flp]
    assert find(names, tempo, False) is None and find(names, tempo, True) is None
    # yeni kaydedilen, listede olmayan proje yakındaki klasörde bulunur
    daw._searched, daw.nearby = (None, 0.0), lambda name: [unlisted]
    assert find(names, tempo, False) == unlisted
    # içeriği de aynı iki kopya: yalnız kullanıcının gösterdiği
    daw._proven, daw.find = None, lambda name: [open_, unlisted]
    assert find(names, tempo, False) is None
    daw.project_file = open_
    assert find(names, tempo, False) == open_


def test_restart_with_unsaved_channels_keeps_the_known_file(fl, monkeypatch):
    b, gw, flp = fl
    gw.sync()
    daw, twin = gw.daw, flp.parent / "eski" / "sarki.flp"
    twin.parent.mkdir()
    twin.write_bytes(b"FLhd")
    names = [c.name for c in daw.snapshot().channels]
    monkeypatch.setattr("auralith.daw.flp_file.look", lambda path: (names if path == flp else ["Baska"], 120))
    daw._proven, daw.project_file, daw.find = None, None, lambda name: [twin]  # servis yeniden başladı
    assert daw._project_path([*names, "Yeni"], 140, True) is None
    # kanallar değişince bir dakika beklemeden yeniden aranır
    daw.nearby = lambda name: [flp]
    assert daw._project_path(names, 140, True) == flp
    daw._proven, daw.nearby = None, lambda name: []
    daw.seen_before = lambda: gw.store.project_files(daw.name)
    assert gw.store.project_files(daw.name) == [flp]
    assert daw._project_path([*names, "Yeni"], 140, True) == flp


def test_project_switch_or_second_window_stops_writing(fl):
    b, gw, _ = fl
    gw.sync()
    for name in ("baska.flp", None):
        gw.daw.window_name = lambda: name
        with pytest.raises(DawError, match="doğrulanamadı"):
            gw.daw.apply(Proposal.model_validate({"summary": "s", "operations": [NOTES]}).operations[0])
    assert b.notes[(1, 0)][0]["midi"] == 36


def test_project_switch_mid_run_needs_human(fl):
    b, gw, flp = fl
    other = flp.with_name("baska.flp")
    other.write_bytes(b"FLhd-x")
    gw.daw.find = lambda name: [other] if name == other.name else []
    real = gw.daw.client.call

    def switch(action, **p):
        if action == "transport.setTempo":
            gw.daw.window_name = lambda: "baska.flp"
        return real(action, **p)
    b.call = switch
    out = execute(gw, {"type": "set_tempo", "bpm": 150}, NOTES)
    assert out.status == "needs_human" and b.notes[(1, 0)][0]["midi"] == 36


def test_created_pattern_cannot_be_removed_so_human_is_told(fl):
    b, gw, _ = fl
    b.lie = True
    out = execute(gw, {"type": "create_pattern", "pattern": 2, "name": "Yeni"},
                  {"type": "write_notes", "pattern": 2, "channel": 1, "notes": NOTES["notes"]})
    assert out.status == "needs_human" and "sarki.flp" in out.message


def test_new_pattern_is_removed_on_rollback(fl):
    b, gw, _ = fl
    real = b.call
    b.call = lambda action, **p: {"ok": False, "error": "x"} if action == "transport.setTempo" else real(action, **p)
    out = execute(gw, {"type": "create_pattern", "pattern": 2, "name": "Yeni"},
                  {"type": "write_notes", "pattern": 2, "channel": 1, "notes": NOTES["notes"]},
                  {"type": "set_tempo", "bpm": 150})
    assert out.status == "restored" and list(b.pats) == [1] and not b.notes[(2, 1)]


def test_notes_reach_each_channel_of_the_pattern(fl):
    b, gw, _ = fl
    b.roll_open = True  # kullanıcı başka kanalın piyano rulosunu açık bırakmış
    other = {**NOTES, "channel": 1, "notes": [{**NOTES["notes"][0], "pitch": 50}]}
    assert execute(gw, NOTES, other).status == "applied"
    assert [b.notes[(1, c)][0]["midi"] for c in (0, 1)] == [40, 50]


def test_slide_note_is_written_and_read_back(fl):
    b, gw, _ = fl
    base = {"pitch": 60, "start_beat": 0, "length_beat": 2, "velocity": .8}
    out = execute(gw, {**NOTES, "notes": [base, {**base, "pitch": 72, "start_beat": 1, "length_beat": .5, "slide": True}]})
    assert out.status == "applied" and [n["slide"] for n in b.notes[(1, 0)]] == [False, True]


def test_piano_roll_that_stays_open_blocks_note_writes(fl):
    b, gw, _ = fl
    b.roll_open = b.stuck = True
    with pytest.raises(Unavailable, match="kapatılamadı"):
        execute(gw, NOTES)
    assert b.notes[(1, 0)][0]["midi"] == 36


def restarts(b, gw, result=None):
    """FL'yi kapatıp açan adımın taklidi; çağrıldığında kaydedilmemiş değişiklik olmamalı."""
    seen = []

    def go(path, changed):
        assert not b.dirty
        seen.append(path.read_bytes())
        return result or {"ok": True}
    gw.daw.relaunch = go
    return seen


def test_old_revision_replaces_the_file_and_fl_reopens_it(fl):
    b, gw, flp = fl
    execute(gw, {"type": "set_tempo", "bpm": 150})
    first = gw.store.revision_no(gw.last_project, 1)
    gw.daw._marks.clear()  # Auralith yeniden açıldı
    seen = restarts(b, gw)
    with pytest.raises(Unavailable, match="kaydedilmemiş"):
        gw.restore(first["id"])
    assert not seen and flp.read_bytes() == b"FLhd-v1"
    b.dirty, b.tempo = False, 140.0  # kaydedildi; FL yeniden açılınca eski dosyadaki tempo okunur
    flp.write_bytes(b"FLhd-v2")
    gw.restore(first["id"])
    assert seen == [b"FLhd-v1"] and flp.read_bytes() == b"FLhd-v1"
    assert [f.name for f in flp.parent.glob("*.flp*")] == ["sarki.flp"]


ARRANGE = {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 4}]}


@pytest.fixture
def playlist(fl, monkeypatch):
    from auralith.daw import flmcp
    b, gw, flp = fl
    gw.daw.find_sample = lambda i: flp
    monkeypatch.setattr(flmcp.flp_file, "prepare", lambda src, out, *a, dry_run: dry_run or out.write_bytes(
        src.read_bytes() + b"|dizi"))
    monkeypatch.setattr(flmcp.flp_file, "layout", lambda path: {"playlist": {}})
    return b, gw, flp


def test_arrangement_saves_backs_up_and_reopens_the_same_file(playlist):
    b, gw, flp = playlist
    b.dirty = True
    seen = restarts(b, gw)
    out = execute(gw, ARRANGE)
    assert out.status == "applied" and seen == [b"FLhd-v1+|dizi"] and flp.read_bytes() == seen[0]
    copies = {gw.store.artifact_path(a["id"]).read_bytes() for a in gw.store.artifacts(gw.last_project)}
    assert copies == {b"FLhd-v1", b"FLhd-v1+", b"FLhd-v1+|dizi"}  # kayıttan önceki, kaydedilen, dizilen
    assert "geri alındı" in gw.undo(gw.last_project, 1) and flp.read_bytes() == b"FLhd-v1+"


def test_save_waits_while_fl_moves_the_old_file_away(fl, monkeypatch):
    from auralith.daw import flmcp
    b, gw, flp = fl
    b.dirty, real, seen = True, flmcp._trace, []

    def trace(path):
        seen.append(1)
        if len(seen) == 2:
            raise FileNotFoundError(path)
        return real(path)
    monkeypatch.setattr(flmcp, "_trace", trace)
    gw.daw.save()
    assert len(seen) == 3 and not b.dirty


def test_menu_reload_needs_no_restart(playlist):
    b, gw, flp = playlist
    gw.daw.relaunch = lambda *a: pytest.fail("FL kapatıldı")
    gw.daw.reload = lambda path: path.read_bytes().endswith(b"|dizi")
    assert execute(gw, ARRANGE).status == "applied"


@pytest.mark.parametrize("asks", [False, True])
def test_reload_waits_for_the_menu_and_gives_up_on_a_question(fl, monkeypatch, asks):
    from auralith.daw import flmcp
    _, gw, flp = fl
    open_menus = [[1], [1], [], [], [], []]

    class Screen:
        def reopen_recent(self): return True
        def cancel_question(self): return asks
        def menus(self): return open_menus.pop(0)
    monkeypatch.setattr(flmcp.browser, "Screen", Screen)
    monkeypatch.setattr(flmcp.time, "sleep", lambda s: None)
    assert gw.daw._reload(flp) is not asks and len(open_menus) == (6 if asks else 1)


def test_only_the_first_recent_project_row_is_accepted():
    from auralith.daw.browser import under_header
    menu = [1] * 60 + [5] + [1] * 20 + [7] * 14 + [1] * 60  # satırlar, ince ayraç, başlık şeridi, son projeler

    def lit(at):
        return [9 if at <= y < at + 19 else c for y, c in enumerate(menu)]
    assert under_header(menu, lit(95))
    assert not under_header(menu, lit(114)) and not under_header(menu, lit(62)) and not under_header(menu, menu)


def test_file_is_put_back_when_fl_does_not_close(playlist):
    b, gw, flp = playlist
    restarts(b, gw, {"ok": False, "error": "fl_close_timeout"})
    with pytest.raises(Unavailable, match="eski hâlinde"):
        execute(gw, ARRANGE)
    assert flp.read_bytes() == b"FLhd-v1"


def test_closed_fl_is_reported_and_the_arranged_file_stays(playlist):
    b, gw, flp = playlist

    def gone(path, changed):
        gw.daw.window_name = lambda: None
        return {"ok": False, "error": "OSError"}
    gw.daw.relaunch = gone
    out = execute(gw, ARRANGE)
    assert out.status == "needs_human" and "elle aç" in out.message and flp.read_bytes().endswith(b"|dizi")


def test_unsaved_playlist_edits_are_kept_and_the_model_is_asked_again(playlist, monkeypatch):
    from auralith.daw import flmcp
    b, gw, flp = playlist
    b.dirty, seen = True, restarts(b, gw)
    monkeypatch.setattr(flmcp.flp_file, "layout", lambda path: {"playlist": {1: path.read_bytes()}})
    with pytest.raises(Unavailable, match="yeniden iste"):
        execute(gw, ARRANGE)
    assert not seen and flp.read_bytes() == b"FLhd-v1+"


def test_lost_bridge_is_disconnect_and_autonomous_is_off(fl):
    b, gw, _ = fl
    assert not gw.autonomous_allowed()
    b.up = False
    with pytest.raises(DawDisconnected):
        gw.daw.snapshot()
    with pytest.raises(DawError):
        gw.daw.render(None, 1)


# --- bağımsız inceleme bulguları (2026-12-30) ---
TEMPO = {"type": "set_tempo", "bpm": 150}


def planned(gw, *operations):
    project, _ = gw.sync()
    run = gw.store.add_run(project["id"], project["active_revision"], RunRequest(prompt="x"), Budget())
    plan = gw.plan(run["id"], project, Proposal.model_validate({"summary": "s", "operations": list(operations)}),
                   Scope(), Mode.COLLABORATIVE)
    return lambda: gw.execute(plan, project["id"], Scope(), Mode.COLLABORATIVE, approved=True)


def test_project_switched_during_checkpoint_is_never_written(fl):
    b, gw, flp = fl
    other = flp.with_name("baska.flp")
    other.write_bytes(b"FLhd-B")
    gw.daw.find = lambda name: [other]
    real = gw.daw.checkpoint

    def switch(target, expected):
        gw.daw.window_name = lambda: "baska.flp"
        return real(target, expected)
    gw.daw.checkpoint = switch
    with pytest.raises(Unavailable, match="başka bir proje"):
        planned(gw, TEMPO)()
    assert b.tempo == 140 and not gw.store.revision_no(gw.last_project, 1)["restorable"]


def test_notes_edited_while_waiting_for_approval_are_kept(fl):
    b, gw, flp = fl
    go = planned(gw, NOTES)
    b.notes[(1, 0)][0]["midi"] = 58
    with pytest.raises(StaleRevision, match="Hedef notalar"):
        go()
    assert b.notes[(1, 0)][0]["midi"] == 58


def test_unsaved_project_is_edited_live_and_never_saved_by_itself(fl):
    b, gw, flp = fl
    assert planned(gw, NOTES, TEMPO)().status == "applied" and b.dirty
    assert planned(gw, {"type": "set_mixer_volume", "track": 2, "volume_db": -1})().status == "applied"
    assert b.dirty and flp.read_bytes() == b"FLhd-v1"


def test_save_keeps_a_backup_of_the_old_file(fl):
    b, gw, flp = fl
    execute(gw, TEMPO)
    said = gw.save(gw.last_project)
    assert not b.dirty and flp.read_bytes() == b"FLhd-v1+"
    assert Path(said.split("yedeği: ")[1]).read_bytes() == b"FLhd-v1"
    assert gw.save(gw.last_project) == "Proje zaten kayıtlı."


def test_failed_save_is_reported(fl, monkeypatch):
    b, gw, flp = fl
    execute(gw, TEMPO)
    b.call = (lambda real: lambda action, **p: {"ok": False, "error": "x"} if action == "project.save"
              else real(action, **p))(b.call)
    with pytest.raises(Unavailable, match="kaydedilemedi"):
        gw.save(gw.last_project)
    assert flp.read_bytes() == b"FLhd-v1"


def test_never_saved_revision_is_not_offered_as_a_file(fl):
    b, gw, flp = fl
    execute(gw, TEMPO)
    execute(gw, {"type": "set_tempo", "bpm": 155})
    gw.daw._marks.clear()  # Auralith yeniden açıldı
    with pytest.raises(Unavailable, match="hiç kaydedilmemişti"):
        gw.restore(gw.store.revision_no(gw.last_project, 2)["id"])


@pytest.mark.parametrize("same_fl", [True, False])
def test_undo_survives_a_restart_of_auralith_but_not_of_fl(fl, tmp_path, same_fl):
    b, gw, flp = fl
    gw.daw.process = lambda: 7
    gw.daw.remember(tmp_path / "geri-alma.json")
    b.dirty = True
    assert planned(gw, NOTES, TEMPO)().status == "applied" and b.notes[(1, 0)][0]["midi"] == 40
    daw = FlMcpDaw(flp, b, b.roll, lambda: "sarki.flp", lambda name: [], roll_visible=lambda: b.roll_open)
    daw.pause, daw.process = 0, lambda: 7 if same_fl else 8
    daw.remember(tmp_path / "geri-alma.json")
    again = Gateway(gw.store, daw)
    if same_fl:
        assert "geri alındı" in again.undo(gw.last_project, 1)
        assert b.tempo == 140 and b.notes[(1, 0)][0]["midi"] == 36
    else:
        with pytest.raises(Unavailable, match="hiç kaydedilmemişti"):
            again.undo(gw.last_project, 1)
        assert b.tempo == 150


def test_sleeping_script_is_woken_before_reporting_disconnected(fl):
    b, gw, _ = fl
    real = b.call
    b.asleep, b.call = True, lambda action, **p: {} if action == "meta.ping" else real(action, **p)
    assert gw.daw.connected()


def test_unsaved_project_still_rolls_back(fl):
    b, gw, _ = fl
    real = b.call
    b.call = lambda action, **p: {"ok": False, "error": "x"} if action == "transport.setTempo" else real(action, **p)
    assert planned(gw, TEMPO)().status == "restored"
    out = planned(gw, {"type": "set_mixer_volume", "track": 2, "volume_db": -1}, NOTES, TEMPO)()
    assert out.status == "restored" and b.mx[2]["volume_db"] == 0 and b.notes[(1, 0)][0]["midi"] == 36


def test_user_edit_during_rollback_survives(fl):
    b, gw, _ = fl
    real_call, real_restore = b.call, gw.daw.restore
    b.call = lambda action, **p: ({"ok": False, "error": "x"} if action == "transport.setTempo"
                                  else real_call(action, **p))

    def restore(path, expected=None):
        b.ch[1]["name"] = "Benim basım"
        return real_restore(path, expected)
    gw.daw.restore = restore
    assert planned(gw, TEMPO)().status == "needs_human" and b.ch[1]["name"] == "Benim basım"


def test_notes_edited_by_user_before_rollback_survive(fl):
    b, gw, _ = fl
    real = b.call

    def call(action, **p):
        if action == "transport.setTempo":
            b.notes[(1, 0)][0]["midi"] = 77
            return {"ok": False, "error": "x"}
        return real(action, **p)
    b.call = call
    assert planned(gw, NOTES, TEMPO)().status == "needs_human" and b.notes[(1, 0)][0]["midi"] == 77


def test_large_change_split_into_small_steps_needs_approval(fl):
    _, gw, _ = fl
    project, _ = gw.sync()
    p = Proposal.model_validate({"summary": "s", "operations": [
        {"type": "set_mixer_volume", "track": 2, "volume_db": -3.0 * i} for i in range(1, 6)]})
    run = gw.store.add_run(project["id"], 1, RunRequest(prompt="x"), Budget())
    assert gw.plan(run["id"], project, p, Scope(), Mode.COPILOT).needs_approval


# --- ikinci inceleme (2026-12-30) ---
def after(b, action, then):
    """Köprü çağrısından hemen sonra bir kez çalışır."""
    real, left = b.call, [1]

    def call(called, /, **p):
        out = real(called, **p)
        if called == action and left:
            left.pop()
            then()
        return out
    b.call = call


def test_checkpoint_of_another_project_is_refused_even_if_user_switches_back(fl):
    b, gw, flp = fl
    other = flp.with_name("baska.flp")
    other.write_bytes(b"FLhd-B")
    gw.daw.find = lambda name: [other]
    real = gw.daw.checkpoint

    def switch(target, expected):
        gw.daw.window_name = lambda: "baska.flp"
        try:
            return real(target, expected)
        finally:
            gw.daw.window_name = lambda: "sarki.flp"
    gw.daw.checkpoint = switch
    with pytest.raises(Unavailable):
        planned(gw, TEMPO)()
    assert b.tempo == 140


def test_edit_right_after_copy_blocks_writing(fl):
    b, gw, _ = fl
    real = gw.daw.checkpoint

    def dirty(target, expected):
        out = real(target, expected)
        b.ch[0]["pan"] = .5
        return out
    gw.daw.checkpoint = dirty
    with pytest.raises(Unavailable):
        planned(gw, TEMPO)()
    assert b.tempo == 140


def test_note_edited_during_an_earlier_operation_is_kept(fl):
    b, gw, _ = fl
    go = planned(gw, TEMPO, NOTES)
    after(b, "transport.setTempo", lambda: b.notes[(1, 0)][0].update(midi=58))
    assert go().status == "restored"
    assert b.notes[(1, 0)][0]["midi"] == 58 and b.tempo == 140


def test_same_target_can_be_written_twice(fl):
    b, gw, _ = fl
    second = {**NOTES, "notes": [{**NOTES["notes"][0], "pitch": 45}]}
    assert planned(gw, NOTES, second)().status == "applied" and b.notes[(1, 0)][0]["midi"] == 45


def test_project_switch_between_read_and_import_writes_nothing(fl):
    b, gw, _ = fl
    go, real = planned(gw, NOTES), gw.daw._export

    def export(pattern, channel):
        out = real(pattern, channel)
        if gw.daw._steps is not None and gw.daw._base:
            gw.daw.window_name = lambda: "baska.flp"
        return out
    gw.daw._export = export
    with pytest.raises(DawError):
        gw.daw._base = "x"
        gw.sync()
        gw.daw.apply(Proposal.model_validate({"summary": "s", "operations": [NOTES]}).operations[0])
    assert b.notes[(1, 0)][0]["midi"] == 36 and go


def test_unverified_note_write_is_not_undone_over_user_notes(fl):
    b, gw, _ = fl
    go, real = planned(gw, NOTES), gw.daw.piano_roll
    wrote = []

    def roll(actions, **k):
        if wrote and wrote.pop():
            b.notes[(1, 0)][0]["midi"] = 77
            raise RuntimeError("okunamadı")
        wrote.extend(a["action"] == "import_notes" for a in actions if a["action"] == "import_notes")
        return real(actions, **k)
    gw.daw.piano_roll = roll
    assert go().status == "needs_human" and b.notes[(1, 0)][0]["midi"] == 77


def test_tiny_user_edit_is_seen_and_kept(fl):
    b, gw, _ = fl
    go = planned(gw, TEMPO, {"type": "set_mixer_volume", "track": 2, "volume_db": -1})
    after(b, "transport.setTempo", lambda: b.ch[1].update(pan=0.015))
    assert go().status == "needs_human" and b.ch[1]["pan"] == 0.015


# --- efekt yükleme ---
EFFECT = {"type": "load_effect", "track": 1, "plugin": "Pro-Q 3"}


@pytest.fixture
def fx(fl, tmp_path):
    preset = tmp_path / "Pro-Q 3.fst"
    preset.write_bytes(b"x")
    preset.with_suffix(".nfo").write_text("ps_file_vendorname_0=FabFilter", encoding="utf-8")
    fl[1].daw.fl_dir = tmp_path
    fl[1].daw.find_effect = lambda name, record: preset if name == "Pro-Q 3" else None
    return fl


def test_effect_is_loaded_and_read_back_under_fl_own_name(fx):
    b, gw, _ = fx
    out = planned(gw, EFFECT, TEMPO)()
    assert out.status == "applied" and gw.daw.snapshot().mixer[1].plugins == [b.shown_as] and b.tempo == 150


def test_effect_is_removed_when_a_later_operation_fails(fx):
    b, gw, _ = fx
    real = b.call
    b.call = lambda action, **p: {"ok": False, "error": "x"} if action == "transport.setTempo" else real(action, **p)
    out = planned(gw, EFFECT, TEMPO)()
    assert out.status == "restored" and not b.mx[1]["slots"]


PARAM = {"type": "set_plugin_param", "track": 1, "plugin": "Pro-Q 3", "param": "gain", "value": "-3 dB"}


def test_effect_is_added_and_tuned_later_then_both_are_undone(fx):
    b, gw, _ = fx
    assert planned(gw, EFFECT)().status == "applied"
    project, _ = gw.sync()
    p = Proposal.model_validate({"summary": "s", "operations": [PARAM]})
    run = gw.store.add_run(project["id"], project["active_revision"], RunRequest(prompt="x"), Budget())
    assert gw.plan(run["id"], project, p, Scope(), Mode.COLLABORATIVE).diff[0]["before"] == "0.0dB"
    assert planned(gw, PARAM)().status == "applied" and b.db[(1, 0)] == -3
    assert gw.daw.plugin_state() == {"mixer 1: Pro-Q 3 (FabFilter)": {"Gain": "-3.0dB"}}
    gw.undo(project["id"], 2)
    assert b.db[(1, 0)] == 0 and b.mx[1]["slots"]
    gw.restore(gw.store.revision_no(project["id"], 1)["id"])
    assert not b.mx[1]["slots"]


def test_knob_with_a_worded_end_is_searched(fx):
    _, gw, _ = fx
    at = []

    def call(action, **p):
        at.append(p["value"])
        hz = p["value"] * 3000
        return {"value": p["value"], "value_string": "Off" if hz < 20 else f"{hz:.0f}Hz"}
    gw.daw._call = call
    assert abs(gw.daw._seek({}, "300 Hz")["value"] - 0.1) < 0.003 and len(at) < 20
    assert gw.daw._seek({}, "0.3kHz")["value_string"].endswith("Hz")
    assert gw.daw._seek({}, "9000Hz") is None and gw.daw._seek({}, "5 dB") is None


def test_one_refused_knob_does_not_undo_the_rest(fx):
    b, gw, _ = fx
    out = planned(gw, EFFECT)()
    out = planned(gw, {**PARAM, "value": "90 dB"}, TEMPO)()
    assert out.status == "applied" and out.applied == 1 and "Atlanan ayar" in out.message
    assert b.db[(1, 0)] == 0 and b.mx[1]["slots"]


@pytest.mark.skipif(os.name != "nt", reason="Windows")
def test_our_copy_is_recognised_under_its_redirected_path(fx, tmp_path):
    import _winapi
    b, gw, _ = fx
    real, link = tmp_path / "gercek", tmp_path / "baglanti"
    real.mkdir()
    _winapi.CreateJunction(str(real), str(link))
    copy = gw.daw.checkpoint(link, gw.daw.snapshot())
    before = gw.daw.snapshot().tempo_bpm
    b.tempo = before + 7
    gw.daw.restore(copy.resolve())
    assert gw.daw.snapshot().tempo_bpm == before


def test_undo_falls_back_to_the_file_when_fl_history_is_not_enough(fx):
    b, gw, flp = fx
    assert planned(gw, EFFECT)().status == "applied"
    b.log = [lambda: None]  # FL'nin geçmişi efekti kaldırmıyor
    seen = []

    def go(path, changed):
        seen.append(path.read_bytes())
        b.mx[1]["slots"].clear()
        return {"ok": True}
    gw.daw.relaunch = go
    gw.undo(gw.last_project, 1)
    assert seen == [b"FLhd-v1"] and not b.mx[1]["slots"] and flp.read_bytes() == b"FLhd-v1"
    assert next(gw.store.home.rglob("geri-almadan-once.flp")).read_bytes() == b"FLhd-v1+"


def test_wrong_setting_is_refused_before_anything_changes(fx):
    b, gw, _ = fx
    assert planned(gw, EFFECT)().status == "applied"
    with pytest.raises(Invalid, match="Yakın adlar: Gain"):
        planned(gw, {**PARAM, "param": "Gainn"})
    with pytest.raises(Invalid, match="takılı değil"):
        planned(gw, {**PARAM, "track": 2})
    out = planned(gw, {**PARAM, "value": "40 dB"})()
    assert out.status == "restored" and "18.0dB" in out.details[0] and b.db[(1, 0)] == 0


def test_settings_of_an_unknown_effect_wait_for_the_next_message(fx):
    with pytest.raises(Invalid, match="sonraki mesajda"):
        planned(fx[1], EFFECT, PARAM)


def test_user_edit_after_the_effect_is_never_undone(fx):
    b, gw, _ = fx
    assert planned(gw, EFFECT)().status == "applied"
    b.log.append(lambda: pytest.fail("kullanıcının düzenlemesi geri alındı"))
    with pytest.raises(Unavailable, match="başka düzenlemeler"):
        gw.restore(gw.store.revision_no(gw.last_project, 1)["id"])
    assert b.mx[1]["slots"]


def test_manual_change_blocks_undo(fl):
    b, gw, _ = fl
    execute(gw, TEMPO)
    b.ch[0]["pan"] = 0.5
    with pytest.raises(Conflict, match="elle"):
        gw.undo(gw.last_project, 1)
    assert b.tempo == 150


class Loader:
    def __init__(self, bridge):
        self.b = bridge

    def ready(self):
        pass

    def load(self, preset):
        self.b.ch.append(dict(index=len(self.b.ch), name="auralithkanal", volume=.78125, pan=0.0, is_muted=False,
                              fx_track=0, type=2, plugin=preset.decode()))
        self.b.log = [self.b.ch.pop]


SYNTH = {"type": "load_instrument", "channel": 2, "plugin": "3x Osc", "name": "Lead", "mixer_track": 3}


def test_instrument_gets_its_own_channel_notes_and_is_undone(fl, tmp_path):
    b, gw, _ = fl
    preset = tmp_path / "3x Osc.fst"
    preset.write_bytes(b"3x Osc")
    gw.daw.find_effect, gw.daw.loader = lambda name, record: preset, Loader(b)
    out = planned(gw, SYNTH, {**NOTES, "channel": 2})()
    assert out.status == "applied", out
    assert b.ch[2]["name"] == "Lead" and b.ch[2]["fx_track"] == 3 and b.notes[(1, 2)][0]["midi"] == 40
    gw.undo(gw.last_project, 1)
    assert len(b.ch) == 2 and b.notes[(1, 0)][0]["midi"] == 36
    preset.write_bytes(b"Baska")
    out = planned(gw, SYNTH)()
    assert out.status == "restored" and len(b.ch) == 2 and "yerine 'Baska'" in out.details[0]


def test_effect_missing_from_fl_database_changes_nothing(fx):
    b, gw, _ = fx
    assert planned(gw, {**EFFECT, "plugin": "Yok"})().status == "restored" and not b.mx[1]["slots"]


# --- üçüncü inceleme (2026-12-30) ---
def test_verified_notes_are_restored_with_all_properties(fl):
    b, gw, _ = fl
    before, real = [dict(n) for n in b.notes[(1, 0)]], b.call
    b.call = lambda action, **p: {"ok": False, "error": "x"} if action == "transport.setTempo" else real(action, **p)
    assert planned(gw, NOTES, TEMPO)().status == "restored" and b.notes[(1, 0)] == before


def test_note_edited_right_after_import_is_kept(fl):
    b, gw, _ = fl
    go, real = planned(gw, NOTES), gw.daw.piano_roll

    def roll(actions, **k):
        out = real(actions, **k)
        if any(a["action"] == "import_notes" for a in actions):
            b.notes[(1, 0)][0]["midi"] = 77
        return out
    gw.daw.piano_roll = roll
    assert go().status == "needs_human" and b.notes[(1, 0)][0]["midi"] == 77


def test_user_notes_in_a_new_pattern_are_not_overwritten(fl):
    b, gw, _ = fl
    go = planned(gw, {"type": "create_pattern", "pattern": 2, "name": "Yeni"}, {**NOTES, "pattern": 2})
    after(b, "patterns.rename", lambda: b.notes.__setitem__((2, 0), [{**b.notes[(1, 0)][0], "midi": 77}]))
    assert go().status == "needs_human" and b.notes[(2, 0)][0]["midi"] == 77


def test_project_dirtied_during_the_read_is_reported_as_unsaved(fl):
    b, gw, _ = fl
    after(b, "patterns.list", lambda: setattr(b, "dirty", True))
    assert gw.daw.snapshot().dirty


def test_silent_level_change_by_user_is_seen(fl):
    b, gw, _ = fl
    b.mx[2]["volume_db"] = -63.0
    go = planned(gw, TEMPO)
    after(b, "transport.setTempo", lambda: b.mx[2].update(volume_db=-70.0))
    assert go().status == "needs_human" and b.mx[2]["volume_db"] == -70


def test_effect_slots_changed_by_user_stop_the_plan(fx):
    b, gw, _ = fx
    b.mx[1]["slots"] = [{"slot": 0, "name": "EQ"}, {"slot": 1, "name": "Gate"}]
    go = planned(gw, EFFECT, TEMPO)
    after(b, "mixer.loadEffect", lambda: b.mx[1].update(slots=[{"slot": i, "name": n} for i, n in
                                                              enumerate(("Gate", "EQ", b.shown_as))]))
    assert go().status == "needs_human" and b.tempo == 140


# --- dördüncü inceleme (2026-12-30) ---
@pytest.mark.parametrize("edit", [{"muted": True}, {"color": 12}, {"time_quarters": 0.515625}])
def test_any_note_edit_right_after_import_is_kept(fl, edit):
    b, gw, _ = fl
    go, real = planned(gw, NOTES, TEMPO), gw.daw.piano_roll

    def roll(actions, **k):
        out = real(actions, **k)
        if actions[0]["action"] == "import_notes":
            b.notes[(1, 0)][0].update(edit)
        return out
    gw.daw.piano_roll = roll
    assert go().status == "needs_human"
    kept = b.notes[(1, 0)][0]
    assert edit.items() <= kept.items() and b.tempo != 150


def test_change_below_read_precision_is_not_rewritten(fl):
    b, gw, _ = fl
    go, real = planned(gw, TEMPO, {"type": "set_mixer_volume", "track": 2, "volume_db": -1}), b.call

    def call(action, **p):
        if action == "mixer.setVolumeDb":
            b.ch[1]["pan"] = 0.0005
            return {"ok": False, "error": "x"}
        return real(action, **p)
    b.call = call
    assert go().status == "restored" and b.ch[1]["pan"] == 0.0005


def test_wrong_effect_is_never_counted_as_applied(fx):
    b, gw, _ = fx
    b.shown_as = "Delay"
    out = planned(gw, EFFECT, TEMPO)()
    assert out.status == "needs_human" and "Delay" in out.message and b.tempo != 150


def test_load_reply_and_project_must_agree(fx):
    b, gw, _ = fx
    real = b.call

    def call(action, **p):
        r = real(action, **p)
        return {"ok": True, "loaded": [{"name": "Delay"}]} if action == "mixer.loadEffect" else r
    b.call = call
    assert planned(gw, EFFECT, TEMPO)().status == "needs_human" and b.tempo != 150


@pytest.mark.parametrize("asked, shown, vendor, same", [
    ("Pro-Q 3", "FabFilter Pro-Q 3", "FabFilter", True), ("Fruity Limiter", "Fruity limiter", "Image-Line", True),
    ("Pro-Q 3", "FabFilter Pro-Q 3", "", False), ("Ozone 11", "Ozone 11 Imager", "iZotope", False),
    ("Fruity Parametric EQ 2", "Fruity Parametric EQ", "Image-Line", False),
    ("Fruity Delay 3", "Fruity Delay", "Image-Line", False), ("Delay", "Delay Line", "Image-Line", False),
    ("Pro-Q 3", "Pro-Q 3 (FabFilter)", "FabFilter", True)])
def test_only_the_vendor_may_differ_in_plugin_names(asked, shown, vendor, same):
    from auralith.daw.ops import same_plugin
    assert same_plugin(asked, shown, vendor) is same
