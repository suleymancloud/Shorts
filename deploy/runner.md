# Kendi sunucunda GitHub runner (Actions dakikası harcamaz)

Bu depo özel olduğu için GitHub'ın kendi sunucularında çalışan her tarama, ölçüm ve yükleme
aylık Actions dakikasından düşer. Kendi sunucuna bir "self-hosted runner" kurarsan aynı iş akışları
senin makinende çalışır ve dakika harcamaz. Kod tarafında başka değişiklik gerekmez.

Gerekenler: Ubuntu 22.04 ya da 24.04 bir Linux sunucu (VPS), en az 2 çekirdek, 4 GB bellek, 20 GB boş disk.

## 1. Sunucuda gerekli paketler

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg git curl fonts-dejavu-core
```

## 2. Runner'ı kur

1. GitHub'da Shorts deposunda **Settings > Actions > Runners > New self-hosted runner**'a gir.
2. **Linux** ve **x64**'ü seç. Sayfadaki "Download" ve "Configure" komutlarını, root olmayan bir
   kullanıcıyla sunucuda sırayla çalıştır. Sayfadaki komutta runner'ı bağlayan kısa ömürlü bir kod var;
   onu kimseyle paylaşma.
3. `./config.sh` soruları sorduğunda Enter ile varsayılanları kabul et.
4. Sunucu yeniden başlasa da çalışsın diye hizmet olarak kur:

```bash
sudo ./svc.sh install
sudo ./svc.sh start
```

Runners sayfasında runner'ın yanında yeşil **Idle** görünmeli.

## 3. Depoya "artık kendi sunucunu kullan" de

Shorts deposunda **Settings > Secrets and variables > Actions > Variables > New repository variable**:

- Ad: `SHORTS_RUNNER`, değer: `self-hosted`
- İsteğe bağlı: Ad `SHORTS_POOL_DIR`, değer örneğin `/home/KULLANICI/shorts-havuz`
  (kaynak videolar sunucuda kalıcı tutulur, aynı video bir daha indirilmez)

Gizli anahtarlar (NVIDIA, Gemini, YouTube) GitHub'da kalır; runner onları iş sırasında alır,
sunucuya ayrıca yazman gerekmez.

## 4. Dene

Bana "kurdum" yaz; kısa bir görsel inceleme testi çalıştırıp her şeyin senin sunucunda döndüğünü doğrularım.

Geri dönmek için `SHORTS_RUNNER` değişkenini silmen yeter; iş akışları yine GitHub sunucularında çalışır.
