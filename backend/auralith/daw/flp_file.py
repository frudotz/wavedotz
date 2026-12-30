"""FL API'sinin yapamadıkları için: kayıtlı .flp'den okuma ve değiştirilmiş yeni kopya hazırlama.

Kaynak dosyaya yazılmaz. Yazma işini flmcp-studio'nun dosya derleyicisi yapar; sonuç burada geri okunur.
"""
from __future__ import annotations

import math
import tempfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.contracts import Operation
from .base import DawError

NOTES_SHOWN = 1500  # istemde; büyük projede yalnız ilkleri


def _inspect(path: Path) -> dict[str, Any]:
    from fl_studio_mcp.flp_parser import inspect_flp
    try:
        info = inspect_flp(path)
    except (OSError, ValueError) as e:
        raise DawError(f"Proje dosyası okunamadı: {e}") from e
    if not info.get("ok") or info["malformed_note_blocks"] or info["malformed_playlist_blocks"]:
        raise DawError("Proje dosyasının bir bölümü okunamıyor; güvenli bir kopya hazırlanamaz.")
    return info


def look(path: Path) -> tuple[list[str], float]:
    """Dosyayı canlı projeyle karşılaştırmak için: kanal adları ve tempo."""
    info = _inspect(path)
    return [c.get("name") or "" for c in info["channels"]], float(info["tempo"] or 0)


def _bar(info: dict) -> int:
    sig = info.get("time_signature") or {}
    num, den = (sig.get("numerator") or 4, sig.get("denominator") or 4) if isinstance(sig, dict) else sig[:2]
    return round(info["ppq"] * 4 * num / den)


def _bars(notes: list[dict], bar: int) -> int:
    """Notaların başladığı son ölçüye göre 1, 2, 4, 8… ölçülük uzunluk; sınırı aşan kuyruk uzatmaz."""
    last = max((n["position_ticks"] for n in notes), default=0) // bar + 1
    return 2 ** math.ceil(math.log2(last))


def _clips(info: dict) -> list[dict]:
    return info["arrangements"][0]["clips"] if info["arrangements"] else []


def layout(path: Path) -> dict[str, Any]:
    """Modele giden özet: pattern uzunlukları, notalar ve Playlist. Dosya yolu içermez."""
    info = _inspect(path)
    bar, ppq, left = _bar(info), info["ppq"], NOTES_SHOWN
    patterns = {}
    for p in info["patterns"]:
        rows: dict[str, list] = defaultdict(list)
        for n in p["notes"][:max(0, left)]:
            rows[str(n["channel"])].append([n["midi"], round(n["position_ticks"] / ppq, 3),
                                            round(n["length_ticks"] / ppq, 3), round(n["velocity"], 2),
                                            *([True] if n["slide"] else [])])
        left -= len(p["notes"])
        patterns[p["index"]] = {"ölçü": _bars(p["notes"], bar), "nota_sayısı": len(p["notes"]), "kanallar": rows}
    tracks: dict[int, list] = defaultdict(list)
    for c in _clips(info):
        what = f"pattern {c['pattern']}" if c["kind"] == "pattern" else f"ses/otomasyon (kanal {c.get('channel')})"
        tracks[c["track"]].append([what, round(c["position_ticks"] / bar + 1, 2), round(c["length_ticks"] / bar, 2)])
    return {"nota_biçimi": "[perde, başlangıç vuruşu, süre, velocity, slide?]", "patternler": patterns,
            "klip_biçimi": "[ne, başlangıç ölçüsü, ölçü sayısı]", "playlist": tracks}


def _note(op_note, channel: int, ppq: int) -> dict[str, Any]:
    return {"channel": channel, "midi": op_note.pitch, "position_ticks": round(op_note.start_beat * ppq),
            "length_ticks": max(1, round(op_note.length_beat * ppq)), "velocity": op_note.velocity,
            "slide": op_note.slide}


def _full_notes(data: bytes) -> dict[int, list[dict]]:
    """Notaların bütün alanları (pan, release, mod…); özet okuyucu bunların bir kısmını göstermez."""
    from fl_studio_mcp.flp_writer import _notes
    out = {}
    for i, raw in _notes._pattern_note_payloads(memoryview(data)[22:]).items():
        out[i] = _notes.decode_full_notes(raw)
        if len(raw) != 24 * len(out[i]):
            raise DawError(f"Pattern {i} notaları okunamadı; güvenli bir kopya hazırlanamaz.")
    return out


def prepare(src: Path, out: Path, operations: list[Operation], channels: int,
            sample: Callable[[str], Path], *, dry_run: bool) -> None:
    """`src`'nin işlemler uygulanmış hâlini `out`'a yazar; `out` varsa dokunmaz."""
    from fl_studio_mcp.flp_builder import build_flp
    from fl_studio_mcp.flp_writer import delete_clips

    data, info = src.read_bytes(), _inspect(src)
    if info["channel_count"] != channels:
        raise DawError("Kayıtlı dosyadaki kanallar açık projeyle aynı değil; Ctrl+S ile kaydedip yeniden dene.")
    ppq, bar = info["ppq"], _bar(info)
    notes, known = _full_notes(data), {p["index"] for p in info["patterns"]}
    for i in known:
        notes.setdefault(i, [])
    names: dict[int, str] = {}
    touched: set[int] = set()
    added: list[dict] = []
    mixer: dict[str, dict] = defaultdict(dict)
    clips, adding = None, False
    for op in operations:
        match op.type:
            case "add_sample_channel":
                added.append({"name": op.name, "kind": "sampler", "sample_path": str(sample(op.sample)),
                              "mixer_track": op.mixer_track, "cut_self": op.cut_self})
            case "create_pattern":
                names[op.pattern] = op.name
                notes.setdefault(op.pattern, [])
                touched.add(op.pattern)
            case "write_notes":
                notes[op.pattern] = sorted(
                    [n for n in notes.get(op.pattern, []) if n["channel"] != op.channel]
                    + [_note(n, op.channel, ppq) for n in op.notes], key=lambda n: n["position_ticks"])
                touched.add(op.pattern)
            case "arrange_patterns":
                clips, adding = op.clips, op.keep
            case "set_mixer_volume":
                mixer[str(op.track)]["volume_db"] = op.volume_db
            case "set_mixer_pan":
                mixer[str(op.track)]["pan"] = op.pan
            case "set_mixer_mute":
                mixer[str(op.track)]["mute"] = op.muted
            case "rename_mixer_track":
                mixer[str(op.track)]["name"] = op.name
            case _:
                raise DawError(f"Bu işlem dosya kopyasında yapılamaz: {op.type}")

    old = _clips(info)
    keep = old if adding else [c for c in old if c["kind"] != "pattern"]
    places = []
    for c in clips or []:
        size = _bars(notes[c.pattern], bar)
        for at in range(0, c.bars, size):  # klip pattern'den uzunsa boş kalmasın, yinelensin
            places.append({"pattern": c.pattern, "track": c.track, "start_bar": c.start_bar + at,
                           "length_bars": min(size, c.bars - at)})
        start, end = (c.start_bar - 1) * bar, (c.start_bar - 1 + c.bars) * bar
        if any(k["track"] == c.track and k["position_ticks"] < end and start < k["position_ticks"] + k["length_ticks"]
               for k in keep):
            raise DawError(f"Playlist'in {c.track}. satırında o ölçülerde klip var; başka satır seç.")

    fresh = [{"index": i, "name": names.get(i, f"Pattern {i}"), "notes": notes[i]} for i in sorted(touched - known)]
    changed = [{"index": i, "notes": notes[i], **({"name": names[i]} if i in names else {})}
               for i in sorted(touched & known)]
    with tempfile.TemporaryDirectory(prefix="auralith-flp-") as folder:
        stage, result = Path(folder) / "kaynak.flp", Path(folder) / "sonuc.flp"
        stage.write_bytes(data)
        try:
            used = sorted({c["pattern"] for c in old if c["kind"] == "pattern"})
            if clips is not None and used and not adding:
                cleared = Path(folder) / "bos.flp"
                delete_clips(stage, cleared, pattern=used, beats_per_bar=bar / ppq, dry_run=False)
                stage = cleared
            done = build_flp(result, source_path=stage, channels=added or None, patterns=fresh or None,
                             replace_patterns=changed or None, placements=places or None,
                             mixer_tracks=dict(mixer) or None, dry_run=False)
        except (OSError, ValueError, TypeError, KeyError) as e:
            raise DawError(f"Yeni proje dosyası hazırlanamadı: {e}") from e
        if not done.get("ok") or not result.is_file():
            raise DawError(f"Yeni proje dosyası hazırlanamadı: {done.get('error') or 'bilinmeyen neden'}")
        _verify(info, _inspect(result), _full_notes(result.read_bytes()), notes, touched, added, clips, places, keep, bar)
        if src.read_bytes() != data:
            raise DawError("Proje bu sırada kaydedildi; yeniden dene.")
        if not dry_run:
            with open(out, "xb") as f:
                f.write(result.read_bytes())


def _verify(before: dict, after: dict, got: dict[int, list], notes: dict[int, list], touched: set[int],
            added: list[dict], clips, places: list[dict], keep: list[dict], bar: int) -> None:
    def where(c: dict) -> tuple:
        return c["pattern"], c["track"], c["position_ticks"], c["length_ticks"]

    def pitch(rows: list[dict]) -> list[tuple]:
        return sorted((n["channel"], n["midi"], n["position_ticks"], n["length_ticks"], n["slide"]) for n in rows)
    n = len(before["channels"])
    ok = after["channels"][:n] == before["channels"] and \
        [(c["name"], c["mixer_track"]) for c in after["channels"][n:]] == [(c["name"], c["mixer_track"]) for c in added]
    ok = ok and all(pitch(got.get(i, [])) == pitch(rows) if i in touched else got.get(i, []) == rows
                    for i, rows in notes.items())
    now = _clips(after)
    if clips is None:
        ok = ok and now == _clips(before)
    else:
        want = sorted([(p["pattern"], p["track"], round((p["start_bar"] - 1) * bar), round(p["length_bars"] * bar))
                       for p in places] + [where(c) for c in keep if c["kind"] == "pattern"])
        ok = ok and sorted(where(c) for c in now if c["kind"] == "pattern") == want \
            and [c for c in now if c["kind"] != "pattern"] == [c for c in keep if c["kind"] != "pattern"]
    if not ok:
        raise DawError("Hazırlanan dosya geri okununca beklenen sonucu vermedi; kullanılmadı.")
