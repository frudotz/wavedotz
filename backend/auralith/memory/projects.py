"""Eski FLP'lerden yerel, salt okunur proje özeti çıkarır."""
from __future__ import annotations

import heapq
import json
import logging
import math
import os
import re
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from statistics import mean

from ..core.contracts import MemoryHit
from .index import readable
from .vault import Vault, digest, encode, linked, parse

HABITS = "05-Projects/Aliskanliklar.md"
LIMIT = 2000
CLOUD = 0x1000 | 0x40000 | 0x400000
log = logging.getLogger("auralith")


def _key(path: Path) -> str:
    return digest(os.fsencode(os.path.normcase(path)))[:24]


def _name(value: object) -> str:
    name = str(value or "").replace("\\", "/").split("/")[-1]
    return " ".join(re.sub(r"[\x00-\x1f\x7f`<>]", " ", name).split())[:120]


def _names(items: list[str]) -> str:
    return ", ".join(f"`{x}`" for x in items) or "—"


def summarize(info: dict) -> dict:
    if not info.get("ok", True) or not info:
        raise ValueError("FLP okunamadı")
    sig = info.get("time_signature") or {}
    num, den = (sig.get("numerator", 4), sig.get("denominator", 4)) if isinstance(sig, dict) else sig[:2]
    bar = int(info.get("ppq") or 96) * 4 * int(num) / int(den)
    bpm = float(info.get("tempo") or 0)
    channels, patterns = info.get("channels", []), info.get("patterns", [])
    instruments, samples, effects, tracks = [], [], [], set()
    drums = {}
    for c in channels:
        sample = _name(c.get("sample_path"))
        if sample:
            samples.append(sample)
        if plugin := _name(c.get("plugin")):
            instruments.append(plugin)
        if c.get("mixer_track", 0) and int(c["mixer_track"]) > 0:
            tracks.add(int(c["mixer_track"]))
        label = (_name(c.get("name")) + " " + sample).casefold()
        for name in ("kick", "snare", "hat"):
            if name in label:
                drums[c["index"]] = name
                break
    for track in info.get("mixer_tracks", []):
        for slot in track.get("slots") or []:
            if fx := _name(slot.get("plugin") if isinstance(slot, dict) else slot):
                effects.append(fx)
                tracks.add(int(track["index"]))
    hits = Counter()
    for pattern in patterns:
        for note in pattern.get("notes", []):
            if drum := drums.get(note["channel"]):
                hits[drum] += 1
    end = max((clip["position_ticks"] + clip["length_ticks"]
               for a in info.get("arrangements", []) for clip in a.get("clips", [])), default=0)
    return dict(tempo=f"{bpm:g}" if 0 < bpm < 1000 else "", meter=f"{int(num)}/{int(den)}",
                bars=math.ceil(end / bar), patterns=len(patterns), tracks=len(tracks), hits=dict(hits),
                instruments=list(dict.fromkeys(instruments))[:80], effects=list(dict.fromkeys(effects))[:80],
                samples=list(dict.fromkeys(samples))[:120])


def _body(title: str, row: dict) -> str:
    rhythm = ", ".join(f"{k} {n} vuruş" for k, n in row["hits"].items())
    return (f"# {_names([title])}\n\nTempo: {row['tempo'] or '—'} BPM · Ölçü: {row['meter']} · "
            f"Uzunluk: {row['bars']} ölçü\n\nPattern: {row['patterns']} · Mixer: {row['tracks']} kanal\n\n"
            f"Enstrümanlar: {_names(row['instruments'])}\n\nEfektler: {_names(row['effects'])}\n\n"
            f"Sesler: {_names(row['samples'])}\n\nRitim (pattern toplamı): {rhythm or '—'}\n\n## Yorumun\n")


def _aggregate(rows: list[dict]) -> str:
    def top(key: str) -> str:
        counts = Counter(x for row in rows for x in row[key])
        return _names([x for x, _ in counts.most_common(6)])
    tempos = Counter(row["tempo"] for row in rows if row["tempo"])
    lengths = [row["bars"] for row in rows if row["bars"]]
    length = f"{mean(lengths):.1f} ölçü" if lengths else "—"
    return (f"# Alışkanlıklar\n\n{len(rows)} proje · Ortalama Playlist uzunluğu: {length}\n\n"
            f"Sık tempolar (BPM): {', '.join(t for t, _ in tempos.most_common(5)) or '—'}\n\n"
            f"Sesler: {top('samples')}\n\nEnstrümanlar: {top('instruments')}\n\nEfektler: {top('effects')}\n")


def habits(vault: Vault) -> MemoryHit | None:
    try:
        meta, body = parse(vault.path(HABITS).read_bytes())
        if readable(meta) and body.strip():
            return MemoryHit(note_id="aliskanliklar", version=1, kind="habits", status="note",
                             snippet=" ".join(body.split())[:1500], score=1, path=HABITS)
    except Exception:
        log.debug("Proje özeti okunamadı")
    return None


def _local(path: Path) -> os.stat_result | None:
    try:
        stat = path.lstat()
        if not linked(path) and not getattr(stat, "st_file_attributes", 0) & CLOUD:
            return stat
    except OSError:
        pass
    return None


def _files(root: Path, stop: threading.Event) -> Iterator[tuple[int, Path, int]]:
    if any(p.name.casefold() == "backup" or not _local(p) for p in (root, *root.parents)):
        return
    for folder, dirs, files in root.walk():
        if stop.is_set():
            return
        dirs[:] = [d for d in dirs if d.casefold() != "backup" and _local(folder / d)]
        for name in files:
            if stop.is_set():
                return
            if name.lower().endswith(".flp"):
                path = folder / name
                st = _local(path)
                if st and st.st_size <= 100 * 1024**2 and path.is_file():
                    yield st.st_mtime_ns, path, st.st_size


def _write(vault: Vault, path: str, hashes: dict, kind: str, body: str) -> None:
    meta = {"kind": kind}
    if hashes.get(path) == digest(encode(meta, body)):
        return
    with vault.lock:
        target = vault.path(path)
        current = digest(target.read_bytes()) if target.is_file() else None
        if current != hashes.get(path):
            return
        result = vault.write_note(path, meta, body, current)
        if not result.conflict:
            hashes[path] = result.content_hash


class Projects:
    def __init__(self, state: Path, inspect: Callable[[Path], dict] | None = None):
        self.state, self.inspect = state, inspect
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.message = "Tarama kapalı."

    def status(self) -> dict:
        return {"scanning": bool(self.worker and self.worker.is_alive()), "message": self.message}

    def stop(self) -> None:
        with self.lock:
            self.cancel.set()
            if self.worker:
                self.worker.join()
            self.message = "Tarama kapalı."

    def start(self, root: Path | None, vault: Vault, enabled: bool, wait: bool = False) -> str:
        with self.lock:
            if not root:
                return "Ayarlar → Ses kütüphanesi → Projeler konumu alanını doldur."
            if not enabled:
                self.message = "Obsidian'a yazma kapalı."
                return self.message
            if not self.worker or not self.worker.is_alive():
                self.cancel.clear()
                self.message = "Projeler aranıyor…"
                self.worker = threading.Thread(target=self._scan, args=(root, vault), daemon=True, name="proje-tarama")
                self.worker.start()
            worker = self.worker
        if wait:
            worker.join(timeout=2)
        return self.message

    def _save(self, state: dict) -> None:
        tmp = tempfile.NamedTemporaryFile(dir=self.state.parent, delete=False)
        try:
            with tmp:
                tmp.write(json.dumps(state).encode())
            os.replace(tmp.name, self.state)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def _scan(self, root: Path, vault: Vault) -> None:
        try:
            inspect = self.inspect
            if inspect is None:
                from fl_studio_mcp.flp_parser import inspect_flp
                inspect = inspect_flp
            try:
                state = json.loads(self.state.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            hashes = state.setdefault("vaults", {}).setdefault(_key(vault.root), {})
            cache = state.setdefault("files", {})
            files = heapq.nlargest(LIMIT, _files(root, self.cancel))
            rows = []
            for stamp, path, size in files:
                if self.cancel.is_set():
                    break
                self.message = f"Taranıyor… {len(files)} proje bulundu, {len(rows)} okundu."
                key = _key(path)
                item = cache.get(key, {})
                note = f"05-Projects/{key}.md"
                if item.get("stamp") != [stamp, size]:
                    if self.cancel.wait(.08):
                        break
                    try:
                        st = _local(path)
                        if not st or (st.st_mtime_ns, st.st_size) != (stamp, size) or any(
                                linked(p) for p in path.parents):
                            continue
                        row = summarize(inspect(path))
                    except Exception:
                        row = None
                    item = cache[key] = {"stamp": [stamp, size], "row": row}
                if self.cancel.is_set():
                    break
                if row := item["row"]:
                    _write(vault, note, hashes, "project", _body(_name(path.stem), row))
                    rows.append(row)
            if not self.cancel.is_set():
                _write(vault, HABITS, hashes, "habits", _aggregate(rows))
            self._save(state)
            self.message = f"{len(files)} proje bulundu, {len(rows)} okundu."
        except ImportError:
            self.message = "FLP okuyucu bulunamadı. Tarama kapalı."
        except Exception:
            log.exception("Proje taraması tamamlanamadı")
            self.message = "Proje taraması tamamlanamadı."
