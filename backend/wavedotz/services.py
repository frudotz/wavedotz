"""Bileşenleri bağlar. Kural burada değil, ilgili modüldedir."""
from __future__ import annotations

import glob
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import Field

from . import __version__, update
from .audio import analysis, mastering, render_qa
from .core import config as cfg
from .core.contracts import FeedbackIn, MemoryHit, PreferenceScope, PreferenceStatus, Proposal, Strict, new_id
from .core.errors import WavedotzError, Conflict, Forbidden, Invalid, Unavailable
from .daw.base import DawAdapter
from .daw.fake import FakeDaw
from .daw.gateway import Gateway
from .diagnose import Doctor
from .library.catalog import Catalog
from .library.plugins import ROLES
from .locking import fl_writer
from .memory.feedback import Feedback
from .memory.importer import Entry, create_project_card, scan
from .memory.index import Index, normalize
from .memory import evaluations, projects, starter
from .memory.preferences import Preferences
from .memory.vault import Vault
from .orchestrator.engine import Engine, told_path
from .providers.base import Provider
from .providers.cli import cli_providers
from .storage import maintenance
from .storage.db import Database
from .storage.store import Store
from .workers import reports
from .workers.scheduler import Scheduler

log = logging.getLogger("wavedotz")


class CardIn(Strict):
    path: Path
    genre: list[str] = Field(default_factory=list, max_length=10)
    status: Literal["draft", "approved"] = "draft"
    rights: Literal["unknown", "user_authorized"] = "unknown"
    bpm: float | None = Field(default=None, ge=10, le=522)
    key: str = Field(default="", max_length=20)
    brief: str = Field(default="", max_length=4000)
    comment: str = Field(default="", max_length=4000)
    decisions: str = Field(default="", max_length=4000)
    counterexamples: str = Field(default="", max_length=4000)


def make_daw(config: cfg.Config, home: Path) -> DawAdapter:
    if config.daw.adapter == "flmcp":
        from .daw.flmcp import FlMcpDaw
        held = fl_writer()
        if held is None:
            raise RuntimeError("FL Studio'yu başka bir Wavedotz kullanıyor; önce onu kapat.")
        daw = FlMcpDaw(config.daw.project_file)
        daw.held = held
        return daw
    return FakeDaw()


class Services:
    def __init__(self, home: Path, *, daw: DawAdapter | None = None, providers: dict[str, Provider] | None = None,
                 catalog: Catalog | None = None):
        self.home = home
        self.config = cfg.load(home)
        self.db = Database(home / "wavedotz.db")
        self.store = Store(self.db, home)
        self.store.recover()
        self.daw = daw or make_daw(self.config, home)
        self.gateway = Gateway(self.store, self.daw)
        self.providers = providers if providers is not None else cli_providers(home)
        self.library = catalog or Catalog(lambda: self.config, heard=home / "sounds.json")
        if hasattr(self.daw, "find_effect"):
            self.daw.find_effect = self.library.effect_preset
        if hasattr(self.daw, "seen_before"):
            self.daw.seen_before = lambda: self.store.project_files(self.daw.name)
        if hasattr(self.daw, "remember"):
            self.daw.remember(home / "geri-alma.json")
        if hasattr(self.daw, "find_sample"):
            self.daw.find_sample = self.library.file
        self.open_folder: Callable[[str], None] = getattr(os, "startfile", lambda p: None)
        self.engine = Engine(self.store, self.gateway, self.providers, lambda: self.config, self.recall,
                             self.library, self.learn, self.connected, self._command,
                             lambda run: evaluations.evaluate(self.vault, self.store, run),
                             Doctor(home, lambda: self.config.privacy.error_reports, self._names), self._repair)
        self._repaired = 0.0
        self.projects = projects.Projects(home / "projects.json")
        self._open_vault()
        self.last_seen = time.time()
        self.stopping = threading.Event()
        self.restart_args: list[str] = []
        self._status: tuple[float, list[dict]] = (0, [])
        self._status_lock = threading.Lock()

    def _open_vault(self) -> None:
        self.vault = Vault(cfg.vault_dir(self.home, self.config))
        self.index = Index(self.db, self.vault)
        self.preferences = Preferences(self.db, self.vault, self.index)
        self.feedbacks = Feedback(self.preferences)
        self.scheduler = Scheduler(self.db, {
            "weekly": lambda: reports.weekly_report(self.db, self.vault),
            "monthly": lambda: reports.monthly_report(self.db, self.vault),
            "quarterly": lambda: reports.quarterly_report(self.db, self.vault)})

    def start(self) -> None:
        self.provider_status()  # ilk mesajda iş dağıtımı hazır olsun
        self.library.refresh_soon()
        self._start_memory()
        self._scan_projects()

    def _scan_projects(self, wait: bool = False) -> str:
        return self.projects.start(self.config.library.projects_root, self.vault, self.config.memory.vault_write, wait)

    def _start_memory(self) -> None:
        if self.config.memory.vault_write:
            try:
                starter.seed(self.vault, self.home / "seeds.json")
            except (WavedotzError, OSError, ValueError):
                log.exception("başlangıç notları yazılamadı")
        self.index.rebuild()  # dizinleme kuralı sürümle değişmiş olabilir
        if self.config.memory.vault_write:
            self.scheduler.start()

    def stop(self) -> None:
        self.stopping.set()
        self.engine.close()
        self.projects.stop()
        self.library.stop()
        self.scheduler.stop()
        if hasattr(self.daw, "close"):
            self.daw.close()

    def touch(self) -> None:
        self.last_seen = time.time()

    def set_config(self, new: cfg.Config) -> None:
        old = self.config
        for ref in (new.models.router, new.models.producer, new.models.mix_engineer, new.models.critic,
                    new.models.curator, *new.models.fallbacks):
            if ref.provider not in self.providers:
                raise Invalid(f"Bilinmeyen sağlayıcı: {ref.provider}")
            if ref.model.startswith("-") or not all(c.isalnum() or c in "-_. ()/:" for c in ref.model):
                raise Invalid("Model adı geçersiz karakter içeriyor.")
        if new.vault_path and not new.vault_path.is_absolute():
            raise Invalid("Vault yolu tam yol olmalı.")
        lib = new.library
        if lib.sample_root and lib.sample_root != old.library.sample_root and not (
                lib.sample_root.is_absolute() and lib.sample_root.is_dir()):
            raise Invalid("Ses klasörü bulunamadı; var olan bir klasörün tam yolunu yaz.")
        if lib.projects_root and lib.projects_root != old.library.projects_root and not (
                lib.projects_root.is_absolute() and lib.projects_root.is_dir()):
            raise Invalid("Proje klasörü bulunamadı. Var olan bir klasörün tam yolunu yaz.")
        if any(r not in ROLES for r in lib.plugin_roles.values()):
            raise Invalid("Bilinmeyen plugin işlevi.")
        cfg.save(self.home, new)
        rescan = (lib.projects_root, new.vault_path, new.memory) != (
            old.library.projects_root, old.vault_path, old.memory)
        if rescan:
            self.projects.stop()
        self.config = new
        if hasattr(self.daw, "project_file"):
            with self.gateway.lock:
                self.daw.project_file = new.daw.project_file
        if lib.sample_root != old.library.sample_root:
            self.library.refresh_soon()
        if (new.vault_path, new.memory) != (old.vault_path, old.memory):
            self.scheduler.stop()
            self._open_vault()
            self._start_memory()
        if rescan:
            self._scan_projects()
        if new.memory.vault_write and (new.ui.producer_name, new.vault_path) != (old.ui.producer_name, old.vault_path):
            try:
                starter.set_name(self.vault, new.ui.producer_name.strip())
            except (WavedotzError, OSError, ValueError):
                log.exception("kimlik notu yazılamadı")

    def connected(self) -> list[str]:
        """Kurulu ve girişi yapılmış sağlayıcılar; durum henüz okunmadıysa boş."""
        return [r["id"] for r in self.provider_status() if r["signed_in"]]

    def _names(self, pid: str) -> list[str]:
        """Hata analizinden çıkarılacak adlar: proje, kanal, pattern, mixer ve prodüktör adı."""
        p = self.store.project(pid)
        s = self.store.snapshot(p["active_revision_id"]) if p["active_revision_id"] else None
        rows = [x.name for x in (*s.channels, *s.patterns, *s.mixer)] + [s.title] if s else []
        common = re.compile(r"(?:Pattern|Insert|Channel|Master|Sampler|Kick|Snare|Clap|Hat)\s*\d*", re.I)
        return [self.config.ui.producer_name, p["title"], Path(p["title"]).stem, *(n for n in rows if not common.fullmatch(n))]

    def _repair(self) -> bool:
        """FL açık ama loopMIDI portu yoksa kurulu loopMIDI'yi başlatır; dakikada en çok bir kez."""
        if self.config.daw.adapter != "flmcp" or time.time() - self._repaired < 60:
            return False
        try:
            from fl_studio_mcp import cli
            port = cli.DEFAULT_MIDI_PORT.casefold()

            def there() -> bool:
                return port in (n.casefold() for n in cli.midi_output_names())
            if not cli.fl_is_running() or there() or not cli.loopmidi_exe():
                return False
            self._repaired = time.time()
            log.info("loopMIDI başlatıldı: %s", cli.ensure_loopmidi_port())
            return there()
        except (ImportError, OSError, RuntimeError):
            log.exception("loopMIDI başlatılamadı")
            return False

    def provider_status(self) -> list[dict]:
        """CLI durum komutları yavaştır; 60 saniye saklanır, ilk istek bekletilmez."""
        at, rows = self._status
        if time.time() - at > 60 and self._status_lock.acquire(blocking=False):
            def work():
                try:
                    with ThreadPoolExecutor() as pool:
                        self._status = (time.time(), list(pool.map(lambda p: p.status(), self.providers.values())))
                finally:
                    self._status_lock.release()
            threading.Thread(target=work, daemon=True).start()
        return rows or [{"id": p.id, "label": p.label, "installed": None, "signed_in": None}
                        for p in self.providers.values()]

    def recall(self, query: str) -> list[MemoryHit]:
        """Kimlik, proje özeti, tercihler ve aramadan en fazla bir günlük."""
        try:
            self.index.reindex()  # kullanıcı notu düzenlemiş ya da erişimi kapatmış olabilir
            text = normalize(query)
            taste = {r["note_id"] for r in self.db.all(
                "SELECT note_id FROM memory_docs WHERE status IN ('candidate','validated')")}
            shown = {r["note_id"] for r in self.db.all("SELECT note_id FROM memory_docs WHERE status='confirmed'")}

            def applies(p) -> bool:  # kapsamlı tercih yalnız istek o türü ya da aşamayı anıyorsa
                def said(words: list[str]) -> bool:
                    words = [normalize(w) for w in words if w.strip()]
                    return not words or any(re.search(rf"(?<!\w){re.escape(w)}", text) for w in words)
                return said(p.scope.genres) and said([p.scope.stage])
            known_prefs = {p.id: p for p in self.preferences.list()}
            confirmed = [MemoryHit(note_id=p.id, version=p.version, kind="preference", status=p.status,
                                   snippet=(f"[{', '.join(p.scope.genres)}] " if p.scope.genres else "") + p.claim[:220],
                                   score=1, path="") for p in known_prefs.values()
                         if p.status == PreferenceStatus.CONFIRMED and p.explicit_confirmation
                         and p.id in shown and applies(p)][:4]
            known = {h.note_id for h in confirmed}

            def usable(h: MemoryHit) -> bool:
                p = known_prefs.get(h.note_id)
                if p is None:
                    return h.status != "confirmed"
                return p.status == h.status and (p.status != PreferenceStatus.CONFIRMED or applies(p))
            fresh = [MemoryHit(note_id=p.id, version=p.version, kind="preference", status=p.status,
                               snippet=p.claim[:400], score=1, path="")
                     for p in sorted(known_prefs.values(), key=lambda p: p.updated_at, reverse=True)
                     if p.status in (PreferenceStatus.CANDIDATE, PreferenceStatus.VALIDATED)
                     and p.id in taste and applies(p)][:4]
            known |= {h.note_id for h in fresh}
            me = starter.identity(self.vault)
            habits = projects.habits(self.vault) if self.config.library.projects_root else None
            matches = []
            daily = False
            for hit in self.index.search(query):
                if hit.path in (starter.IDENTITY, projects.HABITS) or hit.note_id in known or not usable(hit):
                    continue
                if hit.path.startswith("09-Evaluations/"):
                    if daily:
                        continue
                    daily = True
                if hit.path.startswith("05-Projects/") and not self.config.library.projects_root:
                    continue
                matches.append(hit)
            hits = [h for h in (me, habits) if h] + (confirmed + fresh + matches)[:10]
            for hit in hits:
                hit.snippet = evaluations.clean(hit.snippet)
            return hits
        except Exception:
            log.exception("hafıza okunamadı")  # hafıza olmadan da çalışılır
            return []

    def _command(self, run: dict, action: str) -> str:
        if action == "scan":
            return self._scan_projects(wait=True)
        if action == "path":
            return self._point_to(Path(told_path(run["prompt"])))
        last = next((r for r in self.store.runs(run["project_id"])
                     if r["id"] != run["id"] and r["plan"] and r["end_at"]), None)
        if action == "ask":
            what = "Son çalışma yok."
            if last:
                outcome = last["summary"] or last["error"] or last["status"]
                plan = last["plan"]["proposal"]["summary"]
                what = "Son çalışma: " + " ".join(evaluations.clean(f"{plan} · {outcome}").split())[:220]
            return f"{what}\nNeyi beğendin, neyi değiştirelim? “Geri bildirim: …” yaz."
        if not self.config.memory.vault_write:
            return "Obsidian'a yazma kapalı."
        said = evaluations.clean(run["prompt"].partition(":")[2].strip())
        if not said:
            return "Geri bildirim: … şeklinde yorumunu yaz."
        if last and last["result_revision_id"]:
            fid = self.feedbacks.record(FeedbackIn(revision_id=last["result_revision_id"], decision="revise",
                                                   comment=said[:10000]))
            self.feedbacks.curate(fid)
        else:
            self.preferences.propose(f"Gözlem: {said}"[:2000], PreferenceScope(), [run["id"]])
        if last:
            self._comment(last, said)
        message = "Yorumunu aday tercih olarak kaydettim."
        self.store.emit(run["id"], "memory.learned", message=message)
        return message

    def _point_to(self, told: Path) -> str:
        """Kullanıcı açık projenin yerini yazdı. Dosya ancak içeriği açık projeye uyuyorsa kabul edilir."""
        name = getattr(self.daw, "window_name", lambda: None)()
        if not name or not hasattr(self.daw, "project_file"):
            return "FL Studio'da açık ve kaydedilmiş bir proje göremiyorum."
        try:
            hits = [f for f in (told, told / name, told.with_name(told.name + ".flp"), *told.glob(f"*/{glob.escape(name)}"))
                    if f.name.casefold() == name.casefold() and f.is_file()]
        except OSError:
            hits = []
        if not hits:
            return f"Orada açık projenin dosyasını ({name}) bulamadım. Klasörün tam yolunu yaz."
        old = self.config
        for f in hits:
            self.set_config(old.model_copy(update={"daw": old.daw.model_copy(update={"project_file": f})}))
            project, _ = self.gateway.sync()
            found = self.store.snapshot(project["active_revision_id"]).path
            if found and os.path.normcase(found) == os.path.normcase(f):
                return "Projenin dosyasını buldum. Önceki isteğini sürdürmek için “devam” yaz."
        self.set_config(old)
        return f"Oradaki {name}, FL Studio'da açık olan projeyle aynı görünmüyor. Projeyi Ctrl+S ile kaydedip yeniden yaz."

    def _comment(self, last: dict, said: str) -> None:
        try:
            evaluations.comment(self.vault, last, said)
        except Exception:
            log.exception("Değerlendirme yorumu yazılamadı")

    def learn(self, last: dict, verdict: str, said: str) -> str | None:
        """Sohbetteki beğeni ya da itirazı, neyle ilgili olduğuyla birlikte Obsidian'a aday tercih olarak yazar."""
        if not self.config.memory.vault_write or not last["result_revision_id"]:
            return None
        try:
            said = evaluations.clean(said)
            self._comment(last, said)
            what = " ".join(evaluations.clean(last["plan"]["proposal"]["summary"]).split())[:300]
            files = [o["file"] for o in last["plan"]["proposal"]["operations"] if o.get("file")]
            sounds = f" (sesler: {', '.join(files)[:250]})" if files else ""  # sonraki ses seçimini etkiler
            fid = self.feedbacks.record(FeedbackIn(
                revision_id=last["result_revision_id"], decision="approve" if verdict == "liked" else "revise",
                comment=f"Kullanıcı {'beğendi' if verdict == 'liked' else 'beğenmedi'}{sounds}: \"{said[:400]}\". Değişiklik: {what}"))
            candidate = self.feedbacks.curate(fid)
            if candidate:
                self.preferences.validate(candidate.id)
            return "Yorumun hafızaya not edildi."
        except Exception:
            log.exception("yorum hafızaya yazılamadı")  # hafıza olmadan da çalışılır
            return None

    def feedback(self, f: FeedbackIn) -> dict:
        f = f.model_copy(update={"comment": evaluations.clean(f.comment)})
        fid = self.feedbacks.record(f)
        candidate = self.feedbacks.curate(fid)
        if candidate:
            candidate = self.preferences.validate(candidate.id)
        if self.config.memory.vault_write and f.decision != "skip":
            pid = self.store.revision(f.revision_id)["project_id"]
            last = next((r for r in self.store.runs(pid) if r["result_revision_id"] == f.revision_id and r["end_at"]), None)
            if last:
                verdict = {"approve": "Beğendi", "revise": "Düzeltme istedi", "reject": "Reddetti"}[f.decision]
                self._comment(last, f"{verdict} · {f.comment}")
        saved = None
        if f.decision == "approve":
            pid = self.store.revision(f.revision_id)["project_id"]
            try:
                if self.store.project(pid)["active_revision_id"] == f.revision_id:
                    saved = self.gateway.save(pid)
            except WavedotzError as e:
                saved = str(e)
        return {"id": fid, "candidate": candidate, "saved": saved}

    def master(self, artifact_id: str, profile: mastering.DeliveryProfile) -> dict:
        """Render'dan yeni bir master dosyası üretir; kaynak değişmez."""
        art = self.store.artifact(artifact_id)
        if art["kind"] != "render":
            raise Conflict("Master yalnız render kaydından alınır.")
        if art["analysis"] and "kayıt" in art["analysis"]["metrics"]:
            raise Conflict("Bu kısa bir dinleme kaydı. Master için şarkının tamamını WAV olarak dışa aktarıp ekle.")
        src = self.store.artifact_path(artifact_id)
        dst = src.with_name(new_id("master") + ".wav")
        result = mastering.master(src, dst, profile)
        new = self.store.add_artifact(art["project_id"], art["revision_id"], "master", dst)
        metrics = {**result["metrics"], "problems": analysis.problems(result["metrics"]),
                   "delivery": {k: v for k, v in result.items() if k != "metrics"},
                   "profile": profile.model_dump(mode="json")}
        self.store.add_analysis(new["id"], analysis.ALGORITHM_VERSION, metrics)
        return self.store.artifact(new["id"])

    def _allowed(self, path: Path) -> list[Path]:
        allowed = self.config.privacy.allowed_asset_roots
        if not any(path.resolve().is_relative_to(a.resolve()) for a in allowed):
            raise Forbidden(f"Bu klasör izinli değil: {path}. Önce ayarlardan izin ver.")
        return allowed

    def attach_audio(self, revision_id: str, path: Path) -> dict:
        self._allowed(path)
        return self.engine.attach(revision_id, path.resolve())

    def import_scan(self, roots: list[Path]) -> list[dict]:
        allowed = [a for r in roots for a in self._allowed(r)]
        return [{"path": str(e.path), "sha256": e.sha256, "size": e.size, "kind": e.kind}
                for e in scan(roots, allowed)]

    def import_card(self, card: CardIn) -> dict:
        """Geçmiş proje için kaynaklı not. Kaynak dosya kopyalanmaz ve değiştirilmez."""
        found: list[Entry] = scan([card.path], self._allowed(card.path))
        if not found:
            raise Invalid("Dosya okunamadı ya da FLP, WAV veya MIDI değil.")
        entry, technical = found[0], ""
        if entry.kind == "wav" and render_qa.check_render(entry.path)["ok"]:
            m = analysis.analyze(entry.path)
            technical = (f"Yerel ölçüm ({analysis.ALGORITHM_VERSION}): {m['loudness']['integrated_lufs']} LUFS. "
                         + " ".join(p["message"] for p in analysis.problems(m)))
        answers = card.model_dump(exclude={"path"})
        r = create_project_card(self.vault, entry, {**answers, "technical": technical})
        self.index.reindex()
        return {"note": r.path.relative_to(self.vault.root).as_posix(), "conflict": r.conflict}

    def kit(self, run_id: str) -> dict:
        run = self.store.run(run_id)
        if not run["plan"]:
            raise Conflict("Bu çalışmada ses seçimi yok.")
        out = self.library.make_kit(f"Kit {run['start_at'][:10]} {run_id[-6:]}", Proposal(**run["plan"]["proposal"]))
        try:
            self.open_folder(out["path"])
        except OSError:
            log.exception("klasör açılamadı")  # yol panelde de görünür
        return out

    # --- güncelleme ---------------------------------------------------------
    def watch_updates(self) -> None:
        def work():
            while not self.stopping.is_set():
                age = time.time() - float(update.read_state(self.home).get("checked_ts") or 0)
                if self.config.updates.check and not 0 <= age < update.CHECK_EVERY:
                    try:
                        update.check(self.home)
                    except (update.UpdateError, OSError) as e:
                        log.info("sürüm denetimi: %s", e)
                self.stopping.wait(3600)
        threading.Thread(target=work, daemon=True).start()

    def update_status(self) -> dict:
        state = update.read_state(self.home)
        return {"current": __version__, "latest": state.get("latest"), "checked_at": state.get("checked_at"),
                "available": update.available(state) is not None, "unsupported": update.unsupported(),
                "result": state.get("result")}

    def check_update(self) -> dict:
        try:
            update.check(self.home)
        except update.UpdateError as e:
            raise Unavailable(str(e)) from e
        return self.update_status()

    def install_update(self) -> dict:
        tag, reason = update.available(update.read_state(self.home)), update.unsupported()
        if not tag or reason:
            raise Conflict(reason or "Yeni sürüm yok.")
        with self.engine.lock:  # yeni çalışma kabulüyle aynı kilit
            if self.engine.blocked:
                raise Conflict(self.engine.blocked)
            if self.store.active_run():
                raise Conflict("Çalışma sürerken güncellenmez; önce bitir ya da durdur.")
            self.engine.blocked = "Güncelleme başlıyor; birazdan yeniden dene."
        try:
            saved = self.backup()
            update.spawn(self.home, tag, self.restart_args)
        except BaseException:
            self.engine.blocked = ""
            raise
        self.stopping.set()
        return {"installing": tag, "backup": str(saved)}

    def backup(self) -> Path:
        return maintenance.backup(self.db, self.home, self.vault.root)

    def delete_project(self, pid: str, confirm: bool) -> dict:
        """Onaysız çağrı yalnız neyin silineceğini söyler."""
        if not confirm:
            return {"deleted": False, **maintenance.project_usage(self.store, self.vault.root, pid)}
        with self.gateway.lock:
            out = maintenance.delete_project(self.store, self.vault.root, pid)
            if self.gateway.last_project == pid:
                self.gateway.last_project = None
        self.index.reindex()
        return {"deleted": True, **out}
