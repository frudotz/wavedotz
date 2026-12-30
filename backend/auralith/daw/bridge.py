"""FL Studio köprü betiklerini kurar, kaldırır ve bağlantıyı yalnız okuyarak sınar.

flmcp-studio'nun kendi kurucusu kullanılmaz: yedek almaz ve bütün FL sürümlerinin MIDI
ayarını değiştirir. MIDI girişi kullanıcı tarafından FL içinde seçilir.
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

SCRIPTS = ("device_FLStudioMCP.py", "ComposeWithLLM.pyscript")


def _pairs() -> list[tuple[Path, Path]]:
    import fl_studio_mcp
    from fl_studio_mcp import paths
    src = Path(fl_studio_mcp.__file__).parent / "fl_bridge"
    return [(src / SCRIPTS[0], paths.bridge_dir() / SCRIPTS[0]),
            (src / "piano_roll" / SCRIPTS[1], paths.piano_roll_dir() / SCRIPTS[1])]


def install(pairs: list[tuple[Path, Path]] | None = None) -> list[str]:
    out = []
    for src, dst in pairs or _pairs():
        if dst.is_file() and dst.read_bytes() == src.read_bytes():
            out.append(f"Zaten güncel: {dst}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            old = dst.with_name(f"{dst.name}.yedek-{time.strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(dst, old)
            out.append(f"Önceki dosyanın yedeği: {old}")
        shutil.copyfile(src, dst)
        out.append(f"Kopyalandı: {dst}")
    return out


def remove(pairs: list[tuple[Path, Path]] | None = None) -> list[str]:
    """Yalnız bizim kopyaladığımızla birebir aynı dosyayı siler."""
    out = []
    for src, dst in pairs or _pairs():
        if not dst.is_file():
            continue
        if dst.read_bytes() != src.read_bytes():
            out.append(f"Değiştirilmiş olduğu için bırakıldı: {dst}")
            continue
        dst.unlink()
        out.append(f"Silindi: {dst}")
    return out or ["Kaldırılacak köprü betiği yok."]


def check(daw) -> list[str]:
    """FL'ye yazmaz."""
    if not daw.connected():
        return ["Bağlantı yok. FL Studio açık mı, MIDI girişinde 'fLMCP Bridge' seçili mi, loopMIDI çalışıyor ve 'fLMCP' portu var mı?"]
    s = daw.snapshot()
    return [f"Bağlı. Tempo {s.tempo_bpm}, {len(s.channels)} kanal, {len(s.mixer)} mixer kanalı, {len(s.patterns)} pattern.",
            f"Proje dosyası: {s.path or 'bulunamadı (kaydedilmemiş, aynı adda birden çok dosya ya da birden çok FL açık)'}",
            "Kaydedilmemiş değişiklik var." if s.dirty else "Proje kaydedilmiş."]
