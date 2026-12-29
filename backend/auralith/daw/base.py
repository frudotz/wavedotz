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

    def apply(self, op: Operation) -> None:
        """Tek atomik işlem. Yapılamazsa DawError."""

    def checkpoint(self, target: Path) -> Path:
        """Geri dönülebilir kopyayı `target` klasörüne yazar, dosya yolunu döndürür."""

    def restore(self, checkpoint: Path, expected: Snapshot | None = None) -> None:
        """Kopyadaki duruma döner. Açık projeyi değiştiremiyorsa DawError.

        `expected` verilirse canlı durum hâlâ o değilse (kullanıcı araya girdiyse) hiçbir şey yazmaz."""

    def note_digest(self, pattern: int, channel: int) -> tuple[str, int] | None:
        """Snapshot'ın göstermediği notaların özeti ve sayısı; snapshot notaları içeriyorsa None."""

    def render(self, target: Path, timeout: float) -> Path:
        """Tam mix WAV yazar."""
