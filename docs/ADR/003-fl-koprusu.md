# ADR-003: FL Studio köprüsü

Durum: kabul, 2026-12-30. FL Studio 26.2.3 ile `tests/e2e/test_real_fl.py` geçti (2026-12-30).

**Karar.** `flmcp-studio==2.0.0` paketinin yalnız dosya köprüsü istemcisi kullanılır. MCP sunucusu, kurucusu ve diğer araçları kullanılmaz.

**İnceleme.** Wheel özeti ve paket kayıtları doğrulandı, kaynak v2.0.0 etiketiyle aynı. Bağımsız bir yapay zeka delegesi kullanılan modülleri statik inceledi: ağ erişimi, `eval/exec` veya telemetri görmedi. Paketin tamamı satır satır okunmadı.

**İnceleme sonrası değişenler.**
- Nota geri alma artık pan, renk, slide, porta, release, filtre ve pitch değerlerini de korur.
- Birden çok FL penceresi açıksa veya proje değiştiyse yazma durur.
- Aynı adda birden çok proje dosyası varsa seçim kullanıcıya bırakılır.
- Betikler kendi kurucumuzla, yedek alınarak kopyalanır.

**Sınırlar.** FL API'si açık projede playlist'e klip koymayı, FL açıkken render almayı ve proje açmayı desteklemez. Kontrol noktası, kaydedilmiş `.flp` dosyasının kopyasıdır. Eski bir revizyona dönmek için yeni bir kopya hazırlanır ve FL'de elle açılır. Bu yüzden otonom mod gerçek FL'de kapalıdır.

**Kod incelemesi sonrası (2026-12-30).** Her yazmadan önce taze kopya alınır ve canlı projeyle karşılaştırılır. Nota değiştiren plan, hazırlanırken okunan notaların özetine bağlıdır; notalar onay beklerken değişirse plan uygulanmaz. Geri alma, araya giren kullanıcı değişikliğini görürse durur. Gerçek köprüyü aynı anda tek Auralith kullanır.

**Canlı bulgular (26.2.3).**
- FL, betiği boşta çalıştırmayabilir. Bağlantı, kalp atışı eskiyse MIDI ile uyandırılarak denetlenir.
- Notaları yalnız okumak bile projeyi "kaydedilmemiş" yapar. Bu yüzden plan aşamasında nota okunmaz; planın dayandığı kaydedilmiş dosyanın izi (tarih ve boyut) saklanır, notalar kontrol noktasından sonra okunur.
- FL son projeler listesini kapanırken yazar. Yeni kaydedilen projenin yolu Ayarlar'dan verilmelidir.
- Açık projede kanala sample ya da enstrüman yükleyen bir API yoktur.
- FL, vuruş şiddetini kaydederken 1/128 adıma yuvarlar. Yazılan ve okunan notalar bu payla, kalan alanlar birebir karşılaştırılır; fark varsa nota geri alınmaz ve kullanıcıya bırakılır.
- Piyano rulosu açıkken seçilen kanala geçmez; nota betiği eski kanalı okur ve oraya yazardı. Her nota işleminden önce pencere kapatılır, kapandığı doğrulanır ve hedef kanalla yeniden açılır. Kapanmazsa yazılmaz.
- Yazmak için proje kaydedilmiş olmak zorunda değildir (kullanıcı kararı). Kontrol noktası son kaydın kopyası ve canlı alanlardır; hiç kaydedilmemiş bir revizyona sonradan dönülemez. Nota değiştiren planda hedef notalar plan hazırlanırken okunur; onaya kadar değişirse plan uygulanmaz. Bu iki kural yukarıdaki kaydedilmiş dosya izi kuralının yerine geçer.
- FL, açık projenin tam yolunu bildirmez. Aynı adda birden çok proje bulunursa yazma reddedilir; projeyi farklı adla kaydetmek gerekir.

**Dosya kopyası (`daw/flp_file.py`).** Playlist dizme ve aynı plandaki ses kanalları, kayıtlı `.flp`'nin yeni bir kopyasında yapılır. Kopya geri okunup beklenenle karşılaştırılır; kaynak ve açık proje değişmez, kopyayı FL'de kullanıcı açar. Kaydedilmemiş değişiklik varsa hazırlanmaz. Ses ve otomasyon klipleri yerinde kalır.

**Ses kaydı.** Windows süreç kaydıyla yalnız FL'nin sesi alınır. Kayıt, FL'nin Windows ses düzeyinden geçtiği için seviye eşitlenir; LUFS ve tepe mix'in gerçek seviyesi sayılmaz. FL çalıyorsa çalmaya dokunulmaz.

**Antigravity turbo (kullanıcı kararı, 2026-12-30).** Araç izni sorulmaz. `agy`, okuma iznini tek klasöre daraltmıyordu (denendi). Zararlı, kendini yineleyen ya da bilgisayarı yoran işten kaçınma ve gerekirse onay isteme kuralı istemdedir; bu, Antigravity'nin kendi araçları için teknik bir engel değildir. FL'ye giden işlemlerde plan başına en çok 3 efekt ve 16 ses kanalı, efekt için her zaman onay, süre ve çağrı sınırı kodda uygulanır. Proje ve dosya adları isteme girdiği için depo herkese açılmadan önce bu varsayılan yeniden değerlendirilmelidir.

**Efekt ekleme.** Onaylanan plan, plugin'in kayıt dosyasının göreli yolunu ve özetini taşır. Dosya onaydan sonra değiştiyse efekt yüklenmez.

**Pencere.** Arayüz FL sürecinin içinde değildir (`widget.py`). Ayrı ikon ve panel penceresi, FL öndeyken üstte tutulur. FL içi VST arayüzü seçilmedi: önceki sürümün eklentisi ve kaynağı elimizde yok, ayrıca çöken bir eklenti FL'yi de düşürür.

**Açık projeye ses (`daw/browser.py`).** FL'nin betik API'si ses yükleyemez. Auralith'in tek yardımcı kaydına (`Audio\Recorded\Auralith\auralithkanal.fst`) sesin kendi yolu ve "Cut itself" ayarı yazılır; kayıt FL tarayıcısının arama kutusunda bulunur ve öğe menüsünden "Open in new channel" seçilir. Fare ve klavye kullanılmaz; iletiler yalnız ilgili FL penceresine gider. Kullanıcının dosyaları kopyalanmaz ve yeniden adlandırılmaz. `ui.browserSelect` öndeki pencerenin menüsünü açar; eklenen kanalın penceresi öne geçtiği için her seferinde önce tarayıcıya dönülür ve menünün tarayıcının yanında açıldığı doğrulanır. Yoksa FILE menüsü açılıp yanlış satır seçilebilir. Listede gezinilmez: FL her durakta sesi çalar. Menü sırası FL 26.2.3'e göredir; sürüm değişirse yeniden denenmelidir. "Cut itself" kayda yazılır ama FL'de geri okunamaz; etkisi henüz doğrulanmadı. Enstrümanlar aynı yolla, kendi kayıtlarıyla açılır. Aynı menünün Playlist seçeneği klibi hep 1. ölçüye koyduğu için diziliş kopyada kalır.

**Plugin ayarları.** Ayar, pluginin gösterdiği birimle (`-3 dB`, `200 Hz`, `High pass`) yazılır ve geri okunur. Ayar adı plan aşamasında canlı pluginden doğrulanır; henüz takılı olmayan stock efektler için adlar `library/stock_params.py` içindedir. Bilinmeyen bir efektin ayarı, efekt eklendikten sonraki mesajda yapılır.

**Canlı geri alma.** Adaptör, alan alan geri yazılamayan adımların günlüğünü tutar. Kanal ve efektler FL'nin geri alma geçmişiyle kaldırılır: her adımdan sonra proje okunur, hedefe varınca durulur. Eklemeden sonra geçmiş değiştiyse kullanıcının düzenlemesi silinmesin diye geri alınmaz. Boş pattern, adı boşaltılınca listeden düşer. Günlük bellektedir; Auralith yeniden açılırsa eski revizyon yine `.flp` kopyası olarak hazırlanır. FL, plugin ya da kanal yüklenince kendi geri alma geçmişini sıfırlar.
