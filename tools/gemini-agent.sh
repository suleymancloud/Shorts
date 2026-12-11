#!/usr/bin/env bash
# gemini-agent.sh - Gemini CLI'yi salt-okunur bir danisman alt ajan olarak cagirir.
#
# Tasarim kararlari (bilerek kisitli):
#   * --approval-mode plan  -> Gemini dosya YAZAMAZ, kabuk komutu CALISTIRAMAZ.
#     Okur, analiz eder, metin dondurur. Yazma islerini cagiran taraf yapar.
#   * --yolo / auto_edit asla kullanilmaz. Bu betik Gemini'ye eylem yetkisi vermez.
#   * Vertex AI (faturali yol) aktifse calismayi reddeder. Yalnizca AI Studio
#     ucretsiz katmani ile kullanilmak uzere.
#   * Anahtar betige YAZILMAZ. Ortamdan GEMINI_API_KEY olarak okunur; bu oturumda
#     anahtar ortamin network secret'i olarak tutulur ve proxy tarafindan eklenir.
#
# Kullanim:
#   tools/gemini-agent.sh "soru"                  # prompt argumandan
#   cat dosya.txt | tools/gemini-agent.sh "ozetle"  # stdin + prompt
#   tools/gemini-agent.sh --json "soru"           # JSON cikti
#   tools/gemini-agent.sh -m <model> "soru"       # model sec
#
# Cikis kodlari: 0 ok, 2 kullanim hatasi, 3 anahtar yok, 4 faturali yol aktif.

set -uo pipefail

if [ "${GOOGLE_GENAI_USE_VERTEXAI:-}" = "true" ] || [ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
  echo "gemini-agent: Vertex AI / service-account yolu aktif gorunuyor; bu yol faturalidir." >&2
  echo "gemini-agent: Bu betik yalnizca AI Studio ucretsiz katmani icindir. Durduruldu." >&2
  exit 4
fi

# Kimlik dogrulama: iki ucretsiz yol kabul edilir.
#   1) Google oturumu (OAuth / Code Assist) - ~/.gemini/oauth_creds.json varsa
#      ya da GOOGLE_GENAI_USE_GCA=true verilmisse.
#   2) AI Studio ucretsiz katman API anahtari - GEMINI_API_KEY.
OAUTH_CREDS="${GEMINI_DIR:-$HOME/.gemini}/oauth_creds.json"
AUTH=""
if [ "${GOOGLE_GENAI_USE_GCA:-}" = "true" ] || [ -s "$OAUTH_CREDS" ]; then
  AUTH="oauth"
  export GOOGLE_GENAI_USE_GCA=true
elif [ -n "${GEMINI_API_KEY:-}" ]; then
  AUTH="apikey"
fi

if [ -z "$AUTH" ]; then
  cat >&2 <<'MSG'
gemini-agent: kimlik dogrulamasi yok. Iki ucretsiz yoldan biri gerekir.

A) Google oturumu (tercih edilen, API anahtari gerekmez)
   Interaktif bir terminal ve kendi tarayiciniz gerekir:
       gemini            # acilan ekranda "Login with Google"
   Giris bir kez yapilir, kimlik ~/.gemini/oauth_creds.json icinde kalir ve
   bu betik onu kendiliginden bulur. Basliksiz/otomatik bir bulut oturumunda
   bu giris YAPILAMAZ: tarayici yok ve konteyner kapaninca kimlik silinir.
   Kalici kullanim icin kendi bilgisayarinizda giris yapin.

B) AI Studio ucretsiz katman API anahtari
   https://aistudio.google.com/apikey -> ucretsiz katman anahtari.
   Faturalandirmasi acik bir Google Cloud / Vertex anahtari KULLANMAYIN.
   Oturum basligindaki bulut ortami menusu -> Edit -> environment variable
   olarak GEMINI_API_KEY ekleyin. Yeni bir oturum bu degeri alir.
   Uyari: ortam degiskeni duz metindir; o ortami kullanan herkes okuyabilir.

Anahtari veya yetkilendirme kodunu asla sohbete ya da git'e yazmayin.
MSG
  exit 3
fi

MODEL=""
OUTFMT="text"
while [ $# -gt 0 ]; do
  case "$1" in
    --json) OUTFMT="json"; shift ;;
    -m|--model) [ $# -ge 2 ] || { echo "gemini-agent: -m bir model adi ister" >&2; exit 2; }
                MODEL="$2"; shift 2 ;;
    --) shift; break ;;
    -*) echo "gemini-agent: bilinmeyen secenek: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done

if [ $# -eq 0 ]; then
  echo "gemini-agent: prompt gerekli. Ornek: tools/gemini-agent.sh \"soru\"" >&2
  exit 2
fi
PROMPT="$*"

ARGS=(--skip-trust --approval-mode plan -o "$OUTFMT")
[ -n "$MODEL" ] && ARGS+=(-m "$MODEL")

GEMINI_CLI_TRUST_WORKSPACE=true exec gemini "${ARGS[@]}" -p "$PROMPT"
