# Yayın çıkarma

Etiket, kullanıcıların kurulumunu günceller. Testler geçmeden ve değişiklik `master`'a girmeden etiketleme.

1. `backend/wavedotz/__init__.py` içindeki `__version__` değerini artır, PR ile `master`'a al.
2. `git tag v<sürüm>` ve `git push origin v<sürüm>`. Etiket ile `__version__` aynı olmalı, yoksa güncelleme reddedilir.
3. GitHub'da etikete kısa sürüm notu ekle.

Depo özelken yalnız erişimi olan ve git girişi yapılmış bilgisayarlar güncelleme alır. Herkese açmak için deponun açık olması gerekir. Yayımlanmış etiketi taşıma; hata varsa yeni sürüm çıkar.
