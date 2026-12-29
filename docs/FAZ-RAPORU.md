# Faz raporu

Tarih: 2026-12-30. Karar: **CONDITIONAL GO**. Çekirdek deneme DAW'ı ile çalışıyor; gerçek FL Studio kapısı açık.

## Ortam

Windows 11, FL Studio 2026 26.1.5.5618, Python 3.13, köprü `flmcp-studio` 2.0.0. loopMIDI (`fLMCP` portu) ve köprü betikleri kurulu; FL içindeki MIDI girişi henüz seçilmedi.

## Kabiliyetler (gerçek FL)

"Beklenen" değerler köprü kaynağı ve taklit köprü testlerinden gelir, **canlı kanıt değildir**.

| Kabiliyet | Beklenen | Canlı kanıt |
|---|---|---|
| Kanal, mixer, pattern, tempo okuma | PARTIAL (nota ve playlist hariç) | Yok |
| Tempo, kanal, mixer, yönlendirme yazma | SUPPORTED | Yok |
| Nota yazma ve geri okuma | PARTIAL (FL penceresi açık olmalı) | Yok |
| Kontrol noktası | PARTIAL (kaydedilmiş .flp kopyası) | Yok |
| Geri dönüş | PARTIAL (alanlar geri yazılır, eski .flp elle açılır) | Yok |
| Render, ses yakalama | UNSUPPORTED (WAV elle eklenir) | Yok |
| Playlist, plugin parametresi, sample yükleme | UNSUPPORTED | Yok |

## Fazlar

| Faz | Durum | Kanıt ya da eksik |
|---|---|---|
| 0 Keşif | HOLD | Gerçek FL'de okuma, yazma, geri dönüş denenmedi |
| 1 Temel | GO | API, SQLite, olay akışı, panel; üç model CLI'ı ile canlı deneme (8-11 sn, tek deneme) |
| 2 Güvenli gateway | GO (deneme DAW'ı) | Bayat plan, hata enjeksiyonu, elle değişiklik, geri dönüş testleri |
| 3 Çoklu model | GO | Yönlendirme, yedek model, 429, bütçe, eleştirmen |
| 4 Ses | GO | Sentetik sinyaller ve FFmpeg karşılaştırması. Ses buluta gitmez |
| 5 Üretim | HOLD | Nota ve mix akışı var; gerçek FLP ile denenmedi |
| 6 Geri bildirim ve hafıza | GO | Değişmez kayıt, not çakışması, FTS5 arama |
| 7 Öğrenme | CONDITIONAL | Aday kendiliğinden kural olmuyor. Gerçek kullanım verisi ve holdout sonucu yok |
| 8 Mastering | CONDITIONAL | Ölçülen hedefler sınanıyor. Bağımsız dinleme yapılmadı |
| 9 Yayın | CONDITIONAL | Kurulum, açılış ve kaldırma aynı makinede temiz klasörde çalıştı. Başka bilgisayarda denenmedi |

Testler: 138 geçti, 1 atlandı (gerçek FL). Bağımsız incelemenin 20 bulgusu düzeltildi, regresyon testleri eklendi. Maliyet ölçülmedi, CLI'lar ücret bildirmiyor.

## Açık riskler

- 26.2'den eski FL sürümlerinde kötü niyetli proje dosyası kod çalıştırabilir.
- Açık proje adı FL pencere başlığından okunuyor; biçimi canlı doğrulanmadı.
- FL nota yazarken menüyü fare ve klavye mesajıyla açar; o sırada kullanıcı FL'ye dokunursa işlem başarısız olabilir.
- Köprü paketinin kullanılmayan modülleri satır satır incelenmedi.

## Sonraki kapı

`docs/setup/fl-studio.md` adımları, ardından `tests/e2e/test_real_fl.py`.
