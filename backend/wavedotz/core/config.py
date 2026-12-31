"""Ayarlar. Model adları burada varsayılan değildir: boş ad, CLI'ın kendi varsayılanıdır."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import Field

from .contracts import Budget, Mode, Strict
from .paths import data_dir as data_dir


class ModelRef(Strict):
    provider: str = "agy"
    model: str = ""


class Models(Strict):
    # Rolün modeli elle seçilmemişse işler giriş yapılmış sağlayıcılara dağıtılır; ses dinleme önce listener'dadır
    auto_share: bool = True
    router: ModelRef = Field(default_factory=ModelRef)
    producer: ModelRef = Field(default_factory=ModelRef)
    mix_engineer: ModelRef = Field(default_factory=ModelRef)
    critic: ModelRef = Field(default_factory=ModelRef)
    curator: ModelRef = Field(default_factory=ModelRef)
    listener: ModelRef = Field(default_factory=ModelRef)  # ses kaydını dinler; yalnız cloud_audio açıkken
    # Birincil sağlayıcı erişilemezse sırayla denenir. Boş: dur ve açıkla.
    fallbacks: list[ModelRef] = Field(default_factory=list)


class Execution(Strict):
    default_mode: Mode = Mode.COLLABORATIVE
    budget: Budget = Field(default_factory=Budget)
    # Orta ve üstü riskli planlara ikinci bir model bakar; en az bir ek çağrı harcar.
    critic_review: bool = False
    model_timeout_seconds: int = Field(default=240, ge=5, le=1800)


class Privacy(Strict):
    # Sağlayıcı -> verinin (istek, proje özeti, notlar) ona gönderilmesine izin. Yazılı olmayan sağlayıcı kullanılmaz.
    consents: dict[str, bool] = Field(default_factory=dict, max_length=20)
    cloud_audio: bool = False
    error_reports: bool = False  # temizlenmiş hata analizi GitHub'a kendiliğinden gönderilsin
    allowed_asset_roots: list[Path] = Field(default_factory=list)


class Memory(Strict):
    vault_write: bool = True
    candidate_autopromotion: bool = False


class Daw(Strict):
    adapter: str = Field(default="fake", pattern="^(fake|flmcp)$")
    # Açık FL projesinin dosyası. Boşsa pencere adından Projects klasöründe aranır.
    project_file: Path | None = None


class Updates(Strict):
    check: bool = True  # günde en çok bir kez GitHub'daki sürüm etiketlerini sorar
    auto_install: bool = False


class Library(Strict):
    # Boşsa kurulu FL Studio'nun Data klasörü.
    sample_root: Path | None = None
    projects_root: Path | None = None
    plugin_roles: dict[str, str] = Field(default_factory=dict, max_length=5000)  # plugin adı -> işlev düzeltmesi


THEMES = ("mor", "mavi", "kirmizi", "yesil", "sari", "kontrast")


class Ui(Strict):
    producer_name: str = Field(default="", max_length=60)  # boşsa panel ilk açılışta sorar
    theme: str = Field(default="mor", pattern=f"^({'|'.join(THEMES)})$")
    open_with_fl: bool = True  # FL açılınca sohbet balonu gelir


class Config(Strict):
    ui: Ui = Field(default_factory=Ui)
    models: Models = Field(default_factory=Models)
    execution: Execution = Field(default_factory=Execution)
    privacy: Privacy = Field(default_factory=Privacy)
    memory: Memory = Field(default_factory=Memory)
    daw: Daw = Field(default_factory=Daw)
    updates: Updates = Field(default_factory=Updates)
    library: Library = Field(default_factory=Library)
    vault_path: Path | None = None


def load(home: Path) -> Config:
    f = home / "config.yaml"
    if not f.is_file():
        return Config()
    return Config.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save(home: Path, config: Config) -> None:
    f = home / "config.yaml"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(config.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
                   encoding="utf-8")
    os.replace(tmp, f)


def vault_dir(home: Path, config: Config) -> Path:
    return config.vault_path or home / "ProducerVault"
