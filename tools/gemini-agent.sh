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

if [ -z "${GEMINI_API_KEY:-}" ]; then
  cat >&2 <<'MSG'
gemini-agent: GEMINI_API_KEY ayarli degil.

Bu oturumda anahtar, ortamin network secret'i olarak tutulur ve proxy
generativelanguage.googleapis.com'a giden isteklere ekler. Gemini CLI yine de
baslayabilmek icin ortamda bir deger gormek ister; o yuzden yer tutucu verin:

  GEMINI_API_KEY=placeholder tools/gemini-agent.sh "soru"

Anahtar yoksa: https://aistudio.google.com/apikey adresinden UCRETSIZ katman
anahtari alin. Faturalandirmasi acik bir Google Cloud anahtari KULLANMAYIN.
Anahtari asla sohbete veya git'e yazmayin.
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
