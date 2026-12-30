"""Bellekte çalışan sahte DAW. FL Studio'nun yerine geçmez; akış ve hata testleri içindir."""
from __future__ import annotations

import shutil
import threading
import wave
from pathlib import Path

import numpy as np

from ..core.contracts import (CAPABILITY_NAMES, Capability, ChannelState, MixerTrackState, Note, Operation,
                              PatternState, Snapshot, Support)
from . import ops
from .base import DawDisconnected, DawError

RATE = 44_100


def demo_project() -> Snapshot:
    names = ["Kick", "Snare", "Hat", "Bass", "Lead"]
    return Snapshot(
        title="Deneme projesi", tempo_bpm=140,
        channels=[ChannelState(index=i, name=n, volume=0.78, mixer_track=i + 1) for i, n in enumerate(names)],
        mixer=[MixerTrackState(index=0, name="Master", volume_db=0, routes_to=[])]
        + [MixerTrackState(index=i + 1, name=n, volume_db=0) for i, n in enumerate(names)],
        patterns=[PatternState(index=1, name="Davul", notes={
            "0": [Note(pitch=36, start_beat=b, length_beat=0.5) for b in range(4)],
            "1": [Note(pitch=38, start_beat=b, length_beat=0.5) for b in (1, 3)]})])


class FakeDaw:
    name = "fake"

    def __init__(self, state: Snapshot | None = None):
        self.state = state or demo_project()
        self.online = True
        self.unsupported = {"playlist.write", "plugin.read", "plugin.write", "sample.load"}
        self.folder: Path | None = None  # hazırlanan kopyaların yeri
        self.before_apply = None  # test kancası: (op) -> None; hata fırlatabilir
        self.writes = 0
        self._lock = threading.Lock()

    def connected(self) -> bool:
        return self.online

    def _need(self) -> None:
        if not self.online:
            raise DawDisconnected("Sahte DAW çevrimdışı.")

    def capabilities(self) -> dict[str, Capability]:
        return {n: Capability(support=Support.UNSUPPORTED if n in self.unsupported else Support.SUPPORTED,
                              evidence="Sahte DAW; gerçek FL Studio kanıtı değildir") for n in CAPABILITY_NAMES}

    def snapshot(self) -> Snapshot:
        self._need()
        with self._lock:
            return self.state.model_copy(deep=True)

    def apply(self, op: Operation, notes: str | None = None) -> None:
        self._need()
        if self.before_apply:
            self.before_apply(op)
        with self._lock:
            self.state, _ = ops.simulate(self.state, op)
            self.writes += 1

    def checkpoint(self, target: Path, expected: Snapshot) -> Path:
        self._need()
        if ops.mismatches(expected, self.state, exact=True):
            raise DawError("Proje değişti.")
        f = target / "proje.fake.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(self.state.model_dump_json(), encoding="utf-8")
        shutil.move(tmp, f)
        return f

    def save(self) -> None:
        self._need()
        self.state.dirty = False

    def note_digest(self, pattern: int, channel: int) -> None:
        return None

    def restore(self, checkpoint: Path, expected: Snapshot | None = None) -> None:
        self._need()
        with self._lock:
            if expected and ops.mismatches(expected, self.state, exact=True):
                raise DawError("Proje bu sırada elle değiştirildi; geri alma yapılmadı.")
            self.state = Snapshot.model_validate_json(checkpoint.read_text(encoding="utf-8"))

    def capture(self, target: Path, seconds: float, start_bar: int | None, pattern: int | None = None) -> float:
        self.render(target, 60)
        return float(start_bar or 1)

    def layout(self) -> None:
        return None

    def prepare(self, operations: list[Operation], expected: Snapshot, dry_run: bool = False) -> Path:
        self._need()
        state = expected
        for op in operations:
            state, _ = ops.simulate(state, op)
        out = (self.folder or Path()) / "hazir.fake.json"
        if not dry_run:
            out.write_text(state.model_dump_json(), encoding="utf-8")
        return out

    def render(self, target: Path, timeout: float) -> Path:
        """Pattern'leri art arda, basit sinüslerle çalar."""
        self._need()
        s, beat = self.state, 60 / self.state.tempo_bpm
        levels = {m.index: 0 if m.muted else 10 ** (m.volume_db / 20) for m in s.mixer}
        bars = [max([4.0] + [n.start_beat + n.length_beat for ns in (p.notes or {}).values() for n in ns])
                for p in s.patterns]
        total = int((sum(bars) * beat + 0.5) * RATE)
        if total > RATE * 900:
            raise DawError("Proje deneme render'ı için çok uzun.")
        mix, offset = np.zeros((total, 2)), 0.0
        for p, length in zip(s.patterns, bars):
            for ch, notes in (p.notes or {}).items():
                c = next(x for x in s.channels if x.index == int(ch))
                gain = 0 if c.muted else c.volume * levels.get(c.mixer_track, 1) * levels.get(0, 1)
                for n in notes:
                    start = int((offset + n.start_beat) * beat * RATE)
                    t = np.arange(min(int(n.length_beat * beat * RATE), total - start)) / RATE
                    tone = np.sin(2 * np.pi * 440 * 2 ** ((n.pitch - 69) / 12) * t) * np.exp(-3 * t)
                    tone *= np.minimum(1, np.arange(len(t), 0, -1) / 200) * n.velocity * gain * 0.35
                    mix[start:start + len(t), 0] += tone * min(1, 1 - c.pan)
                    mix[start:start + len(t), 1] += tone * min(1, 1 + c.pan)
            offset += length
        with wave.open(str(target), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
        return target
