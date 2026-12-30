"""Kütüphane seslerini dinletmek için hazırlar ve duyulanı hatırlar. Kaynak dosyalar yalnız okunur."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("auralith")
MAX_BYTES = 5_000_000  # tek vuruşlar için bol; uzun kayıt gönderilmez
PLAYABLE = {".wav", ".ogg", ".flac", ".mp3", ".aif", ".aiff"}  # WavPack'i dinleyici açamıyor


def stamp(path: Path) -> str:
    st = path.stat()
    return f"{st.st_size}|{st.st_mtime_ns}"


def _pages(raw: bytes) -> bytes:
    """Baştaki tam Ogg sayfaları; aradaki dolgu dinleyicide "bozuk dosya" hatası verir."""
    start = end = max(raw.find(b"OggS"), 0)
    while raw[end:end + 4] == b"OggS" and end + 27 <= len(raw):
        table = raw[end + 27:end + 27 + raw[end + 26]]
        size = 27 + len(table) + sum(table)
        if end + size > len(raw):
            break
        end += size
    return raw[start:end]


def _one_stream(ogg: bytes) -> bytes:
    """Yalnız ilk akış: araya ikinci bir akış karıştırılmış dosyayı dinleyici "bozuk" sayar. Girdi tam sayfalardır."""
    out, at = b"", 0
    while ogg[at:at + 4] == b"OggS" and at + 27 <= len(ogg):
        table = ogg[at + 27:at + 27 + ogg[at + 26]]
        end = at + 27 + len(table) + sum(table)
        if ogg[at + 14:at + 18] == ogg[14:18]:  # akış numarası
            out += ogg[at:end]
        at = end
    return out


def _ogg(raw: bytes) -> bytes | None:
    """FL'nin .wav dosyalarının çoğu içinde Ogg taşır; yalnız ses sayfalarını verir."""
    out, at, end = b"", 12, min(len(raw), int.from_bytes(raw[4:8], "little") + 8)
    while at + 8 <= end:
        size = int.from_bytes(raw[at + 4:at + 8], "little")
        body = raw[at + 8:at + 8 + size]
        if raw[at:at + 4] == b"fmt " and b"OggS" in body:
            out += _pages(body)
        elif raw[at:at + 4] == b"data":
            pages = _pages(body)
            out = pages if pages[5:6] == b"\2" else out + pages  # 2: akış başı; başlık burada da varsa öndeki yinelenmesin
        at += 8 + size + size % 2
    return _one_stream(out) if out[:4] == b"OggS" else None


def audio(path: Path) -> tuple[bytes, str] | None:
    """Dinleyiciye gidecek içerik ve uzantısı; dinletilemeyecek dosyada None."""
    kind = path.suffix.lower()
    if kind not in PLAYABLE or path.stat().st_size > MAX_BYTES:
        return None
    raw = path.read_bytes()
    if raw[:4] != b"RIFF":  # uzantı yanıltabilir: FL'nin bazı .wav dosyaları doğrudan Ogg'dir
        if raw[:4] == b"OggS":
            return _one_stream(_pages(raw)), ".ogg"
        real = {b"fLaC": ".flac", b"FORM": ".aiff", b"ID3\3": ".mp3", b"ID3\4": ".mp3", b"wvpk": ""}.get(raw[:4], kind)
        return (raw, real) if raw and real else None
    ogg = _ogg(raw)
    return (ogg, ".ogg") if ogg else (raw, kind)


class Heard:
    """Ses kimliği -> duyulan. Aynı ses ikinci kez gönderilmez; dosya değişirse yeniden dinlenir."""

    def __init__(self, path: Path | None):
        self.path, self.rows = path, {}
        try:
            rows = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}
            self.rows = {k: v for k, v in rows.items() if isinstance(v, list) and len(v) == 2}
        except (OSError, ValueError, AttributeError):
            log.warning("dinlenen sesler okunamadı; baştan başlanıyor")

    def add(self, found: dict[str, tuple[str, str]]) -> None:
        self.rows = {**self.rows, **{k: list(v) for k, v in found.items()}}
        if self.path:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.path)

    def get(self, sid: str, path: Path) -> str | None:
        row = self.rows.get(sid)
        try:
            return row[1] if row and row[0] == stamp(path) else None
        except OSError:
            return None
