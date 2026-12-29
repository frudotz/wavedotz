"""GitHub'daki sürüm etiketlerinden güncelleme.

Kullanıcı verisi (kayıtlar, ayarlar, notlar) program klasörünün dışındadır; buna rağmen önce yedeklenir.
Programda yapılmış yerel değişiklikler, commit edilmiş olsun olmasın, yeni sürümle üç yönlü birleştirilir.
Çakışma varsa hiçbir dosyaya dokunulmaz. Kurulum ya da açılış denemesi başarısızsa eski hâle dönülür.

Yalnız standart kütüphane: yardımcı süreç, paketler değiştirilirken onları yüklememelidir.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .locking import lock

URL = "https://github.com/frudotz/auralith.git"
ROOT = Path(__file__).resolve().parents[2]
STATE = "guncelleme.json"
CHECK_EVERY = 24 * 3600
HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_EDITOR": "true",
       "GIT_AUTHOR_NAME": "Auralith", "GIT_AUTHOR_EMAIL": "auralith@localhost",
       "GIT_COMMITTER_NAME": "Auralith", "GIT_COMMITTER_EMAIL": "auralith@localhost"}


class UpdateError(Exception):
    pass


def number(tag: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})", tag)
    return tuple(map(int, m.groups())) if m else None  # type: ignore[return-value]


def read_state(home: Path) -> dict:
    try:
        d = json.loads((home / STATE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(home: Path, **values) -> dict:
    d = {**read_state(home), **values}
    tmp = home / (STATE + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, home / STATE)
    return d


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def unsupported(root: Path = ROOT) -> str:
    """Boş metin: bu kurulum kendini güncelleyebilir."""
    if not (root / ".git").exists():
        return "Bu kurulum git ile alınmamış; yeni sürümü elle kur."
    for tool in ("git", "uv"):
        if not shutil.which(tool):
            return f"{tool} bulunamadı."
    return ""


def latest(url: str = URL) -> str | None:
    """En yüksek sürüm etiketi. Depoya proje ya da kullanıcı bilgisi gönderilmez."""
    if not shutil.which("git"):
        raise UpdateError("git bulunamadı.")
    try:
        r = subprocess.run(["git", "ls-remote", "--tags", "--refs", url, "v*"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30, env={**os.environ, **ENV}, **HIDDEN)
    except subprocess.TimeoutExpired as e:
        raise UpdateError("GitHub yanıt vermedi.") from e
    if r.returncode:
        raise UpdateError("GitHub'daki sürümlere ulaşılamadı. İnternet bağlantısını ya da depo erişimini kontrol et.")
    tags = [x.rsplit("/", 1)[-1] for x in r.stdout.splitlines()]
    return max((t for t in tags if t.startswith("v") and number(t)), key=number, default=None)


def check(home: Path, url: str = URL) -> dict:
    return write_state(home, latest=latest(url), checked_at=now(), checked_ts=time.time())


def available(state: dict, current: str = __version__) -> str | None:
    tag = state.get("latest")
    return tag if isinstance(tag, str) and number(tag) and number(tag) > number(current) else None


# --- kod ------------------------------------------------------------------
@dataclass
class Change:
    old_head: str
    new_head: str
    saved: str  # yerel değişiklikleri de içeren eski durum
    merged: str


class Repo:
    def __init__(self, root: Path):
        self.root = root

    def run(self, *args: str, ok: tuple[int, ...] = (0,), **env: str) -> subprocess.CompletedProcess:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", str(self.root), *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=300,
                           env={**os.environ, **ENV, **env}, **HIDDEN)
        if r.returncode not in ok:
            raise UpdateError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:500]}")
        return r

    def out(self, *args: str, **env: str) -> str:
        return self.run(*args, **env).stdout.strip()

    def _merge(self, ours: str, theirs: str) -> str:
        r = self.run("merge-tree", "--write-tree", "--name-only", "--no-messages", ours, theirs, ok=(0, 1))
        tree, *files = r.stdout.strip().splitlines()
        if r.returncode:
            raise UpdateError("Yerel değişikliklerin yeni sürümle çakışıyor; hiçbir dosya değiştirilmedi. "
                              "Çakışan dosyalar: " + ", ".join(sorted(set(files))[:10]))
        return tree

    def _switch(self, before: str, after: str, head: str, old_head: str) -> None:
        """Çalışma klasörünü `before` ağacından `after` ağacına, HEAD'i `head`'e taşır."""
        self.run("read-tree", before)
        self.run("update-index", "-q", "--refresh", ok=(0, 1))
        try:
            self.run("read-tree", "-m", "-u", before, after)
            self.run("update-ref", "-m", "auralith güncelleme", "HEAD", head, old_head)
        except UpdateError:
            self.run("read-tree", "--reset", "-u", before)
            self.run("reset", "-q", "--mixed")
            raise
        self.run("reset", "-q", "--mixed")

    def apply(self, tag: str, url: str) -> Change:
        git_dir = Path(self.out("rev-parse", "--absolute-git-dir"))
        busy = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
        if any((git_dir / n).exists() for n in busy) or self.out("ls-files", "--unmerged"):
            raise UpdateError("Depoda yarım kalmış bir git işlemi var; önce onu bitir.")
        ref = f"refs/auralith/surum/{tag}"
        self.run("fetch", "--no-tags", "--force", url, f"refs/tags/{tag}:{ref}")
        new = self.out("rev-parse", f"{ref}^{{commit}}")
        text = self.out("show", f"{new}:backend/auralith/__init__.py")
        if f'"{tag.removeprefix("v")}"' not in text:
            raise UpdateError(f"{tag} etiketi ile içindeki sürüm numarası uyuşmuyor.")
        old = self.out("rev-parse", "HEAD")
        with tempfile.TemporaryDirectory() as t:  # kullanıcının index'ine dokunmadan bütün çalışma klasörü
            index = {"GIT_INDEX_FILE": str(Path(t) / "index")}
            self.run("read-tree", "HEAD", **index)
            self.run("add", "-A", **index)
            tree = self.out("write-tree", **index)
        saved = self.out("commit-tree", tree, "-p", old, "-m", "Güncelleme öncesi yerel durum")
        self.run("update-ref", f"refs/auralith/yedek/{time.strftime('%Y%m%d-%H%M%S')}", saved)
        merged = self._merge(saved, new)
        added = self.out("diff-tree", "-r", "-z", "--name-only", "--diff-filter=A", saved, merged).split("\0")
        blocked = [f for f in added if f and os.path.lexists(self.root / f)]
        if blocked:  # .gitignore'daki dosyanın üzerine git uyarmadan yazar
            raise UpdateError("Yeni sürüm şu yerel dosyaların üzerine yazacaktı; hiçbir dosya değiştirilmedi: "
                              + ", ".join(blocked[:10]))
        if self.run("merge-base", "--is-ancestor", old, new, ok=(0, 1)).returncode == 0:
            head = new
        elif self.run("merge-base", "--is-ancestor", new, old, ok=(0, 1)).returncode == 0:
            head = old
        else:
            head = self.out("commit-tree", self._merge(old, new), "-p", old, "-p", new, "-m", f"Auralith {tag} ile birleştir")
        self._switch(saved, merged, head, old)
        return Change(old, head, saved, merged)

    def undo(self, c: Change) -> None:
        self._switch(c.merged, c.saved, c.old_head, c.new_head)


def _sync(root: Path) -> None:
    extra = ["--extra", "fl"] if importlib.util.find_spec("fl_studio_mcp") else []
    r = subprocess.run(["uv", "sync", "--project", str(root), "--frozen", "--inexact", "--no-dev", *extra],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, **HIDDEN)
    if r.returncode:
        raise UpdateError(f"Bağımlılıklar kurulamadı: {r.stderr.strip()[-400:]}")


def _smoke(tag: str) -> None:
    code = "import auralith.services, auralith.api.app, auralith; print(auralith.__version__)"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120, **HIDDEN)
    if r.returncode or r.stdout.strip() != tag.removeprefix("v"):
        raise UpdateError(f"Yeni sürüm açılmadı: {(r.stderr or r.stdout).strip()[-400:]}")


def install(tag: str, root: Path = ROOT, url: str = URL, sync=_sync, smoke=_smoke) -> None:
    repo = Repo(root)
    change = repo.apply(tag, url)
    try:
        sync(root)
        smoke(tag)
    except Exception as e:
        try:
            repo.undo(change)
            sync(root)
        except Exception as e2:
            raise UpdateError(f"{e} Eski sürüme de dönülemedi: {e2} Yerel durum git'te saklı: {change.saved}") from e
        raise UpdateError(f"{e} Eski sürüme dönüldü.") from e


# --- yardımcı süreç ---------------------------------------------------------
def spawn(home: Path, tag: str, restart: list[str]) -> None:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} \
        if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([sys.executable, "-m", "auralith.update", "--home", str(home), "--tag", tag, "--", *restart],
                     cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


def main() -> int:
    p = argparse.ArgumentParser(prog="auralith.update")
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("restart", nargs="*")
    a = p.parse_args()
    held, end = None, time.monotonic() + 60
    while not held and time.monotonic() < end:
        held = lock(a.home)
        if not held:
            time.sleep(0.5)
    if not held:
        write_state(a.home, result={"ok": False, "tag": a.tag, "at": now(),
                                    "message": "Auralith kapanmadığı için güncellenmedi."})
        return 1
    try:
        if not number(a.tag):
            raise UpdateError("Geçersiz sürüm.")
        install(a.tag)
        result = {"ok": True, "message": f"{__version__} sürümünden {a.tag.removeprefix('v')} sürümüne geçildi."}
    except Exception as e:
        result = {"ok": False, "message": str(e) or type(e).__name__}
    finally:
        held.close()
    write_state(a.home, result={**result, "tag": a.tag, "at": now()})
    subprocess.Popen([sys.executable, "-m", "auralith", "--home", str(a.home), *a.restart], cwd=a.home,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **HIDDEN)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
