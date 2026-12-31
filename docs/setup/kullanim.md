# Kullanım

Her özellik sohbet mesajıyla kullanılır; ayrı özellik menüleri ya da düğmeleri yoktur.

1. Projeni FL Studio'da aç; kaydetmen gerekmez. Yalnız Playlist dizmek için projenin kayıtlı bir `.flp` dosyası olmalı; Playlist dizmeden önce Wavedotz projeyi yedekleyip kendisi kaydeder.
2. Sohbete isteğini yaz: "Kick'i 2 dB kıs", "Pattern 2'ye 8 barlık bas yaz", "Mix nasıl duyuluyor, dinle", "Bu ritme kick ve snare ekleyip 16 ölçü diz".
3. Geri alınabilen değişiklikler sorulmadan uygulanır. Beğenmezsen "geri al" yaz. Önce onay vermek istersen Copilot modunu seç.
4. **Durdur** yeni işlemi engeller. Uygulanmış işlemler durur, revizyonlardan geri dönebilirsin.

| Mod | Ne yapar |
|---|---|
| Salt okunur | Yalnız önerir |
| Copilot | Küçük değişikliği uygular, ötesini sorar |
| Birlikte (varsayılan) | Geri alınabilen her şeyi uygular |
| Otonom | Uygular, render alır, ölçer. Yalnız render ve geri dönüş destekleniyorsa açılır (gerçek FL köprüsünde kapalıdır) |

**Pencere ve sohbet balonu.** Kurulumda Windows Başlangıç klasörüne eklenen hafif bekçi (`wavedotz.watcher`) yalnız FL Studio penceresinin açılıp açılmadığına bakar, FL'ye dokunmaz. FL Studio açılınca ekranın sağ üstünde kristal sohbet balonu kendiliğinden gelir; rengi panelin kayıtlı temasıyla aynıdır. İkona tıklamak sohbet panelini açar veya kapatır, sürüklemek yerini değiştirir ve konumu saklanır. FL Studio'ya tıkladığında ikon ve panel üstte kalır; başka bir programa geçtiğinde ikon gizlenir, panel arkaya iner. FL Studio kapanınca (panel açık değilse) kendiliğinden gelen ikon da kapanır.
- Panelin başlık çubuğu yoktur: üst bölümünden tutup taşınır, sağ alt köşesinden boyutlandırılır, sağ üstteki çizgiyle gizlenir.
- İsteğinin altından inen nabız çizgisi çalışmayı adım adım gösterir: her adım bir tepedir, uzun süren adımın tepesi büyüktür. Tema rengi yapan, ikinci renk dinleyen, beyaz FL Studio'ya yazılandır; süren adım projenin temposunda atar. En altta **Sonuç** yazar. FL Studio bağlı değilken başlık grileşir.
- Dinletilen değişikliklerin altında **Eski hâli** ve **Yeni hâli** düğmeleri çıkar. Kayıtlar yalnız bu bilgisayarda, projede son 20 parça olarak tutulur.
- O oturumda kapatmak için ikona sağ tıklayıp **İkonu kapat** seç (aynı FL oturumunda geri gelmez; Başlat menüsünden Wavedotz'u açınca gelir).
- FL açılınca kendiliğinden gelmesini kalıcı kapatmak için **Ayarlar > Görünüm** altından **"FL Studio açılınca sohbet balonunu göster"** seçeneğini kapat ve kaydet.
- Panel, Edge ya da Chrome'u ayrı ve boş bir profille kullanır; kişisel tarayıcı oturumuna dokunmaz. Tarayıcı sekmesinde açmak için: `wavedotz.exe --browser`.

**Prodüktör adı, kimlik notu ve temalar.** İlk açılışta panel prodüktör adını ve temanı sorar; sonra **Ayarlar > Görünüm** altından değiştirebilirsin. Adın panel başlığında görünür ve kasadaki `00-Identity/Produktor.md` notuna yazılır. Bu notu Obsidian'da istediğin gibi doldurabilirsin (türler, referanslar, çalışma alışkanlıkların); Wavedotz her istekte okur (`ai_access: false` ile gizlenebilir). 6 tema vardır: Mor (varsayılan), Mavi, Kırmızı, Yeşil, Sarı ve Koyu kontrast.

**Dinleme ve ses ölçümü.** Sohbette şarkıyı dinlemesini isteyebilirsin; sesle ilgili sorularda model de kısa kayıt (5–30 sn, çalışma başına en çok bir kez) isteyebilir. Wavedotz Windows üzerinden yalnız FL Studio'nun sesini kaydeder, seviyeyi eşitleyip bilgisayarında ölçer.
- `privacy.cloud_audio` varsayılan olarak **kapalıdır**: kapalıyken kayıt gönderilmez, yalnız bilgisayarında ölçülür.
- **Ayarlar > Gizlilik ve izinli klasörler** altından izin verirsen kısa kayıt (en çok 30 sn) seçili dinleyici yapay zekâya gider (yalnız Antigravity ses dinleyebilir). Aynı izinle, projeye ses eklemeden önce kütüphanenden birkaç aday ses de dinletilir ve duyulan not edilir; aynı ses yeniden gönderilmez. WavPack (`.wv`) sesler dinletilemez, adlarına göre seçilir. Dinleme yorumu genel izlenim içindir; nota ve ton bilgisinde yanılabilir.
- Tam şarkı ölçümü, seviye eşitlenmiş A/B ve mastering için FL Studio'dan WAV dışa aktar ve revizyona ekle (klasörü önce Ayarlar'da izinli klasörlere yaz; kısa dinleme kaydından master alınmaz). Ölçüm kulağın yerini tutmaz, son dinleme sende.

**Ses kütüphanesi, ses kanalı ekleme ve Playlist dizme.** **Ayarlar > Ses kütüphanesi**'nden drum kit ve sample pack'lerinin ana klasörünü seç; seçmezsen kurulu FL Studio'nun `Data` klasörü kullanılır. Dosyaların değişmez.
- Sohbetten ses istediğinde açık projeye yeni kanal olarak eklenir. Şarkı çalmıyorken iste; FL'nin tarayıcısı görünür ve **ALL** sekmesinde olmalı. Ses dosyaların kopyalanmaz ve adları değişmez; proje sesi kendi konumundan okur, bu yüzden pack klasörünü taşırsan FL sesi bulamayabilir. Beğenmezsen "geri al" yaz. FL, eklenen seste **Cut itself**'i açar: yeni nota öncekini keser (808 ve davul için uygundur). Akor ya da uzayan notalar üst üste binsin istiyorsan kanalda elle kapat.
- Playlist dizme istediğinde Wavedotz projeyi yedekleyip kaydeder, dizilişi proje dosyasına yazar ve FL Studio'ya yeniden yükletir (denemede birkaç saniye). O sırada FL'ye dokunma. Menüden yüklenemezse FL kapatılıp aynı projeyle açılır. Açık bir soru penceresi varsa ya da FL kapanmazsa dosyan eski hâline döner. Beğenmezsen "geri al" yaz; proje bir kez daha yeniden yüklenir. Bir planda en çok 16 ses kanalı eklenebilir; aynı planda yalnız pattern, nota ve mixer işlemleri yer alabilir.
- Model yalnız ses listesi önerdiyse **Kit klasörünü aç** seçilen sesleri tek klasöre kopyalar; Channel Rack'e sürükleyebilirsin.
- Enstrüman da isteyebilirsin ("bir synth lead ekle"); yeni kanala varsayılan sesiyle gelir.

**Pluginler.** Kurulu pluginler FL'nin Plugin Manager kayıtlarından okunur ve işlevlerine ayrılır (EQ, kompresör, reverb…). Harici efektin varsa stock yerine o önerilir. Yanlış ya da "Bilinmiyor" görünen işlevi Ayarlar'dan düzelt. Yeni plugin kurunca önce FL'de Plugin Manager ile tara. Bir planda en çok 3 plugin eklenir. Wavedotz takılı pluginlerin ayarlarını da değiştirebilir ("kick'in EQ'sunda 200 Hz'i 3 dB kıs"). Yeni eklenen harici efektin ayarı sonraki mesajda yapılır.

**Geri alma.** "Geri al" yazınca son değişiklik açık projede geri alınır. Sonradan elle düzenleme yaptıysan, düzenlemen kaybolmasın diye geri alınmaz. FL, kanal ya da plugin eklenince kendi Ctrl+Z geçmişini sıfırlar.

**Beğen/beğenme yorumları ve hafıza.** Sohbette bir önceki değişikliği açıkça beğendiğini söylersen (ör. "beğendim") Wavedotz diskteki eski `.flp` dosyasını yedekleyip açık projeyi kaydeder; beğenmediğini söylersen kaydetmez ve düzeltme önerir. Sohbetteki beğeni ve itiraz yorumların ile değerlendirme formundaki geri bildirimlerin Obsidian kasasına aday/doğrulanmış tercih olarak yazılır ve sonraki önerilerde zevkin olarak kullanılır; kalıcı kural olması için **Hafıza** panelinden onaylaman gerekir.
- Notlar `%LOCALAPPDATA%\Wavedotz\ProducerVault` içindedir (Ayarlar'dan değiştirilebilir) ve Obsidian'da açılır. Bir notu modelden gizlemek için başlığına `ai_access: false` yaz.
- İlk açılışta `04-Playbooks/` klasörüne başlangıç prodüksiyon notları yazılır (`aranjman.md`, `boom-bap.md`, `drill.md`, `kick-ve-808.md`, `mix-temelleri.md`, `ses-secimi.md`, `trap.md`). Değiştirdiğin notlara dokunulmaz, sildiğin notlar geri getirilmez.

**Yedek.** Ayarlar > Yedek al; kayıtları, ayarları ve notları kapsar. Render ve `.flp` kopyaları (`artifacts` klasörü) büyük olduğu için girmez, ayrıca yedekle. Geri yükleme (Wavedotz kapalıyken): `wavedotz.exe --restore <yedek.zip>`. O anki veriler silinmez, ayrı klasöre taşınır.

**Güncelleme.** Ayarlar > Sürüm. Wavedotz günde bir kez GitHub'daki sürüm etiketlerini sorar; kapatabilirsin. Kurmadan önce kayıtların, ayarların ve notların yedeklenir; bunlar program klasörünün dışındadır ve güncelleme onlara dokunmaz. Kodda yaptığın değişiklikler yeni sürümle birleştirilir; önceki hâlleri `git for-each-ref refs/wavedotz/yedek` ile bulunur. Çakışma varsa güncelleme yapılmaz. Yeni sürüm açılmazsa eskisine dönülür. Güncelleme yalnız `git clone` ile kurulmuş kopyada çalışır.

**İş dağılımı.** Prodüktör ve miksaj için model seçmediysen işler girişi yapılmış yapay zekâlara dağıtılır: müzik ve ses kararları önce Antigravity'ye, mix Codex'e; ritim, şarkı dizilişi ve genel düzen işleri Claude'a gider. Son 24 saatteki çağrılar dengelenir. Sonucu önce Antigravity dinler; dinleyemezse Codex, o da yoksa Claude bilgisayarındaki ölçümden değerlendirir. Yazılan ritmi ayrıca Claude notalardan denetler. Tek yapay zekân varsa bütün işleri o yapar. Ayarlardan bir rol için model seçersen ya da `models.auto_share: false` yazarsan dağıtım yapılmaz.

**Kendi işini dinleme.** Wavedotz değişiklikten önceki ve sonraki hâli kısa süre çalıp karşılaştırır (dinleme izni kapalıysa yalnız ölçümle); uymuyorsa düzeltir, karar zevkine kalmışsa sana sorar. Kanal eklemek ya da dinlemek için çalan şarkıyı haber verip durdurur.

**Hata analizi.** Bir iş başarısız olursa Wavedotz nedenini bulmaya çalışır ve çözümünü sohbette yazar. loopMIDI kapalıysa kendisi başlatır. Bilinmeyen bir hataysa izinli yapay zekâya temizlenmiş kaydı çözümletir.
- Önerilen çözüm işe yararsa sorun çözümüyle, yaramazsa ya da çözüm yoksa analiziyle GitHub kaydı olur. **Çözülemeyen hataları bildir** izni açıksa ve bilgisayarında `gh` girişi varsa kayıt kendiliğinden açılır; değilse sohbette gönderebileceğin hazır bir bağlantı çıkar. Aynı sorun ikinci kez açılmaz.
- Mesajın, dosya yolları, dosya, proje, kanal ve kişi adları kayda girmez. GitHub kayıtları depo açıksa herkese görünür.
- FL Studio'nun kapalı olması, girişin süresinin dolması ya da kota gibi gündelik durumlar için kayıt açılmaz.

**Gizlilik.** Kurulumda hangi yapay zekânın verini işleyebileceğini seçersin; seçmediğin hiç çağrılmaz (**Ayarlar > Gizlilik**'ten değişir). İsteğin, proje özeti (kanal, mixer, pattern adları; kayıtlı dosyadaki notalar ve Playlist düzeni), kurulu plugin adları, takılı pluginlerin ayarları, kütüphanenden seçilmiş ses dosyası adları, son yerel ölçümler, `00-Identity/Produktor.md` ve ilgili hafıza notları izin verdiğin yapay zekâlardan işi yapana gider. Kısa ses kaydı (`privacy.cloud_audio`) varsayılan olarak gönderilmez; yalnız **Ayarlar > Gizlilik ve izinli klasörler** altından izin verirsen ve dinleme yapılırsa seçili dinleyici yapay zekâya gider; seçim için dinletilen kütüphane sesleri (her biri en çok 5 MB) de bu izne bağlıdır. Tam WAV dosyaların ve `.flp` projelerin gönderilmez.

## Eski projelerden öğrenme ve değerlendirme

**Ayarlar → Ses kütüphanesi → Projeler konumu** alanına eski FLP’lerinin bulunduğu klasörün tam yolunu yazıp **Kaydet**’e bas. Boş bırakıp kaydetmek taramayı kapatır. Obsidian’a yazma açıkken tarama kayıt sırasında ve açılışta başlar. Sohbete **projelerimi tara** yazarak yenileyebilirsin. Uzun taramaların ilerlemesini aynı alanın altında görebilirsin.

Wavedotz FL Studio’yu açmadan en yeni 2.000 yerel FLP’yi okur. Backup klasörlerini, bağlantıları, yalnızca buluttaki dosyaları ve 100 MB üstünü atlar. Kaynağı değiştirmez. Her projenin Obsidian’daki **05-Projects** notuna **Yorumun** bölümünden görüşünü ekleyebilirsin. Düzenlediğin not korunur, sildiğin not yeniden oluşturulmaz.

**değerlendir** veya **feedback** son çalışmayı hatırlatır. **Geri bildirim: Kick biraz daha yumuşak olsun** ya da **feedback: Bası böyle seviyorum** yazarsan son değişiklik olmasa da yorumun aday tercih olur. Çalışma sonuçları, dinleme yorumları ve sonraki görüşlerin **09-Evaluations** altında gün gün birikir. Sadece soru ve yanıttan oluşan sohbetler günlüğe girmez.

**Gizlilik.** Model her istekte Aliskanliklar.md özetini, sık kullanılan ses adlarını ve ilgili notlardan kısa alıntıları görebilir. FLP dosyaları ve tam dosya yolları gönderilmez. Bu özellik modelin bağlamını kişiselleştirir. Özeti devre dışı bırakmak için Obsidian’da o notun özelliklerinde ai_access değerini false yap veya notu sil. Tekil proje ve günlük notlarının erişimini de ayrı ayrı kapatabilirsin.
