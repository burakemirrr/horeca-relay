from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health_view, name="relay-health"),
    path("host/register", views.host_register_view, name="relay-host-register"),
    path("host/rotate-pin", views.host_rotate_pin_view, name="relay-host-rotate-pin"),
    path("host/snapshot", views.host_snapshot_upload_view, name="relay-host-snapshot"),
    path("host/ops", views.host_poll_ops_view, name="relay-host-ops"),
    path("host/ack", views.host_ack_op_view, name="relay-host-ack"),
    path("client/pair", views.client_pair_view, name="relay-client-pair"),
    path("client/status", views.client_status_view, name="relay-client-status"),
    path("client/snapshot", views.client_snapshot_download_view, name="relay-client-snapshot"),
    path("client/op", views.client_submit_op_view, name="relay-client-op"),
]
