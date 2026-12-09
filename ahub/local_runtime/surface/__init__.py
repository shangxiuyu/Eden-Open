"""Chat/Terminal surface bridge (OSC 7501 + loopback hook receiver + JSONL sync).

Uses lazy attribute loading for `hook_receiver` so pure-stdlib consumers of
`osc7501_parser` or `transcript_sync` do not eagerly import FastAPI/Pydantic.
"""

from .osc7501_parser import (
    APP_TO_RUNTIME_ID,
    Osc7501StreamParser,
    ProgramStatusReport,
    parse_osc7501_payload,
)

_HOOK_EXPORTS = frozenset({
    "PaneStatusRecord",
    "SurfaceStatusStore",
    "create_local_runtime_surface_router",
    "get_surface_status_store",
})


def __getattr__(name: str):
    if name in _HOOK_EXPORTS:
        from . import hook_receiver

        return getattr(hook_receiver, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "APP_TO_RUNTIME_ID",
    "Osc7501StreamParser",
    "PaneStatusRecord",
    "ProgramStatusReport",
    "SurfaceStatusStore",
    "create_local_runtime_surface_router",
    "get_surface_status_store",
    "parse_osc7501_payload",
]
