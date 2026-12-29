-- Onay beklerken kalan süre bütçesi; servis yeniden açılınca sıfırlanmasın.
ALTER TABLE runs ADD COLUMN seconds_left REAL;
