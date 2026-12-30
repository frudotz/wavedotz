"""Kurallı yönlendirme: her istek için ek model çağrısı harcamaz, gerekçesi kayda geçer."""
from __future__ import annotations

import re

from ..core.config import Config, ModelRef
from ..core.contracts import Role

MIX = re.compile(r"\b(mix|miks|master|loudness|lufs|seviye|ses(?:ini|i)? (?:aç|kıs|düşür|yükselt)|eq|kompres|"
                 r"reverb|pan(?:la)?|stereo|clip|headroom|gain|insert|denge)", re.I)
MUSIC = re.compile(r"(beat|melodi|melody|akor|chord|bas(?:s|lı)?\b|davul|drum|nota|pattern|groove|arp|riff|"
                   r"hi-?hat|kick yaz|bölüm|aranje|bar(?:lık)?\b)", re.I)


def route(prompt: str) -> tuple[Role, str]:
    mix, music = len(MIX.findall(prompt)), len(MUSIC.findall(prompt))
    if mix > music:
        return Role.MIX, "İstek seviye, yönlendirme ya da ölçümle ilgili"
    return Role.PRODUCER, "İstek nota ya da düzenle ilgili" if music else "Belirgin mix isteği yok"


def models_for(config: Config, role: Role, provider: str | None) -> list[ModelRef]:
    """Denenecek modeller, sırayla. Kullanıcı sağlayıcı seçtiyse sessizce başkasına geçilmez."""
    first: ModelRef = getattr(config.models, role.value)
    if role not in (Role.PRODUCER, Role.MIX):
        provider = None  # kullanıcının seçimi öneriyi üreten roldür; eleştirmen bağımsız kalır
    if provider and provider != first.provider:
        return [ModelRef(provider=provider)]
    return [first] if provider else [first, *(m for m in config.models.fallbacks if m != first)]
