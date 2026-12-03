"""
邮箱 + 密码 认证（SaaS 阶段 1 · M1 认证内核）。

设计要点（详见 AUTH_DESIGN.md）：
- 标准 App 邮箱登录全家桶：注册 → (验证邮箱) → 登录 → JWT → 刷新 → 忘记密码。
- access token = 短时效无状态 JWT(HS256)；refresh token = 不透明随机串，仅存
  sha256 哈希，可吊销 + 刷新时轮换。
- 密码只存 bcrypt 哈希。
- 邮件发送可插拔：开发环境打印到控制台，生产用 SMTP（环境变量）。
- 公网模式默认强制鉴权；仅在明确设置 AHUB_LOCAL_DEV_MODE=true 的受信任本机环境中
  才保留免鉴权的桌面开发体验。

HTTP 与 WebSocket 统一通过不可变 Principal 适配认证结果。
"""
import os
import sys
import uuid
import base64
import binascii
import hashlib
import re
import secrets
import smtplib
import time
from email.message import EmailMessage
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from typing import Optional, Protocol

from dotenv import load_dotenv

load_dotenv()

import jwt
from passlib.context import CryptContext
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import AliasChoices, BaseModel, EmailStr, Field

from ahub.persistence import db_manager
from ahub.principal import Principal, user_principal
from ahub.security import is_local_dev_mode, is_truthy_env

# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #

ALGO = "HS256"
ACCESS_TTL_MIN = int(os.environ.get("AHUB_ACCESS_TTL_MIN", "30"))
REFRESH_TTL_DAYS = int(os.environ.get("AHUB_REFRESH_TTL_DAYS", "30"))
EMAIL_TOKEN_TTL_MIN = int(os.environ.get("AHUB_EMAIL_TOKEN_TTL_MIN", "60"))
OWNER_EMAIL = (os.environ.get("AHUB_OWNER_EMAIL") or "").strip().lower()

# Public mode is secure by default. Desktop/local development must opt in to the
# legacy unauthenticated behavior with AHUB_LOCAL_DEV_MODE=true.
AUTH_REQUIRED = not is_local_dev_mode() or is_truthy_env("AHUB_AUTH_REQUIRED")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

_EPHEMERAL_SECRET: Optional[str] = None
_RATE_LIMIT_WINDOWS = {
    "register": (10, 3600),
    "login": (10, 300),
    "forgot_password": (5, 3600),
    "verify_email": (5, 3600),
}


class RateLimitBackendUnavailable(RuntimeError):
    """The mandatory shared limiter cannot make a decision."""


class RateLimitAdapter(Protocol):
    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        ...

    def ready(self) -> bool:
        ...


class InMemoryRateLimitAdapter:
    """Development-only limiter. Hosted mode never selects this adapter."""
    def __init__(self):
        self.events = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        events = self.events[key]
        while events and now - events[0] >= window_seconds:
            events.popleft()
        if len(events) >= limit:
            return False
        events.append(now)
        return True

    def ready(self) -> bool:
        return True


class RedisRateLimitAdapter:
    """Atomic Redis sorted-set sliding window shared by all hosted workers."""
    _LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
if redis.call('ZCARD', key) >= limit then return 0 end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return 1
"""

    def __init__(self, url: str):
        try:
            import redis
        except ImportError as exc:  # pragma: no cover - exercised by hosted readiness
            raise RateLimitBackendUnavailable("redis package is not installed") from exc
        self.client = redis.Redis.from_url(url, decode_responses=True)

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        try:
            now_ms = int(time.time() * 1000)
            result = self.client.eval(
                self._LUA,
                1,
                f"ahub:auth-rate-limit:{key}",
                now_ms,
                window_seconds * 1000,
                limit,
                uuid.uuid4().hex,
            )
            return bool(result)
        except Exception as exc:
            raise RateLimitBackendUnavailable("Redis rate limiter is unavailable") from exc

    def ready(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            return False


class UnavailableRateLimitAdapter:
    def __init__(self, reason: str):
        self.reason = reason

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        raise RateLimitBackendUnavailable(self.reason)

    def ready(self) -> bool:
        return False


_rate_limit_adapter: Optional[RateLimitAdapter] = None
_rate_limit_adapter_signature: Optional[tuple[bool, str]] = None


def _shared_rate_limit_adapter() -> RateLimitAdapter:
    """Select one limiter for the current process/runtime configuration."""
    global _rate_limit_adapter, _rate_limit_adapter_signature
    local = is_local_dev_mode()
    url = os.environ.get("AHUB_RATE_LIMIT_REDIS_URL", "").strip()
    signature = (local, url)
    if _rate_limit_adapter is not None and _rate_limit_adapter_signature == signature:
        return _rate_limit_adapter
    _rate_limit_adapter_signature = signature
    if local:
        _rate_limit_adapter = InMemoryRateLimitAdapter()
    elif not url:
        _rate_limit_adapter = UnavailableRateLimitAdapter(
            "AHUB_RATE_LIMIT_REDIS_URL is required in hosted mode"
        )
    else:
        try:
            _rate_limit_adapter = RedisRateLimitAdapter(url)
        except RateLimitBackendUnavailable as exc:
            _rate_limit_adapter = UnavailableRateLimitAdapter(str(exc))
    return _rate_limit_adapter


def check_rate_limit_readiness() -> bool:
    """Used by /readyz so hosted pods stay out of rotation without Redis."""
    return _shared_rate_limit_adapter().ready()


def _enforce_rate_limit(request: Request, action: str) -> None:
    """Apply the development or mandatory shared hosted rate-limit adapter."""
    limit, window_seconds = _RATE_LIMIT_WINDOWS[action]
    client = request.client.host if request.client else "unknown"
    key = (action, client)
    try:
        allowed = _shared_rate_limit_adapter().allow(
            f"{key[0]}:{key[1]}", limit, window_seconds
        )
    except RateLimitBackendUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate limiter is unavailable",
        ) from exc
    if not allowed:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Too many requests. Please try again later.")


def _secret() -> str:
    """JWT signing secret. In a real (auth-required) deployment it MUST come from
    AHUB_AUTH_SECRET — refuse to start otherwise. In local/dev (auth not required)
    we fall back to a stable local file so nobody has to configure anything and
    tokens survive restarts cleanly."""
    global _EPHEMERAL_SECRET
    s = os.environ.get("AHUB_AUTH_SECRET")
    if s:
        return s
    if AUTH_REQUIRED:
        raise RuntimeError(
            "AHUB_AUTH_SECRET is required outside AHUB_LOCAL_DEV_MODE. "
            "Set a strong random secret (e.g. `openssl rand -hex 32`)."
        )
    if _EPHEMERAL_SECRET is None:
        from pathlib import Path
        secret_file = Path.home() / ".ahub" / "dev_secret.key"
        try:
            if secret_file.exists():
                cached = secret_file.read_text(encoding="utf-8").strip()
                if len(cached) >= 32:
                    _EPHEMERAL_SECRET = cached
            if _EPHEMERAL_SECRET is None:
                _EPHEMERAL_SECRET = secrets.token_hex(32)
                secret_file.parent.mkdir(parents=True, exist_ok=True)
                secret_file.write_text(_EPHEMERAL_SECRET, encoding="utf-8")
        except Exception:
            _EPHEMERAL_SECRET = secrets.token_hex(32)
    return _EPHEMERAL_SECRET


# --------------------------------------------------------------------------- #
# Password hashing
# --------------------------------------------------------------------------- #

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


# --------------------------------------------------------------------------- #
# Tokens
# --------------------------------------------------------------------------- #

def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(user_id: str) -> str:
    now = _now()
    payload = {
        "sub": user_id,
        "jti": str(uuid.uuid4()),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ACCESS_TTL_MIN)).timestamp()),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGO)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_refresh_token(user_id: str, user_agent: Optional[str] = None) -> str:
    """Create + persist a fresh opaque refresh token, return the raw token."""
    raw = secrets.token_urlsafe(48)
    expires_at = int((_now() + timedelta(days=REFRESH_TTL_DAYS)).timestamp())
    await db_manager.store_refresh_token(
        token_hash=_hash_token(raw), user_id=user_id,
        expires_at=expires_at, user_agent=user_agent,
    )
    return raw


def decode_access_claims(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    if not payload.get("sub"):
        return None
    return payload


async def authenticate_access_token(
    token: str,
    *,
    request_id_value: str | None = None,
) -> Optional[Principal]:
    claims = decode_access_claims(token)
    if not claims:
        return None
    user = await db_manager.get_user_by_id(str(claims["sub"]))
    if not user or user.get("status") != "active":
        return None
    authentication_id = str(claims.get("jti") or _hash_token(token)[:24])
    return user_principal(
        user,
        authentication_id=authentication_id,
        request_id_value=request_id_value,
    )


def create_purpose_token(user_id: str, purpose: str) -> str:
    """Short-lived signed token for email-verify / password-reset links."""
    now = _now()
    payload = {
        "sub": user_id,
        "type": purpose,  # "verify_email" | "reset_password"
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=EMAIL_TOKEN_TTL_MIN)).timestamp()),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGO)


def decode_purpose_token(token: str, purpose: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
    if payload.get("type") != purpose:
        return None
    return payload.get("sub")


# --------------------------------------------------------------------------- #
# Pluggable email sender
# --------------------------------------------------------------------------- #

def send_email(to: str, subject: str, body: str) -> None:
    """Send an email without leaking one-time links in production logs."""
    host = os.environ.get("SMTP_HOST")
    if not host:
        if is_local_dev_mode():
            print(f"\n[auth/email:dev] -> {to}\n  subject: {subject}\n  {body}\n", flush=True)
        else:
            print("[auth/email] SMTP is not configured; email was not sent", flush=True)
        return
    try:
        msg = EmailMessage()
        msg["From"] = os.environ.get("SMTP_FROM", "no-reply@ahub.local")
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        port = int(os.environ.get("SMTP_PORT", "587"))
        with smtplib.SMTP(host, port) as s:
            if os.environ.get("SMTP_STARTTLS", "true").lower() in ("1", "true", "yes"):
                s.starttls()
            user = os.environ.get("SMTP_USER")
            pw = os.environ.get("SMTP_PASSWORD")
            if user and pw:
                s.login(user, pw)
            s.send_message(msg)
    except Exception as e:
        print(f"[auth/email] send failed to {to}: {e}", flush=True)


def _public_base() -> str:
    return (os.environ.get("AHUB_PUBLIC_BASE_URL") or "http://localhost:5173").rstrip("/")


# --------------------------------------------------------------------------- #
# FastAPI dependencies
# --------------------------------------------------------------------------- #

async def get_current_principal(
    request: Request,
    authorization: Optional[str] = Header(None),
) -> Principal:
    existing = getattr(request.state, "principal", None)
    if isinstance(existing, Principal):
        return existing
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    principal = await authenticate_access_token(
        token,
        request_id_value=getattr(request.state, "request_id", None),
    )
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Invalid or expired token")
    return principal
# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #

class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    displayName: Optional[str] = Field(default=None, max_length=64)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refreshToken: str


class ProfileUpdateIn(BaseModel):
    displayName: Optional[str] = Field(
        default=None,
        max_length=64,
        validation_alias=AliasChoices("displayName", "display_name"),
    )
    avatar: Optional[str] = Field(default=None, max_length=2048)


class AvatarUploadIn(BaseModel):
    filename: str = Field(default="avatar.png", max_length=255)
    content: str
    mime: Optional[str] = Field(default=None, max_length=100)


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


class VerifyConfirmIn(BaseModel):
    token: str


class TokenPair(BaseModel):
    accessToken: str
    refreshToken: str
    tokenType: str = "bearer"
    expiresIn: int
    user: dict


# --------------------------------------------------------------------------- #
# Router
# --------------------------------------------------------------------------- #

router = APIRouter(prefix="/api/auth", tags=["auth"])

# "WebUser" is reserved as the human-sender marker — never a real account.
RESERVED_EMAILS = {"webuser", "webuser@local"}
AVATAR_UPLOAD_MAX_BYTES = 5 * 1024 * 1024
PUBLIC_AVATAR_MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


async def _build_token_pair(user: dict, user_agent: Optional[str]) -> TokenPair:
    access = create_access_token(user["id"])
    refresh = await issue_refresh_token(user["id"], user_agent)
    return TokenPair(accessToken=access, refreshToken=refresh,
                     expiresIn=ACCESS_TTL_MIN * 60, user=user)


@router.post("/register", response_model=TokenPair)
async def register(body: RegisterIn, request: Request, user_agent: Optional[str] = Header(None)):
    _enforce_rate_limit(request, "register")
    email_norm = normalize_email(body.email)
    if email_norm in RESERVED_EMAILS:
        raise HTTPException(status_code=400, detail="该邮箱不可用")
    if await db_manager.get_user_record_by_email(email_norm):
        raise HTTPException(status_code=409, detail="该邮箱已注册")

    # The first account may be marked as owner for administrative purposes.
    # Legacy rows are never silently re-keyed during registration.
    # If AHUB_OWNER_EMAIL is set, only that email is granted owner.
    is_first = (await db_manager.count_users()) == 0
    is_owner = is_first and (not OWNER_EMAIL or email_norm == OWNER_EMAIL)

    user = await db_manager.create_user(
        user_id=str(uuid.uuid4()),
        email=body.email.strip(),
        email_normalized=email_norm,
        password_hash=hash_password(body.password),
        display_name=body.displayName,
        is_owner=is_owner,
        email_verified=False,
    )

    # Fire a verification email (no-op-friendly in dev).
    token = create_purpose_token(user["id"], "verify_email")
    send_email(body.email, "验证你的 AHub 邮箱",
               f"点击链接完成邮箱验证：{_public_base()}/verify-email?token={token}")

    return await _build_token_pair(user, user_agent)


@router.post("/login", response_model=TokenPair)
async def login(body: LoginIn, request: Request, user_agent: Optional[str] = Header(None)):
    _enforce_rate_limit(request, "login")
    email_norm = normalize_email(body.email)
    rec = await db_manager.get_user_record_by_email(email_norm)
    # Constant-ish response: don't reveal whether the account exists.
    if not rec or not verify_password(body.password, rec.password_hash):
        from ahub.audit import record_event
        await record_event(
            action="auth.login",
            result="rejected",
            request_id=getattr(request.state, "request_id", None),
            metadata={"reason": "invalid_credentials"},
        )
        raise HTTPException(status_code=401, detail="邮箱或密码错误")
    if rec.status != "active":
        from ahub.audit import record_event
        await record_event(
            action="auth.login",
            result="rejected",
            actor_id=rec.id,
            tenant_id=rec.id,
            request_id=getattr(request.state, "request_id", None),
            metadata={"reason": "account_disabled"},
        )
        raise HTTPException(status_code=403, detail="账号已被禁用")
    await db_manager.touch_last_login(rec.id)
    user = await db_manager.get_user_by_id(rec.id)
    pair = await _build_token_pair(user, user_agent)
    from ahub.audit import record_event
    await record_event(
        action="auth.login",
        result="success",
        actor_id=rec.id,
        tenant_id=rec.id,
        request_id=getattr(request.state, "request_id", None),
        metadata={"userAgent": user_agent or ""},
    )
    return pair


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshIn, user_agent: Optional[str] = Header(None)):
    token_hash = _hash_token(body.refreshToken)
    now = int(_now().timestamp())
    rec = await db_manager.consume_refresh_token(token_hash, now)
    if not rec:
        raise HTTPException(status_code=401, detail="刷新令牌无效或已过期")
    user = await db_manager.get_user_by_id(rec["user_id"])
    if not user or user.get("status") != "active":
        raise HTTPException(status_code=401, detail="用户不存在或已禁用")
    # The old token was revoked atomically above before the new pair is issued.
    return await _build_token_pair(user, user_agent)


@router.post("/logout")
async def logout(body: RefreshIn):
    await db_manager.revoke_refresh_token(_hash_token(body.refreshToken))
    return {"success": True}


@router.get("/me")
async def me(principal: Principal = Depends(get_current_principal)):
    return await db_manager.get_user_by_id(principal.subject_id)


@router.get("/cloud-session")
async def cloud_session(request: Request, refresh: bool = False):
    """Return the device's cached Eden Cloud Gateway JWT for direct cloud API calls."""
    from .eden_gateway import ensure_cloud_account, load_cloud_account

    account = load_cloud_account() or {}
    cached_token = str(account.get("token") or "").strip()
    token_expired = False
    if cached_token:
        try:
            claims = jwt.decode(
                cached_token, options={"verify_signature": False, "verify_exp": False}
            )
            exp = int(claims.get("exp") or 0)
            if exp and exp <= time.time() + 60:
                token_expired = True
        except Exception:
            pass

    if refresh or not cached_token or token_expired:
        principal = getattr(request.state, "principal", None)
        username = ""
        if isinstance(principal, Principal) and principal.subject_id:
            try:
                user = await db_manager.get_user_by_id(principal.subject_id)
                if user:
                    username = (user.get("displayName") or user.get("email", "").split("@")[0] or "").strip()
            except Exception:
                pass
        if not username:
            try:
                owned = await _device_owned_account()
                if owned:
                    username = (owned.get("displayName") or "").strip()
            except Exception:
                pass
        if not username:
            username = str(
                account.get("username")
                or (account.get("user") or {}).get("username")
                or (account.get("user") or {}).get("displayName")
                or ""
            ).strip()
        if username:
            refreshed = await ensure_cloud_account(username)
            if refreshed and refreshed.get("token"):
                account = refreshed

    return {
        "token": str(account.get("token") or ""),
        "user": account.get("user") or None,
    }


@router.patch("/me")
async def update_me(body: ProfileUpdateIn, principal: Principal = Depends(get_current_principal)):
    display_name = (body.displayName or "").strip() or None
    avatar = (body.avatar or "").strip() or None
    if avatar and not (
        avatar.startswith("/")
        or avatar.startswith("http://")
        or avatar.startswith("https://")
    ):
        raise HTTPException(status_code=400, detail="头像地址格式不支持")
    updated = await db_manager.update_user_profile(
        principal.subject_id,
        display_name=display_name,
        avatar=avatar,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="用户不存在")
    return updated


@router.post("/avatar")
async def upload_avatar(body: AvatarUploadIn, principal: Principal = Depends(get_current_principal)):
    user = await db_manager.get_user_by_id(principal.subject_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    mime = (body.mime or "image/png").strip().lower()
    if mime not in PUBLIC_AVATAR_MIME_EXTENSIONS:
        raise HTTPException(status_code=400, detail="仅支持 PNG、JPG、GIF、WEBP 图片")

    raw = (body.content or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="头像图片数据无效")

    if not data:
        raise HTTPException(status_code=400, detail="头像图片不能为空")
    if len(data) > AVATAR_UPLOAD_MAX_BYTES:
        raise HTTPException(status_code=413, detail="头像图片不能超过 5MB")

    ext = os.path.splitext(os.path.basename(body.filename or ""))[1].lower()
    if ext not in PUBLIC_AVATAR_MIME_EXTENSIONS.values():
        ext = PUBLIC_AVATAR_MIME_EXTENSIONS[mime]
    from ahub.object_storage import storage_from_environment
    from ahub.public_avatars import create_public_avatar
    from ahub.services.uploads import get_uploads_root

    stored = await create_public_avatar(
        tenant_id=principal.tenant_id,
        name=f"avatar{ext}",
        mime_type=mime,
        content=data,
        storage=storage_from_environment(get_uploads_root()),
    )
    avatar_url = f"/avatars/{stored['id']}"
    display_name = user.get("displayName") or user.get("display_name")
    updated = await db_manager.update_user_profile(
        user["id"],
        display_name=display_name,
        avatar=avatar_url,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {"success": True, "avatar": avatar_url, "user": updated}


@router.post("/verify-email/request")
async def request_verify(request: Request, principal: Principal = Depends(get_current_principal)):
    _enforce_rate_limit(request, "verify_email")
    user = await db_manager.get_user_by_id(principal.subject_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    token = create_purpose_token(principal.subject_id, "verify_email")
    send_email(user["email"], "验证你的 AHub 邮箱",
               f"点击链接完成邮箱验证：{_public_base()}/verify-email?token={token}")
    return {"success": True}


@router.post("/verify-email/confirm")
async def confirm_verify(body: VerifyConfirmIn):
    user_id = decode_purpose_token(body.token, "verify_email")
    if not user_id:
        raise HTTPException(status_code=400, detail="验证链接无效或已过期")
    await db_manager.set_email_verified(user_id, True)
    return {"success": True}


@router.post("/forgot-password")
async def forgot_password(body: ForgotIn, request: Request):
    _enforce_rate_limit(request, "forgot_password")
    email_norm = normalize_email(body.email)
    rec = await db_manager.get_user_record_by_email(email_norm)
    # Always return success — don't reveal whether the email is registered.
    if rec:
        token = create_purpose_token(rec.id, "reset_password")
        send_email(rec.email, "重置你的 AHub 密码",
                   f"点击链接重置密码：{_public_base()}/reset-password?token={token}")
    return {"success": True}


@router.post("/reset-password")
async def reset_password(body: ResetIn):
    user_id = decode_purpose_token(body.token, "reset_password")
    if not user_id:
        raise HTTPException(status_code=400, detail="重置链接无效或已过期")
    await db_manager.update_password(user_id, hash_password(body.password))
    # Invalidate all existing sessions after a password change.
    await db_manager.revoke_all_refresh_tokens(user_id)
    return {"success": True}


# --------------------------------------------------------------------------- #
# Device-First Identity (设备即账号 · 免密与唯一用户名入驻)
# --------------------------------------------------------------------------- #

from .utils.eden_id import to_eden_handle, to_eden_id

RESERVED_USERNAMES = {
    "admin", "administrator", "root", "user", "macbook", "imac",
    "pc", "system", "guest", "eden", "test", "default", "ahub",
    "webuser", "local", "null", "undefined", "anonymous", "owner",
}


def check_username_availability(username: str) -> tuple[bool, str]:
    cleaned = (username or "").strip()
    if not cleaned:
        return False, "用户名不能为空"
    if len(cleaned) < 2 or len(cleaned) > 24:
        return False, "用户名长度需在 2 到 24 个字符之间"
    if not re.match(r"^[\u4e00-\u9fa5a-zA-Z0-9_\-]+$", cleaned):
        return False, "用户名仅支持中文、英文字母、数字、下划线或连字符"
    if cleaned.lower() in RESERVED_USERNAMES:
        return False, f"「{cleaned}」为系统保留名称，不可使用"
    return True, ""


class DeviceOnboardIn(BaseModel):
    username: str
    deviceId: Optional[str] = None
    deviceName: Optional[str] = None


def _local_device_hash() -> str:
    """sha256 of this backend's device key, or "" when it has no key to hash."""
    from .eden_gateway import device_key, device_key_hash

    key = device_key()
    return device_key_hash(key) if key else ""


async def _device_owned_account() -> Optional[dict]:
    """The account this machine's device key already owns, if there is one.

    Both probes below exist to tell the login window what to show before it
    submits, and since `device_onboard` resolves by device key first, the typed
    name decides nothing for a device that already has an account. Reporting the
    name instead would paint a red refusal over a request that would have
    succeeded -- and show whoever owns that name's avatar while doing it.
    """
    key_hash = _local_device_hash()
    if not key_hash:
        return None
    record = await db_manager.get_user_record_by_device_id(key_hash)
    if record is None or record.status != "active":
        return None
    user = await db_manager.get_user_by_id(record.id)
    if not user:
        return None
    return {
        "displayName": user.get("displayName") or record.email,
        "avatar": user.get("avatar"),
    }


@router.get("/system-identity")
async def get_system_identity():
    """探测本地主机的操作系统账户名及可用性状态。"""
    import getpass
    import platform

    try:
        raw_user = getpass.getuser()
    except Exception:
        raw_user = ""

    try:
        node_name = platform.node()
    except Exception:
        node_name = ""

    cleaned_user = (raw_user or "").strip()
    is_reserved = cleaned_user.lower() in RESERVED_USERNAMES

    is_available = False
    is_existing = False
    reason = ""
    existing_user_avatar = None
    owned = await _device_owned_account()
    if owned is not None:
        is_available = True
        is_existing = True
        existing_user_avatar = owned["avatar"]
        reason = f"检测到本机账号「{owned['displayName']}」，点击直接进入"
    elif cleaned_user:
        if is_reserved:
            reason = f"「{cleaned_user}」属于通用默认系统名，请自定义您的专属名称"
        else:
            ok, reason = check_username_availability(cleaned_user)
            if ok:
                existing = await db_manager.get_user_record_by_email(cleaned_user.lower())
                if existing is None:
                    existing = await db_manager.get_user_record_by_email(to_eden_id(cleaned_user))
                if existing is None:
                    is_available = True
                    reason = "检测到本机用户名，可直接使用"
                elif existing.device_id and existing.device_id != _local_device_hash():
                    # The name is real but another device holds it. Entering it
                    # from here only earns a 409, and its avatar is not ours to
                    # show, so this reads as taken rather than as a way in.
                    reason = f"用户名「{cleaned_user}」已被其他设备占用，请设置新名称"
                else:
                    is_existing = True
                    existing_user_avatar = getattr(existing, "avatar", None)
                    if existing.email.endswith("@eden.ai") or existing.email.endswith("@eden.local") or is_local_dev_mode():
                        is_available = True
                        reason = f"检测到已有本地账号「{cleaned_user}」，点击可直接进入"
                    else:
                        reason = f"用户名「{cleaned_user}」已被占用，请设置新名称"

    return {
        "osUsername": cleaned_user,
        # The name the window should prefill with: the account's own, so that
        # what is submitted is the name that account actually holds.
        "prefillName": (owned or {}).get("displayName") or cleaned_user,
        "deviceAccount": owned,
        "deviceName": node_name or "Eden Device",
        "isAvailable": is_available,
        "isExisting": is_existing,
        "isReserved": is_reserved,
        "reason": reason,
        "avatar": existing_user_avatar,
    }


@router.get("/check-username")
async def check_username_endpoint(username: str):
    """实时校验用户名是否可用或匹配已有账号。

    Checked against this device first, for the same reason as `/system-identity`:
    once a device owns an account, no name it can type is refused.
    """
    owned = await _device_owned_account()
    if owned is not None:
        return {
            "available": True,
            "isExisting": True,
            "reason": f"本机已有账号「{owned['displayName']}」，点击直接进入",
            "avatar": owned["avatar"],
        }
    cleaned = (username or "").strip()
    ok, reason = check_username_availability(cleaned)
    if not ok:
        return {"available": False, "isExisting": False, "reason": reason, "avatar": None}
    existing = await db_manager.get_user_record_by_email(cleaned.lower())
    if existing is None:
        existing = await db_manager.get_user_record_by_email(to_eden_id(cleaned))
    if existing is not None:
        if existing.device_id and existing.device_id != _local_device_hash():
            return {
                "available": False,
                "isExisting": False,
                "reason": "该名称已被其他设备占用，请换一个",
                "avatar": None,
            }
        user_avatar = getattr(existing, "avatar", None)
        if existing.email.endswith("@eden.ai") or existing.email.endswith("@eden.local") or is_local_dev_mode():
            return {
                "available": True,
                "isExisting": True,
                "reason": f"已匹配到已有本地账号「{cleaned}」，点击可直接进入",
                "avatar": user_avatar,
            }
        return {"available": False, "isExisting": True, "reason": "该名称已被其他账号占用，请换一个", "avatar": user_avatar}
    return {"available": True, "isExisting": False, "reason": "名称可用", "avatar": None}


@router.post("/device-onboard", response_model=TokenPair)
async def device_onboard(body: DeviceOnboardIn, request: Request, user_agent: Optional[str] = Header(None)):
    """设备即账号注册与平滑登录，新用户自动发放 100,000 Token 新手礼包。

    The device is the identity. It is resolved before the name is even looked at,
    so a device that still holds its key gets its own account back no matter what
    it types -- which is what makes this the recovery path for a device whose
    cached cloud token is gone. The name keeps its own job: staying unique.

    `body.deviceId` is the client's own key when it has one, which is how a peer
    that is not the device (a phone pointed at this backend) can carry its own
    identity. Left unset, this backend's key is used.
    """
    from .eden_gateway import device_key, device_key_hash, ensure_cloud_account
    cleaned_name = body.username.strip()

    key = (body.deviceId or "").strip() or device_key()
    key_hash = device_key_hash(key) if key else ""
    if not key_hash:
        # No userData dir and no client-supplied key: there is no identity to
        # onboard against. Falling back to the name would quietly recreate the
        # bug this replaced, so say so instead.
        print(
            "[auth] device-onboard without a device key (AHUB_DB_PATH unset and no"
            " deviceId supplied); creating a name-keyed account.",
            flush=True,
        )

    # 1. This device already owns an account. Resume it.
    if key_hash:
        bound = await db_manager.get_user_record_by_device_id(key_hash)
        if bound is not None:
            if bound.status != "active":
                raise HTTPException(status_code=403, detail="账号已被禁用")
            await db_manager.touch_last_login(bound.id)
            user = await db_manager.get_user_by_id(bound.id)
            await ensure_cloud_account(user.get("displayName") or cleaned_name)
            return await _build_token_pair(user, user_agent)

    # Past this point the name is the identity, so it has to be a legal one.
    ok, reason = check_username_availability(cleaned_name)
    if not ok:
        raise HTTPException(status_code=400, detail=reason)

    norm_name = cleaned_name.lower()
    eden_email = to_eden_id(cleaned_name)
    rec = await db_manager.get_user_record_by_email(norm_name)
    if rec is None:
        rec = await db_manager.get_user_record_by_email(eden_email)
    if rec is not None:
        if rec.status != "active":
            raise HTTPException(status_code=403, detail="账号已被禁用")
        if not (rec.email.endswith("@eden.ai") or rec.email.endswith("@eden.local") or is_local_dev_mode()):
            raise HTTPException(status_code=409, detail=f"名称「{cleaned_name}」已被注册，请换一个名称")
        if rec.device_id and rec.device_id != key_hash:
            # Another device owns this name. This is what "globally unique"
            # costs: the second device has to pick a different one.
            raise HTTPException(status_code=409, detail=f"名称「{cleaned_name}」已被注册，请换一个名称")
        if key_hash and not rec.device_id:
            # A pre-device-key account being claimed by the device that is
            # signing into it. This is the whole migration: the name still
            # worked, so the row is real, and now it gets an owner.
            await db_manager.bind_device_id(rec.id, key_hash)
        await db_manager.touch_last_login(rec.id)
        user = await db_manager.get_user_by_id(rec.id)
        # One device, one account: mirror the local identity onto Eden's cloud
        # hub so the official models can bill this device's wallet. A cloud
        # outage must not block local sign-in, hence the swallow-and-log.
        await ensure_cloud_account(user.get("displayName") or cleaned_name)
        return await _build_token_pair(user, user_agent)

    # Counted here, not on entry: the quota is for opening accounts, and a
    # device signing back into its own must not spend any of it.
    _enforce_rate_limit(request, "register")

    user_id = str(uuid.uuid4())
    user = await db_manager.create_user(
        user_id=user_id,
        email=eden_email,
        email_normalized=eden_email,
        password_hash=hash_password(f"device_{secrets.token_hex(16)}"),
        display_name=cleaned_name,
        device_id=key_hash or None,
        is_owner=(await db_manager.count_users()) == 0,
        email_verified=True,
    )

    # Mirror onto the hub first: it decides whether there is a local gift at
    # all. A cloud-backed device is gifted on the hub, and granting here as
    # well would hand one onboarding two balances in two accounts — the local
    # one draining out of sight because only the hub's is ever displayed.
    cloud = await ensure_cloud_account(cleaned_name)
    await db_manager.get_or_create_wallet(
        user_id, initial_grant=0 if cloud.get("token") else 100_000
    )

    return await _build_token_pair(user, user_agent)


