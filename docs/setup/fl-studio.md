# Gerçek FL Studio bağlantısı

Önce bir **deneme projesiyle** çalış. Önemli projelerini ayrı yedekle.

FL Studio 26.2'den eskiyse güncelle: köprünün belgeleri, eski sürümlerde kötü niyetli bir proje dosyasını açmanın kod çalıştırabildiğini söylüyor. [Image-Line duyurusu](https://support.image-line.com/action/knowledgebase?ans=1020). Tanımadığın `.flp` dosyalarını açma.

1. [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) kur, aç ve `fLMCP` adında bir port ekle. loopMIDI kapalıyken Auralith FL Studio'ya bağlanamaz; görev çubuğundaki simgesine sağ tıklayıp **Autostart**'ı açarsan Windows ile başlar.
2. FL Studio'yu kapat. Betikleri kopyala: `.venv\Scripts\auralith.exe --bridge install`. Var olan dosyaların yedeği alınır.
3. FL Studio'yu aç: **Options > MIDI Settings > Input** içinde `fLMCP` portunu seç, **Controller type** için `fLMCP Bridge` seç, **Enable**'ı aç.
4. Bir deneme projesini `auralith-test.flp` adıyla kaydet.
5. Bağlantıyı sına (yazmaz): `.venv\Scripts\auralith.exe --bridge check`
6. Panelde **Ayarlar > FL bağlantısı**'nı gerçek köprüye al ve Auralith'i yeniden başlat.

Gerçek yazma testi, yalnız adı `auralith-test` ile başlayan projede çalışır:

```powershell
$env:AURALITH_REAL_FL = 1; uv run pytest tests/e2e -m real_fl -s
```

Köprüyü kaldırma: `auralith.exe --bridge remove`. loopMIDI'yi Windows ayarlarından kaldır.
