"""Tenant-aware WebSocket connection and bounded outbound queues."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Dict, List, Optional

from ahub.principal import LOCAL_TENANT_ID, Principal


class TenantConnectionRegistry:
    def __init__(self, queue_maxsize: int = 100):
        self.queue_maxsize = max(1, int(queue_maxsize))
        self.active_connections: List[Any] = []
        self.queues: Dict[Any, asyncio.Queue] = {}
        self.writer_tasks: Dict[Any, asyncio.Task] = {}
        self.principals: Dict[Any, Principal] = {}
        self._tenant_connections: dict[str, set[Any]] = defaultdict(set)

    async def connect(self, websocket: Any) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)
        queue = asyncio.Queue(maxsize=self.queue_maxsize)
        self.queues[websocket] = queue
        self.writer_tasks[websocket] = asyncio.create_task(self._writer_loop(websocket, queue))

    def disconnect(self, websocket: Any) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        queue = self.queues.pop(websocket, None)
        task = self.writer_tasks.pop(websocket, None)
        principal = self.principals.pop(websocket, None)
        if principal is not None:
            connections = self._tenant_connections.get(principal.tenant_id)
            if connections is not None:
                connections.discard(websocket)
                if not connections:
                    self._tenant_connections.pop(principal.tenant_id, None)
        if task:
            task.cancel()

    def set_principal(self, websocket: Any, principal: Principal) -> None:
        previous = self.principals.get(websocket)
        if previous is not None and previous.tenant_id != principal.tenant_id:
            self._tenant_connections[previous.tenant_id].discard(websocket)
        self.principals[websocket] = principal
        self._tenant_connections[principal.tenant_id].add(websocket)

    def principal_of(self, websocket: Any) -> Optional[Principal]:
        return self.principals.get(websocket)

    def user_id_of(self, websocket: Any) -> Optional[str]:
        principal = self.principal_of(websocket)
        return principal.tenant_id if principal else None

    async def _writer_loop(self, websocket: Any, queue: asyncio.Queue) -> None:
        try:
            while True:
                message = await queue.get()
                try:
                    await websocket.send_json(message)
                except Exception:
                    self.disconnect(websocket)
                    return
                finally:
                    queue.task_done()
        except asyncio.CancelledError:
            pass

    async def send_to(self, websocket: Any, message: dict) -> None:
        self._enqueue(websocket, message)

    async def publish(self, tenant_id: str, message: dict) -> int:
        """Publish a private event only to authenticated connections in tenant."""
        tenant = str(tenant_id or "").strip()
        if not tenant:
            return 0
        delivered = 0
        for connection in list(self._tenant_connections.get(tenant, ())):
            if self._enqueue(connection, message):
                delivered += 1
        return delivered

    async def broadcast(self, message: dict) -> int:
        """Compatibility path for explicitly public/system events only."""
        delivered = 0
        for connection in list(self.active_connections):
            if self._enqueue(connection, message):
                delivered += 1
        return delivered

    async def broadcast_to_room_owner(self, tenant_id: Optional[str], message: dict) -> int:
        target_tenant = str(tenant_id or "").strip() or LOCAL_TENANT_ID
        delivered = await self.publish(target_tenant, message)
        if delivered > 0 or target_tenant == LOCAL_TENANT_ID:
            return delivered
        # Local desktop cross-account fallback: deliver only to authenticated local-default connections,
        # never to unbound connections or other tenants.
        return await self.publish(LOCAL_TENANT_ID, message)

    def _enqueue(self, websocket: Any, message: dict) -> bool:
        queue = self.queues.get(websocket)
        if queue is None:
            return False
        try:
            queue.put_nowait(message)
            return True
        except asyncio.QueueFull:
            self.disconnect(websocket)
            asyncio.create_task(self._close_slow_consumer(websocket))
            return False

    @staticmethod
    async def _close_slow_consumer(websocket: Any) -> None:
        try:
            await websocket.close(code=1013, reason="Client is too slow")
        except Exception:
            pass
