"""Stable external error contract for authenticated HTTP surfaces."""
from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


ERROR_CODES = {
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
}


def error_payload(status_code: int, detail: Any, request_id: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "detail": detail,
        "error": {"code": ERROR_CODES.get(status_code, "request_failed")},
    }
    if request_id:
        payload["requestId"] = request_id
        payload["error"]["requestId"] = request_id
    return payload


def error_response(
    request: Any,
    status_code: int,
    detail: Any,
) -> JSONResponse:
    request_id = getattr(getattr(request, "state", None), "request_id", None)
    return JSONResponse(
        status_code=status_code,
        content=error_payload(status_code, detail, request_id),
    )
