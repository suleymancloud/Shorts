# Hesap bağlama rehberi

Üç bağlantı var ve üçü de ücretsiz. Hiçbiri kart istemez.

Hepsinin ortak kuralı: **bağlantı sizin tarayıcınızı gerektirir**, çünkü Google
ve Meta oturumu sizin açmanız gerekir. Bu yüzden bu komutlar bulut oturumunda
değil, **kendi Windows bilgisayarınızda** çalışır.

Token'lar `var/secrets/` altına yazılır. Bu klasör `.gitignore` içindedir.
Token'ı sohbete yapıştırmayın, ekran görüntüsüne almayın.

---

## 1. YouTube

### a) Google Cloud'da bir OAuth istemcisi oluşturun

1. https://console.cloud.google.com/ → yeni proje (ad fark etmez).
2. **APIs & Services → Library** → "YouTube Data API v3" → **Enable**.
3. **APIs & Services → OAuth consent screen**:
   - User type: **External**
   - Uygulama adı, destek e-postası, geliştirici e-postası: kendi adresiniz
   - Scopes ekranında bir şey eklemenize gerek yok, **Save and continue**
   - **Test users** → kendi Google hesabınızı ekleyin
   - Uygulamayı "Published" yapmanız gerekmez; test kullanıcısı olarak kalın.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Oluşan **Client ID** ve **Client secret** değerlerini bir yere alın.

Ücret: yok. YouTube Data API'nin ücretsiz kotası günde 10.000 birim.

### b) Bağlayın

```powershell
python -m gce.cli yt-connect
```

Komut client id ve secret'i sorar (secret yazarken ekrana basılmaz), sonra
tarayıcıyı açar. Kanal sahibi hesapla giriş yapın ve izin verin. Tarayıcı
`http://127.0.0.1:8766/` adresine döner, komut kodu oradan kendisi alır —
elle hiçbir şey kopyalamazsınız.

Başarılıysa bağlı kanalın adını ve kimliğini yazar. Çıktıdaki
`YOUTUBE_CHANNEL_ID=...` satırını `.env` dosyanıza ekleyin.

### c) Kota gerçeği

`videos.insert` çağrısı 10.000 birimlik günlük ücretsiz kotanın **1.600
birimini** harcar. Yani günde yaklaşık **altı yükleme**. Bu YouTube'un
koyduğu bir sınırdır; bu projedeki hiçbir ayar onu artırmaz.

---

## 2. Instagram

Instagram Graph API ile yayın için üç şart var ve üçü de sizde olmalı:

1. Instagram hesabınız **Business** veya **Creator** olmalı (kişisel hesap
   olmaz) ve bir **Facebook Sayfası'na bağlı** olmalı.
2. developers.facebook.com'da bir uygulama ve **uzun ömürlü erişim token'ı**.
3. **Herkese açık bir video URL'si.**

Üçüncüsü çoğu rehberin atladığı asıl engeldir: **Instagram dosya yüklemesi
kabul etmez.** Konteyner oluştururken bir `video_url` verirsiniz ve videoyu
Instagram'ın sunucuları kendisi indirir. Yani render edilmiş dosyanın,
indirme süresince internetten erişilebilir bir adreste durması gerekir.

Bu proje o adresi sizin için uydurmaz ve dosyayı kendiliğinden herkese açık
yapmaz. `IG_PUBLIC_MEDIA_BASE_URL` boşsa Reels yayını en baştan, sebebini
söyleyerek reddedilir. YouTube bundan etkilenmez.

### Bağlama

```powershell
python -m gce.cli ig-connect --ig-user-id <instagram_business_user_id>
```

Token'ı sorar, ekrana basmaz, hesabı doğrular ve `var/secrets/` altına yazar.
Hesap Business/Creator değilse bağlamayı reddeder.

---

## 3. Google Drive (yedekleme)

```powershell
python -m gce.cli drive-connect
```

YouTube ile aynı OAuth istemcisini kullanabilirsiniz; sadece Drive API'yi de
**Enable** edin. Kapsam `drive.file`: bu uygulama yalnızca kendi oluşturduğu
dosyaları görür, Drive'ınızın geri kalanını okuyamaz.

Yüklemeden önce kalan alanı sorar ve **256 MB pay bırakır**. Sığmıyorsa
yüklemeyi reddeder — hesabınızın dolup ücretli yükseltmeye zorlamaması için.

Kullanmak için `.env`: `STORAGE_BACKEND=drive`

---

## Ne bağlı, kontrol

```powershell
python -m gce.cli accounts
```

Hiçbir token'ı yazdırmaz; sadece bağlı olup olmadığını söyler.

## İlk gerçek yayından önce

1. `python -m gce.cli accounts` → bağlanmak istediğiniz platform BAĞLI olmalı.
2. `.env` içinde `YOUTUBE_DEFAULT_PRIVACY=private` bırakın. İlk yükleme gizli
   gelsin, siz YouTube Studio'dan bakıp açın.
3. `DRY_RUN=true` ile bir kez `queue` çalıştırın; bütün kapıların geçtiğini
   görün.
4. Sonra `DRY_RUN=false` yapın.

Teknik test videosu hiçbir koşulda canlı yayınlanmaz: `is_technical_test`
işaretli bir asset'in onayı, DRY_RUN kapalıyken ağ çağrısından önce
reddedilir.
