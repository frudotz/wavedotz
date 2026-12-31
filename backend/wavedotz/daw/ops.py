"""İşlemlerin DAW'dan bağımsız anlamı: beklenen sonuç, kapsam, risk ve fark."""
from __future__ import annotations

import re
from typing import Any

from ..core.contracts import (FILE_ONLY, IN_FILE, REQUIRED_CAPABILITY, Capability, ChannelState, Mode, Operation,
                              PatternState, Proposal, Risk, Scope, Snapshot, Support)
from ..core.errors import Forbidden, Invalid

TOLERANCE = {"volume": 0.01, "volume_db": 0.15, "pan": 0.02, "tempo_bpm": 0.01,
             "start_beat": 0.02, "length_beat": 0.02, "velocity": 0.01,
             "release": 0.01, "fcut": 0.01, "fres": 0.01}


FX_SLOTS = 10
MAX_CHANNELS = 16  # bir planda eklenen ses kanalı
MAX_PLUGINS = 3  # bir planda; art arda açılan pluginler FL'yi ve bilgisayarı kilitleyebilir


def file_plan(proposal: Proposal) -> bool:
    """Plan proje dosyasına yazılıp yeniden mi yüklenecek."""
    return any(op.type in FILE_ONLY for op in proposal.operations)


def _find(rows: list, index: int, what: str):
    for r in rows:
        if r.index == index:
            return r
    raise Invalid(f"{what} {index} projede yok.")


def simulate(snap: Snapshot, op: Operation) -> tuple[Snapshot, dict[str, Any]]:
    """İşlem sonrası beklenen durum ve tek satırlık fark."""
    s = snap.model_copy(deep=True)
    field = {"set_channel_volume": "volume", "set_channel_pan": "pan", "set_channel_mute": "muted",
             "rename_channel": "name", "route_channel": "mixer_track", "set_mixer_volume": "volume_db",
             "set_mixer_pan": "pan", "set_mixer_mute": "muted", "rename_mixer_track": "name"}.get(op.type)
    if op.type == "set_tempo":
        target, before, after = "Tempo", s.tempo_bpm, op.bpm
        s.tempo_bpm = op.bpm
    elif op.type == "create_pattern":
        if any(p.index == op.pattern for p in s.patterns):
            raise Invalid(f"Pattern {op.pattern} zaten var.")
        s.patterns.append(PatternState(index=op.pattern, name=op.name))
        s.patterns.sort(key=lambda p: p.index)
        target, before, after = f"Pattern {op.pattern}", None, op.name
    elif op.type == "load_effect":
        row = _find(s.mixer, op.track, "Mixer kanalı")
        if len(row.plugins) >= FX_SLOTS:
            raise Invalid(f"Mixer {op.track} kanalında boş efekt yuvası yok.")
        row.plugins.append(op.plugin)
        target, before, after = f"Mixer {row.index} ({row.name})", None, op.plugin
    elif op.type == "set_plugin_param":
        if op.track is not None:
            row = _find(s.mixer, op.track, "Mixer kanalı")
            if not any(shown_as(op.plugin, p) for p in row.plugins):
                raise Invalid(f"Mixer {op.track} kanalında '{op.plugin}' takılı değil.")
            target = f"Mixer {row.index} ({row.name}) / {op.plugin}"
        else:
            row = _find(s.channels, op.channel, "Kanal")
            target = f"Kanal {row.index} ({row.name}) / {op.plugin}"
        target, before, after = f"{target} / {op.param}", None, op.value
    elif op.type in ("add_sample_channel", "load_instrument"):
        if op.channel != len(s.channels):
            raise Invalid(f"Yeni kanalın numarası {len(s.channels)} olmalı.")
        row = _find(s.mixer, op.mixer_track, "Mixer kanalı")
        s.channels.append(ChannelState(index=op.channel, name=op.name, volume=0.78125, mixer_track=op.mixer_track))
        target, before, after = f"Kanal {op.channel} → Mixer {row.index}", None, f"{op.name}: {op.plugin if op.type == 'load_instrument' else op.file or op.sample}"
    elif op.type == "arrange_patterns":
        busy: dict[int, int] = {}
        for c in sorted(op.clips, key=lambda c: (c.track, c.start_bar)):
            _find(s.patterns, c.pattern, "Pattern")
            if c.start_bar < busy.get(c.track, 0):
                raise Invalid(f"Playlist'in {c.track}. satırında {c.start_bar}. ölçüde klipler üst üste biniyor.")
            busy[c.track] = c.start_bar + c.bars
        target, before = "Playlist", None
        after = (f"{len(op.clips)} klip{' eklenir' if op.keep else ''}, {max(busy.values()) - 1} ölçü (proje yedeklenip kaydedilir ve "
                 "FL Studio'da yeniden yüklenir)")
    elif op.type == "write_notes":
        ch, pat = _find(s.channels, op.channel, "Kanal"), _find(s.patterns, op.pattern, "Pattern")
        old = pat.notes.get(str(op.channel), []) if pat.notes is not None else None
        target = f"{pat.name} / {ch.name}"
        before = f"{len(old)} nota" if old is not None else "okunamadı"
        after = f"{len(op.notes)} nota"
        if pat.notes is None:
            pat.notes = {}
        if op.notes:
            pat.notes[str(op.channel)] = sorted(op.notes, key=lambda n: (n.start_beat, n.pitch))
        else:
            pat.notes.pop(str(op.channel), None)
    else:
        if hasattr(op, "track"):
            row, target = _find(s.mixer, op.track, "Mixer kanalı"), "Mixer"
        else:
            row, target = _find(s.channels, op.channel, "Kanal"), "Kanal"
        if op.type == "route_channel":
            _find(s.mixer, op.mixer_track, "Mixer kanalı")
        value = getattr(op, field)
        target, before, after = f"{target} {row.index} ({row.name})", getattr(row, field), value
        setattr(row, field, value)
    return s, {"op": op.type, "target": target, "before": before, "after": after}


def shown_as(asked: str, shown: str) -> bool:
    """FL'deki ad, istenen adın bütün sözcüklerini içeriyor mu ("Pro-Q 3" -> "Pro-Q 3 (FabFilter)")."""
    want, got = (set(re.findall(r"[^\W_]+", s.casefold())) for s in (asked, shown))
    return bool(want) and want <= got


def same_plugin(asked: str, shown: str, vendor: str = "") -> bool:
    """FL adı üreticiyle ya da onsuz gösterebilir ("Pro-Q 3" = "FabFilter Pro-Q 3"); gerisi birebir aynı olmalı."""
    def words(s: str) -> list[str]:
        return re.findall(r"[^\W_]+", s.casefold())
    maker = words(vendor)

    def product(name: str) -> list[str]:
        w = [x for x in words(name) if x != "x64"]
        if maker and len(w) > len(maker):  # yalnız tam üretici adı, başta ya da sonda
            if w[:len(maker)] == maker:
                return w[len(maker):]
            if w[-len(maker):] == maker:
                return w[:-len(maker)]
        return w
    return bool(product(asked)) and product(asked) == product(shown)


def settle(state: Snapshot, op: Operation, expected: Snapshot, actual: Snapshot, loaded: str | None) -> Snapshot:
    """FL, efekti kendi adıyla ve ilk boş yuvada gösterir. Eskiler sırasıyla duruyor ve araya yalnız
    FL'nin yüklediğini bildirdiği efekt girdiyse okunan geçerlidir."""
    if op.type == "load_effect":
        row = lambda s: next((m for m in s.mixer if m.index == op.track), None)
        old, want, got = row(state), row(expected), row(actual)
        new = got.plugins if got else []
        name = loaded or op.plugin
        want.plugins = [*old.plugins, name]
        if any(n == name and new[:i] + new[i + 1:] == old.plugins for i, n in enumerate(new)):
            want.plugins = list(new)
    return expected


def project_name(s: Snapshot) -> str:
    """FL'nin pencere başlığındaki ad; dosyası bulunsa da bulunmasa da aynıdır."""
    return re.split(r"[\\/]", s.path)[-1].casefold() if s.path else s.title.casefold()


def other_project(a: Snapshot, b: Snapshot) -> bool:
    """İki okuma ayrı projelere mi ait. Dosya yolu yalnız ikisinde de biliniyorsa, yoksa pencere adı karşılaştırılır."""
    return a.path != b.path if a.path and b.path else project_name(a) != project_name(b)


def mismatches(expected: Any, actual: Any, path: str = "", exact: bool = False) -> list[str]:
    """Toleranslı karşılaştırma; `exact` yalnız okuma yuvarlamasını hoş görür. DAW'ın okuyamadığı notalar (None) karşılaştırılmaz."""
    if isinstance(expected, Snapshot):
        skip = {"dirty", "path", "title"}
        return mismatches(expected.model_dump(exclude=skip), actual.model_dump(exclude=skip), exact=exact)
    key = path.rsplit(".", 1)[-1]
    if key == "notes" and (expected is None or actual is None):
        return []
    if isinstance(expected, dict) and isinstance(actual, dict):
        return [m for k in sorted(expected.keys() | actual.keys())
                for m in mismatches(expected.get(k), actual.get(k), f"{path}.{k}".strip("."), exact)]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: {len(expected)} yerine {len(actual)} öğe"]
        return [m for i, (a, b) in enumerate(zip(expected, actual)) for m in mismatches(a, b, f"{path}[{i}]", exact)]
    if isinstance(expected, float) and isinstance(actual, int | float):
        # -60 dB altı FL'de sessizdir
        near = 6e-4 if exact else TOLERANCE.get(key, 1e-6)
        same = abs(expected - actual) <= near or (
            not exact and key == "volume_db" and max(expected, actual) <= -60)
    else:
        same = expected == actual
    return [] if same else [f"{path}: beklenen {expected}, okunan {actual}"]


def foreign_changes(before: Snapshot, expected: Snapshot, actual: Snapshot) -> list[str]:
    """İşlemin hedefi dışında kalan farklar: bunları biz yapmadık, kullanıcı yaptı."""
    def places(rows: list[str]) -> set[str]:
        return {r.split(": ", 1)[0].split(".notes")[0] for r in rows}
    own = places(mismatches(before, expected, exact=True))
    return [r for r in mismatches(expected, actual, exact=True) if not places([r]) & own]


def check_scope(op: Operation, scope: Scope) -> None:
    limited = any(x is not None for x in (scope.channels, scope.mixer_tracks, scope.patterns))
    if op.type == "set_tempo" and limited:
        raise Forbidden("Tempo bütün projeyi etkiler; seçili alanın dışında.")
    whole = op.type in ("add_sample_channel", "load_instrument", *FILE_ONLY)
    if whole and limited:
        raise Forbidden("Kanal ekleme ve diziliş bütün projeyi etkiler; seçili alanın dışında.")
    if (whole or op.type in ("create_pattern", "write_notes")) and not scope.allow_arrangement:
        raise Forbidden("Bu çalışmada aranje ve nota değişikliği kapalı.")
    # Yalnız mixer seçildiyse kanal ve pattern de kapsam dışıdır.
    for attr, allowed, what in (("channel", scope.channels, "Kanal"), ("track", scope.mixer_tracks, "Mixer kanalı"),
                                ("pattern", scope.patterns, "Pattern"),
                                ("mixer_track", scope.mixer_tracks, "Mixer kanalı")):
        v = getattr(op, attr, None)
        if v is not None and limited and v not in (allowed or []):
            raise Forbidden(f"{what} {v} seçili alanın dışında.")


def classify(snap: Snapshot, op: Operation) -> Risk:
    if op.type in ("set_tempo", "route_channel", "add_sample_channel", "load_effect", "load_instrument", *FILE_ONLY):
        return Risk.R2
    if getattr(op, "track", None) == 0:
        return Risk.R2
    if op.type == "set_channel_volume":
        return Risk.R1 if abs(_find(snap.channels, op.channel, "Kanal").volume - op.volume) <= 0.15 else Risk.R2
    if op.type == "set_mixer_volume":
        return Risk.R1 if abs(_find(snap.mixer, op.track, "Mixer kanalı").volume_db - op.volume_db) <= 3 else Risk.R2
    if op.type == "write_notes":
        notes = _find(snap.patterns, op.pattern, "Pattern").notes
        return Risk.R1 if notes is not None and not notes.get(str(op.channel)) else Risk.R2
    return Risk.R1


def review(snap: Snapshot, proposal: Proposal, scope: Scope, caps: dict[str, Capability]
           ) -> tuple[Risk, list[dict], Snapshot]:
    """Bütün öneriyi sırayla doğrular. Tek işlem bile geçersizse öneri reddedilir."""
    if sum(op.type in ("load_effect", "load_instrument") for op in proposal.operations) > MAX_PLUGINS:
        raise Invalid(f"Tek seferde en çok {MAX_PLUGINS} plugin eklenebilir; en gerekli olanları seç.")
    if sum(op.type == "add_sample_channel" for op in proposal.operations) > MAX_CHANNELS:
        raise Invalid(f"Tek seferde en çok {MAX_CHANNELS} ses kanalı eklenebilir; en gerekli olanları seç.")
    other = {op.type for op in proposal.operations} - IN_FILE
    if file_plan(proposal) and other:
        raise Invalid(f"Diziliş proje dosyasında yapılır; aynı planda {', '.join(sorted(other))} olamaz.")
    risk, diff, state = Risk.R0, [], snap
    for n, op in enumerate(proposal.operations, 1):
        cap = REQUIRED_CAPABILITY[op.type]
        if caps.get(cap, Capability()).support not in (Support.SUPPORTED, Support.PARTIAL):
            raise Invalid(f"İşlem {n}: bu FL bağlantısı '{cap}' desteklemiyor.")
        check_scope(op, scope)
        risk = max(risk, classify(state, op))
        try:  # küçük adımlara bölünmüş büyük değişiklik de büyük sayılır
            risk = max(risk, classify(snap, op))
        except Invalid:
            pass  # hedef bu planda oluşturuluyor
        state, d = simulate(state, op)
        diff.append(d)
    if len(proposal.operations) > 5:
        risk = max(risk, Risk.R2)
    return risk, diff, state


def needs_approval(risk: Risk, mode: Mode, undoable: bool = False) -> bool:
    """`undoable`: değişiklik geri alınabiliyor; Copilot dışındaki modlarda sorulmaz."""
    if risk == Risk.R0:
        return False
    if mode == Mode.AUTONOMOUS or undoable and mode == Mode.COLLABORATIVE:
        return risk > Risk.R2
    return risk > Risk.R1
