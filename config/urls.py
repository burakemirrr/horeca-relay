from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, HttpResponseNotFound
from django.urls import include, path

from relay import pwa_rpc, pwa_views, r2_backup_views
from relay.views import health_view


def pwa_spa_index(request):
    idx = Path(settings.BASE_DIR) / "pwa_dist" / "index.html"
    if idx.exists():
        return FileResponse(open(idx, "rb"), content_type="text/html; charset=utf-8")
    return HttpResponseNotFound("SKYWOLF HORECA PWA build not found.")


urlpatterns = [
    path("", pwa_spa_index, name="pwa-index"),
    path("health", health_view, name="health"),
    path("health/", health_view, name="health-slash"),
    path("admin/", admin.site.urls),
    path("api/relay/", include("relay.urls")),
    path("api/v1/horeca/backup/init-upload", r2_backup_views.backup_init_upload_view, name="r2-backup-init-upload"),
    path("api/v1/horeca/backup/confirm", r2_backup_views.backup_confirm_view, name="r2-backup-confirm"),
    path("api/v1/horeca/backup/list", r2_backup_views.backup_list_view, name="r2-backup-list"),
    path("api/v1/horeca/backup/health", r2_backup_views.backup_health_view, name="r2-backup-health"),
    path("api/v1/horeca/backup/init-download", r2_backup_views.backup_init_download_view, name="r2-backup-init-download"),
    path("api/v1/horeca/backup/<str:backup_id>", r2_backup_views.backup_delete_view, name="r2-backup-delete"),
    path("api/pwa/rpc", pwa_rpc.pwa_rpc_view, name="pwa-rpc"),
    path("api/pwa/login", pwa_views.pwa_login_view, name="pwa-login"),
    path("api/pwa/overview", pwa_views.pwa_overview_view, name="pwa-overview"),
    path("api/pwa/stocks", pwa_views.pwa_stocks_view, name="pwa-stocks"),
    path("api/pwa/customers", pwa_views.pwa_customers_view, name="pwa-customers"),
    path("api/pwa/finance", pwa_views.pwa_finance_view, name="pwa-finance"),
    path("api/pwa/invoices", pwa_views.pwa_invoices_view, name="pwa-invoices"),
    path("api/pwa/op", pwa_views.pwa_submit_op_view, name="pwa-op"),
]
