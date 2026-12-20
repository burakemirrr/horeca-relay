import json
from datetime import timedelta
from pathlib import Path

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .license_verify import hash_license_key, verify_skywolf_license
from .models import RelayDevice, RelayOperation, RelayTenant, generate_random_pin


def _client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def _json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return {}


def _save_host_version(tenant_id: int, version: str):
    v = (version or "").strip().lstrip("vV")[:32]
    if v:
        cache.set(f"relay_host_ver:{tenant_id}", v, timeout=86400 * 7)


def get_host_version(tenant_id: int) -> str:
    return str(cache.get(f"relay_host_ver:{tenant_id}") or "").strip()


def _parse_ver_tuple(v: str) -> tuple[int, ...]:
    parts = []
    for p in (v or "").strip().lstrip("vV").split("."):
        try:
            parts.append(int(p))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_host_outdated(tenant_id: int) -> tuple[bool, str, str]:
    srv = getattr(settings, "RELAY_APP_VERSION", "1.0.0")
    hst = get_host_version(tenant_id)
    if not hst:
        return False, "", srv
    return _parse_ver_tuple(hst) < _parse_ver_tuple(srv), hst, srv


def _auth_host(request):
    token = request.headers.get("X-Relay-Host-Token", "").strip()
    if not token:
        return None
    return RelayTenant.objects.filter(host_token=token, is_active=True).first()


def _auth_client(request):
    token = request.headers.get("X-Relay-Client-Token", "").strip()
    if not token:
        return None
    return (
        RelayDevice.objects.select_related("tenant")
        .filter(client_token=token, revoked=False, tenant__is_active=True)
        .first()
    )


@require_GET
def health_view(request):
    return JsonResponse(
        {
            "ok": True,
            "status": "ok",
            "service": "skywolf-horeca-cloud-relay",
            "app_code": getattr(settings, "SKYWOLF_APP_CODE", "skywolf-horeca"),
            "version": getattr(settings, "RELAY_APP_VERSION", "1.0.1"),
        }
    )


@csrf_exempt
@require_POST
def host_register_view(request):
    body = _json_body(request)
    license_key = str(body.get("license_key", "")).strip()
    hwid = str(body.get("hwid", "")).strip()
    app_code = str(body.get("app_code", getattr(settings, "SKYWOLF_APP_CODE", "skywolf-horeca"))).strip()
    company_name = str(body.get("company_name", "SKYWOLF HORECA")).strip()[:255] or "SKYWOLF HORECA"
    computer_name = str(body.get("computer_name", "")).strip()[:128]

    ok, msg = verify_skywolf_license(license_key, hwid, computer_name, app_code)
    if not ok:
        return JsonResponse({"ok": False, "error": msg}, status=403)

    key_hash = hash_license_key(license_key) if license_key else hash_license_key(hwid or "LOCAL")
    tenant, created = RelayTenant.objects.get_or_create(
        license_key_hash=key_hash,
        hwid=hwid or "UNKNOWN",
        defaults={
            "company_name": company_name,
            "computer_name": computer_name,
            "host_last_seen": timezone.now(),
        },
    )
    if not created:
        tenant.company_name = company_name
        tenant.computer_name = computer_name
        tenant.host_last_seen = timezone.now()
        tenant.is_active = True
        tenant.save(update_fields=["company_name", "computer_name", "host_last_seen", "is_active", "updated_at"])

    _save_host_version(tenant.id, str(body.get("app_version", "")))
    return JsonResponse(
        {
            "ok": True,
            "business_code": tenant.business_code,
            "pin_code": tenant.pin_code,
            "host_token": tenant.host_token,
            "db_revision": tenant.db_revision,
            "message": "Bulut Relay kaydı aktif.",
        }
    )


@csrf_exempt
@require_POST
def host_rotate_pin_view(request):
    tenant = _auth_host(request)
    if not tenant:
        return JsonResponse({"ok": False, "error": "Yetkisiz ana bilgisayar oturumu."}, status=401)
    _save_host_version(tenant.id, request.headers.get("X-App-Version", ""))
    body = _json_body(request)
    revoke_devices = bool(body.get("revoke_devices", False))
    tenant.pin_code = generate_random_pin()
    tenant.host_last_seen = timezone.now()
    tenant.save(update_fields=["pin_code", "host_last_seen", "updated_at"])
    if revoke_devices:
        tenant.devices.update(revoked=True)
    return JsonResponse({"ok": True, "business_code": tenant.business_code, "pin_code": tenant.pin_code})


@csrf_exempt
@require_POST
def host_snapshot_upload_view(request):
    tenant = _auth_host(request)
    if not tenant:
        return JsonResponse({"ok": False, "error": "Yetkisiz ana bilgisayar oturumu."}, status=401)
    _save_host_version(tenant.id, request.headers.get("X-App-Version", ""))

    raw = request.body or b""
    max_bytes = getattr(settings, "RELAY_MAX_SNAPSHOT_BYTES", 64 * 1024 * 1024)
    if len(raw) > max_bytes:
        return JsonResponse({"ok": False, "error": "Anlık görüntü boyutu üst sınırı aşıyor."}, status=413)
    if len(raw) < 100 or not raw.startswith(b"SQLite format 3\x00"):
        return JsonResponse({"ok": False, "error": "Geçersiz SQLite veritabanı anlık görüntüsü."}, status=400)

    snap_dir: Path = settings.RELAY_SNAPSHOT_DIR
    snap_dir.mkdir(parents=True, exist_ok=True)
    filename = f"tenant_{tenant.id}.db"
    tmp_path = snap_dir / f"tenant_{tenant.id}.tmp"
    final_path = snap_dir / filename
    tmp_path.write_bytes(raw)
    tmp_path.replace(final_path)

    with transaction.atomic():
        t = RelayTenant.objects.select_for_update().get(id=tenant.id)
        t.db_revision += 1
        t.snapshot_filename = filename
        t.snapshot_size = len(raw)
        t.snapshot_updated_at = timezone.now()
        t.host_last_seen = timezone.now()
        t.save(
            update_fields=[
                "db_revision",
                "snapshot_filename",
                "snapshot_size",
                "snapshot_updated_at",
                "host_last_seen",
                "updated_at",
            ]
        )
        new_rev = t.db_revision

    return JsonResponse({"ok": True, "db_revision": new_rev, "snapshot_size": len(raw)})


@require_GET
def host_poll_ops_view(request):
    tenant = _auth_host(request)
    if not tenant:
        return JsonResponse({"ok": False, "error": "Yetkisiz ana bilgisayar oturumu."}, status=401)
    _save_host_version(tenant.id, request.headers.get("X-App-Version", ""))

    RelayTenant.objects.filter(id=tenant.id).update(host_last_seen=timezone.now())
    cutoff = timezone.now() - timedelta(seconds=30)
    connected_clients = tenant.devices.filter(revoked=False, last_seen__gte=cutoff).count()
    ops = RelayOperation.objects.filter(
        tenant=tenant,
        status=RelayOperation.STATUS_QUEUED,
    ).order_by("id")[:50]

    return JsonResponse(
        {
            "ok": True,
            "db_revision": tenant.db_revision,
            "connected_clients": connected_clients,
            "operations": [
                {
                    "id": o.id,
                    "op_id": o.op_id,
                    "device_id": o.device_id,
                    "user_name": o.user_name,
                    "command": o.command,
                    "payload_json": o.payload_json,
                    "created_at": o.created_at.isoformat(),
                }
                for o in ops
            ],
        }
    )


@csrf_exempt
@require_POST
def host_ack_op_view(request):
    tenant = _auth_host(request)
    if not tenant:
        return JsonResponse({"ok": False, "error": "Yetkisiz ana bilgisayar oturumu."}, status=401)
    _save_host_version(tenant.id, request.headers.get("X-App-Version", ""))

    body = _json_body(request)
    op_id = str(body.get("op_id", "")).strip()
    ok = bool(body.get("ok", True))
    message = str(body.get("message", ""))[:500]
    if not op_id:
        return JsonResponse({"ok": False, "error": "op_id gerekli."}, status=400)

    updated = RelayOperation.objects.filter(tenant=tenant, op_id=op_id).update(
        status=RelayOperation.STATUS_APPLIED if ok else RelayOperation.STATUS_REJECTED,
        result_message=message,
        applied_at=timezone.now(),
    )
    RelayTenant.objects.filter(id=tenant.id).update(host_last_seen=timezone.now())
    return JsonResponse({"ok": True, "updated": updated})


@csrf_exempt
@require_POST
def client_pair_view(request):
    ip = _client_ip(request)
    rl_key = f"relay_pair_fail:{ip}"
    fails = int(cache.get(rl_key, 0) or 0)
    if fails >= 10:
        return JsonResponse(
            {"ok": False, "error": "Çok fazla hatalı deneme yapıldı. Lütfen 10 dakika sonra tekrar deneyin."},
            status=429,
        )

    body = _json_body(request)
    business_code = str(body.get("business_code", "")).strip().upper()
    pin = str(body.get("pin", "")).strip()
    device_id = str(body.get("device_id", "")).strip()[:128] or f"dev-{ip}"
    device_name = str(body.get("device_name", "Terminal")).strip()[:128] or "Terminal"

    tenant = RelayTenant.objects.filter(business_code=business_code, is_active=True).first()
    if not tenant or tenant.pin_code != pin:
        cache.set(rl_key, fails + 1, timeout=600)
        return JsonResponse({"ok": False, "error": "İşletme kimlik numarası veya PIN kodu hatalı."}, status=401)

    cache.delete(rl_key)
    device, created = RelayDevice.objects.get_or_create(
        tenant=tenant,
        device_id=device_id,
        defaults={"device_name": device_name, "revoked": False},
    )
    if not created:
        device.device_name = device_name
        device.revoked = False
        device.save(update_fields=["device_name", "revoked", "last_seen"])

    queued_count = tenant.operations.filter(status=RelayOperation.STATUS_QUEUED).count()
    return JsonResponse(
        {
            "ok": True,
            "client_token": device.client_token,
            "business_code": tenant.business_code,
            "company_name": tenant.company_name,
            "host_online": tenant.is_host_online,
            "db_revision": tenant.db_revision,
            "queued_count": queued_count,
            "message": f"{tenant.company_name} bulut eşleştirmesi başarılı.",
        }
    )


@require_GET
def client_status_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Cihaz eşleştirmesi geçersiz veya iptal edilmiş."}, status=401)

    RelayDevice.objects.filter(id=device.id).update(last_seen=timezone.now())
    tenant = device.tenant
    queued_count = tenant.operations.filter(status=RelayOperation.STATUS_QUEUED).count()
    recent = tenant.operations.filter(device_id=device.device_id).order_by("-id")[:10]
    _save_host_version(tenant.id, str(body.get("app_version", "")))
    return JsonResponse(
        {
            "ok": True,
            "business_code": tenant.business_code,
            "company_name": tenant.company_name,
            "host_online": tenant.is_host_online,
            "db_revision": tenant.db_revision,
            "queued_count": queued_count,
            "recent_ops": [
                {
                    "op_id": o.op_id,
                    "command": o.command,
                    "status": o.status,
                    "result_message": o.result_message,
                }
                for o in recent
            ],
        }
    )


@require_GET
def client_snapshot_download_view(request):
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Cihaz eşleştirmesi geçersiz."}, status=401)

    tenant = device.tenant
    if not tenant.snapshot_filename:
        return JsonResponse({"ok": False, "error": "Ana bilgisayar henüz ilk veritabanını yüklemedi."}, status=404)

    snap_path = settings.RELAY_SNAPSHOT_DIR / tenant.snapshot_filename
    if not snap_path.exists():
        return JsonResponse({"ok": False, "error": "Anlık görüntü dosyası bulunamadı."}, status=404)

    resp = FileResponse(open(snap_path, "rb"), content_type="application/octet-stream")
    resp["X-Db-Revision"] = str(tenant.db_revision)
    resp["X-Host-Online"] = "1" if tenant.is_host_online else "0"
    return resp


@csrf_exempt
@require_POST
def client_submit_op_view(request):
    """
    Idempotent operation queue endpoint (works for POS, Muhasebe, Depo, Cari, Fatura).
    Duplicate op_id submissions for the same tenant are safely ignored (0 duplicate records).
    """
    device = _auth_client(request)
    if not device:
        return JsonResponse({"ok": False, "error": "Cihaz eşleştirmesi geçersiz."}, status=401)

    body = _json_body(request)
    op_id = str(body.get("op_id", "")).strip()[:64]
    command = str(body.get("command", "")).strip()[:128]
    payload_raw = body.get("payload_json")
    if payload_raw is None:
        payload_json = json.dumps(body.get("payload") or {}, ensure_ascii=False)
    else:
        payload_json = str(payload_raw)
    user_name = str(body.get("user_name", "")).strip()[:128]

    if not op_id or not command:
        return JsonResponse({"ok": False, "error": "op_id ve command alanları zorunludur."}, status=400)

    tenant = device.tenant
    existing = RelayOperation.objects.filter(tenant=tenant, op_id=op_id).first()
    if existing:
        return JsonResponse(
            {
                "ok": True,
                "duplicate": True,
                "op_id": existing.op_id,
                "status": existing.status,
                "host_online": tenant.is_host_online,
                "message": "Bu işlem daha önce kuyruğa alınmış (çift kayıt engellendi).",
            }
        )

    # Spam guard: if an identical command+payload is ALREADY waiting in QUEUED state, do not duplicate!
    queued_dup = RelayOperation.objects.filter(
        tenant=tenant,
        command=command,
        payload_json=payload_json,
        status=RelayOperation.STATUS_QUEUED,
    ).first()
    if queued_dup:
        return JsonResponse(
            {
                "ok": True,
                "duplicate": True,
                "op_id": queued_dup.op_id,
                "status": queued_dup.status,
                "host_online": tenant.is_host_online,
                "message": "Bu işlem zaten bulut kuyruğunda bekliyor; Ana Cihaz açılınca otomatik işlenecektir.",
            },
            status=202 if not tenant.is_host_online else 200,
        )

    try:
        op = RelayOperation.objects.create(
            tenant=tenant,
            op_id=op_id,
            device_id=device.device_id,
            user_name=user_name,
            command=command,
            payload_json=payload_json,
            status=RelayOperation.STATUS_QUEUED,
        )
    except IntegrityError:
        return JsonResponse(
            {
                "ok": True,
                "duplicate": True,
                "op_id": op_id,
                "status": RelayOperation.STATUS_QUEUED,
                "host_online": tenant.is_host_online,
            }
        )

    # Notify live WebSocket host immediately if connected
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(
                f"relay_host_{tenant.id}",
                {
                    "type": "relay_new_op",
                    "operation": {
                        "id": op.id,
                        "op_id": op.op_id,
                        "device_id": op.device_id,
                        "user_name": op.user_name,
                        "command": op.command,
                        "payload_json": op.payload_json,
                        "created_at": op.created_at.isoformat(),
                    },
                },
            )
    except Exception:
        pass

    host_online = tenant.is_host_online
    return JsonResponse(
        {
            "ok": True,
            "duplicate": False,
            "op_id": op.op_id,
            "status": op.status,
            "host_online": host_online,
            "message": (
                "İşlem ana bilgisayara iletildi."
                if host_online
                else "Ana bilgisayar çevrimdışı — işlem bulut kuyruğuna alındı, bağlantı gelince otomatik işlenecek."
            ),
        },
        status=202 if not host_online else 200,
    )
