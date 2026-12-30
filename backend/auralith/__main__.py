"""Komut satırı: `auralith` servisi başlatır ve paneli açar."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import secrets
import socket
import sqlite3
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from . import __version__
from .core.config import data_dir
from .core.config import load as cfg_load
from .daw.base import DawError

PORT = 47822
IDLE_EXIT = 2 * 3600


def alive(home: Path) -> dict | None:
    """Bu veri klasörünün çalışan servisi varsa bağlantı bilgisi."""
    try:
        link = json.loads((home / "service.json").read_text(encoding="utf-8"))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{int(link['port'])}/v1/projects",
                                     headers={"X-Auralith-Token": link["token"]})
        with opener.open(req, timeout=3) as r:
            return link if r.status == 200 else None
    except (OSError, ValueError, KeyError):
        return None


def bind(port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        s.bind(("127.0.0.1", 0))
    return s


def lock(home: Path):
    """Aynı veri klasöründe ikinci servis (ikinci DAW yazarı) açılmasın."""
    f = open(home / "service.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def serve(home: Path, port: int, open_panel: bool, idle_exit: bool) -> int:
    held = lock(home)
    if held is None:
        for _ in range(20):
            link = alive(home)
            if link:
                if open_panel:
                    webbrowser.open(url(link))
                return 0
            time.sleep(0.5)
        print("Servis bu veri klasöründe zaten açık ama yanıt vermiyor.", file=sys.stderr)
        return 1
    from .api.app import create_app
    from .services import Services

    handler = logging.handlers.RotatingFileHandler(home / "auralith.log", maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    try:
        services, token = Services(home), secrets.token_urlsafe(32)
    except (sqlite3.DatabaseError, ValueError) as e:
        logging.exception("açılış")
        held.close()
        print(f"Kayıtlar ya da ayarlar okunamadı: {e}\nSon yedeği yüklemek için: auralith --restore <yedek.zip>\n"
              f"Yedekler: {home / 'backups'}", file=sys.stderr)
        return 1
    app = create_app(services, token)
    sock = bind(port)
    link = {"port": sock.getsockname()[1], "token": token, "pid": os.getpid()}
    f = home / "service.json"
    f.write_text(json.dumps(link), encoding="utf-8")
    # access_log kapalı: günlükte istek içeriği ve adres tutulmaz
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, server_header=False,
                                           timeout_graceful_shutdown=5))

    def watch():
        while not server.started:
            time.sleep(0.1)
        if open_panel:
            webbrowser.open(url(link))
        while not server.should_exit:
            time.sleep(1)
            if idle_exit and not services.store.active_run() and time.time() - services.last_seen > IDLE_EXIT:
                server.should_exit = True
        app.state.closing.set()  # açık olay akışları kapansın
    threading.Thread(target=watch, daemon=True).start()
    print(f"Auralith {__version__} çalışıyor: {url(link)}", flush=True)
    try:
        server.run(sockets=[sock])
    finally:
        f.unlink(missing_ok=True)
        services.db.close()
        held.close()
    return 0


def restore(home: Path, archive: Path) -> int:
    from .core.errors import AuralithError
    from .storage import maintenance
    held = lock(home)
    if held is None:
        print("Önce çalışan Auralith'i kapat.", file=sys.stderr)
        return 1
    try:
        print(f"Yedek geri yüklendi. Önceki veriler burada: {maintenance.restore(home, archive)}")
        return 0
    except (AuralithError, OSError) as e:
        print(f"Geri yüklenemedi: {e}", file=sys.stderr)
        return 1
    finally:
        held.close()


def bridge(action: str) -> int:
    try:
        from .daw import bridge as fl
        from .daw.flmcp import FlMcpDaw
        if action == "check":
            daw = FlMcpDaw(cfg_load(data_dir()).daw.project_file)
            try:
                lines = fl.check(daw)
            finally:
                daw.close()
        else:
            lines = fl.install() if action == "install" else fl.remove()
    except (ImportError, RuntimeError, OSError) as e:
        print(f"Köprü: {e}", file=sys.stderr)
        return 1
    except DawError as e:
        print(f"FL Studio okunamadı: {e}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


def url(link: dict) -> str:
    return f"http://127.0.0.1:{link['port']}/#t={link['token']}"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="auralith", description="FL Studio için yerel prodüksiyon asistanı")
    p.add_argument("--home", type=Path, help="veri klasörü (varsayılan: %%LOCALAPPDATA%%\\Auralith)")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--no-open", action="store_true", help="paneli tarayıcıda açma")
    p.add_argument("--keep-alive", action="store_true", help="boştayken kapanma")
    p.add_argument("--restore", type=Path, metavar="YEDEK.zip", help="yedeği geri yükle ve çık")
    p.add_argument("--bridge", choices=("install", "remove", "check"), help="FL Studio köprü betikleri")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    if a.home:
        os.environ["AURALITH_HOME"] = str(a.home)
    if a.bridge:
        return bridge(a.bridge)
    if a.restore:
        return restore(data_dir(), a.restore)
    return serve(data_dir(), a.port, not a.no_open, not a.keep_alive)


if __name__ == "__main__":
    sys.exit(main())
