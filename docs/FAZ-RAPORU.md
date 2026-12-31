# Faz raporu

Tarih: 2026-12-30. Karar: **CONDITIONAL GO**. Çekirdek deneme DAW'ı ile çalışıyor; gerçek FL Studio testi boş bir projede geçti. Gerçek bir şarkının kopyasında denemeler sürüyor.

## Ortam

Windows 11, FL Studio 2026 26.2.3.5893, Python 3.13, köprü `flmcp-studio` 2.0.0. loopMIDI (`fLMCP` portu) ve köprü betikleri kurulu; FL içinde bağlı.

## Kabiliyetler (gerçek FL)

Canlı kanıt: `tests/e2e/test_real_fl.py`, boş `wavedotz-test` projesi, 2026-12-30.

| Kabiliyet | Beklenen | Canlı kanıt |
|---|---|---|
| Kanal, mixer, pattern, tempo okuma | PARTIAL (nota ve playlist hariç) | Geçti |
| Tempo, kanal sesi, mixer sesi ve pan, yönlendirme yazma | SUPPORTED | Geçti |
| Nota yazma ve geri okuma | PARTIAL (FL penceresi açık olmalı) | Geçti. 11 kanallı şarkı kopyasında 4 kanala yazma, okuma ve temizleme elle çalıştırılan betikle geçti; aynı durumun `real_fl` testi henüz çalıştırılmadı |
| Mixer'a efekt ekleme, ayarını değiştirme | Destekleniyor | Geçti (stock efektler). Harici VST denenmedi |
| Enstrüman ekleme | PARTIAL (tarayıcı üzerinden) | Geçti (3x Osc). Harici VST denenmedi |
| Son değişikliği canlı geri alma | PARTIAL (Wavedotz açık kaldığı sürece) | Enstrüman, ses, pattern, nota, efekt ve iki EQ ayarı tek planda eklendi, eksiksiz geri alındı |
| Kontrol noktası, alanların geri yazılması | PARTIAL (eski .flp yeniden yüklenir) | Geçti |
| Beğenilince projeyi kaydetme | PARTIAL (eski dosya yedeklenir) | Gerçek bir şarkının kopyasında bir kez geçti; yedek eski dosyayla aynı çıktı |
| Susturma, adlandırma, pattern oluşturma | SUPPORTED / PARTIAL | Yalnız taklit köprü |
| Ses yakalama ve dinletme | SUPPORTED (Windows) | Gerçek FL ve Antigravity ile sohbetten geçti |
| Ses seçerken adayları dinletme | SUPPORTED (izinle) | Gerçek FL ve Antigravity ile tek mesajdan geçti: 9 aday dinlendi; 3 ses, pattern, notalar ve seviyeler eklendi, 111 sn. `.wv` dinletilemez |
| Eski ve yeni hâli karşılaştırıp düzeltme | SUPPORTED (izinle) | Gerçek FL'de ilk turda geçti; düzeltme turu ve kullanıcıya sorma yalnız otomatik testle sınandı |
| İşleri üç modele dağıtma | SUPPORTED | Gerçek çalışmada Codex ve Claude planladı, Antigravity dinledi |
| Açık projeye ses kanalı ekleme | PARTIAL ("Cut itself" hep açık gelir) | Sohbetten geçti. Kesme, kayıt ölçümüyle doğrulandı; kapalı istenince de açık geldi |
| Playlist dizme | PARTIAL (proje yeniden yüklenir) | Bir şarkının kopyasında sohbetten geçti: 28 klip 15'e indi, diğer satırlar aynı kaldı, "geri al" önceki dizilişi getirdi |
| Render | UNSUPPORTED (WAV elle eklenir) | Yok |

## Fazlar

| Faz | Durum | Kanıt ya da eksik |
|---|---|---|
| 0 Keşif | GO | Gerçek FL'de okuma, yazma, geri dönüş geçti |
| 1 Temel | GO | API, SQLite, olay akışı, panel; üç model CLI'ı ile canlı deneme (8-11 sn, tek deneme) |
| 2 Güvenli gateway | GO (deneme DAW'ı) | Bayat plan, hata enjeksiyonu, elle değişiklik, geri dönüş testleri |
| 3 Çoklu model | GO | Yönlendirme, yedek model, 429, bütçe, eleştirmen |
| 4 Ses | GO | Sentetik sinyaller ve FFmpeg karşılaştırması. Ses yalnız izinle buluta gider |
| 5 Üretim | HOLD | Nota, mix, kit önerisi ve efekt ekleme var; gerçek şarkıyla denenmedi |
| 6 Geri bildirim ve hafıza | GO | Değişmez kayıt, not çakışması, FTS5 arama |
| 7 Öğrenme | CONDITIONAL | Sohbet yorumları kendiliğinden aday tercih olur ve isteme girer; kalıcı kural için onay gerekir. Gerçek kullanım verisi ve holdout sonucu yok |
| 8 Mastering | CONDITIONAL | Ölçülen hedefler sınanıyor. Bağımsız dinleme yapılmadı |
| 9 Yayın | CONDITIONAL | Kurulum, açılış ve kaldırma aynı makinede temiz klasörde çalıştı. Başka bilgisayarda denenmedi |

Testler: 291 geçti; gerçek FL testleri ayrı çalıştırılır. Altı bağımsız incelemenin veri kaybı ve doğrulama bulguları düzeltildi, regresyon testleri eklendi. Maliyet ölçülmedi, CLI'lar ücret bildirmiyor.

## Açık riskler

- 26.2'den eski FL sürümlerinde kötü niyetli proje dosyası kod çalıştırabilir.
- Bu bilgisayarda harici plugin yok; işlev sınıflandırması yalnız ürün adlarıyla sınandı.
- FL nota yazarken menüyü fare ve klavye mesajıyla açar; o sırada kullanıcı FL'ye dokunursa işlem başarısız olabilir.
- Köprü paketinin kullanılmayan modülleri satır satır incelenmedi.

## Sonraki kapı

Gerçek bir şarkının kopyasında gözetimli deneme.
