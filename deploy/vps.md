# VPS'te çalıştırma (GitHub Actions yerine)

> İkisinden **yalnızca birini** kullanın; ikisi birden açık olursa aynı video iki kez yüklenir.

```bash
git clone https://github.com/suleymancloud/shorts /opt/shorts && cd /opt/shorts
cp .env.example .env && nano .env          # anahtarları doldurun
docker build -t shorts .                   # podman build -t shorts . da olur
docker run --rm --env-file .env -v "$PWD/state:/app/state" -v "$PWD/output:/app/output" -v "$PWD/inbox:/app/inbox" shorts check
docker run --rm --env-file .env -v "$PWD/state:/app/state" -v "$PWD/output:/app/output" -v "$PWD/inbox:/app/inbox" shorts run
```

Günde iki kez (09:00 ve 18:00) çalıştırmak için `crontab -e`:

```
0 9,18 * * * cd /opt/shorts && git pull -q && docker build -q -t shorts . && docker run --rm --env-file .env -v /opt/shorts/state:/app/state -v /opt/shorts/output:/app/output -v /opt/shorts/inbox:/app/inbox shorts run >> /opt/shorts/cron.log 2>&1
```

Sunucunun saat dilimi UTC ise saatleri 3 saat geri alın (`0 6,15 * * *`).

Oyun kayıtlarını sunucuda `/opt/shorts/inbox/mlbb`, `/opt/shorts/inbox/brawl`, `/opt/shorts/inbox/roblox` klasörlerine koyun.
