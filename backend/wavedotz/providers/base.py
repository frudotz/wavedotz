"""Model sağlayıcı sözleşmesi. Sağlayıcı yalnız metin üretir; araç ve DAW erişimi yoktur."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    """Kalıcı hata: tekrar denemek işe yaramaz."""


class ProviderBusy(ProviderError):
    """429, aşırı yük ya da zaman aşımı: sınırlı tekrar denenebilir."""


class ProviderCancelled(ProviderError):
    pass


@dataclass
class Completion:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Provider(Protocol):
    id: str
    label: str
    # Veriyi bilgisayar dışına gönderen sağlayıcıda `cloud = True`: kullanıcının izni olmadan çağrılmaz.

    def status(self) -> dict: ...

    def complete(self, prompt: str, model: str, timeout: float, cancel: threading.Event) -> Completion: ...
