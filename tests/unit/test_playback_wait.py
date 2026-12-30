"""Kullanıcı şarkıyı çalarken kanal eklenmez; durunca plan kendiliğinden uygulanır."""
import pytest

from auralith.core.contracts import Plan, Proposal, Risk
from auralith.daw.base import DawBusy
from auralith.orchestrator import engine

ADD = {"type": "add_sample_channel", "channel": 9, "sample": "x", "name": "Kick", "mixer_track": 1}


def plan(*ops):
    return Plan(id="p", run_id="r", base_revision=1, risk=Risk.R2, proposal=Proposal(summary="s", operations=list(ops)))


@pytest.fixture
def waiting(studio, monkeypatch):
    st = studio({"summary": "s", "operations": []})
    run = st.run("merhaba")
    st.s.engine.cancels[run["id"]] = engine.threading.Event()
    st.states = []
    st.s.daw.playing, st.s.daw.stop = lambda: False, lambda: None
    st.s.daw.busy = lambda: "Çalıyor." if (st.states.pop(0) if len(st.states) > 1 else st.states[0]) else ""
    return st, run


def test_plan_waits_until_the_song_really_stops(waiting):
    st, run = waiting
    st.states[:] = [True, True, False, True, False]
    assert st.s.engine._until_stopped(run, plan(ADD))
    assert st.states == [False] and "playback.waiting" in st.types(run)


def test_other_changes_do_not_wait(waiting):
    st, run = waiting
    st.states[:] = [True]
    assert st.s.engine._until_stopped(run, plan({"type": "set_tempo", "bpm": 150}))
    assert "playback.waiting" not in st.types(run)


def test_waiting_ends_on_cancel_and_on_timeout(waiting, monkeypatch):
    st, run = waiting
    st.states[:] = [True]
    monkeypatch.setattr(engine, "PLAYBACK_WAIT", 0.05)
    assert not st.s.engine._until_stopped(run, plan(ADD))
    st.s.engine.cancels[run["id"]].set()
    assert not st.s.engine._until_stopped(run, plan(ADD))


def test_menu_opened_after_the_wait_does_not_lose_the_plan(studio):
    st, tries = studio({"summary": "Hız", "operations": [{"type": "set_tempo", "bpm": 150}]}), []

    def stage(operations):
        tries.append(1)
        if len(tries) < 3:
            raise DawBusy("menü")
    st.s.daw.stage = stage
    assert st.decide(st.run("hızlandır"))["status"] == "done"
    assert len(tries) == 3 and st.s.daw.state.tempo_bpm == 150
