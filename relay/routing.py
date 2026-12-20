from django.urls import re_path

from .consumers import HostRelayConsumer

websocket_urlpatterns = [
    re_path(r"^ws/relay/host/?$", HostRelayConsumer.as_asgi()),
]
