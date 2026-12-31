# ADR-003: FL Studio köprüsü

Durum: kabul, 2026-12-30. FL Studio 26.2.3 ile `tests/e2e/test_real_fl.py` geçti (2026-12-30).

**Karar.** `flmcp-studio==2.0.0` paketinin yalnız dosya köprüsü istemcisi kullanılır. MCP sunucusu, kurucusu ve diğer araçları kullanılmaz.

**İnceleme.** Wheel özeti ve paket kayıtları doğrulandı, kaynak v2.0.0 etiketiyle aynı. Bağımsız bir yapay zeka delegesi kullanılan modülleri statik inceledi: ağ erişimi, `eval/exec` veya telemetri görmedi. Paketin tamamı satır satır okunmadı.

**İnceleme sonrası değişenler.**
- Nota geri alma artık pan, renk, slide, porta, release, filtre ve pitch değerlerini de korur.
- Birden çok FL penceresi açıksa veya proje değiştiyse yazma durur.
- FL yalnız proje adını bildirir. Aynı adlı dosyalardan kanal adları ve temposu canlı projeye uyan seçilir; tek aday bile uymuyorsa kabul edilmez. Birden çok dosya uyuyorsa kullanıcı yolunu sohbete yazar.
- Betikler kendi kurucumuzla, yedek alınarak kopyalanır.

**Sınırlar.** FL API'si açık projede playlist'e klip koymayı, FL açıkken render almayı ve proje açmayı desteklemez. Kontrol noktası, kaydedilmiş `.flp` dosyasının kopyasıdır. Eski bir revizyona dönmek için kopya proje dosyasının yerine konur ve FL yeniden açılır. Render alınamadığı için otonom mod gerçek FL'de kapalıdır.

**Kod incelemesi sonrası (2026-12-30).** Her yazmadan önce taze kopya alınır ve canlı projeyle karşılaştırılır. Nota değiştiren plan, hazırlanırken okunan notaların özetine bağlıdır; notalar onay beklerken değişirse plan uygulanmaz. Geri alma, araya giren kullanıcı değişikliğini görürse durur. Gerçek köprüyü aynı anda tek Wavedotz kullanır.

**Canlı bulgular (26.2.3).**
- FL, betiği boşta çalıştırmayabilir. Bağlantı, kalp atışı eskiyse MIDI ile uyandırılarak denetlenir.
- Notaları yalnız okumak bile projeyi "kaydedilmemiş" yapar. Bu yüzden plan aşamasında nota okunmaz; planın dayandığı kaydedilmiş dosyanın izi (tarih ve boyut) saklanır, notalar kontrol noktasından sonra okunur.
- FL son projeler listesini kapanırken yazar. Yeni kaydedilen proje, son üç projenin klasörlerinde iki düzey aranır; bulunamazsa yolu sohbete yazılır ("proje yolu D:\Müzik\Projem").
- Açık projede kanala sample ya da enstrüman yükleyen bir API yoktur.
- FL, vuruş şiddetini kaydederken 1/128 adıma yuvarlar. Yazılan ve okunan notalar bu payla, kalan alanlar birebir karşılaştırılır; fark varsa nota geri alınmaz ve kullanıcıya bırakılır.
- Piyano rulosu açıkken seçilen kanala geçmez; nota betiği eski kanalı okur ve oraya yazardı. Her nota işleminden önce pencere kapatılır, kapandığı doğrulanır ve hedef kanalla yeniden açılır. Kapanmazsa yazılmaz.
- Yazmak için proje kaydedilmiş olmak zorunda değildir (kullanıcı kararı). Kontrol noktası son kaydın kopyası ve canlı alanlardır; hiç kaydedilmemiş bir revizyona sonradan dönülemez. Nota değiştiren planda hedef notalar plan hazırlanırken okunur; onaya kadar değişirse plan uygulanmaz. Bu iki kural yukarıdaki kaydedilmiş dosya izi kuralının yerine geçer.
- FL, açık projenin tam yolunu bildirmez. Aynı adda birden çok proje bulunursa yazma reddedilir; projeyi farklı adla kaydetmek gerekir.

**Diziliş ve proje yenileme (`daw/flp_file.py`, `flmcp._reopen`).** FL API'si klip koyamaz ve proje açamaz; FL açıkken `FL64.exe dosya.flp` ikinci bir FL başlatır. Onaydan sonra proje yedeklenir, kaydedilir, yedeklenir; diziliş geçici kopyada yapılıp geri okunur, sonra proje dosyasının yerine konur. FL'nin File menüsündeki "Recent projects" listesinin ilk satırı (açık proje) seçilir; satırın başlık şeridinin hemen altında olduğu menünün piksellerinden doğrulanır, yoksa seçilmeden kapatılır. FL yüklemeyi bildirmez; menü yükleme bitince kapanır (26.2.3'te ~2 sn). FL "Save changes?" sorarsa pencere X ile kapatılır ve eski dosya geri konur. Çalma modunu işaret olarak çevirmek projeyi kaydedilmemiş yapabildiği için bırakıldı. `Alt+1` iletisi çalışmaz. Menü yolu olmazsa FL, köprü paketinin `relaunch_fl_project_safely` işleviyle kapatılıp aynı dosyayla açılır (26.2.3'te yaklaşık 8 sn). Kaydedilmemiş değişiklik, açık soru penceresi ya da birden çok FL varsa kapatılmaz ve eski dosya geri konur. Sonuç beklenenden farklıysa yedeğe dönülür. Ses ve otomasyon klipleri yerinde kalır. FL kaydederken dosyayı önce `Backup` klasörüne taşır; kısa süre bulunamaması hata sayılmaz.

**Ses kaydı.** Windows süreç kaydıyla yalnız FL'nin sesi alınır. Kayıt, FL'nin Windows ses düzeyinden geçtiği için seviye eşitlenir; LUFS ve tepe mix'in gerçek seviyesi sayılmaz. FL çalıyorsa çalmaya dokunulmaz.

**Antigravity turbo (kullanıcı kararı, 2026-12-30).** Araç izni sorulmaz. `agy`, okuma iznini tek klasöre daraltmıyordu (denendi). Zararlı, kendini yineleyen ya da bilgisayarı yoran işten kaçınma ve gerekirse onay isteme kuralı istemdedir; bu, Antigravity'nin kendi araçları için teknik bir engel değildir. FL'ye giden işlemlerde plan başına en çok 3 efekt ve 16 ses kanalı, efekt için her zaman onay, süre ve çağrı sınırı kodda uygulanır. Proje ve dosya adları isteme girdiği için depo herkese açılmadan önce bu varsayılan yeniden değerlendirilmelidir.

**Efekt ekleme.** Onaylanan plan, plugin'in kayıt dosyasının göreli yolunu ve özetini taşır. Dosya onaydan sonra değiştiyse efekt yüklenmez.

**Pencere.** Arayüz FL sürecinin içinde değildir (`widget.py`). Ayrı ikon ve panel penceresi, FL öndeyken üstte tutulur. FL içi VST arayüzü seçilmedi: önceki sürümün eklentisi ve kaynağı elimizde yok, ayrıca çöken bir eklenti FL'yi de düşürür.

**Açık projeye ses (`daw/browser.py`).** FL'nin betik API'si ses yükleyemez. Wavedotz'un tek yardımcı kaydına (`Audio\Recorded\Wavedotz\wavedotzkanal.fst`) sesin kendi yolu ve "Cut itself" ayarı yazılır; kayıt FL tarayıcısının arama kutusunda bulunur ve öğe menüsünden "Open in new channel" seçilir. Fare ve klavye kullanılmaz; iletiler yalnız ilgili FL penceresine gider. Kullanıcının dosyaları kopyalanmaz ve yeniden adlandırılmaz. `ui.browserSelect` öndeki pencerenin menüsünü açar; eklenen kanalın penceresi öne geçtiği için her seferinde önce tarayıcıya dönülür ve menünün tarayıcının yanında açıldığı doğrulanır. Yoksa FILE menüsü açılıp yanlış satır seçilebilir. Listede gezinilmez: FL her durakta sesi çalar. Menü sırası FL 26.2.3'e göredir; sürüm değişirse yeniden denenmelidir. FL, eklenen seste "Cut itself"i kayıttaki değerden bağımsız olarak açar (kayıt ölçümü ve kaydedilen `.flp` ile görüldü); kapatmanın dışarıdan yolu yoktur. Enstrümanlar aynı yolla, kendi kayıtlarıyla açılır. Aynı menünün Playlist seçeneği klibi hep 1. ölçüye koyduğu için diziliş dosyadan yapılır.

**Plugin ayarları.** Ayar, pluginin gösterdiği birimle (`-3 dB`, `200 Hz`, `High pass`) yazılır ve geri okunur. Ayar adı plan aşamasında canlı pluginden doğrulanır; henüz takılı olmayan stock efektler için adlar `library/stock_params.py` içindedir. Bilinmeyen bir efektin ayarı, efekt eklendikten sonraki mesajda yapılır.

**Canlı geri alma.** Adaptör, alan alan geri yazılamayan adımların günlüğünü tutar. Kanal ve efektler FL'nin geri alma geçmişiyle kaldırılır: her adımdan sonra proje okunur, hedefe varınca durulur. Geçmiş yetmezse ve başlangıç kayıtlı bir hâlse, o anki dosya yedeklenip başlangıç dosyası yeniden yüklenir. Eklemeden sonra geçmiş değiştiyse kullanıcının düzenlemesi silinmesin diye geri alınmaz. Boş pattern, adı boşaltılınca listeden düşer. Günlük bellektedir; Wavedotz yeniden açılırsa eski revizyona yedekten, FL yeniden açılarak dönülür. FL, plugin ya da kanal yüklenince kendi geri alma geçmişini sıfırlar.

## Menüler ve fare imleci

FL'nin açılır menüsü gerçek imlecin altındaki satırı seçili sayar. Köprü paketi "seçim yok" varsayıp yukarı saydığı için, fare menünün üstündeyken yanlış betik açılıyordu. Satırlar artık her zaman sabit bir uçtan sayılır: betik menüsünde `END` (`browser.from_the_end`), tarayıcı ve dosya menülerinde `HOME`. Tuşlar arada beklenmeden gönderilir.

Betik menüsü, nota okuma bittikten sonra yaklaşık 0,8 sn daha ekranda kalır (26.2.3'te ölçüldü). Kanal eklemeden önce kapanması beklenir; yoksa kendi menümüz kullanıcının açık menüsü sanılır.

## Açık projenin teyidi

Nota, kanal, efekt ve mixer işleri kayıtlı dosya istemez. Aynı projede olunduğu şöyle teyit edilir: tek FL penceresi, pencere başlığındaki proje adı, onaydan önce okunan kanal, mixer ve pattern durumunun yazmadan hemen önce aynen okunması. Dosya yolu biliniyorsa o da karşılaştırılır. Dosya onay beklerken bulunursa konuşma aynı projede sürer.

Dosya bilinmiyorsa kontrol noktası yalnız durum kaydıdır; geri alma o oturumdaki adımlarla yapılır ve FL Studio ya da Wavedotz yeniden açılınca kullanılamaz. Playlist dizme ve "beğendim" ile kaydetme dosyayı değiştirdiği için yolu yine ister.
