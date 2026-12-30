"""DAW adaptörü sözleşmesi. Adaptör karar vermez; kilit, risk ve doğrulama Gateway'dedir."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..core.contracts import Capability, Operation, Snapshot


class DawError(Exception):
    """İşlem DAW'da yapılamadı."""


class DawDisconnected(DawError):
    """Köprü yok ya da yanıt vermiyor; yazma durmalı."""


class DawBusy(DawError):
    """Kullanıcı FL'de bir şey yapıyor (çalıyor, menü açık); hiçbir şey yazılmadı."""


class DawRefused(DawError):
    """Tek bir ayar kabul edilmedi ve eski değerinde; planın kalanı sürebilir."""


class DawAdapter(Protocol):
    name: str

    def connected(self) -> bool: ...

    def capabilities(self) -> dict[str, Capability]: ...

    def snapshot(self) -> Snapshot: ...

    def apply(self, op: Operation, notes: str | None = None) -> str | None:
        """Tek atomik işlem. Yapılamazsa DawError.

        `notes`: ezilecek notaların beklenen özeti; tutmuyorsa yazmaz. Yazılan notaların özetini,
        efekt eklendiyse FL'deki adını döndürür."""

    def checkpoint(self, target: Path, expected: Snapshot) -> Path:
        """Geri dönülebilir kopyayı `target` klasörüne yazar, dosya yolunu döndürür.

        Kopyası alınan proje `expected` ile aynı dosya ve aynı durum değilse DawError."""

    def restore(self, checkpoint: Path, expected: Snapshot | None = None) -> None:
        """Kopyadaki duruma döner. Açık projeyi değiştiremiyorsa DawError.

        `expected` verilirse canlı durum hâlâ o değilse (kullanıcı araya girdiyse) hiçbir şey yazmaz."""

    def save(self) -> None:
        """Açık projeyi kendi dosyasına kaydeder. Yalnız Gateway.save, eski dosyayı yedekledikten sonra çağırır."""

    def note_digest(self, pattern: int, channel: int) -> str | None:
        """Snapshot'ın göstermediği notaların özeti. Snapshot notaları içeriyorsa gerekmez: None."""

    def capture(self, target: Path, seconds: float, start_bar: int | None) -> float:
        """Yalnız DAW'ın sesini WAV'a kaydeder; kaydın başladığı ölçüyü döndürür.

        Kullanıcı zaten çalıyorsa çalmaya dokunmaz, o anı kaydeder."""

    def layout(self) -> dict | None:
        """Kayıtlı dosyadan notalar ve Playlist; okunamıyorsa None."""

    def arrange(self, operations: list[Operation], expected: Snapshot, dry_run: bool = False) -> Snapshot | None:
        """İşlemleri kaydedilmiş proje dosyasında yapıp projeyi yeniden açar, okunan hâlini döndürür.

        `dry_run`: yalnız denetler. Kaydetme ve yedek çağıranın işidir."""

    def render(self, target: Path, timeout: float) -> Path:
        """Tam mix WAV yazar."""
