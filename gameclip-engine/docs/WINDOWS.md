# Windows'ta kurulum ve çalıştırma

Bulut konteynerindeki `127.0.0.1` adresine siz erişemezsiniz. Panel sizin
bilgisayarınızda çalışmalı. Bu rehber onu anlatır.

Ek maliyet yok: her şey ücretsiz ve zaten sahip olduğunuz şeylerle çalışır.

---

## 1. Gereken iki program

**Python 3.11 veya üstü** — https://www.python.org/downloads/windows/
Kurulumda **"Add python.exe to PATH"** kutusunu işaretleyin. İşaretlemezseniz
`python` komutu çalışmaz.

**FFmpeg** — video kesme ve render bunsuz çalışmaz. PowerShell'de:

```powershell
winget install --id Gyan.FFmpeg -e
```

`winget` yoksa https://www.gyan.dev/ffmpeg/builds/ adresinden "release
essentials" zip'ini indirip açın ve içindeki `bin` klasörünü PATH'e ekleyin.

Kontrol — ikisi de sürüm yazdırmalı:

```powershell
python --version
ffmpeg -version
```

## 2. Projeyi alın

```powershell
cd $HOME
git clone https://github.com/suleymancloud/Shorts.git
cd Shorts\gameclip-engine
```

Git yoksa: `winget install --id Git.Git -e`

## 3. Sanal ortam ve bağımlılıklar

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`Activate.ps1` "betik çalıştırma devre dışı" hatası verirse, bir kereliğine:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

## 4. Ayar dosyası

```powershell
Copy-Item .env.example .env
notepad .env
```

Başlangıç için şunlar yeterli ve güvenli varsayılandır:

```
DRY_RUN=true
REQUIRE_HUMAN_APPROVAL=true
PUBLISH_MODE=approved_only
DISPLAY_TZ=Europe/Istanbul
```

`DRY_RUN=true` iken hiçbir yükleme yapılmaz. Hesapları bağlayıp sonucu
görene kadar böyle kalsın.

## 5. Panel parolası

```powershell
python -m gce.cli panel-set-password
```

Ekrana iki satır yazar. İkisini de `.env` dosyasına yapıştırın. Parolanın
kendisi bir daha gösterilmez; parola yöneticinize kaydedin.

## 6. Çalıştırın

```powershell
python -m gce.cli selftest   # kurulumu uçtan uca ölç (aşağıya bakın)
python -m gce.cli doctor     # kısa durum özeti
python -m gce.cli panel      # paneli başlatır
```

### Bağlantı testi: `selftest`

`selftest` tahmin etmez; ölçer. Altı bölüm basar:

1. **Yerel araçlar** — `ffmpeg` ve `ffprobe` gerçekten çalıştırılır, sürümü okunur.
2. **Veritabanı** — açılır, göçler uygulanır, `foreign_key_check` yapılır.
3. **Güvenlik kilitleri** — onay kapısı açık mı, ücretli API anahtarı var mı.
4. **Panel** — parola ayarlı mı, port boş mu.
5. **Kaynak sağlayıcıları** — altı sağlayıcının her birine **gerçek bağlantı denemesi**.
6. **Yayın hesapları** — YouTube / Instagram / Drive bağlı mı, `DRY_RUN` ne durumda.

Zorunlu bir madde eksikse komut `1` ile çıkar; eksik yoksa `0`. Hiçbir yayın
çağrısı yapmaz.

Beşinci bölüm sizin bilgisayarınızda geliştirme konteynerinden **farklı**
sonuç verir: konteynerin ağ ayarları Commons, Archive.org, SepiaSearch,
Dailymotion ve RUTUBE'ü engelliyor. Sizin normal internet bağlantınızda bu
beşi büyük olasılıkla `OK` çıkacak. Çıktıyı bana gönderirseniz hangi
kaynakların gerçekten kullanılabilir olduğunu birlikte görürüz.

Tarayıcıda: **http://127.0.0.1:8765**

Panel telefonunuzdan da kullanılabilir. Aynı Wi-Fi ağındayken, `.env` içinde
`PANEL_HOST=0.0.0.0` yapın ve telefondan bilgisayarınızın yerel IP'sine gidin
(`ipconfig` ile öğrenin, örn. `http://192.168.1.20:8765`). Windows güvenlik
duvarı ilk seferde izin soracaktır; **yalnızca özel ağ** için izin verin.

> Paneli internete açmayın. İçeride oturum çerezi ve onay yetkisi var.
> Dışarıdan erişim gerekiyorsa, ücretsiz bir tünel yerine önce VPN düşünün;
> bu proje hiçbir ücretli tünel servisi kullanmaz.

## 7. Günlük akış

```powershell
python -m gce.cli scan             # kaynak ara
python -m gce.cli pipeline         # aday seç, render et, taslak üret
python -m gce.cli panel            # onayla
python -m gce.cli queue            # onaylananları yayına ver
```

`queue` komutu `DRY_RUN=true` iken bütün kapıları gerçekten kontrol eder ve
ağ sınırında durur. Hiçbir şey yüklenmez.

## 8. Kalıcı zamanlayıcı

Tek komut, ücretsiz, Görev Zamanlayıcı üzerinden:

```powershell
cd $HOME\Shorts\gameclip-engine
powershell -ExecutionPolicy Bypass -File .\scripts\schedule-windows.ps1
```

Üç görev kurar:

| Görev | Sıklık | Ne yapar |
|---|---|---|
| `GameClip-Tarama` | günde bir, 09:20 | kaynak keşfi — yayın yapmaz |
| `GameClip-Kurgu` | günde bir, 09:50 | klip seçimi + 9:16 render — taslak üretir |
| `GameClip-Kuyruk` | saatte bir | **yalnızca sizin onayladığınız** işleri yayına verir |

Saatleri değiştirmek için `-ScanAt 07:40 -PipelineAt 08:10` ekleyin. Saatler
bilgisayarınızın yerel saatidir (Türkiye'de Europe/Istanbul); veritabanı
zamanları UTC saklar.

Betiğin yaptıkları:

- `.venv\Scripts\python.exe` yolunu kullanır, sistem Python'una bulaşmaz.
- Başlangıç konumunu proje klasörü yapar, yoksa `.env` bulunamaz.
- Her çalışmanın çıktısını `var\logs\scan.log`, `pipeline.log`, `queue.log`
  dosyalarına ekler.
- Görevleri **Interactive** olarak kaydeder: yalnız siz oturum açmışken
  çalışır, parola istemez, yönetici yetkisi almaz. Böylece hiçbir şey
  arka planda gizlice yayın yapamaz.
- Yeniden çalıştırılabilir: önce eski kayıtları siler, sonra kurar.

Durum ve elle çalıştırma:

```powershell
Get-ScheduledTask GameClip-* | Format-Table TaskName,State,LastRunTime
Start-ScheduledTask -TaskName GameClip-Tarama
Get-Content .\var\logs\scan.log -Tail 40
```

Kaldırmak:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\schedule-windows.ps1 -Remove
```

> **Zamanlamak onay kapısını atlamaz.** `GameClip-Kuyruk` yalnızca panelde
> sizin onayladığınız paketleri alır. Onay yoksa hiçbir şey yapmaz.
> `DRY_RUN=true` iken ayrıca hiçbir yayın çağrısı yapılmaz. Teknik test
> varlıkları da gerçek yayın kuyruğuna girmez; göç 5 bunları ayrı işaretler.

> **Dürüstlük notu:** bu PowerShell betiği bu geliştirme konteynerinde
> **çalıştırılarak doğrulanmadı** — burada PowerShell ve Görev Zamanlayıcı
> yok. Mantığı gözden geçirilmiş durumda; ilk çalıştırmayı sizin
> bilgisayarınızda yapıp çıktısını bana gönderin, hata varsa düzeltirim.

## Sık karşılaşılan hatalar

| Hata | Sebep |
|---|---|
| `ffmpeg not found` | FFmpeg PATH'te değil. PowerShell'i kapatıp açın. |
| `panel is not configured` | `.env` içinde `PANEL_PASSWORD_HASH` boş. Adım 5. |
| `no OAuth token at ...` | Hesap bağlı değil. `docs/OAUTH.md` |
| Telefondan açılmıyor | `PANEL_HOST=0.0.0.0` değil, ya da güvenlik duvarı engelliyor. |
