"""
SKYWOLF HORECA — Cloudflare R2 S3 Presigned URL Bulut Yedekleme API'si
Endpointler:
  POST   /api/v1/horeca/backup/init-upload
  POST   /api/v1/horeca/backup/confirm
  GET    /api/v1/horeca/backup/list
  POST   /api/v1/horeca/backup/init-download
  DELETE /api/v1/horeca/backup/<backup_id>

Zero-Knowledge: Sunucu asla Master Şifre veya şifresiz veri görmez.
Tüm erişimler X-Skywolf-License-Key + X-Skywolf-Hwid ile doğrulanır ve
tenant_key_hash bazında kesin olarak izole edilir.
"""

import json
import re
import uuid
from datetime import timedelta

import boto3
from botocore.config import Config as BotoConfig
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .license_verify import hash_license_key, verify_skywolf_license
from .models import CloudBackup

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{4,180}$")
MAX_BACKUP_BYTES = 1024 * 1024 * 1024  # 1 GiB


def _json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return {}


def _check_rate_limit(scope: str, tenant_hash: str, limit: int, window_sec: int) -> bool:
    key = f"r2_rl:{scope}:{tenant_hash[:16]}"
    cur = int(cache.get(key, 0) or 0)
    if cur >= limit:
        return False
    cache.set(key, cur + 1, timeout=window_sec)
    return True


def _authenticate_license(request):
    lic_key = request.headers.get("X-Skywolf-License-Key", "").strip()
    hwid = request.headers.get("X-Skywolf-Hwid", "").strip()
    app_code = request.headers.get("X-Skywolf-App-Code", getattr(settings, "SKYWOLF_APP_CODE", "skywolf-horeca")).strip()
    if not lic_key or not hwid:
        return None, None, JsonResponse(
            {"success": False, "error": "Eksik lisans anahtarı veya cihaz kimliği."},
            status=401,
        )
    ok, msg = verify_skywolf_license(lic_key, hwid, "HORECA-BACKUP", app_code)
    if not ok:
        return None, None, JsonResponse({"success": False, "error": msg}, status=403)
    return hash_license_key(lic_key), hwid, None


def _get_r2_client():
    account_id = getattr(settings, "R2_ACCOUNT_ID", "").strip()
    access_key = getattr(settings, "R2_ACCESS_KEY_ID", "").strip()
    secret_key = getattr(settings, "R2_SECRET_ACCESS_KEY", "").strip()
    bucket = getattr(settings, "R2_BUCKET_NAME", "").strip()
    if not account_id or not access_key or not secret_key or not bucket:
        return None, None, "Cloudflare R2 ortam değişkenleri (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME) sunucuda tanımlı değil."
    endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"
    try:
        boto_cfg = BotoConfig(
            signature_version="s3v4",
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )
    except TypeError:
        boto_cfg = BotoConfig(signature_version="s3v4")
    client = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=boto_cfg,
    )
    return client, bucket, None


def _serialize_backup(b: CloudBackup) -> dict:
    return {
        "backup_id": b.backup_id,
        "file_name": b.file_name,
        "size_bytes": b.size_bytes,
        "sha256": b.sha256,
        "app_version": b.app_version,
        "schema_version": b.schema_version,
        "created_at_utc": b.created_at_utc.isoformat(),
        "status": b.status,
    }


def _apply_retention(s3, bucket: str, tenant_hash: str):
    """Retention politikası: son N günden eski veya 30 adetten fazla yedekleri temizler."""
    days = int(getattr(settings, "R2_RETENTION_DAYS", 30))
    cutoff = timezone.now() - timedelta(days=days)
    old_qs = CloudBackup.objects.filter(
        tenant_key_hash=tenant_hash,
        status=CloudBackup.STATUS_ACTIVE,
        created_at_utc__lt=cutoff,
    )
    for b in old_qs:
        try:
            s3.delete_object(Bucket=bucket, Key=b.object_key)
        except Exception:
            pass
        b.status = CloudBackup.STATUS_DELETED
        b.save(update_fields=["status"])

    # Maksimum 30 aktif yedek tut
    active_ids = list(
        CloudBackup.objects.filter(
            tenant_key_hash=tenant_hash,
            status=CloudBackup.STATUS_ACTIVE,
        )
        .order_by("-created_at_utc")
        .values_list("id", flat=True)
    )
    if len(active_ids) > 30:
        for b in CloudBackup.objects.filter(id__in=active_ids[30:]):
            try:
                s3.delete_object(Bucket=bucket, Key=b.object_key)
            except Exception:
                pass
            b.status = CloudBackup.STATUS_DELETED
            b.save(update_fields=["status"])


@csrf_exempt
@require_POST
def backup_init_upload_view(request):
    tenant_hash, hwid, err = _authenticate_license(request)
    if err:
        return err
    if not _check_rate_limit("init_upload", tenant_hash, limit=15, window_sec=3600):
        return JsonResponse({"success": False, "error": "Saatlik yedekleme limitine ulaşıldı."}, status=429)

    s3, bucket, r2_err = _get_r2_client()
    if r2_err:
        return JsonResponse({"success": False, "error": r2_err}, status=503)

    body = _json_body(request)
    file_name = str(body.get("file_name", "")).strip()
    size_bytes = int(body.get("encrypted_size_bytes") or 0)
    sha256 = str(body.get("encrypted_sha256", "")).strip().lower()
    app_version = str(body.get("app_version", "1.0.1")).strip()[:32]
    schema_version = int(body.get("schema_version") or 1)

    if not SAFE_FILENAME_RE.match(file_name) or not file_name.endswith(".swenc"):
        return JsonResponse({"success": False, "error": "Geçersiz yedek dosya adı."}, status=400)
    if size_bytes <= 0 or size_bytes > MAX_BACKUP_BYTES:
        return JsonResponse({"success": False, "error": "Geçersiz yedek dosya boyutu."}, status=400)
    if len(sha256) != 64:
        return JsonResponse({"success": False, "error": "Geçersiz SHA-256 özeti."}, status=400)

    now = timezone.now()
    backup_id = uuid.uuid4().hex
    tenant_dir = tenant_hash[:16]
    object_key = f"backups/{tenant_dir}/{now.strftime('%Y')}/{now.strftime('%m')}/{file_name}"
    expires = int(getattr(settings, "R2_PRESIGNED_EXPIRES_SEC", 300))

    try:
        upload_url = s3.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": bucket,
                "Key": object_key,
                "ContentType": "application/octet-stream",
            },
            ExpiresIn=expires,
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": f"Presigned yükleme URL'si üretilemedi: {exc}"}, status=502)

    CloudBackup.objects.create(
        backup_id=backup_id,
        tenant_key_hash=tenant_hash,
        hwid=hwid,
        object_key=object_key,
        file_name=file_name,
        size_bytes=size_bytes,
        sha256=sha256,
        app_version=app_version,
        schema_version=schema_version,
        status=CloudBackup.STATUS_PENDING,
    )

    return JsonResponse(
        {
            "success": True,
            "data": {
                "backup_id": backup_id,
                "upload_url": upload_url,
                "expires_in_seconds": expires,
            },
        }
    )


@csrf_exempt
@require_POST
def backup_confirm_view(request):
    tenant_hash, _hwid, err = _authenticate_license(request)
    if err:
        return err

    s3, bucket, r2_err = _get_r2_client()
    if r2_err:
        return JsonResponse({"success": False, "error": r2_err}, status=503)

    body = _json_body(request)
    backup_id = str(body.get("backup_id", "")).strip()
    sha256 = str(body.get("encrypted_sha256", "")).strip().lower()
    size_bytes = int(body.get("encrypted_size_bytes") or 0)

    rec = CloudBackup.objects.filter(
        backup_id=backup_id,
        tenant_key_hash=tenant_hash,
    ).first()
    if not rec:
        return JsonResponse({"success": False, "error": "Yedek kaydı bulunamadı."}, status=404)

    try:
        head = s3.head_object(Bucket=bucket, Key=rec.object_key)
        actual_size = int(head.get("ContentLength") or 0)
        if actual_size <= 0:
            return JsonResponse({"success": False, "error": "R2 üzerindeki dosya boş."}, status=400)
        rec.size_bytes = actual_size
    except Exception:
        return JsonResponse({"success": False, "error": "Yedek dosyası R2 depolamada doğrulanamadı."}, status=400)

    if sha256 and len(sha256) == 64:
        rec.sha256 = sha256
    if size_bytes > 0 and rec.size_bytes == 0:
        rec.size_bytes = size_bytes
    rec.status = CloudBackup.STATUS_ACTIVE
    rec.save(update_fields=["size_bytes", "sha256", "status"])

    _apply_retention(s3, bucket, tenant_hash)
    return JsonResponse({"success": True, "data": _serialize_backup(rec)})


@require_GET
def backup_list_view(request):
    tenant_hash, _hwid, err = _authenticate_license(request)
    if err:
        return err
    if not _check_rate_limit("list", tenant_hash, limit=60, window_sec=60):
        return JsonResponse({"success": False, "error": "Çok fazla listeleme isteği."}, status=429)

    qs = CloudBackup.objects.filter(
        tenant_key_hash=tenant_hash,
        status=CloudBackup.STATUS_ACTIVE,
    ).order_by("-created_at_utc")[:50]
    return JsonResponse({"success": True, "data": [_serialize_backup(b) for b in qs]})


@csrf_exempt
@require_POST
def backup_init_download_view(request):
    tenant_hash, _hwid, err = _authenticate_license(request)
    if err:
        return err
    if not _check_rate_limit("init_download", tenant_hash, limit=25, window_sec=3600):
        return JsonResponse({"success": False, "error": "Saatlik indirme limitine ulaşıldı."}, status=429)

    s3, bucket, r2_err = _get_r2_client()
    if r2_err:
        return JsonResponse({"success": False, "error": r2_err}, status=503)

    body = _json_body(request)
    backup_id = str(body.get("backup_id", "")).strip()
    rec = CloudBackup.objects.filter(
        backup_id=backup_id,
        tenant_key_hash=tenant_hash,
        status=CloudBackup.STATUS_ACTIVE,
    ).first()
    if not rec:
        return JsonResponse({"success": False, "error": "İstenen bulut yedeği bulunamadı."}, status=404)

    expires = int(getattr(settings, "R2_PRESIGNED_EXPIRES_SEC", 300))
    try:
        download_url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": rec.object_key},
            ExpiresIn=expires,
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": f"Presigned indirme URL'si üretilemedi: {exc}"}, status=502)

    return JsonResponse(
        {
            "success": True,
            "data": {
                "backup_id": rec.backup_id,
                "download_url": download_url,
                "sha256": rec.sha256,
                "size_bytes": rec.size_bytes,
            },
        }
    )


@csrf_exempt
@require_http_methods(["DELETE"])
def backup_delete_view(request, backup_id: str):
    tenant_hash, _hwid, err = _authenticate_license(request)
    if err:
        return err

    s3, bucket, r2_err = _get_r2_client()
    if r2_err:
        return JsonResponse({"success": False, "error": r2_err}, status=503)

    rec = CloudBackup.objects.filter(
        backup_id=backup_id.strip(),
        tenant_key_hash=tenant_hash,
        status=CloudBackup.STATUS_ACTIVE,
    ).first()
    if not rec:
        return JsonResponse({"success": False, "error": "Silinecek yedek bulunamadı."}, status=404)

    try:
        s3.delete_object(Bucket=bucket, Key=rec.object_key)
    except Exception:
        pass
    rec.status = CloudBackup.STATUS_DELETED
    rec.save(update_fields=["status"])
    return JsonResponse({"success": True, "data": {"deleted": True, "backup_id": rec.backup_id}})


@require_GET
def backup_health_view(request):
    """5 adımlı Cloudflare R2 bağlantı ve izin (Config / List / Put / Delete / Presign) teşhis ucu."""
    import time

    tenant_hash, _hwid, err = _authenticate_license(request)
    if err:
        return err

    steps = {
        "config_valid": False,
        "list_access": False,
        "write_access": False,
        "delete_access": False,
        "presign_ready": False,
    }

    s3, bucket, r2_err = _get_r2_client()
    if r2_err:
        return JsonResponse(
            {
                "success": True,
                "data": {
                    "success": False,
                    "bucket": bucket or "",
                    "existing_object_count": 0,
                    "latency_ms": 0,
                    "steps": steps,
                    "error_code": "CONFIG_INVALID",
                    "message": r2_err,
                },
            }
        )

    steps["config_valid"] = True
    t0 = time.monotonic()
    try:
        listed = s3.list_objects_v2(Bucket=bucket, MaxKeys=1000)
        latency_ms = int((time.monotonic() - t0) * 1000)
        existing_count = len(listed.get("Contents") or [])
        steps["list_access"] = True
    except Exception as exc:
        return JsonResponse(
            {
                "success": True,
                "data": {
                    "success": False,
                    "bucket": bucket,
                    "existing_object_count": 0,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "steps": steps,
                    "error_code": "LIST_FAILED",
                    "message": f"Bucket listeleme başarısız: {exc}",
                },
            }
        )

    test_key = f"__healthcheck/skywolf_r2_test_{int(time.time())}.txt"
    try:
        s3.put_object(Bucket=bucket, Key=test_key, Body=b"Skywolf R2 Test OK", ContentType="text/plain")
        steps["write_access"] = True
    except Exception as exc:
        return JsonResponse(
            {
                "success": True,
                "data": {
                    "success": False,
                    "bucket": bucket,
                    "existing_object_count": existing_count,
                    "latency_ms": latency_ms,
                    "steps": steps,
                    "error_code": "WRITE_FAILED",
                    "message": f"Yazma testi başarısız: {exc}",
                },
            }
        )

    try:
        s3.delete_object(Bucket=bucket, Key=test_key)
        steps["delete_access"] = True
    except Exception as exc:
        return JsonResponse(
            {
                "success": True,
                "data": {
                    "success": False,
                    "bucket": bucket,
                    "existing_object_count": existing_count,
                    "latency_ms": latency_ms,
                    "steps": steps,
                    "error_code": "DELETE_FAILED",
                    "message": f"Silme testi başarısız: {exc}",
                },
            }
        )

    try:
        expires = int(getattr(settings, "R2_PRESIGNED_EXPIRES_SEC", 300))
        g_url = s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": test_key}, ExpiresIn=expires)
        p_url = s3.generate_presigned_url("put_object", Params={"Bucket": bucket, "Key": test_key}, ExpiresIn=expires)
        steps["presign_ready"] = bool(g_url.startswith("https://") and p_url.startswith("https://"))
    except Exception as exc:
        return JsonResponse(
            {
                "success": True,
                "data": {
                    "success": False,
                    "bucket": bucket,
                    "existing_object_count": existing_count,
                    "latency_ms": latency_ms,
                    "steps": steps,
                    "error_code": "PRESIGN_FAILED",
                    "message": f"Presigned URL testi başarısız: {exc}",
                },
            }
        )

    return JsonResponse(
        {
            "success": True,
            "data": {
                "success": True,
                "bucket": bucket,
                "existing_object_count": existing_count,
                "latency_ms": latency_ms,
                "steps": steps,
                "error_code": None,
                "message": "Cloudflare R2 bağlantısı ve tüm izinler (Okuma/Yazma/Silme/Presign) başarıyla doğrulandı.",
            },
        }
    )
