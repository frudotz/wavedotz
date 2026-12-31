"""FL Studio'nun tarayıcısından açık projeye kanal ekler (FL 26.2.3'te denendi).

FL'nin betik API'si ses ya da enstrüman yükleyemiyor. Bunun yerine Wavedotz'un tek yardımcı kanal kaydına (HELPER)
hangi sesin kullanılacağı yazılır, kayıt tarayıcının arama kutusunda bulunur ve "Open in new channel" seçilir.
Kullanıcının ses ve plugin dosyaları kopyalanmaz, taşınmaz, adları değişmez; kanal sesi kendi konumundan okur.
Fare ve klavye kullanılmaz: iletiler yalnız ilgili FL penceresine gönderilir. Listede adım adım gezinilmez; FL her
durakta sesi çalar ve art arda gezinme pencereyi dondurabilir.
"""
from __future__ import annotations

import ctypes
import struct
import time
from collections import Counter
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

from fl_studio_mcp import flp_parser, flp_writer

from .base import DawBusy, DawDisconnected, DawError

FOLDER = Path("Audio") / "Recorded" / "Wavedotz"  # FL'nin arama dizinine giren kullanıcı klasörü
HELPER = "wavedotzkanal"  # arama kutusu boşluk kabul etmez; ad başka hiçbir şeyle eşleşmemeli
CHAR, KEYDOWN, KEYUP, LDOWN, LUP, CLOSE = 0x102, 0x100, 0x101, 0x201, 0x202, 0x10
DOWN, UP, HOME, END, ENTER, ESC = 0x28, 0x26, 0x24, 0x23, 0x0D, 0x1B
RECENT = 13  # File menüsünde "Recent projects" altındaki ilk satırın sırası (26.2.3)


def sampler(template: bytes, sample: Path, channel: int, cut_self: bool) -> bytes:
    """FL'nin boş Sampler kaydına ses yolunu ve "Cut itself" ayarını yazar."""
    enc, body, seen = flp_writer._encode_event, b"", set()
    if template[:4] != b"FLhd" or template[14:18] != b"FLdt":
        raise DawError("FL Studio'nun Sampler kaydı okunamadı.")
    for event, _, raw in flp_parser._iter_raw_events(memoryview(template[22:])):
        seen.add(event)
        if event == 199:  # sürüm: 11.5'ten sonra metinler UTF-16
            body += enc(199, b"11.5.13\0")
        elif event == 132:
            body += enc(132, (channel + 1) * 0x10001 if cut_self else 0)
        elif event == 192:  # eski biçimde ad; kanal adını Wavedotz sonradan yazar
            body += enc(196, f"{sample}\0".encode("utf-16-le"))
        else:
            body += bytes(raw)
    if not {199, 132, 192} <= seen:
        raise DawError("FL Studio'nun Sampler kaydı beklenen biçimde değil.")
    return template[:18] + struct.pack("<I", len(body)) + body


def from_the_end(keys: list[int]) -> list[int]:
    """Köprü menüde satırı "seçim yok" varsayıp yukarı sayar; imleç menünün üstündeyse yanlış satır çalışırdı.

    END her durumda son satırı seçer: ilk UP onun yerini tutar."""
    return [END, *keys[1:]] if keys and keys[0] == UP and keys[-1] == ENTER else keys


def under_header(plain: list[int], lit: list[int]) -> bool:
    """Seçili satır, menüdeki tek renkli başlık şeridinin ("Recent projects") hemen altında mı."""
    rows = [y for y, (a, b) in enumerate(zip(plain, lit)) if a != b]
    if len(plain) != len(lit) or len(rows) < 10 or rows[-1] - rows[0] >= len(rows) + 2:
        return False
    ground = Counter(plain).most_common(1)[0][0]
    above = plain[max(0, rows[0] - 10):rows[0] - 1]
    return len(above) == 9 and len(set(above)) == 1 and above[0] != ground


class Screen:
    """Yalnız FL'nin tarayıcı ve menü pencerelerine ileti gönderir."""

    def __init__(self) -> None:
        self.u = u = ctypes.WinDLL("user32")
        u.FindWindowW.restype = u.GetParent.restype = wintypes.HWND
        u.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    def _class(self, hwnd: int) -> str:
        name = ctypes.create_unicode_buffer(80)
        self.u.GetClassNameW(wintypes.HWND(hwnd), name, 80)
        return name.value

    def _rect(self, hwnd: int) -> wintypes.RECT:
        r = wintypes.RECT()
        self.u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return r

    def _pid(self, hwnd: int) -> int:
        p = wintypes.DWORD()
        self.u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(p))
        return p.value

    def _inside(self, parent: int | None, wanted: str) -> list[int]:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if self._class(hwnd) == wanted and self.u.IsWindowVisible(wintypes.HWND(hwnd)):
                found.append(hwnd)
            return True
        if parent is None:
            self.u.EnumWindows(visit, 0)
        else:
            self.u.EnumChildWindows(wintypes.HWND(parent), visit, 0)
        return found

    def _one(self, wanted: str) -> int:
        main = self.u.FindWindowW("TFruityLoopsMainForm", None)
        browser = self._inside(main, "TSampleListForm") if main else []
        hits = self._inside(browser[0], wanted) if len(browser) == 1 else []
        if len(hits) != 1:
            raise DawError("FL Studio'nun tarayıcısı bulunamadı; ALL sekmesi açık ve görünür olmalı.")
        return hits[0]

    def _click(self, hwnd: int, x: int, y: int) -> None:
        self.u.PostMessageW(hwnd, LDOWN, 1, y << 16 | x)
        time.sleep(0.06)
        self.u.PostMessageW(hwnd, LUP, 0, y << 16 | x)

    def refresh(self) -> None:
        """Başlıktaki "Reread structure" düğmesi."""
        bar = self._one("TNewCaption")
        r = self._rect(bar)
        h = r.bottom - r.top
        self._click(bar, round(h * 1.65), h // 2)

    def clear(self) -> None:
        """Arama kutusunun yanındaki X. Yalnız kutu doluyken çağrılır."""
        panel = self.u.GetParent(wintypes.HWND(self._one("TQuickEdit")))
        r = self._rect(panel)
        h = r.bottom - r.top
        self._click(panel, r.right - r.left - round(h * 0.4), h // 2)

    def type(self, text: str) -> None:
        box = self._one("TQuickEdit")
        for ch in text:
            self.u.PostMessageW(box, CHAR, ord(ch), 1)
            time.sleep(0.05)

    def menus(self) -> list[int]:
        main = self.u.FindWindowW("TFruityLoopsMainForm", None)
        return [h for h in self._inside(None, "TQuickPopupMenuWindow") if self._pid(h) == self._pid(main)]

    def beside_browser(self, menu: int) -> bool:
        """Öğe menüsü tarayıcının sağ kenarında açılır; FILE gibi başka bir menüye tuş gönderilmez."""
        panel, r = self._rect(self.u.GetParent(wintypes.HWND(self._one("TQuickEdit")))), self._rect(menu)
        width = panel.right - panel.left
        return panel.right - width // 4 <= r.left <= panel.right + width // 4

    def press(self, menu: int, *keys: int) -> None:
        """Tuşlar arada beklenmeden gönderilir: FL menüsü gerçek imlecin altındaki satırı seçer, fare araya girmesin."""
        for key in keys:
            self.u.PostMessageW(menu, KEYDOWN, key, 1)
            self.u.PostMessageW(menu, KEYUP, key, 0xC0000001 - (1 << 32))
        time.sleep(0.15)

    def _strip(self, hwnd: int) -> list[int]:
        """Menünün sol kenarındaki piksel sütunu; yazı içermez."""
        g = ctypes.WinDLL("gdi32")
        for f in (self.u.GetWindowDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.SelectObject):
            f.restype = ctypes.c_void_p
        r = self._rect(hwnd)
        h = r.bottom - r.top
        dc = ctypes.c_void_p(self.u.GetWindowDC(wintypes.HWND(hwnd)))
        mem = ctypes.c_void_p(g.CreateCompatibleDC(dc))
        bmp = ctypes.c_void_p(g.CreateCompatibleBitmap(dc, r.right - r.left, h))
        old = ctypes.c_void_p(g.SelectObject(mem, bmp))
        try:
            self.u.PrintWindow(wintypes.HWND(hwnd), mem, 2)
            return [g.GetPixel(mem, 4, y) for y in range(h)]
        finally:
            g.SelectObject(mem, old)
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            self.u.ReleaseDC(wintypes.HWND(hwnd), dc)

    def reopen_recent(self) -> bool:
        """File > Recent projects'teki ilk (açık) projeyi yeniden açar. Doğru satır doğrulanamazsa seçmeden kapatır."""
        main = self.u.FindWindowW("TFruityLoopsMainForm", None)
        bars = self._inside(main, "TNewMenu") if main else []
        if len(bars) != 1 or self.menus():
            return False
        r = self._rect(bars[0])
        self._click(bars[0], (r.bottom - r.top) // 2, (r.bottom - r.top) // 2)
        time.sleep(0.8)
        menus = self.menus()
        if len(menus) == 1 and abs(self._rect(menus[0]).left - r.left) < 10:
            plain = self._strip(menus[0])
            self.press(menus[0], HOME, *[DOWN] * (RECENT - 1))
            time.sleep(0.2)
            if under_header(plain, self._strip(menus[0])):
                self.press(menus[0], ENTER)
                return True
        for menu in menus:
            self.press(menu, ESC)
        time.sleep(0.5)
        return False

    def cancel_question(self) -> bool:
        """FL'nin açtığı "Save changes?" sorusunu X ile (Cancel) kapatır; "Yes" yeni dosyayı eskisiyle ezerdi."""
        main = self.u.FindWindowW("TFruityLoopsMainForm", None)
        asked = [h for h in self._inside(None, "TMsgForm") if self._pid(h) == self._pid(main)]
        for hwnd in asked:
            self.u.PostMessageW(hwnd, CLOSE, 0, 0)
        if asked:
            time.sleep(1)
        return bool(asked)


class ChannelLoader:
    def __init__(self, call: Callable[..., Any], root: Path, screen: Any = None, wait: Callable[[float], None] = time.sleep):
        self.call, self.screen, self.wait = call, screen or Screen(), wait
        self.file = root / FOLDER / f"{HELPER}.fst"

    def busy(self) -> str:
        """Şu an kanal eklenemiyorsa nedeni; kullanıcının şarkısı ya da menüsü kapatılmaz."""
        if self.call("transport.status").get("is_playing"):
            return "Bunun için FL Studio'da çalmayı durdur."
        return "FL Studio'da açık bir menü var; onu kapat." if self.screen.menus() else ""

    def ready(self) -> None:
        for _ in range(15):  # az önce nota okurken açtığımız betik menüsü ~1 sn sonra kapanır; kullanıcınınki sanılmasın
            if not self.screen.menus():
                break
            self.wait(0.2)
        if why := self.busy():
            raise DawBusy(why)

    def _browser(self) -> None:
        self.call("ui.showWindow", name="browser")  # eklenen kanalın penceresi öne geçer; menü komutu öndeki pencereye gider
        self.wait(0.5)

    def _find(self) -> bool:
        self._browser()
        self.screen.type(HELPER)
        self.wait(2)
        if self.call("ui.browserNavigate", direction=0).get("caption") == self.file.name:  # 0: yalnız okur
            return True
        self.screen.clear()
        self.wait(1)
        return False

    def load(self, preset: bytes) -> dict:
        """Kaydı yeni kanala açar ve FL'nin bildirdiği kanalı döndürür."""
        for _ in range(20):  # plan ortasında kısa süre açılan menü işi düşürmesin
            if not self.busy():
                break
            self.wait(1)
        self.ready()
        before = self.call("channels.all")["channels"]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_bytes(preset)
        try:
            if not self._find():  # ilk kullanım ya da kutuda kalmış bir arama
                self._browser()
                self.screen.refresh()
                self.wait(5)  # FL yeni dosyayı arama dizinine alır
                if not self._find():
                    raise DawError("FL Studio'nun tarayıcısında arama yapılamadı. Tarayıcıda ALL sekmesini aç ve yeniden iste.")
            self._browser()
            self.call("ui.browserSelect")
            self.wait(0.6)
            menus = self.screen.menus()
            if len(menus) != 1 or not self.screen.beside_browser(menus[0]):
                raise DawError("FL Studio beklenen menüyü açmadı; hiçbir şey seçilmedi.")
            self.screen.press(menus[0], HOME, DOWN, ENTER)  # 1: Send to selected channel, 2: Open in new channel
            now = before
            for _ in range(40):  # ağır bir plugin açılırken köprü bir süre yanıt vermeyebilir
                self.wait(0.5)
                try:
                    now = self.call("channels.all")["channels"]
                except DawDisconnected:
                    continue
                # kanal önce listeye girer, adını plugin yüklenince alır
                if len(now) > len(before) + 1 or len(now) > len(before) and now[-1]["name"] == HELPER:
                    break
            if len(now) != len(before) + 1 or now[-1]["name"] != HELPER:
                raise DawError("FL Studio yeni kanalı açmadı.")
        except DawError:
            for menu in self.screen.menus():
                self.screen.press(menu, ESC)
            raise
        self.screen.clear()
        self.wait(1)
        return now[-1]
