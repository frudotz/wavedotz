# ADR-001: Yerel servis, tek yazar, araçsız modeller

Durum: kabul, 2026-12-30

**Karar.** FL Studio'ya yalnız `daw/gateway.py` yazar. Modeller `Proposal` JSON'u üretir; şema, kapsam, risk ve kabiliyet yazmadan hemen önce yeniden denetlenir. Bilinmeyen işlem veya alan reddedilir.

**Neden.** Nota, dosya adı ve model çıktısı güvenilmez veridir. Tek yazar olunca bayat plan reddi, onay, geri okuma ve geri dönüş tek yerde kalır.

**Sonuç.** Yeni bir FL yeteneği eklemek; sözleşmeye işlem, `ops.py`'ye beklenen sonuç, adaptöre çağrı eklemek demektir. Köprünün kaydetme işlemini yalnız `Gateway.save` çağırır: kullanıcı son değişikliği beğendiğini söyleyince eski dosya yedeklenir, sonra proje kaydedilir. Efekt yükleme (`load_effect`) açıktır ama FL API'si efekt kaldıramadığı için R3'tür: her modda onay ister ve geri alınamazsa kullanıcıya hangi efekti kaldıracağı yazılır.
