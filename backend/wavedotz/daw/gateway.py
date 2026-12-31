"""DAW'a yazan tek yer: kilit, bayat plan reddi, kontrol noktası, geri okuma, geri dönüş."""
from __future__ import annotations

import json
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..core.contracts import Capability, Mode, Plan, Proposal, Risk, Scope, Snapshot, Support, new_id
from ..core.errors import WavedotzError, Conflict, Forbidden, Invalid, StaleRevision, Unavailable
from ..storage.store import Store, snapshot_hash
from . import ops
from .base import DawAdapter, DawBusy, DawDisconnected, DawError, DawRefused


@dataclass
class Outcome:
    status: str  # applied | cancelled | restored | needs_human
    revision: dict | None = None
    applied: int = 0
    message: str = ""
    details: list[str] = field(default_factory=list)


class Gateway:
    def __init__(self, store: Store, daw: DawAdapter):
        self.store, self.daw = store, daw
        self.lock = threading.RLock()
        self.last_project: str | None = None
        self.last_snap: Snapshot | None = None
        self.same: dict[str, str] = {}  # dosyası konuşma sürerken bulunan proje -> konuşmanın projesi

    def no_file(self) -> str:
        ask = getattr(self.daw, "no_file", None)
        try:
            with self.lock:
                return ask() if ask else ""
        except DawError:
            return ""  # bağlantı sorunu; asıl adım kendi hatasını verir

    def capabilities(self):
        return self.daw.capabilities()

    def autonomous_allowed(self) -> bool:
        caps = self.capabilities()
        return all(caps[c].support == Support.SUPPORTED for c in ("checkpoint", "restore", "render"))

    def _read(self) -> Snapshot:
        try:
            return self.daw.snapshot()
        except DawDisconnected as e:
            raise Unavailable(f"FL Studio bağlantısı yok. {e}") from e
        except DawError as e:
            raise Unavailable(f"Proje okunamadı. {e}") from e

    def sync(self) -> tuple[dict, bool]:
        """Açık projeyi okur. İkinci değer: önceki revizyondan sonra elle değişiklik var mı."""
        with self.lock:
            snap = self._read()
            key = f"{self.daw.name}:{snap.path or 'kaydedilmemis:' + snap.title}"
            pid = self._continued(snap, key)
            if snap.path and self.last_project:  # dosyası yeni bulundu: konuşma aynı projede sürer
                self.store.adopt(self.last_project, f"{self.daw.name}:kaydedilmemis:{Path(snap.path).name}", key, snap.title)
            pid = pid or self.store.project_for(key, snap.title)
            self.last_project, self.last_snap = pid, snap
            p = self.store.project(pid)
            if p["active_revision_id"] and \
                    self.store.revision(p["active_revision_id"])["snapshot_hash"] == snapshot_hash(snap):
                if snap.path and not self.store.snapshot(p["active_revision_id"]).path:
                    self.store.found_file(p["active_revision_id"], snap)  # müzik aynı; onay bekleyen plan bayatlamasın
                return p, False
            manual = p["active_revision_id"] is not None
            self.store.add_revision(pid, snap, "FL Studio'da elle değişiklik" if manual else "İlk okuma")
            return self.store.project(pid), manual

    def _continued(self, snap: Snapshot, key: str) -> str | None:
        """Proje, kayıtlı dosyayla değil açık oturumla tanınır: dosyası bu sırada bulunan ya da belirsizleşen aynı proje."""
        last = self.last_snap
        if key in self.same:
            return self.same[key]
        if not last or not self.last_project or bool(last.path) == bool(snap.path):
            return None
        mine, now = {c.name for c in last.channels}, {c.name for c in snap.channels}
        if ops.other_project(last, snap) or not (mine & now or mine == now):
            return None
        if snap.path:
            self.same[key] = self.last_project
        return self.last_project

    def plan(self, run_id: str, project: dict, proposal: Proposal, scope: Scope, mode: Mode) -> Plan:
        snap = self.store.snapshot(project["active_revision_id"])
        risk, diff, _ = ops.review(snap, proposal, scope, self.capabilities())
        saved = None
        if hasattr(self.daw, "check") and not ops.file_plan(proposal):  # yanlış ayar adını model düzeltebilsin
            try:
                with self.lock:
                    for n, shown in self.daw.check(proposal.operations).items():
                        diff[n]["before"] = shown
            except DawDisconnected as e:
                raise Unavailable(str(e)) from e
            except DawError as e:
                raise Invalid(str(e)) from e
        if ops.file_plan(proposal):  # sorun onaydan önce ve model düzeltebilecekken görülsün
            try:
                with self.lock:
                    self.daw.arrange(proposal.operations, snap, dry_run=True)
            except (DawDisconnected, OSError) as e:
                raise Unavailable(str(e)) from e
            except DawError as e:
                raise Invalid(str(e)) from e
        elif mode != Mode.READ_ONLY and any(self._hidden(snap, op) for op in proposal.operations):
            saved = json.dumps(self._note_digests(snap, proposal.operations), sort_keys=True)
        return Plan(id=new_id("plan"), run_id=run_id, base_revision=project["active_revision"], risk=risk,
                    proposal=proposal, diff=diff, saved_state=saved, needs_approval=self._ask(risk, mode))

    def _ask(self, risk: Risk, mode: Mode) -> bool:
        undo = self.capabilities().get("restore", Capability()).support in (Support.SUPPORTED, Support.PARTIAL)
        return ops.needs_approval(risk, mode, undo)

    @staticmethod
    def _hidden(snap: Snapshot, op) -> bool:
        """Projede olabilecek ama snapshot'ın göstermediği notaları ezer mi."""
        return (op.type == "write_notes" and any(c.index == op.channel for c in snap.channels)  # yeni kanal boştur
                and any(p.index == op.pattern and p.notes is None for p in snap.patterns))

    def _note_digests(self, snap: Snapshot, operations: list) -> dict[str, str | None]:
        with self.lock:
            out: dict[str, str | None] = {}
            for op in operations:
                key = f"{getattr(op, 'pattern', None)}:{getattr(op, 'channel', None)}"
                if key not in out and self._hidden(snap, op):
                    try:
                        out[key] = self.daw.note_digest(op.pattern, op.channel)
                    except DawError as e:
                        raise Unavailable(f"Hedef notalar okunamadı, işlem yapılmadı. {e}") from e
            return out

    def save(self, project_id: str) -> str:
        """Kullanıcı sonucu beğendi: diskteki eski dosyayı yedekler, açık projeyi üzerine kaydeder."""
        with self.lock:
            project, _ = self.sync()
            if project["id"] != project_id:
                raise Conflict("FL Studio'da başka bir proje açık; kaydedilmedi.")
            if not self._read().dirty:
                return "Proje zaten kayıtlı."
            try:
                old = self._checkpoint(project_id, self.store.revision(project["active_revision_id"]))
                self.daw.save()
                self._checkpoint(project_id, self.store.revision(project["active_revision_id"]))
            except (DawError, OSError) as e:
                raise Unavailable(f"Proje kaydedilemedi. {e}") from e
            return f"Proje kaydedildi. Önceki dosyanın yedeği: {self.store.artifact_path(old['flp_artifact_id'])}"

    def _checkpoint(self, pid: str, revision: dict) -> dict:
        """Revizyonun taze dosya kopyası. Eskisi kullanılmaz: snapshot'ta görünmeyen değişiklik olabilir."""
        folder = self.store.artifact_folder(pid) / revision["id"] / new_id("kopya")
        folder.mkdir(parents=True)
        want = self.store.snapshot(revision["id"])
        try:
            path = self.daw.checkpoint(folder, want)
        except DawError:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        if not path.is_file() or path.stat().st_size == 0:
            raise DawError("Kontrol noktası dosyası oluşmadı.")
        live = self.daw.snapshot()
        if ops.other_project(live, want) or snapshot_hash(live) != revision["snapshot_hash"]:
            shutil.rmtree(folder)
            raise DawError("Kopya alınırken proje değişti ya da başka bir proje açıldı.")
        art = self.store.add_artifact(pid, revision["id"], "checkpoint", path)
        self.store.set_checkpoint(revision["id"], art["id"])
        return self.store.revision(revision["id"])

    def _needs_quiet(self, plan: Plan) -> bool:
        return hasattr(self.daw, "busy") and any(
            op.type in ("add_sample_channel", "load_instrument", "arrange_patterns") for op in plan.proposal.operations)

    def must_stop(self, plan: Plan) -> bool:
        """Şarkı çalıyor ve plan kanal ekliyor ya da projeyi yeniden yüklüyor."""
        with self.lock:
            try:
                return self._needs_quiet(plan) and self.daw.playing()
            except DawError:
                return False

    def stop_playback(self) -> None:
        with self.lock:
            try:
                self.daw.stop()
            except DawError:
                pass  # hâlâ çalıyorsa çağıran bekler

    def busy(self, plan: Plan) -> str:
        """Uygulamaya engel (çalan şarkı, açık menü) varsa kullanıcıya söylenecek neden; yoksa boş."""
        if not self._needs_quiet(plan):
            return ""
        with self.lock:
            try:
                return self.daw.busy()
            except DawError:
                return ""  # uygulama adımı nedeni kendisi söyler

    def execute(self, plan: Plan, project_id: str, scope: Scope, mode: Mode, *, approved: bool,
                cancelled: Callable[[], bool] = lambda: False,
                emit: Callable[..., object] = lambda *a, **k: None) -> Outcome:
        if mode == Mode.READ_ONLY:
            raise Forbidden("Salt okunur modda değişiklik yapılamaz.")
        if mode == Mode.AUTONOMOUS and not self.autonomous_allowed():
            raise Forbidden("Render ya da geri dönüş doğrulanmadan otonom mod kapalı.")
        with self.lock:
            project, manual = self.sync()
            if project["id"] != project_id:
                raise StaleRevision("FL Studio'da başka bir proje açık; plan uygulanmadı.")
            if manual:
                emit("manual_change.detected", revision=project["active_revision"],
                     message="Projede elle değişiklik görüldü.")
            if project["active_revision"] != plan.base_revision:
                raise StaleRevision("Proje bu plandan sonra değişti; plan uygulanmadı.")
            base = self.store.revision(project["active_revision_id"])
            state = self.store.snapshot(base["id"])
            # Plan saklanmış veriden geliyor: risk ve kapsam yazmadan hemen önce yeniden hesaplanır.
            risk, _, _ = ops.review(state, plan.proposal, scope, self.capabilities())
            if self._ask(risk, mode) and not approved:
                raise Forbidden("Bu değişiklik onay bekliyor.")
            if self.store.operation(f"{plan.id}:0"):
                raise Conflict("Bu plan daha önce çalıştırıldı.")
            if cancelled():
                return Outcome("cancelled", message="Hiçbir işlem uygulanmadı.")
            if ops.file_plan(plan.proposal):
                return self._arrange(plan, base, state, emit)
            try:
                base = self._checkpoint(project_id, base)
            except (WavedotzError, DawError, OSError) as e:
                raise Unavailable(f"Kontrol noktası alınamadı, işlem yapılmadı. {e}") from e
            emit("checkpoint.created", revision=base["number"], message="Kontrol noktası alındı.")
            notes = self._note_digests(state, plan.proposal.operations)
            if notes and plan.saved_state != json.dumps(notes, sort_keys=True):
                raise StaleRevision("Hedef notalar bu plandan sonra değişti; plan uygulanmadı.")

            if hasattr(self.daw, "stage"):
                try:
                    self.daw.stage(plan.proposal.operations)
                except DawBusy:
                    raise  # çağıran bekleyip aynı planı yeniden dener
                except (DawError, OSError) as e:
                    raise Unavailable(f"Yeni kanallar hazırlanamadı, işlem yapılmadı. {e}") from e

            done, skipped = 0, []
            for n, op in enumerate(plan.proposal.operations):
                if cancelled():
                    break
                key = f"{plan.id}:{n}"
                expected, d = ops.simulate(state, op)
                self.store.journal(key, plan, n, d["before"])
                error, actual, written, refused = "", None, None, False
                try:
                    try:
                        target = f"{getattr(op, 'pattern', None)}:{getattr(op, 'channel', None)}"
                        written = self.daw.apply(op, notes.get(target))
                        if written and op.type == "write_notes":
                            notes[target] = written
                    except DawDisconnected:
                        raise
                    except DawRefused as e:
                        error, refused = str(e), True
                    except Exception as e:  # adaptör hatası projeyi yarım bırakmasın
                        error = str(e) or type(e).__name__
                    actual = self.daw.snapshot()
                except DawError as e:
                    # Durum bilinmiyor; bağlantı yokken geri dönüş denenmez.
                    self.store.journal_end(key, "unknown", error=str(e))
                    emit("operation.failed", op=op.type, target=d["target"], message=str(e))
                    return Outcome("needs_human", base, done,
                                   "Bağlantı koptu; yazma durdu. Son işlemin sonucu bilinmiyor.", [str(e)])
                if ops.other_project(actual, state):
                    self.store.journal_end(key, "unknown", error="proje değişti")
                    return Outcome("needs_human", base, done, "Çalışma sırasında başka bir proje açıldı ya da proje "
                                   "farklı kaydedildi; yazma durdu. Son işlemin sonucu bilinmiyor.")
                if refused and not ops.mismatches(state, actual):  # bir ayar yüzünden bütün iş geri alınmaz
                    self.store.journal_end(key, "failed", error=error)
                    emit("operation.failed", op=op.type, target=d["target"], message=f"{error} Bu ayarı atladım.")
                    skipped.append(error)
                    continue
                expected = ops.settle(state, op, expected, actual, written)
                wrong = ops.mismatches(expected, actual)
                foreign = ops.foreign_changes(state, expected, actual)
                if error or wrong or foreign:
                    failure = error
                    error = error or "Geri okuma beklenen sonucu vermedi: " + "; ".join((wrong or foreign)[:3])
                    self.store.journal_end(key, "failed", error=error)
                    emit("operation.failed", op=op.type, target=d["target"], message=error)
                    if foreign:  # geri dönmek kullanıcının değişikliğini silerdi
                        rev = self.store.add_revision(project_id, actual, "Çalışma sırasında elle değişiklik")
                        emit("manual_change.detected", revision=rev["number"],
                             message="Çalışma sırasında elle değişiklik yapıldı; yazma durdu.")
                        said = f"İşlem başarısız oldu: {failure} Projede beklenmeyen bir değişiklik de var, geri alma " \
                               "yapılmadı; FL'de kontrol et." if failure else \
                            "Çalışma sırasında projeyi elle değiştirdin. Değişikliğin korunuyor; kalan işlemler yapılmadı."
                        return Outcome("needs_human", rev, done, said, foreign[:5])
                    return self._roll_back(project_id, base, actual, error, emit)
                state, done = actual, done + 1
                self.store.journal_end(key, "applied", d["after"])
                emit("operation.applied", position=n, **d)
            if not done:
                if skipped:  # iptal değil: istenen tek şey kabul edilmedi, proje eski hâlinde
                    return Outcome("restored", base, 0, f"Değişiklik yapılamadı. {' '.join(skipped)}", skipped)
                return Outcome("cancelled", base, 0, "Hiçbir işlem uygulanmadı.")
            rev = self.store.add_revision(project_id, state, plan.proposal.summary[:200])
            try:
                rev = self._checkpoint(project_id, rev)
            except (WavedotzError, DawError, OSError) as e:
                emit("verify.completed", revision=rev["number"], ok=True,
                     message=f"Değişiklik uygulandı ama yeni revizyonun kopyası alınamadı: {e}")
            else:
                emit("verify.completed", revision=rev["number"], ok=True, message="Sonuç geri okunarak doğrulandı.")
            if done + len(skipped) < len(plan.proposal.operations):
                return Outcome("cancelled", rev, done,
                               f"Durduruldu. {done}/{len(plan.proposal.operations)} işlem uygulanmıştı ve duruyor.")
            return Outcome("applied", rev, done, f"{done} işlem uygulandı ve doğrulandı."
                           + (f" Atlanan ayar: {' '.join(skipped)}" if skipped else ""), skipped)

    def _arrange(self, plan: Plan, base: dict, state: Snapshot, emit) -> Outcome:
        """Playlist yalnız dosyadan değişir: proje yedeklenir, kaydedilir, dosyası değiştirilir ve FL yeniden yükler."""
        pid, count = base["project_id"], len(plan.proposal.operations)
        _, diff, expected = ops.review(state, plan.proposal, Scope(), self.capabilities())
        keys = [f"{plan.id}:{n}" for n in range(count)]
        for n, key in enumerate(keys):
            self.store.journal(key, plan, n, None)
        try:
            base = self._checkpoint(pid, base)  # diskteki dosyanın kayıttan önceki hâli
            if self._read().dirty:
                seen = (self.daw.layout() or {}).get("playlist")
                self.daw.save()
                base = self._checkpoint(pid, base)
                if (self.daw.layout() or {}).get("playlist") != seen:  # model bu klipleri görmedi, silmesin
                    raise DawError("Playlist'te kaydedilmemiş değişikliğin vardı. Projeyi yedekleyip kaydettim; "
                                   "dizilişi yeniden iste ki o hâlini de hesaba katayım.")
            emit("checkpoint.created", revision=base["number"], message="Proje yedeklendi ve kaydedildi.")
            emit("file.ready", message="Diziliş dosyaya yazılıyor; FL Studio projeyi yeniden yükleyecek.")
            actual = self.daw.arrange(plan.proposal.operations, state)
        except DawDisconnected as e:
            for key in keys:
                self.store.journal_end(key, "unknown", error=str(e))
            return Outcome("needs_human", base, 0, str(e))
        except (WavedotzError, DawError, OSError) as e:
            for key in keys:
                self.store.journal_end(key, "failed", error=str(e))
            raise Unavailable(f"Diziliş yapılamadı. {e}") from e
        wrong = ops.mismatches(expected, actual)
        for key, d in zip(keys, diff):
            self.store.journal_end(key, "failed" if wrong else "applied", d["after"], error="; ".join(wrong[:3]))
        if wrong:
            return self._roll_back(pid, base, actual, "Yeniden yüklenen proje beklenenden farklı: " + "; ".join(wrong[:3]), emit)
        for n, d in enumerate(diff):
            emit("operation.applied", position=n, **d)
        rev = self.store.add_revision(pid, actual, plan.proposal.summary[:200])
        try:
            rev = self._checkpoint(pid, rev)
        except (WavedotzError, DawError, OSError) as e:
            emit("verify.completed", revision=rev["number"], ok=True, message=f"Yeni hâlin yedeği alınamadı: {e}")
        else:
            emit("verify.completed", revision=rev["number"], ok=True, message="Sonuç geri okunarak doğrulandı.")
        return Outcome("applied", rev, count, "Diziliş açık projede hazır; FL Studio projeyi yeniden yükledi. "
                       "Beğenmezsen \"geri al\" yaz.")

    def capture(self, seconds: float, start_bar: int | None,
                project_id: str | None = None, pattern: int | None = None) -> tuple[dict, Path, float]:
        """Açık projenin sesini kaydeder: (proje, WAV, başladığı ölçü)."""
        with self.lock:
            if self.capabilities()["audio.capture"].support not in (Support.SUPPORTED, Support.PARTIAL):
                raise Unavailable("Bu FL bağlantısı ses kaydedemiyor. FL Studio'da WAV olarak dışa aktar.")
            project, _ = self.sync()
            if project_id and project["id"] != project_id:
                raise Conflict("FL Studio'da başka bir proje açık; dinlenmedi.")
            folder = self.store.artifact_folder(project["id"]) / project["active_revision_id"]
            folder.mkdir(exist_ok=True)
            path = folder / f"{new_id('kayit')}.wav"
            try:
                at = self.daw.capture(path, seconds, start_bar, *([pattern] if pattern else []))
            except DawError as e:
                raise Unavailable(str(e)) from e
            if self.sync()[0]["id"] != project["id"]:
                path.unlink(missing_ok=True)
                raise Conflict("Kayıt sırasında başka bir proje açıldı; kayıt silindi.")
            return project, path, at

    def layout(self) -> dict | None:
        with self.lock:
            return self.daw.layout()

    def plugin_state(self) -> dict | None:
        with self.lock:
            return self.daw.plugin_state() if hasattr(self.daw, "plugin_state") else None

    def undo(self, project_id: str, number: int) -> str:
        """Kullanıcı son değişikliği geri almak istedi: o değişiklikten önceki revizyona dönülür."""
        with self.lock:
            project, manual = self.sync()
            if project["id"] != project_id:
                raise Conflict("FL Studio'da başka bir proje açık; geri alınmadı.")
            if manual:
                raise Conflict("Son değişiklikten sonra projeyi elle düzenlemişsin; düzenlemen kaybolmasın diye geri "
                               "alınmadı. FL'de Ctrl+Z kullanabilirsin.")
            self.restore(self.store.revision_no(project_id, number)["id"])
            return "Son değişiklik geri alındı."

    def _roll_back(self, pid: str, base: dict, seen: Snapshot, why: str, emit) -> Outcome:
        path = self.store.artifact_path(base["flp_artifact_id"])
        try:
            self.daw.restore(path, seen)
            wrong = ops.mismatches(self.store.snapshot(base["id"]), self.daw.snapshot())
            if wrong:
                raise DawError("; ".join(wrong[:3]))
        except Exception as e:
            return Outcome("needs_human", base, 0,
                           "İşlem başarısız oldu ve proje kendiliğinden geri alınamadı. "
                           f"{e} Sağlam kopya: {path}", [why, str(e)])
        emit("restore.completed", revision=base["number"], message="Proje işlem öncesine döndü.")
        return Outcome("restored", base, 0, "İşlem başarısız oldu; proje öncesine döndü.", [why])

    def restore(self, revision_id: str) -> dict:
        with self.lock:
            target = self.store.revision(revision_id)
            if not target["restorable"]:
                raise Invalid("Bu revizyonun dosya kopyası yok.")
            project, _ = self.sync()  # elle yapılan değişiklik kaybolmasın: önce revizyona yazılır
            if project["id"] != target["project_id"]:
                raise Conflict("FL Studio'da başka bir proje açık.")
            try:
                self._checkpoint(project["id"], self.store.revision(project["active_revision_id"]))
                path = self.store.artifact_path(target["flp_artifact_id"])
                self.daw.restore(path)
                actual = self.daw.snapshot()
            except DawError as e:
                raise Unavailable(str(e)) from e
            wrong = ops.mismatches(self.store.snapshot(target["id"]), actual)
            if wrong:
                raise Unavailable("Geri dönüş doğrulanamadı: " + "; ".join(wrong[:3]))
            self.store.add_revision(project["id"], actual, f"Revizyon {target['number']} geri yüklendi",
                                    target["flp_artifact_id"])
            return self.store.project(project["id"])

    def render(self, revision_id: str, timeout: float = 300) -> tuple[dict, Path]:
        """Revizyonun açık projeyle aynı olduğunu doğrulayıp tam mix alır."""
        with self.lock:
            if self.capabilities()["render"].support not in (Support.SUPPORTED, Support.PARTIAL):
                raise Unavailable("Bu FL bağlantısı render alamıyor. FL Studio'da WAV olarak dışa aktar.")
            project, _ = self.sync()
            if project["active_revision_id"] != revision_id:
                raise StaleRevision("Yalnız açık olan son revizyon render edilebilir.")
            folder = self.store.artifact_folder(project["id"]) / revision_id
            folder.mkdir(exist_ok=True)
            try:
                path = self.daw.render(folder / f"{new_id('mix')}.wav", timeout)
            except DawError as e:
                raise Unavailable(f"Render alınamadı. {e}") from e
            return project, path
