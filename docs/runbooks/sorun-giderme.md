# Sorun giderme

Günlük: `%LOCALAPPDATA%\Wavedotz\wavedotz.log`

| Durum | Yapılacak |
|---|---|
| FL bağlantısı koptu | Yazma durur, yarım çalışma kendiliğinden sürmez. `wavedotz --bridge check` çalıştır, projeyi panelden yeniden oku. "Sonucu bilinmiyor" denen işlemi FL'de elle kontrol et |
| "Açık proje doğrulanamadı" | Tek FL Studio penceresi bırak; işlem sürerken başka proje açma |
| "Dosyası belirlenemedi" | Yalnız playlist dizme ve kaydetme için gerekir. Projeyi Ctrl+S ile kaydet, sonra sohbete klasörünü yaz: `proje yolu D:\Müzik\Projem` |
| "Kendiliğinden geri alınamadı" | Mesajdaki sağlam kopyayı FL'de aç. Açık projeyi üzerine kaydetme |
| Render tamamlanmadı | Eksik dosya `.partial` adıyla durur. Disk yerini ve dışa aktarma ayarını kontrol et |
| Model yanıt vermiyor, kota doldu | Bir kez yeniden denenir. Yedek model ayarlı değilse durur; Ayarlar'dan başka model seç |
| Diskte 500 MB'den az yer | Yeni dosya ve değişiklik yazılmaz. Yer aç ya da eski bir projenin kayıtlarını sil |
| Kayıtlar okunamadı | Wavedotz'u kapat, `wavedotz --restore <yedek.zip>` |
| Not çakışması | Senin notun korunur, yeni sürüm yanına `.conflict-…` adıyla yazılır. İkisini elle birleştir |
| Güncelleme çakıştı | Hiçbir dosya değişmedi. Depoda `git fetch --tags` ve `git merge v<sürüm>` ile çakışmayı elle çöz, sonra `scripts\install.ps1` |
| Güncelleme sonrası geri dönme | Önceki kod durumu `git for-each-ref refs/wavedotz/yedek` ile listelenir. Veritabanı yükseltilirken eski hâli `wavedotz-v<n>-….db` olarak saklanır. Geri dönmek için eski sürümü kur ve yedeği yükle |
| Veri silme | Ayarlar > Bu projenin kayıtlarını sil. Eski yedek dosyaları ayrıca silinmeli |
