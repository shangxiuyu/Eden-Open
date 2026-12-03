"""Best-effort append-only security audit recording.

Audit payloads are normalized and redacted at the service boundary.  Callers
must pass identifiers and structured metadata, never request bodies, tokens, or
credentials.  A failed audit write is surfaced to the process logger without
echoing the event payload, so a logging outage cannot become a data leak.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any, Mapping, Optional

from ahub.persistence import AuditEventRecord, db_manager
from ahub.security import redact_sensitive


logger = logging.getLogger(__name__)


def _safe_metadata(metadata: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    redacted = redact_sensitive(dict(metadata or {}))
    # JSON round-tripping also removes tuples/custom scalar values that could
    # otherwise make the audit transaction fail after redaction.
    try:
        return json.loads(json.dumps(redacted, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return {"value": str(redacted)}


async def record_event(
    *,
    action: str,
    result: str,
    actor_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    request_id: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
) -> Optional[str]:
    """Append one redacted event and return its opaque event id.

    The function deliberately exposes no update/delete operation.  It returns
    ``None`` on persistence failure so security decisions remain authoritative
    in the caller while the failure is observable to operators.
    """
    event_id = str(uuid.uuid4())
    row = AuditEventRecord(
        id=event_id,
        actor_id=str(actor_id) if actor_id is not None else None,
        tenant_id=str(tenant_id) if tenant_id is not None else None,
        action=str(action)[:200],
        resource_type=str(resource_type)[:120] if resource_type is not None else None,
        resource_id=str(resource_id)[:200] if resource_id is not None else None,
        result=str(result)[:80],
        request_id=str(request_id)[:200] if request_id is not None else None,
        metadata_json=_safe_metadata(metadata),
        created_at=datetime.now(),
    )
    try:
        async with db_manager.async_session() as session:
            async with session.begin():
                session.add(row)
        return event_id
    except Exception:
        logger.exception("audit event persistence failed action=%s result=%s", row.action, row.result)
        return None
