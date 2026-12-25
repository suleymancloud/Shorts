"""YouTube yükleme izni için yenileme anahtarı (refresh token) alır. BİR KEZ, kendi bilgisayarınızda çalıştırın.

Kullanım:
    pip install google-auth-oauthlib
    python scripts/youtube_auth.py client_secret.json

Tarayıcı açılır; videoların yükleneceği YouTube kanalının Google hesabıyla giriş yapıp izin verin.
Sonunda yazdırılan üç değeri GitHub'da Settings > Secrets and variables > Actions altına ekleyin.
Bu değerleri kimseyle paylaşmayın ve repoya commit etmeyin.
"""

import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "client_secret.json"
    flow = InstalledAppFlow.from_client_secrets_file(path, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        sys.exit("Yenileme anahtarı gelmedi. Google hesabınızdaki uygulama iznini kaldırıp tekrar deneyin.")
    info = json.load(open(path, encoding="utf-8"))
    client = info.get("installed") or info.get("web") or {}
    print("\nGitHub Secrets'a ekleyin:\n")
    print(f"YT_CLIENT_ID={client.get('client_id')}")
    print(f"YT_CLIENT_SECRET={client.get('client_secret')}")
    print(f"YT_REFRESH_TOKEN={creds.refresh_token}")


if __name__ == "__main__":
    main()
