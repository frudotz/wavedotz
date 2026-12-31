"""Run akışı: oku, yönlendir, öner, doğrula, onay, uygula, ölç, gerekirse revize et."""
from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..audio import analysis, render_qa
from ..audio.wav import read_wav, write_wav
from ..core.config import Config, ModelRef
from ..core.contracts import (Capability, ListenRequest, MemoryHit, Mode, Plan, Risk, Role, RunRequest, RunStatus,
                              Scope, Snapshot, Support, new_id)
from ..core.errors import AuralithError, Conflict, Forbidden, Invalid, StaleRevision, Unavailable
from ..daw import ops
from ..daw.base import DawBusy, DawError
from ..daw.gateway import Gateway
from ..diagnose import Doctor
from ..library import ears
from ..library.catalog import Catalog
from ..memory.evaluations import clean as _names
from ..providers.base import Provider, ProviderBusy, ProviderCancelled, ProviderError
from ..storage.store import Store
from . import prompts, routing

log = logging.getLogger("auralith")
S = RunStatus
OUTCOME = {S.FAILED: "başarısız oldu", S.CANCELLED: "kullanıcı durdurdu ya da reddetti",
           S.AWAITING_HUMAN: "yarım kaldı, kullanıcı bakacak"}
LISTEN_SECONDS = 30
PLAYBACK_WAIT = 600
SELF_CHECKS = 2  # yeni hâl beğenilmezse en çok bu kadar kez düzeltilir
CHECK_SECONDS = 8
TAKES = 20  # projede tutulan karşılaştırma kaydı (eski ve yeni ayrı sayılır)
PEAKS = 32
SILENT_OPS = {"rename_channel", "rename_mixer_track", "create_pattern", "set_tempo"}  # sesi değerlendirilmeyen işler
ACTIVE = {S.QUEUED, S.RUNNING, S.AWAITING_APPROVAL}


class BudgetExceeded(Exception):
    pass


def told_path(prompt: str) -> str:
    """Yalnız projenin yerini söyleyen mesajdaki yol: "proje yolu D:\\Müzik\\Projem" ya da tek başına bir .flp yolu."""
    m = re.fullmatch(r"""\s*(?P<word>(?:açık\s+)?proje\w*(?:\s+\w+)?\s*[:=]?\s*)?["“']?(?P<path>[a-z]:[\\/][^"”'\n]+?)["”']?[\s.]*""",
                     prompt, re.I)
    path = m["path"] if m else ""
    if ".flp" in path.lower():
        return path if path.lower().endswith(".flp") else ""  # yoldan sonra başka bir istek var
    return path if m and m["word"] else ""


def _command(prompt: str) -> str:
    if told_path(prompt):
        return "path"
    text = " ".join(prompt.strip().lower().replace("i\u0307", "i").split())
    if text == "projelerimi tara":
        return "scan"
    if text in {"feedback", "değerlendir", "geri bildirim"}:
        return "ask"
    return "comment" if re.match(r"^(feedback|geri bildirim)\s*:", text) else ""


def _places(plan: Plan) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {"channel": set(), "track": set(), "pattern": set()}
    for op in plan.proposal.operations:
        for field, kind in (("channel", "channel"), ("pattern", "pattern"), ("track", "track"), ("mixer_track", "track")):
            value = getattr(op, field, None)
            if isinstance(value, int):
                out[kind].add(value)
    return out


def _within(plan: Plan, touched: dict[str, set[int]]) -> bool:
    """Düzeltme yalnız bu çalışmanın yazdığı yerlere mi dokunuyor; yeni ses kanalı serbest, Master değil."""
    fresh = {op.channel for op in plan.proposal.operations if op.type in ("add_sample_channel", "load_instrument")}
    where, allowed = _places(plan), {**touched, "channel": touched["channel"] | fresh}
    return all(where[k] <= allowed[k] for k in where) and 0 not in where["track"] and not any(
        op.type in ("set_tempo", "arrange_patterns", "load_effect") for op in plan.proposal.operations)


class Engine:
    def __init__(self, store: Store, gateway: Gateway, providers: dict[str, Provider],
                 config: Callable[[], Config], memory: Callable[[str], list[MemoryHit]] = lambda q: [],
                 library: Catalog | None = None,
                 learn: Callable[[dict, str, str], str | None] = lambda last, verdict, said: None,
                 connected: Callable[[], list[str]] = lambda: [],
                 command: Callable[[dict, str], str] | None = None,
                 evaluate: Callable[[dict], None] | None = None, doctor: Doctor | None = None,
                 repair: Callable[[], bool] = lambda: False):
        self.store, self.gateway, self.providers = store, gateway, providers
        self.config, self.memory, self.library, self.learn = config, memory, library, learn
        self.connected = connected
        self.command, self.evaluate = command, evaluate
        self.doctor, self.repair = doctor, repair
        self.before: dict[str, tuple] = {}  # çalışma -> (yer, ses, hız): değişiklikten önceki hâl
        self.cancels: dict[str, threading.Event] = {}  # çalışma bitene kadar aynı nesne
        self.lock = threading.RLock()  # durum geçişi ile iptal kararı birlikte
        self.retry_wait = 2.0
        self.blocked = ""  # doluysa yeni çalışma başlamaz

    # --- dışarıdan çağrılanlar -------------------------------------------
    def start(self, req: RunRequest) -> dict:
        cfg = self.config()
        if req.provider and req.provider not in self.providers:
            raise Invalid("Bilinmeyen sağlayıcı.")
        local = self.command and _command(req.prompt)
        if not local and not any(self.allowed(p) for p in ([req.provider] if req.provider else self.providers)):
            raise Forbidden("Bu yapay zekâya veri gönderme izni vermedin. Ayarlar > Gizlilik'ten izin ver.")
        if not local and req.mode == Mode.AUTONOMOUS and not self.gateway.autonomous_allowed():
            raise Forbidden("Otonom mod kapalı: bu FL bağlantısında render ya da geri dönüş doğrulanmadı.")
        if local:
            pid = req.project_id or self.gateway.last_project or self.store.project_for("memory", "Hafıza")
            project, manual = self.store.project(pid), False
        else:
            try:
                project, manual = self.gateway.sync()
            except Unavailable:
                if not self.repair():
                    raise
                project, manual = self.gateway.sync()
        if req.project_id and req.project_id != project["id"]:
            raise Conflict("FL Studio'da başka bir proje açık.")
        with self.lock:  # güncelleme ve iptal, kaydı yarım görmesin
            if self.blocked:
                raise Conflict(self.blocked)
            run = self.store.add_run(project["id"], project["active_revision"], req,
                                     req.budget or cfg.execution.budget)
            self.cancels[run["id"]] = threading.Event()
        self.store.emit(run["id"], "run.started", revision=project["active_revision"], mode=req.mode)
        if manual:
            self.store.emit(run["id"], "manual_change.detected", revision=project["active_revision"],
                            message="Son çalışmadan sonra projede elle değişiklik yapılmış.")
        self._spawn(run["id"], self._think)
        return run

    def approve(self, run_id: str, plan_id: str, revision: int, decision: str) -> dict:
        run = self.store.run(run_id)
        plan = Plan.model_validate(run["plan"]) if run["plan"] else None
        if run["status"] != S.AWAITING_APPROVAL or not plan or plan.id != plan_id:
            raise Conflict("Bu plan artık onay beklemiyor.")
        if revision != plan.base_revision:
            raise StaleRevision("Onay farklı bir proje sürümü için verilmiş.")
        approved = decision == "approve"
        with self.lock, self.store.db.tx():
            if not self.store.move_run(run_id, {S.AWAITING_APPROVAL}, S.RUNNING if approved else S.CANCELLED):
                raise Conflict("Bu plan artık onay beklemiyor.")
            self.store.emit(run_id, "approval.resolved", decision=decision)
            if not approved:
                self.store.emit(run_id, "run.cancelled", message="Plan reddedildi; projede değişiklik yapılmadı.")
                self._evaluate(run_id)
                self._forget(run_id)
            else:
                self.cancels.setdefault(run_id, threading.Event())
        if approved:
            self._spawn(run_id, lambda r: self._apply(r, plan, approved=True))
        return self.store.run(run_id)

    def cancel(self, run_id: str) -> dict:
        self.store.run(run_id)
        with self.lock, self.store.db.tx():
            waiting = self.store.move_run(run_id, {S.AWAITING_APPROVAL}, S.CANCELLED)
            if waiting:
                self.store.emit(run_id, "run.cancelled", message="Durduruldu; projede değişiklik yapılmadı.")
                self._evaluate(run_id)
                self._forget(run_id)
            elif run_id in self.cancels:
                self.cancels[run_id].set()
        return self.store.run(run_id)

    def close(self) -> None:
        for c in list(self.cancels.values()):
            c.set()

    # --- iş parçacığı ------------------------------------------------------
    def _spawn(self, run_id: str, work: Callable[[dict], None]) -> None:
        self.cancels.setdefault(run_id, threading.Event())

        def body():
            try:
                work(self.store.run(run_id))
            except ProviderCancelled:
                self._finish(run_id, S.CANCELLED, "Durduruldu; projede yeni değişiklik yapılmadı.")
            except BudgetExceeded as e:
                self.store.emit(run_id, "budget.limit", message=str(e))
                self._finish(run_id, S.AWAITING_HUMAN, str(e))
            except (AuralithError, ProviderError) as e:
                self._finish(run_id, S.FAILED, str(e), error=e)
            except Exception as e:
                log.exception("run %s", run_id)
                self._finish(run_id, S.FAILED, "Beklenmeyen hata. Ayrıntı günlükte.", error=e)
            finally:
                with self.lock:
                    if self.store.run(run_id)["status"] not in ACTIVE:
                        self._forget(run_id)
        threading.Thread(target=body, name=run_id, daemon=True).start()

    def _forget(self, run_id: str) -> None:
        self.cancels.pop(run_id, None)
        self.before.pop(run_id, None)

    def _evaluate(self, run_id: str) -> None:
        if self.evaluate and self.config().memory.vault_write:
            try:
                self.evaluate(self.store.run(run_id))
            except Exception:
                log.exception("Değerlendirme yazılamadı")

    def _diagnose(self, run_id: str, status: RunStatus, message: str, technical: bool, error: Exception | None) -> None:
        """Son olaydan önce çalışır: panel, çalışma bitince akışı kapatır."""
        run = self.store.run(run_id)
        cancel = self.cancels.get(run_id)
        if not self.doctor or run["status"] not in ACTIVE or (cancel and cancel.is_set()) or _command(run["prompt"]):
            return
        try:
            events = self.store.events(run_id)
            # İş başka modele geçip bitse de bozulan model sessiz kalmasın
            silent = next((e.data["message"] for e in reversed(events)
                           if e.type == "task.completed" and not e.data.get("ok") and e.data.get("message")), "")
            said = self.doctor.worked(run) if status == S.DONE else None
            if technical or (status == S.DONE and not said and silent):
                steps = [f"{e.type} {e.data.get('message') or ''}".strip() for e in events
                         if e.type not in ("plan.ready", "beat.heard", "audio.heard", "memory.learned")]

                def ask(prompt: str) -> str:
                    return self._complete(run, Role.DIAGNOSIS, "Sorunun nedeni araştırılıyor", prompt, [], time.monotonic() + 90)
                said = self.doctor.failed(run, message if technical else silent, error, steps, None if isinstance(error, ProviderError) else ask)
            if said:
                self.store.emit(run_id, "diagnosis.ready", **said)
        except Exception:
            log.exception("sorun analizi")

    def _finish(self, run_id: str, status: RunStatus, message: str, *, technical: bool = False,
                error: Exception | None = None) -> None:
        """`technical`: çalışma kullanıcıya kalsa da nedeni araştırılacak bir hata."""
        failed = status == S.FAILED
        self._diagnose(run_id, status, message, technical or failed, error)
        text = {"error": message} if failed else {"summary": message}
        with self.store.db.tx():  # bitiş durumu ve son olay birlikte görünür
            if self.store.move_run(run_id, ACTIVE, status, **text):
                kind = {S.FAILED: "run.failed", S.CANCELLED: "run.cancelled"}.get(status, "run.completed")
                self.store.emit(run_id, kind, message=message, status=status)
                self._evaluate(run_id)

    # --- düşünme -----------------------------------------------------------
    def allowed(self, provider: str) -> bool:
        """Kullanıcı verisinin bu sağlayıcıya gitmesine izin verdi mi; yerel sağlayıcı izin istemez."""
        p = self.providers.get(provider)
        return bool(p) and (not getattr(p, "cloud", False) or self.config().privacy.consents.get(provider, False))

    def _call(self, run: dict, role: str, ref: ModelRef, reason: str, memory_ids: list[str], work: Callable) -> str:
        """Tek model çağrısı: görev kaydı, kullanım ve olaylar."""
        rid, name = run["id"], ref.model or "varsayılan"
        if not self.allowed(ref.provider):  # izin çalışma sırasında kapatılmış olabilir
            raise ProviderError(f"{ref.provider} için veri izni kapalı.")
        tid = self.store.start_task(rid, role, ref.provider, name, prompts.VERSION, reason, memory_ids)
        self.store.emit(rid, "task.started", task_id=tid, role=role, provider=ref.provider, model=ref.model, reason=reason)
        t0, done, error = time.monotonic(), None, ""
        try:
            done = work()
            return done.text
        except ProviderError as e:
            error = str(e)
            raise
        finally:
            self.store.add_usage(rid, tid, ref.provider, name, done and done.input_tokens, done and done.output_tokens,
                                 time.monotonic() - t0)
            self.store.end_task(tid, "completed" if done else "failed", error)
            self.store.emit(rid, "task.completed", task_id=tid, role=role, provider=ref.provider, ok=bool(done),
                            **({"message": error} if error else {}))

    def _complete(self, run: dict, role, reason: str, prompt: str, memory_ids: list[str], deadline: float) -> str:
        cfg, cancel = self.config(), self.cancels[run["id"]]
        last: ProviderError | None = None
        connected = [p for p in self.connected() if self.allowed(p)]
        shared = routing.share(run["prompt"], role, connected, self.store.recent_calls()) if cfg.models.auto_share else []
        refs = routing.models_for(cfg, role, run["provider"], shared)
        if cfg.models.auto_share and not any(self.allowed(r.provider) for r in refs) and not run["provider"]:
            refs = [ModelRef(provider=p) for p in connected or self.providers if self.allowed(p)]  # tek modelle de çalışılır
        for ref in refs:
            provider = self.providers.get(ref.provider)
            if not provider:
                last = ProviderError(f"{ref.provider} sağlayıcısı tanımlı değil.")
                continue
            if not self.allowed(ref.provider):
                last = last or ProviderError(f"{provider.label} için veri izni vermedin. Ayarlar > Gizlilik'ten açabilirsin.")
                continue
            for attempt in range(2):
                used = self.store.run(run["id"])["calls_used"]
                left = deadline - time.monotonic()
                if used >= run["budget"]["max_calls"]:
                    raise BudgetExceeded(f"Model çağrısı sınırı doldu ({used}). Son durum kayıtlı.")
                if left <= 0:
                    raise BudgetExceeded("Süre sınırı doldu. Son durum kayıtlı.")
                try:
                    return self._call(run, role, ref, reason, memory_ids, lambda: provider.complete(
                        prompt, ref.model, min(left, cfg.execution.model_timeout_seconds), cancel))
                except ProviderCancelled:
                    raise
                except ProviderError as e:
                    last = e
                if not isinstance(last, ProviderBusy):
                    break
                if attempt == 0 and cancel.wait(self.retry_wait):
                    raise ProviderCancelled("Durduruldu.")
        raise last or ProviderError("Kullanılabilir model yok.")

    def _history(self, run: dict) -> list[dict]:
        rows = [r for r in self.store.runs(run["project_id"]) if r["id"] != run["id"] and not _command(r["prompt"])][:4]
        return [{"istek": _names(r["prompt"])[:500],
                 "öneri": _names(r["plan"]["proposal"]["summary"])[:400] if r["plan"] else "",
                 # hata metinleri yerel dosya yolu içerebilir; modele yalnız sonuç türü gider
                 "sonuç": _names(r["summary"])[:400] if r["status"] == S.DONE else OUTCOME.get(r["status"], "")}
                for r in reversed(rows)]

    def _last_applied(self, run: dict) -> dict | None:
        """Yorum ancak bir önceki çalışma projeyi değiştirdiyse o değişikliğe aittir."""
        last = next((r for r in self.store.runs(run["project_id"]) if r["id"] != run["id"]
                     and not _command(r["prompt"])), None)
        done = last and last["status"] == S.DONE and last["plan"] and last["plan"]["proposal"]["operations"]
        return last if done else None

    def _think(self, run: dict, feedback: str = "", metrics: dict | None = None,
               deadline: float | None = None, touched: dict[str, set[int]] | None = None) -> None:
        """`touched`: bu çalışmanın yazdığı yerler; doluysa kendi beat'ini düzeltme turudur."""
        rid, budget = run["id"], run["budget"]
        if not self.store.move_run(rid, {S.QUEUED, S.RUNNING}, S.RUNNING):
            return
        if self.cancels[rid].is_set():
            raise ProviderCancelled("Durduruldu.")
        if self.command and (action := _command(run["prompt"])):
            return self._finish(rid, S.DONE, self.command(run, action))
        unresolved = "" if touched else feedback  # yalnız sorunlu render sonrası dolu gelir
        deadline = deadline or time.monotonic() + budget["max_seconds"]
        req = RunRequest(prompt=run["prompt"], mode=run["mode"], scope=Scope(**run["scope"]))
        role, reason = routing.route(req.prompt)
        hits = self.memory(req.prompt)
        if metrics is None:
            metrics = self._last_metrics(run["project_id"])
        liked = "\n".join(h.snippet for h in hits if h.kind == "habits" or "beğendi" in h.snippet)
        library = self.library.prompt(req.prompt, role, rid, liked=liked) if self.library else {}
        layout = self.gateway.layout() if role == Role.PRODUCER else None
        params = self.gateway.plugin_state()
        reviewed, asked, refused = False, [], None
        heard = False
        audition = bool(self._ear())

        def ask() -> tuple[dict, Snapshot, str]:
            project = self.store.project(run["project_id"])
            snap = self.store.snapshot(project["active_revision_id"])
            return project, snap, self._complete(run, role, reason, prompts.build(
                role, req, snap, self.gateway.capabilities(), hits, metrics, self._history(run), feedback,
                library, layout, can_listen=not heard, can_audition=audition, params=params,
                written=self.store.written_notes(run["project_id"])), [h.note_id for h in hits], deadline)
        for left in range(budget["max_revisions"], -1, -1):
            project, snap, text = ask()
            try:
                proposal = prompts.parse(text)
                if ops.file_plan(proposal) and req.mode != Mode.READ_ONLY and \
                        (why := self.gateway.no_file()):  # yalnız playlist dosyadan değişir; uzun plan ve onaydan önce söylenir
                    return self._finish(rid, S.AWAITING_HUMAN, why)
                if proposal.listen and not heard:  # çalışma başına bir kez
                    heard = True
                    metrics, feedback = self._hear(run, proposal.listen, metrics, deadline)
                    project, snap, text = ask()
                    proposal = prompts.parse(text)
                if proposal.audition and audition:  # çalışma başına bir kez
                    audition = False
                    feedback = self._audition(run, proposal.audition, library, deadline, proposal.summary)
                    project, snap, text = ask()
                    proposal = prompts.parse(text)
                if self.library:
                    self.library.check(proposal, library)
                plan = self.gateway.plan(rid, project, proposal, req.scope, req.mode)
            except (ValueError, Invalid, Forbidden) as e:
                feedback = str(e)
                continue
            if self.config().execution.critic_review and plan.risk >= Risk.R2 and not reviewed:
                reviewed = True
                fixes, notes = self._criticize(run, req, snap, plan, metrics, deadline)
                if fixes and left:
                    feedback = "Bağımsız eleştirmen şunları istedi: " + "; ".join(fixes)
                    asked, refused = fixes, plan.proposal.operations
                    continue
                self._note(plan, [f"İkinci görüş: {x}" for x in fixes + notes])
            break
        else:
            raise BudgetExceeded(f"Model geçerli bir plan üretemedi: {feedback}")
        if asked:
            same = plan.proposal.operations == refused
            self._note(plan, [("İkinci görüşün istediği düzeltme yapılmadı: " if same else
                               "İkinci görüş üzerine plan değişti, düzeltmeyi kontrol et: ") + x for x in asked])
        if self.cancels[rid].is_set():
            raise ProviderCancelled("Durduruldu.")
        if touched:  # kullanıcının yorumu ilk turda işlendi
            plan.proposal.verdict = None
        judged = self._last_applied(run) if plan.proposal.verdict else None
        if judged:
            learned = self.learn(judged, plan.proposal.verdict, req.prompt)
            if learned:
                self.store.emit(rid, "memory.learned", message=learned)
        if plan.proposal.verdict == "undo" and req.mode != Mode.READ_ONLY:  # plandaki işlemler eski duruma göredir
            if not judged:
                return self._finish(rid, S.DONE, "Geri alınacak bir değişiklik bulamadım.")
            try:
                result = self.gateway.undo(run["project_id"], judged["base_revision"])
                self.store.emit(rid, "project.undone", message=result)
                return self._finish(rid, S.DONE, result)
            except AuralithError as e:
                return self._finish(rid, S.AWAITING_HUMAN, str(e), technical=not isinstance(e, Conflict), error=e)
        if judged and plan.proposal.verdict == "liked" and req.mode != Mode.READ_ONLY:
            try:
                said = self.gateway.save(run["project_id"])
            except AuralithError as e:
                said = str(e)
            self.store.emit(rid, "project.saved", message=said)
            plan.proposal.summary = f"{plan.proposal.summary[:3000]}\n\n{said[:900]}"
        if not plan.proposal.operations:
            if plan.proposal.samples:  # panel kiti çalışma kaydından okur
                self.store.move_run(rid, {S.RUNNING}, S.RUNNING, plan=plan)
            if unresolved:
                return self._finish(rid, S.AWAITING_HUMAN, f"{plan.proposal.summary}\n\nDüzelmeyen sorun. {unresolved}")
            return self._finish(rid, S.DONE, plan.proposal.summary)
        # Onaylanan beat'in kendi seslerini düzeltmek için yeniden sorulmaz; başka yere dokunan plan yine onay bekler.
        wait = plan.needs_approval and req.mode != Mode.READ_ONLY and not (touched and _within(plan, touched))
        self.store.emit(rid, "plan.ready", revision=plan.base_revision, plan_id=plan.id, risk=plan.risk,
                        message=plan.proposal.summary)
        if req.mode == Mode.READ_ONLY:
            self.store.move_run(rid, {S.RUNNING}, S.RUNNING, plan=plan)
            return self._finish(rid, S.DONE, "Salt okunur mod: öneri uygulanmadı.")
        with self.lock, self.store.db.tx():
            if self.cancels[rid].is_set():
                raise ProviderCancelled("Durduruldu.")
            self.store.move_run(rid, {S.RUNNING}, S.AWAITING_APPROVAL if wait else S.RUNNING, plan=plan,
                                base_revision=run["base_revision"] if touched else plan.base_revision, seconds_left=deadline - time.monotonic())
            if wait:
                self.store.emit(rid, "approval.requested", plan_id=plan.id, risk=plan.risk)
        if not wait:
            self._apply(self.store.run(rid), plan, approved=bool(touched), touched=touched)

    @staticmethod
    def _note(plan: Plan, lines: list[str]) -> None:
        plan.proposal.uncertainties = (lines + plan.proposal.uncertainties)[:50]

    def _criticize(self, run, req, snap, plan, metrics, deadline) -> tuple[list[str], list[str]]:
        """İkinci görüş yardımcıdır: alınamazsa plan yine kullanıcıya gider, eksik açıkça yazılır."""
        try:
            return prompts.parse_critic(self._complete(
                run, Role.CRITIC, "Orta ya da yüksek riskli plan", prompts.build_critic(req, snap, plan, metrics),
                [], deadline))
        except ProviderCancelled:
            raise
        except (ProviderError, ValueError, BudgetExceeded) as e:
            return [], [f"alınamadı ({e})"]

    def _until_stopped(self, run: dict, plan: Plan) -> bool:
        """Çalan şarkıyı haber verip durdurur; yeniden çalınırsa ya da menü açıksa bekler. Bekleme çalışmanın süresinden yenmez."""
        if self.gateway.must_stop(plan):
            self.store.emit(run["id"], "playback.waiting", message="Değişikliği uygulamak için şarkıyı durduruyorum.")
            self.gateway.stop_playback()
        why = self.gateway.busy(plan)
        if not why:
            return not self.cancels[run["id"]].is_set()
        self.store.emit(run["id"], "playback.waiting", message=f"{why} O zaman değişikliği uygulayacağım.")
        end, quiet = time.monotonic() + PLAYBACK_WAIT, 0
        while quiet < 2 and time.monotonic() < end:  # iki sakin yoklama: kısa duraklamada araya girme
            if self.cancels[run["id"]].wait(self.retry_wait):
                return False
            quiet = 0 if self.gateway.busy(plan) else quiet + 1
        return quiet >= 2

    # --- uygulama ----------------------------------------------------------
    def _spot(self, run: dict, plan: Plan, touched: dict[str, set[int]] | None) -> dict | None:
        """Değişikliğin duyulacağı yer: yazılan pattern, yoksa modelin bu çalışmada dinlediği yer."""
        if not self._judges() or run["mode"] == Mode.READ_ONLY or ops.file_plan(plan.proposal) or \
                self.gateway.capabilities().get("audio.capture", Capability()).support != Support.SUPPORTED:
            return None
        if touched and run["id"] in self.before:
            return self.before[run["id"]][0]
        wrote = [op.pattern for op in plan.proposal.operations if op.type == "write_notes" and op.notes]
        if wrote:
            return {"pattern": wrote[-1]}
        if all(op.type in SILENT_OPS for op in plan.proposal.operations):
            return None
        heard = [e.data["spot"] for e in self.store.events(run["id"]) if e.type == "audio.capture" and "spot" in e.data]
        return heard[-1] if heard else None

    def _take(self, run: dict, spot: dict) -> tuple:
        project, path, _ = self.gateway.capture(CHECK_SECONDS, spot.get("start_bar", 1), run["project_id"], spot.get("pattern"))
        try:
            return read_wav(path)
        finally:
            path.unlink(missing_ok=True)

    def _hear_before(self, run: dict, plan: Plan, spot: dict) -> None:
        """Değişiklikten önceki hâl; yeni pattern'de ya da sessizlikte karşılaştırma yapılmaz."""
        snap, old = self.store.snapshot(self.store.project(run["project_id"])["active_revision_id"]), None
        if "pattern" not in spot or any(p.index == spot["pattern"] for p in snap.patterns):
            self.store.emit(run["id"], "audio.capture", message="Değiştirmeden önceki hâlini kaydediyorum.")
            try:
                old = self._take(run, spot)
            except (AuralithError, OSError, ValueError) as e:
                log.info("önceki hâl kaydedilemedi: %s", e)
        self.before[run["id"]] = (spot, old)

    def _keep(self, run: dict, takes: dict, gain: float, sr: int) -> dict:
        """Dinletilen kayıtlar panelden de dinlenebilsin; yazılamazsa çalışma sürer. {ad: {id, peaks}}"""
        out, pid = {}, run["project_id"]
        try:
            for name, x in takes.items():
                path = self.store.artifact_folder(pid) / f"{new_id('take')}.wav"
                write_wav(path, x * gain, sr)
                loud = abs(x * gain).reshape(len(x), -1).max(axis=1)
                step = max(1, len(loud) // PEAKS)
                out[name] = {"id": self.store.add_artifact(pid, None, "take", path)["id"],
                             "peaks": [round(float(loud[i * step:(i + 1) * step].max(initial=0)), 2) for i in range(PEAKS)]}
            self.store.drop_takes(pid, TAKES)
        except (AuralithError, OSError, ValueError) as e:
            log.info("karşılaştırma kaydı saklanamadı: %s", e)
        return out

    def _check_beat(self, run: dict, plan: Plan, done: str, deadline: float, touched: dict[str, set[int]] | None) -> bool:
        """Yeni hâli eskisiyle birlikte dinletir; uymuyorsa düzelttirir ya da kullanıcıya sorar.

        True: çalışmayı bu adım bitirdi."""
        rid = run["id"]
        if rid not in self.before:
            return False
        spot, old = self.before[rid]
        touched = {k: (touched or {}).get(k, set()) | v for k, v in _places(plan).items()}
        rounds = sum(e.type == "beat.heard" for e in self.store.events(rid))
        try:
            self.store.emit(rid, "audio.capture", message="Yeni hâlini dinliyorum.")
            new, sr = self._take(run, spot)
            peak = max([float(abs(new).max()), *([float(abs(old[0]).max())] if old else []), 1e-9])  # ortak kazanç: seviye farkı duyulsun
            files = {"yeni.wav": new, **({"eski.wav": old[0]} if old else {})}
            snap = self.store.snapshot(self.store.project(run["project_id"])["active_revision_id"])
            names = [c.name for c in snap.channels if c.index in touched["channel"] and not c.muted]
            beat = self._rhythm(run, plan, spot, snap, touched, deadline)

            def fill(folder: Path) -> None:
                for name, x in files.items():
                    write_wav(folder / name, x * (0.89 / peak), sr)
            said, heard = self._judge(run, "Eski ve yeni hâl karşılaştırılıyor" if old else "Yazılan beat dinleniyor",
                                      prompts.LISTEN_CHANGE.format(
                                          request=run["prompt"][:500], sounds=", ".join(names)[:500],
                                          plan=plan.proposal.summary[:600],
                                          compare=prompts.COMPARE if old else ""), list(files), fill, deadline)
            said, groove = said[:1500], beat()
        except ProviderCancelled:
            raise
        except (AuralithError, ProviderError, BudgetExceeded, OSError, ValueError) as e:
            log.info("yeni hâl dinlenemedi: %s", e)
            return False
        verdict, _, why = said.partition("\n")
        good, ask = "GEÇER" in verdict, "SOR" in verdict
        if groove:  # kulak beğense de ritim hatası düzeltilir
            good, ask, why = False, False, f"{why.strip()}\nRitim: {groove}"
        fix = not good and not ask and rounds < SELF_CHECKS
        self.store.emit(rid, "beat.heard", ok=good, comment=_names(why.strip() or verdict),
                        takes=self._keep(run, {"new": new, **({"old": old[0]} if old else {})}, 0.89 / peak, sr),
                        message=f"Yeni hâlini {'dinledim' if heard else 'ölçümle değerlendirdim'}, " + (
            "yerinde." if good else "düzeltiyorum." if fix else "sana soruyorum."))
        if good:
            return False
        if not fix:
            self._finish(rid, S.DONE, f"{done}\n\nDinleyince emin olamadım:\n{why.strip()}\n\n"
                         "Böyle kalsın mı, düzelteyim mi, geri mi alayım?")
            return True
        try:
            self._think(self.store.run(rid), f"Planın uygulandı ve dinletildi ({spot}): {why.strip()}\n"
                        "Yalnız bu değişikliği düzelt: duyulmayan sesin seviyesini aç, baskını kıs, zayıf sesi başka adayla "
                        "değiştir (eskisini sustur, o kanaldaki notalarını sil), gerekirse vuruşları değiştir. DURUM uygulanmış hâldir.",
                        None, deadline, touched)
        except ProviderCancelled:
            raise
        except (AuralithError, ProviderError, BudgetExceeded) as e:  # ilk hâli projede duruyor
            self._finish(rid, S.DONE, f"{done}\n\nDinleyince düzeltmek istedim ama tamamlayamadım: {e}\n{why.strip()}")
        return True

    def _apply(self, run: dict, plan: Plan, approved: bool, touched: dict[str, set[int]] | None = None) -> None:
        rid, mode, cancel = run["id"], Mode(run["mode"]), self.cancels[run["id"]]
        out, spot = None, self._spot(run, plan, touched)
        if spot and rid not in self.before and self._until_stopped(run, plan):
            self._hear_before(run, plan, spot)
        for _ in range(5):  # beklemeden sonra araya menü ya da çalma girerse yeniden beklenir
            if not self._until_stopped(run, plan):
                break
            deadline = time.monotonic() + (
                run["budget"]["max_seconds"] if run["seconds_left"] is None else run["seconds_left"])

            def late() -> bool:
                return time.monotonic() >= deadline
            try:
                out = self.gateway.execute(
                    plan, run["project_id"], Scope(**run["scope"]), mode, approved=approved,
                    cancelled=lambda: cancel.is_set() or late(), emit=lambda t, **k: self.store.emit(rid, t, **k))
                break
            except DawBusy:
                continue
        if out is None:
            return self._finish(rid, S.CANCELLED if cancel.is_set() else S.FAILED,
                                "Durduruldu; projede değişiklik yapılmadı." if cancel.is_set() else
                                "FL Studio uzun süre meşgul kaldı; projede değişiklik yapılmadı. Çalan şarkı ya da açık menü varsa kapatıp isteğini yeniden yaz.")
        if out.status == "cancelled" and not cancel.is_set():
            raise BudgetExceeded(f"Süre sınırı doldu. {out.message}")
        if out.status != "applied":
            status = {"cancelled": S.CANCELLED, "restored": S.FAILED}.get(out.status, S.AWAITING_HUMAN)
            return self._finish(rid, status, out.message, technical=out.status == "needs_human",
                                error=DawError("; ".join(out.details)) if out.details else None)
        summary = out.message
        if spot and self._check_beat(run, plan, summary, deadline, touched):
            return
        if mode != Mode.AUTONOMOUS:
            return self._finish(rid, S.DONE, summary)
        if late():
            raise BudgetExceeded(f"Süre sınırı doldu; render alınmadı. {out.message}")
        artifact = self.render(out.revision["id"], run_id=rid, timeout=min(300, deadline - time.monotonic()))
        errors = [p["message"] for p in artifact["analysis"]["metrics"].get("problems", [])
                  if p["severity"] == "error"]
        rounds = sum(e.type == "plan.ready" for e in self.store.events(rid))
        if cancel.is_set():
            return self._finish(rid, S.CANCELLED, f"Durduruldu. {out.message}")
        if errors and rounds <= run["budget"]["max_revisions"]:
            return self._think(self.store.run(rid), "Render ölçümü: " + "; ".join(errors),
                               artifact["analysis"]["metrics"], deadline)
        if errors:
            return self._finish(rid, S.AWAITING_HUMAN, f"{summary}\n\nÖlçümde kalan sorun: {'; '.join(errors)}")
        self._finish(rid, S.DONE, summary + "\n\nRender ölçüldü; teknik hata yok. Son dinleme ve onay sende.")

    # --- ses ---------------------------------------------------------------
    def _last_metrics(self, project_id: str) -> dict | None:
        """Yalnız şu anki revizyona ait ölçüm; eskisi yanıltır."""
        rev = self.store.project(project_id)["active_revision_id"]
        for a in self.store.artifacts(project_id):
            if a["kind"] == "render" and a["revision_id"] == rev and a["analysis"]:
                return a["analysis"]["metrics"]
        return None

    def render(self, revision_id: str, run_id: str | None = None, timeout: float = 300) -> dict:
        project, path = self.gateway.render(revision_id, timeout)
        return self.register(project["id"], revision_id, path, run_id)

    def _hear(self, run: dict, want: ListenRequest, metrics: dict | None,
              deadline: float) -> tuple[dict | None, str]:
        """FL'yi kaydeder, ölçer ve izin varsa dinletir. Olmazsa model nedenini kullanıcıya söyler."""
        rid = run["id"]
        if self.store.run(rid)["calls_used"] >= run["budget"]["max_calls"]:
            raise BudgetExceeded("Model çağrısı sınırı doldu; şarkı dinlenmedi.")
        if deadline - time.monotonic() < want.seconds + 5:
            raise BudgetExceeded("Kalan süre şarkıyı dinlemeye yetmiyor.")
        self.store.emit(rid, "audio.capture",
                        spot={"pattern": want.pattern} if want.pattern else {"start_bar": want.start_bar},
                        message=f"Pattern {want.pattern} dinleniyor." if want.pattern else
                        f"Şarkı {want.start_bar}. ölçüden {want.seconds:.0f} sn dinleniyor.")
        try:
            project, path, at = self.gateway.capture(
                want.seconds, want.start_bar, run["project_id"], want.pattern)
        except Conflict:
            raise
        except AuralithError as e:
            return metrics, f"Şarkı dinlenemedi: {e} Kullanıcıya bunu söyle."
        # Kayıt, Windows'un FL için ses düzeyinden geçer: mutlak seviye mix'i göstermez, tepe eşitlenir.
        x, sr = read_wav(path)
        x *= 0.89 / max(float(abs(x).max()), 1e-9)
        write_wav(path, x, sr, "32f", overwrite=True)
        note = "Seviye eşitlendi: LUFS ve tepe mix'in gerçek seviyesi değildir"
        art = self.register(project["id"], project["active_revision_id"], path,
                            extra={"kayıt": {"başlangıç_ölçüsü": at, "saniye": want.seconds, "not": note}})
        out = {**art["analysis"]["metrics"], "dinleme": self._listen(run, x, sr, deadline)}
        self.store.emit(rid, "audio.heard", comment=_names(out["dinleme"]))
        self.store.add_analysis(art["id"], analysis.ALGORITHM_VERSION, out)
        return out, ""

    def _listen(self, run: dict, x, sr: int, deadline: float) -> str:
        if not self.config().privacy.cloud_audio:
            return "Yapılmadı: kaydın yapay zekâya gönderilmesi kapalı. Kullanıcı Ayarlar > Gizlilik'ten açabilir."
        if not self._ear():
            return "Yapılmadı: seçili dinleyici sağlayıcı ses dinleyemiyor."

        def fill(folder: Path) -> None:
            write_wav(folder / "mix.wav", x[:sr * LISTEN_SECONDS], sr)
        try:
            return self._hearing(run, "Şarkı dinleniyor", prompts.HEAR.format(files="mix.wav") + prompts.LISTEN, fill,
                                 deadline)[:1500]
        except (ProviderError, BudgetExceeded) as e:
            if isinstance(e, ProviderCancelled):
                raise
            return f"Yapılamadı; yalnız ölçüm var. {e if isinstance(e, BudgetExceeded) else ''}".strip()

    def _audition(self, run: dict, ids: list[str], library: dict, deadline: float, aim: str) -> str:
        """Aday sesleri dinletir, duyulanı listeye ekler. Dönen metin yalnız dinletilemediyse doludur."""
        files = {}
        for sid, f in self.library.to_hear(ids, library).items():
            try:
                got = ears.audio(f)
            except OSError:
                got = None
            if got:
                files[f"{len(files) + 1:02}{got[1]}"] = (sid, f, got[0])  # dosya adı kulağı yanıltmasın
        if not files:
            return ""

        def hear(names: list[str]) -> dict[str, str]:
            def fill(folder: Path) -> None:
                for name in names:
                    (folder / name).write_bytes(files[name][2])
            ask = prompts.AUDITION.format(files=", ".join(names), request=f"{run['prompt'][:500]} / {aim[:500]}")
            return prompts.parse_audition(self._hearing(run, f"{len(names)} ses dinleniyor", ask, fill, deadline), names)
        try:
            said = hear(list(files))
        except ProviderCancelled:
            raise
        except BudgetExceeded:
            said = {}
        except ProviderError:  # tek bozuk dosya bütün isteği düşürür: yarılardan biri kurtulur
            said = {}
            names = list(files)
            for part in (names[::2], names[1::2]) if len(names) > 1 else ():
                try:
                    said |= hear(part)
                except ProviderCancelled:
                    raise
                except (ProviderError, BudgetExceeded):
                    continue
        try:
            self.library.remember({files[n][0]: (files[n][1], text) for n, text in said.items()}, library)
        except OSError:
            log.exception("dinlenen sesler saklanamadı")
        return "" if said else "Sesler dinlenemedi; adlarına göre seç ve bunu uncertainties'e yaz."

    def _judges(self) -> list[tuple[ModelRef, bool]]:
        """Sonucu değerlendirebilecek modeller, sırayla: seçili dinleyici, Gemini, Codex, Claude. İkinci değer: sesi duyar mı."""
        first, online = self.config().models.listener, self.connected()
        refs = [first, *(ModelRef(provider=p) for p in routing.SHARED if p != first.provider and p in online)]
        hears = [(r, self.config().privacy.cloud_audio and hasattr(self.providers[r.provider], "listen"))
                 for r in refs if self.allowed(r.provider)]
        return [(r, h) for r, h in hears if h or r.provider in online]

    def _ear(self) -> ModelRef | None:
        """İzin varsa ses dinleyebilen ilk model."""
        return next((r for r, hears in self._judges() if hears), None)

    def _room(self, run: dict, deadline: float, calls: int = 2) -> float:
        """Kalan süre; yanıt için de bir çağrı ayrılır."""
        if run["budget"]["max_calls"] - self.store.run(run["id"])["calls_used"] < calls:
            raise BudgetExceeded("Model çağrısı sınırı yetmiyor.")
        left = min(120, deadline - time.monotonic())
        if left <= 0:
            raise BudgetExceeded("Süre sınırı doldu.")
        return left

    def _hearing(self, run: dict, reason: str, prompt: str, fill: Callable[[Path], None], deadline: float,
                 ref: ModelRef | None = None) -> str:
        ref = ref or self._ear()
        if not ref or not self.config().privacy.cloud_audio:  # izin çalışma sırasında kapatılmış olabilir
            raise ProviderError("Dinleme izni kapalı.")
        left = self._room(run, deadline)
        with tempfile.TemporaryDirectory(prefix="auralith-dinle-", ignore_cleanup_errors=True) as folder:
            fill(Path(folder))
            return self._call(run, "listener", ref, reason, [], lambda: self.providers[ref.provider].listen(
                Path(folder), prompt, ref.model, left, self.cancels[run["id"]])).strip()

    def _judge(self, run: dict, reason: str, prompt: str, files: list[str], fill: Callable[[Path], None],
               deadline: float) -> tuple[str, bool]:
        """Sesi duyan modele dinletir; olmazsa sıradaki model yerel ölçümden karar verir. İkinci değer: ses duyuldu mu."""
        last: Exception | None = None
        report = ""
        for ref, hears in self._judges():
            try:
                if hears:
                    return self._hearing(run, reason, prompts.HEAR.format(files=", ".join(files)) + prompt, fill, deadline, ref), True
                if not report:
                    with tempfile.TemporaryDirectory(prefix="auralith-olc-", ignore_cleanup_errors=True) as folder:
                        fill(Path(folder))
                        report = json.dumps({n: analysis.analyze(Path(folder) / n) for n in files}, ensure_ascii=False)
                left, ask = self._room(run, deadline), prompts.MEASURED.format(report=report[:20_000]) + prompt
                return self._call(run, "listener", ref, "Ölçüm değerlendiriliyor", [], lambda: self.providers[
                    ref.provider].complete(ask, ref.model, left, self.cancels[run["id"]])).strip(), False
            except ProviderCancelled:
                raise
            except ProviderError as e:
                last = e
        raise last or ProviderError("Sonucu değerlendirecek model yok.")

    def _rhythm(self, run: dict, plan: Plan, spot: dict, snap: Snapshot, touched: dict[str, set[int]],
                deadline: float) -> Callable[[], str]:
        """Yazılan ritmi dinlemeyle aynı anda Claude'a denetletir. Dönen işlev düzeltilecekleri verir, sorun yoksa boş."""
        ref, notes = ModelRef(provider="claude"), self.store.written_notes(run["project_id"]).get(spot.get("pattern"))
        wrote = any(op.type == "write_notes" and op.notes for op in plan.proposal.operations)
        if not wrote or not notes or not self.allowed("claude") or "claude" not in self.connected():
            return lambda: ""
        try:
            left = self._room(run, deadline, 4)  # dinleme, bu denetim, düzeltme ve bir yedek
        except BudgetExceeded:
            return lambda: ""
        ask = prompts.RHYTHM.format(
            request=run["prompt"][:500], bpm=snap.tempo_bpm, names=json.dumps({c.index: c.name for c in snap.channels}, ensure_ascii=False)[:3000],
            changed=sorted(touched["channel"]),
            notes=json.dumps({c: [[n["pitch"], n["start_beat"], n["length_beat"], n["velocity"]] for n in rows]
                              for c, rows in notes.items()})[:20_000])
        said: list[str] = []

        def work() -> None:
            try:
                said.append(self._call(run, Role.RHYTHM, ref, "Ritim denetleniyor", [], lambda: self.providers["claude"].complete(
                    ask, ref.model, left, self.cancels[run["id"]])))
            except Exception as e:  # ikinci görüş yardımcıdır
                log.info("ritim denetlenemedi: %s", e)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def result() -> str:
            thread.join(left + 5)
            verdict, _, why = (said[0].strip() if said else "").partition("\n")
            return _names(why.strip())[:800] if "DÜZELT" in verdict else ""
        return result

    def attach(self, revision_id: str, source: Path) -> dict:
        """Kullanıcının FL'den dışa aktardığı WAV'ı arşive kopyalar; kaynağa dokunmaz."""
        if source.suffix.lower() != ".wav" or not source.is_file():
            raise Invalid("Bir WAV dosyası seç.")
        pid = self.store.revision(revision_id)["project_id"]
        folder = self.store.artifact_folder(pid) / revision_id
        folder.mkdir(exist_ok=True)
        path = folder / f"{new_id('mix')}.wav"
        shutil.copyfile(source, path)
        return self.register(pid, revision_id, path)

    def register(self, project_id: str, revision_id: str, path: Path, run_id: str | None = None,
                 extra: dict | None = None) -> dict:
        qa = render_qa.check_render(path)
        # Sessiz ama sağlam dosya bir ölçüm sonucudur: otonom düzeltme turu onu görmeli.
        if any(not c["ok"] and c["name"] != "signal" for c in qa["checks"]):
            path.rename(path.with_suffix(".partial"))
            raise Invalid("Render tamamlanmış sayılmadı: "
                          + "; ".join(c["detail"] for c in qa["checks"] if not c["ok"]))
        art = self.store.add_artifact(project_id, revision_id, "render", path)
        metrics = {**analysis.analyze(path), **(extra or {})}
        metrics["problems"] = analysis.problems(metrics)
        self.store.add_analysis(art["id"], analysis.ALGORITHM_VERSION, metrics)
        if run_id:
            self.store.emit(run_id, "render.ready", artifact_id=art["id"], message="Render alındı.")
            self.store.emit(run_id, "analysis.ready", artifact_id=art["id"], message="Ses ölçüldü.")
        return self.store.artifact(art["id"])
