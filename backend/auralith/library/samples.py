"""Yerel sample dizini. Yalnız dosya adları ve klasörler okunur; dosyalara dokunulmaz."""
from __future__ import annotations

import hashlib
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path

AUDIO = {".wav", ".wv", ".flac", ".ogg", ".mp3", ".aif", ".aiff"}
MEDIA = {".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg", ".mp3": "audio/mpeg"}  # tarayıcıda çalar
MAX_FILES = 200_000
# FL ile gelen, beat sesi olmayan klasörler: yankı kayıtları ve demo projelerdeki sanatçı kayıtları
SKIP = {"impulses", "used by demo projects", "used by remix projects", "demo projects"}
# Sıra önemlidir: "Riser Vocal" riser, "808 Snare" snare'dir.
TYPES: dict[str, tuple[str, str]] = {
    "riser": ("Riser", r"riser|uplifter|downlifter|sweep|build ?up"),
    "kick": ("Kick", r"kick|kik|bd|bass ?drum"),
    "snare": ("Snare", r"snare|snr|sd"),
    "clap": ("Clap", r"clap|clp|snap"),
    "cymbal": ("Zil", r"crash|ride ?(?:bell)?|cymbal|splash|china"),
    "tom": ("Tom", r"tom|tom \d"),
    "hat": ("Hi-hat", r"hat|hi ?hat|[co]hat|hh|chh|ohh|ch|oh"),
    "rim": ("Rim", r"rim|rimshot|sidestick"),
    "perc": ("Perküsyon", r"perc|percussion|shaker|conga|bongo|cow ?bell|tamb|tambourine|clave?|triangle|timbale|djembe|"
                          r"tabla|darbuka|block"),
    "vocal": ("Vokal", r"vocal|vox|voc|choir|chant|adlib"),
    "808": ("808 / sub", r"808|sub"),
    "bass": ("Bas", r"bass|reese"),
    "melodic": ("Melodik", r"piano|guitar|string|brass|flute|bell|pad|lead|synth|pluck|chord|melody|keys|organ|sax|"
                           r"violin|cello|rhodes|keyboard|orchestral|instrument"),
    "fx": ("Efekt", r"fx|sfx|impact|foley|noise|hit|texture|ambience|ambient|drone|vinyl"),
}
LABELS = {**{k: v[0] for k, v in TYPES.items()}, "loop": "Loop", "other": "Diğer"}
_RULES = [(k, re.compile(rf"\b(?:{v[1]})s?\b")) for k, v in TYPES.items()]
_LOOP = re.compile(r"\bloops?\b|\b\d{2,3} ?bpm\b")
_BPM = re.compile(r"\b(\d{2,3}) ?bpm\b")
_LAYER = re.compile(r"\brr ?\d|\bv ?\d+\b|#")


@dataclass(frozen=True, slots=True)
class Sample:
    id: str
    rel: str  # köke göre, / ayraçlı
    type: str
    bpm: int | None = None

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1]


def words(text: str) -> str:
    """'DNC_ClubKick2' -> 'dnc club kick 2'"""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    text = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", text)
    return " ".join(re.sub(r"[^\w#]+|_", " ", text).lower().split())


def classify(rel: str) -> tuple[str, int | None]:
    """Önce dosya adı, sonra en yakın klasörden yukarı doğru."""
    *folders, name = rel.split("/")
    stem = words(name.rsplit(".", 1)[0])
    parts = [stem, *(words(f) for f in reversed(folders))]
    m = _BPM.search(" | ".join(parts))
    bpm = int(m.group(1)) if m and 40 <= int(m.group(1)) <= 240 else None
    if any(_LOOP.search(p) for p in parts):
        return "loop", bpm
    for p in parts:
        for kind, rule in _RULES:
            if rule.search(p):
                return kind, bpm
    return "other", bpm


def scan(root: Path, limit: int = MAX_FILES, stop=lambda: False) -> tuple[dict[str, Sample], bool]:
    """Kök altındaki ses dosyaları ve sınır yüzünden eksik kalıp kalmadığı. Bağlantılar izlenmez."""
    out: dict[str, Sample] = {}
    stack = [(str(root), "")]
    while stack and not stop():
        folder, prefix = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            if stop():
                break
            try:
                if e.is_symlink() or e.is_junction():
                    continue
                if e.is_dir():
                    if e.name.casefold() not in SKIP:
                        stack.append((e.path, f"{prefix}{e.name}/"))
                    continue
            except OSError:
                continue
            if os.path.splitext(e.name)[1].lower() not in AUDIO or e.name.startswith("._"):
                continue
            if len(out) >= limit:
                return out, True
            rel = prefix + e.name
            sid = hashlib.blake2s(f"{root}|{rel}".casefold().encode("utf-8", "replace"), digest_size=6).hexdigest()
            out[sid] = Sample(sid, rel, *classify(rel))
    return out, False


def suggest(samples: dict[str, Sample], prompt: str, seed: str, per_type: int = 6,
            liked: str = "") -> dict[str, list[Sample]]:
    """Her türden, isteğe yakın olanlar önde, çeşitlilik için karışık kısa liste. `liked`: beğeni notları."""
    wanted = {w for w in words(prompt).split() if len(w) > 2}
    rng = random.Random(seed)
    liked = liked.casefold()
    groups: dict[str, list[tuple[float, Sample]]] = {}
    for s in samples.values():
        if s.type == "other":
            continue
        text = words(s.rel)
        score = len(wanted.intersection(text.split())) * 2 + rng.random() - (1 if _LAYER.search(text) else 0)
        score += (5 if s.name.casefold() in liked else 0) - (.5 if s.name.lower().endswith(".wv") else 0)  # dinletilemez
        groups.setdefault(s.type, []).append((score, s))
    out = {}
    for kind in LABELS:
        picked, seen = [], set()
        for _, s in sorted(groups.get(kind, []), key=lambda x: -x[0]):
            family = re.sub(r"[\d#]+", "", words(s.name))
            if family not in seen:
                seen.add(family)
                picked.append(s)
            if len(picked) == per_type:
                break
        if picked:
            out[kind] = picked
    return out
