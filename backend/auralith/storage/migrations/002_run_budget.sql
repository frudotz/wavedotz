-- Onay beklerken kalan süre bütçesi; servis yeniden açılınca sıfırlanmasın.
ALTER TABLE runs ADD COLUMN seconds_left REAL;
-- Eski biçimdeki onay bekleyen planlar uygulanamaz.
UPDATE runs SET status='cancelled', error='Güncelleme nedeniyle plan geçersiz; yeniden iste.' WHERE status='awaiting_approval';
