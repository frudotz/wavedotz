-- Ara geliştirme sürümlerinin plan biçimi artık okunamaz.
UPDATE runs SET status='cancelled', error='Güncelleme nedeniyle plan geçersiz; yeniden iste.' WHERE status='awaiting_approval';
