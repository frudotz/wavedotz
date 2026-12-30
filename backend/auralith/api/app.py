"""Yerel HTTP API. Yalnız loopback; /v1/health dışındaki her istek oturum anahtarı ister."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .. import __version__
from ..audio import ab, mastering
from ..core.config import Config
from ..core.contracts import TERMINAL, FeedbackIn, RunRequest, Strict
from ..core.errors import AuralithError, ConfigChanged, Conflict, Forbidden, Invalid, NotFound
from ..library.samples import MEDIA as SAMPLE_MEDIA
from ..services import CardIn, Services

PROTOCOL = 1
MAX_BODY = 2_000_000
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; media-src blob:; "
       "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PANEL = Path(__file__).resolve().parents[3] / "apps" / "panel"
if not PANEL.is_dir():  # kurulu paket
    PANEL = Path(__file__).resolve().parents[1] / "panel"
MEDIA = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
log = logging.getLogger("auralith")


class Unauthorized(AuralithError):
    status, code = 401, "unauthorized"


class Approve(Strict):
    plan_id: str
    revision: int
    decision: Literal["approve", "reject"]


class Confirm(Strict):
    confirm: bool


class AbIn(Strict):
    a_artifact_id: str
    b_artifact_id: str


class AudioIn(Strict):
    path: Path


class ScanIn(Strict):
    roots: list[Path]


class Review(Strict):
    decision: Literal["confirm", "reject", "deprecate"]


def fail(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status)


def config_tag(c: Config) -> str:
    return '"' + hashlib.sha256(c.model_dump_json().encode()).hexdigest()[:20] + '"'


def create_app(s: Services, token: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        s.start()
        yield
        s.stop()

    app = FastAPI(title="Auralith", version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    closing = threading.Event()
    config_lock = threading.Lock()
    app.state.closing = closing

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        origin = request.headers.get("origin")
        if host not in ("127.0.0.1", "localhost"):  # DNS rebinding
            return fail(403, "host", "Yalnız yerel erişim.")
        if origin and origin != f"http://{request.headers['host']}":
            return fail(403, "origin", "Başka bir siteden gelen istek reddedildi.")
        if request.method in ("POST", "PUT"):
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX_BODY:
                return fail(413, "too_large", "İstek çok büyük ya da boyutu belirsiz.")
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = CSP
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers.setdefault("Cache-Control", "no-store")
        return r

    @app.exception_handler(AuralithError)
    async def known(_, e: AuralithError):
        return fail(e.status, e.code, str(e))

    @app.exception_handler(RequestValidationError)
    async def invalid(_, e: RequestValidationError):
        return fail(422, "invalid", "; ".join(f"{'.'.join(map(str, x['loc'][1:]))}: {x['msg']}"
                                              for x in e.errors()[:5]))

    @app.exception_handler(Exception)
    async def unknown(_, e: Exception):
        log.error("istek hatası", exc_info=e)
        return fail(500, "internal", "Beklenmeyen hata. Ayrıntı günlükte.")

    def auth(x_auralith_token: str = Header(default="")):
        if not hmac.compare_digest(x_auralith_token.encode(), token.encode()):
            raise Unauthorized("Oturum anahtarı geçersiz. Paneli yeniden aç.")
        s.touch()

    def bridge() -> dict:
        return {"name": s.daw.name, "connected": s.daw.connected()}

    def public(run: dict | None) -> dict | None:
        return run and {k: run[k] for k in (
            "id", "project_id", "prompt", "mode", "status", "base_revision", "summary", "error", "plan", "start_at",
            "end_at", "budget", "calls_used", "result_revision_id")}

    @app.get("/v1/health")
    def health():
        return {"app": "auralith", "version": __version__, "protocol": PROTOCOL, "bridge": bridge()}

    v1 = {"dependencies": [Depends(auth)]}

    @app.get("/v1/status", **v1)
    def status():
        pid = s.gateway.last_project
        return {"bridge": bridge(), "providers": s.provider_status(),
                "project": s.store.project(pid) if pid else None, "active_run": public(s.store.active_run())}

    @app.get("/v1/capabilities", **v1)
    def capabilities():
        return {"adapter": s.daw.name, "capabilities": s.gateway.capabilities(),
                "autonomous_allowed": s.gateway.autonomous_allowed()}

    @app.post("/v1/projects/sync", **v1)
    def sync():
        return s.gateway.sync()[0]

    @app.get("/v1/projects", **v1)
    def projects():
        return s.store.projects()

    @app.get("/v1/projects/{pid}/snapshot", **v1)
    def snapshot(pid: str):
        rid = s.store.project(pid)["active_revision_id"]
        return {"revision": s.store.revision(rid), "snapshot": s.store.snapshot(rid)}

    @app.get("/v1/projects/{pid}/revisions", **v1)
    def revisions(pid: str):
        return s.store.revisions(s.store.project(pid)["id"])

    @app.post("/v1/runs", status_code=202, **v1)
    def start_run(req: RunRequest):
        return public(s.engine.start(req))

    @app.get("/v1/runs", **v1)
    def runs(project_id: str | None = None):
        return [public(r) for r in s.store.runs(project_id)]

    @app.get("/v1/runs/{rid}", **v1)
    def run(rid: str):
        return public(s.store.run(rid))

    @app.get("/v1/runs/{rid}/events", **v1)
    async def events(rid: str, request: Request, after: int = Query(default=0, ge=0)):
        await asyncio.to_thread(s.store.run, rid)

        async def stream():
            seq, idle = after, 0.0
            while not closing.is_set() and not await request.is_disconnected():
                # Durum önce okunur: bitişten sonra yazılmış olay kaçmaz.
                over = (await asyncio.to_thread(s.store.run, rid))["status"] in TERMINAL
                rows = await asyncio.to_thread(s.store.events, rid, seq)
                for e in rows:
                    seq = e.seq
                    yield f"id: {e.seq}\ndata: {e.model_dump_json()}\n\n"
                if over and not rows:
                    yield "event: end\ndata: {}\n\n"
                    return
                idle = 0 if rows else idle + 0.15
                if idle > 10:
                    idle = 0
                    yield ": canli\n\n"
                await asyncio.sleep(0.15)
        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/v1/runs/{rid}/approve", **v1)
    def approve(rid: str, b: Approve):
        return public(s.engine.approve(rid, b.plan_id, b.revision, b.decision))

    @app.post("/v1/runs/{rid}/cancel", **v1)
    def cancel(rid: str):
        return public(s.engine.cancel(rid))

    @app.post("/v1/revisions/{rid}/restore", **v1)
    def restore(rid: str, b: Confirm):
        if not b.confirm:
            raise Forbidden("Geri yükleme açık onay ister.")
        return s.gateway.restore(rid)

    @app.post("/v1/revisions/{rid}/render", **v1)
    def render(rid: str):
        return s.engine.render(rid)

    @app.post("/v1/revisions/{rid}/audio", **v1)
    def attach(rid: str, b: AudioIn):
        return s.attach_audio(rid, b.path)

    @app.get("/v1/artifacts", **v1)
    def artifacts(project_id: str):
        return s.store.artifacts(project_id)

    @app.get("/v1/artifacts/{aid}/audio", **v1)
    def audio(aid: str):
        if s.store.artifact(aid)["kind"] not in ("render", "master", "take"):
            raise NotFound("Bu kayıt ses dosyası değil.")
        return FileResponse(s.store.artifact_path(aid), media_type="audio/wav")

    @app.get("/v1/mastering/profiles", **v1)
    def profiles():
        return list(mastering.PROFILES.values())

    @app.post("/v1/artifacts/{aid}/master", **v1)
    def master(aid: str, profile: mastering.DeliveryProfile):
        return s.master(aid, profile)

    @app.post("/v1/backup", **v1)
    def backup():
        return {"path": str(s.backup())}

    @app.post("/v1/import/scan", **v1)
    def import_scan(b: ScanIn):
        return s.import_scan(b.roots)

    @app.post("/v1/import/card", **v1)
    def import_card(b: CardIn):
        return s.import_card(b)

    @app.post("/v1/projects/{pid}/delete", **v1)
    def delete_project(pid: str, b: Confirm):
        return s.delete_project(pid, b.confirm)

    @app.post("/v1/ab", **v1)
    def ab_gains(b: AbIn):
        found = [s.store.artifact(x)["analysis"] for x in (b.a_artifact_id, b.b_artifact_id)]
        if not all(found):
            raise Invalid("Karşılaştırma için iki kaydın da ölçülmüş olması gerekir.")
        return ab.match_gains(found[0]["metrics"], found[1]["metrics"])

    @app.post("/v1/feedback", **v1)
    def feedback(b: FeedbackIn):
        return s.feedback(b)

    @app.get("/v1/memory/search", **v1)
    def search(q: str = Query(max_length=500), genre: str | None = None):
        return s.index.search(q, genre=genre)

    @app.get("/v1/memory/preferences", **v1)
    def preferences():
        return s.preferences.list()

    @app.post("/v1/memory/preferences/{pid}/review", **v1)
    def review(pid: str, b: Review):
        return s.preferences.review(pid, b.decision)

    @app.get("/v1/config", **v1)
    def get_config(response: Response):
        config = s.config
        response.headers["ETag"] = config_tag(config)
        return config

    @app.put("/v1/config", **v1)
    def put_config(c: Config, response: Response, if_match: str | None = Header(default=None)):
        with config_lock:
            if s.store.active_run():
                raise Conflict("Çalışma sürerken ayar değişmez; önce durdur ya da bitmesini bekle.")
            if if_match and if_match != config_tag(s.config):
                raise ConfigChanged("Ayarlar başka bir pencerede değişti. Yenile ve değişikliğini yeniden yap.")
            s.set_config(c)
            response.headers["ETag"] = config_tag(s.config)
            return s.config

    @app.get("/v1/update", **v1)
    def update_status():
        return s.update_status()

    @app.post("/v1/update/check", **v1)
    def update_check():
        return s.check_update()

    @app.post("/v1/update/install", status_code=202, **v1)
    def update_install(b: Confirm):
        if not b.confirm:
            raise Forbidden("Güncelleme açık onay ister.")
        return s.install_update()

    @app.post("/v1/providers/{pid}/login", **v1)
    def login(pid: str):
        p = s.providers.get(pid)
        if not p or not hasattr(p, "open_login"):
            raise NotFound("Sağlayıcı bulunamadı.")
        p.open_login()
        return {"ok": True}

    @app.get("/v1/library", **v1)
    def library():
        return {**s.library.status(), "projects": s.projects.status()}

    @app.post("/v1/library/scan", status_code=202, **v1)
    def library_scan():
        s.library.refresh_soon()
        return {**s.library.status(), "projects": s.projects.status()}

    @app.get("/v1/library/samples", **v1)
    def library_samples(q: str = Query(default="", max_length=200), type: str = "",
                        limit: int = Query(default=50, ge=1, le=500)):
        return s.library.search(q, type, limit)

    @app.get("/v1/library/samples/{sid}/audio", **v1)
    def library_audio(sid: str):
        f = s.library.file(sid)
        if f.suffix.lower() not in SAMPLE_MEDIA:
            raise Invalid("Tarayıcı bu biçimi çalamıyor; FL Studio'da dinle.")
        return FileResponse(f, media_type=SAMPLE_MEDIA[f.suffix.lower()])

    @app.get("/v1/library/plugins", **v1)
    def library_plugins():
        return [{"name": p.name, "kind": p.kind, "external": p.external, "vendor": p.vendor, "role": p.role,
                 "source": p.source} for p in s.library.plugins()]

    @app.post("/v1/runs/{rid}/kit", **v1)
    def kit(rid: str):
        return s.kit(rid)

    @app.get("/v1/usage", **v1)
    def usage():
        return s.store.usage()

    @app.get("/{name:path}")
    def panel(name: str):
        f = (PANEL / (name or "index.html")).resolve()
        if not f.is_relative_to(PANEL.resolve()) or not f.is_file() or f.suffix not in MEDIA:
            raise NotFound("Sayfa yok.")
        return FileResponse(f, media_type=MEDIA[f.suffix])

    return app
