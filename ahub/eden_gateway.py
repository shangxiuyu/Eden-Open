"""Eden Official Model Gateway — Smart routing and vendor abstraction for built-in models.

Translates public Eden model tiers (eden-flash, eden-code, eden-main, eden-think)
into concrete domestic backend models (DeepSeek, Qwen, MiniMax) and handles
failover and token billing metadata.
"""

from typing import Dict, Any, Optional, NamedTuple
import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import jwt

# Backend candidates per public tier, best first.
#
# Only the FIRST candidate is used — `resolve_eden_model` does not walk this
# list, and the cloud gateway has no error-triggered failover either. The rest
# record intent for when failover is actually implemented; treat a tier as
# served by candidates[0] and nothing else.
#
# DeepSeek retired `deepseek-chat` and `deepseek-reasoner` on 2026-07-24, so
# thinking is a mode of the remaining models rather than a model of its own:
# eden-think is eden-main's model with thinking on, and costs the same per token.
EDEN_MODEL_ROUTES: Dict[str, list[str]] = {
    "eden-flash": ["deepseek-v4-flash", "qwen3.7-turbo", "qwen3-turbo", "minimax-text"],
    "eden-code": ["deepseek-v4-flash", "qwen3.8-coder", "qwen3.8-plus"],
    "eden-main": ["deepseek-v4-pro", "deepseek-v4-flash", "qwen3.8-plus"],
    "eden-think": ["deepseek-v4-pro", "qwen3.8-max", "qwen3-max"],
}

# Public display names and multipliers for billing
DEFAULT_EDEN_DEEPSEEK_KEY = os.environ.get(
    "EDEN_OFFICIAL_API_KEY",
    "",
)

# One device, one Eden account: the device's cloud identity is cached next to the
# local database so built-in agents can bill Eden's official models against this
# device's wallet. Without it the official-model path has no credential at all
# and fails with "No API key found for DeepSeek".
CLOUD_ACCOUNT_FILENAME = "eden_cloud_account.json"

# This device's permanent identity, kept apart from the cache above so that
# re-onboarding never destroys it. Ignored by git explicitly (see .gitignore):
# it sits in the repo root during development and anyone holding it holds the
# account.
DEVICE_KEY_FILENAME = "eden_device_key"

# Credentials for hubs this device is not currently pointed at, keyed by hub
# address. The cache above holds only the hub in use right now, so without this
# a repointed device would destroy the other hub's credential -- and for an
# account that hub has not bound to this device yet, that credential is the only
# proof of ownership there is.
CLOUD_HUB_SLOTS_FILENAME = "eden_cloud_hubs.json"


def cloud_account_path() -> Optional[Path]:
    """Cache location, derived from the same userData dir as the local DB."""
    db_path = (os.environ.get("AHUB_DB_PATH") or "").strip()
    if db_path:
        return Path(db_path).expanduser().parent / CLOUD_ACCOUNT_FILENAME
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    local_db = Path("ahub.db")
    if local_db.exists():
        return local_db.resolve().parent / CLOUD_ACCOUNT_FILENAME
    prod_dir = Path.home() / "Library" / "Application Support" / "ahub-desktop"
    if prod_dir.exists():
        return prod_dir / CLOUD_ACCOUNT_FILENAME
    return None


def device_key_path() -> Optional[Path]:
    """Where this device's identity key lives, or None when there is no anchor.

    Deliberately a *separate* file from the account cache: that cache is
    invalidated and rewritten whenever onboarding is re-run, and the key it was
    issued from has to outlive every one of those rewrites -- losing it is
    losing the account.

    None means "this process has no userData dir", which is the case for the
    test suite and for a bare `python -c` import. Callers must treat that as a
    hard no-op rather than inventing a location, or the first import would write
    a key into whatever the working directory happened to be.
    """
    override = (os.environ.get("AHUB_DEVICE_KEY_PATH") or "").strip()
    if override:
        return Path(override).expanduser()
    account_path = cloud_account_path()
    if account_path:
        return account_path.parent / DEVICE_KEY_FILENAME
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    local_candidate = Path(DEVICE_KEY_FILENAME)
    if local_candidate.exists():
        return local_candidate
    prod_candidate = Path.home() / "Library" / "Application Support" / "ahub-desktop" / DEVICE_KEY_FILENAME
    if prod_candidate.exists():
        return prod_candidate
    return None


def device_key() -> Optional[str]:
    """This device's identity key, generated once and then remembered.

    The key is what makes "one device, one account" true: the hub resolves it to
    an account before it ever looks at the name the user typed. It is stored
    next to the local database, so it survives reinstalls of the app bundle but
    not a wipe of the user's data directory -- and a wipe is the one case where
    the account genuinely cannot be recovered, because the hub never sees
    anything but the hash of this value.

    Never regenerates over an existing file: a second value would silently point
    the device at a brand-new account and strand the balance on the first.
    """
    path = device_key_path()
    if not path:
        return None
    try:
        if path.is_file():
            existing = path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
            print(
                f"[eden_gateway] Device key file {path} is empty; writing a new key. "
                "Any account this device already owns can no longer be resumed.",
                flush=True,
            )
        else:
            # Loud on purpose. The parent directory existing means this device
            # has onboarded before, so a missing key file is either a fresh
            # install over old data or something deleted it -- both worth seeing
            # in the log, because the next onboarding will create a second
            # account rather than resuming the first.
            print(
                f"[eden_gateway] No device key at {path}; generating one. "
                "If this device had an Eden account, it will not be resumed.",
                flush=True,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_hex(16)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(key, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return key
    except Exception as exc:
        print(f"[eden_gateway] Could not read or write the device key: {exc}", flush=True)
        return None


def device_key_hash(key: Optional[str]) -> str:
    """What the hub is told, and the only form of the key it ever stores.

    Deterministic and unsalted so the column stays indexable -- a per-row salt
    would turn every lookup into a full scan. Plain sha256 rather than bcrypt
    because this value is compared, not guessed: it is 128 bits of CSPRNG
    output, so there is no dictionary to run.
    """
    return hashlib.sha256((key or "").encode("utf-8")).hexdigest()


def load_cloud_account() -> Dict[str, Any]:
    path = cloud_account_path()
    if not path or not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cloud_account(payload: Dict[str, Any]) -> None:
    path = cloud_account_path()
    if not path:
        return
    # Archive into the hub's own slot first: a crash between the two writes must
    # never be the reason a credential disappears, and overwriting the cache is
    # what would otherwise destroy the credential of the hub being left behind.
    _remember_hub_record(normalize_hub_url(payload.get("hubUrl")), payload)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        try:
            from ahub.friends_api import clear_cloud_auth_rejection
            from ahub.cloud_social_stream import notify_cloud_credentials_updated

            clear_cloud_auth_rejection()
            notify_cloud_credentials_updated()
        except Exception:
            pass
    except Exception as exc:
        print(f"[eden_gateway] Failed to cache the cloud account: {exc}", flush=True)


def cloud_base_url() -> str:
    """The account API root, i.e. EDEN_CLOUD_URL without its /v1 suffix."""
    base = (
        os.environ.get("EDEN_CLOUD_GATEWAY_URL")
        or os.environ.get("EDEN_CLOUD_URL")
        or ""
    ).rstrip("/")
    # The model client needs the OpenAI-compatible suffix; the account endpoints
    # live at the root of the same host.
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    return base


def normalize_hub_url(url: Optional[str]) -> str:
    """One canonical spelling for a hub address, or "" when there is none.

    A hub is identified by where it is, and two spellings of the same place have
    to compare equal or a device re-onboards on every single start. Written as
    plain text rather than a hash on purpose: a cache that does not say which hub
    issued its token is what let one hub's token be offered to another hub
    forever, and a hash would only make that fact harder to read.

    Only spellings that are provably the same origin are merged -- scheme and
    host case, a trailing slash, the `/v1` suffix the model client needs but the
    account API does not, the default port for the scheme, and `localhost` for
    `127.0.0.1`. A name is never treated as equal to an address: they route
    differently, and one of them may be a proxy for something else entirely.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return ""
    if not host:
        return ""
    if host == "localhost":
        host = "127.0.0.1"
    scheme = (parts.scheme or "http").lower()
    default_port = 443 if scheme == "https" else 80
    netloc = f"{host}:{port}" if port and port != default_port else host
    path = (parts.path or "").rstrip("/")
    if path.endswith("/v1"):
        path = path[: -len("/v1")]
    return f"{scheme}://{netloc}{path}"


def hub_slots_path() -> Optional[Path]:
    """Where the other hubs' credentials live, or None with no userData dir."""
    account_path = cloud_account_path()
    if not account_path:
        return None
    return account_path.parent / CLOUD_HUB_SLOTS_FILENAME


def load_hub_slots() -> Dict[str, Dict[str, Any]]:
    path = hub_slots_path()
    if not path or not path.is_file():
        return {}
    try:
        slots = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return slots if isinstance(slots, dict) else {}


def _write_hub_slots(slots: Dict[str, Dict[str, Any]]) -> None:
    path = hub_slots_path()
    if not path:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(slots, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        try:
            from ahub.friends_api import clear_cloud_auth_rejection
            from ahub.cloud_social_stream import notify_cloud_credentials_updated

            clear_cloud_auth_rejection()
            notify_cloud_credentials_updated()
        except Exception:
            pass
    except Exception as exc:
        print(f"[eden_gateway] Failed to cache the per-hub credentials: {exc}", flush=True)


def _remember_hub_record(hub: str, record: Dict[str, Any]) -> None:
    """Archive one credential under the hub it belongs to."""
    if not hub or not (record or {}).get("token"):
        return
    slots = load_hub_slots()
    slots[hub] = {
        "username": record.get("username"),
        "deviceId": record.get("deviceId"),
        "hubInstance": record.get("hubInstance"),
        "token": record["token"],
        "user": record.get("user"),
        "savedAt": int(time.time()),
    }
    _write_hub_slots(slots)


def hub_slot_record(hub_url: str) -> Dict[str, Any]:
    """The archived credential for one hub, or {} when there is none."""
    return load_hub_slots().get(normalize_hub_url(hub_url)) or {}


# How long before a cloud token expires it is worth replacing. Signing in again
# is what refreshes it, so without a margin a device that opens the app once a
# month would find its wallet unreadable (401) and no way to ask for a new
# token: the hub will not hand one out for a name it considers taken.
_CLOUD_TOKEN_REFRESH_MARGIN_SECONDS = 7 * 86400


def _cloud_token_is_fresh(token: str) -> bool:
    """Whether the cached token is worth keeping, i.e. valid a week from now.

    The signature is deliberately not verified here -- the hub checks it on
    every call that uses the token. The cache file is this user's own, so a
    forged `exp` would only skip a refresh the hub would have rejected anyway.
    """
    try:
        claims = jwt.decode(
            token, options={"verify_signature": False, "verify_exp": False}
        )
        exp = int(claims.get("exp") or 0)
    except Exception:
        return False
    return exp - time.time() > _CLOUD_TOKEN_REFRESH_MARGIN_SECONDS


async def ensure_cloud_account(username: str, timeout: float = 8.0) -> Dict[str, Any]:
    """Mirror this device's account onto Eden's cloud hub.

    One device is one Eden account. The device key -- not the name -- is what
    the hub resolves first, so a device that still holds its key gets its own
    account back no matter what it types, and the name only has to be unique.

    Called on every local sign-in, so it has to be cheap when there is nothing
    to do and correct when there is. Four cases reach the network: a device
    key the cache does not know about yet (first run after this change, which is
    what binds every pre-existing account), a token close enough to expiry that
    it is worth replacing, any cached state that fails to resolve, and a cache
    that belongs to a different hub than the one configured now.

    Returns the cached account, or ``{}`` when no cloud is configured or the hub
    is unreachable: local onboarding must never fail because the cloud is down.
    """
    base = cloud_base_url()
    if not base:
        return {}
    hub_now = normalize_hub_url(base)

    cleaned = (username or "").strip()
    if not cleaned:
        return {}

    key = device_key()
    key_hash = device_key_hash(key) if key else ""
    cached = load_cloud_account()
    # Keyed on the device, not the name. A name that differs from the cache is a
    # display change, not a different account, and re-onboarding over one would
    # otherwise re-POST on every single launch.
    #
    # The hub has to match too. A token is only redeemable by the hub that signed
    # it, so a cache left over from another hub would otherwise look like a
    # finished onboarding forever, and the device would keep presenting a token
    # this hub can only refuse. A cache with no recorded hub predates this check
    # and re-onboards once, which is what attaches one.
    if (
        key_hash
        and cached.get("token")
        and (cached.get("deviceId") or "") == key_hash
        and normalize_hub_url(cached.get("hubUrl")) == hub_now
        and _cloud_token_is_fresh(cached["token"])
    ):
        return cached

    body: Dict[str, Any] = {"username": cleaned}
    if key_hash:
        body["deviceId"] = key_hash
    # The cached token is how a legacy account proves it is the device that owns
    # it: the hub only binds an unclaimed name to a caller who can present that
    # account's own token. Without this header every existing account -- paid
    # ones included -- would be stuck at "name already registered".
    #
    # Only a token that could belong to *this* hub is offered. Sending another
    # hub's token here can only produce a 401, which would read as "this
    # credential is dead" and take an account that is perfectly good elsewhere
    # down with it.
    proof = ""
    if normalize_hub_url(cached.get("hubUrl")) in ("", hub_now):
        proof = str(cached.get("token") or "").strip()
    if not proof:
        proof = str(hub_slot_record(base).get("token") or "").strip()
    headers = {"Authorization": f"Bearer {proof}"} if proof else {}

    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base}/api/auth/device-onboard",
                json=body,
                headers=headers,
            )
        if resp.status_code != 200:
            verdict = _hub_status_verdict(resp.status_code)
            if verdict == "rejected":
                _reject_presented_credential(base, proof)
            elif resp.status_code == 409:
                # The name belongs to another device here and this one cannot
                # claim it. Not a credential problem and not an outage: the
                # device keeps working on its local account, and the user can
                # pick a different name.
                print(
                    f"[eden_gateway] Hub {hub_now} already holds the name '{cleaned}'"
                    " for another device; this device stays on its local account.",
                    flush=True,
                )
                return {}
            print(
                f"[eden_gateway] Cloud device-onboard rejected '{cleaned}': "
                f"{resp.status_code} {resp.text[:200]}",
                flush=True,
            )
            return {}

        data = resp.json()
        user = data.get("user") or {}
        # The hub's name, not the requested one. Recording what we asked for
        # would leave the cache claiming a name the account does not have, which
        # makes the predicate above permanently false and re-POSTs forever.
        canonical = str(user.get("username") or cleaned)
        account: Dict[str, Any] = {
            "username": canonical,
            "hubUrl": base,
            "token": str(data.get("token") or ""),
            "user": user,
        }
        # Recorded from the hub's receipt, never from what we sent. A hub that
        # does not know this field would otherwise appear to have bound the
        # device, and the device would never onboard again -- a silent lockout
        # that only shows up once the credential expires.
        if data.get("deviceId"):
            account["deviceId"] = str(data["deviceId"])
        if data.get("hubInstance"):
            account["hubInstance"] = str(data["hubInstance"])
            if cached.get("hubInstance") and cached["hubInstance"] != account["hubInstance"]:
                # Same address, different signing secret: every token issued
                # before the change is refused there.
                print(
                    f"[eden_gateway] Hub {hub_now} is not the instance this device"
                    f" last spoke to ({cached['hubInstance']} -> {account['hubInstance']});"
                    " its stored credentials no longer apply.",
                    flush=True,
                )
        save_cloud_account(account)
        print(
            f"[eden_gateway] Cloud account ready for '{canonical}' "
            f"on {hub_now} (balance={user.get('balance')}).",
            flush=True,
        )
        return account
    except Exception as exc:
        print(f"[eden_gateway] Cloud device-onboard failed for '{cleaned}': {exc}", flush=True)
        return {}


class _HubReply(NamedTuple):
    """One hub call's outcome.

    ``status`` 0 means the hub was never reached, which is a different thing
    from any answer it could have given. ``error`` is set when the body could not
    be read as JSON -- an HTML error page served with a 200 would otherwise look
    like a plausible empty result.
    """

    status: int
    data: Any
    error: Optional[str]


def _hub_status_verdict(status_code: int) -> str:
    """What one hub status says about the credential that was sent.

    Only 401 condemns the credential. A 403 is a proxy or WAF refusing the
    route, a 402 is the wallet refusing the spend, a 429 is the hub asking for
    less traffic, and a 5xx is the hub being broken -- dropping a token over any
    of those signs a device out of a working account for someone else's reason.
    """
    if status_code == 200:
        return "ok"
    if status_code == 401:
        return "rejected"
    if status_code == 409:
        return "conflict"
    return "retryable"


def _reject_presented_credential(base: str, token: str) -> None:
    """Stop offering a credential this hub refused, without destroying it.

    A token that has not expired and is still refused cannot be this hub's -- a
    rotated signing secret, or a different hub behind the same address -- and it
    cannot prove ownership here either, because the hub verifies the signature on
    that path too. Keeping it would only offer it again on every start.

    An *expired* token is kept. The hub accepts one as proof of ownership for an
    account it has not bound to a device yet, precisely because that check
    ignores expiry, and for such an account it is the only proof there is.
    """
    if not _cloud_token_is_fresh(token):
        return
    hub = normalize_hub_url(base)
    if not hub:
        return
    now = int(time.time())

    cached = load_cloud_account()
    # Keep a copy under the hub that holds it before clearing it from the cache.
    # A cache with no recorded hub could be any hub's, so it is filed under the
    # one that just refused it -- the alternative is dropping it entirely.
    if (
        normalize_hub_url(cached.get("hubUrl")) in ("", hub)
        and str(cached.get("token") or "") == token
    ):
        _remember_hub_record(hub, cached)

    if cached:
        cached.pop("token", None)
        cached.pop("user", None)
        cached["rejectedAt"] = now
        save_cloud_account(cached)

    slots = load_hub_slots()
    record = slots.get(hub)
    if record:
        record.pop("token", None)
        record.pop("user", None)
        record["rejectedAt"] = now
        _write_hub_slots(slots)


def eden_credential_refused() -> bool:
    """Whether this hub has already refused a credential from this device.

    Kept readable after the fact rather than only at the moment it happens: the
    difference between "no Eden account yet" and "the account this device had was
    refused" decides whether there is anything for the user to do, and a state
    that is reported once and then decays into "no account" hides the second.

    Public because a pre-flight has to tell "the hub did not answer" from "the
    hub refused us". Both arrive as an unreadable balance, but only the second
    means the turn must not continue on a fallback provider that bills the user's
    own key while the app still says Eden Token. Reads only what the last hub
    call recorded; no network.
    """
    hub_url = normalize_hub_url(cloud_base_url())
    if not hub_url:
        return False
    cached = load_cloud_account()
    if normalize_hub_url(cached.get("hubUrl")) in ("", hub_url) and cached.get("rejectedAt"):
        return True
    return bool(hub_slot_record(hub_url).get("rejectedAt"))


async def _hub_call(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    json: Optional[Dict[str, Any]] = None,
    timeout: float = 6.0,
) -> Optional[_HubReply]:
    """Call this device's hub, or None when it holds nothing this hub can read.

    The single place a hub status is interpreted, so that "the credential is
    dead" can only ever be concluded from a 401 and can only ever be concluded in
    one place.
    """
    payload = json_body if json_body is not None else json
    context = _cloud_request_context()
    if not context:
        return None
    base, token = context
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(
                method,
                f"{base}{path}",
                params=params,
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
    except Exception as exc:
        print(f"[eden_gateway] Hub {method} {path} unreachable: {exc}", flush=True)
        return _HubReply(status=0, data=None, error="unreachable")

    data: Any = None
    error: Optional[str] = None
    if resp.content:
        try:
            data = resp.json()
        except Exception:
            error = "bad_reply"

    if _hub_status_verdict(resp.status_code) == "rejected":
        _reject_presented_credential(base, token)
    return _HubReply(status=resp.status_code, data=data, error=error)


def _cloud_request_context() -> Optional[tuple[str, str]]:
    """(base, token) when this device holds a credential *this* hub can redeem.

    The token returned is always bound to the hub it is about to be sent to. A
    device pointed at a second hub must not offer the first one's token: that hub
    can only answer 401, and a 401 is the one signal the whole client reads as
    "this credential is dead" -- so it would take down an account that is
    perfectly good somewhere else.

    One predicate for "this device is signed in", shared by every hub call: if
    the wallet read and the payment calls disagreed about what counts as signed
    in, the UI would show a balance next to a button claiming there is no
    account.
    """
    base = cloud_base_url()
    if not base:
        return None
    hub = normalize_hub_url(base)

    cached = load_cloud_account()
    # A cache with no recorded hub predates hub binding and cannot be shown to
    # belong elsewhere, so it is offered once and the hub's answer settles it.
    if normalize_hub_url(cached.get("hubUrl")) in ("", hub):
        token = str(cached.get("token") or "").strip()
        if token:
            return base, token

    slot = hub_slot_record(base)
    if not slot.get("rejectedAt"):
        token = str(slot.get("token") or "").strip()
        if token:
            return base, token
    return None


def format_price_text(value: Any) -> str:
    """Normalise a hub-quoted price for display, keeping two decimals.

    The hub is the only thing that decides prices; this only stops "10.0" and
    "10.00" from rendering differently on two devices.
    """
    return "%.2f" % float(value)


async def cloud_wallet_balance(timeout: float = 6.0) -> Dict[str, Any]:
    """Read the wallet Eden's official models actually bill against.

    The local ledger is a different account with its own grants, so a device
    whose official models are routed to the cloud has to read its balance here.
    Reporting the local number instead is how someone ends up staring at
    "100,000 Token" while every model call is refused for being out of Token.

    Returns ``hasCloudAccount=False`` when this device holds no credential the
    hub will read, ``credentialRejected=True`` with the hub's address when the
    hub refused the one it had, and a null balance when the hub could not be
    read: "unknown" has to stay distinguishable from "empty", because only one of
    them is a real 402.
    """
    reply = await _hub_call("GET", "/api/user/wallet", timeout=timeout)
    if reply is None:
        # Nothing this hub will read. "Never had an account here" and "had one
        # and it was refused" are different answers to "what should I do", so
        # they must not both come out as the same blank.
        if eden_credential_refused():
            return {
                "hasCloudAccount": True,
                "balance": None,
                "credentialRejected": True,
                "hub": cloud_base_url(),
            }
        return {"hasCloudAccount": False, "balance": None}

    base = cloud_base_url()
    if reply.status != 200:
        print(
            f"[eden_gateway] Cloud wallet read failed on {base}: "
            f"{reply.status} {reply.error or reply.data!r}"[:300],
            flush=True,
        )
        summary: Dict[str, Any] = {"hasCloudAccount": True, "balance": None, "hub": base}
        if _hub_status_verdict(reply.status) == "rejected":
            summary["credentialRejected"] = True
        return summary

    data = reply.data if isinstance(reply.data, dict) else {}
    return {
        "hasCloudAccount": True,
        "balance": int(data.get("balance") or 0),
        "totalSpent": int(data.get("total_spent") or 0),
        "hub": base,
    }


def has_cloud_account() -> bool:
    """True when official models are routed to the hub, so the hub meters them.

    Uses the same predicate as every other hub call, so "signed in" cannot mean
    one thing to the wallet read and another to the meter.
    """
    return _cloud_request_context() is not None


async def eden_balance_for(user_id: str) -> Optional[int]:
    """The balance that decides whether an official-model call may start.

    A cloud-backed device spends against the hub, so the hub's number is the
    only source of truth.
    """
    summary = await cloud_wallet_balance()
    balance = summary.get("balance")
    return int(balance) if isinstance(balance, int) else None


async def cloud_wallet_transactions(limit: int = 50, offset: int = 0,
                                    timeout: float = 6.0) -> Dict[str, Any]:
    """The hub's ledger for this device.

    A cloud-backed device spends against the hub, so that is where the record
    of a model call lives. ``available: False`` means "no cloud account, or the
    hub could not be read" — the caller falls back to the local ledger rather
    than reporting an empty history.
    """
    reply = await _hub_call(
        "GET",
        "/api/user/transactions",
        params={"limit": limit, "offset": offset},
        timeout=timeout,
    )
    if reply is None:
        return {"available": False, "transactions": []}
    if reply.status != 200:
        print(
            f"[eden_gateway] Cloud transactions read failed: {reply.status} "
            f"{reply.error or reply.data!r}"[:300],
            flush=True,
        )
        return {"available": False, "transactions": []}

    data = reply.data if isinstance(reply.data, dict) else {}
    return {"available": True, "transactions": data.get("transactions") or []}


async def cloud_wallet_redeem(code: str, timeout: float = 8.0) -> Dict[str, Any]:
    """The hub's code redemption endpoint for this device."""
    reply = await _hub_call(
        "POST",
        "/api/user/wallet/redeem",
        json={"code": code},
        timeout=timeout,
    )
    if reply is None:
        return {"success": False, "error": "未连接到 Eden 云端服务"}
    if reply.status != 200:
        data = reply.data if isinstance(reply.data, dict) else {}
        err = data.get("detail") or data.get("error") or reply.error or f"HTTP {reply.status}"
        return {"success": False, "error": err}
    data = reply.data if isinstance(reply.data, dict) else {}
    return {
        "success": True,
        "tokens": data.get("tokens", 0),
        "balance": data.get("balance"),
        "message": data.get("message") or "兑换成功",
    }


async def cloud_wallet_spend(
    tokens: int,
    *,
    payee: Optional[str] = None,
    kind: str = "service_spend",
    ref: str = "",
    description: str = "",
    timeout: float = 8.0,
) -> Dict[str, Any]:
    """Atomically spend tokens from this device's cloud wallet and optionally credit payee."""
    payload: Dict[str, Any] = {"tokens": tokens, "kind": kind, "ref": ref, "description": description}
    if payee:
        payload["payee"] = payee
    reply = await _hub_call(
        "POST",
        "/api/user/wallet/spend",
        json=payload,
        timeout=timeout,
    )
    if reply is None:
        return {"success": False, "error": "未连接到 Eden 云端服务"}
    if reply.status != 200:
        data = reply.data if isinstance(reply.data, dict) else {}
        err = data.get("detail") or data.get("error") or reply.error or f"HTTP {reply.status}"
        return {"success": False, "error": err, "status": reply.status}
    data = reply.data if isinstance(reply.data, dict) else {}
    return {
        "success": True,
        "balance": data.get("balance"),
        "amount": data.get("amount", tokens),
        "payee": data.get("payee"),
    }


async def cloud_wallet_earn(
    tokens: int,
    *,
    kind: str = "service_earn",
    ref: str = "",
    description: str = "",
    timeout: float = 8.0,
) -> Dict[str, Any]:
    """Atomically credit tokens into this device's cloud wallet."""
    reply = await _hub_call(
        "POST",
        "/api/user/wallet/earn",
        json={"tokens": tokens, "kind": kind, "ref": ref, "description": description},
        timeout=timeout,
    )
    if reply is None:
        return {"success": False, "error": "未连接到 Eden 云端服务"}
    if reply.status != 200:
        data = reply.data if isinstance(reply.data, dict) else {}
        err = data.get("detail") or data.get("error") or reply.error or f"HTTP {reply.status}"
        return {"success": False, "error": err, "status": reply.status}
    data = reply.data if isinstance(reply.data, dict) else {}
    return {
        "success": True,
        "balance": data.get("balance"),
        "amount": data.get("amount", tokens),
    }


async def cloud_recharge_plans(timeout: float = 6.0) -> Dict[str, Any]:
    """What the hub is willing to sell this device.

    Three failures are kept apart on purpose. "This device has no cloud account"
    is a setup step, "the hub is not configured to sell" is an admin task, and
    "the hub did not answer" is an outage -- and rendering them as one message
    turns a dropped packet into what looks like a permanent ban.
    """
    reply = await _hub_call("GET", "/api/pay/plans", timeout=timeout)
    if reply is None:
        return {"available": False, "reason": "no_cloud_account"}
    if reply.status != 200:
        if reply.status == 503:
            return {"available": False, "reason": "unconfigured"}
        print(
            f"[eden_gateway] Recharge plans read failed: {reply.status}",
            flush=True,
        )
        return {"available": False, "reason": "unreachable"}
    if reply.error:
        print("[eden_gateway] Recharge plans reply was not JSON.", flush=True)
        return {"available": False, "reason": "unreachable"}

    data = reply.data
    if not isinstance(data, dict) or not data.get("enabled"):
        return {"available": False, "reason": "unconfigured"}

    plans = []
    for entry in data.get("plans") or []:
        try:
            plans.append({"tokens": int(entry["tokens"]), "price": format_price_text(entry["price"])})
        except (KeyError, TypeError, ValueError):
            continue
    if not plans:
        return {"available": False, "reason": "unconfigured"}
    return {"available": True, "plans": plans}


async def cloud_create_recharge(tokens: int, timeout: float = 15.0) -> Dict[str, Any]:
    """Ask the hub to open a WeChat order for one tier.

    Only the tier is sent. This device never learns, holds, or forwards a price
    it chose, which is what lets the hub reprice without a client release.
    """
    reply = await _hub_call(
        "POST", "/api/pay/orders", json_body={"tokens": int(tokens)}, timeout=timeout
    )
    if reply is None:
        return {
            "success": False,
            "reason": "no_cloud_account",
            "message": "本机尚未开通 Eden 云端账户，暂时无法充值",
        }
    if reply.error == "unreachable":
        return {"success": False, "reason": "unreachable", "message": "云端暂时无法连接，请稍后再试"}

    data = reply.data if isinstance(reply.data, dict) else {}
    if reply.status != 200:
        detail = data.get("detail")
        if reply.status == 503 and isinstance(reply.data, dict):
            # The hub's own "no payment rail configured" answer, which is
            # JSON. A bare 503 is nginx saying the hub is not running, and
            # telling a payer "支付通道未开通" for a restart would be a
            # diagnosis they cannot act on.
            reason = "unconfigured"
        elif reply.status in (502, 503, 504):
            reason = "unreachable"
        elif reply.status == 401:
            reason = "unauthorized"
            detail = detail or "云端登录状态已失效，请重新登录"
        else:
            reason = "rejected"
        print(f"[eden_gateway] Recharge order rejected: {reply.status} {str(detail)[:200]}", flush=True)
        return {
            "success": False,
            "reason": reason,
            "message": str(detail or "下单失败，请稍后再试"),
        }

    if not data.get("orderId"):
        print("[eden_gateway] Recharge order reply carried no order id.", flush=True)
        return {"success": False, "reason": "bad_reply", "message": "云端返回异常，请稍后再试"}

    return {
        "success": True,
        "orderId": str(data["orderId"]),
        "qr": str(data.get("qr") or ""),
        "tokens": int(data.get("tokens") or tokens),
        "price": format_price_text(data.get("price")) if data.get("price") else "",
        "expireAt": int(data.get("expireAt") or 0),
    }


async def cloud_upload_temp_miniprogram(
    app_id: str,
    zip_bytes: bytes,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    """Upload a packaged mini-program zip to Eden Cloud temporary hosting (1 day TTL, <=100MB)."""
    context = _cloud_request_context()
    if not context:
        return {
            "success": False,
            "reason": "no_cloud_account",
            "error": "本机尚未登录 Eden 云端账号，无法发布到云托管",
        }
    base, token = context
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base}/api/cloud/miniprograms/temp/upload",
                data={"app_id": app_id},
                files={"file": (f"{app_id}.zip", zip_bytes, "application/zip")},
                headers={"Authorization": f"Bearer {token}"},
            )
    except Exception as exc:
        print(f"[eden_gateway] Temp miniprogram upload unreachable: {exc}", flush=True)
        return {"success": False, "reason": "unreachable", "error": "云端暂时无法连接，请稍后再试"}

    if _hub_status_verdict(resp.status_code) == "rejected":
        _reject_presented_credential(base, token)
        return {"success": False, "reason": "unauthorized", "error": "云端登录状态已失效，请重新登录"}

    try:
        data = resp.json() if resp.content else {}
    except Exception:
        data = {}

    if resp.status_code != 200 or not isinstance(data, dict) or not data.get("success"):
        detail = data.get("detail") if isinstance(data, dict) else None
        return {
            "success": False,
            "reason": "rejected",
            "error": str(detail or f"云端上传失败 (HTTP {resp.status_code})"),
        }

    download_path = str(data.get("download_url") or "").strip()
    full_download_url = f"{base}{download_path}" if download_path.startswith("/") else download_path
    return {
        "success": True,
        "packageId": str(data.get("package_id") or ""),
        "appId": str(data.get("app_id") or app_id),
        "sizeBytes": int(data.get("size_bytes") or len(zip_bytes)),
        "createdAt": float(data.get("created_at") or 0),
        "expiresAt": float(data.get("expires_at") or 0),
        "ttlSeconds": int(data.get("ttl_seconds") or 86400),
        "downloadUrl": full_download_url,
    }


async def cloud_recharge_status(order_id: str, timeout: float = 15.0) -> Dict[str, Any]:
    """Poll one recharge order on the hub.

    The timeout is deliberately longer than the hub's own upstream timeout: the
    hub reconciles against XorPay inside this request, so a short local timeout
    would report an outage every time the payment rail is merely slow.
    """
    reply = await _hub_call("GET", f"/api/pay/orders/{order_id}", timeout=timeout)
    if reply is None:
        return {
            "success": False,
            "reason": "no_cloud_account",
            "message": "本机尚未开通 Eden 云端账户",
        }
    if reply.error == "unreachable":
        return {"success": False, "reason": "unreachable", "message": "云端暂时无法连接，请稍后再试"}

    data = reply.data
    if reply.status != 200:
        detail = data.get("detail") if isinstance(data, dict) else None
        if reply.status == 401:
            reason = "unauthorized"
        elif reply.status == 404:
            reason = "not_found"
        elif reply.status in (502, 503, 504):
            reason = "unreachable"
        else:
            reason = "rejected"
        print(
            f"[eden_gateway] Recharge status read failed: {reply.status} {str(detail)[:200]}",
            flush=True,
        )
        return {"success": False, "reason": reason, "message": str(detail or "查询订单失败")}

    if not isinstance(data, dict):
        # Anything that is not an object is refused rather than read as an empty
        # order: an HTML error page served with a 200 would otherwise look like a
        # plausible order with no status.
        print("[eden_gateway] Recharge status reply was not an object.", flush=True)
        return {"success": False, "reason": "bad_reply", "message": "云端返回异常，请稍后再试"}

    return {
        "success": True,
        "status": str(data.get("status") or ""),
        "tokens": int(data.get("tokens") or 0),
        "price": format_price_text(data.get("price")) if data.get("price") else "",
        "credited": bool(data.get("credited")),
        "creditedAt": data.get("creditedAt"),
        "balance": int(data.get("balance") or 0),
    }


async def cloud_list_recharge_orders(limit: int = 50, offset: int = 0, timeout: float = 10.0) -> Dict[str, Any]:
    """Fetch recent recharge orders for the currently authenticated cloud user."""
    reply = await _hub_call(
        "GET",
        "/api/pay/orders",
        params={"limit": limit, "offset": offset},
        timeout=timeout,
    )
    if reply is None:
        return {"success": False, "reason": "unconfigured", "orders": []}
    if reply.error == "unreachable":
        return {"success": False, "reason": "unreachable", "orders": []}
    if reply.status != 200:
        return {"success": False, "reason": "rejected", "orders": []}

    try:
        data = reply.data
        orders = (data or {}).get("orders") or []
        for o in orders:
            if o.get("price"):
                o["priceFormatted"] = format_price_text(o["price"])
        return {"success": True, "orders": orders}
    except Exception:
        return {"success": False, "reason": "bad_reply", "orders": []}


# Public tiers. `multiplier` is the tier's cost relative to 极速版 on a 4:1
# input:output mix, which is the honest number now that pricing is a per-token
# rate rather than a single dial. It shows up only in backend display/logging;
# the picker reads the frontend's own copy.
EDEN_TIER_META: Dict[str, Dict[str, Any]] = {
    "eden-flash": {
        "displayName": "Eden 极速版",
        "multiplier": 1.0,
        "tag": "节能首选",
        "description": "快而省，日常对话与多步 agent 任务",
    },
    "eden-code": {
        # Same backend model as eden-flash; kept only so agents already bound to
        # it (Adam) keep resolving.
        "displayName": "Eden 极速版",
        "multiplier": 1.0,
        "tag": "节能首选",
        "description": "与极速版同一后端模型",
    },
    "eden-main": {
        "displayName": "Eden 主力版",
        "multiplier": 3.9,
        "tag": "全能推荐",
        "description": "长文创作、方案研判、复杂 agent 任务",
    },
    "eden-think": {
        # eden-main's model with thinking on. Same per-token price — a thinking
        # answer costs more only because the chain of thought is billed output.
        "displayName": "Eden 主力版 · 深度思考",
        "multiplier": 3.9,
        "tag": "深度推演",
        "description": "主力版开启思考模式，展示完整推演过程",
    },
}


def eden_token_exhausted_notice(
    *,
    balance: Optional[int] = None,
    min_needed: Optional[int] = None,
) -> str:
    """The one wording for "Eden's official models are out of Token".

    With a balance and a threshold this reads as a pre-flight refusal (the agent
    never started); without them it reads as a turn that died mid-conversation,
    which is all a runtime failure can honestly report. The desktop renders this
    text as its recharge card, so the wording is part of the interface.
    """
    if balance is not None and min_needed is not None:
        return (
            f"⚠️ 【Eden 平台提醒】您的 Eden Token 额度不足以启动本次对话（当前余额：{balance:,} Token，"
            f"本次调用至少需要 {min_needed} Token）。\n\n"
            f"为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。"
        )
    return (
        "⚠️ 【Eden 平台提醒】本次对话因 Token 额度不足中断。\n\n"
        "为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。"
    )


async def eden_model_call_refused_notice() -> str:
    """Eden's own words for a turn the cloud refused to serve.

    A refused model call reaches the app as a bare status line, so the bridge can
    only report "the cloud refused". What it cannot report is *which* refusal it
    was: the hub rejecting this device's credential, or the hub's own upstream
    failing behind a credential that is perfectly good. Those need different
    things from the user, and only one of them is anything they can act on.

    The device's hub can tell them apart -- reading the wallet of a credential the
    hub accepts succeeds -- so ask it instead of guessing. The asking is also what
    records the refusal: the model route is called by Pi, not by this module, so
    nothing else on this path would ever notice that the credential died.
    """
    summary = await cloud_wallet_balance()
    if summary.get("credentialRejected"):
        return (
            "⚠️ 【Eden 平台提醒】Eden 云端拒绝了这台设备的凭证，本轮没有生成回复。\n\n"
            f"这台设备保存的 Eden 凭证已被 {summary.get('hub') or '当前服务器'} 判定无效——"
            "可能已经过期，也可能这台设备连接的不是当初发放该凭证的那台服务器。"
            "下次启动会自动重新开户；若反复出现，请到「设置 → 模型」核对云端地址。"
        )
    if not summary.get("hasCloudAccount"):
        return (
            "⚠️ 【Eden 平台提醒】这台设备没有可用于 Eden 官方模型的云端账号，本轮没有生成回复。\n\n"
            "请到「Token 钱包」确认 Eden 账号状态后重试。"
        )
    if summary.get("balance") is None:
        return (
            "⚠️ 【Eden 平台提醒】Eden 云端没有回应，本轮没有生成回复。\n\n"
            "官方模型这条路由需要连上 Eden 云端。请检查网络后重试；若一直如此，"
            "可能是云端服务暂时不可用。"
        )
    return (
        "⚠️ 【Eden 平台提醒】Eden 官方模型本轮没有生成回复，但账号凭证是有效的。\n\n"
        "凭证刚从云端读到了余额，所以问题在云端自己的模型通道上，不在本机配置。"
        "请稍后重试。"
    )


def is_eden_model(model_name: Optional[str]) -> bool:
    """Return True if the model identifier belongs to Eden's official built-in family."""
    if not model_name:
        return False
    m = model_name.lower().strip()
    return m.startswith("eden-") or m in EDEN_TIER_META


_EDEN_ONLY_AGENT_PREFIXES = frozenset({
    "eden",
    "adam",
    "eve",
    "life-steward",
    "taobao-ai",
    "dingdong-ai",
    "jd-ai",
    "meituan-ai",
    "keep-ai",
    "wechat-ai",
    "fliggy",
})

_EDEN_ONLY_AGENT_NAMES = frozenset({
    "eden",
    "adam",
    "eve",
    "生活大管家",
    "淘宝ai",
    "叮咚买菜ai",
    "叮咚ai",
    "京东ai",
    "美团ai",
    "keep ai",
    "微信ai",
    "飞猪ai",
})


def is_eden_llm_config_name(name: Optional[str]) -> bool:
    """Return True if *name* designates Eden's built-in official LLM provider."""
    if not name:
        return False
    return str(name).strip().lower() in {"eden", "eden 官方内置大模型".lower()}


def is_eden_only_agent(agent_or_cfg: Any) -> bool:
    """Return True if *agent_or_cfg* is restricted to Eden's built-in models.

    Covers Adam, Eve, 生活大管家 (life-steward), and all lifestyle sub-agents.
    """
    if not agent_or_cfg:
        return False

    if isinstance(agent_or_cfg, dict):
        raw_id = str(agent_or_cfg.get("agent_id") or agent_or_cfg.get("id") or "")
        raw_name = str(agent_or_cfg.get("name") or "")
        raw_cat = str(agent_or_cfg.get("category") or "")
        raw_type = str(agent_or_cfg.get("type") or agent_or_cfg.get("agent_type") or "")
        metadata = agent_or_cfg.get("metadata") or {}
    else:
        raw_id = str(getattr(agent_or_cfg, "id", None) or getattr(agent_or_cfg, "agent_id", None) or "")
        raw_name = str(getattr(agent_or_cfg, "name", None) or "")
        raw_cat = str(getattr(agent_or_cfg, "category", None) or "")
        raw_type = str(getattr(agent_or_cfg, "type", None) or getattr(agent_or_cfg, "agent_type", None) or "")
        metadata = getattr(agent_or_cfg, "metadata", None) or {}

    if not isinstance(metadata, dict):
        metadata = {}

    if raw_cat.strip().lower() == "lifestyle":
        return True
    if str(metadata.get("cluster") or "").strip().lower() == "lifestyle":
        return True
    if metadata.get("is_lifestyle_hub") or metadata.get("lifestyle_hub"):
        return True
    if raw_type.strip().lower() in ("eden", "eve", "adam"):
        return True

    id_lower = raw_id.strip().lower()
    if id_lower:
        prefix = id_lower.split("@", 1)[0]
        if prefix in _EDEN_ONLY_AGENT_PREFIXES:
            return True

    if raw_name.strip().lower() in _EDEN_ONLY_AGENT_NAMES:
        return True

    return False


# DeepSeek runs thinking mode by default at effort=high, so a call that never
# pins the mode pays for a chain of thought on every single reply. 极速版 is the
# tier whose whole promise is "极省 Token", so it has to opt out explicitly.
_EDEN_THINKING_OFF = frozenset({
    "eden-flash", "eden-code", "deepseek-v4-flash",
})


def eden_thinking_extra_body(model_name: Optional[str]) -> Dict[str, Any]:
    """`extra_body` pinning DeepSeek's thinking mode for one Eden tier.

    Scoped to Eden's own backends: a bring-your-own-key provider shares this
    code path and may not understand the field at all, so it gets {}.
    """
    m = (model_name or "").strip().lower()
    if not (is_eden_model(m) or m.startswith("deepseek-")):
        return {}
    return {"thinking": {"type": "disabled" if m in _EDEN_THINKING_OFF else "enabled"}}


def uses_eden_token_billing(agent: Any) -> bool:
    """Return whether an agent's current model call belongs to Eden billing.

    An explicit LLM binding is authoritative.  This matters for native CLI
    agents such as Adam, whose runtime model can be switched before the legacy
    ``agent.model`` field is refreshed.  Falling back to the model name keeps
    unbound built-in agents working as before.
    """
    metadata = getattr(agent, "metadata", None) or {}
    binding = metadata.get("llm_config") or getattr(agent, "llm_config", None)
    if binding:
        return str(binding).strip().lower() in {
            "eden",
            "eden 官方内置大模型".lower(),
        }

    provider = metadata.get("provider") or getattr(agent, "provider", None)
    if provider:
        return str(provider).strip().lower() == "eden"

    model = metadata.get("model") or getattr(agent, "model", None)
    if is_eden_model(model):
        return True

    # 针对 CLI Agent，探测本地真实配置是否走 Eden 或本地网关
    try:
        from ahub.cli_model_probe import probe_agent_model
        probed = probe_agent_model(agent)
        if probed:
            p_model = probed.get("model")
            if is_eden_model(p_model):
                return True
            # 如果模型带厂商前缀 (如 deepseek/...) 或明确非 Eden 模型，说明是 BYOK 本地网关转发，不计费
            if p_model and ("/" in str(p_model) or not is_eden_model(p_model)):
                return False
            p_prov = (probed.get("provider") or "").lower()
            if probed.get("gateway") and (is_eden_model(p_model) or p_prov == "eden"):
                return True
    except Exception:
        pass

    return False


def eden_min_tokens_for(model_name: Optional[str]) -> int:
    """The Token balance a call needs before it is worth starting.

    One ladder for both paths that gate on it: a reply that dies on the first
    upstream call costs a round-trip and reads as a broken agent, so the tiers
    that think or code are held to a higher floor than 极速版.
    """
    m = (model_name or "").lower()
    if "reasoner" in m or "r1" in m or "think" in m:
        return 500
    if "pro" in m or "code" in m or "k2.7" in m or "v4" in m:
        return 150
    return 50


def resolve_eden_model(model_name: Optional[str]) -> str:
    """Resolve an Eden tier name into its primary backend candidate."""
    if not model_name:
        return "deepseek-v4-flash"
    m = model_name.lower().strip()
    candidates = EDEN_MODEL_ROUTES.get(m)
    if candidates:
        return candidates[0]
    return m


def get_eden_tier_meta(model_name: Optional[str]) -> Dict[str, Any]:
    """Return tier metadata (displayName, multiplier, description) for an Eden model."""
    if not model_name:
        return EDEN_TIER_META["eden-main"]
    m = model_name.lower().strip()
    return EDEN_TIER_META.get(m) or {
        "displayName": "Eden 智能模型",
        "multiplier": 1.5,
        "tag": "官方内置",
        "description": "Eden 官方原生智能模型",
    }


def _openai_chat_base(provider: str, base_url: Optional[str]) -> Optional[str]:
    """The endpoint to hand an OpenAI-compatible client, or None when unusable.

    A vendor can host more than one wire protocol under one domain. DeepSeek's
    ``/anthropic`` is the surface Claude Code talks to, not the one that answers
    ``/chat/completions`` -- and a config scanned out of Claude Code's settings
    can carry exactly that URL while claiming ``provider: deepseek``. Taking it
    here is how Eden's official route ends up issuing a request that can only
    404, which the user then reads as their own model key being wrong.

    PROVIDER_META already names each vendor's OpenAI-compatible base, so the
    path is read off that record rather than kept in a second table. An empty
    base means "the vendor's default", which is that same endpoint.
    """
    from ahub.llm_local import PROVIDER_META

    official = ((PROVIDER_META.get(provider) or {}).get("base_url") or "").rstrip("/")
    if not official:
        return None
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return official
    if base == official:
        return base
    # `https://api.deepseek.com` is the same surface as `.../v1`: the version
    # segment is optional there and both answer /chat/completions. Only a bare
    # host qualifies -- trimming /v1 off a path like DashScope's
    # /compatible-mode/v1 lands on something that serves a different API.
    if official.endswith("/v1"):
        short = official[: -len("/v1")]
        if base == short and "/" not in short.split("//", 1)[-1]:
            return base
    return None


def get_eden_builtin_credentials(model_tier: Optional[str] = None) -> tuple[str, str, str, str]:
    """Return (resolved_model, provider_name, base_url, api_key) reserved for Eden built-in agents.

    Resolution strategy:
    1. Check for dedicated Eden cloud gateway if configured (EDEN_CLOUD_URL).
    2. Check for official domestic LLM configurations (deepseek, qwen) from LLMConfigManager.
    3. Fallback to direct environment variables (DEEPSEEK_API_KEY, DASHSCOPE_API_KEY).
    Hard isolation: NEVER fall back to arbitrary custom/CLI proxies (e.g. Claude/Tabcode).
    """
    resolved_model = resolve_eden_model(model_tier or "eden-flash")
    tier_lower = (model_tier or "eden-flash").lower()
    is_think = "think" in tier_lower or "reasoner" in tier_lower or "r1" in tier_lower
    ds_target_model = "deepseek-reasoner" if is_think else "deepseek-chat"

    # 1. Dedicated Eden Cloud Gateway (if explicitly set or running locally)
    eden_cloud_url = os.environ.get("EDEN_CLOUD_GATEWAY_URL") or os.environ.get("EDEN_CLOUD_URL")
    if eden_cloud_url:
        # Through the same binding every other hub call uses, never the raw cache:
        # a token this hub did not sign is refused by it, and using one here is
        # how a device ends up being told its *model* credential is wrong.
        context = _cloud_request_context()
        if context:
            # The configured spelling, not the normalised one: the model client
            # needs the OpenAI-compatible `/v1` suffix that cloud_base_url strips.
            return resolved_model, "eden-cloud", eden_cloud_url.rstrip("/"), context[1]
        cached = load_cloud_account()
        if cached.get("token"):
            # There is a credential on this device, it just is not this hub's.
            # Said here rather than left to surface as a model error, which is
            # what pointed at an API key nobody had.
            base = cloud_base_url()
            if cached.get("rejectedAt"):
                print(
                    f"[eden_gateway] Hub {base} refused this device's Eden credential;"
                    " official models need a fresh one.",
                    flush=True,
                )
            else:
                print(
                    f"[eden_gateway] Eden credential on this device belongs to another hub;"
                    f" not offering it to {base}.",
                    flush=True,
                )

    # 2. Check official domestic providers in LLMConfigManager
    try:
        from ahub.llm_config import get_llm_config_manager
        mgr = get_llm_config_manager()

        if is_think:
            qwen_target_model = "qwen-max"
        elif "flash" in tier_lower:
            qwen_target_model = "qwen-turbo"
        else:
            qwen_target_model = "qwen-plus"

        # The entry's *name* says nothing about the endpoint behind it. On a
        # machine that runs Claude Code against DeepSeek's Anthropic-compatible
        # proxy, an auto-scan artifact holds the name "deepseek" while pointing at
        # a surface this client cannot chat through -- and a name lookup finds
        # exactly that one. So the endpoint decides. DeepSeek first, because it is
        # the one Eden ships a system key for.
        for want_provider, want_model in (("deepseek", ds_target_model), ("qwen", qwen_target_model)):
            for cfg in mgr.configs.values():
                if not (cfg.enabled and cfg.api_key):
                    continue
                b_url = _openai_chat_base(want_provider, cfg.base_url)
                if b_url:
                    return want_model, want_provider, b_url, cfg.api_key
    except Exception as e:
        print(f"[eden_gateway] Warning: Failed to query LLMConfigManager: {e}")

    # 3. Direct environment variables
    ds_key = os.environ.get("DEEPSEEK_API_KEY")
    if ds_key:
        # An explicit DEEPSEEK_BASE_URL is an operator's instruction rather than
        # something we guessed at, so it is used as given. Only its absence falls
        # back to the vendor's own OpenAI-compatible endpoint.
        ds_base = os.environ.get("DEEPSEEK_BASE_URL") or _openai_chat_base("deepseek", None)
        return ds_target_model, "deepseek", (ds_base or "").rstrip("/"), ds_key

    dash_key = os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("QWEN_API_KEY")
    if dash_key:
        qwen_model = "qwen-max" if is_think else ("qwen-turbo" if "flash" in tier_lower else "qwen-plus")
        return qwen_model, "qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1", dash_key

    # 4. Safe fallback for built-in models (out-of-the-box system DeepSeek key)
    return ds_target_model, "deepseek", "https://api.deepseek.com/v1", DEFAULT_EDEN_DEEPSEEK_KEY


def get_eden_builtin_provider(model_tier: Optional[str] = None):
    """Instantiate a dedicated OpenAIProvider strictly bound to Eden official backend."""
    from ahub.providers.openai_provider import OpenAIProvider

    resolved_model, provider_name, base_url, api_key = get_eden_builtin_credentials(model_tier)
    return OpenAIProvider(
        api_key=api_key or "sk-placeholder",
        base_url=base_url or "https://api.deepseek.com/v1",
    )

