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

**Pencere.** Auralith açılınca ekranın sağ üstünde kristal ikon ve altında sohbet paneli çıkar. İkona tıklamak paneli açar veya kapatır, sürüklemek yerini değiştirir. FL Studio'ya tıkladığında panel üstte kalır; başka bir programa geçtiğinde ikon gizlenir ve panel arkaya iner. Sağ tık menüsünden ikonu kapatabilirsin, Auralith'i yeniden açınca geri gelir. Panel, Edge ya da Chrome'u ayrı ve boş bir profille kullanır; kişisel tarayıcı oturumuna dokunmaz. Tarayıcı sekmesinde açmak için: `auralith.exe --browser`.

**Ses.** Gerçek FL'de WAV'ı kendin dışa aktar ve revizyona ekle. Dosyanın klasörünü önce Ayarlar'da izinli klasörlere yaz. Ölçüm, seviye eşitlenmiş A/B ve mastering buradan çalışır. Ölçüm kulağın yerini tutmaz, son dinleme sende.

**Ses kütüphanesi.** Ayarlar > Ses kütüphanesi'nden drum kit ve sample pack'lerinin ana klasörünü seç. Seçmezsen kurulu FL Studio'nun `Data` klasörü kullanılır. Sesler dosya ve klasör adından türlerine ayrılır, dosyaların değişmez. Beat isteyip projende uygun kanal yoksa Auralith bu klasörden bir kit önerir. **Kit klasörünü aç** seçilen sesleri kopyalar; hepsini Channel Rack'e sürükle, sonra beat'i yazdır. FL Studio komutla kanala ses yüklemeye izin vermiyor.

**Pluginler.** Kurulu pluginler FL'nin Plugin Manager kayıtlarından okunur ve işlevlerine ayrılır (EQ, kompresör, reverb…). Harici efektin varsa stock yerine o önerilir. Yanlış ya da "Bilinmiyor" görünen işlevi Ayarlar'dan düzelt. Yeni plugin kurunca önce FL'de Plugin Manager ile tara. Efekt eklemek her zaman onay ister ve bir planda en çok 3 efekt eklenir, çünkü komutla kaldırılamaz. Eklenen efektin ayarlarını sen yaparsın.

**Hafıza.** Yorumların önce aday tercih olur, sen onaylayınca kurala dönüşür. Notlar `%LOCALAPPDATA%\Auralith\ProducerVault` içindedir ve Obsidian'da açılır. Bir notu modelden gizlemek için başlığına `ai_access: false` yaz.

**Yedek.** Ayarlar > Yedek al; kayıtları, ayarları ve notları kapsar. Render ve `.flp` kopyaları (`artifacts` klasörü) büyük olduğu için girmez, ayrıca yedekle. Geri yükleme (Auralith kapalıyken): `auralith.exe --restore <yedek.zip>`. O anki veriler silinmez, ayrı klasöre taşınır.

**Güncelleme.** Ayarlar > Sürüm. Auralith günde bir kez GitHub'daki sürüm etiketlerini sorar; kapatabilirsin. Kurmadan önce kayıtların, ayarların ve notların yedeklenir; bunlar program klasörünün dışındadır ve güncelleme onlara dokunmaz. Kodda yaptığın değişiklikler yeni sürümle birleştirilir; önceki hâlleri `git for-each-ref refs/auralith/yedek` ile bulunur. Çakışma varsa güncelleme yapılmaz. Yeni sürüm açılmazsa eskisine dönülür. Güncelleme yalnız `git clone` ile kurulmuş kopyada çalışır.

**Gizlilik.** İsteğin, proje özeti (kanal ve pattern adları, notalar), kurulu plugin adları, kütüphanenden seçilmiş ses dosyası adları, son ölçümler ve ilgili notlar seçtiğin modelin sağlayıcısına gider. Ses dosyası gitmez.
