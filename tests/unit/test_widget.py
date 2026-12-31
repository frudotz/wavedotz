import os
import socket
from types import SimpleNamespace

import pytest

from wavedotz.widget import FACES, ICONS, NOTOPMOST, SHOW, TOPMOST, Widget, listening, place, recolor


def test_panel_opens_under_icon_and_stays_on_screen():
    area = (0, 0, 2560, 1400)
    assert place((2492, 110, 48), (440, 760), area) == (2100, 166, 440, 760)
    assert place((10, 1300, 48), (440, 760), area) == (0, 640, 440, 760)
    assert place((-500, 50, 48), (440, 2000), (-1920, 0, 0, 1040)) == (-892, 0, 440, 1040)


FL, PANEL, ICON, OTHER, TASKBAR = 10, 20, 30, 40, 50


class FakeWindows:
    def __init__(self):
        self.fg, self.orders, self.icon_visible, self.u = FL, [], None, self
        self.owners, self.posted = {FL: 1, PANEL: 2}, []

    def GetForegroundWindow(self):
        return self.fg

    def ShowWindow(self, hwnd, how):
        if hwnd == ICON:
            self.icon_visible = how != 0

    def PostMessageW(self, hwnd, *_):
        self.posted.append(hwnd)

    def IsWindow(self, hwnd):
        return True

    def fl(self):
        return FL

    def pid(self, hwnd):
        return self.owners.get(hwnd, 99)

    def topmost(self, hwnd):
        return hwnd == TASKBAR

    def order(self, hwnd, after):
        self.orders.append((hwnd, after))


@pytest.fixture
def widget():
    w = Widget.__new__(Widget)
    w.w, w.panel, w.icon, w.shown, w.front, w.hold = FakeWindows(), PANEL, ICON, True, None, None
    w.told = False
    w.service = SimpleNamespace(pid=2, poll=lambda: None, terminate=lambda: w.ended.append(2),
                                wait=lambda _: None)
    w.ended, w.root = [], SimpleNamespace(destroy=lambda: None)
    return w


def test_panel_stays_above_fl_when_fl_is_clicked(widget):
    widget._stack()
    assert widget.w.icon_visible and widget.w.orders[-1] == (PANEL, TOPMOST)


def test_panel_goes_behind_another_program(widget):
    widget.w.fg = OTHER
    widget._stack()
    assert not widget.w.icon_visible and widget.w.orders == [(PANEL, NOTOPMOST), (PANEL, OTHER)]


def test_panel_does_not_join_topmost_band_of_the_taskbar(widget):
    widget.w.fg = TASKBAR
    widget._stack()
    assert widget.w.orders == [(PANEL, NOTOPMOST)]


def test_panel_opened_on_request_stays_until_user_switches(widget):
    widget.w.fg = widget.hold = OTHER
    widget._stack()
    assert widget.w.orders[-1] == (PANEL, TOPMOST)
    widget.w.fg = TASKBAR
    widget._stack()
    assert widget.w.orders[-1] == (PANEL, NOTOPMOST)


def test_dead_service_is_noticed():
    with socket.create_server(("127.0.0.1", 0)) as s:
        link = {"port": s.getsockname()[1]}
        assert listening(link)
    assert not listening(link)


def test_icons_are_shipped():
    from pathlib import Path

    import wavedotz
    assert all((Path(wavedotz.__file__).parent / "icons" / f"{n}.png").is_file() for n in ICONS)


def test_icon_takes_the_shades_of_the_theme():
    from wavedotz.core.config import THEMES
    assert set(FACES) == set(THEMES)
    for theme, faces in FACES.items():
        for old, new in zip(FACES["mor"], faces):
            assert recolor(tuple(bytes.fromhex(old)), theme) == tuple(bytes.fromhex(new))
        assert recolor((255, 255, 255), theme) == (255, 255, 255)


def test_icon_is_repainted_only_when_the_saved_theme_changes(widget, tmp_path):
    drawn, f = [], tmp_path / "config.yaml"
    widget.home, widget.theme, widget.config_at, widget._draw = tmp_path, None, 0, drawn.append
    widget._paint()
    for n, text in enumerate(("ui: {theme: mavi}", "ui: {theme: mavi, producer_name: a}", "ui: {theme: yok}", "[")):
        f.write_text(text, encoding="utf-8")
        os.utime(f, (n + 10, n + 10))
        widget._paint()
        widget._paint()
    assert drawn == ["mor", "mavi", "mor"]


def test_reused_window_number_is_not_ours(widget):
    widget.w.owners[PANEL] = 77
    widget.close()
    assert widget.w.posted == []


def test_browser_without_a_window_is_ended_with_the_icon(widget):
    widget.panel = None
    widget.close()
    assert widget.ended == [2] and not widget.shown


def test_browser_opens_when_the_small_window_cannot(tmp_path, monkeypatch):
    from wavedotz import __main__ as cli, widget as module
    opened = []

    def broken(_):
        raise OSError("x")
    monkeypatch.setattr(module, "spawn", broken)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    cli.show(tmp_path, {"port": 1, "token": "t"}, False)
    assert opened == ["http://127.0.0.1:1/#t=t"]


def test_click_after_window_was_closed_opens_a_new_one(widget, monkeypatch, tmp_path):
    from wavedotz import widget as module
    started = []
    monkeypatch.setattr(module, "browser", lambda: tmp_path / "msedge.exe")
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: started.append(a) or "yeni")
    widget.panel, widget.shown, widget.home, widget.link = None, False, tmp_path, {"port": 1, "token": "t"}
    widget.service.wait = lambda _: None
    widget.toggle()
    assert widget.ended == [2] and started and widget.service == "yeni" and widget.shown
    widget.service = SimpleNamespace(poll=lambda: None)
    widget.toggle()  # açılırken ikinci tıklama yeni süreç başlatmaz
    assert len(started) == 1


def test_browser_that_refuses_to_end_is_not_abandoned(widget, monkeypatch):
    from wavedotz import widget as module

    def slow(_):
        raise module.subprocess.TimeoutExpired("msedge", 3)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: pytest.fail("ikinci süreç açıldı"))
    widget.panel, widget.shown, widget.service.wait = None, False, slow
    widget.toggle()
    assert widget.service and not widget.shown


@pytest.fixture
def ticking(widget, monkeypatch):
    """FL ile kendiliğinden gelmiş, paneli kapalı ikon."""
    widget.closed = []
    widget.home, widget.link, widget.panel, widget.shown = None, {}, None, False
    widget.service, widget.with_fl, widget.misses, widget.last_check = None, True, 0, -100
    widget.last_ping = float("inf")
    widget.root = SimpleNamespace(destroy=lambda: widget.closed.append(1), after=lambda *_: None)
    widget._asked, widget._paint = lambda: False, lambda: None
    monkeypatch.setattr("wavedotz.widget.read_link", lambda _: widget.link)
    monkeypatch.setattr("wavedotz.widget.listening", lambda _: True)
    return widget


def test_icon_that_came_with_fl_leaves_with_fl(ticking):
    ticking._tick()
    assert not ticking.closed and not ticking.shown
    ticking.w.fl, ticking.last_check = lambda: None, -100
    ticking._tick()
    assert ticking.closed


def test_icon_opened_from_the_start_menu_stays_without_fl(ticking):
    ticking.w.fl, ticking.with_fl = lambda: None, False
    ticking._tick()
    assert not ticking.closed


def test_open_request_is_seen_once_and_old_ones_are_ignored(widget, tmp_path):
    widget.home, flag = tmp_path, tmp_path / SHOW
    flag.touch()
    assert widget._asked() and not flag.exists() and not widget._asked()
    flag.touch()
    os.utime(flag, (0, 0))
    assert not widget._asked() and not flag.exists()


def test_first_frame_keeps_the_visible_part_at_the_planned_size(widget):
    moved, w = [], widget.w
    w.title, w.rect = lambda _: "Wavedotz", lambda _: (100, 200, 540, 960)
    w.page, w.cut = lambda _: (8, 31, 432, 752), lambda *_: True
    w.SetWindowPos = lambda *a: moved.append(a[2:6])
    widget.box = None
    widget._frame()
    assert moved == [(92, 169, 456, 799)]
    w.page = lambda _: (8, 31, 448, 791)
    widget._frame()
    assert len(moved) == 1 and widget.box == (8, 31, 448, 791)


def test_hide_button_on_the_page_hides_the_window(widget):
    widget.w.title, widget.w.page = lambda _: "Wavedotz gizle", lambda _: None
    widget._frame()
    assert not widget.shown
    widget.shown = True  # hemen yeniden açıldı, sayfa başlığını henüz düzeltmedi
    widget._frame()
    assert widget.shown
