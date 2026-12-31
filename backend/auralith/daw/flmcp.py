"""Gerçek FL Studio adaptörü (flmcp-studio 2.0.0 köprüsü, MIT).

Paketin MCP sunucusu ve araçları kullanılmaz; yalnız dosya tabanlı köprü istemcisi ve
nota betiği tetikleyicisi çağrılır. Köprü FL içinde sabit bir işlem listesi çalıştırır.

FL'nin API sınırları yüzünden:
- Açık proje yalnız kullanıcı sonucu beğenince kaydedilir. Kontrol noktası diskteki son kaydın
  kopyası ve canlı alanların okunmuş hâlidir; kaydedilmemiş değişiklikler kopyada yoktur.
- Ses, FL'nin tarayıcısı üzerinden açık projeye eklenir (browser.py).
- Playlist'e klip konamaz: proje yedeklenip kaydedilir, diziliş dosyaya yazılır (flp_file.py) ve FL projeyi
  yeniden yükler.
- Geri dönüş, bu oturumda değiştirdiğimiz alanları eski değerlerine yazar; oturum dışındaki revizyonda dosyanın
  kopyası yerine konup proje yeniden yüklenir. Gateway sonucu geri okuyarak doğrular.
"""
from __future__ import annotations

import ctypes
import difflib
import glob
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

from ..core.contracts import (CAPABILITY_NAMES, Capability, ChannelState, MixerTrackState, Note, Operation,
                              PatternState, Snapshot, Support, new_id)
from ..library import fl_paths
from ..library.plugins import vendor_of
from ..library.stock_params import STOCK_PARAMS
from . import browser, flp_file, ops
from .base import DawDisconnected, DawError, DawRefused

OK, PART, NO = Support.SUPPORTED, Support.PARTIAL, Support.UNSUPPORTED
SAMPLER = Path("Data/Patches/Plugin database/Generators/Sampler/Sampler.fst")
NOTE_EXTRA = ("velocity", "pan", "release", "fcut", "fres", "color", "pitchofs", "slide", "porta", "muted")
LOST = re.compile(r"unavailable|status unknown|timed out|no response", re.I)
STATE = "durum.json"  # kopyanın yanındaki durum kaydı; dosyası bilinmeyen projede kopyanın kendisi
NO_FILE = ("Açık projenin dosyası belirlenemedi; FL Studio yalnız adını bildiriyor. Projeyi Ctrl+S ile kaydet, sonra "
           "klasörünü buraya yaz. Örnek: proje yolu D:\\Müzik\\Projem")
READS = {"project.metadata", "mixer.snapshot", "channels.all", "patterns.list", "transport.status", "plugins.params",
         "plugins.name", "plugins.getParam", "project.undoHistory", "project.changedFlag"}
REOPEN_WAIT = 60  # saniye
CAPS: dict[str, tuple[Support, str, str]] = {
    "project.read": (PART, "Kanal, mixer ve pattern listesi okunur", "Notalar ve playlist yalnız kayıtlı dosyadan okunur"),
    "tempo.write": (OK, "Geri okunur", ""),
    "transport": (PART, "Yalnız kayıt için çalar ve durdurur", "FL Studio'dan çal"),
    "pianoroll.write": (PART, "Nota betiğiyle; yazılan notalar geri okunur", "FL penceresi açık olmalı"),
    "pianoroll.read": (PART, "Yalnız yazma sırasında hedef kanal okunur", ""),
    "pattern.write": (PART, "Yeni pattern adlandırılır; FL API'si pattern silemez", "Elle sil"),
    "playlist.write": (PART, "Yedeklenen proje dosyasına yazılır; FL projeyi yeniden yükler", "Playlist'e elle diz"),
    "channel.write": (OK, "Geri okunur", ""),
    "mixer.write": (OK, "Geri okunur", ""),
    "mixer.routing": (OK, "Kanal → mixer ataması geri okunur", ""),
    "plugin.read": (PART, "Efekt ve enstrümanların adları ve ayarları", ""),
    "plugin.write": (OK, "Ayar pluginin gösterdiği birimle yazılır ve geri okunur", ""),
    "plugin.load": (PART, "Efekt ilk boş yuvaya eklenir, yuva geri okunur", "FL'nin geri alma geçmişiyle kaldırılır"),
    "sample.load": (PART, "FL'nin tarayıcısından açık projeye eklenir ve geri okunur", "Sesi Channel Rack'e sürükle"),
    "audio.capture": (OK, "Windows, yalnız FL Studio'nun sesini kaydeder", "WAV olarak dışa aktar"),
    "render": (NO, "FL açıkken komutla render alınamıyor", "WAV dışa aktarıp panelden ekle"),
    "checkpoint": (PART, "Son kaydedilen .flp'nin kopyası ve canlı alanlar", "Kaydedilmemiş değişiklik kopyada yok"),
    "restore": (PART, "Değişen alanlar geri yazılır; eski revizyon için proje yeniden yüklenir", "Kopyayı FL'de elle aç"),
    "manual_change_detection": (PART, "Notalar ve playlist dışındaki değişiklikler görülür", ""),
}
assert set(CAPS) == set(CAPABILITY_NAMES)


UNSAVED = "Kaydedilmemiş proje"  # hiç kaydedilmemiş projede pencere başlığında dosya adı yoktur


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
    return (found or [UNSAVED])[0] if len(windows) == 1 else None


def fl_process() -> int | None:
    """Açık FL Studio'nun süreç numarası: FL kapanıp açıldıysa önceki oturumun adımları geri alınamaz."""
    if os.name != "nt":
        return None
    pid = ctypes.c_ulong()
    find = ctypes.windll.user32.FindWindowW
    find.restype = ctypes.c_void_p
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(find("TFruityLoopsMainForm", None)), ctypes.byref(pid))
    return pid.value or None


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


def nearby_projects(name: str) -> list[Path]:
    """Yeni kaydedilen proje, FL kapanana kadar son açılanlar listesine girmez: son projelerin çevresine bakılır."""
    if os.name != "nt":
        return []
    import winreg
    roots: list[Path] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Image-Line") as k:
            newest = max((winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])
                          if re.fullmatch(r"FL Studio \d+", winreg.EnumKey(k, i))), key=lambda v: int(v.split()[-1]))
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Image-Line\{newest}\MRU") as k:
            roots = [Path(str(winreg.EnumValue(k, i)[1])).parent for i in range(min(3, winreg.QueryInfoKey(k)[1]))]
    except (OSError, ValueError):
        return []
    hits: dict[str, Path] = {}
    for root in roots:
        for deep in ("", "*/", "*/*/"):
            try:
                hits |= {os.path.normcase(f): f for f in root.glob(deep + glob.escape(name)) if f.is_file()}
            except OSError:
                continue
    return list(hits.values())


def _amount(text: str) -> tuple[float, str] | None:
    """'2.5 kHz' -> (2500, 'hz'); sayı yoksa None."""
    m = re.fullmatch(r"\s*([-+]?\d+(?:[.,]\d+)?)\s*(k?)\s*([a-z%]*)\s*", text.replace("−", "-"), re.I)
    return (float(m[1].replace(",", ".")) * (1000 if m[2] else 1), m[3].casefold()) if m else None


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


def _swap(path: Path, content: bytes) -> None:
    """Dosyayı tek adımda değiştirir; yarım yazılmış proje kalmaz."""
    tmp = path.with_name(f".{path.name}.auralith")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def relaunch(path: Path, changed: Callable[[], Any]) -> dict:
    """FL'yi, kaydedilmemiş değişiklik ve açık soru penceresi yoksa kapatıp aynı projeyle açar (FL 26.2.3'te ~8 sn)."""
    from fl_studio_mcp import fl_windows
    return fl_windows.relaunch_fl_project_safely(path, allow_restart=True, wait_close_sec=30, confirm_relaunch_sec=90,
                                                 changed_flag_fn=changed)


def _trace(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


def _pick_param(names: list[str], plugin: str, name: str) -> int:
    low = [n.casefold().strip() for n in names]
    if name.casefold().strip() in low:
        return low.index(name.casefold().strip())
    near = difflib.get_close_matches(name.casefold(), low, 5, 0.4)
    raise DawError(f"{plugin} pluginde '{name}' ayarı yok. Yakın adlar: {', '.join(names[low.index(n)] for n in near) or 'yok'}.")


def _clamp(v: Any, low: float, high: float, default: float) -> float:
    if not isinstance(v, int | float) or math.isnan(v):
        return default
    return min(high, max(low, float(v)))


def _count_from_the_end() -> None:
    """Köprü paketinin menü tuşlarını düzeltir; paket değişirse sessizce eski davranışa dönülmez."""
    from fl_studio_mcp import fl_windows
    post = fl_windows._post_keys
    if not hasattr(post, "auralith"):
        def steady(user32: Any, hwnd: int, keys: Any) -> None:
            post(user32, hwnd, browser.from_the_end(list(keys)))
        steady.auralith = True  # type: ignore[attr-defined]
        fl_windows._post_keys = steady


class FlMcpDaw:
    name = "flmcp"
    pause = 0.6  # iki geri alma arası; FL'yi art arda komutla yorma

    def __init__(self, project_file: Path | None = None, client: Any = None, piano_roll: Any = None,
                 window_name=window_project_name, find=find_projects, fl_dir: Path | None = None,
                 roll_visible: Callable[[], bool] = piano_roll_visible, recorder: Any = None,
                 relaunch: Callable[..., dict] = relaunch):
        self.process: Callable[[], int | None] = fl_process if client is None else lambda: None
        self._pid: int | None = None
        if client is None:
            try:
                from fl_studio_mcp import file_bridge
                from fl_studio_mcp.bridge_client import BridgeClient
            except ImportError as e:
                raise RuntimeError("FL köprüsü kurulu değil: uv sync --extra fl") from e
            client, piano_roll = BridgeClient(timeout=10), file_bridge.stage_and_run
            _count_from_the_end()
        self.client, self.piano_roll = client, piano_roll
        self.project_file, self.window_name, self.find = project_file, window_name, find
        self.nearby: Callable[[str], list[Path]] = nearby_projects if find is find_projects else lambda name: []
        self._path: Path | None = None  # son okumada bulunan proje dosyası
        self._proven: tuple[Path, Path | None] | None = None  # içeriği canlı projeyle eşleşmiş dosya, o anki ayar
        self._live: list[str] = []  # kanıtlanan projenin son okunan kanal adları
        self._looks: dict[Path, tuple] = {}  # dosya -> (izi, kanal adları, tempo)
        self._searched: tuple[Any, float] = (None, 0.0)
        self.seen_before: Callable[[], list[Path]] = lambda: []  # önceki oturumlarda içeriği kanıtlananlar (Services bağlar)
        self.roll_visible, self.relaunch, self.reload = roll_visible, relaunch, self._reload
        # Bu oturumda yaptığımız ve alan alan geri yazılamayan adımlar, sırayla:
        # [notes, pattern, kanal, eski notalar, yazdığımızın özeti] | [pattern, no] | [channel] | [effect]
        # | [param, kanal, yuva, ayar no, eski değer, yazdığımız değer]
        self._steps: list[list] = []
        self._marks: dict[Path, int] = {}  # kopya -> o anki adım sayısı
        self._history: Any = None  # son adımımızdan sonra FL'nin geri alma geçmişi
        self._shown: dict[tuple[int, str], str] = {}  # eklediğimiz efektin FL'deki adı
        self._kept: Path | None = None  # geri alma geçmişinin dosyası
        self._names: dict[str, list[str]] = {}  # plugin -> ayar adları
        self.fl_dir = fl_dir or fl_paths.install_dir()
        self.find_effect: Callable[[str, str], Path | None] = lambda name, record: None  # ad, kayıt -> .fst (Services bağlar)
        self.find_sample: Callable[[str], Path] | None = None  # kimlik -> ses dosyası (Services bağlar)
        self.recorder = recorder
        self.loader: Any = None  # ses kanalı ekleyici; ilk kullanımda açılır
        self.held: Any = None  # tek yazar kilidi (services.make_daw)
        self._open: str | None = None  # son okunan projenin dosya adı
        self._base: Path | None = None  # son kopya
        self._copied: tuple[str, int, int] | None = None  # _base'in alındığı dosyanın izi
        self._lock = threading.RLock()
        self._probed = (float("-inf"), False)

    def remember(self, file: Path) -> None:
        """Geri alma geçmişini dosyada tutar: Auralith yeniden açılınca, FL hâlâ aynı oturumdaysa geri alınabilsin."""
        self._kept = file
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
            if d["fl"] and d["fl"] == self.process():
                shown = {(int(track), name): seen for track, name, seen in d["shown"]}
                marks = {Path(k): int(v) for k, v in d["marks"].items()}
                self._steps, self._marks, self._shown = list(d["steps"]), marks, shown
                self._history, self._pid = d["history"], d["fl"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # geçmiş yoksa kaydedilmiş kopyalardan dönülür

    def _keep(self) -> None:
        if not self._kept:
            return
        try:
            tmp = self._kept.with_suffix(".tmp")
            tmp.write_text(json.dumps({
                "fl": self._pid, "steps": self._steps, "marks": {str(k): v for k, v in self._marks.items()},
                "shown": [[*k, v] for k, v in self._shown.items()], "history": self._history}), encoding="utf-8")
            os.replace(tmp, self._kept)
        except (OSError, TypeError, ValueError):
            self._kept.unlink(missing_ok=True)  # yarım geçmişle geri dönülmesin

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
            if (pid := self.process()) != self._pid:
                if self._pid:
                    self._forget()
                self._pid = pid
            meta = self._call("project.metadata")
            mix = self._call("mixer.snapshot")
            chans = self._call("channels.all")["channels"]
            pats = self._call("patterns.list")["patterns"]
            last = self._call("project.metadata")  # okuma sürerken değişen ya da kirlenen proje temiz sayılmasın
            if self.window_name() != self._open:
                raise DawError("Okuma sırasında başka bir proje açıldı.")
            dirty = any(m.get("has_unsaved_changes") is not False for m in (meta, last))
            path = self._path = self._project_path([c["name"] or "" for c in chans], meta["tempo"], dirty)
        return Snapshot(
            title=path.stem if path else (self._open or ""), path=str(path) if path else None,
            dirty=dirty, tempo_bpm=round(meta["tempo"], 3),
            channels=[ChannelState(index=c["index"], name=c["name"] or "", volume=_clamp(c["volume"], 0, 1, 0),
                                   pan=_clamp(c["pan"], -1, 1, 0), muted=bool(c["is_muted"]),
                                   mixer_track=max(0, c["fx_track"] or 0)) for c in chans],
            mixer=[MixerTrackState(index=t["index"], name=t["name"] or "",
                                   volume_db=_clamp(t["volume_db"], -120, 6, -120), pan=_clamp(t["pan"], -1, 1, 0),
                                   muted=bool(t["is_muted"]), routes_to=t.get("sends") or [],
                                   plugins=[str(x.get("name") or "?") for x in t.get("slots") or []
                                            if isinstance(x, dict)]) for t in mix["tracks"]],
            patterns=[PatternState(index=p["index"], name=p["name"] or "", notes=None) for p in pats])

    def _look(self, path: Path) -> tuple[list[str], float] | None:
        """Kayıtlı dosyanın kanal adları ve temposu; dosya değişmedikçe yeniden okunmaz."""
        try:
            st = path.stat()
            at = st.st_mtime_ns, st.st_size
            if self._looks.get(path, (None,))[0] != at:
                self._looks[path] = (at, flp_file.look(path))
            return self._looks[path][1]
        except (OSError, DawError):
            return None

    def _project_path(self, channels: list[str], tempo: float, dirty: bool) -> Path | None:
        """Açık proje dosyası. FL yalnız adını bildirir; aynı adlı dosyalardan içeriği canlı projeye uyan seçilir.

        Kesin olmayan durumda tahmin edilmez: yanlış dosya yedeklenir ya da değiştirilirdi."""
        name = self.window_name()
        if not name or name == UNSAVED:
            return None

        def usable(f: Path | None) -> bool:
            return bool(f and f.name.casefold() == name.casefold() and f.is_file())
        known = self._proven[0] if self._proven and self._proven[1] == self.project_file else None
        told = [f for f in (known, self.project_file) if usable(f)]
        past = [f for f in self.seen_before() if usable(f)]
        hits = {os.path.normcase(f): f for f in [*self.find(name), *past, *told]}

        def fits(f: Path) -> bool:
            seen = self._look(f)
            return bool(seen) and seen[0] == channels and (dirty or abs(seen[1] - tempo) < 0.01)
        same = [f for f in hits.values() if fits(f)]
        if not same and (self._searched[0] != (name, channels) or time.monotonic() - self._searched[1] > 60):
            same = [f for f in self.nearby(name) if fits(f)]
            self._searched = ((name, channels), time.monotonic())
        found = same[0] if len(same) == 1 else next((f for f in told if f in same), None)
        if found:
            self._proven, self._live = (found, self.project_file), channels
            return found
        if same:
            return None
        if len(hits) == 1 and self._look(only := next(iter(hits.values()))) is None:
            return only  # içeriği okunamayan tek dosya
        if not dirty:
            return None
        # kaydedilmemiş değişiklik: bu oturumda kanıtlanan ya da yalnız kanal eklenmiş, tek olası dosya
        if usable(known) and (set(self._live) & set(channels) or len(self._live) == len(channels)):
            self._live = channels
            return known
        near = [f for f in hits.values() if (seen := self._look(f)) and seen[0] and set(seen[0]) <= set(channels)]
        return near[0] if len(near) == 1 and (len(hits) == 1 or near[0] in (*told, *past)) else None

    def no_file(self) -> str:
        """Değişiklik için gereken proje dosyası bilinmiyorsa kullanıcıya söylenecek söz."""
        return "" if self._path or self.snapshot().path else NO_FILE

    def _forget(self) -> None:
        self._steps.clear()  # FL'nin geri alma geçmişi de sıfırlandı; eski hâle dosyadan dönülür
        self._marks.clear()
        self._shown.clear()
        self._history = self._base = self._copied = None
        self._keep()

    def _same_project(self) -> None:
        name = self.window_name()
        if not name or name != self._open:
            raise DawError("Açık proje doğrulanamadı: tek FL Studio penceresi ve aynı proje açık olmalı.")

    # --- yazma ------------------------------------------------------------
    def apply(self, op: Operation, notes: str | None = None) -> str | None:
        with self._lock:
            self._same_project()
            before = len(self._steps)
            try:
                return self._apply(op, notes)
            finally:
                if len(self._steps) > before:
                    try:
                        self._history = self._call("project.undoHistory")
                    except DawError:
                        self._history = None
                    self._keep()

    def _apply(self, op: Operation, notes: str | None) -> str | None:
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
                self._steps.append(["pattern", op.pattern])
            case "write_notes":
                if notes is None and ["pattern", op.pattern] in self._steps:
                    notes = _digest([])  # yeni pattern hâlâ boş olmalı
                return self._write_notes(op.pattern, op.channel, op.notes, notes)
            case "load_effect":
                return self._load_effect(op.track, op.plugin, op.preset)
            case "add_sample_channel" | "load_instrument":
                self._add_channel(op)
            case "set_plugin_param":
                self._set_param(op)
            case _:
                raise DawError(f"Tanınmayan işlem: {op.type}")
        return None

    def playing(self) -> bool:
        return bool(self._call("transport.status").get("is_playing"))

    def busy(self) -> str:
        self.loader = self.loader or browser.ChannelLoader(self._call, fl_paths.user_dir())
        return self.loader.busy()

    def stage(self, operations: list[Operation]) -> None:
        """Yazma başlamadan kanal eklemenin mümkün olduğunu doğrular."""
        new = [op for op in operations if op.type in ("add_sample_channel", "load_instrument")]
        if not new:
            return
        with self._lock:
            self._same_project()
            for op in new:
                self._channel_preset(op)
            self.loader = self.loader or browser.ChannelLoader(self._call, fl_paths.user_dir())
            self.loader.ready()

    def _channel_preset(self, op: Any) -> bytes:
        if op.type == "load_instrument":
            preset = self.find_effect(op.plugin, op.preset)
            if not preset or not preset.is_file():
                raise DawError(f"'{op.plugin}' FL'nin plugin veritabanında yok ya da kaydı plandan sonra değişti. Yeniden iste.")
            return preset.read_bytes()
        template = self.fl_dir / SAMPLER if self.fl_dir else None
        sample = self.find_sample(op.sample) if self.find_sample else None
        if not template or not template.is_file() or not sample or not sample.is_file():
            raise DawError("Seçilen ses ya da FL Studio'nun Sampler kaydı diskte yok.")
        return browser.sampler(template.read_bytes(), sample, op.channel, op.cut_self)

    def _add_channel(self, op: Any) -> None:
        if not self.loader:
            raise DawError("Kanal hazırlanmadı; yeniden iste.")
        if len(self._call("channels.all")["channels"]) != op.channel:
            raise DawError("Kanal sayısı bu sırada değişti; kanal eklenmedi.")
        self.loader.load(self._channel_preset(op))
        self._steps.append(["channel"])
        self._call("channels.setName", index=op.channel, name=op.name)
        self._call("channels.routeToMixer", index=op.channel, mixer_track=op.mixer_track)
        if op.type == "load_instrument":
            shown = str(self._call("plugins.name", index=op.channel, slot=-1).get("name"))
            if not ops.shown_as(op.plugin, shown):
                raise DawError(f"FL '{op.plugin}' yerine '{shown}' yükledi.")

    # --- plugin ayarları ----------------------------------------------------
    def _params(self, index: int, slot: int, limit: int) -> list[dict]:
        out: list[dict] = []
        while len(out) < limit:
            r = self._call("plugins.params", index=index, slot=slot, offset=len(out), limit=min(128, limit - len(out)))
            out += r["params"]
            if not r["params"] or len(out) >= r["total"]:
                break
        return out

    def _locate(self, op: Any) -> tuple[int, int, str]:
        if op.channel is not None:
            shown = str(self._call("plugins.name", index=op.channel, slot=-1).get("name"))
            if not ops.shown_as(op.plugin, shown):
                raise DawError(f"Kanal {op.channel} üzerinde '{op.plugin}' yok.")
            return op.channel, -1, shown
        track = next((t for t in self._call("mixer.snapshot")["tracks"] if t["index"] == op.track), {})
        slots = [s for s in track.get("slots") or [] if isinstance(s, dict)]
        name = self._shown.get((op.track, op.plugin.casefold()), op.plugin)
        hits = [s for s in slots if str(s.get("name")).casefold() == name.casefold()] or \
            [s for s in slots if ops.shown_as(op.plugin, str(s.get("name")))]
        if not hits:
            raise DawError(f"Mixer {op.track} kanalında '{op.plugin}' takılı değil.")
        return op.track, hits[-1]["slot"], str(hits[-1]["name"])  # aynısından iki tane varsa sonuncusu

    def _param(self, index: int, slot: int, plugin: str, name: str) -> int:
        if plugin not in self._names:
            self._names[plugin] = [str(p.get("name") or "") for p in self._params(index, slot, 1024)]
        return _pick_param(self._names[plugin], plugin, name)

    def check(self, operations: list[Operation]) -> dict[int, str]:
        """Ayar adlarını plan aşamasında doğrular; şu anki değerleri işlem sırasına göre döndürür."""
        out: dict[int, str] = {}
        added: set[tuple[str, int, str]] = set()
        with self._lock:
            for n, op in enumerate(operations):
                if op.type == "load_effect":
                    added.add(("track", op.track, op.plugin.casefold()))
                elif op.type == "load_instrument":
                    added.add(("channel", op.channel, op.plugin.casefold()))
                elif op.type == "set_plugin_param":
                    where = ("track", op.track) if op.track is not None else ("channel", op.channel)
                    if (*where, op.plugin.casefold()) in added:
                        known = next((list(v) for k, v in STOCK_PARAMS.items() if k.casefold() == op.plugin.casefold()), None) \
                            or self._names.get(op.plugin)
                        if not known:
                            raise DawError(f"'{op.plugin}' ayarlarının adları eklenmeden bilinemiyor; bu planda yalnız ekle, "
                                           "ayarını sonraki mesajda yap.")
                        _pick_param(known, op.plugin, op.param)
                        continue
                    index, slot, plugin = self._locate(op)
                    pid = self._param(index, slot, plugin, op.param)
                    out[n] = str(self._call("plugins.getParam", index=index, slot=slot, param=pid).get("value_string") or "")
        return out

    def _seek(self, at: dict, target: str) -> dict | None:
        """Bir ucunda "Off" gibi yazı olan ayarda sayısal değeri arar; yazılı uç, sayıların altında ya da üstünde kalır."""
        want, last = _amount(target), None
        if want is None:
            return None

        def read(v: float) -> tuple[float | None, dict]:
            r = self._call("plugins.setParam", value=v, **at)
            got = _amount(str(r.get("value_string") or ""))
            return (got[0] if got and got[1] == want[1] else None), r
        low, middle, high = read(0.0)[0], read(0.5)[0], read(1.0)[0]
        if middle is None or low is None and high is None:
            return None
        rising = middle < high if high is not None else low < middle  # type: ignore[operator]
        lo, hi = 0.0, 1.0
        for _ in range(16):
            mid = (lo + hi) / 2
            got, last = read(mid)
            if got is not None and abs(got - want[0]) <= max(abs(want[0]) * 0.02, 0.05):
                return {**last, "value": mid, "verified": True}
            if got is None:  # yazılı uca düştük
                below = low is None
            else:
                below = (got < want[0]) == rising
            lo, hi = (mid, hi) if below else (lo, mid)
        return None

    def _set_param(self, op: Any) -> None:
        index, slot, plugin = self._locate(op)
        pid = self._param(index, slot, plugin, op.param)
        at = {"index": index, "slot": slot, "param": pid}
        old = self._call("plugins.getParam", **at)["value"]
        step = ["param", index, slot, pid, old, None]
        self._steps.append(step)
        if re.search(r"\d", op.value):
            try:
                r = self._call("plugins.setParamValue", target=op.value, **at)
            except DawDisconnected:
                raise
            except DawError as e:  # köprü, ucu sayı olmayan ayarı ("Off"-3000Hz) aramaz ve eski değere döner
                r = self._seek(at, op.value)
                if not r:
                    self._call("plugins.setParam", value=old, **at)
                    raise DawRefused(f"{plugin} / {op.param} '{op.value}' yapılamadı.") from e
            if not r.get("verified"):
                self._call("plugins.setParam", value=old, **at)
                raise DawRefused(f"{plugin} / {op.param} '{op.value}' olamıyor; aralığı {' ile '.join(map(str, r.get('range') or []))}.")
        else:  # "Low shelf", "Off" gibi seçenekler: az sayıda konum denenir
            seen = []
            for i in range(17):
                r = self._call("plugins.setParam", value=i / 16, **at)
                seen.append(str(r.get("value_string") or ""))
                if seen[-1].casefold() == op.value.strip().casefold():
                    break
            else:
                self._call("plugins.setParam", value=old, **at)
                raise DawRefused(f"{plugin} / {op.param} için '{op.value}' seçeneği yok: {', '.join(dict.fromkeys(seen))[:300]}.")
        for _ in range(10):  # FL yeni değeri bir sonraki döngüde bildirir
            time.sleep(0.05)
            now = self._call("plugins.getParam", **at)
            if now["value"] != old or abs(r["value"] - old) < 1e-4:
                break
        step[5] = now["value"]
        if str(now.get("value_string")) != str(r.get("value_string")):
            raise DawError(f"{plugin} / {op.param} geri okunamadı: {now.get('value_string')}.")

    def plugin_state(self) -> dict[str, dict[str, str]]:
        """Modele giden özet: takılı pluginlerin ayarları. Okunamayan plugin atlanır."""
        out: dict[str, dict[str, str]] = {}
        with self._lock:
            try:
                places = [(t["index"], s["slot"], f"mixer {t['index']}: {s.get('name')}")
                          for t in self._call("mixer.snapshot")["tracks"] for s in t.get("slots") or []
                          if isinstance(s, dict) and s.get("name")]
                places += [(c["index"], -1, f"kanal {c['index']}: {c['name']}")
                           for c in self._call("channels.all")["channels"] if c.get("type") == 2]
                for index, slot, label in places[:16]:
                    try:
                        rows = self._params(index, slot, 60)
                        if slot < 0:
                            label += f" ({self._call('plugins.name', index=index, slot=-1).get('name')})"
                    except DawDisconnected:
                        raise
                    except DawError:
                        continue
                    seen: dict[str, str] = {}
                    for p in rows:
                        if p.get("name") and p.get("value_string") and not p["name"].startswith("MIDI CC"):
                            seen.setdefault(str(p["name"]), str(p["value_string"]))
                    out[label] = dict(list(seen.items())[:45])
            except DawError:
                pass
        return out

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
        self._steps.append(["effect"])
        self._shown[(track, name.casefold())] = shown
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

            def waiting() -> bool:
                try:
                    return _trace(Path(snap.path)) == before or \
                        self._call("project.metadata").get("has_unsaved_changes") is not False
                except FileNotFoundError:
                    return True  # FL kaydederken eski dosyayı önce Backup klasörüne taşır
            while waiting():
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
            entry = ["notes", pattern, channel, old, None]
            if remember:
                self._steps.append(entry)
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
            entry[4] = _digest(actual)  # yalnız doğrulanan yazım geri alınabilir; fark kullanıcının notası olabilir
            return entry[4]
        finally:
            self._select(selected)  # seçim değişirse boş pattern listeden düşer ve elle değişiklik sanılır

    # --- kontrol noktası ----------------------------------------------------
    def checkpoint(self, target: Path, expected: Snapshot) -> Path:
        with self._lock:
            snap = self.snapshot()
            if ops.other_project(snap, expected) or ops.mismatches(expected, snap, exact=True):
                raise DawError("Proje değişti ya da başka bir proje açıldı.")
            state = target / STATE
            if not snap.path:  # dosya yok ya da bilinmiyor: geri dönüş bu oturumdaki adımlarla yapılır
                state.write_text(snap.model_dump_json(), encoding="utf-8")
                self._marks[state.resolve()] = len(self._steps)
                self._keep()
                return state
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
            state.write_text(snap.model_dump_json(), encoding="utf-8")
            self._marks[out.resolve()] = len(self._steps)
            self._keep()
            self._base, self._copied = out, before
            return out

    def restore(self, checkpoint: Path, expected: Snapshot | None = None) -> None:
        checkpoint = checkpoint.resolve()  # Store Python'unda aynı kopya iki ayrı yolla gelebilir
        with self._lock:
            if checkpoint not in self._marks:
                state = checkpoint.parent / STATE
                if checkpoint.name == STATE:
                    raise DawError("O hâl hiç kaydedilmemişti ve o zamandan beri FL Studio ya da Auralith yeniden açıldı; "
                                   "geri dönülemiyor.")
                if state.is_file() and Snapshot.model_validate_json(state.read_text(encoding="utf-8")).dirty:
                    raise DawError("Bu revizyon hiç kaydedilmemişti; dosyası yok. Kaydedilmiş bir revizyon seç.")
                self._reopen(checkpoint.read_bytes())  # notalar okunamadığı için alan alan dönmek eksik kalırdı
                return
            try:
                want = Snapshot.model_validate_json((checkpoint.parent / STATE).read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                raise DawError(f"Kopyanın durum kaydı okunamadı: {e}") from e
            now = self.snapshot()
            if checkpoint.name != STATE and self._open != checkpoint.name:
                raise DawError(f"FL Studio'da başka bir proje açık. Kopya: {checkpoint}")
            changed = ops.mismatches(expected, now, exact=True) if expected else []
            if changed:
                raise DawError("Proje bu sırada elle değiştirildi; geri alma yapılmadı: " + "; ".join(changed[:3]))
            mark = self._marks[checkpoint]
            steps = self._steps[mark:]
            new = sum(x[0] == "channel" for x in steps)
            if len(now.channels) != len(want.channels) + new or len(now.mixer) != len(want.mixer):
                raise DawError(f"Kanal ya da mixer sayısı değişmiş. Kopyayı FL Studio'da aç: {checkpoint}")
            for _, index, slot, pid, old, wrote in [x for x in reversed(steps) if x[0] == "param"]:
                at = {"index": index, "slot": slot, "param": pid}
                live = self._call("plugins.getParam", **at)["value"]
                if wrote is not None and abs(live - wrote) > 1e-4 and abs(live - old) > 1e-4:
                    raise DawError("Bir plugin ayarı bu sırada elle değiştirildi; geri alma yapılmadı.")
                self._call("plugins.setParam", value=old, **at)
            loads = new + sum(x[0] == "effect" for x in steps)
            if loads:
                now = self._undo_loads(want, 3 * loads + 2 * sum(x[0] == "notes" for x in steps), expected is None)
            for _, pattern, channel, notes, written in [x for x in reversed(steps) if x[0] == "notes"]:
                if channel >= len(now.channels):
                    continue  # kanalıyla birlikte gitti
                live = _digest(self._export(pattern, channel))
                if live != _digest(notes):
                    if live != written:  # yazdığımız doğrulanamadıysa da kullanıcının notası olabilir
                        raise DawError(f"Pattern {pattern} notaları bizim yazdığımız gibi değil; geri alma yapılmadı.")
                    self._replace(pattern, channel, notes, expect=written, remember=False)
            for _, pattern in [x for x in steps if x[0] == "pattern"]:
                self._call("patterns.rename", index=pattern, name="")  # boş ve adsız pattern FL'nin listesinden düşer
            del self._steps[mark:]
            self._marks = {k: v for k, v in self._marks.items() if v <= mark}
            self._keep()
            now = self.snapshot()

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
            left = [f"{b.name} efekti {', '.join((Counter(a.plugins) - Counter(b.plugins)).elements())}"
                    for a, b in zip(now.mixer, want.mixer) if Counter(a.plugins) - Counter(b.plugins)]
            left += [f"ses kanalı {c.name}" for c in now.channels[len(want.channels):]]
            old = {p.index for p in want.patterns}
            left += [f"boş pattern {p.index} ({p.name})" for p in now.patterns if p.index not in old]
            if left and not want.dirty and now.path and checkpoint.name != STATE:  # FL'nin geçmişi yetmedi; o anki dosyada her şey vardı
                self.save()
                shutil.copyfile(now.path, checkpoint.parent / "geri-almadan-once.flp")
                self._reopen(checkpoint.read_bytes())
                return
            if left:
                raise DawError("Kalan her şey geri alındı. Şunları elle sil: " + ", ".join(left) + ".")

    def _undo_loads(self, want: Snapshot, limit: int, guard: bool) -> Snapshot:
        """Eklediğimiz kanal ve efektleri FL'nin geri alma geçmişiyle kaldırır. Her adımdan sonra proje okunur;
        hedefe varınca durulur, böylece kullanıcının daha eski düzenlemelerine geçilmez."""
        if guard and self._call("project.undoHistory") != self._history:
            raise DawError("Eklemeden sonra FL'de başka düzenlemeler yapılmış; onlar silinmesin diye geri alınmadı. "
                           "Eklenen kanal ya da efekti elle sil.")

        def fx(s: Snapshot) -> list[list[str]]:
            return [m.plugins for m in s.mixer]
        now = self.snapshot()
        for _ in range(limit):
            if len(now.channels) <= len(want.channels) and fx(now) == fx(want):
                break
            self._call("project.undo")
            time.sleep(self.pause)
            now = self.snapshot()
        return now

    # --- ses kaydı ve dosya kopyası -------------------------------------------
    def capture(self, target: Path, seconds: float, start_bar: int | None, pattern: int | None = None) -> float:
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
            if was.get("is_playing") and pattern:
                self.stop()
            elif was.get("is_playing"):  # kullanıcı çalıyor: elinden alma, o anı kaydet
                take()
                return self._bar_of(was)
            started = False
            shown = self._call("patterns.current").get("index") if pattern else None
            try:
                if pattern:
                    self._call("patterns.select", index=pattern)
                self._call("transport.setLoopMode", mode="pattern" if pattern else "song")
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
                if shown:
                    self._call("patterns.select", index=shown)

    def stop(self) -> None:
        self._call("transport.stop")
        time.sleep(0.3)
        if self._call("transport.status").get("is_playing"):
            raise DawError("FL Studio'da şarkı durdurulamadı.")

    @staticmethod
    def _bar_of(status: dict) -> float:
        return round((status.get("position_ticks") or 0) / 384 + 1, 2)  # 96 ppq, 4/4

    def layout(self) -> dict | None:
        path = self._path if self.window_name() == self._open else None
        try:
            return flp_file.layout(path) if path else None
        except DawError:
            return None

    def arrange(self, operations: list[Operation], expected: Snapshot, dry_run: bool = False) -> Snapshot | None:
        with self._lock:
            snap = self.snapshot()
            if not snap.path:
                raise DawError(NO_FILE)
            if ops.other_project(snap, expected) or ops.mismatches(expected, snap, exact=True):
                raise DawError("Proje değişti ya da başka bir proje açıldı.")
            if dry_run and snap.dirty:
                return None  # dosya eski; uygulamadan önce kaydedilir ve o zaman denetlenir
            if not self.find_sample:
                raise DawError("Ses kütüphanesi bağlı değil.")
            with tempfile.TemporaryDirectory(prefix="auralith-dizi-") as folder:
                out = Path(folder) / "dizi.flp"
                flp_file.prepare(Path(snap.path), out, operations, len(snap.channels), self.find_sample, dry_run=dry_run)
                return None if dry_run else self._reopen(out.read_bytes())

    def _reload(self, path: Path) -> bool:
        """FL'yi kapatmadan File menüsünden yeniden yükler (~2 sn). FL yüklemeyi bildirmez; menü, yükleme bitince kapanır.
        Çalma modu gibi bir işaret bırakılmaz: projeyi kaydedilmemiş yapıp FL'ye soru sordurabiliyor."""
        screen = browser.Screen()
        if not screen.reopen_recent():
            return False
        end, quiet = time.monotonic() + REOPEN_WAIT, 0
        while time.monotonic() < end:
            time.sleep(0.5)
            if screen.cancel_question():
                return False
            try:
                loaded = not screen.menus() and self.window_name() == path.name and \
                    self._call("project.metadata").get("has_unsaved_changes") is False
            except DawError:  # ağır proje yüklenirken köprü yanıt vermeyebilir
                loaded = False
            quiet = quiet + 1 if loaded else 0
            if quiet == 3:
                return True
        return False

    def _reopen(self, content: bytes) -> Snapshot:
        """Açık projenin dosyasını değiştirir ve FL'ye yeniden yükletir; menüden olmazsa FL kapatılıp açılır.

        Çağıran önce projeyi kaydeder ve yedekler. İkisi de olmazsa eski dosya yerine konur."""
        snap = self.snapshot()
        if not snap.path:
            raise DawError(NO_FILE)
        if snap.dirty:
            raise DawError("Projede kaydedilmemiş değişiklik var; kaybolmasın diye yeniden açılmadı. "
                           "Ctrl+S ile kaydet, sonra yeniden iste.")
        if self.playing():
            self.stop()
        path = Path(snap.path)
        old = path.read_bytes()
        _swap(path, content)
        try:
            r = {"ok": True} if self.reload(path) else \
                self.relaunch(path, lambda: self._call("project.changedFlag"))
        except (OSError, ValueError, RuntimeError) as e:
            r = {"error": str(e)}
        if not r.get("ok"):
            if self.window_name() == path.name:  # hâlâ açık: bellekteki proje eski dosyaya aittir
                _swap(path, old)
                raise DawError(f"FL Studio yeniden açılamadı ({r.get('error')}); proje dosyan eski hâlinde. "
                               "FL'de açık bir pencere ya da soru varsa kapatıp yeniden iste.")
            raise DawDisconnected(f"FL Studio kapandı ama yeniden açılamadı. Projeyi elle aç: {path.name}")
        self._forget()
        end = time.monotonic() + REOPEN_WAIT
        while True:
            try:
                now = self.snapshot()
                if now.path == snap.path:
                    return now
            except DawError:
                pass
            if time.monotonic() > end:
                raise DawDisconnected("FL Studio yeniden açıldı ama proje okunamadı. Ekranda bir soru varsa yanıtla.")
            time.sleep(1)

    def render(self, target: Path, timeout: float) -> Path:
        raise DawError("FL Studio açıkken render alınamıyor. WAV olarak dışa aktarıp panelden ekle.")
