# ADR-002: Ana plandan bilinçli sapmalar

Durum: kabul, 2026-12-30

| Plan | Yapılan | Neden |
|---|---|---|
| LangGraph | `orchestrator/engine.py` içinde küçük durum makinesi | Akış tek yönlü; durum zaten SQLite'ta. Ek bağımlılık fayda getirmiyor |
| Sağlayıcı API'leri ve keyring | Kullanıcının kurulu CLI'ları | Abonelik girişini CLI saklar; uygulamada anahtar tutulmaz |
| Gemini/GPT/Claude kimlikleri config'de | Boş model adı = CLI varsayılanı | Model adları değişir; doğrulanmamış ad yazılmaz |
| Model tabanlı router | Anahtar kelime kuralı | Her istekte bir çağrı harcamaz, gerekçesi kayda geçer |
| Modelle ses dinleme | Yalnız yerel ölçüm | `cloud_audio` kapalı; CLI'lar metin üretir |
| Eleştirmen her işte | İsteğe bağlı, yalnız orta ve üstü risk | Ek kullanım kotası harcar |
| Para birimi bütçesi | Çağrı, revizyon ve süre sınırı | CLI'lar ücret bildirmez; tahmin yazılmaz |
