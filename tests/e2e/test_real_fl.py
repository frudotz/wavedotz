"""Gerçek FL Studio testi. Yalnız adı 'auralith-test' ile başlayan, kaydedilmiş bir deneme projesinde yazar.

AURALITH_TEST_FLP: proje dosyası. AURALITH_TEST_SAVE=1: deneme projesini test kaydeder.
Çalıştırma: AURALITH_REAL_FL=1 uv run pytest tests/e2e -m real_fl -s
"""
import os
import time
from pathlib import Path

import pytest

from auralith.core.contracts import Budget, Mode, Proposal, RunRequest, Scope
from auralith.daw import ops
from auralith.daw.gateway import Gateway
from auralith.locking import fl_writer
from auralith.storage.db import Database
from auralith.storage.store import Store

pytestmark = [pytest.mark.real_fl,
              pytest.mark.skipif(os.environ.get("AURALITH_REAL_FL") != "1", reason="gerçek FL Studio istenmedi")]


def save(daw):
    """Yalnız AURALITH_TEST_SAVE=1 ile deneme projesini kaydeder. Üründe böyle bir yol yoktur."""
    snap = daw.snapshot()
    if not snap.dirty:
        return
    if os.environ.get("AURALITH_TEST_SAVE") != "1" or not Path(snap.path or "").name.startswith("auralith-test"):
        pytest.fail("Deneme projesini Ctrl+S ile kaydet")
    daw._call("project.save")
    end = time.monotonic() + 10
    while daw.snapshot().dirty:
        if time.monotonic() > end:
            pytest.fail("Deneme projesi kaydedilemedi")
        time.sleep(0.3)


@pytest.fixture
def gw(tmp_path):
    from auralith.daw.flmcp import FlMcpDaw
    held = fl_writer()
    if held is None:
        pytest.fail("Önce çalışan Auralith'i kapat")
    flp = os.environ.get("AURALITH_TEST_FLP")  # FL yeni kaydedilen projeyi listesine kapanınca yazar
    daw = store = None
    try:
        daw = FlMcpDaw(Path(flp) if flp else None)
        daw.held = held
        if not daw.connected():
            pytest.fail("FL Studio köprüsüne bağlanılamadı")
        snap = daw.snapshot()
        if not snap.path or not snap.title.casefold().startswith("auralith-test"):
            pytest.fail(f"Açık proje deneme projesi değil: {snap.title!r}")
        save(daw)
        store = Store(Database(tmp_path / "a.db"), tmp_path)
        gateway = Gateway(store, daw)
        gateway.test_path = snap.path
        yield gateway
    finally:
        if store:
            store.db.close()
        daw.close() if daw else held.close()


def execute(gw, operations):
    project, _ = gw.sync()
    assert gw.store.snapshot(project["active_revision_id"]).path == gw.test_path, "başka bir proje açıldı"
    run = gw.store.add_run(project["id"], project["active_revision"], RunRequest(prompt="x"), Budget())
    plan = gw.plan(run["id"], project, Proposal.model_validate({"summary": "deneme", "operations": operations}),
                   Scope(), Mode.COLLABORATIVE)
    return gw.execute(plan, project["id"], Scope(), Mode.COLLABORATIVE, approved=True)


def test_write_readback_and_field_restore(gw):
    """Tek koşu: her işlem FL'yi kirletir ve kontrol noktası kaydedilmiş proje ister."""
    before = gw.daw.snapshot()
    source = open(before.path, "rb").read()
    ch, pat = before.channels[0], before.patterns[0]
    notes = [{"pitch": 48 + i, "start_beat": i * .5, "length_beat": .25, "velocity": .5 + i * .05} for i in range(4)]
    out = execute(gw, [
        {"type": "set_tempo", "bpm": before.tempo_bpm + 7},
        {"type": "set_mixer_volume", "track": 1, "volume_db": -4.5},
        {"type": "set_mixer_pan", "track": 1, "pan": -.25},
        {"type": "set_channel_volume", "channel": ch.index, "volume": .5},
        {"type": "route_channel", "channel": ch.index, "mixer_track": 3},
        {"type": "write_notes", "pattern": pat.index, "channel": ch.index, "notes": notes}])
    base = gw.store.revision_no(gw.last_project, 1)
    # Sonuç belirsizse temizlik yapılmaz: canlı proje kullanıcının düzenlemesini içerebilir.
    assert out.status == "applied", f"{out}. Deneme projesini kaydetmeden kapat."
    gw.daw.restore(gw.store.artifact_path(base["flp_artifact_id"]), gw.store.snapshot(out.revision["id"]))
    assert open(before.path, "rb").read() == source, "kaynak .flp değişti"
    assert not ops.mismatches(before, gw.daw.snapshot())


def test_notes_reach_the_right_channel(gw):
    """Açık piyano rulosu seçilen kanala geçmediği için tek kanallı projede görülmeyen hata."""
    before = gw.daw.snapshot()
    if len(before.channels) < 2:
        pytest.skip("Deneme projesinde en az iki kanal olmalı")
    pat, chans = before.patterns[0].index, [c.index for c in before.channels[:2]]
    out = execute(gw, [{"type": "write_notes", "pattern": pat, "channel": c, "notes": [
        {"pitch": 50 + c, "start_beat": 0, "length_beat": .5, "velocity": .5}]} for c in chans])
    assert out.status == "applied", f"{out}. Deneme projesini kaydetmeden kapat."
    assert [[n["midi"] for n in gw.daw._export(pat, c)] for c in chans] == [[50 + c] for c in chans]
    base = gw.store.revision_no(gw.last_project, 1)
    gw.daw.restore(gw.store.artifact_path(base["flp_artifact_id"]), gw.store.snapshot(out.revision["id"]))


def test_load_effect_is_read_back(gw):
    """Efekt eklenir, geri okunur ve FL'nin geri alma geçmişiyle kaldırılır."""
    from auralith.core.config import Config
    from auralith.library.catalog import Catalog
    library = Catalog(Config)
    gw.daw.find_effect = library.effect_preset
    before = gw.daw.snapshot()
    if any(m.plugins for m in before.mixer):
        pytest.skip("Deneme projesinde zaten efekt var; yenisi açılmadı")
    track = min((m for m in before.mixer if m.index), key=lambda m: len(m.plugins))
    record = library._record(library.effect("Fruity Limiter").preset)
    out = execute(gw, [{"type": "load_effect", "track": track.index, "plugin": "Fruity Limiter", "preset": record}])
    assert out.status == "applied", out
    after = next(m for m in gw.daw.snapshot().mixer if m.index == track.index)
    print("FL'deki ad:", after.plugins)
    assert len(after.plugins) == len(track.plugins) + 1
    gw.undo(gw.last_project, gw.store.project(gw.last_project)["active_revision"] - 1)
    assert not ops.mismatches(before, gw.daw.snapshot())
