"""Güncelleme, yerel bir git deposuna karşı; ağ kullanılmaz."""
import subprocess

import pytest

from auralith import update


def git(root, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *a],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def write(root, version, **files):
    p = root / "backend/auralith"
    p.mkdir(parents=True, exist_ok=True)
    (p / "__init__.py").write_text(f'__version__ = "{version}"\n')
    for name, text in files.items():
        (root / f"{name}.txt").write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", version)


BASE = "bir\niki\nüç\ndört\nbeş\n"


@pytest.fixture
def repos(tmp_path):
    up, me = tmp_path / "up", tmp_path / "me"
    up.mkdir()
    git(up, "init", "-q", "-b", "master")
    write(up, "0.1.0", a=BASE, silinecek="x")
    subprocess.run(["git", "clone", "-q", str(up), str(me)], check=True, capture_output=True)
    (up / "silinecek.txt").unlink()
    write(up, "0.2.0", a=BASE.replace("bir", "BİR"), yeni="yeni")
    git(up, "tag", "v0.2.0")
    git(up, "tag", "v0.10.0-deneme")
    return up, me


def install(up, me, sync=lambda r: None, smoke=lambda t: None):
    update.install("v0.2.0", me, str(up), sync, smoke)


def test_latest_ignores_other_tags(repos):
    up, _ = repos
    git(up, "tag", "v0.1.9")
    assert update.latest(str(up)) == "v0.2.0"
    assert update.available({"latest": "v0.2.0"}, "0.1.0") and not update.available({"latest": "v0.2.0"}, "0.2.0")
    assert update.available({"latest": "v0.10.0"}, "0.9.0")


def test_clean_install_moves_to_the_tag(repos):
    up, me = repos
    install(up, me)
    assert git(me, "rev-parse", "HEAD") == git(up, "rev-parse", "v0.2.0")
    assert git(me, "status", "--porcelain") == "" and not (me / "silinecek.txt").exists()


def test_uncommitted_untracked_and_committed_changes_survive(repos):
    up, me = repos
    (me / "benim.txt").write_text("commitli")
    git(me, "add", "-A")
    git(me, "commit", "-qm", "benim")
    (me / "a.txt").write_text(BASE.replace("beş", "BEŞ"), encoding="utf-8")
    (me / "not.md").write_text("izlenmeyen")
    install(up, me)
    assert (me / "a.txt").read_text(encoding="utf-8") == BASE.replace("bir", "BİR").replace("beş", "BEŞ")
    assert (me / "benim.txt").read_text() == "commitli" and (me / "not.md").read_text() == "izlenmeyen"
    assert (me / "yeni.txt").exists()
    assert set(git(me, "status", "--porcelain").split("\n")) == {"M a.txt", "?? not.md"}
    assert git(me, "log", "--format=%s", "-1", "HEAD^1") == "benim"


def test_conflict_changes_nothing(repos):
    up, me = repos
    (me / "a.txt").write_text(BASE.replace("bir", "BENİM"), encoding="utf-8")
    git(me, "add", "a.txt")
    head = git(me, "rev-parse", "HEAD")
    with pytest.raises(update.UpdateError, match="a.txt"):
        install(up, me)
    assert "BENİM" in (me / "a.txt").read_text(encoding="utf-8") and git(me, "rev-parse", "HEAD") == head
    assert not (me / "yeni.txt").exists() and git(me, "diff", "--cached", "--name-only") == "a.txt"


@pytest.mark.parametrize("bad", ["sync", "smoke"])
def test_failed_install_returns_to_old_version_with_local_changes(repos, bad):
    up, me = repos
    (me / "a.txt").write_text(BASE.replace("beş", "BEŞ"), encoding="utf-8")
    (me / "not.md").write_text("izlenmeyen")
    head, calls = git(me, "rev-parse", "HEAD"), []

    def sync(_):
        calls.append(1)
        if bad == "sync" and len(calls) == 1:
            raise update.UpdateError("ağ yok.")

    def smoke(_):
        if bad == "smoke":
            raise update.UpdateError("açılmadı.")
    with pytest.raises(update.UpdateError, match="Eski sürüme dönüldü"):
        install(up, me, sync, smoke)
    assert git(me, "rev-parse", "HEAD") == head and len(calls) == 2
    assert (me / "a.txt").read_text(encoding="utf-8") == BASE.replace("beş", "BEŞ")
    assert (me / "silinecek.txt").exists() and (me / "not.md").exists() and not (me / "yeni.txt").exists()


def test_mislabelled_tag_is_refused(repos):
    up, me = repos
    git(up, "tag", "v0.3.0")
    with pytest.raises(update.UpdateError, match="uyuşmuyor"):
        update.install("v0.3.0", me, str(up), lambda r: None, lambda t: None)


def test_ignored_local_file_is_not_overwritten(repos):
    up, me = repos
    (me / ".git/info/exclude").write_text("yeni.txt\n")
    (me / "yeni.txt").write_text("benim gizli dosyam")
    with pytest.raises(update.UpdateError):
        install(up, me)
    assert (me / "yeni.txt").read_text() == "benim gizli dosyam"
    assert "bir" in (me / "a.txt").read_text(encoding="utf-8") and git(me, "status", "--porcelain") == ""
