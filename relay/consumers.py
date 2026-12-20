import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils import timezone

from .models import RelayOperation, RelayTenant


class HostRelayConsumer(AsyncWebsocketConsumer):
    """
    Persistent WebSocket channel for Ana PC (Host).
    URL: wss://erp.kepenal.win/ws/relay/host/?business_code=SW-XXXX-XXXX&host_token=...
    Immediately flushes queued offline operations upon connect and pushes live ops in real time.
    """

    async def connect(self):
        qs = self.scope.get("query_string", b"").decode("utf-8")
        params = dict(p.split("=", 1) for p in qs.split("&") if "=" in p)
        self.business_code = params.get("business_code", "").strip().upper()
        self.host_token = params.get("host_token", "").strip()

        tenant = await self._authenticate_host()
        if not tenant:
            await self.close(code=4401)
            return

        self.tenant_id = tenant.id
        self.group_name = f"relay_host_{self.tenant_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        await self._touch_host()
        queued = await self._load_queued_ops()
        await self.send(
            text_data=json.dumps(
                {
                    "type": "connected",
                    "business_code": self.business_code,
                    "queued_count": len(queued),
                    "operations": queued,
                }
            )
        )

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            msg = json.loads(text_data)
        except Exception:
            return

        kind = msg.get("type", "")
        if kind == "ping":
            await self._touch_host()
            await self.send(text_data=json.dumps({"type": "pong"}))
        elif kind == "ack":
            op_id = str(msg.get("op_id", "")).strip()
            ok = bool(msg.get("ok", True))
            note = str(msg.get("message", ""))
            if op_id:
                await self._ack_op(op_id, ok, note)

    async def relay_new_op(self, event):
        await self.send(text_data=json.dumps({"type": "op", "operation": event["operation"]}))

    @database_sync_to_async
    def _authenticate_host(self):
        return RelayTenant.objects.filter(
            business_code=self.business_code,
            host_token=self.host_token,
            is_active=True,
        ).first()

    @database_sync_to_async
    def _touch_host(self):
        RelayTenant.objects.filter(id=self.tenant_id).update(host_last_seen=timezone.now())

    @database_sync_to_async
    def _load_queued_ops(self):
        ops = RelayOperation.objects.filter(
            tenant_id=self.tenant_id,
            status=RelayOperation.STATUS_QUEUED,
        ).order_by("id")[:100]
        return [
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
        ]

    @database_sync_to_async
    def _ack_op(self, op_id: str, ok: bool, note: str):
        RelayOperation.objects.filter(tenant_id=self.tenant_id, op_id=op_id).update(
            status=RelayOperation.STATUS_APPLIED if ok else RelayOperation.STATUS_REJECTED,
            result_message=note[:500],
            applied_at=timezone.now(),
        )
