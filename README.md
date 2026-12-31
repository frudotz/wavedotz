# Wavedotz

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
  <img src="assets/logo.svg" width="360" alt="Wavedotz logosu: üstünde noktalı ses dalgası olan mor kristal">
</picture>

FL Studio için yerel çalışan yapay zeka prodüksiyon asistanı. İsteğini yazarsın, model bir değişiklik planı önerir, Wavedotz planı denetler, projeyi yedekleyip uygular ve sonucu FL Studio'dan geri okuyarak doğrular.

- Ayarlar → Ses kütüphanesi → Projeler konumu ile eski FLP’lerini özetle. `feedback: …` yorumların ve çalışma günlüklerin Obsidian’a yazılır.
- Model FL Studio'ya doğrudan yazamaz. Yalnız tanımlı işlemlerden oluşan bir plan önerir.
- Her değişiklikten önce projenin kopyası alınır. `.flp` dosyan yalnız sonucu beğenince ya da bir diziliş isteyince, eskisi yedeklenip değiştirilir. Geri alınabilen değişiklikler için onay sorulmaz; beğenmezsen "geri al" yazarsın.
- Ses ölçümü ve mastering bilgisayarında yapılır. Hangi yapay zekânın verini işleyebileceği ve kısa kayıtların dinletilip dinletilmeyeceği kurulumda sorulur. Tek bir yapay zekâyla da çalışır.
- Bir şey ters giderse nedenini araştırır, çözümünü söyler; izin verdiysen analizi buraya kayıt olarak yazar.
- Geri bildirimlerin Obsidian'da açılabilen notlara yazılır. Sohbetteki beğeni ve itirazların da işlenir, sonraki önerilerde zevkin olarak kullanılır.

## Durum

Çekirdek, panel, ses ölçümü ve hafıza bellek içi deneme DAW'ı ile test edildi. Temel yazma, geri okuma, geri alma ve efekt ekleme FL Studio 26.2.3 ile tek bilgisayarda, boş bir projede denendi; sohbetten beat yazma, dinleyip düzeltme ve geri alma gerçek bir projede çalıştı. **Başka bilgisayarda henüz sınanmadı.** Ayrıntı: [Faz 0 raporu](docs/FAZ-RAPORU.md).

## Kurulum

Windows 11, [git](https://git-scm.com) ve en az bir model aracı (Antigravity, Codex veya Claude Code) gerekir. Önerilen yol otomatik kurulumdur; eksikse `uv` ve `loopMIDI`'yi `winget` ile kurar, FL Studio köprüsünü ve MIDI ayarını hazırlar (FL Studio kapalı olmalı).

```powershell
git clone https://github.com/frudotz/wavedotz
cd wavedotz
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Auto
```

Kurulumu bir yapay zekâ ajanına yaptırıyorsan şu kılavuzu ver: [Yapay zekâ ile kurulum](docs/setup/yapay-zeka-kurulumu.md).

Yalnız deneme moduyla (FL Studio'ya dokunmadan, kurulu [uv](https://docs.astral.sh/uv/) ile) kurmak için `-Auto` olmadan `scripts\install.ps1` çalıştır. Elle köprü kurulumu: [FL Studio kurulumu](docs/setup/fl-studio.md).

Başlat menüsünden **Wavedotz** ile aç (FL Studio açılınca sohbet balonu kendiliğinden de gelir). Kullanım: [kılavuz](docs/setup/kullanim.md). Kaldırma: `scripts\uninstall.ps1` (kayıtların, notların ve FL projelerin silinmez).

Yeni sürümler panelden kurulur (**Ayarlar > Sürüm**). Notların, kayıtların ve kodda yaptığın değişiklikler korunur.

## Geliştirme

```powershell
uv sync --extra fl
uv run pytest
uv run wavedotz --home .\data --keep-alive
```

[API](docs/API.md) · [Mimari kararlar](docs/ADR) · [Sorun giderme](docs/runbooks/sorun-giderme.md) · [Ajan kuralları](AGENTS.md)

## Lisans

[GNU AGPL-3.0](LICENSE). Aşağıdaki kaynaklar kendi lisansları altındadır.

## Kullanılan kaynaklar

| Kaynak | Ne için | Lisans |
|---|---|---|
| [fLMCP / flmcp-studio](https://github.com/geezoria/FLStudioMCP) (geezoria) | FL Studio köprüsü | MIT |
| [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) (Tobias Erichsen) | Sanal MIDI portu, ayrı kurulur | Kendi koşulları |
| [FastAPI](https://github.com/fastapi/fastapi), [Pydantic](https://github.com/pydantic/pydantic) | Yerel API, veri doğrulama | MIT |
| [Starlette](https://github.com/Kludex/starlette), [Uvicorn](https://github.com/Kludex/uvicorn) | Web altyapısı | BSD-3-Clause |
| [NumPy](https://github.com/numpy/numpy), [SciPy](https://github.com/scipy/scipy) | Ses ölçümü, mastering | BSD-3-Clause |
| [Mido](https://github.com/mido/mido), [PyYAML](https://pyyaml.org) | MIDI dosyaları, ayarlar | MIT |
| [SQLite](https://sqlite.org) | Kayıtlar ve arama | Kamu malı |
| [pytest](https://github.com/pytest-dev/pytest), [HTTPX](https://github.com/encode/httpx), [Playwright MCP](https://github.com/microsoft/playwright-mcp), [uv](https://github.com/astral-sh/uv) | Test ve geliştirme | Kendi lisansları |

FL Studio, Image-Line'ın ürünüdür. Wavedotz'un Image-Line ile bağlantısı yoktur. [T3 Code](https://t3.codes) ile geliştirildi.

## Teşekkür

Bu projenin temeli [@Yagofor](https://github.com/yagofor)'un FL AI Chat ön sürüm çalışmasına dayanır. Desteği için teşekkürlerimizi sunarız.
