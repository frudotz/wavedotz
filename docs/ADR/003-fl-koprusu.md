# ADR-003: FL Studio köprüsü

Durum: kabul, 2026-12-30. Gerçek FL Studio ile doğrulanmadı.

**Karar.** `flmcp-studio==2.0.0` paketinin yalnız dosya köprüsü istemcisi kullanılır. MCP sunucusu, kurucusu ve diğer araçları kullanılmaz.

**İnceleme.** Wheel özeti ve paket kayıtları doğrulandı, kaynak v2.0.0 etiketiyle aynı. Bağımsız bir yapay zeka delegesi kullanılan modülleri statik inceledi: ağ erişimi, `eval/exec` veya telemetri görmedi. Paketin tamamı satır satır okunmadı.

**İnceleme sonrası değişenler.**
- Nota geri alma artık pan, renk, slide, porta, release, filtre ve pitch değerlerini de korur.
- Birden çok FL penceresi açıksa veya proje değiştiyse yazma durur.
- Aynı adda birden çok proje dosyası varsa seçim kullanıcıya bırakılır.
- Betikler kendi kurucumuzla, yedek alınarak kopyalanır.

**Sınırlar.** FL API'si playlist'e klip koymayı, FL açıkken render almayı ve proje açmayı desteklemez. Kontrol noktası, kaydedilmiş `.flp` dosyasının kopyasıdır. Eski bir revizyona dönmek için yeni bir kopya hazırlanır ve FL'de elle açılır. Bu yüzden otonom mod gerçek FL'de kapalıdır.

**Kod incelemesi sonrası (2026-12-30).** Her yazmadan önce taze kopya alınır ve canlı projeyle karşılaştırılır. Nota değiştiren plan, hazırlanırken okunan notaların özetine bağlıdır; notalar onay beklerken değişirse plan uygulanmaz. Geri alma, araya giren kullanıcı değişikliğini görürse durur. Gerçek köprüyü aynı anda tek Auralith kullanır.
