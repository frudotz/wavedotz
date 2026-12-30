"""Sample dizini ve plugin envanterinin canlı hâli: model istemine kısa liste, seçim denetimi, kit klasörü."""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from ..core.config import Config
from ..core.contracts import Proposal, Role, new_id
from ..core.errors import Conflict, Invalid, NotFound, Unavailable
from . import ears, fl_paths, plugins, samples

log = logging.getLogger("auralith")
MAX_KIT_BYTES = 2_000_000_000


class Catalog:
    def __init__(self, config: Callable[[], Config], *, default_root: Path | None = None,
                 database: Path | None = None, kits: Path | None = None,
                 heard: Path | None = None):
        self.config = config
        self.default_root = default_root or fl_paths.default_sample_root()
        self.database = database or fl_paths.plugin_database()
        self.kits = kits or fl_paths.user_dir() / "Audio" / "Auralith"
        self.heard = ears.Heard(heard)
        self._root: Path | None = None  # dizinin çıkarıldığı kök
        self._samples: dict[str, samples.Sample] = {}
        self._truncated = False
        self._scanned_at: float | None = None
        self._plugins: tuple[float, dict, list[plugins.Plugin]] = (0, {}, [])
        self._scan_no = 0
        self._scanning = False
        self._lock = threading.Lock()

    # --- sample ------------------------------------------------------------
    def root(self) -> Path | None:
        return self.config().library.sample_root or self.default_root

    def refresh(self) -> None:
        """Eski tarama sürüyorsa bırakır, güncel kökü tarar."""
        with self._lock:
            self._scan_no += 1
            mine, self._scanning, root = self._scan_no, True, self.root()
        found, truncated = {}, False
        try:
            if root and root.is_dir():
                found, truncated = samples.scan(root, stop=lambda: mine != self._scan_no)
        except Exception:
            log.exception("sample klasörü taranamadı")
        finally:
            with self._lock:
                if mine == self._scan_no:
                    self._root, self._samples, self._truncated = root, found, truncated
                    self._scanned_at, self._scanning = time.time(), False

    def refresh_soon(self) -> None:
        self._plugins = (0, {}, [])
        with self._lock:
            self._scanning = True  # hemen ardından okunan durum "taranıyor" desin
        threading.Thread(target=self.refresh, name="sample-tarama", daemon=True).start()

    def stop(self) -> None:
        self._scan_no += 1

    def _current(self) -> tuple[Path | None, dict[str, samples.Sample]]:
        with self._lock:
            return (self._root, self._samples) if self._root == self.root() else (None, {})

    def status(self) -> dict:
        root, found = self._current()
        want = self.root()
        inv = self.plugins()
        return {"sample_root": str(want) if want else None,
                "default_root": str(self.default_root) if self.default_root else None,
                "exists": bool(want and want.is_dir()), "scanning": self._scanning, "count": len(found),
                "truncated": self._truncated, "types": dict(Counter(s.type for s in found.values())),
                "type_labels": samples.LABELS, "plugins": len(inv),
                "external_plugins": sum(p.external for p in inv), "role_labels": plugins.ROLES}

    @staticmethod
    def _public(s: samples.Sample) -> dict:
        return {"id": s.id, "name": s.name, "folder": s.rel.rpartition("/")[0], "type": s.type, "bpm": s.bpm,
                "playable": Path(s.name).suffix.lower() in samples.MEDIA}

    def search(self, query: str = "", kind: str = "", limit: int = 50) -> list[dict]:
        need = samples.words(query).split()
        out = []
        for s in self._current()[1].values():
            if kind and s.type != kind:
                continue
            text = samples.words(s.rel)
            if all(w in text for w in need):
                out.append(self._public(s))
                if len(out) >= limit:
                    break
        return out

    def file(self, sid: str) -> Path:
        root, found = self._current()
        s = found.get(sid)
        if not s or not root:
            raise NotFound("Bu ses kütüphanede yok; klasör değiştiyse yeniden tara.")
        path = (root / s.rel).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise NotFound(f"Ses dosyası yerinde değil: {s.name}")
        return path

    # --- plugin --------------------------------------------------------------
    def plugins(self) -> list[plugins.Plugin]:
        roles = self.config().library.plugin_roles
        at, seen, rows = self._plugins
        if time.time() - at > 60 or seen != roles:
            rows = plugins.inventory(self.database, dict(roles))
            self._plugins = (time.time(), dict(roles), rows)
        return rows

    def effect(self, name: str, kind: str = "effect") -> plugins.Plugin | None:
        return next((p for p in self.plugins() if p.kind == kind and p.name.casefold() == name.casefold()), None)

    def _record(self, preset: Path) -> str:
        """Onaylanan kaydın yolu ve içeriği; aynı adlı başka plugin onun yerine geçemesin."""
        f, root = preset.resolve(), self.database.resolve()
        if not f.is_relative_to(root):
            raise Invalid("Plugin kaydı FL veritabanının dışında.")
        with open(f, "rb") as h:
            return f"{f.relative_to(root).as_posix()}|{hashlib.file_digest(h, 'sha256').hexdigest()[:16]}"

    def effect_preset(self, name: str, record: str) -> Path | None:
        f = self.database / record.rpartition("|")[0]
        try:
            return f if record and f.is_file() and self._record(f) == record else None
        except (Invalid, OSError):
            return None

    # --- model ---------------------------------------------------------------
    def prompt(self, request: str, role: Role, seed: str, liked: str = "") -> dict:
        """Modele giden özet: yalnız dosya adı ve son iki klasör; tam yol gönderilmez."""
        out: dict = {}
        for kind, key in (("effect", "efektler"), ("generator", "enstrümanlar")):
            table: dict[str, dict[str, list[str]]] = {}
            for p in self.plugins():
                if p.kind == kind:
                    rows = table.setdefault(p.role, {}).setdefault("harici" if p.external else "stock", [])
                    if len(rows) < (40 if p.role == "unknown" else 15 if p.external else 6):
                        rows.append(p.name)
            if table:
                out[key] = table
        root, found = self._current()
        if role == Role.PRODUCER and found:
            out["sesler"] = {k: {s.id: self._line(root, s) for s in v}
                             for k, v in samples.suggest(found, request, seed, liked=liked).items()}
        return out

    def _line(self, root: Path, s: samples.Sample) -> str:
        said = self.heard.get(s.id, root / s.rel)
        return "/".join(s.rel.split("/")[-3:]) + (f" » {said}" if said else "")

    def to_hear(self, ids: list[str], offered: dict) -> dict[str, Path]:
        """Sunulan sesler arasından daha önce dinlenmemiş olanlar."""
        known = {i for rows in offered.get("sesler", {}).values() for i in rows}
        files = {}
        for i in dict.fromkeys(ids):
            try:
                f = self.file(i) if i in known else None
            except NotFound:
                continue
            if f and self.heard.get(i, f) is None:
                files[i] = f
        return files

    def remember(self, said: dict[str, tuple[Path, str]], offered: dict) -> None:
        """Duyulanı saklar ve bu çalışmanın listesine ekler."""
        root, found = self._current()
        self.heard.add({i: (ears.stamp(f), text) for i, (f, text) in said.items()})
        for rows in offered.get("sesler", {}).values():
            for i in rows:
                if i in said and i in found and root:
                    rows[i] = self._line(root, found[i])

    def check(self, proposal: Proposal, offered: dict) -> None:
        """Modelin andığı ses ve pluginler gerçekten var mı; adları kendi kaydımızla yazar."""
        found = self._current()[1]
        ids = {i for rows in offered.get("sesler", {}).values() for i in rows}
        names = {k: {n.casefold() for role in offered.get(k, {}).values() for rows in role.values() for n in rows}
                 for k in ("efektler", "enstrümanlar")}
        for pick in proposal.samples:
            s = found.get(pick.id) if pick.id in ids else None
            if not s:
                raise Invalid(f"'{pick.id}' kimlikli ses yok; yalnız SESLER listesindeki kimlikleri kullan.")
            pick.name = s.name[:300]
        for op in proposal.operations:
            if op.type == "add_sample_channel":
                s = found.get(op.sample) if op.sample in ids else None
                if not s:
                    raise Invalid(f"'{op.sample}' kimlikli ses yok; yalnız SESLER listesindeki kimlikleri kullan.")
                op.file = s.name[:300]
            if op.type in ("load_effect", "load_instrument"):
                kind, key, what = ("effect", "efektler", "efekt") if op.type == "load_effect" else \
                    ("generator", "enstrümanlar", "enstrüman")
                p = self.effect(op.plugin, kind) if op.plugin.casefold() in names[key] else None
                if not p:
                    raise Invalid(f"'{op.plugin}' adlı {what} kurulu değil; yalnız listedeki adları kullan.")
                op.plugin = p.name
                try:
                    op.preset = self._record(p.preset)
                except OSError as e:
                    raise Invalid(f"'{p.name}' kaydı okunamadı.") from e

    # --- kit -------------------------------------------------------------------
    def make_kit(self, name: str, proposal: Proposal) -> dict:
        """Seçilen sesleri tek klasöre kopyalar; kullanıcı hepsini birden Channel Rack'e sürükler."""
        if not proposal.samples:
            raise Conflict("Bu çalışmada ses seçimi yok.")
        files = [(self.file(p.id), p) for p in proposal.samples]
        if sum(f.stat().st_size for f, _ in files) > MAX_KIT_BYTES:
            raise Invalid("Seçilen sesler çok büyük.")
        folder, temp = self.kits / name, self.kits / f".{new_id('kit')}"
        try:
            if not folder.is_dir():
                temp.mkdir(parents=True)
                for n, (src, p) in enumerate(files, 1):
                    label = re.sub(r"[^\w \-]+", "", p.use).strip()[:30] or "Ses"
                    shutil.copyfile(src, temp / f"{n:02} {label} - {src.stem[:80].strip()}{src.suffix}")
                temp.rename(folder)
            return {"path": str(folder), "files": sorted(f.name for f in folder.iterdir())}
        except OSError as e:
            shutil.rmtree(temp, ignore_errors=True)  # adı bu çağrıya özel
            raise Unavailable(f"Kit klasörü hazırlanamadı: {e}") from e
