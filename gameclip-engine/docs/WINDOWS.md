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
python -m gce.cli doctor     # her şey yerinde mi
python -m gce.cli panel      # paneli başlatır
```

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

## 8. Zamanlanmış çalıştırma (isteğe bağlı)

Görev Zamanlayıcı ile, ücretsiz:

```powershell
$py = "$HOME\Shorts\gameclip-engine\.venv\Scripts\python.exe"
$wd = "$HOME\Shorts\gameclip-engine"
schtasks /create /tn "GameClip tarama" /tr "$py -m gce.cli scan" /sc daily /st 09:20
schtasks /create /tn "GameClip kuyruk" /tr "$py -m gce.cli queue" /sc hourly
```

Görev Zamanlayıcı'da her iki görevin **Başlangıç konumunu** `$wd` yapın,
yoksa `.env` dosyasını bulamazlar.

Yayın kuyruğunu zamanlamak onay kapısını atlamaz: kuyruk yalnızca sizin
panelden onayladığınız paketleri işler.

## Sık karşılaşılan hatalar

| Hata | Sebep |
|---|---|
| `ffmpeg not found` | FFmpeg PATH'te değil. PowerShell'i kapatıp açın. |
| `panel is not configured` | `.env` içinde `PANEL_PASSWORD_HASH` boş. Adım 5. |
| `no OAuth token at ...` | Hesap bağlı değil. `docs/OAUTH.md` |
| Telefondan açılmıyor | `PANEL_HOST=0.0.0.0` değil, ya da güvenlik duvarı engelliyor. |
