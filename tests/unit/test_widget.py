import socket
from types import SimpleNamespace

import pytest

from auralith.widget import ICONS, NOTOPMOST, TOPMOST, Widget, listening, place


def test_panel_opens_under_icon_and_stays_on_screen():
    area = (0, 0, 2560, 1400)
    assert place((2492, 110, 48), (440, 760), area) == (2100, 166, 440, 760)
    assert place((10, 1300, 48), (440, 760), area) == (0, 640, 440, 760)
    assert place((-500, 50, 48), (440, 2000), (-1920, 0, 0, 1040)) == (-892, 0, 440, 1040)


FL, PANEL, ICON, OTHER, TASKBAR = 10, 20, 30, 40, 50


class FakeWindows:
    def __init__(self):
        self.fg, self.orders, self.icon_visible, self.u = FL, [], None, self

    def GetForegroundWindow(self):
        return self.fg

    def ShowWindow(self, hwnd, how):
        if hwnd == ICON:
            self.icon_visible = how != 0

    def IsWindow(self, hwnd):
        return True

    def fl(self):
        return FL

    def pid(self, hwnd):
        return {FL: 1, PANEL: 2}.get(hwnd, 99)

    def topmost(self, hwnd):
        return hwnd == TASKBAR

    def order(self, hwnd, after):
        self.orders.append((hwnd, after))


@pytest.fixture
def widget():
    w = Widget.__new__(Widget)
    w.w, w.panel, w.icon, w.shown, w.front, w.hold = FakeWindows(), PANEL, ICON, True, None, None
    w.service = SimpleNamespace(pid=2)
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

    import auralith
    assert all((Path(auralith.__file__).parent / "icons" / f"{n}.png").is_file() for n in ICONS)
