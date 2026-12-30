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


# Yorum gerektirmeyen düzen işleri
GENERAL = re.compile(r"\b(taşı|kopyala|yeniden adlandır|adını|sustur|yükle|diz(?:ilim|iliş|ip|er)?\b|sırala|yerleştir|tempo|bpm|"
                     r"yönlendir|geri al|kaydet)", re.I)
CREATE = re.compile(r"\b(beat|melodi|akor|yaz|oluştur|üret|seç|sert|karanlık|beğenme|kötü|soluk)", re.I)
# Yerleşim ve ritim işleri; yeni bir beat ya da melodi isteği müzik işidir
ARRANGE = re.compile(r"(\bdiz(?:ilim|iliş|ip|er)?\b|aranj|playlist|intro|outro|nakarat|verse|köprü bölüm|drop|geçiş)", re.I)
RHYTHM = re.compile(r"(ritim|ritmi|groove|swing|davul|drum|hi-?hat|perk|dembow|vuruş|senkop)", re.I)
TUNE = re.compile(r"(\bbeat|melod|akor|chord|şarkı yap|parça yap)", re.I)
OWNER = {"music": "agy", "mix": "codex", "general": "claude", "arrange": "claude", "rhythm": "claude"}
SHARED = ("agy", "codex", "claude")  # eşitlikte öncelik sırası
LEAD = 3  # işin sahibi, ötekilerden bu kadar çağrı önde olsa da işi alır


def share(prompt: str, role: Role, connected: list[str], used: dict[str, int]) -> list[str]:
    """Girişi yapılmış sağlayıcılar, denenecek sırayla: işin sahibi öndedir ama son günün çağrıları dengelenir."""
    if role == Role.MIX:
        work = "mix"
    elif ARRANGE.search(prompt):
        work = "arrange"
    elif RHYTHM.search(prompt) and not TUNE.search(prompt):
        work = "rhythm"
    else:
        work = "general" if GENERAL.search(prompt) and not CREATE.search(prompt) else "music"
    rows = [p for p in SHARED if p in connected]
    return sorted(rows, key=lambda p: (used.get(p, 0) - (LEAD if p == OWNER[work] else 0), SHARED.index(p)))


def models_for(config: Config, role: Role, provider: str | None, shared: list[str] | None = None) -> list[ModelRef]:
    """Denenecek modeller, sırayla. Kullanıcı sağlayıcı seçtiyse sessizce başkasına geçilmez."""
    first: ModelRef = getattr(config.models, role.value, ModelRef())
    if role not in (Role.PRODUCER, Role.MIX):
        provider = None  # kullanıcının seçimi öneriyi üreten roldür; eleştirmen bağımsız kalır
    if shared and not provider and role in (Role.PRODUCER, Role.MIX) and first == ModelRef():
        rows = [ModelRef(provider=p) for p in shared]
        return rows + [m for m in config.models.fallbacks if m.provider not in shared]
    if provider and provider != first.provider:
        return [ModelRef(provider=provider)]
    return [first] if provider else [first, *(m for m in config.models.fallbacks if m != first)]
