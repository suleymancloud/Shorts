"""İnternetteki oyun videolarını bulan sağlayıcı adaptörleri.

Her adaptör aynı arayüzü sunar: `search(query, limit)` aday listesi döndürür, `resolve(c)`
adayın indirilebilir dosyasını (platform izin veriyorsa) doldurur. Lisans kararı `rights.py` içindedir.
"""

from .base import Candidate, ProviderError, ProviderReport  # noqa: F401
from .registry import PROVIDERS, all_providers  # noqa: F401
