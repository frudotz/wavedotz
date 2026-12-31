# Gerçek FL Studio bağlantısı

Önce bir **deneme projesiyle** çalış. Önemli projelerini ayrı yedekle.

FL Studio 26.2'den eskiyse güncelle: köprünün belgeleri, eski sürümlerde kötü niyetli bir proje dosyasını açmanın kod çalıştırabildiğini söylüyor. [Image-Line duyurusu](https://support.image-line.com/action/knowledgebase?ans=1020). Tanımadığın `.flp` dosyalarını açma.

## Otomatik ayar (`--setup`)

1. FL Studio'yu kapat (FL kapanırken kendi MIDI ayarını geri yazar).
2. [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) kuruluysa `.venv\Scripts\wavedotz.exe --setup` çalıştır. `loopMIDI` henüz kurulu değilse `powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Auto` onu `winget` ile kurup `--setup` çalıştırır.
   - `--setup` köprü betiklerini kopyalar (eskilerin yedeğini alır), `loopMIDI`'de `fLMCP` portunu hazırlar, FL Studio'da yalnız bu port için `fLMCP Bridge` MIDI ayarını yazar (diğer aygıtlara dokunmaz), Wavedotz'u gerçek köprüye (`flmcp`) ayarlar ve yapay zekâ CLI durumunu denetler.
   - Çıkış kodu `0` (`HAZIR`) ise hazırdır; `2` ise çıktıdaki `YAPILACAK:` satırlarını tamamlayıp `--setup` komutunu yeniden çalıştırabilirsin (yeniden çalıştırmak zararsızdır).
3. FL Studio'yu aç ve bir deneme projesini `wavedotz-test.flp` adıyla kaydet.
4. Bağlantıyı sına (yazmaz): `.venv\Scripts\wavedotz.exe --bridge check`

## Elle kurulum

1. [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) kur, aç ve `fLMCP` adında bir port ekle. loopMIDI kapalıyken Wavedotz FL Studio'ya bağlanamaz; görev çubuğundaki simgesine sağ tıklayıp **Autostart**'ı açarsan Windows ile başlar.
2. FL Studio'yu kapat. Betikleri kopyala: `.venv\Scripts\wavedotz.exe --bridge install`. Var olan dosyaların yedeği alınır.
3. FL Studio'yu aç: **Options > MIDI Settings > Input** içinde `fLMCP` portunu seç, **Controller type** için `fLMCP Bridge` seç, **Enable**'ı aç.
4. Bir deneme projesini `wavedotz-test.flp` adıyla kaydet.
5. Bağlantıyı sına (yazmaz): `.venv\Scripts\wavedotz.exe --bridge check`
6. Panelde **Ayarlar > DAW ve depo > DAW adaptörü**'nü `FL Studio köprüsü (flmcp)` yap, kaydet ve Wavedotz'u yeniden başlat.

## Gerçek yazma testi ve kaldırma

Gerçek yazma testi, yalnız adı `wavedotz-test` ile başlayan projede çalışır:

```powershell
$env:WAVEDOTZ_REAL_FL = 1; uv run pytest tests/e2e -m real_fl -s
```

Köprüyü kaldırma: `wavedotz.exe --bridge remove`. loopMIDI'yi Windows ayarlarından kaldır.
