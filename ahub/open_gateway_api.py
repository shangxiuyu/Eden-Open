"""Eden Open Gateway HTTP API for Mini-Programs: Auth Gateway & Token Payment Gateway."""

from __future__ import annotations

import hashlib
import hmac
import os
import time
import uuid
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ahub.persistence import db_manager, InsufficientBalanceError, PLATFORM_ACCOUNT

_PLATFORM_SALT = "eden_mp_open_salt_2026"
_RECEIPT_SECRET = os.environ.get("AHUB_OPEN_GATEWAY_SECRET") or _PLATFORM_SALT
_EPHEMERAL_CODES: Dict[str, Dict[str, Any]] = {}


def generate_open_id(user_id: str, app_id: str) -> str:
    """Compute an app-scoped openId for a user, isolating global user identifiers."""
    digest = hmac.new(
        _PLATFORM_SALT.encode("utf-8"),
        f"{user_id}#{app_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:16]
    return f"mp_usr_{digest}"


def _receipt_payload(order: Dict[str, Any]) -> str:
    return "|".join(
        str(order.get(key) or "")
        for key in ("appId", "orderId", "outTradeNo", "amount", "txnId")
    )


def create_payment_receipt(order: Dict[str, Any]) -> str:
    """Create a compact receipt that a mini-program backend can verify."""
    return hmac.new(
        _RECEIPT_SECRET.encode("utf-8"),
        _receipt_payload(order).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_payment_receipt(order: Dict[str, Any], receipt: str) -> bool:
    expected = create_payment_receipt(order)
    return bool(receipt) and hmac.compare_digest(str(receipt), expected)


def create_router(
    actor_for_request: Callable[[Request], str],
) -> APIRouter:
    router = APIRouter()

    # =========================================================================
    # 🔐 账号网关 (Auth Gateway)
    # =========================================================================

    @router.post("/api/open/auth/userinfo")
    async def get_user_info(payload: dict, request: Request):
        app_id = (payload.get("appId") or "").strip()
        if not app_id:
            return JSONResponse(status_code=400, content={"error": "appId is required"})

        user_id = actor_for_request(request)
        open_id = generate_open_id(user_id, app_id)

        nickname = user_id
        avatar = None
        if user_id and user_id != "WebUser":
            try:
                user_rec = await db_manager.get_user_by_id(user_id)
                if user_rec:
                    nickname = user_rec.get("displayName") or user_rec.get("email") or user_id
                    avatar = user_rec.get("avatar")
            except Exception:
                pass

        return {
            "success": True,
            "openId": open_id,
            "nickname": nickname,
            "avatar": avatar,
            "appId": app_id,
        }

    @router.post("/api/open/auth/code")
    async def create_auth_code(payload: dict, request: Request):
        app_id = (payload.get("appId") or "").strip()
        if not app_id:
            return JSONResponse(status_code=400, content={"error": "appId is required"})

        user_id = actor_for_request(request)
        code = f"AC_{uuid.uuid4().hex}"
        _EPHEMERAL_CODES[code] = {
            "userId": user_id,
            "appId": app_id,
            "openId": generate_open_id(user_id, app_id),
            "expiresAt": time.time() + 60,
        }
        return {"success": True, "code": code, "expiresIn": 60}

    @router.post("/api/open/auth/code2session")
    async def code_to_session(payload: dict):
        code = (payload.get("code") or "").strip()
        app_id = (payload.get("appId") or "").strip()
        if not code or code not in _EPHEMERAL_CODES:
            return JSONResponse(status_code=400, content={"error": "Invalid or expired auth code"})

        item = _EPHEMERAL_CODES.pop(code)
        if time.time() > item["expiresAt"] or item["appId"] != app_id:
            return JSONResponse(status_code=400, content={"error": "Auth code expired or appId mismatch"})

        return {
            "success": True,
            "openId": item["openId"],
            "appId": item["appId"],
        }

    # =========================================================================
    # 💳 支付网关 (Token Payment Gateway)
    # =========================================================================

    @router.post("/api/open/pay/prepay")
    async def prepay(payload: dict, request: Request):
        app_id = (payload.get("appId") or "").strip()
        amount = payload.get("amount")
        title = (payload.get("title") or "小程序商品").strip()
        description = (payload.get("description") or "").strip()
        out_trade_no = (payload.get("outTradeNo") or f"TRADE_{uuid.uuid4().hex[:12]}").strip()
        extra = payload.get("extra") or {}

        if not app_id:
            return JSONResponse(status_code=400, content={"error": "appId is required"})
        try:
            amount = int(amount)
            if amount <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            return JSONResponse(status_code=400, content={"error": "amount must be a positive integer"})

        from ahub.server import hub
        mgr = getattr(hub, "mini_program_manager", None)
        app = mgr.get_app(app_id) if mgr else None

        payee_user_id = PLATFORM_ACCOUNT
        if app:
            if isinstance(app.author, dict) and app.author.get("userId"):
                payee_user_id = app.author["userId"]
            elif getattr(app, "owner", None):
                payee_user_id = app.owner
        else:
            # Fallback: check filesystem app.json
            from pathlib import Path
            import json
            for base_dir in [Path.cwd() / "mini_programs", Path(__file__).resolve().parents[1] / "mini_programs"]:
                app_json_path = base_dir / app_id / "app.json"
                if app_json_path.exists():
                    try:
                        with open(app_json_path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            author = data.get("author") or {}
                            if isinstance(author, dict) and author.get("userId"):
                                payee_user_id = author["userId"]
                    except Exception:
                        pass
                    break

        payer_user_id = actor_for_request(request)

        try:
            order = await db_manager.create_mp_order(
                app_id=app_id,
                payer_user_id=payer_user_id,
                payee_user_id=payee_user_id,
                out_trade_no=out_trade_no,
                title=title,
                description=description,
                amount=amount,
                extra=extra,
            )
        except Exception as e:
            return JSONResponse(status_code=500, content={"error": f"Failed to create order: {e}"})

        from ahub.eden_gateway import cloud_wallet_balance, has_cloud_account
        payer_balance = None
        if has_cloud_account():
            c_summary = await cloud_wallet_balance()
            if c_summary.get("balance") is not None:
                payer_balance = c_summary["balance"]

        if payer_balance is None:
            payer_balance = await db_manager.get_balance(payer_user_id)

        return {
            "success": True,
            "order": order,
            "payerBalance": payer_balance,
            "appName": app.name if app else app_id,
            "appIcon": app.icon if app else None,
        }

    @router.post("/api/open/pay/confirm")
    async def confirm_payment(payload: dict, request: Request):
        order_id = (payload.get("orderId") or "").strip()
        if not order_id:
            return JSONResponse(status_code=400, content={"error": "orderId is required"})

        payer_user_id = actor_for_request(request)

        try:
            result = await db_manager.confirm_mp_order(order_id, payer_user_id)
            if result.get("success") and result.get("order"):
                result = dict(result)
                result["receipt"] = create_payment_receipt(result["order"])
            return result
        except InsufficientBalanceError as ibe:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "error": f"Token 余额不足。当前可用余额 {ibe.balance}，所需 {ibe.needed} Token，请充值后重试。",
                    "code": "INSUFFICIENT_BALANCE",
                    "balance": ibe.balance,
                    "needed": ibe.needed,
                },
            )
        except ValueError as ve:
            return JSONResponse(status_code=400, content={"success": False, "error": str(ve)})
        except Exception as e:
            return JSONResponse(status_code=500, content={"success": False, "error": f"支付扣费异常: {e}"})

    @router.post("/api/open/pay/cancel")
    async def cancel_payment(payload: dict, request: Request):
        order_id = (payload.get("orderId") or "").strip()
        if not order_id:
            return JSONResponse(status_code=400, content={"error": "orderId is required"})

        payer_user_id = actor_for_request(request)
        try:
            order = await db_manager.cancel_mp_order(order_id, payer_user_id)
            return {"success": True, "order": order}
        except Exception as e:
            return JSONResponse(status_code=400, content={"success": False, "error": str(e)})

    @router.get("/api/open/pay/orders/{order_id}")
    async def get_order(order_id: str):
        order = await db_manager.get_mp_order(order_id)
        if not order:
            return JSONResponse(status_code=404, content={"error": "Order not found"})
        return {"success": True, "order": order}

    @router.post("/api/open/pay/verify")
    async def verify_payment(payload: dict):
        """Verify a paid order for a mini-program's own backend.

        The receipt is signed by AHub and is intentionally the only credential
        required here. The order id remains checked against every business
        field supplied by the caller so a receipt cannot be replayed for a
        different plan or amount.
        """
        app_id = (payload.get("appId") or "").strip()
        order_id = (payload.get("orderId") or "").strip()
        out_trade_no = (payload.get("outTradeNo") or "").strip()
        receipt = (payload.get("receipt") or "").strip()
        if not app_id or not order_id or not out_trade_no or not receipt:
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "appId、orderId、outTradeNo、receipt 均为必填"},
            )

        order = await db_manager.get_mp_order(order_id)
        if not order or order.get("status") != "SUCCESS":
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "订单不存在或尚未支付成功"},
            )

        if (
            order.get("appId") != app_id
            or order.get("outTradeNo") != out_trade_no
            or (payload.get("amount") is not None and int(payload["amount"]) != int(order["amount"]))
            or (payload.get("txnId") and payload.get("txnId") != order.get("txnId"))
        ):
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "订单信息校验失败"},
            )

        expected_extra = payload.get("extra")
        if expected_extra is not None and expected_extra != (order.get("extra") or {}):
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "订单业务信息校验失败"},
            )

        if not verify_payment_receipt(order, receipt):
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "支付 receipt 无效"},
            )

        return {"success": True, "verified": True, "order": order, "receipt": receipt}

    return router
