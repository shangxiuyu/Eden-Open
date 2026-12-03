import re
import os
from pathlib import Path
from typing import Iterable, Optional


def default_agent_username() -> str:
    raw = (
        os.environ.get("AHUB_AGENT_USERNAME")
        or os.environ.get("USER")
        or os.environ.get("LOGNAME")
        or Path.home().name
        or "user"
    )
    return slugify_agent_name(raw)


def default_agent_domain() -> str:
    return f"{default_agent_username()}.ai"


_AGENT_ADDRESS_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9._+-]{0,62}[a-z0-9])?@[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$"
)


def slugify_agent_name(name: str) -> str:
    """Turn a display name into a stable, email-local friendly slug."""
    raw = str(name or "").strip().lower()
    if not raw:
        return "agent"

    # A small hand-maintained alias map keeps important Chinese/local names
    # readable without adding a heavyweight transliteration dependency.
    aliases = {
        "通义千问": "qwen",
        "元宝": "yuanbao",
        "小云雀": "xiaoyunque",
        "鲁班": "luban",
        "豆包": "doubao",
        "智谱清言": "zhipu",
        "文心一言": "ernie",
    }
    if raw in aliases:
        return aliases[raw]

    # Preserve ASCII letters/numbers, convert separators to "-", and drop
    # punctuation that would make poor agent addresses.
    slug = re.sub(r"[^a-z0-9]+", "-", raw)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug or "agent"


def normalize_agent_domain(domain: Optional[str] = None) -> str:
    clean = str(domain or default_agent_domain()).strip().lower()
    clean = clean.removeprefix("@")
    return clean or default_agent_domain()


def is_agent_address(value: str) -> bool:
    return bool(_AGENT_ADDRESS_RE.match(str(value or "").strip().lower()))


def make_agent_address(name: str, domain: Optional[str] = None) -> str:
    return f"{slugify_agent_name(name)}@{normalize_agent_domain(domain)}"


def unique_agent_address(
    name: str,
    existing_ids: Iterable[str] = (),
    domain: Optional[str] = None,
) -> str:
    existing = {str(v or "").strip().lower() for v in existing_ids}
    base_local = slugify_agent_name(name)
    normalized_domain = normalize_agent_domain(domain)
    candidate = f"{base_local}@{normalized_domain}"
    if candidate.lower() not in existing:
        return candidate

    index = 2
    while True:
        candidate = f"{base_local}-{index}@{normalized_domain}"
        if candidate.lower() not in existing:
            return candidate
        index += 1
