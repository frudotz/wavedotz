"""Komut satırı: `wavedotz` servisi başlatır ve paneli açar."""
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import uvicorn

from . import __version__, update
from .core.config import data_dir
from .core.config import load as cfg_load
from .daw.base import DawError
from .locking import lock

PORT = 47822
IDLE_EXIT = 2 * 3600


def alive(home: Path) -> dict | None:
    """Bu veri klasörünün çalışan servisi varsa bağlantı bilgisi."""
    try:
        link = json.loads((home / "service.json").read_text(encoding="utf-8"))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{int(link['port'])}/v1/projects",
                                     headers={"X-Wavedotz-Token": link["token"]})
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


def show(home: Path, link: dict, browser: bool, icon: bool = False) -> None:
    """Küçük pencere ve ikon; kullanılamıyorsa ya da istenmişse normal tarayıcı sekmesi. `icon`: yalnız ikon."""
    from . import widget
    if icon:
        widget.spawn(home, panel=False)
        return
    try:
        if not browser and widget.spawn(home):
            return
    except OSError:
        logging.exception("küçük pencere açılamadı")
    webbrowser.open(url(link))


def serve(home: Path, port: int, open_panel: bool, idle_exit: bool, browser: bool = False,
          icon: bool = False) -> int:
    held = lock(home)
    if held is None:
        for _ in range(20):
            link = alive(home)
            if link:
                if open_panel:
                    show(home, link, browser, icon)
                return 0
            time.sleep(0.5)
        print("Servis bu veri klasöründe zaten açık ama yanıt vermiyor.", file=sys.stderr)
        return 1
    from .api.app import create_app
    from .services import Services

    handler = logging.handlers.RotatingFileHandler(home / "wavedotz.log", maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    try:
        services, token = Services(home), secrets.token_urlsafe(32)
    except (sqlite3.DatabaseError, ValueError, RuntimeError) as e:
        logging.exception("açılış")
        held.close()
        print(f"Wavedotz açılamadı: {e}\nKayıtlar bozulduysa son yedeği yükle: wavedotz --restore <yedek.zip>\n"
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
            try:
                show(home, link, browser, icon)
            except Exception:  # panel açılmasa da servis kapanışını izlemeye devam et
                logging.exception("panel açılamadı")
        while not server.should_exit:
            time.sleep(1)
            if services.stopping.is_set():
                server.should_exit = True
            if idle_exit and not services.store.active_run() and time.time() - services.last_seen > IDLE_EXIT:
                server.should_exit = True
        app.state.closing.set()  # açık olay akışları kapansın
    threading.Thread(target=watch, daemon=True).start()
    services.restart_args = ["--port", str(port), *([] if idle_exit else ["--keep-alive"]),
                             *(["--browser"] if browser else [])]
    services.watch_updates()
    print(f"Wavedotz {__version__} çalışıyor: {url(link)}", flush=True)
    try:
        server.run(sockets=[sock])
    finally:
        f.unlink(missing_ok=True)
        services.db.close()
        held.close()
    return 0


def auto_update(home: Path, restart: list[str]) -> bool:
    """Kullanıcı açtıysa, son denetimde bulunan sürümü açılıştan önce kurar. Başarısız sürüm yinelenmez."""
    state = update.read_state(home)
    tag = update.available(state)
    if not tag or (state.get("result") or {}).get("tag") == tag or update.unsupported():
        return False
    try:
        if not cfg_load(home).updates.auto_install:
            return False
    except ValueError:
        return False
    held = lock(home)
    if held is None:  # zaten açık
        return False
    started = update.read_state(home).get("installing") or 0
    if 0 <= time.time() - started < 300:  # ikinci açılış yeni bir kurulum başlatmasın
        held.close()
        return True
    update.write_state(home, installing=time.time())
    held.close()
    try:
        if (home / "wavedotz.db").is_file():
            from .storage import maintenance
            from .storage.db import Database
            from .core.config import vault_dir
            db = Database(home / "wavedotz.db")
            try:
                maintenance.backup(db, home, vault_dir(home, cfg_load(home)))
            finally:
                db.close()
        update.spawn(home, tag, restart)
    except Exception:
        update.write_state(home, installing=0)  # sonraki açılış "kuruluyor" sanmasın
        raise
    return True


def restore(home: Path, archive: Path) -> int:
    from .core.errors import WavedotzError
    from .storage import maintenance
    held = lock(home)
    if held is None:
        print("Önce çalışan Wavedotz'u kapat.", file=sys.stderr)
        return 1
    try:
        print(f"Yedek geri yüklendi. Önceki veriler burada: {maintenance.restore(home, archive)}\n"
              f"Notların klasörü: {home / maintenance.VAULT}")
        return 0
    except (WavedotzError, OSError) as e:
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


def allow(home: Path, providers: str | None, audio: bool, reports: bool) -> None:
    """Kurulumu yapan kişinin verdiği veri izinleri. Yalnız söylenen değişir; söylenmeyeni panel sorar."""
    from .core import config as cfg
    from .providers.cli import cli_providers
    if providers is None and not (audio or reports):
        return
    config, known = cfg.load(home), list(cli_providers(home))
    if providers is not None:
        given = [p.strip().lower() for p in providers.split(",") if p.strip()]
        if bad := [p for p in given if p not in known]:
            raise ValueError(f"Bilinmeyen yapay zekâ: {', '.join(bad)}. Seçenekler: {', '.join(known)}")
        config.privacy.consents = {p: p in given for p in known}
    config.privacy.cloud_audio |= audio
    config.privacy.error_reports |= reports
    cfg.save(home, config)


def setup(home: Path) -> int:
    """Kurulumun geri kalanı: köprü, MIDI, ayar. Yeniden çalıştırmak zararsızdır."""
    from .core import config as cfg
    from .library import fl_paths
    from .providers.cli import cli_providers
    lines, fl = [], fl_paths.install_dir()
    if fl:
        lines.append(f"FL Studio: {fl}")
        try:
            from .daw import bridge as b
            lines += [*b.install(), *b.connect()]
            config = cfg.load(home)
            if config.daw.adapter != "flmcp":
                config.daw.adapter = "flmcp"
                cfg.save(home, config)
            lines.append("Wavedotz gerçek FL Studio bağlantısına ayarlandı.")
        except (ImportError, RuntimeError, OSError) as e:
            lines.append(f"YAPILACAK: köprü kurulamadı: {e}")
    else:
        lines.append("YAPILACAK: FL Studio kurulu değil; kurup bu komutu yeniden çalıştır. O zamana kadar deneme modu açılır.")
    with ThreadPoolExecutor() as pool:  # durum komutları birkaç saniye sürer
        found = list(pool.map(lambda p: p.status(), cli_providers(home).values()))
    for p in found:
        if p["installed"]:
            lines.append(f"{p['label']}: " + ("giriş yapılmış" if p["signed_in"] else "kurulu, panelden giriş yap"))
    if not any(p["installed"] and p["signed_in"] for p in found):
        lines.append("YAPILACAK: Antigravity, Codex ya da Claude Code'dan birini kur ve giriş yap. Şarkıyı yalnız Antigravity dinleyebilir.")
    privacy = cfg.load(home).privacy
    if privacy.consents:
        lines.append("Veri izni: " + (", ".join(p for p, ok in privacy.consents.items() if ok) or "yok")
                     + f"; sesleri dinleme {'açık' if privacy.cloud_audio else 'kapalı'}"
                     + f"; hata bildirme {'açık' if privacy.error_reports else 'kapalı'}")
    else:
        lines.append("Veri izni: panel ilk açılışta soracak.")
    print("\n".join(lines))
    left = any(x.startswith("YAPILACAK") for x in lines)
    print("Kurulum eksik: YAPILACAK satırlarını tamamla." if left else "HAZIR: Başlat menüsünden Wavedotz'u aç.")
    return 2 if left else 0


def opens_with_fl(home: Path) -> bool:
    try:
        return cfg_load(home).ui.open_with_fl
    except (OSError, ValueError):
        return False


def url(link: dict) -> str:
    return f"http://127.0.0.1:{link['port']}/#t={link['token']}"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="wavedotz", description="FL Studio için yerel prodüksiyon asistanı")
    p.add_argument("--home", type=Path, help="veri klasörü (varsayılan: %%LOCALAPPDATA%%\\Wavedotz)")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--no-open", action="store_true", help="paneli açma")
    p.add_argument("--browser", action="store_true", help="küçük pencere yerine tarayıcı sekmesi")
    p.add_argument("--icon", action="store_true", help="yalnız sohbet balonunu göster; ayarda kapalıysa çık")
    p.add_argument("--keep-alive", action="store_true", help="boştayken kapanma")
    p.add_argument("--restore", type=Path, metavar="YEDEK.zip", help="yedeği geri yükle ve çık")
    p.add_argument("--bridge", choices=("install", "remove", "check"), help="FL Studio köprü betikleri")
    p.add_argument("--setup", action="store_true", help="köprü, MIDI ve ayarları otomatik hazırla")
    p.add_argument("--allow", metavar="agy,codex,claude", help="--setup ile: verini işlemesine izin verdiğin yapay zekâlar")
    p.add_argument("--allow-audio", action="store_true", help="--setup ile: kısa kayıtlar dinlenmek üzere Google'a gönderilebilir")
    p.add_argument("--allow-reports", action="store_true", help="--setup ile: temizlenmiş hata analizi GitHub'a yazılabilir")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    if a.home:
        os.environ["WAVEDOTZ_HOME"] = str(a.home.resolve())
    if a.setup:
        home = a.home.resolve() if a.home else data_dir()
        try:
            allow(home, a.allow, a.allow_audio, a.allow_reports)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        return setup(home)
    if a.bridge:
        return bridge(a.bridge)
    if a.restore:
        return restore(data_dir(), a.restore)
    home = data_dir()
    if a.icon and not opens_with_fl(home):
        return 0
    if auto_update(home, ["--port", str(a.port), *(["--no-open"] if a.no_open else []),
                          *(["--keep-alive"] if a.keep_alive else []),
                          *(["--browser"] if a.browser else []), *(["--icon"] if a.icon else [])]):
        print("Yeni sürüm kuruluyor; Wavedotz birazdan kendiliğinden açılacak.")
        return 0
    return serve(data_dir(), a.port, not a.no_open, not a.keep_alive, a.browser, a.icon)


if __name__ == "__main__":
    sys.exit(main())
