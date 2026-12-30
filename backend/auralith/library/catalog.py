"""Sample dizini ve plugin envanterinin canlı hâli: model istemine kısa liste, seçim denetimi, kit klasörü."""
from __future__ import annotations

import logging
import re
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from ..core.config import Config
from ..core.contracts import Proposal, Role
from ..core.errors import Conflict, Invalid, NotFound, Unavailable
from . import fl_paths, plugins, samples

log = logging.getLogger("auralith")
MAX_KIT_BYTES = 2_000_000_000


class Catalog:
    def __init__(self, config: Callable[[], Config], *, default_root: Path | None = None,
                 database: Path | None = None, kits: Path | None = None):
        self.config = config
        self.default_root = default_root or fl_paths.default_sample_root()
        self.database = database or fl_paths.plugin_database()
        self.kits = kits or fl_paths.user_dir() / "Audio" / "Auralith"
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

    def effect(self, name: str) -> plugins.Plugin | None:
        return next((p for p in self.plugins() if p.kind == "effect" and p.name.casefold() == name.casefold()), None)

    def effect_preset(self, name: str) -> Path | None:
        p = self.effect(name)
        return p.preset if p else None

    # --- model ---------------------------------------------------------------
    def prompt(self, request: str, role: Role, seed: str) -> dict:
        """Modele giden özet: yalnız dosya adı ve son iki klasör; tam yol gönderilmez."""
        out: dict = {}
        for kind, key in (("effect", "efektler"), ("generator", "enstrümanlar")):
            table: dict[str, dict[str, list[str]]] = {}
            for p in self.plugins():
                if p.kind == kind:
                    rows = table.setdefault(p.role, {}).setdefault("harici" if p.external else "stock", [])
                    if len(rows) < (40 if p.role == "unknown" else 15 if p.external else 6):
                        rows.append(p.name)
            if kind == "generator":  # stock enstrümanları model zaten bilir
                table = {k: v for k, v in table.items() if "harici" in v}
            if table:
                out[key] = table
        found = self._current()[1]
        if role == Role.PRODUCER and found:
            out["sesler"] = {k: {s.id: "/".join(s.rel.split("/")[-3:]) for s in v}
                             for k, v in samples.suggest(found, request, seed).items()}
        return out

    def check(self, proposal: Proposal) -> None:
        """Modelin andığı ses ve pluginler gerçekten var mı; adları kendi kaydımızla yazar."""
        found = self._current()[1]
        for pick in proposal.samples:
            s = found.get(pick.id)
            if not s:
                raise Invalid(f"'{pick.id}' kimlikli ses yok; yalnız SESLER listesindeki kimlikleri kullan.")
            pick.name = s.name[:300]
        for op in proposal.operations:
            if op.type == "load_effect":
                p = self.effect(op.plugin)
                if not p:
                    raise Invalid(f"'{op.plugin}' adlı efekt kurulu değil; yalnız listedeki adları kullan.")
                op.plugin = p.name

    # --- kit -------------------------------------------------------------------
    def make_kit(self, name: str, proposal: Proposal) -> dict:
        """Seçilen sesleri tek klasöre kopyalar; kullanıcı hepsini birden Channel Rack'e sürükler."""
        if not proposal.samples:
            raise Conflict("Bu çalışmada ses seçimi yok.")
        files = [(self.file(p.id), p) for p in proposal.samples]
        if sum(f.stat().st_size for f, _ in files) > MAX_KIT_BYTES:
            raise Invalid("Seçilen sesler çok büyük.")
        folder, temp = self.kits / name, self.kits / f"{name}.tmp"
        try:
            if not folder.is_dir():
                shutil.rmtree(temp, ignore_errors=True)
                temp.mkdir(parents=True)
                for n, (src, p) in enumerate(files, 1):
                    label = re.sub(r"[^\w \-]+", "", p.use).strip()[:30] or "Ses"
                    shutil.copyfile(src, temp / f"{n:02} {label} - {src.stem[:80].strip()}{src.suffix}")
                temp.rename(folder)
            return {"path": str(folder), "files": sorted(f.name for f in folder.iterdir())}
        except OSError as e:
            raise Unavailable(f"Kit klasörü hazırlanamadı: {e}") from e
