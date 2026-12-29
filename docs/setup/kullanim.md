# Kullanım

1. FL Studio'da projeni kaydet (Ctrl+S). Gerçek köprüde kaydedilmemiş projeye yazılmaz.
2. Panelde isteğini yaz: "Kick'i 2 dB kıs", "Pattern 2'ye 8 barlık bas yaz".
3. Planı incele. Küçük değişiklikler hemen uygulanır, orta ve üstü riskliler onay bekler.
4. **Durdur** yeni işlemi engeller. Uygulanmış işlemler durur, revizyonlardan geri dönebilirsin.

| Mod | Ne yapar |
|---|---|
| Salt okunur | Yalnız önerir |
| Yardımcı, Birlikte | Düşük riski uygular, ötesini sorar |
| Otonom | Uygular, render alır, ölçer. Yalnız render ve geri dönüş destekleniyorsa açılır |

**Ses.** Gerçek FL'de WAV'ı kendin dışa aktar ve revizyona ekle. Dosyanın klasörünü önce Ayarlar'da izinli klasörlere yaz. Ölçüm, seviye eşitlenmiş A/B ve mastering buradan çalışır. Ölçüm kulağın yerini tutmaz, son dinleme sende.

**Hafıza.** Yorumların önce aday tercih olur, sen onaylayınca kurala dönüşür. Notlar `%LOCALAPPDATA%\Auralith\ProducerVault` içindedir ve Obsidian'da açılır. Bir notu modelden gizlemek için başlığına `ai_access: false` yaz.

**Yedek.** Ayarlar > Yedek al; kayıtları, ayarları ve notları kapsar. Render ve `.flp` kopyaları (`artifacts` klasörü) büyük olduğu için girmez, ayrıca yedekle. Geri yükleme (Auralith kapalıyken): `auralith.exe --restore <yedek.zip>`. O anki veriler silinmez, ayrı klasöre taşınır.

**Güncelleme.** Ayarlar > Sürüm. Auralith günde bir kez GitHub'daki sürüm etiketlerini sorar; kapatabilirsin. Kurmadan önce kayıtların, ayarların ve notların yedeklenir; bunlar program klasörünün dışındadır ve güncelleme onlara dokunmaz. Kodda yaptığın değişiklikler yeni sürümle birleştirilir. Çakışma varsa güncelleme yapılmaz. Yeni sürüm açılmazsa eskisine dönülür. Güncelleme yalnız `git clone` ile kurulmuş kopyada çalışır.

**Gizlilik.** İsteğin, proje özeti (kanal ve pattern adları, notalar), son ölçümler ve ilgili notlar seçtiğin modelin sağlayıcısına gider. Ses dosyası gitmez.
