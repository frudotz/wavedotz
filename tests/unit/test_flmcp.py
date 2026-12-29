"""FL adaptörünün köprü sözleşmesi. Köprü taklittir; gerçek FL Studio kanıtı değildir."""
import pytest

from auralith.core.contracts import Budget, Mode, Proposal, RunRequest, Scope
from auralith.core.errors import StaleRevision, Unavailable
from auralith.daw.base import DawDisconnected, DawError
from auralith.daw.flmcp import FlMcpDaw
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
        self.notes = {(1, 0): [dict(midi=36, time_quarters=0.0, duration_quarters=1.0, velocity=.8, pan=.2, color=3,
                                    slide=True, porta=False, muted=False, pitchofs=7, release=.4, fcut=.6, fres=.3)]}
        self.lie = False

    def is_connected(self):
        return self.up

    def call(self, action, **p):
        if not self.up:
            raise RuntimeError(f"{action}: bridge unavailable")
        area, name = action.split(".")
        if action == "project.metadata":
            return {"tempo": self.tempo, "has_unsaved_changes": self.dirty, "selected_pattern": self.selected}
        if action == "mixer.snapshot":
            return {"tracks": [dict(t) for t in self.mx]}
        if action == "channels.all":
            return {"channels": [dict(c) for c in self.ch]}
        if action == "patterns.list":
            return {"patterns": [{"index": i, "name": n} for i, n in sorted(self.pats.items())]}
        if action == "patterns.select":
            self.selected = p["index"]
            return {}
        self.dirty = True
        if action == "transport.setTempo":
            self.tempo = p["bpm"]
        elif action == "patterns.rename":
            self.pats[p["index"]] = p["name"]
        else:
            row = (self.ch[p["index"]] if area == "channels" else self.mx[p["track"]])
            key, arg = {"setVolume": ("volume", "volume"), "setVolumeDb": ("volume_db", "db"), "setPan": ("pan", "pan"),
                        "mute": ("is_muted", "muted"), "setName": ("name", "name"),
                        "routeToMixer": ("fx_track", "mixer_track")}[name]
            row[key] = p[arg]
        return {"ok": True}

    def roll(self, actions, channel, pattern, **_):
        self.selected = pattern
        key = (pattern, channel)
        for a in actions:
            if a["action"] == "import_notes":
                assert a["clear_first"]
                plain = dict(pan=.5, color=0, slide=False, porta=False, muted=False, pitchofs=0, release=.5, fcut=.5,
                             fres=.5)
                self.notes[key] = [{**plain, **{k: v for k, v in n.items() if k not in ("time", "duration")},
                                    "midi": n["midi"] + self.lie, "time_quarters": n["time"],
                                    "duration_quarters": n["duration"]} for n in a["notes"]]
        return {"ok": True, "state": {"notes": [dict(n) for n in self.notes.get(key, [])]}}


@pytest.fixture
def fl(tmp_path):
    flp = tmp_path / "sarki.flp"
    flp.write_bytes(b"FLhd-v1")
    b = Bridge()
    home = tmp_path / "home"
    home.mkdir()
    store = Store(Database(home / "a.db"), home)
    yield b, Gateway(store, FlMcpDaw(flp, b, b.roll, lambda: "sarki.flp", lambda name: [])), flp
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
    assert (n["midi"], n["time_quarters"], n["duration_quarters"], n["velocity"]) == (40, .5, .25, .6) and flp.read_bytes() == b"FLhd-v1"


def test_unsaved_or_unknown_project_blocks_writing(fl):
    b, gw, _ = fl
    b.dirty = True
    with pytest.raises(Unavailable, match="Ctrl"):
        execute(gw, {"type": "set_tempo", "bpm": 150})
    b.dirty = False
    gw.daw.window_name = lambda: "baska.flp"
    with pytest.raises(Unavailable, match="dosyası bulunamadı"):
        execute(gw, {"type": "set_tempo", "bpm": 150})
    assert b.tempo == 140


def test_wrong_notes_roll_back_with_earlier_operations(fl):
    b, gw, _ = fl
    before = [dict(n) for n in b.notes[(1, 0)]]
    real = gw.daw.piano_roll

    def lie_once(actions, **k):
        b.lie = any(n["midi"] == 40 for a in actions for n in a.get("notes", []))
        return real(actions, **k)
    gw.daw.piano_roll = lie_once
    out = execute(gw, {"type": "set_tempo", "bpm": 150}, NOTES)
    assert out.status == "restored", out
    assert b.tempo == 140 and b.notes[(1, 0)] == before  # pan, renk, slide… dahil


def test_ambiguous_project_name_is_never_guessed(fl):
    _, gw, flp = fl
    gw.daw.project_file = None
    gw.daw.find = lambda name: [flp, flp.parent / "x" / "sarki.flp"]
    assert gw.daw.snapshot().path is None
    gw.daw.find = lambda name: [flp]
    assert gw.daw.snapshot().path == str(flp)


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
    gw.daw.find = lambda name: [other]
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


def test_old_revision_is_prepared_as_a_new_file(fl):
    b, gw, flp = fl
    execute(gw, {"type": "set_tempo", "bpm": 150})
    first = gw.store.revision_no(gw.last_project, 1)
    b.dirty = False
    flp.write_bytes(b"FLhd-v2")
    with pytest.raises(Unavailable, match="geri yükleme 1"):
        gw.restore(first["id"])
    assert (flp.parent / "sarki (geri yükleme 1).flp").read_bytes() == b"FLhd-v1"
    assert flp.read_bytes() == b"FLhd-v2" and b.tempo == 150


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

    def switch(target):
        gw.daw.window_name = lambda: "baska.flp"
        return real(target)
    gw.daw.checkpoint = switch
    with pytest.raises(Unavailable, match="başka bir proje"):
        planned(gw, TEMPO)()
    assert b.tempo == 140 and not gw.store.revision_no(gw.last_project, 1)["restorable"]


def test_notes_edited_while_waiting_for_approval_are_kept(fl):
    b, gw, _ = fl
    go = planned(gw, NOTES)
    b.notes[(1, 0)][0]["midi"] = 58
    with pytest.raises(StaleRevision, match="notalar"):
        go()
    assert b.notes[(1, 0)][0]["midi"] == 58


def test_existing_checkpoint_does_not_allow_writing_to_unsaved_project(fl):
    b, gw, _ = fl
    real = b.call
    b.call = lambda action, **p: {"ok": False, "error": "x"} if action == "transport.setTempo" else real(action, **p)
    assert planned(gw, TEMPO)().status == "restored"
    b.call, b.dirty = real, True
    with pytest.raises(Unavailable, match="Ctrl"):
        planned(gw, {"type": "set_mixer_volume", "track": 2, "volume_db": -1})()
    assert b.mx[2]["volume_db"] == 0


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
    assert gw.plan(run["id"], project, p, Scope(), Mode.COLLABORATIVE).needs_approval
