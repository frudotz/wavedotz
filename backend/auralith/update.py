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
import urllib.request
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


class GitTimeout(UpdateError):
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
        try:
            r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", str(self.root), *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=300,
                               env={**os.environ, **ENV, **env}, **HIDDEN)
        except subprocess.TimeoutExpired as e:
            raise GitTimeout(f"git {args[0]} yanıt vermedi.") from e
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

    def _refuse_half_staged(self) -> None:
        half = {f for f in self.out("diff", "--cached", "--name-only", "-z").split("\0") if f} \
            & {f for f in self.out("diff", "--name-only", "-z").split("\0") if f}
        if half:  # hazırlanan içerik çalışma klasöründe yok; güncelleme onu saklayamaz
            raise UpdateError("Git'e hazırlanmış (staged) ama sonra yeniden değiştirilmiş dosyalar var; önce commit et: "
                              + ", ".join(sorted(half)[:10]))

    def _switch(self, before: str, after: str, head: str, old_head: str) -> None:
        """Çalışma klasörünü `before` ağacından `after` ağacına, HEAD'i `head`'e taşır.

        Hata olursa yalnız bizim değiştirdiğimiz dosyalar geri konur; bu sırada düzenlenen dosyaya dokunulmaz."""
        index = Path(self.out("rev-parse", "--absolute-git-dir")) / "index"
        held = index.with_name("index.lock")
        try:  # git'in kendi kilidi: iş bitene kadar kimse dosya hazırlayamaz (git add)
            os.close(os.open(held, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError as e:
            raise UpdateError("Depoda başka bir git işlemi sürüyor (index.lock); bitince yeniden dene.") from e
        ours = True
        try:
            self._refuse_half_staged()
            with tempfile.TemporaryDirectory() as t:
                self._save_staged(index, Path(t) / "staged", old_head)
                work = Path(t) / "index"
                self._move(before, after, head, old_head, {"GIT_INDEX_FILE": str(work)})
                try:
                    self.run("read-tree", head, GIT_INDEX_FILE=str(work))
                    self.run("update-index", "-q", "--refresh", ok=(0, 1), GIT_INDEX_FILE=str(work))
                    shutil.copyfile(work, held)
                    os.replace(held, index)
                    ours = False  # bundan sonra görülen kilit başkasınındır
                except (UpdateError, OSError):
                    pass  # dosyalar ve HEAD yeni sürümde; yalnız git'in dizini eski kaldı
        finally:
            if ours:
                held.unlink(missing_ok=True)

    def _save_staged(self, index: Path, copy: Path, head: str) -> None:
        """Hazırlanmış içeriği yedek referansa yazar; dosya bu sırada yeniden düzenlenirse tek kopyası odur."""
        if not index.exists():
            return
        shutil.copyfile(index, copy)
        tree = self.out("write-tree", GIT_INDEX_FILE=str(copy))
        if tree != self.out("rev-parse", f"{head}^{{tree}}"):
            c = self.out("commit-tree", tree, "-p", head, "-m", "Güncelleme öncesi hazırlanmış (staged) içerik")
            self.run("update-ref", f"refs/auralith/yedek/{time.strftime('%Y%m%d-%H%M%S')}-staged-{c[:8]}", c)

    def _move(self, before: str, after: str, head: str, old_head: str, index: dict[str, str]) -> None:
        self.run("read-tree", before, **index)
        self.run("update-index", "-q", "--refresh", ok=(0, 1), **index)
        try:
            self.run("read-tree", "-m", "-u", before, after, **index)
            self.run("update-ref", "-m", "auralith güncelleme", "HEAD", head, old_head)
        except UpdateError as e:
            if isinstance(e, GitTimeout):  # durdurulan kendi komutumuzun kilidi
                git_dir = Path(self.out("rev-parse", "--absolute-git-dir"))
                branch = self.run("symbolic-ref", "-q", "HEAD", ok=(0, 1)).stdout.strip()
                for name in ("HEAD", *([branch] if branch else [])):
                    (git_dir / f"{name}.lock").unlink(missing_ok=True)
            try:
                self._put_back(before, after)
            finally:  # HEAD'i yalnız biz taşıdıysak geri al; başkasının commit'ine dokunma
                if head != old_head and self.out("rev-parse", "HEAD") == head:
                    self.run("update-ref", "HEAD", old_head, head)
            raise

    def _put_back(self, before: str, after: str) -> None:
        rows = self.out("diff-tree", "-r", "-z", "--no-renames", before, after).split("\0")
        with tempfile.TemporaryDirectory() as t:
            index = {"GIT_INDEX_FILE": str(Path(t) / "index")}
            self.run("read-tree", before, **index)
            for info, name in zip(rows[::2], rows[1::2]):
                _, _, old, new, _ = info.split(" ")
                f, none = self.root / name, set(new) == {"0"}
                there = os.path.lexists(f)
                ours = not there if none else there and self.out("hash-object", "--", name) == new
                if not ours:
                    continue
                if set(old) == {"0"}:
                    f.unlink()
                else:
                    self.run("checkout-index", "-f", "--", name, **index)

    def _worktree(self) -> str:
        """Bütün çalışma klasörünün ağacı; kullanıcının index'ine dokunmaz."""
        with tempfile.TemporaryDirectory() as t:
            index = {"GIT_INDEX_FILE": str(Path(t) / "index")}
            self.run("read-tree", "HEAD", **index)
            self.run("add", "-A", **index)
            return self.out("write-tree", **index)

    def apply(self, tag: str, url: str) -> Change:
        git_dir = Path(self.out("rev-parse", "--absolute-git-dir"))
        busy = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
        if any((git_dir / n).exists() for n in busy) or self.out("ls-files", "--unmerged"):
            raise UpdateError("Depoda yarım kalmış bir git işlemi var; önce onu bitir.")
        self._refuse_half_staged()
        ref = f"refs/auralith/surum/{tag}"
        self.run("fetch", "--no-tags", "--force", url, f"refs/tags/{tag}:{ref}")
        new = self.out("rev-parse", f"{ref}^{{commit}}")
        text = self.out("show", f"{new}:backend/auralith/__init__.py")
        if f'"{tag.removeprefix("v")}"' not in text:
            raise UpdateError(f"{tag} etiketi ile içindeki sürüm numarası uyuşmuyor.")
        old = self.out("rev-parse", "HEAD")
        saved = self.out("commit-tree", self._worktree(), "-p", old, "-m", "Güncelleme öncesi yerel durum")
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
        """Eski sürüme döner; güncellemeden sonra yapılmış düzenlemeler eski sürümle birleştirilir."""
        now_tree = self._worktree()
        base = self.out("commit-tree", c.merged, "-m", "güncelleme")
        mine = self.out("commit-tree", now_tree, "-p", base, "-m", "sonraki düzenlemeler")
        back = self.out("commit-tree", f"{c.saved}^{{tree}}", "-p", base, "-m", "geri dönüş")
        self._switch(now_tree, self._merge(mine, back), c.old_head, c.new_head)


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


def install(tag: str, root: Path = ROOT, url: str = URL, sync=_sync, smoke=_smoke) -> Change:
    repo = Repo(root)
    change = repo.apply(tag, url)
    try:
        sync(root)
        smoke(tag)
    except Exception as e:
        raise UpdateError(back_out(str(e), change, root, sync)) from e
    return change


def back_out(why: str, change: Change, root: Path = ROOT, sync=_sync) -> str:
    """Eski sürüme döner; kullanıcıya gösterilecek sonucu verir."""
    try:
        Repo(root).undo(change)
        sync(root)
    except Exception as e:
        return f"{why} Eski sürüme de dönülemedi: {e} Yerel durum git'te saklı: {change.saved}"
    return f"{why} Eski sürüme dönüldü."


# --- yardımcı süreç ---------------------------------------------------------
def spawn(home: Path, tag: str, restart: list[str]) -> None:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} \
        if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([sys.executable, "-m", "auralith.update", "--home", str(home.resolve()), "--tag", tag, "--", *restart],
                     cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


def _start(home: Path, restart: list[str]) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "auralith", "--home", str(home), *restart], cwd=home,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **HIDDEN)


def _ready(home: Path, version: str, service: subprocess.Popen, seconds: float = 90) -> bool:
    """Yeni servis gerçekten yanıt veriyor mu (kayıtlar açıldı, API ayakta)."""
    opener, end = urllib.request.build_opener(urllib.request.ProxyHandler({})), time.monotonic() + seconds
    while time.monotonic() < end and service.poll() is None:
        try:
            port = int(json.loads((home / "service.json").read_text(encoding="utf-8"))["port"])
            with opener.open(f"http://127.0.0.1:{port}/v1/health", timeout=3) as r:
                if json.load(r).get("version") == version:
                    return True
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(0.5)
    return False


def _wait_lock(home: Path, seconds: float):
    end = time.monotonic() + seconds
    while not (held := lock(home)) and time.monotonic() < end:
        time.sleep(0.5)
    return held


def _copy_db(source: Path, target: Path) -> None:
    """Servis kapalıyken, WAL dosyalarıyla birlikte."""
    target.mkdir(exist_ok=True)
    for name in ("auralith.db", "auralith.db-wal", "auralith.db-shm"):
        (target / name).unlink(missing_ok=True)
        if (source / name).is_file():
            shutil.copy2(source / name, target / name)


def update_and_restart(home: Path, tag: str, restart: list[str], held, *, install=install, back_out=back_out,
                       start=_start, ready=_ready) -> dict:
    """Kurar, servisi açar ve yanıt verdiğini görür. Açılmazsa kodu ve veritabanını geri alıp eskisini açar."""
    version, saved = tag.removeprefix("v"), home / "guncelleme-oncesi"
    try:
        if not number(tag):
            raise UpdateError("Geçersiz sürüm.")
        _copy_db(home, saved)
        change = install(tag)
    except Exception as e:
        held.close()
        write_state(home, installing=0, result={"ok": False, "tag": tag, "at": now(), "message": str(e) or type(e).__name__})
        start(home, restart)
        return read_state(home)["result"]
    held.close()
    (home / "service.json").unlink(missing_ok=True)
    result = {"ok": True, "message": f"{__version__} sürümünden {version} sürümüne geçildi."}
    service, why = None, ""
    try:
        service = start(home, restart)
        if not ready(home, version, service):
            why = "Yeni sürüm açılmadı."
    except Exception as e:
        why = f"Yeni sürüm açılmadı: {e}"
    if why:
        if service and service.poll() is None:
            service.kill()
            service.wait(30)
        held = _wait_lock(home, 15)
        if held:
            _copy_db(saved, home)
            held.close()
        else:
            why += " Veritabanı geri alınamadı; önceki kopya: " + str(saved)
        result = {"ok": False, "message": back_out(why, change)}
    write_state(home, installing=0, result={**result, "tag": tag, "at": now()})
    if why:
        start(home, restart)
    return result


def main() -> int:
    p = argparse.ArgumentParser(prog="auralith.update")
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("restart", nargs="*")
    a = p.parse_args()
    a.home = a.home.resolve()
    held = _wait_lock(a.home, 60)
    if not held:
        write_state(a.home, result={"ok": False, "tag": a.tag, "at": now(),
                                    "message": "Auralith kapanmadığı için güncellenmedi."})
        return 1
    return 0 if update_and_restart(a.home, a.tag, a.restart, held)["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
