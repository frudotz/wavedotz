"""FL Studio'nun tarayıcısından açık projeye ses kanalı ekler (FL 26.2.3'te denendi).

FL'nin betik API'si ses dosyası yükleyemiyor. Bunun yerine ses, benzersiz adla FL'nin kendi ses klasörüne kopyalanır,
tarayıcının arama kutusunda aranır (tek sonuç kendiliğinden seçilir) ve öğe menüsünden "Open in new channel" seçilir.
Fare ve klavye kullanılmaz: iletiler yalnız ilgili FL penceresine gönderilir. Listede adım adım gezinilmez; FL her
durakta sesi çalar ve art arda gezinme pencereyi dondurabilir.
"""
from __future__ import annotations

import ctypes
import hashlib
import re
import shutil
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .base import DawError

FOLDER = Path("Audio") / "Recorded" / "Auralith"  # FL'nin arama dizinine giren kullanıcı klasörü
AUDIO = 7  # ui.getFocusedNodeFileType: ses dosyası
CHAR, KEYDOWN, KEYUP, LDOWN, LUP = 0x102, 0x100, 0x101, 0x201, 0x202
DOWN, ENTER, ESC = 0x28, 0x0D, 0x1B


def token(src: Path) -> str:
    """Aranacak ad: aynı ses hep aynı dosyaya gider. Arama kutusu boşluk kabul etmez."""
    return "auralith" + hashlib.sha256(src.read_bytes()).hexdigest()[:12]


def stage(sources: list[Path], root: Path) -> bool:
    """Sesleri FL'nin göreceği klasöre kopyalar; yeni dosya varsa True. Proje bu dosyaları kullanır, silinmez."""
    folder, new = root / FOLDER, False
    folder.mkdir(parents=True, exist_ok=True)
    for src in sources:
        name = re.sub(r"[^\w \-]+", "", src.stem)[:60].strip()
        if not find(folder, token(src)):
            part = folder / f"{token(src)}.kopya"
            shutil.copyfile(src, part)
            part.rename(folder / f"{token(src)} {name}{src.suffix.lower()}")
            new = True
    return new


def find(folder: Path, name: str) -> Path | None:
    return next((f for f in folder.glob(f"{name} *") if f.is_file()), None)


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

    def press(self, menu: int, *keys: int) -> None:
        for key in keys:
            self.u.PostMessageW(menu, KEYDOWN, key, 1)
            self.u.PostMessageW(menu, KEYUP, key, 0xC0000001 - (1 << 32))
            time.sleep(0.15)


class SampleLoader:
    def __init__(self, call: Callable[..., Any], screen: Any = None, wait: Callable[[float], None] = time.sleep):
        self.call, self.screen, self.wait = call, screen or Screen(), wait

    def ready(self) -> None:
        if self.call("transport.status").get("is_playing"):
            raise DawError("Ses eklemek için önce FL Studio'da çalmayı durdur.")
        if self.screen.menus():
            raise DawError("FL Studio'da açık bir menü var; kapatıp yeniden iste.")

    def refresh(self) -> None:
        self.ready()
        self.call("ui.showWindow", name="browser")
        self.wait(0.5)
        self.screen.refresh()
        self.wait(5)  # FL yeni dosyaları arama dizinine alır

    def _focused(self, name: str) -> bool:
        r = self.call("ui.browserNavigate", direction=0)  # 0: yalnız okur
        return r.get("file_type") == AUDIO and str(r.get("caption")).startswith(name)

    def load(self, name: str) -> dict:
        """`name` ile başlayan sesi yeni kanala açar ve FL'nin bildirdiği kanalı döndürür."""
        self.ready()
        before = self.call("channels.all")["channels"]
        self.call("ui.showWindow", name="browser")
        self.wait(0.5)
        try:
            for _ in range(2):  # kutuda kullanıcının araması kaldıysa ilk deneme boş döner
                self.screen.type(name)
                self.wait(2)
                if self._focused(name):
                    break
                self.screen.clear()
                self.wait(1)
            else:
                raise DawError("Ses FL Studio'nun tarayıcısında bulunamadı. Tarayıcıda ALL sekmesini aç ve yeniden iste.")
            self.call("ui.browserSelect")
            self.wait(0.6)
            menus = self.screen.menus()
            if len(menus) != 1:
                raise DawError("FL Studio ses menüsünü açmadı.")
            self.screen.press(menus[0], DOWN, DOWN, ENTER)  # 1: Send to selected channel, 2: Open in new channel
            for _ in range(10):
                self.wait(0.5)
                now = self.call("channels.all")["channels"]
                if len(now) != len(before):
                    break
            if len(now) != len(before) + 1 or not str(now[-1]["name"]).startswith(name):
                raise DawError("FL Studio sesi yeni kanala açmadı.")
        except DawError:
            for menu in self.screen.menus():
                self.screen.press(menu, ESC)
            raise
        self.screen.clear()
        self.wait(1)  # önizleme bitsin, sesler üst üste binmesin
        return now[-1]
