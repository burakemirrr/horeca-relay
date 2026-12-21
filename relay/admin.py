from django.contrib import admin

from .models import CloudBackup, RelayDevice, RelayOperation, RelayTenant

admin.site.site_header = "SKYWOLF HORECA — Relay Yönetimi"
admin.site.site_title = "SKYWOLF HORECA Relay"
admin.site.index_title = "HORECA Bulut Relay Kontrol Paneli"


@admin.register(RelayTenant)
class RelayTenantAdmin(admin.ModelAdmin):
    list_display = ("business_code", "company_name", "computer_name", "db_revision", "is_host_online", "is_active", "host_last_seen")
    search_fields = ("business_code", "company_name", "hwid")
    list_filter = ("is_active",)
    readonly_fields = ("host_token", "license_key_hash", "created_at", "updated_at")


@admin.register(RelayDevice)
class RelayDeviceAdmin(admin.ModelAdmin):
    list_display = ("tenant", "device_name", "device_id", "revoked", "last_seen")
    search_fields = ("device_name", "device_id", "tenant__business_code")
    list_filter = ("revoked",)
    readonly_fields = ("client_token", "created_at", "last_seen")


@admin.register(RelayOperation)
class RelayOperationAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "command", "user_name", "status", "created_at", "applied_at")
    list_filter = ("status", "command")
    search_fields = ("op_id", "command", "user_name", "tenant__business_code")
    readonly_fields = ("created_at", "applied_at")


@admin.register(CloudBackup)
class CloudBackupAdmin(admin.ModelAdmin):
    list_display = ("file_name", "status", "size_bytes", "app_version", "schema_version", "created_at_utc")
    list_filter = ("status", "app_version")
    search_fields = ("backup_id", "file_name", "tenant_key_hash", "hwid")
    readonly_fields = ("backup_id", "tenant_key_hash", "object_key", "sha256", "created_at_utc")
