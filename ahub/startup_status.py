"""Explicit startup component state for readiness and operator diagnostics."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Mapping


_REASON_CODE = re.compile(r"^[a-z0-9][a-z0-9_]*$")


class StartupState(str, Enum):
    PENDING = "pending"
    READY = "ready"
    DEGRADED = "degraded"
    FAILED = "failed"


@dataclass(frozen=True)
class StartupComponent:
    name: str
    required: bool
    state: StartupState = StartupState.PENDING
    reason: str | None = None
    updated_at: datetime | None = None

    def public_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "required": self.required,
            "state": self.state.value,
        }
        if self.reason:
            payload["reason"] = self.reason
        if self.updated_at:
            payload["updatedAt"] = self.updated_at.isoformat()
        return payload


class StartupStatus:
    """Tracks one process startup attempt without exposing raw exceptions."""

    def __init__(self) -> None:
        self._active = False
        self._components: dict[str, StartupComponent] = {}

    @property
    def active(self) -> bool:
        return self._active

    def activate(self, components: Mapping[str, bool]) -> None:
        if not components:
            raise ValueError("startup components are required")
        configured: dict[str, StartupComponent] = {}
        for name, required in components.items():
            normalized = self._validate_name(name)
            configured[normalized] = StartupComponent(
                name=normalized,
                required=bool(required),
            )
        self._components = configured
        self._active = True

    def deactivate(self) -> None:
        self._active = False

    def mark_ready(self, name: str) -> None:
        self._transition(name, StartupState.READY, None)

    def mark_failure(self, name: str, reason: str) -> None:
        component = self._component(name)
        state = StartupState.FAILED if component.required else StartupState.DEGRADED
        self._transition(name, state, self._validate_reason(reason))

    def component(self, name: str) -> StartupComponent:
        return self._component(name)

    def blocking_components(self) -> tuple[StartupComponent, ...]:
        if not self._active:
            return ()
        return tuple(
            component
            for component in self._components.values()
            if component.required and component.state is not StartupState.READY
        )

    def is_ready(self) -> bool:
        return not self.blocking_components()

    def blocking_reason(self) -> str | None:
        blocked = self.blocking_components()
        if not blocked:
            return None
        component = blocked[0]
        reason = component.reason or "not_initialized"
        return f"startup_{component.state.value}:{component.name}:{reason}"

    def public_payload(self) -> dict[str, object]:
        return {
            "active": self._active,
            "ready": self.is_ready(),
            "components": {
                name: component.public_payload()
                for name, component in self._components.items()
            },
        }

    def _transition(
        self,
        name: str,
        state: StartupState,
        reason: str | None,
    ) -> None:
        component = self._component(name)
        self._components[component.name] = replace(
            component,
            state=state,
            reason=reason,
            updated_at=datetime.now(timezone.utc),
        )

    def _component(self, name: str) -> StartupComponent:
        normalized = self._validate_name(name)
        try:
            return self._components[normalized]
        except KeyError as exc:
            raise KeyError(f"unknown startup component: {normalized}") from exc

    @staticmethod
    def _validate_name(name: str) -> str:
        normalized = str(name or "").strip().lower()
        if not _REASON_CODE.fullmatch(normalized):
            raise ValueError("startup component names must be stable snake_case identifiers")
        return normalized

    @staticmethod
    def _validate_reason(reason: str) -> str:
        normalized = str(reason or "").strip().lower()
        if not _REASON_CODE.fullmatch(normalized):
            raise ValueError("startup failure reasons must be stable snake_case identifiers")
        return normalized
