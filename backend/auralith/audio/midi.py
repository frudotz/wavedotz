"""Sabit tempo, 960 PPQ. MIDI hızları 1–127 arasında nicemlenir."""
from collections import defaultdict, deque
from pathlib import Path

import mido

from auralith.core.contracts import Note


def validate_notes(notes: list[Note]) -> list[dict]:
    issues = []
    ends: dict[int, float] = {}
    seen = set()
    for i, note in sorted(enumerate(notes), key=lambda pair: pair[1].start_beat):
        p, start = note.pitch, note.start_beat
        if p < 21 or p > 108:
            issues.append(dict(index=i, code="range", message="Perde piyano aralığı dışında."))
        if (p, start) in seen:
            issues.append(dict(index=i, code="duplicate", message="Aynı anda yinelenen nota."))
        elif ends.get(p, 0) > start + 1e-9:
            issues.append(dict(index=i, code="overlap", message="Aynı perdede çakışma var."))
        seen.add((p, start))
        ends[p] = max(ends.get(p, 0), start+note.length_beat)
    return issues


def export_midi(path: str | Path, tempo_bpm: float, tracks: dict[str, list[Note]]) -> None:
    ppq = 960
    midi = mido.MidiFile(ticks_per_beat=ppq, charset="utf-8")
    midi.add_track().append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(tempo_bpm)))
    for name, notes in tracks.items():
        track = midi.add_track()
        track.name = name
        events = []
        ends: dict[int, list[int]] = defaultdict(lambda: [0]*16)
        for note in sorted(notes, key=lambda n: n.start_beat):
            t = round(note.start_beat*ppq)
            end = max(t+1, round((note.start_beat+note.length_beat)*ppq))
            p = note.pitch
            channel = next((i for i, e in enumerate(ends[p]) if e <= t), None)
            if channel is None:
                raise ValueError("Aynı perdede 16 kanaldan fazla çakışma.")
            ends[p][channel] = end
            events.extend([(t, max(1, round(note.velocity*127)), p, channel),
                           (end, 0, p, channel)])
        previous = 0
        for tick, velocity, pitch, channel in sorted(events, key=lambda e: (e[0], bool(e[1]))):
            track.append(mido.Message("note_on" if velocity else "note_off", note=pitch,
                                      channel=channel, velocity=velocity, time=tick-previous))
            previous = tick
    with open(path, "xb") as f:
        midi.save(file=f)


def import_midi(path: str | Path) -> tuple[float, dict[str, list[Note]]]:
    try:
        midi = mido.MidiFile(path, charset="utf-8")
    except UnicodeDecodeError:
        midi = mido.MidiFile(path)
    ppq = midi.ticks_per_beat
    tempo = next((m.tempo for m in midi if m.type == "set_tempo"), 500000)
    tracks = {}
    for i, track in enumerate(midi.tracks):
        tick = 0
        pending: dict[tuple[int, int], deque] = defaultdict(deque)
        notes = []
        for msg in track:
            tick += msg.time
            if msg.type not in ("note_on", "note_off"):
                continue
            queue = pending[msg.channel, msg.note]
            if msg.type == "note_on" and msg.velocity:
                queue.append((tick, msg.velocity))
            elif queue:
                start, v = queue.popleft()
                if tick > start:
                    notes.append(Note(pitch=msg.note, start_beat=start/ppq,
                                      length_beat=(tick-start)/ppq, velocity=v/127))
        if notes or any(m.type == "track_name" for m in track):
            name = track.name or f"Kanal {i+1}"
            while name in tracks:
                name += " (2)"
            tracks[name] = sorted(notes, key=lambda n: n.start_beat)
    return mido.tempo2bpm(tempo), tracks
