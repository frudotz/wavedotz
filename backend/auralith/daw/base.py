"""DAW adaptörü sözleşmesi. Adaptör karar vermez; kilit, risk ve doğrulama Gateway'dedir."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..core.contracts import Capability, Operation, Snapshot


class DawError(Exception):
    """İşlem DAW'da yapılamadı."""


class DawDisconnected(DawError):
    """Köprü yok ya da yanıt vermiyor; yazma durmalı."""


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

    def saved_state(self) -> str | None:
        """Kaydedilmiş proje dosyasının izi; kaydedilmemiş değişiklik varsa DawError.

        Snapshot notaları içeriyorsa gerekmez: None."""

    def note_digest(self, pattern: int, channel: int) -> str | None:
        """Snapshot'ın göstermediği notaların özeti. FL'de okumak bile projeyi 'kaydedilmemiş' yapar;
        yalnız kontrol noktasından sonra çağrılır."""

    def render(self, target: Path, timeout: float) -> Path:
        """Tam mix WAV yazar."""
