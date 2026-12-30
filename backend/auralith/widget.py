"""FL Studio'nun üstünde duran sohbet ikonu ve açılır panel penceresi (Windows).

FL'nin sürecine girmez, penceresini değiştirmez. Panel, ayrı ve boş bir profille açılan Edge/Chrome uygulama
penceresidir; kullanıcının kişisel tarayıcı profili kullanılmaz. İkon ve panel yalnız FL ya da kendileri öndeyken
üstte tutulur, başka programların önünü kapatmaz.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from bisect import bisect_right
from ctypes import wintypes
from pathlib import Path

from .locking import lock

LOCK, SHOW, PLACE = "widget.lock", "panel-goster", "pencere.json"
FL_CLASS, BROWSER_CLASS = "TFruityLoopsMainForm", "Chrome_WidgetWin_1"
SIZE, PANEL_W, PANEL_H = 48, 440, 760
PAGE_CLASS, HIDE = "Chrome_RenderWidgetHostHWND", "Auralith gizle"  # HIDE: frame.js'in yazdığı başlık
ICONS = (48, 60, 72, 96, 120, 144)  # %100-%300 ölçek
# simgenin yüzleri, koyudan açığa; dosyalar mor çizilidir, öbür temalar style.css'teki --g4..--g1 tonlarını izler
FACES = {
    "mor": ("2e1a35", "5f4272", "8562a3", "b08cd9"),
    "mavi": ("11243f", "25508f", "3f7fd0", "77afed"),
    "kirmizi": ("3b1218", "8f2a35", "cf4a50", "ec8280"),
    "yesil": ("10301f", "276b47", "3f9f68", "77cc99"),
    "sari": ("35280b", "86651a", "c99a2b", "e8c45c"),
    "kontrast": ("141414", "3a3a3a", "707070", "b4b4b4"),
}
TOPMOST, NOTOPMOST = -1, -2
NOSIZE, NOMOVE, NOZORDER, NOACTIVATE = 1, 2, 4, 0x10
FRAME = 0xC40000  # başlık çubuğu ve boyutlandırma kenarı


def recolor(rgb: tuple[int, int, int], theme: str) -> tuple[int, int, int]:
    """Mor simgenin bir noktasının seçili temadaki rengi; aydınlığa göre iki komşu tonun arasıdır. Beyaz çizgi beyaz kalır."""
    old, new = ([tuple(bytes.fromhex(c)) for c in ("000000", *FACES[t], "ffffff")] for t in ("mor", theme))
    light = [sum(c) for c in old]
    i = min(bisect_right(light, sum(rgb)), len(light) - 1) - 1
    k = (sum(rgb) - light[i]) / (light[i + 1] - light[i])
    return tuple(round(a + (b - a) * k) for a, b in zip(new[i], new[i + 1]))


def browser() -> Path | None:
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for tail in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for r in roots:
            if r and (Path(r) / tail).is_file():
                return Path(r) / tail
    return None


def spawn(home: Path, panel: bool = True) -> bool:
    """İkonu başlatır; zaten açıksa ondan paneli göstermesini ister. `panel` kapalıysa yalnız ikon gelir."""
    if os.name != "nt" or not browser():
        return False
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    if panel:
        (home / SHOW).touch()
    exe = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(exe if exe.is_file() else sys.executable), "-m", "auralith.widget", "--home", str(home),
                      *([] if panel else ["--icon"])],
                     cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW)
    return True


def place(icon: tuple[int, int, int], size: tuple[int, int], area: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Panel ikonun altında, sağ kenarı hizalı; ekrandan taşmaz. (x, y, genişlik, yükseklik)"""
    x, y, side = icon
    left, top, right, bottom = area
    w, h = min(size[0], right - left), min(size[1], bottom - top)
    return max(left, min(x + side - w, right - w)), max(top, min(y + side + 8, bottom - h)), w, h


class Windows:
    """İhtiyaç duyulan birkaç user32 çağrısı."""

    def __init__(self):
        self.u = ctypes.WinDLL("user32")
        self.u.SetProcessDpiAwarenessContext.argtypes = (wintypes.HANDLE,)
        self.u.SetProcessDpiAwarenessContext(-4)
        self.u.GetForegroundWindow.restype = self.u.FindWindowW.restype = self.u.GetAncestor.restype = wintypes.HWND
        self.u.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT)
        self.u.MonitorFromWindow.restype = wintypes.HANDLE
        self.u.MonitorFromPoint.restype = wintypes.HANDLE
        self.u.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
        self.u.FindWindowExW.restype = wintypes.HWND
        self.u.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
        self.u.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HANDLE, wintypes.BOOL)
        self.g, self.dwm = ctypes.WinDLL("gdi32"), ctypes.WinDLL("dwmapi")
        self.g.CreateRoundRectRgn.restype = wintypes.HANDLE
        self.g.DeleteObject.argtypes = (wintypes.HANDLE,)
        self.scale = self.u.GetDpiForSystem() / 96

    def pid(self, hwnd) -> int:
        p = wintypes.DWORD()
        self.u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(p))
        return p.value

    def fl(self) -> int | None:
        return self.u.FindWindowW(FL_CLASS, None)

    def window_of(self, pid: int) -> int | None:
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            name = ctypes.create_unicode_buffer(64)
            self.u.GetClassNameW(hwnd, name, 64)
            if name.value == BROWSER_CLASS and self.pid(hwnd) == pid and self.u.GetWindowTextLengthW(hwnd) \
                    and self.u.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True
        self.u.EnumWindows(visit, 0)
        return found[0] if found else None

    def area(self, hwnd: int | None = None, point: tuple[int, int] | None = None) -> tuple[int, int, int, int]:
        """Pencerenin ya da noktanın bulunduğu ekranın görev çubuğu dışındaki alanı."""
        class Info(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT),
                        ("flags", wintypes.DWORD)]
        i = Info(size=ctypes.sizeof(Info))
        m = self.u.MonitorFromPoint(wintypes.POINT(*point), 2) if point else \
            self.u.MonitorFromWindow(wintypes.HWND(hwnd), 1)
        self.u.GetMonitorInfoW(m, ctypes.byref(i))
        return i.work.left, i.work.top, i.work.right, i.work.bottom

    def rect(self, hwnd: int) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        self.u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def page(self, hwnd: int) -> tuple[int, int, int, int] | None:
        """Sayfanın pencere içindeki yeri: tarayıcının başlık çubuğu ve kenarları dışında kalan bölüm."""
        child = self.u.FindWindowExW(hwnd, None, PAGE_CLASS, None)
        outer, inner = self.rect(hwnd), self.rect(child) if child else (0, 0, 0, 0)
        if inner[3] <= inner[1]:
            return None
        return inner[0] - outer[0], inner[1] - outer[1], inner[2] - outer[0], inner[3] - outer[1]

    def cut(self, hwnd: int, box: tuple[int, int, int, int]) -> bool:
        """Pencerenin yalnız verilen bölümü görünür. Windows kesilen pencereyi yuvarlatmaz; aynı 8 piksellik köşe burada verilir."""
        left, top, right, bottom = box
        d = round(16 * self.scale)
        region = self.g.CreateRoundRectRgn(left, top, right + 1, bottom + 1, d, d)
        if self.u.SetWindowRgn(hwnd, region, True):
            for what, off in ((38, 1), (34, -2)):  # Windows 11'in cam arka planı ve kenar çizgisi kesilen bölümde görünmesin
                self.dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), what, ctypes.byref(ctypes.c_int(off)), 4)
            style = self.u.GetWindowLongW(wintypes.HWND(hwnd), -16)
            if style & FRAME:  # yoksa kesilen başlık çubuğunun üst kenarı ince bir çizgi olarak görünür
                self.u.SetWindowLongW(wintypes.HWND(hwnd), -16, style & ~FRAME)
                self.u.SetWindowPos(hwnd, None, 0, 0, 0, 0, NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | 0x20)
            return True
        self.g.DeleteObject(region)
        return False

    def title(self, hwnd: int) -> str:
        text = ctypes.create_unicode_buffer(64)
        self.u.GetWindowTextW(wintypes.HWND(hwnd), text, 64)
        return text.value

    def topmost(self, hwnd: int) -> bool:
        return bool(self.u.GetWindowLongW(wintypes.HWND(hwnd), -20) & 8)

    def order(self, hwnd: int, after: int) -> None:
        self.u.SetWindowPos(hwnd, after, 0, 0, 0, 0, NOSIZE | NOMOVE | NOACTIVATE)


class Widget:
    def __init__(self, home: Path, link: dict, panel: bool = True):
        import tkinter
        self.home, self.link, self.w = home, link, Windows()
        self.service: subprocess.Popen | None = None
        self.panel: int | None = None
        self.shown = False
        self.front: bool | None = None
        self.box: tuple[int, int, int, int] | None = None
        self.told = False
        self.with_fl = not panel  # FL ile kendiliğinden geldi, FL ile gider
        # istenerek açıldıysa kullanıcı başka pencereye geçene kadar üstte
        self.hold = self.w.u.GetForegroundWindow() if panel else None
        self.last_ping = self.last_check = time.monotonic()
        self.misses = 0
        self.side = round(SIZE * self.w.scale)
        self.root = r = tkinter.Tk()
        r.title("Auralith")
        r.overrideredirect(True)
        r.attributes("-topmost", True, "-transparentcolor", "#010203")
        x, y = self._start_place()
        r.geometry(f"{self.side}x{self.side}+{x}+{y}")
        c = tkinter.Canvas(r, width=self.side, height=self.side, bg="#010203", highlightthickness=0, cursor="hand2")
        c.pack()
        self.canvas, self.theme, self.config_at = c, None, 0
        self._paint()
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        menu = tkinter.Menu(r, tearoff=0)
        menu.add_command(label="Paneli aç / kapat", command=self.toggle)
        menu.add_command(label="İkonu kapat", command=self.close)
        c.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        r.update_idletasks()
        self.icon = self.w.u.GetAncestor(wintypes.HWND(r.winfo_id()), 2)
        # tıklanınca FL'nin odağını almaz, görev çubuğunda görünmez
        self.w.u.SetWindowLongW(self.icon, -20, self.w.u.GetWindowLongW(self.icon, -20) | 0x08000000 | 0x80)
        if self._asked() or panel:  # Başlat menüsünden açma isteği tam bu sırada gelmiş olabilir
            self.with_fl = False
            self.toggle()
        r.after(200, self._tick)

    def _paint(self) -> None:
        """İkon, panelin kayıtlı temasıyla aynı renktedir; ayar değişince yeniden boyanır."""
        try:
            at = (self.home / "config.yaml").stat().st_mtime_ns
        except OSError:
            at = 1  # henüz ayar yok
        if at == self.config_at:
            return
        import yaml  # bekçi de bu dosyayı yükler, hafif kalsın
        self.config_at, theme = at, "mor"
        try:
            theme = yaml.safe_load((self.home / "config.yaml").read_text(encoding="utf-8"))["ui"]["theme"]
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            pass
        if theme not in FACES:
            theme = "mor"
        if theme != self.theme:
            self.theme = theme
            self._draw(theme)

    def _draw(self, theme: str) -> None:
        import tkinter
        size = max((n for n in ICONS if n <= self.side), default=ICONS[0])
        image = tkinter.PhotoImage(file=Path(__file__).with_name("icons") / f"{size}.png")
        if theme != "mor":
            known: dict[tuple, str] = {}
            for y in range(size):
                for x in range(size):
                    if image.transparency_get(x, y):
                        continue
                    rgb = image.get(x, y)
                    if rgb not in known:
                        known[rgb] = "#%02x%02x%02x" % recolor(rgb, theme)
                    image.put(known[rgb], (x, y))
        self.canvas.delete("all")
        self.canvas.create_image(self.side // 2, self.side // 2, image=image)
        self.image = image  # Tk başvuru tutmaz

    def _start_place(self) -> tuple[int, int]:
        try:
            p = json.loads((self.home / PLACE).read_text(encoding="utf-8"))
            x, y = int(p["x"]), int(p["y"])
            left, top, right, bottom = self.w.area(point=(x, y))
            return max(left, min(x, right - self.side)), max(top, min(y, bottom - self.side))
        except (OSError, ValueError, KeyError, TypeError):
            _, top, right, _ = self.w.area(self.w.fl())
            return right - self.side - round(20 * self.w.scale), top + round(110 * self.w.scale)

    # --- fare -----------------------------------------------------------------
    def _press(self, e) -> None:
        self.grab, self.moved = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y()), False

    def _drag(self, e) -> None:
        dx, dy = e.x_root - self.grab[0], e.y_root - self.grab[1]
        if self.moved or abs(dx) + abs(dy) > 6:
            self.moved = True
            self.root.geometry(f"+{self.grab[2] + dx}+{self.grab[3] + dy}")

    def _release(self, _) -> None:
        if not self.moved:
            return self.toggle()
        (self.home / PLACE).write_text(json.dumps({"x": self.root.winfo_x(), "y": self.root.winfo_y()}),
                                       encoding="utf-8")

    # --- panel ------------------------------------------------------------------
    def toggle(self) -> None:
        if self._alive() and self.shown:
            self.w.u.ShowWindow(self.panel, 0)
            self.shown = False
        elif self._alive():
            self._show()
        elif self.panel or not (self.shown and self.service and self.service.poll() is None):  # açılmakta değil
            self._drop()  # penceresi kapanmış tarayıcı yaşıyorsa yeni pencere ona devredilir ve bulunamaz
            if self.service:
                return
            self.panel, self.box, self.shown, self.opened = None, None, True, time.monotonic()
            url = f"http://127.0.0.1:{int(self.link['port'])}/#t={self.link['token']}&w=1"
            self.service = subprocess.Popen([
                str(browser()), f"--app={url}", f"--user-data-dir={self.home / 'panel-profili'}", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-mode",
                f"--window-size={PANEL_W},{PANEL_H}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)

    def _alive(self) -> bool:
        """Windows pencere numaralarını yeniden kullanır; hâlâ bizim tarayıcımızın mı diye bakılır."""
        return bool(self.panel and self.service and self.w.u.IsWindow(self.panel)
                    and self.w.pid(self.panel) == self.service.pid)

    def _show(self, first: bool = False) -> None:
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if first:
            spot = place((x, y, self.side), (round(PANEL_W * self.w.scale), round(PANEL_H * self.w.scale)),
                         self.w.area(point=(x, y)))
            self.w.u.SetWindowPos(self.panel, TOPMOST, *spot, 0)
        self.w.u.ShowWindow(self.panel, 5)
        self.w.order(self.panel, TOPMOST)
        self.w.u.SetForegroundWindow(self.panel)
        self.shown, self.front, self.hold = True, None, self.w.u.GetForegroundWindow()

    def _frame(self) -> None:
        """Panelin çerçevesini boyuna uydurur, sayfadaki gizle düğmesini dinler."""
        before, self.told = self.told, self.w.title(self.panel) == HIDE
        if self.told and not before:  # gizli sayfa başlığını geç düzeltir; aynı istek ikinci kez sayılmaz
            self.w.u.ShowWindow(self.panel, 0)
            self.shown = False
            return
        box = self.w.page(self.panel)
        if not box or box == self.box or not self.w.cut(self.panel, box):
            return
        if not self.box:  # ilk açılış: görünen bölüm, pencere için ayrılan yeri doldursun
            left, top, right, bottom = self.w.rect(self.panel)
            w, h = right - left, bottom - top
            self.w.u.SetWindowPos(self.panel, None, left - box[0], top - box[1], w + w - (box[2] - box[0]),
                                  h + h - (box[3] - box[1]), NOZORDER | NOACTIVATE)
        self.box = box

    # --- döngü --------------------------------------------------------------------
    def _asked(self) -> bool:
        """Paneli gösterme isteği: dosya görülünce silinir. Eskisi, açılamamış bir denemeden kalmıştır."""
        f = self.home / SHOW
        try:
            fresh = time.time() - f.stat().st_mtime < 60
            f.unlink()
            return fresh
        except OSError:
            return False

    def _tick(self) -> None:
        if read_link(self.home) != self.link:  # servis kapandı ya da yeniden başladı
            return self.close()
        if time.monotonic() - self.last_check > 10:  # servis çöktüyse service.json geride kalır
            self.last_check = time.monotonic()
            self.misses = 0 if listening(self.link) else self.misses + 1
            if self.misses == 3 or (self.with_fl and not self.shown and not self.w.fl()):
                return self.close()
        if self.shown and not self.panel and self.service:
            self.panel = self.w.window_of(self.service.pid)
            if self.panel:
                self._show(first=True)
            elif self.service.poll() is not None or time.monotonic() - self.opened > 30:
                self._drop()  # tarayıcı açılamadı; sonraki tıklama yeniden denesin
        elif self.panel and not self._alive():  # kullanıcı pencereyi X ile kapattı
            self.panel, self.shown = None, False
        self._paint()
        if self._asked():
            self.with_fl = False
            if not self.shown:
                self.toggle()
        if self.shown and self._alive():
            self._frame()
        self._stack()
        if time.monotonic() - self.last_ping > 60 and self.w.fl():
            self.last_ping = time.monotonic()
            ping(self.link)
        self.root.after(200, self._tick)

    def _stack(self) -> None:
        fg, fl = self.w.u.GetForegroundWindow(), self.w.fl()
        if not fg:
            return
        ours = {os.getpid(), self.service.pid if self.service else 0}
        if fg != self.hold:
            self.hold = None
        front = not fl or self.hold is not None or self.w.pid(fg) in ours | {self.w.pid(fl)}
        if front == self.front:
            return
        self.front = front
        self.w.u.ShowWindow(self.icon, 4 if front else 0)
        if front:
            self.w.order(self.icon, TOPMOST)
        if self.shown and self._alive():
            self.w.order(self.panel, TOPMOST if front else NOTOPMOST)
            if not front and not self.w.topmost(fg):  # hep üstte duran pencerenin arkası da üst katmandır
                self.w.order(self.panel, fg)  # öndeki programın arkasına

    def _drop(self) -> None:
        """Penceresi hiç çıkmamış tarayıcıyı bırakır."""
        if self.service and self.service.poll() is None:
            self.service.terminate()
            try:
                self.service.wait(3)
            except subprocess.TimeoutExpired:
                self.panel, self.shown = None, False
                return  # hâlâ kapanıyor; sonraki tıklama yeniden dener
        self.service, self.panel, self.shown = None, None, False

    def close(self) -> None:
        if self.shown and not self.panel:
            self._drop()
        if self._alive():
            self.w.u.PostMessageW(self.panel, 0x10, 0, 0)  # WM_CLOSE
        self.root.destroy()


def read_link(home: Path) -> dict | None:
    try:
        return json.loads((home / "service.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def listening(link: dict) -> bool:
    try:
        socket.create_connection(("127.0.0.1", int(link["port"])), timeout=0.5).close()
        return True
    except OSError:
        return False


def ping(link: dict) -> None:
    """FL açıkken servis boşta sayılıp kapanmasın."""
    req = urllib.request.Request(f"http://127.0.0.1:{int(link['port'])}/v1/config",
                                 headers={"X-Auralith-Token": link["token"]})
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=1).close()
    except OSError:
        pass


def main() -> int:
    p = argparse.ArgumentParser(prog="auralith.widget")
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--icon", action="store_true", help="paneli açma, yalnız ikon")
    a = p.parse_args()
    home = a.home
    end = time.monotonic() + 5  # önceki servisin ikonu kapanıyor olabilir
    while not (held := lock(home, LOCK)):
        if time.monotonic() > end:
            return 0  # açık ikon isteği dosyadan gördü
        time.sleep(0.3)
    try:
        link = read_link(home)
        if link:
            Widget(home, link, not a.icon).root.mainloop()
    finally:
        held.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
