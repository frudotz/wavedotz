"""Yedek, geri yükleme ve proje verisi silme."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

from ..core import config as cfg
from ..core.contracts import FeedbackIn, new_id
from ..core.errors import Conflict, Invalid
from ..memory import feedback
from ..memory.vault import encode
from .db import MIGRATIONS, Database
from .store import Store

DB, CONFIG, VAULT = "auralith.db", "config.yaml", "ProducerVault"


def backup(db: Database, home: Path, vault: Path) -> Path:
    """Veritabanı, ayarlar ve notlar. Ses ve .flp arşivi büyük olduğu için girmez."""
    folder = home / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"auralith-{time.strftime('%Y%m%d-%H%M%S')}-{new_id('b')[-4:]}.zip"
    part = target.with_suffix(".partial")
    copy = folder / f"{target.stem}.db"
    try:
        db.backup(copy)
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, DB)
            if (home / CONFIG).is_file():
                z.write(home / CONFIG, CONFIG)
            for root, dirs, files in vault.walk():
                dirs[:] = [d for d in dirs if not (root / d).is_symlink() and not (root / d).is_junction()]
                for name in files:
                    f = root / name
                    if f.suffix.lower() == ".md" and not f.is_symlink():
                        z.write(f, f"{VAULT}/{f.relative_to(vault).as_posix()}")
        os.replace(part, target)
    finally:
        copy.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    return target


def _check(folder: Path) -> None:
    try:
        with closing(sqlite3.connect(folder / DB)) as c:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            version = c.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.DatabaseError as e:
        raise Invalid(f"Yedekteki veritabanı okunamadı: {e}") from e
    if not ok or not 1 <= version <= len(list(MIGRATIONS.glob("*.sql"))):
        raise Invalid("Yedekteki veritabanı bozuk ya da bu sürümden yeni.")
    try:
        cfg.load(folder)
    except ValueError as e:
        raise Invalid(f"Yedekteki ayarlar geçersiz: {e}") from e


def restore(home: Path, archive: Path) -> Path:
    """Servis kapalıyken çağrılır. Şimdiki veriler silinmez, dönen klasöre taşınır."""
    if not zipfile.is_zipfile(archive):
        raise Invalid("Bu dosya bir Auralith yedeği değil.")
    with tempfile.TemporaryDirectory(dir=home) as t:
        new = Path(t)
        with zipfile.ZipFile(archive) as z:
            names = z.namelist()
            for n in names:
                p = PurePosixPath(n)
                known = n in (DB, CONFIG) or (p.parts[0] == VAULT and p.suffix.lower() == ".md")
                if not known or ".." in p.parts or "\\" in n or ":" in n:
                    raise Invalid(f"Yedekte beklenmeyen dosya var: {n}")
            if DB not in names:
                raise Invalid("Yedekte veritabanı yok.")
            z.extractall(new)
        _check(new)
        config = cfg.load(new)
        if config.vault_path:
            # Özel klasördeki güncel notlara dokunma; yedekteki notlar veri klasöründen açılır.
            config.vault_path = None
            cfg.save(new, config)
        aside = home / f"geri-yukleme-oncesi-{time.strftime('%Y%m%d-%H%M%S')}"
        aside.mkdir()
        moved: list[str] = []
        try:
            for name in (DB, DB + "-wal", DB + "-shm", CONFIG, VAULT):
                if (home / name).exists():
                    os.rename(home / name, aside / name)
                    moved.append(name)
            for name in (DB, CONFIG, VAULT):
                if (new / name).exists():
                    os.rename(new / name, home / name)
        except OSError:
            for name in (DB, CONFIG, VAULT):  # yarım geri yükleme bırakma
                if (home / name).exists() and name in moved:
                    os.rename(home / name, new / f"iptal-{name}")
            for name in moved:
                os.rename(aside / name, home / name)
            raise
    return aside


def project_usage(store: Store, vault: Path, pid: str) -> dict:
    """Silmeden önce gösterilecek etki."""
    store.project(pid)
    count = lambda sql: store.db.one(sql, (pid,))[0]  # noqa: E731
    fids = _feedback_ids(store, pid)
    prefs = {r["id"] for r in store.db.all("SELECT id, body FROM preferences") if any(f in r["body"] for f in fids)}
    folder = store.home / "artifacts" / pid
    return {"revisions": count("SELECT COUNT(*) FROM revisions WHERE project_id=?"),
            "runs": count("SELECT COUNT(*) FROM runs WHERE project_id=?"),
            "files": count("SELECT COUNT(*) FROM artifacts WHERE project_id=?"),
            "bytes": sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) if folder.is_dir() else 0,
            "feedback": len(fids), "preferences_affected": len(prefs)}


def _notes(store: Store, vault: Path, pid: str) -> tuple[list[Path], list[Path]]:
    """(bizim yazdığımız gibi duran, kullanıcının değiştirdiği) geri bildirim notları."""
    ours, edited = [], []
    for r in store.db.all("SELECT f.* FROM feedback f JOIN revisions r ON r.id=f.revision_id WHERE r.project_id=?",
                          (pid,)):
        path, meta, body = feedback.note(FeedbackIn(
            **{k: r[k] for k in ("revision_id", "decision", "comment", "target", "genre")},
            ratings=json.loads(r["ratings"])), r["id"], r["created_at"])
        f = vault / path
        if f.is_file():
            (ours if f.read_bytes() == encode(meta, body) else edited).append(f)
    return ours, edited


def _feedback_ids(store: Store, pid: str) -> list[str]:
    return [r["id"] for r in store.db.all(
        "SELECT f.id FROM feedback f JOIN revisions r ON r.id=f.revision_id WHERE r.project_id=?", (pid,))]


def delete_project(store: Store, vault: Path, pid: str) -> dict:
    """Auralith'in bu projeyle ilgili kayıtlarını siler. Kullanıcının .flp dosyasına ve tercihlere dokunmaz."""
    usage = project_usage(store, vault, pid)
    ours, edited = _notes(store, vault, pid)
    folder = store.home / "artifacts" / pid
    trash = folder.with_name(f".silinen-{pid}-{new_id('x')[-4:]}")
    moved: list[tuple[Path, Path]] = []
    try:
        _delete(store, pid, [(folder, trash)] * folder.is_dir()
                + [(f, f.with_name(f".{f.name}.silinen")) for f in ours], moved)
    except BaseException as e:
        for a, b in reversed(moved):
            os.rename(b, a)
        if isinstance(e, OSError):
            raise Conflict("Projenin bir dosyası kullanımda; hiçbir şey silinmedi. Çalan kaydı ya da açık notu "
                           "kapatıp yeniden dene.") from e
        raise
    shutil.rmtree(trash, ignore_errors=True)
    for _, b in moved:
        if b != trash:
            b.unlink(missing_ok=True)
    return {**usage, "notes_kept": len(edited)}


def _delete(store: Store, pid: str, files: list[tuple[Path, Path]], moved: list[tuple[Path, Path]]) -> None:
    """Kayıtlar ve dosyalar birlikte gitsin: biri taşınamazsa hiçbiri silinmez."""
    with store.db.tx() as c:
        if c.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','running','awaiting_approval')",
                     (pid,)).fetchone():
            raise Conflict("Bu projede süren bir çalışma var.")
        runs = "(SELECT id FROM runs WHERE project_id=?)"
        for sql in (f"DELETE FROM events WHERE run_id IN {runs}", f"DELETE FROM tasks WHERE run_id IN {runs}",
                    f"DELETE FROM operations WHERE run_id IN {runs}",
                    f"DELETE FROM provider_usage WHERE run_id IN {runs}",
                    "DELETE FROM runs WHERE project_id=?",
                    "DELETE FROM analyses WHERE artifact_id IN (SELECT id FROM artifacts WHERE project_id=?)",
                    "DELETE FROM artifacts WHERE project_id=?",
                    "DELETE FROM feedback WHERE revision_id IN (SELECT id FROM revisions WHERE project_id=?)",
                    "UPDATE revisions SET parent_id=NULL WHERE project_id=?",
                    "DELETE FROM revisions WHERE project_id=?", "DELETE FROM projects WHERE id=?"):
            c.execute(sql, (pid,))
        for a, b in files:
            os.rename(a, b)
            moved.append((a, b))
