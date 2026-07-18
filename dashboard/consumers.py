import json
import hashlib
import logging

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async

logger = logging.getLogger(__name__)

QUEUE_GROUP = "doctor_queue"


class DoctorQueueConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = await self._authenticate()
        if not user:
            await self.close(code=4003)
            return
        self.platform_user = user
        await self.channel_layer.group_add(QUEUE_GROUP, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        await self.channel_layer.group_discard(QUEUE_GROUP, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        pass  # doctors only listen; they don't send over WS

    # Called by channel layer when type="queue.update" is sent to the group
    async def queue_update(self, event):
        await self.send(text_data=json.dumps({
            "queue_count": event["queue_count"],
            "active_session_id": event.get("active_session_id"),
        }))

    # ------------------------------------------------------------------
    # Auth helpers
    # ------------------------------------------------------------------

    async def _authenticate(self):
        token = self._get_cookie("platform_session")
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        session = self.scope.get("session", {})
        user_id = session.get(f"platform_user_{token_hash}")
        if not user_id:
            return None
        return await self._fetch_user(user_id)

    def _get_cookie(self, name: str) -> str | None:
        for header, value in self.scope.get("headers", []):
            if header == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    part = part.strip()
                    if part.startswith(f"{name}="):
                        return part[len(name) + 1:]
        return None

    @database_sync_to_async
    def _fetch_user(self, user_id):
        from tenants.models import PlatformUser
        return PlatformUser.objects.filter(id=user_id, is_active=True).first()
