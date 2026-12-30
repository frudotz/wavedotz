"""Gerçek FL Studio adaptörü (flmcp-studio 2.0.0 köprüsü, MIT).

Paketin MCP sunucusu ve araçları kullanılmaz; yalnız dosya tabanlı köprü istemcisi ve
nota betiği tetikleyicisi çağrılır. Köprü FL içinde sabit bir işlem listesi çalıştırır.

FL'nin API sınırları yüzünden:
- Açık proje yalnız kullanıcı sonucu beğenince kaydedilir. Kontrol noktası diskteki son kaydın
  kopyası ve canlı alanların okunmuş hâlidir; kaydedilmemiş değişiklikler kopyada yoktur.
- Ses, FL'nin tarayıcısı üzerinden açık projeye eklenir (browser.py).
- Playlist dizme açık projede yapılamaz; kayıtlı dosyanın yeni bir kopyasında yapılır (flp_file.py) ve kopyayı
  FL'de kullanıcı açar.
- Geri dönüş .flp'yi yeniden açamaz; değiştirdiğimiz alanları eski değerlerine yazar ve
  Gateway sonucu geri okuyarak doğrular.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core.contracts import (CAPABILITY_NAMES, AddSampleChannel, Capability, ChannelState, MixerTrackState, Note, Operation,
                              PatternState, Snapshot, Support, new_id)
from ..library import fl_paths
from ..library.plugins import vendor_of
from . import browser, flp_file, ops
from .base import DawDirty, DawDisconnected, DawError

OK, PART, NO = Support.SUPPORTED, Support.PARTIAL, Support.UNSUPPORTED
SAMPLER = Path("Data/Patches/Plugin database/Generators/Sampler/Sampler.fst")
NOTE_EXTRA = ("velocity", "pan", "release", "fcut", "fres", "color", "pitchofs", "slide", "porta", "muted")
LOST = re.compile(r"unavailable|status unknown|timed out|no response", re.I)
NO_FILE = ("Açık projenin dosyası belirlenemedi. Yeni kaydedildiyse Ayarlar'dan yolunu yaz. Aynı adda başka projen "
           "varsa FL açık olanın yolunu bildirmediği için projeyi farklı bir adla kaydet.")
READS = {"project.metadata", "mixer.snapshot", "channels.all", "patterns.list", "transport.status"}
CAPS: dict[str, tuple[Support, str, str]] = {
    "project.read": (PART, "Kanal, mixer ve pattern listesi okunur", "Notalar ve playlist yalnız kayıtlı dosyadan okunur"),
    "tempo.write": (OK, "Geri okunur", ""),
    "transport": (PART, "Yalnız kayıt için çalar ve durdurur", "FL Studio'dan çal"),
    "pianoroll.write": (PART, "Nota betiğiyle; yazılan notalar geri okunur", "FL penceresi açık olmalı"),
    "pianoroll.read": (PART, "Yalnız yazma sırasında hedef kanal okunur", ""),
    "pattern.write": (PART, "Yeni pattern adlandırılır; FL API'si pattern silemez", "Elle sil"),
    "playlist.write": (PART, "Projenin yeni dosya kopyasında yapılır ve geri okunur", "Kopyayı FL'de File > Open ile aç"),
    "channel.write": (OK, "Geri okunur", ""),
    "mixer.write": (OK, "Geri okunur", ""),
    "mixer.routing": (OK, "Kanal → mixer ataması geri okunur", ""),
    "plugin.read": (PART, "Yalnız mixer efektlerinin adları", ""),
    "plugin.write": (NO, "Parametre birimleri doğrulanmadı", "Öneriyi elle uygula"),
    "plugin.load": (PART, "Efekt ilk boş yuvaya eklenir, yuva geri okunur", "Efekti elle kaldır; FL API'si kaldıramaz"),
    "sample.load": (PART, "FL'nin tarayıcısından açık projeye eklenir ve geri okunur", "Sesi Channel Rack'e sürükle"),
    "audio.capture": (OK, "Windows, yalnız FL Studio'nun sesini kaydeder", "WAV olarak dışa aktar"),
    "render": (NO, "FL açıkken komutla render alınamıyor", "WAV dışa aktarıp panelden ekle"),
    "checkpoint": (PART, "Son kaydedilen .flp'nin kopyası ve canlı alanlar", "Kaydedilmemiş değişiklik kopyada yok"),
    "restore": (PART, "Değişen alanlar geri yazılır; .flp yeniden açılmaz", "Kopyayı FL'de elle aç"),
    "manual_change_detection": (PART, "Notalar ve playlist dışındaki değişiklikler görülür", ""),
}
assert set(CAPS) == set(CAPABILITY_NAMES)


def window_project_name() -> str | None:
    """Açık projenin dosya adı, FL ana pencere başlığından. Birden çok FL açıksa hedef belirsizdir: None."""
    if os.name != "nt":
        return None
    user32, found, windows = ctypes.windll.user32, [], []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd, _):
        cls, title = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(512)
        user32.GetClassNameW(ctypes.c_void_p(hwnd), cls, 64)
        if cls.value == "TFruityLoopsMainForm":
            windows.append(hwnd)
            user32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 512)
            m = re.search(r"([^\\/:*?\"<>|]+\.flp)\b", title.value, re.I)
            if m:
                found.append(m.group(1).strip())
        return True
    user32.EnumWindows(visit, None)
    return found[0] if len(windows) == len(found) == 1 else None


def piano_roll_visible() -> bool:
    """FL'de açık piyano rulosu penceresi var mı (ana pencerenin içinde ya da ayrılmış)."""
    if os.name != "nt":
        return False
    user32, found = ctypes.windll.user32, []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    @proto
    def visit(hwnd, _):
        cls, title = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(ctypes.c_void_p(hwnd), cls, 64)
        if cls.value == "TFruityLoopsMainForm":
            user32.EnumChildWindows(ctypes.c_void_p(hwnd), visit, None)
        elif cls.value == "TEventEditForm" and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            user32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 64)
            if title.value.startswith("Piano roll"):
                found.append(hwnd)
        return True
    user32.EnumWindows(visit, None)
    return bool(found)


def find_projects(name: str) -> list[Path]:
    """Bu adı taşıyan proje dosyaları: FL'nin son açılanlar listesi ve Projects klasörü."""
    hits: list[Path] = []
    if os.name == "nt":
        import winreg
        base = r"Software\Image-Line"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as k:
                versions = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            versions = []
        for v in versions:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{v}\MRU") as k:
                    hits += [Path(str(winreg.EnumValue(k, i)[1])) for i in range(winreg.QueryInfoKey(k)[1])]
            except OSError:
                continue
    root = Path.home() / "Documents/Image-Line/FL Studio/Projects"
    hits += root.rglob("*.flp") if root.is_dir() else []
    return list({os.path.normcase(f): f for f in hits
                 if f.name.casefold() == name.casefold() and f.is_file()}.values())


def _digest(notes: list[dict]) -> str:
    keep = ("midi", "time_quarters", "duration_quarters", *NOTE_EXTRA)
    rows = sorted(json.dumps([round(n[k], 4) if isinstance(n.get(k), float) else n.get(k) for k in keep])
                  for n in notes)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def _same_notes(wrote: list[dict], read: list[dict]) -> bool:
    """FL 0-1 aralığındaki değerleri kaydederken 1/128 adıma yuvarlar (26.2.3); gerisi birebir aynı olmalı."""
    soft = ("velocity", "pan", "release", "fcut", "fres")
    firm = [k for k in ("midi", "time_quarters", "duration_quarters", *NOTE_EXTRA) if k not in soft]

    def key(n: dict) -> str:
        return json.dumps([round(n[k], 4) if isinstance(n.get(k), float) else n.get(k) for k in firm])

    def level(n: dict) -> list[float]:
        return [n.get(k) if n.get(k) is not None else -1.0 for k in soft]
    a, b = (sorted(((key(n), level(n)) for n in rows)) for rows in (wrote, read))
    return len(a) == len(b) and all(
        x[0] == y[0] and all(abs(p - q) <= 1 / 128 for p, q in zip(x[1], y[1])) for x, y in zip(a, b))


def _trace(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


def _clamp(v: Any, low: float, high: float, default: float) -> float:
    if not isinstance(v, int | float) or math.isnan(v):
        return default
    return min(high, max(low, float(v)))


class FlMcpDaw:
    name = "flmcp"

    def __init__(self, project_file: Path | None = None, client: Any = None, piano_roll: Any = None,
                 window_name=window_project_name, find=find_projects, fl_dir: Path | None = None,
                 roll_visible: Callable[[], bool] = piano_roll_visible, recorder: Any = None):
        if client is None:
            try:
                from fl_studio_mcp import file_bridge
                from fl_studio_mcp.bridge_client import BridgeClient
            except ImportError as e:
                raise RuntimeError("FL köprüsü kurulu değil: uv sync --extra fl") from e
            client, piano_roll = BridgeClient(timeout=10), file_bridge.stage_and_run
        self.client, self.piano_roll = client, piano_roll
        self.project_file, self.window_name, self.find = project_file, window_name, find
        self.roll_visible = roll_visible
        # son kontrol noktasından beri ezilen ham notalar ve yerlerine yazdıklarımızın özeti
        self._undo: list[list] = []
        self._created: set[int] = set()  # son kontrol noktasından beri açtığımız patternler
        self.fl_dir = fl_dir or fl_paths.install_dir()
        self.find_effect: Callable[[str, str], Path | None] = lambda name, record: None  # ad, kayıt -> .fst (Services bağlar)
        self.find_sample: Callable[[str], Path] | None = None  # kimlik -> ses dosyası (Services bağlar)
        self.recorder = recorder
        self.loader: Any = None  # ses kanalı ekleyici; ilk kullanımda açılır
        self._loaded = 0  # son kontrol noktasından beri eklediğimiz kanallar
        self.held: Any = None  # tek yazar kilidi (services.make_daw)
        self._open: str | None = None  # son okunan projenin dosya adı
        self._base: Path | None = None  # _undo'nun geçerli olduğu kopya
        self._copied: tuple[str, int, int] | None = None  # _base'in alındığı dosyanın izi
        self._lock = threading.RLock()
        self._probed = (float("-inf"), False)

    def close(self) -> None:
        self.client.close()
        if self.held:
            self.held.close()

    def connected(self) -> bool:
        """FL 26 betiği boşta çalıştırmayabiliyor: kalp atışı eskiyse MIDI ile uyandırıp yanıt beklenir."""
        try:
            if self.client.is_connected():
                return True
            at, seen = self._probed
            if time.monotonic() - at > 5:
                try:
                    self.client.call("meta.ping")
                    seen = True
                except Exception:  # RPCError
                    seen = False
                self._probed = (time.monotonic(), seen)
            return seen
        except OSError:
            return False

    def capabilities(self) -> dict[str, Capability]:
        return {n: Capability(support=s, evidence=e, fallback=f) for n, (s, e, f) in CAPS.items()}

    def _call(self, action: str, **params: Any) -> Any:
        if action not in READS:
            self._same_project()  # kullanıcı iki çağrı arasında proje değiştirmiş olabilir
        try:
            r = self.client.call(action, **params)
        except Exception as e:  # RPCError; paket yokken de içe aktarılabilsin diye ada göre ayrılmaz
            raise (DawDisconnected if LOST.search(str(e)) else DawError)(str(e)) from e
        if isinstance(r, dict) and r.get("ok") is False:
            raise DawError(str(r.get("error") or r.get("note") or "FL işlemi kabul etmedi"))
        return r

    # --- okuma ------------------------------------------------------------
    def snapshot(self) -> Snapshot:
        with self._lock:
            self._open = self.window_name()
            meta = self._call("project.metadata")
            mix = self._call("mixer.snapshot")
            chans = self._call("channels.all")["channels"]
            pats = self._call("patterns.list")["patterns"]
            last = self._call("project.metadata")  # okuma sürerken değişen ya da kirlenen proje temiz sayılmasın
            if self.window_name() != self._open:
                raise DawError("Okuma sırasında başka bir proje açıldı.")
        path = self._project_path()
        return Snapshot(
            title=path.stem if path else (self._open or ""), path=str(path) if path else None,
            dirty=any(m.get("has_unsaved_changes") is not False for m in (meta, last)), tempo_bpm=round(meta["tempo"], 3),
            channels=[ChannelState(index=c["index"], name=c["name"] or "", volume=_clamp(c["volume"], 0, 1, 0),
                                   pan=_clamp(c["pan"], -1, 1, 0), muted=bool(c["is_muted"]),
                                   mixer_track=max(0, c["fx_track"] or 0)) for c in chans],
            mixer=[MixerTrackState(index=t["index"], name=t["name"] or "",
                                   volume_db=_clamp(t["volume_db"], -120, 6, -120), pan=_clamp(t["pan"], -1, 1, 0),
                                   muted=bool(t["is_muted"]), routes_to=t.get("sends") or [],
                                   plugins=[str(x.get("name") or "?") for x in t.get("slots") or []
                                            if isinstance(x, dict)]) for t in mix["tracks"]],
            patterns=[PatternState(index=p["index"], name=p["name"] or "", notes=None) for p in pats])

    def _project_path(self) -> Path | None:
        """Açık proje dosyası; pencere adı doğrulamazsa ya da aynı adda dosyalar varsa tahmin edilmez."""
        name = self.window_name()
        if not name:
            return None
        hits = {os.path.normcase(f): f for f in self.find(name)}
        chosen = self.project_file
        if chosen and chosen.name.casefold() == name.casefold() and chosen.is_file():
            hits[os.path.normcase(chosen)] = chosen
        return next(iter(hits.values())) if len(hits) == 1 else None  # FL tam yolu bildirmiyor

    def _same_project(self) -> None:
        name = self.window_name()
        if not name or name != self._open:
            raise DawError("Açık proje doğrulanamadı: tek FL Studio penceresi ve kaydedilmiş, aynı proje açık olmalı.")

    # --- yazma ------------------------------------------------------------
    def apply(self, op: Operation, notes: str | None = None) -> str | None:
        with self._lock:
            self._same_project()
            match op.type:
                case "set_tempo":
                    self._call("transport.setTempo", bpm=op.bpm)
                case "set_channel_volume":
                    self._call("channels.setVolume", index=op.channel, volume=op.volume)
                case "set_channel_pan":
                    self._call("channels.setPan", index=op.channel, pan=op.pan)
                case "set_channel_mute":
                    self._call("channels.mute", index=op.channel, muted=op.muted)
                case "rename_channel":
                    self._call("channels.setName", index=op.channel, name=op.name)
                case "route_channel":
                    self._call("channels.routeToMixer", index=op.channel, mixer_track=op.mixer_track)
                case "set_mixer_volume":
                    self._call("mixer.setVolumeDb", track=op.track, db=op.volume_db)
                case "set_mixer_pan":
                    self._call("mixer.setPan", track=op.track, pan=op.pan)
                case "set_mixer_mute":
                    self._call("mixer.mute", track=op.track, muted=op.muted)
                case "rename_mixer_track":
                    self._call("mixer.setName", track=op.track, name=op.name)
                case "create_pattern":
                    self._call("patterns.rename", index=op.pattern, name=op.name)
                    self._created.add(op.pattern)
                case "write_notes":
                    if notes is None and op.pattern in self._created:
                        notes = _digest([])  # yeni pattern hâlâ boş olmalı
                    return self._write_notes(op.pattern, op.channel, op.notes, notes)
                case "load_effect":
                    return self._load_effect(op.track, op.plugin, op.preset)
                case "add_sample_channel":
                    self._add_sample(op)
                case _:
                    raise DawError(f"Tanınmayan işlem: {op.type}")
        return None

    def stage(self, operations: list[Operation]) -> None:
        """Yazma başlamadan ses eklemenin mümkün olduğunu doğrular."""
        picks = [op.sample for op in operations if op.type == "add_sample_channel"]
        if not picks:
            return
        with self._lock:
            self._same_project()
            if not self.find_sample or not self.fl_dir:
                raise DawError("Ses kütüphanesi ya da FL Studio'nun kurulum klasörü bulunamadı.")
            if any(not self.find_sample(p).is_file() for p in picks) or not (self.fl_dir / SAMPLER).is_file():
                raise DawError("Seçilen ses ya da FL Studio'nun Sampler kaydı diskte yok.")
            self.loader = self.loader or browser.ChannelLoader(self._call, fl_paths.user_dir())
            self.loader.ready()

    def _add_sample(self, op: AddSampleChannel) -> None:
        if not self.loader or not self.find_sample or not self.fl_dir:
            raise DawError("Ses hazırlanmadı; yeniden iste.")
        if len(self._call("channels.all")["channels"]) != op.channel:
            raise DawError("Kanal sayısı bu sırada değişti; ses eklenmedi.")
        self.loader.load(browser.sampler((self.fl_dir / SAMPLER).read_bytes(), self.find_sample(op.sample),
                                         op.channel, op.cut_self))
        self._loaded += 1
        self._call("channels.setName", index=op.channel, name=op.name)
        self._call("channels.routeToMixer", index=op.channel, mixer_track=op.mixer_track)

    def _load_effect(self, track: int, name: str, record: str) -> str:
        preset = self.find_effect(name, record)
        if not preset or not preset.is_file():
            raise DawError(f"'{name}' FL'nin plugin veritabanında yok ya da kaydı plandan sonra değişti. Yeniden iste.")
        if not self.fl_dir:
            raise DawError("FL Studio'nun kurulum klasörü bulunamadı.")
        if preset.drive.casefold() != self.fl_dir.drive.casefold():  # FL yalnız kendi sürücüsünden yükler
            copy = Path(tempfile.gettempdir()) / f"auralith-{new_id('fx')}.fst"
            if copy.drive.casefold() != self.fl_dir.drive.casefold():
                raise DawError("Plugin veritabanı FL Studio'dan farklı bir sürücüde; efekti elle ekle.")
            shutil.copyfile(preset, copy)
            try:
                r = self._call("mixer.loadEffect", track=track, preset=str(copy), fl_dir=str(self.fl_dir))
            finally:
                copy.unlink(missing_ok=True)
        else:
            r = self._call("mixer.loadEffect", track=track, preset=str(preset), fl_dir=str(self.fl_dir))
        loaded = r.get("loaded") or []
        if len(loaded) != 1:
            raise DawError(f"FL '{name}' yerine {len(loaded)} efekt bildirdi.")
        shown = str(loaded[0]["name"])
        if not ops.same_plugin(name, shown, vendor_of(preset)):
            raise DawError(f"FL '{name}' yerine '{shown}' yükledi.")
        return shown

    def _roll(self, pattern: int, channel: int, actions: list[dict]) -> list[dict]:
        """İşlemleri çalıştırır; hedefteki notaların ham durumunu (pan, renk, slide… dahil) döndürür."""
        self._close_roll()
        self._same_project()
        try:
            r = self.piano_roll(actions, wait_sec=5.0, channel=channel, pattern=pattern, require_target=True,
                                clear_on_trigger_failure=True, allow_hotkey_fallback=False)
        except Exception as e:
            raise (DawDisconnected if LOST.search(str(e)) else DawError)(str(e)) from e
        if not r.get("ok"):
            raise DawError(f"Nota betiği çalışmadı: {r.get('error') or r.get('note') or 'yanıt yok'}")
        return r["state"]["notes"]

    def _close_roll(self) -> None:
        """Açık piyano rulosu seçilen kanala geçmez (26.2.3), betik eski kanala yazardı. Kapanınca doğru açılır."""
        self._call("ui.hideWindow", name="piano_roll")
        end = time.monotonic() + 2
        while self.roll_visible():
            if time.monotonic() > end:
                raise DawError("Piyano rulosu kapatılamadı; notalar yanlış kanala gidebileceği için işlem yapılmadı.")
            time.sleep(0.02)

    def _write_notes(self, pattern: int, channel: int, notes: list[Note], expect: str | None) -> str:
        return self._replace(pattern, channel, [{"midi": n.pitch, "time_quarters": n.start_beat, "velocity": n.velocity,
                                          "duration_quarters": n.length_beat, "slide": n.slide} for n in notes], expect)

    def _export(self, pattern: int, channel: int) -> list[dict]:
        return self._roll(pattern, channel, [{"action": "export_only"}])

    def save(self) -> None:
        with self._lock:
            snap = self.snapshot()
            if not snap.path:
                raise DawError(NO_FILE)
            if not snap.dirty:
                return
            before = _trace(Path(snap.path))
            self._call("project.save")
            end = time.monotonic() + 20
            while _trace(Path(snap.path)) == before or self._call("project.metadata").get("has_unsaved_changes") is not False:
                if time.monotonic() > end:
                    raise DawError("FL Studio projeyi kaydettiğini bildirmedi; Ctrl+S ile kaydet.")
                time.sleep(0.2)

    def note_digest(self, pattern: int, channel: int) -> str:
        with self._lock:
            self._same_project()
            selected = self._call("project.metadata").get("selected_pattern")
            try:
                notes = self._export(pattern, channel)
            finally:
                self._select(selected)
            return _digest(notes)

    def _select(self, pattern: int | None) -> None:
        """Seçimi geri koyar; yapılamazsa asıl sonucu gizlemez, fark sonraki okumada görülür."""
        if pattern:
            try:
                self._call("patterns.select", index=pattern)
            except DawError:
                pass

    def _replace(self, pattern: int, channel: int, notes: list[dict], expect: str | None = None,
                 remember: bool = True) -> str:
        selected = self._call("project.metadata").get("selected_pattern")
        try:
            old = self._export(pattern, channel)
            if expect is not None and _digest(old) != expect:
                raise DawError(f"Pattern {pattern} notaları bu sırada elle değiştirildi; üzerine yazılmadı.")
            entry = [pattern, channel, old, None]
            if remember:
                self._undo.append(entry)
            # import_notes betikte hata olursa eski notaları kendisi geri koyar
            wrote = self._roll(pattern, channel, [{"action": "import_notes", "clear_first": True, "notes": [
                {**{k: n[k] for k in NOTE_EXTRA if n.get(k) is not None}, "midi": n["midi"],
                 "time": n["time_quarters"], "duration": n["duration_quarters"]} for n in notes]}])
            actual = self._export(pattern, channel)
            if not _same_notes(wrote, actual):  # araya giren düzenleme (renk, susturma, küçük kaydırma dahil)
                raise DawError(f"Pattern {pattern} notaları yazma sırasında elle değiştirildi.")

            def rows(ns: list[dict], keys: set[str]) -> list[dict]:
                return [{"pitch": n["midi"], "start_beat": float(n["time_quarters"]),
                         "length_beat": float(n["duration_quarters"]),
                         **{k: float(n[k]) for k in keys}}
                        for n in sorted(ns, key=lambda n: (round(n["time_quarters"], 2), n["midi"],
                                                           round(n["duration_quarters"], 2)))]
            keys = {k for k in NOTE_EXTRA if all(n.get(k) is not None for n in notes + actual)}
            wrong = ops.mismatches(rows(notes, keys), rows(actual, keys), "notes[]")
            if wrong:
                raise DawError("Notalar beklendiği gibi yazılmadı: " + "; ".join(wrong[:3]))
            entry[3] = _digest(actual)  # yalnız doğrulanan yazım geri alınabilir; fark kullanıcının notası olabilir
            return entry[3]
        finally:
            self._select(selected)  # seçim değişirse boş pattern listeden düşer ve elle değişiklik sanılır

    # --- kontrol noktası ----------------------------------------------------
    def checkpoint(self, target: Path, expected: Snapshot) -> Path:
        with self._lock:
            snap = self.snapshot()
            if not snap.path:
                raise DawError(NO_FILE)
            if snap.path != expected.path or ops.mismatches(expected, snap, exact=True):
                raise DawError("Proje değişti ya da başka bir proje açıldı.")
            src = Path(snap.path)
            before = _trace(src)
            out = target / src.name
            tmp = out.with_suffix(".tmp")
            try:  # dosya kaydedilmediyse son kopyayla aynıdır; büyük projede diski doldurma
                if self._copied != before or not self._base:
                    raise OSError
                os.link(self._base, tmp)
            except OSError:
                shutil.copyfile(src, tmp)
            if before != _trace(src):
                tmp.unlink()
                raise DawError("Proje kopyalanırken kaydedildi; yeniden dene.")
            os.replace(tmp, out)
            (target / "durum.json").write_text(snap.model_dump_json(), encoding="utf-8")
            self._undo.clear()
            self._created.clear()
            self._loaded = 0
            self._base, self._copied = out, before
            return out

    def restore(self, checkpoint: Path, expected: Snapshot | None = None) -> None:
        with self._lock:
            if checkpoint != self._base:
                # Notalar okunamadığı için eski kopyaya alan alan dönmek eksik kalırdı.
                state = checkpoint.parent / "durum.json"
                if state.is_file() and Snapshot.model_validate_json(state.read_text(encoding="utf-8")).dirty:
                    raise DawError("Bu revizyon hiç kaydedilmemişti; dosyası yok. Kaydedilmiş bir revizyon seç.")
                raise DawError(f"FL Studio açık projeyi komutla değiştiremiyor. Hazırlanan kopyayı FL'de aç: "
                               f"{self._copy_out(checkpoint)}")
            try:
                want = Snapshot.model_validate_json((checkpoint.parent / "durum.json").read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                raise DawError(f"Kopyanın durum kaydı okunamadı: {e}") from e
            now = self.snapshot()
            if self._open != checkpoint.name:
                raise DawError(f"FL Studio'da başka bir proje açık. Kopya: {checkpoint}")
            changed = ops.mismatches(expected, now, exact=True) if expected else []
            if changed:
                raise DawError("Proje bu sırada elle değiştirildi; geri alma yapılmadı: " + "; ".join(changed[:3]))
            if len(now.channels) != len(want.channels) + self._loaded or len(now.mixer) != len(want.mixer):
                raise DawError(f"Kanal ya da mixer sayısı değişmiş. Kopyayı FL Studio'da aç: {checkpoint}")
            for pattern, channel, notes, written in reversed(self._undo[:]):
                live = _digest(self._export(pattern, channel))
                if live != _digest(notes):
                    if live != written:  # yazdığımız doğrulanamadıysa da kullanıcının notası olabilir
                        raise DawError(f"Pattern {pattern} notaları bizim yazdığımız gibi değil; geri alma yapılmadı.")
                    self._replace(pattern, channel, notes, expect=written, remember=False)
                self._undo.pop()

            def differs(a: Any, b: Any) -> bool:  # okuma yuvarlaması kadar farkı biz yazmadık
                return bool(ops.mismatches(a, b, exact=True))
            if differs(now.tempo_bpm, want.tempo_bpm):
                self._call("transport.setTempo", bpm=want.tempo_bpm)
            for a, b in zip(now.channels, want.channels):
                for field, action, arg in (("volume", "channels.setVolume", "volume"), ("pan", "channels.setPan", "pan"),
                                           ("muted", "channels.mute", "muted"), ("name", "channels.setName", "name"),
                                           ("mixer_track", "channels.routeToMixer", "mixer_track")):
                    if differs(getattr(a, field), getattr(b, field)):
                        self._call(action, index=b.index, **{arg: getattr(b, field)})
            for a, b in zip(now.mixer, want.mixer):
                for field, action, arg in (("volume_db", "mixer.setVolumeDb", "db"), ("pan", "mixer.setPan", "pan"),
                                           ("muted", "mixer.mute", "muted"), ("name", "mixer.setName", "name")):
                    if differs(getattr(a, field), getattr(b, field)):
                        self._call(action, track=b.index, **{arg: getattr(b, field)})
            added = [f"{a.name}: {', '.join((Counter(a.plugins) - Counter(b.plugins)).elements())}"
                     for a, b in zip(now.mixer, want.mixer) if Counter(a.plugins) - Counter(b.plugins)]
            if added:
                raise DawError("Eklenen efekt komutla kaldırılamıyor, elle kaldır: " + "; ".join(added) + ".")
            left = [f"ses kanalı {c.name}" for c in now.channels[len(want.channels):]]
            left += [f"boş pattern {p.index} ({p.name})" for p in now.patterns if p.index in self._created]
            if left:
                raise DawError("Kalan her şey geri alındı. Eklenenler komutla silinemiyor, elle sil: "
                               + ", ".join(left) + ".")

    def _copy_out(self, checkpoint: Path) -> Path:
        """Arşiv kopyası düzenlenmesin diye projenin yanına yeni bir dosya koyar; üzerine yazmaz."""
        src = self._project_path()
        folder = src.parent if src else checkpoint.parent
        for n in range(1, 1000):
            out = folder / f"{checkpoint.stem} (geri yükleme {n}).flp"
            try:
                with open(out, "xb") as f:
                    f.write(checkpoint.read_bytes())
                return out
            except FileExistsError:
                continue
        raise DawError("Geri yükleme kopyası için boş ad bulunamadı.")

    # --- ses kaydı ve dosya kopyası -------------------------------------------
    def capture(self, target: Path, seconds: float, start_bar: int | None) -> float:
        record = self.recorder
        if not record:
            from fl_studio_mcp.win_process_loopback import capture_windows_process_loopback as record

        def take() -> None:
            try:
                r = record(seconds, target)
            except (OSError, RuntimeError, ValueError) as e:
                raise DawError(f"FL Studio'nun sesi kaydedilemedi: {e}") from e
            if r.get("silent_capture"):
                target.unlink(missing_ok=True)
                raise DawError("Kayıtta ses yok. FL Studio'nun ses çıkışını ve seçtiğin ölçüyü kontrol et.")
        with self._lock:
            self._same_project()
            was = self._call("transport.status")
            if was.get("is_recording"):
                raise DawError("FL Studio kayıt yapıyor; bitince yeniden dene.")
            if was.get("is_playing"):  # kullanıcı çalıyor: elinden alma, o anı kaydet
                take()
                return self._bar_of(was)
            started = False
            try:
                self._call("transport.setLoopMode", mode="song")
                self._call("transport.setPosition", position=(start_bar or 1), unit="bars")
                time.sleep(0.2)
                at = self._bar_of(self._call("transport.status"))
                started = True  # yanıt gelmese de çalmaya başlamış olabilir
                self._call("transport.start")
                take()
                return at
            finally:
                if started and self._call("transport.status").get("is_playing"):
                    self._call("transport.stop")
                if was.get("loop_mode") in ("song", "pattern"):
                    self._call("transport.setLoopMode", mode=was["loop_mode"])

    @staticmethod
    def _bar_of(status: dict) -> float:
        return round((status.get("position_ticks") or 0) / 384 + 1, 2)  # 96 ppq, 4/4

    def layout(self) -> dict | None:
        path = self._project_path()
        try:
            return flp_file.layout(path) if path else None
        except DawError:
            return None

    def prepare(self, operations: list[Operation], expected: Snapshot, dry_run: bool = False) -> Path:
        with self._lock:
            snap = self.snapshot()
            if not snap.path:
                raise DawError(NO_FILE)
            if snap.path != expected.path or ops.mismatches(expected, snap, exact=True):
                raise DawError("Proje değişti ya da başka bir proje açıldı.")
            if snap.dirty:
                raise DawDirty("Diziliş kayıtlı dosyanın kopyasında yapılır, ama projede kaydedilmemiş "
                               "değişiklik var. Son hâli beğendiysen \"beğendim\" yaz ya da Ctrl+S ile kaydet, sonra yeniden iste.")
            if not self.find_sample:
                raise DawError("Ses kütüphanesi bağlı değil.")
            src = Path(snap.path)
            stem = re.sub(r" \(Auralith \d+\)$", "", src.stem)
            out = next(p for n in range(1, 10_000)
                       if not (p := src.with_name(f"{stem} (Auralith {n}).flp")).exists())
            flp_file.prepare(src, out, operations, len(snap.channels), self.find_sample, dry_run=dry_run)
            return out

    def render(self, target: Path, timeout: float) -> Path:
        raise DawError("FL Studio açıkken render alınamıyor. WAV olarak dışa aktarıp panelden ekle.")
