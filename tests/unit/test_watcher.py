import subprocess
import sys

from wavedotz import __main__ as cli
from wavedotz import watcher, widget
from wavedotz.core import config as cfg


def test_balloon_starts_once_per_fl_session():
    started, seen = [], 0
    for pid in (0, 7, 7, 0, 7, 0, 9, 9):
        seen = watcher.step(seen, pid, lambda: started.append(1))
    assert len(started) == 2


def test_watcher_stays_light():
    code = "import sys, wavedotz.watcher, wavedotz.core.paths; print([m for m in ('pydantic', 'yaml', 'fastapi') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"


def test_setting_turns_the_balloon_off(tmp_path):
    assert cli.opens_with_fl(tmp_path)
    c = cfg.load(tmp_path)
    c.ui.open_with_fl = False
    cfg.save(tmp_path, c)
    assert not cli.opens_with_fl(tmp_path)


def test_balloon_does_not_ask_for_the_panel_or_a_browser_tab(tmp_path, monkeypatch):
    ran, opened = [], []
    monkeypatch.setattr(widget.os, "name", "nt")
    monkeypatch.setattr(widget, "browser", lambda: tmp_path)
    monkeypatch.setattr(widget.subprocess, "Popen", lambda args, **_: ran.append(args))
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    cli.show(tmp_path, {"port": 1, "token": "x"}, browser=False, icon=True)
    assert "--icon" in ran[0] and not (tmp_path / widget.SHOW).exists() and not opened
