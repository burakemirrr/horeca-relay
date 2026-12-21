import secrets
import string
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


def generate_business_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    p1 = "".join(secrets.choice(alphabet) for _ in range(4))
    p2 = "".join(secrets.choice(alphabet) for _ in range(4))
    return f"SW-{p1}-{p2}"


def generate_random_pin() -> str:
    return "".join(secrets.choice(string.digits) for _ in range(6))


def generate_token() -> str:
    return secrets.token_hex(32)


class RelayTenant(models.Model):
    business_code = models.CharField(max_length=24, unique=True, default=generate_business_code, db_index=True)
    pin_code = models.CharField(max_length=16, default=generate_random_pin)
    host_token = models.CharField(max_length=64, unique=True, default=generate_token, db_index=True)
    license_key_hash = models.CharField(max_length=64, db_index=True)
    hwid = models.CharField(max_length=128, db_index=True)
    company_name = models.CharField(max_length=255, default="SKYWOLF MAJORSHELL")
    computer_name = models.CharField(max_length=128, blank=True, default="")
    db_revision = models.BigIntegerField(default=0)
    host_last_seen = models.DateTimeField(null=True, blank=True)
    snapshot_filename = models.CharField(max_length=255, blank=True, default="")
    snapshot_size = models.BigIntegerField(default=0)
    snapshot_updated_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "İşletme (Relay Odası)"
        verbose_name_plural = "İşletmeler (Relay Odaları)"
        constraints = [
            models.UniqueConstraint(fields=["license_key_hash", "hwid"], name="uniq_tenant_license_hwid")
        ]

    def __str__(self) -> str:
        return f"{self.business_code} — {self.company_name}"

    @property
    def is_host_online(self) -> bool:
        if not self.host_last_seen:
            return False
        ttl = getattr(settings, "RELAY_HOST_ONLINE_TTL_SEC", 15)
        return timezone.now() - self.host_last_seen <= timedelta(seconds=ttl)


class RelayDevice(models.Model):
    tenant = models.ForeignKey(RelayTenant, on_delete=models.CASCADE, related_name="devices")
    device_id = models.CharField(max_length=128, db_index=True)
    device_name = models.CharField(max_length=128, blank=True, default="Terminal")
    client_token = models.CharField(max_length=64, unique=True, default=generate_token, db_index=True)
    last_seen = models.DateTimeField(auto_now=True)
    revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Eşleştirilmiş Cihaz"
        verbose_name_plural = "Eşleştirilmiş Cihazlar"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "device_id"], name="uniq_tenant_device")
        ]

    def __str__(self) -> str:
        return f"{self.device_name} ({self.device_id[:8]}) → {self.tenant.business_code}"


class RelayOperation(models.Model):
    STATUS_QUEUED = "QUEUED"
    STATUS_APPLIED = "APPLIED"
    STATUS_REJECTED = "REJECTED"
    STATUS_CHOICES = [
        (STATUS_QUEUED, "Kuyrukta (Ana PC bekleniyor)"),
        (STATUS_APPLIED, "Ana PC'ye işlendi"),
        (STATUS_REJECTED, "Reddedildi / Çakışma"),
    ]

    tenant = models.ForeignKey(RelayTenant, on_delete=models.CASCADE, related_name="operations")
    op_id = models.CharField(max_length=64, db_index=True)
    device_id = models.CharField(max_length=128, blank=True, default="")
    user_name = models.CharField(max_length=128, blank=True, default="")
    command = models.CharField(max_length=128)
    payload_json = models.TextField(default="{}")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_QUEUED, db_index=True)
    result_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Bulut İşlem Kuyruğu"
        verbose_name_plural = "Bulut İşlem Kuyruğu"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "op_id"], name="uniq_tenant_op_id")
        ]

    def __str__(self) -> str:
        return f"[{self.status}] {self.command} ({self.op_id[:8]})"


class CloudBackup(models.Model):
    STATUS_PENDING = "PENDING"
    STATUS_ACTIVE = "ACTIVE"
    STATUS_DELETED = "DELETED"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Yükleniyor"),
        (STATUS_ACTIVE, "Aktif"),
        (STATUS_DELETED, "Silindi"),
    ]

    backup_id = models.CharField(max_length=64, unique=True, db_index=True)
    tenant_key_hash = models.CharField(max_length=64, db_index=True)
    hwid = models.CharField(max_length=128, blank=True, default="")
    object_key = models.CharField(max_length=512)
    file_name = models.CharField(max_length=255)
    size_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    app_version = models.CharField(max_length=32, default="1.0.1")
    schema_version = models.IntegerField(default=1)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    created_at_utc = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Bulut Yedeği (R2)"
        verbose_name_plural = "Bulut Yedekleri (R2)"
        ordering = ["-created_at_utc"]

    def __str__(self) -> str:
        return f"{self.file_name} [{self.status}] ({self.tenant_key_hash[:8]})"
