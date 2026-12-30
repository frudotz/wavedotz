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


# --- ikinci inceleme (2026-12-30) ---
def test_staged_content_missing_from_worktree_stops_update(repos):
    up, me = repos
    (me / "a.txt").write_text(BASE + "yalnız hazırlanan", encoding="utf-8")
    git(me, "add", "a.txt")
    (me / "a.txt").write_text(BASE, encoding="utf-8")
    with pytest.raises(update.UpdateError, match="staged"):
        install(up, me)
    assert "yalnız hazırlanan" in git(me, "show", ":a.txt")


def test_edit_made_during_failed_install_survives_return(repos):
    up, me = repos
    head, calls = git(me, "rev-parse", "HEAD"), []

    def sync(_):
        calls.append(1)
        if len(calls) == 1:
            f = me / "a.txt"
            f.write_text(f.read_text(encoding="utf-8").replace("beş", "BENİM"), encoding="utf-8")
            raise update.UpdateError("ağ yok.")
    with pytest.raises(update.UpdateError, match="Eski sürüme dönüldü"):
        install(up, me, sync)
    assert (me / "a.txt").read_text(encoding="utf-8") == BASE.replace("beş", "BENİM")
    assert git(me, "rev-parse", "HEAD") == head and not (me / "yeni.txt").exists()


def test_failed_switch_puts_back_only_our_files(repos, monkeypatch):
    up, me = repos
    head, real = git(me, "rev-parse", "HEAD"), update.Repo.run

    def run(self, *args, **k):
        if args[:2] == ("update-ref", "-m"):
            (me / "yeni.txt").write_text("kullanıcı düzenledi", encoding="utf-8")
            raise update.GitTimeout("yanıt yok")
        return real(self, *args, **k)
    monkeypatch.setattr(update.Repo, "run", run)
    with pytest.raises(update.UpdateError):
        install(up, me)
    assert git(me, "rev-parse", "HEAD") == head
    assert (me / "a.txt").read_text(encoding="utf-8") == BASE and (me / "silinecek.txt").exists()
    assert (me / "yeni.txt").read_text(encoding="utf-8") == "kullanıcı düzenledi"


@pytest.mark.parametrize("opens", [True, False])
def test_success_is_recorded_only_after_the_service_answers(tmp_path, opens):
    (tmp_path / "auralith.db").write_text("eski")
    started, undone = [], []

    class Service:
        def poll(self):
            return 0

    def start(home, restart):
        started.append(restart)
        if len(started) == 1:
            (tmp_path / "auralith.db").write_text("yeni şema")
        return Service()

    def back_out(why, change):
        undone.append(change)
        return why + " Eski sürüme dönüldü."
    r = update.update_and_restart(tmp_path, "v9.0.0", ["--no-open"], update.lock(tmp_path), install=lambda t: "değişiklik",
                                  back_out=back_out, start=start, ready=lambda *a: opens)
    assert r["ok"] is opens and update.read_state(tmp_path)["result"]["ok"] is opens
    assert len(started) == (1 if opens else 2) and undone == ([] if opens else ["değişiklik"])
    assert (tmp_path / "auralith.db").read_text() == ("yeni şema" if opens else "eski")


def test_relative_home_becomes_absolute(tmp_path, monkeypatch):
    from auralith.core.config import data_dir
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AURALITH_HOME", "veri")
    assert data_dir() == tmp_path / "veri"


# --- üçüncü inceleme (2026-12-30) ---
def test_content_staged_during_update_is_kept(repos, monkeypatch):
    up, me = repos
    real = update.Repo._merge

    def merge(self, *a):
        (me / "a.txt").write_text(BASE + "sonradan", encoding="utf-8")
        git(me, "add", "a.txt")
        (me / "a.txt").write_text(BASE, encoding="utf-8")
        return real(self, *a)
    monkeypatch.setattr(update.Repo, "_merge", merge)
    with pytest.raises(update.UpdateError, match="staged"):
        install(up, me)
    assert "sonradan" in git(me, "show", ":a.txt")


@pytest.mark.parametrize("case", ["lock", "commit"])
def test_failed_switch_keeps_head_and_files_together(repos, monkeypatch, case):
    up, me = repos
    old, real, seen = git(me, "rev-parse", "HEAD"), update.Repo.run, []

    def run(self, *args, **k):
        if args[:2] == ("update-ref", "-m") and case == "lock":
            (me / ".git/HEAD.lock").write_text("")
            raise update.GitTimeout("yanıt yok")
        if args[:2] == ("update-ref", "-m"):
            seen.append(git(me, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "kullanıcı"))
            git(me, "update-ref", "HEAD", seen[0])
        return real(self, *args, **k)
    monkeypatch.setattr(update.Repo, "run", run)
    with pytest.raises(update.UpdateError):
        install(up, me)
    assert git(me, "rev-parse", "HEAD") == (seen[0] if seen else old)
    assert (me / "a.txt").read_text(encoding="utf-8") == BASE and git(me, "status", "--porcelain") == ""


def test_second_launch_does_not_start_a_second_install(tmp_path, monkeypatch):
    from auralith import __main__ as cli
    spawned = []
    (tmp_path / "config.yaml").write_text("updates: {auto_install: true}")
    update.write_state(tmp_path, latest="v9.0.0")
    monkeypatch.setattr(update, "unsupported", lambda: "")
    monkeypatch.setattr(update, "spawn", lambda *a: spawned.append(a))
    assert cli.auto_update(tmp_path, []) and cli.auto_update(tmp_path, []) and len(spawned) == 1


# --- dördüncü inceleme (2026-12-30) ---
@pytest.mark.parametrize("when", [("diff", "--name-only"), ("update-ref", "-m")])
def test_nothing_can_be_staged_while_files_are_switched(repos, monkeypatch, when):
    up, me = repos
    real, tried = update.Repo.run, []

    def run(self, *args, **k):
        if args[:2] == when and (me / ".git/index.lock").exists():
            (me / "README.md").write_text("özel", encoding="utf-8")
            r = subprocess.run(["git", "-C", str(me), "add", "README.md"], capture_output=True)
            (me / "README.md").unlink()
            tried.append(r.returncode)
        return real(self, *args, **k)
    monkeypatch.setattr(update.Repo, "run", run)
    install(up, me)
    assert tried and all(tried)  # git kilidi yüzünden reddedildi: kullanıcı görür, sessiz kayıp olmaz
    assert not (me / ".git/index.lock").exists() and git(me, "status", "--porcelain") == ""


def test_running_git_command_stops_update(repos):
    up, me = repos
    head = git(me, "rev-parse", "HEAD")
    (me / ".git/index.lock").write_text("")
    with pytest.raises(update.UpdateError, match="index.lock"):
        install(up, me)
    assert (me / ".git/index.lock").exists() and git(me, "rev-parse", "HEAD") == head


def test_failed_start_of_installer_is_retried(tmp_path, monkeypatch):
    from auralith import __main__ as cli
    (tmp_path / "config.yaml").write_text("updates: {auto_install: true}")
    update.write_state(tmp_path, latest="v9.0.0")
    monkeypatch.setattr(update, "unsupported", lambda: "")

    def broken(*_):
        raise OSError("başlatılamadı")
    monkeypatch.setattr(update, "spawn", broken)
    with pytest.raises(OSError):
        cli.auto_update(tmp_path, [])
    assert not update.read_state(tmp_path)["installing"]


def test_staged_content_edited_again_during_switch_is_backed_up(repos, monkeypatch):
    up, me = repos
    real_merge, real_run = update.Repo._merge, update.Repo.run

    def merge(self, *a):
        out = real_merge(self, *a)
        (me / "not.txt").write_text("v1", encoding="utf-8")
        git(me, "add", "not.txt")
        return out

    def run(self, *args, **k):
        if args[:2] == ("update-ref", "-m"):
            (me / "not.txt").write_text("v2", encoding="utf-8")
        return real_run(self, *args, **k)
    monkeypatch.setattr(update.Repo, "_merge", merge)
    monkeypatch.setattr(update.Repo, "run", run)
    install(up, me)
    ref = git(me, "for-each-ref", "--format=%(refname)", "refs/auralith/yedek/*-staged-*").splitlines()[0]
    assert git(me, "show", f"{ref}:not.txt") == "v1" and (me / "not.txt").read_text(encoding="utf-8") == "v2"


def test_lock_taken_by_another_git_after_the_swap_is_left_alone(repos, monkeypatch):
    up, me = repos
    real, lock = update.os.replace, me / ".git/index.lock"

    def replace(a, b):
        real(a, b)
        if str(a).endswith("index.lock"):
            lock.write_text("başkası")
    monkeypatch.setattr(update.os, "replace", replace)
    install(up, me)
    assert lock.read_text() == "başkası"
