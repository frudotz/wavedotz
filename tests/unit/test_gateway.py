import threading

import pytest

from auralith.core.contracts import Mode, Note, Plan, Proposal, Risk, RunRequest, Budget, Scope
from auralith.core.errors import Conflict, Forbidden, Invalid, StaleRevision, Unavailable
from auralith.daw.base import DawDisconnected, DawError
from auralith.daw.fake import FakeDaw
from auralith.daw.gateway import Gateway
from auralith.storage.db import Database
from auralith.storage.store import Store


@pytest.fixture
def gw(tmp_path):
    store = Store(Database(tmp_path / "a.db"), tmp_path)
    yield Gateway(store, FakeDaw())
    store.db.close()


def make(gw, *operations, scope=None, mode=Mode.COLLABORATIVE) -> tuple[Plan, dict]:
    project, _ = gw.sync()
    run = gw.store.add_run(project["id"], project["active_revision"], RunRequest(prompt="x"), Budget())
    p = Proposal.model_validate({"summary": "deneme", "operations": list(operations)})
    return gw.plan(run["id"], project, p, scope or Scope(), mode), project


def go(gw, plan, project, approved=True, scope=None, mode=Mode.COLLABORATIVE, **k):
    return gw.execute(plan, project["id"], scope or Scope(), mode, approved=approved, **k)


TEMPO = {"type": "set_tempo", "bpm": 150}
VOL = {"type": "set_mixer_volume", "track": 1, "volume_db": -2}


def test_apply_verifies_and_creates_restorable_revision(gw):
    plan, project = make(gw, TEMPO, VOL)
    out = go(gw, plan, project)
    assert (out.status, out.applied, out.revision["number"]) == ("applied", 2, 2)
    assert out.revision["restorable"] and gw.store.revision_no(project["id"], 1)["restorable"]
    assert plan.diff[0] == {"op": "set_tempo", "target": "Tempo", "before": 140.0, "after": 150.0}


def test_low_risk_is_automatic_and_high_risk_needs_approval(gw):
    low, project = make(gw, VOL)
    assert low.risk == Risk.R1 and not low.needs_approval
    high, _ = make(gw, TEMPO, mode=Mode.COPILOT)
    assert high.needs_approval
    with pytest.raises(Forbidden):
        go(gw, high, project, approved=False, mode=Mode.COPILOT)
    assert gw.daw.writes == 0


def test_change_that_can_be_undone_is_not_asked(gw):
    plan, project = make(gw, TEMPO)
    assert plan.risk == Risk.R2 and not plan.needs_approval
    gw.daw.unsupported |= {"restore"}
    assert make(gw, TEMPO)[0].needs_approval
    with pytest.raises(Forbidden):
        go(gw, plan, project, approved=False)
    gw.daw.unsupported -= {"restore"}
    assert go(gw, plan, project, approved=False).status == "applied"


def test_stale_plan_is_rejected_after_manual_change(gw):
    plan, project = make(gw, TEMPO)
    gw.daw.state.channels[0].volume = 0.2
    with pytest.raises(StaleRevision):
        go(gw, plan, project)
    assert gw.daw.writes == 0 and gw.daw.state.channels[0].volume == 0.2


def test_same_plan_cannot_run_twice(gw):
    plan, project = make(gw, {"type": "set_tempo", "bpm": 140})  # durum değişmez, revizyon ilerler
    go(gw, plan, project)
    with pytest.raises((Conflict, StaleRevision)):
        go(gw, plan, project)
    assert gw.daw.writes == 1


def test_parallel_runs_write_once(gw):
    a, project = make(gw, TEMPO)
    b, _ = make(gw, {"type": "set_tempo", "bpm": 90})
    results, gate = [], threading.Barrier(2)

    def work(plan):
        gate.wait()
        try:
            results.append(go(gw, plan, project).status)
        except StaleRevision:
            results.append("stale")
    threads = [threading.Thread(target=work, args=(p,)) for p in (a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["applied", "stale"] and gw.daw.writes == 1


def test_failure_rolls_back_everything(gw):
    plan, project = make(gw, TEMPO, VOL)

    def fail(op):
        if op.type == "set_mixer_volume":
            raise DawError("bozuk")
    gw.daw.before_apply = fail
    out = go(gw, plan, project)
    assert out.status == "restored" and gw.daw.state.tempo_bpm == 140
    assert gw.store.project(project["id"])["active_revision"] == 1


def test_silent_wrong_write_is_caught_by_readback(gw):
    plan, project = make(gw, TEMPO)
    real = gw.daw.apply

    def lie(op):
        real(op.model_copy(update={"bpm": 149}))
    gw.daw.apply = lie
    assert go(gw, plan, project).status == "restored"
    assert gw.daw.state.tempo_bpm == 140


def test_manual_change_during_apply_is_not_erased(gw):
    plan, project = make(gw, TEMPO, VOL)

    def touch(op):
        if op.type == "set_mixer_volume":
            gw.daw.state.channels[4].name = "Benim lead"
    gw.daw.before_apply = touch
    out = go(gw, plan, project)
    assert out.status == "needs_human" and gw.daw.state.channels[4].name == "Benim lead"


def test_disconnect_stops_without_restore(gw):
    plan, project = make(gw, TEMPO, VOL)

    def drop(op):
        if op.type == "set_mixer_volume":
            gw.daw.online = False
            raise DawDisconnected("koptu")
    gw.daw.before_apply = drop
    out = go(gw, plan, project)
    assert out.status == "needs_human" and gw.daw.writes == 1
    assert gw.store.operation(f"{plan.id}:1")["status"] == "unknown"
    with pytest.raises(Unavailable):
        gw.sync()


def test_stop_keeps_applied_operations_and_reports_them(gw):
    plan, project = make(gw, TEMPO, VOL)
    out = go(gw, plan, project, cancelled=lambda: gw.daw.writes >= 1)
    assert out.status == "cancelled" and out.applied == 1 and "1/2" in out.message
    assert gw.daw.state.tempo_bpm == 150


def test_no_checkpoint_no_write(gw):
    plan, project = make(gw, TEMPO)

    def broken(target, expected):
        raise DawError("disk dolu")
    gw.daw.checkpoint = broken
    with pytest.raises(Unavailable):
        go(gw, plan, project)
    assert gw.daw.writes == 0


@pytest.mark.parametrize("scope,op", [
    (Scope(mixer_tracks=[2]), VOL), (Scope(mixer_tracks=[1]), TEMPO),
    (Scope(mixer_tracks=[1]), {"type": "set_channel_mute", "channel": 0, "muted": True}),
    (Scope(allow_arrangement=False), {"type": "create_pattern", "pattern": 5, "name": "x"}),
    (Scope(channels=[0]), {"type": "route_channel", "channel": 0, "mixer_track": 3})])
def test_scope_is_enforced(gw, scope, op):
    with pytest.raises(Forbidden):
        make(gw, op, scope=scope)


@pytest.mark.parametrize("op", [
    {"type": "run_python", "code": "1"}, {"type": "set_tempo", "bpm": 9000},
    {"type": "set_tempo", "bpm": 120, "unit": "hz"}, {"type": "set_tempo", "bpm": float("nan")}])
def test_unknown_operation_unit_or_range_is_rejected(op):
    with pytest.raises(ValueError):
        Proposal.model_validate({"summary": "x", "operations": [op]})


def test_unsupported_capability_and_missing_target(gw):
    with pytest.raises(Invalid):
        make(gw, {"type": "set_channel_mute", "channel": 44, "muted": True})
    gw.daw.unsupported.add("tempo.write")
    with pytest.raises(Invalid):
        make(gw, TEMPO)


def test_notes_round_trip_and_replacing_needs_approval(gw):
    notes = [Note(pitch=60 + i, start_beat=i, length_beat=1).model_dump() for i in range(4)]
    plan, project = make(gw, {"type": "create_pattern", "pattern": 2, "name": "Melodi"},
                         {"type": "write_notes", "pattern": 2, "channel": 4, "notes": notes})
    assert not plan.needs_approval
    assert go(gw, plan, project, approved=False).status == "applied"
    again, _ = make(gw, {"type": "write_notes", "pattern": 2, "channel": 4, "notes": []}, mode=Mode.COPILOT)
    assert again.needs_approval


def test_restore_preserves_unsaved_manual_work_as_revision(gw):
    plan, project = make(gw, TEMPO)
    go(gw, plan, project)
    first = gw.store.revision_no(project["id"], 1)
    gw.daw.state.channels[0].name = "Elle"
    after = gw.restore(first["id"])
    assert gw.daw.state.tempo_bpm == 140 and gw.daw.state.channels[0].name == "Kick"
    manual = gw.store.revision_no(project["id"], 3)
    assert manual["restorable"] and after["active_revision"] == 4
    gw.restore(manual["id"])
    assert gw.daw.state.channels[0].name == "Elle" and gw.daw.state.tempo_bpm == 150


def test_read_only_and_autonomous_gates(gw):
    plan, project = make(gw, VOL)
    with pytest.raises(Forbidden):
        go(gw, plan, project, mode=Mode.READ_ONLY)
    gw.daw.unsupported.add("render")
    assert not gw.autonomous_allowed()
    with pytest.raises(Forbidden):
        go(gw, plan, project, mode=Mode.AUTONOMOUS)


def test_tampered_checkpoint_is_not_restored(gw):
    plan, project = make(gw, TEMPO)
    go(gw, plan, project)
    first = gw.store.revision_no(project["id"], 1)
    gw.store.artifact_path(first["flp_artifact_id"]).write_text("{}")
    with pytest.raises(Exception):
        gw.restore(first["id"])
    assert gw.daw.state.tempo_bpm == 150


def test_recover_marks_interrupted_runs(gw):
    _, project = make(gw, VOL)
    gw.store.recover()
    assert gw.store.active_run() is None
    assert gw.store.runs(project["id"])[0]["status"] == "failed"
