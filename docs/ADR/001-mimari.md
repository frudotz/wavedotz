# ADR-001: Yerel servis, tek yazar, araçsız modeller

Durum: kabul, 2026-12-30

**Karar.** FL Studio'ya yalnız `daw/gateway.py` yazar. Modeller `Proposal` JSON'u üretir; şema, kapsam, risk ve kabiliyet yazmadan hemen önce yeniden denetlenir. Bilinmeyen işlem veya alan reddedilir.

**Neden.** Nota, dosya adı ve model çıktısı güvenilmez veridir. Tek yazar olunca bayat plan reddi, onay, geri okuma ve geri dönüş tek yerde kalır.

**Sonuç.** Yeni bir FL yeteneği eklemek; sözleşmeye işlem, `ops.py`'ye beklenen sonuç, adaptöre çağrı eklemek demektir. Köprünün sunduğu diğer işlemler (kaydetme, efekt yükleme) bilerek kapalıdır.
