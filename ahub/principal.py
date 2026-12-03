"""Immutable authenticated identity shared by HTTP, WebSocket and jobs."""
from __future__ import annotations

import contextvars
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Iterator, Mapping


LOCAL_TENANT_ID = "local-default"
SYSTEM_TENANT_ID = "system"
USER_SCOPES = frozenset({"account:self", "chat:connect", "tenant:read", "tenant:write"})
LOCAL_SCOPES = frozenset({*USER_SCOPES, "local:process", "local:terminal", "local:filesystem"})
SYSTEM_SCOPES = frozenset({
    "agent-mail:dispatch",
    "events:publish",
    "maintenance:read",
    "maintenance:write",
})
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class PrincipalKind(str, Enum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"
    LOCAL = "local"


@dataclass(frozen=True)
class Principal:
    subject_id: str
    tenant_id: str
    kind: PrincipalKind
    authentication_id: str
    scopes: frozenset[str]
    request_id: str

    def __post_init__(self) -> None:
        for name in ("subject_id", "tenant_id", "authentication_id", "request_id"):
            if not str(getattr(self, name, "")).strip():
                raise ValueError(f"Principal {name} must not be empty")
        object.__setattr__(self, "kind", PrincipalKind(self.kind))
        object.__setattr__(self, "scopes", frozenset(self.scopes))

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes


active_principal: contextvars.ContextVar[Principal | None] = contextvars.ContextVar(
    "active_principal", default=None
)


def request_id(value: str | None = None) -> str:
    selected = str(value or "").strip()
    return selected if _REQUEST_ID_RE.fullmatch(selected) else str(uuid.uuid4())


def user_principal(
    user: str | Mapping[str, object],
    *,
    authentication_id: str,
    request_id_value: str | None = None,
) -> Principal:
    subject_id = str(user.get("id") if isinstance(user, Mapping) else user)
    return Principal(
        subject_id=subject_id,
        tenant_id=subject_id,
        kind=PrincipalKind.USER,
        authentication_id=authentication_id,
        scopes=USER_SCOPES,
        request_id=request_id(request_id_value),
    )


def local_principal(*, request_id_value: str | None = None) -> Principal:
    return Principal(
        subject_id=LOCAL_TENANT_ID,
        tenant_id=LOCAL_TENANT_ID,
        kind=PrincipalKind.LOCAL,
        authentication_id="local-runtime",
        scopes=LOCAL_SCOPES,
        request_id=request_id(request_id_value),
    )


def agent_principal(
    agent_id: str,
    tenant_id: str,
    *,
    authentication_id: str,
    scopes: Iterable[str],
    request_id_value: str | None = None,
) -> Principal:
    return Principal(
        subject_id=agent_id,
        tenant_id=tenant_id,
        kind=PrincipalKind.AGENT,
        authentication_id=authentication_id,
        scopes=frozenset(scopes),
        request_id=request_id(request_id_value),
    )


def system_principal(
    subject_id: str,
    *,
    scopes: Iterable[str],
    tenant_id: str = SYSTEM_TENANT_ID,
    authentication_id: str = "internal",
    request_id_value: str | None = None,
) -> Principal:
    selected_scopes = frozenset(scopes)
    unsupported = selected_scopes - SYSTEM_SCOPES
    if unsupported:
        raise ValueError(f"Unsupported system principal scopes: {sorted(unsupported)}")
    return Principal(
        subject_id=subject_id,
        tenant_id=tenant_id,
        kind=PrincipalKind.SYSTEM,
        authentication_id=authentication_id,
        scopes=selected_scopes,
        request_id=request_id(request_id_value),
    )


@contextmanager
def principal_context(principal: Principal) -> Iterator[Principal]:
    token = active_principal.set(principal)
    try:
        yield principal
    finally:
        active_principal.reset(token)
