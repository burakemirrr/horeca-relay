import hashlib
import uuid

import requests
from django.conf import settings
from django.core.cache import cache


def hash_license_key(license_key: str) -> str:
    return hashlib.sha256(license_key.strip().upper().encode("utf-8")).hexdigest()


def verify_skywolf_license(
    license_key: str,
    hwid: str,
    computer_name: str = "",
    app_code: str = "",
) -> tuple[bool, str]:
    """
    Verifies that the caller holds a valid SkyWolf HORECA license via skywolfecosystem.com.
    If RELAY_REQUIRED_MODULE is set (e.g. BULUT_RELAY), also enforces that module in the license.
    Results are cached briefly (5 min) in Redis to keep registration snappy.
    """
    if not getattr(settings, "RELAY_REQUIRE_LICENSE", True):
        return True, "Lisans kontrolü devre dışı."

    key = (license_key or "").strip()
    hw = (hwid or "").strip()
    resolved_app_code = (app_code or getattr(settings, "SKYWOLF_APP_CODE", "skywolf-horeca")).strip() or "skywolf-horeca"
    if not key or not hw:
        return False, "Bulut Relay yalnızca geçerli lisanslı SkyWolf HORECA müşterileri tarafından kullanılabilir."

    cache_key = f"sw_lic:{resolved_app_code}:{hash_license_key(key)}:{hw}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    base_url = (getattr(settings, "SKYWOLF_LICENSE_API_URL", "") or "https://skywolfecosystem.com").strip().rstrip("/")
    if not base_url or "api.skywolfecosystem.com" in base_url.lower():
        base_url = "https://skywolfecosystem.com"

    candidate_urls = [f"{base_url}/api/v1/license/check"]
    if base_url != "https://skywolfecosystem.com":
        candidate_urls.append("https://skywolfecosystem.com/api/v1/license/check")

    payload = {
        "license_key": key,
        "activate": False,
        "hwid": hw,
        "app_code": resolved_app_code,
        "computer_name": computer_name or "SKYWOLF-HORECA-HOST",
        "os_info": "skywolf-horeca-cloud-relay",
        "app_version": getattr(settings, "RELAY_APP_VERSION", "1.0.1"),
        "nonce": uuid.uuid4().hex,
    }
    data = None
    last_exc = None
    for api_url in candidate_urls:
        try:
            resp = requests.post(api_url, json=payload, timeout=10)
            data = resp.json()
            break
        except Exception as exc:
            last_exc = exc
            continue
    if data is None:
        return False, f"Lisans sunucusuna ulaşılamadı: {last_exc}"

    root = data.get("data") if isinstance(data.get("data"), dict) else data
    valid = bool(root.get("valid") or data.get("valid") or (data.get("success") and root.get("status") == "active"))
    if not valid:
        msg = (
            root.get("message")
            or data.get("message")
            or (data.get("error") or {}).get("message")
            or "Lisans doğrulanamadı veya askıya alınmış."
        )
        return False, str(msg)

    req_mod = getattr(settings, "RELAY_REQUIRED_MODULE", "")
    if req_mod:
        raw_mods = root.get("modules") or []
        norm = {str(m).strip().upper() for m in raw_mods}
        if req_mod not in norm:
            return False, f"Mevcut lisans paketinizde '{req_mod}' (Bulut Relay) modülü aktif değil."

    result = (True, "Lisans doğrulandı.")
    cache.set(cache_key, result, timeout=300)
    return result
