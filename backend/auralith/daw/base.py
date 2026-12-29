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

    def restore(self, checkpoint: Path) -> None:
        """Kopyadaki duruma döner. Açık projeyi değiştiremiyorsa DawError."""

    def render(self, target: Path, timeout: float) -> Path:
        """Tam mix WAV yazar."""
