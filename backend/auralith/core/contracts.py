"""Bütün modüllerin paylaştığı tipli sözleşmeler.

Ajanlar yalnızca `Proposal` üretir. DAW'a yazan tek yer `daw.gateway.Gateway`'dir ve
yalnızca aşağıdaki kayıtlı işlem tiplerini tanır. Bilinmeyen alan her modelde hatadır.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Mode(StrEnum):
    READ_ONLY = "read_only"
    COPILOT = "copilot"
    COLLABORATIVE = "collaborative"
    AUTONOMOUS = "autonomous"


class Risk(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"


class Role(StrEnum):
    ROUTER = "router"
    PRODUCER = "producer"
    MIX = "mix_engineer"
    CRITIC = "critic"
    CURATOR = "curator"
    RHYTHM = "rhythm"
    DIAGNOSIS = "diagnosis"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    AWAITING_HUMAN = "awaiting_human"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = {RunStatus.DONE, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.AWAITING_HUMAN}


# --- kabiliyetler --------------------------------------------------------
class Support(StrEnum):
    UNKNOWN = "UNKNOWN"
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"


class Capability(Strict):
    support: Support = Support.UNKNOWN
    evidence: str = ""
    fallback: str = ""


CAPABILITY_NAMES = (
    "project.read", "tempo.write", "transport", "pianoroll.write", "pianoroll.read",
    "pattern.write", "playlist.write", "channel.write", "mixer.write", "mixer.routing",
    "plugin.read", "plugin.write", "plugin.load", "sample.load", "audio.capture", "render",
    "checkpoint", "restore", "manual_change_detection",
)


# --- proje durumu --------------------------------------------------------
class Note(Strict):
    pitch: int = Field(ge=0, le=127)
    start_beat: float = Field(ge=0, le=4096)
    length_beat: float = Field(gt=0, le=512)
    velocity: float = Field(default=0.78, ge=0, le=1)
    slide: bool = False  # önceki notayı bu perdeye kaydırır; kendisi vurmaz


class ChannelState(Strict):
    index: int = Field(ge=0)
    name: str
    volume: float = Field(ge=0, le=1)
    pan: float = Field(default=0, ge=-1, le=1)
    muted: bool = False
    mixer_track: int = Field(default=0, ge=0)


class MixerTrackState(Strict):
    index: int = Field(ge=0)
    name: str
    volume_db: float = Field(ge=-120, le=6)
    pan: float = Field(default=0, ge=-1, le=1)
    muted: bool = False
    routes_to: list[int] = Field(default_factory=lambda: [0])
    plugins: list[str] = Field(default_factory=list)


class PatternState(Strict):
    index: int = Field(ge=1)
    name: str
    # Kanal indeksi (metin) -> notalar. None: köprü nota okuyamadı.
    notes: dict[str, list[Note]] | None = Field(default_factory=dict)


class Snapshot(Strict):
    title: str = ""
    path: str | None = None
    dirty: bool = False
    tempo_bpm: float = Field(ge=10, le=522)
    channels: list[ChannelState] = Field(default_factory=list)
    mixer: list[MixerTrackState] = Field(default_factory=list)
    patterns: list[PatternState] = Field(default_factory=list)


# --- işlemler ------------------------------------------------------------
class SetTempo(Strict):
    type: Literal["set_tempo"] = "set_tempo"
    bpm: float = Field(ge=20, le=400)


class SetChannelVolume(Strict):
    type: Literal["set_channel_volume"] = "set_channel_volume"
    channel: int = Field(ge=0)
    volume: float = Field(ge=0, le=1, description="FL kanal düğmesi, 0-1 doğrusal; dB değil")


class SetChannelPan(Strict):
    type: Literal["set_channel_pan"] = "set_channel_pan"
    channel: int = Field(ge=0)
    pan: float = Field(ge=-1, le=1)


class SetChannelMute(Strict):
    type: Literal["set_channel_mute"] = "set_channel_mute"
    channel: int = Field(ge=0)
    muted: bool


class RenameChannel(Strict):
    type: Literal["rename_channel"] = "rename_channel"
    channel: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=64)


class RouteChannel(Strict):
    type: Literal["route_channel"] = "route_channel"
    channel: int = Field(ge=0)
    mixer_track: int = Field(ge=0, le=500)


class SetMixerVolume(Strict):
    type: Literal["set_mixer_volume"] = "set_mixer_volume"
    track: int = Field(ge=0)
    volume_db: float = Field(ge=-60, le=5.6)


class SetMixerPan(Strict):
    type: Literal["set_mixer_pan"] = "set_mixer_pan"
    track: int = Field(ge=0)
    pan: float = Field(ge=-1, le=1)


class SetMixerMute(Strict):
    type: Literal["set_mixer_mute"] = "set_mixer_mute"
    track: int = Field(ge=0)
    muted: bool


class RenameMixerTrack(Strict):
    type: Literal["rename_mixer_track"] = "rename_mixer_track"
    track: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=64)


class CreatePattern(Strict):
    type: Literal["create_pattern"] = "create_pattern"
    pattern: int = Field(ge=1, le=999)
    name: str = Field(min_length=1, max_length=64)


class WriteNotes(Strict):
    """Bir kanalın pattern'deki notalarını verilen listeyle değiştirir."""
    type: Literal["write_notes"] = "write_notes"
    pattern: int = Field(ge=1, le=999)
    channel: int = Field(ge=0)
    notes: list[Note] = Field(max_length=2000)


class LoadEffect(Strict):
    """Kurulu bir efekti mixer kanalının ilk boş yuvasına ekler."""
    type: Literal["load_effect"] = "load_effect"
    track: int = Field(ge=0)
    plugin: str = Field(min_length=1, max_length=200, description="Kurulu efekt listesindeki tam ad")
    preset: str = Field(default="", max_length=600)  # sunucu doldurur: onaylanan kaydın yolu ve özeti


class AddSampleChannel(Strict):
    """Kütüphanedeki bir sesle yeni sampler kanalı. Açık projeye eklenir."""
    type: Literal["add_sample_channel"] = "add_sample_channel"
    channel: int = Field(ge=0, description="Son kanaldan sonraki ilk boş numara")
    sample: str = Field(min_length=1, max_length=40, description="SESLER listesindeki kimlik")
    name: str = Field(min_length=1, max_length=64)
    mixer_track: int = Field(ge=0, le=500)
    cut_self: bool = Field(default=True, description="Yeni nota öncekini keser. FL açık projeye eklenen seste bunu hep açar; false yalnız dizilişle birlikte eklenince geçerlidir")
    file: str = Field(default="", max_length=300)  # sunucu doldurur: sesin adı


class LoadInstrument(Strict):
    """Kurulu bir enstrümanı yeni kanala ekler."""
    type: Literal["load_instrument"] = "load_instrument"
    channel: int = Field(ge=0, description="Son kanaldan sonraki ilk boş numara")
    plugin: str = Field(min_length=1, max_length=200, description="Kurulu enstrüman listesindeki tam ad")
    name: str = Field(min_length=1, max_length=64)
    mixer_track: int = Field(ge=0, le=500)
    preset: str = Field(default="", max_length=600)  # sunucu doldurur


class SetPluginParam(Strict):
    """Takılı bir efektin (track) ya da enstrümanın (channel) tek ayarını değiştirir. İkisinden yalnız biri verilir."""
    type: Literal["set_plugin_param"] = "set_plugin_param"
    track: int | None = Field(default=None, ge=0)
    channel: int | None = Field(default=None, ge=0)
    plugin: str = Field(min_length=1, max_length=200, description="Plugin adı")
    param: str = Field(min_length=1, max_length=120, description="PLUGIN AYARLARI'ndaki tam ad")
    value: str = Field(min_length=1, max_length=40, description="Pluginin gösterdiği biçimde: -3 dB, 200 Hz, 30%, Low shelf")

    @model_validator(mode="after")
    def _one_target(self):
        if (self.track is None) == (self.channel is None):
            raise ValueError("track ya da channel alanlarından yalnız biri verilmeli")
        return self


class Clip(Strict):
    pattern: int = Field(ge=1, le=999)
    track: int = Field(ge=1, le=500)
    start_bar: int = Field(ge=1, le=2000, description="1'den başlar")
    bars: int = Field(ge=1, le=512, description="Pattern'den uzunsa pattern yinelenir")


class ArrangePatterns(Strict):
    """Playlist'e pattern klipleri koyar; ses ve otomasyon klipleri hep kalır."""
    type: Literal["arrange_patterns"] = "arrange_patterns"
    clips: list[Clip] = Field(min_length=1, max_length=1000)
    keep: bool = Field(default=False, description="true: mevcut klipler kalır, yalnız bunlar eklenir. "
                                                  "false: bütün pattern klipleri bu listeyle değişir")


Operation = Annotated[
    SetTempo | SetChannelVolume | SetChannelPan | SetChannelMute | RenameChannel | RouteChannel
    | SetMixerVolume | SetMixerPan | SetMixerMute | RenameMixerTrack | CreatePattern | WriteNotes
    | LoadEffect | LoadInstrument | SetPluginParam | AddSampleChannel | ArrangePatterns,
    Field(discriminator="type"),
]

# İşlem -> gereken kabiliyet. Desteklenmeyen işlem modele hiç sunulmaz.
REQUIRED_CAPABILITY = {
    "set_tempo": "tempo.write",
    "set_channel_volume": "channel.write", "set_channel_pan": "channel.write",
    "set_channel_mute": "channel.write", "rename_channel": "channel.write",
    "route_channel": "mixer.routing",
    "set_mixer_volume": "mixer.write", "set_mixer_pan": "mixer.write",
    "set_mixer_mute": "mixer.write", "rename_mixer_track": "mixer.write",
    "create_pattern": "pattern.write", "write_notes": "pianoroll.write",
    "load_effect": "plugin.load", "load_instrument": "plugin.load", "set_plugin_param": "plugin.write",
    "add_sample_channel": "sample.load", "arrange_patterns": "playlist.write",
}
# FL API'si yapamaz: böyle bir işlem içeren plan bütünüyle proje dosyasına yazılır ve yeniden yüklenir.
FILE_ONLY = {"arrange_patterns"}
IN_FILE = FILE_ONLY | {"add_sample_channel", "create_pattern", "write_notes", "set_mixer_volume", "set_mixer_pan",
                       "set_mixer_mute", "rename_mixer_track"}


# --- ajan sözleşmesi -----------------------------------------------------
class Scope(Strict):
    """Hepsi None: sınır yok. Biri bile verilirse yalnız sayılan kanal/pattern'ler değişebilir."""
    channels: list[int] | None = None
    mixer_tracks: list[int] | None = None
    patterns: list[int] | None = None
    allow_arrangement: bool = True


class Budget(Strict):
    max_calls: int = Field(default=12, ge=1, le=100)
    max_revisions: int = Field(default=2, ge=0, le=10)
    max_seconds: int = Field(default=900, ge=5, le=7200)


class SamplePick(Strict):
    """Kullanıcının kütüphanesinden önerilen ses."""
    id: str = Field(max_length=40)
    use: str = Field(min_length=1, max_length=60)
    name: str = Field(default="", max_length=300)  # sunucu doldurur


class ListenRequest(Strict):
    """Model, öneriden önce şarkının bir bölümünü duymak istiyor."""
    start_bar: int = Field(default=1, ge=1, le=2000)
    seconds: float = Field(default=15, ge=5, le=30)
    pattern: int | None = Field(default=None, ge=1, le=999)  # verilirse şarkı yerine yalnız bu pattern çalınır


class Proposal(Strict):
    """Ajanın tek çıktısı."""
    # Kullanıcının mesajı bir önceki değişiklik hakkında ne diyor; "liked" kaydettirir, "undo" geri aldırır
    verdict: Literal["liked", "disliked", "undo"] | None = None
    listen: ListenRequest | None = None
    # Model, seçmeden önce kütüphaneden bu kimlikli sesleri duymak istiyor
    audition: list[Annotated[str, Field(max_length=40)]] = Field(default_factory=list, max_length=12)
    summary: str = Field(min_length=1, max_length=4000)
    operations: list[Operation] = Field(default_factory=list, max_length=200)
    samples: list[SamplePick] = Field(default_factory=list, max_length=32)
    evidence: list[str] = Field(default_factory=list, max_length=50)
    uncertainties: list[str] = Field(default_factory=list, max_length=50)
    verification_plan: list[str] = Field(default_factory=list, max_length=50)


class Plan(Strict):
    id: str
    run_id: str
    base_revision: int
    risk: Risk
    proposal: Proposal
    diff: list[dict[str, Any]] = Field(default_factory=list)
    # Snapshot'ın göstermediği notalar ezilecekse: plan hazırlanırken okunan notaların özetleri (JSON)
    saved_state: str | None = None
    needs_approval: bool = True


class RunRequest(Strict):
    prompt: str = Field(min_length=1, max_length=20_000)
    project_id: str | None = None
    mode: Mode = Mode.COLLABORATIVE
    scope: Scope = Field(default_factory=Scope)
    budget: Budget | None = None
    provider: str | None = Field(default=None, max_length=40)


class Event(Strict):
    seq: int
    run_id: str
    type: str
    task_id: str | None = None
    revision: int | None = None
    at: str
    data: dict[str, Any] = Field(default_factory=dict)


# --- geri bildirim ve hafıza ---------------------------------------------
Rating = Annotated[int, Field(ge=1, le=5)]


class Ratings(Strict):
    """Atlanan alan None kalır ve ortalamaya girmez."""
    melody: Rating | None = None
    groove: Rating | None = None
    sound: Rating | None = None
    arrangement: Rating | None = None
    mix: Rating | None = None
    master: Rating | None = None
    originality: Rating | None = None

    def average(self) -> float | None:
        v = [x for x in self.model_dump().values() if x is not None]
        return sum(v) / len(v) if v else None


class FeedbackIn(Strict):
    revision_id: str
    decision: Literal["approve", "revise", "reject", "skip"]
    ratings: Ratings = Field(default_factory=Ratings)
    comment: str = Field(default="", max_length=10_000)
    target: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def _skip_has_no_rating(self):
        if self.decision == "skip" and self.ratings.average() is not None:
            raise ValueError("Atlanan değerlendirme puan içeremez")
        return self


class PreferenceStatus(StrEnum):
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    CONFIRMED = "confirmed"
    CONTRADICTED = "contradicted"
    DEPRECATED = "deprecated"


class PreferenceScope(Strict):
    genres: list[str] = Field(default_factory=list)
    stage: str = ""


class Preference(Strict):
    id: str
    version: int = 1
    status: PreferenceStatus = PreferenceStatus.CANDIDATE
    scope: PreferenceScope = Field(default_factory=PreferenceScope)
    confidence: Literal["low", "medium", "high"] = "low"
    claim: str = Field(min_length=1, max_length=2000)
    evidence_ids: list[str] = Field(default_factory=list)
    contradicting_ids: list[str] = Field(default_factory=list)
    explicit_confirmation: bool = False
    supersedes: str | None = None
    updated_at: str = Field(default_factory=now)


class MemoryHit(Strict):
    note_id: str
    version: int
    kind: str
    status: str
    snippet: str
    score: float
    path: str
