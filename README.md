# SKYWOLF HORECA — Bulut Relay Sunucusu (`horeca.skywolfecosystem.com`)

SKYWOLF HORECA restoran cihazlarının (Ana Kasa PC, Garson El Terminalleri / Android APK, Mutfak Ekranı KDS, Kurye & Patron Ekranı) aynı yerel ağda (Wi-Fi/LAN) olmadan, internet üzerinden güvenli ve kuyruklu biçimde senkronize olmasını sağlayan **Django + Channels (ASGI / Daphne) + Redis + PostgreSQL** ara sunucusudur.

## Özellikler
- **SKYWOLF HORECA Lisans Doğrulama (`skywolf-horeca`):** Kayıt aşamasında `https://skywolfecosystem.com/api/v1/license/check` üzerinden aktif `skywolf-horeca` lisansı doğrulanır.
- **Rastgele İşletme Kimlik No & 6 Haneli PIN:** Her Ana PC'ye tahmin edilemez `SW-XXXX-XXXX` kodu ve 6 haneli PIN atanır; brute-force saldırılarına karşı hız sınırlaması uygulanır.
- **Çevrimdışı İşlem Kuyruğu (`op_id` Tekilliği):** Ana PC'nin interneti kesilse bile garson/tablet/kurye işlemleri `op_id` (UUID) ile PostgreSQL kuyruğuna alınır; Ana PC çevrimiçi olduğunda sırayla ve çift kayıt oluşturmadan uygulanır.
- **Gömülü HORECA Web / PWA Arayüzü (`pwa_dist/`):** En güncel SKYWOLF HORECA web derlemesi dahil edilmiştir.
- **Portainer & Nginx Hazır:** `docker-compose.yml` varsayılan olarak `127.0.0.1:5052` portuna bağlanır (5051'deki Majorshell Relay ile çakışmaz).

## Portainer / Docker Kurulumu
1. Portainer → **Stacks** → **Add stack** → klasörü/repoyu bağlayın (`docker-compose.yml`).
2. **Environment variables → Advanced mode** bölümüne `.env.example` içindeki değişkenleri kendi şifrelerinizle yapıştırın.
3. **Deploy the stack** butonuna basın.
4. Sunucuda `nginx-horeca.skywolfecosystem.com.conf` dosyasını `/etc/nginx/sites-available/horeca.skywolfecosystem.com` olarak ekleyip etkinleştirin.
5. Test: `curl https://horeca.skywolfecosystem.com/health` → `{"ok": true, "status": "ok", "service": "skywolf-horeca-cloud-relay", "app_code": "skywolf-horeca", "version": "1.0.1"}`.

## Yerel Çalıştırma (Windows / Linux)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
daphne -b 0.0.0.0 -p 5052 config.asgi:application
```
