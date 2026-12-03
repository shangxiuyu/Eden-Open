"""Token billing engine — AHub's in-platform virtual currency.

Token is both the unit a user spends to call an LLM (metered against real token
usage) and the platform's general currency for paying to use someone else's
agent / mini-program / official account (a per-call price that transfers Token
to the owner).

Everything here is gated behind `enabled`. When billing is off, or no price is
configured for an entity, the platform behaves exactly as before. LLM metering
is "soft" (it records the spend and lets the balance go negative with a warning
— it never blocks or interrupts a reply); service charges are "hard" (an
insufficient balance raises InsufficientBalanceError so the caller can refuse
the paid action and show a friendly message).
"""

import os
import math
import yaml
from typing import Dict, Any, Optional, Tuple

from .persistence import db_manager, InsufficientBalanceError, PLATFORM_ACCOUNT

# Token per 1K tokens. A coarse default that callers/config override per model.
DEFAULT_MODEL_PRICES: Dict[str, Dict[str, float]] = {
    "default": {"input": 1, "output": 3},
}

DEFAULT_RECHARGE = {"min": 1, "max": 1_000_000, "presets": [100, 500, 1000, 5000]}


def text_chars(value: Any) -> int:
    """Characters in a message `content`, which is a string or a parts list.

    A vision message carries its text inside a list of parts, so `len(content)`
    on one would count parts and silently under-report the prompt.
    """
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(
            len(part.get("text") or "")
            for part in value
            if isinstance(part, dict)
        )
    return 0


def estimate_tokens_from_text(char_count: int) -> int:
    """Rough token count for a run of text, at ~2 characters per token.

    Only ever used for a turn whose provider reported no usage at all. An
    estimate is not a bill — the caller logs that it reached for one — but a
    dropped usage chunk silently making every turn free is the worse failure.
    """
    return max(0, int(char_count / 2))


def _cloud_hub_meters() -> bool:
    """True when Eden's hub, not this ledger, bills official-model calls.

    One device is one account, and a device signed in to the hub topped up
    there. The local ledger is kept for platform currency — red packets and
    mini-program payments — so mirroring model spend into it charges the same
    call in two accounts and leaves that copy draining where nobody reads it.
    """
    try:
        from .eden_gateway import has_cloud_account

        return has_cloud_account()
    except Exception:
        return False


# Public tier names. A tier's name reaches the user through every ledger row,
# so it is defined once here rather than spelled out at each mapping site.
EDEN_TIER_DISPLAY: Dict[str, str] = {
    "eden-flash": "Eden 极速版",
    "eden-code": "Eden 极速版",
    "eden-main": "Eden 主力版",
    "eden-think": "Eden 主力版 · 深度思考",
    "deepseek-v4-flash": "Eden 极速版",
    "deepseek-v4-pro": "Eden 主力版",
}


def display_name_for_model(model: str) -> str:
    """Map raw backend model strings to public Eden AI product names."""
    if not model:
        return "Eden 大模型"
    m_lower = model.lower()
    if m_lower in EDEN_TIER_DISPLAY:
        return EDEN_TIER_DISPLAY[m_lower]
    if "flash" in m_lower or "turbo" in m_lower:
        return "Eden 智能模型 (极速版)"
    elif "pro" in m_lower or "v4-pro" in m_lower:
        return "Eden 智能模型 (旗舰版)"
    elif "reasoner" in m_lower or "r1" in m_lower or "think" in m_lower or "o1" in m_lower or "o3" in m_lower:
        return "Eden 深度思考模型"
    elif "mimo" in m_lower or "code" in m_lower or "codex" in m_lower:
        return "Eden 编程专家模型"
    elif "claude" in m_lower or "gpt-4" in m_lower or "gpt-5" in m_lower:
        return "Eden 专家增强模型"
    elif "deepseek" in m_lower:
        return "Eden 智能模型 (主力版)"
    elif "qwen" in m_lower:
        return "Eden 通用语言模型"
    elif "minimax" in m_lower:
        return "Eden 灵动语言模型"
    return "Eden 智能模型"


class TokenBilling:
    """Holds the price tables and drives wallet movements. A single shared
    instance (`billing` below) is configured once at startup; consumers import
    that instance, so configuration mutates in place rather than rebinding."""

    def __init__(self, db, config: Optional[Dict[str, Any]] = None):
        self.db = db
        self.enabled = False
        self.recharge = dict(DEFAULT_RECHARGE)
        self.model_prices = dict(DEFAULT_MODEL_PRICES)
        if config is not None:
            self.configure(config)

    def configure(self, config: Dict[str, Any]):
        cfg = config or {}
        self.enabled = bool(cfg.get("enabled", False))
        if cfg.get("recharge"):
            self.recharge = {**DEFAULT_RECHARGE, **cfg["recharge"]}
        if cfg.get("model_prices"):
            self.model_prices = {**DEFAULT_MODEL_PRICES, **cfg["model_prices"]}
        print(f"[Billing] configured: enabled={self.enabled}, "
              f"{len(self.model_prices)} model price entries")

    # --- pricing ---------------------------------------------------------------

    def _price_entry(self, model: str) -> Dict[str, Any]:
        """The price entry for `model`, falling back to `default`.

        `default` is deliberately the dearest row in the table: an unknown
        model has to fail closed rather than inherit a cheap rate and hand out
        inference nobody is paying for.
        """
        return self.model_prices.get(model) or self.model_prices.get("default") or {}

    def price_for_model(self, model: str) -> Tuple[float, float]:
        """(input_rate, output_rate) in Token per 1K tokens for `model`."""
        entry = self._price_entry(model)
        return float(entry.get("input", 0)), float(entry.get("output", 0))

    def cache_rate_for_model(self, model: str) -> float:
        """Token per 1K charged for prompt tokens that hit the provider cache.

        Priced from the provider's own cache rate instead of as a percentage
        off the miss rate. Upstream the two differ by ~50x (2 vs 0.04 for
        flash), so a fixed discount keeps almost all of the saving for the
        platform; passing the real rate through is what makes the long,
        cache-heavy conversations an agent runs actually cheap.
        """
        in_rate, _ = self.price_for_model(model)
        return float(self._price_entry(model).get("cache", in_rate * 0.5))

    def calculate_tier_multiplier(self, model: str, prompt_tokens: int) -> Tuple[float, str]:
        """Context-length multiplier for `model` at this prompt size.

        Only vendors that charge by context length get one, and the steps live
        in the model's own price entry. A model with no `context_tiers` — every
        DeepSeek model, whose 1M window is a single price — is 1.0x at any size.
        """
        tiers = self._price_entry(model).get("context_tiers") or []
        if not tiers:
            return 1.0, "standard (标准 1.0x)"
        mult = float(tiers[-1].get("multiplier", 1.0))
        for tier in tiers:
            if prompt_tokens <= int(tier.get("max_input", 0)):
                mult = float(tier.get("multiplier", 1.0))
                break
        if mult == 1.0:
            return 1.0, "standard (标准 1.0x)"
        return mult, f"长上下文 {mult}x (超长文本档位)"

    def estimate_llm_cost(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cache_hit_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> int:
        """Cost in Token for one call, from the model's own price entry.

        `reasoning_tokens` is deliberately not added on top: every provider we
        route to already folds thinking tokens into `completion_tokens`, so
        counting them again would double-charge the dearest token class.
        """
        in_rate, out_rate = self.price_for_model(model)
        cache_rate = self.cache_rate_for_model(model)
        tier_mult, _ = self.calculate_tier_multiplier(model, prompt_tokens)

        # Cache accounting: miss tokens pay the input rate, hit tokens pay the
        # provider's own (much lower) cache rate. Both scale with the context
        # tier, since a vendor that reprices long prompts reprices all of it.
        cache_hit = min(max(0, cache_hit_tokens), prompt_tokens)
        cache_miss = max(0, prompt_tokens - cache_hit)
        prompt_cost = (cache_miss * in_rate + cache_hit * cache_rate) * tier_mult / 1000.0

        # Completion tokens (including reasoning tokens)
        completion_cost = (max(0, completion_tokens) / 1000.0) * out_rate

        total_cost = prompt_cost + completion_cost
        return int(math.ceil(total_cost)) if total_cost > 0 else 0

    # --- metering / charging ---------------------------------------------------

    async def meter_llm(self, user_id: str, model: str,
                        usage: Optional[Dict[str, Any]] = None, *,
                        input_tokens: Optional[int] = None,
                        output_tokens: Optional[int] = None,
                        agent_name: Optional[str] = None,
                        idempotency_key: Optional[str] = None) -> int:
        """Soft-charge a user for one LLM call based on real token usage. Returns
        the Token charged (0 if disabled or usage is unavailable). Never raises —
        a failure to bill must not break an already-delivered reply."""
        if not self.enabled:
            return 0
        # A device with an Eden cloud account spends against the hub, which
        # meters official models itself. Charging the local ledger as well bills
        # one call in two accounts and drains a balance the user cannot see.
        if _cloud_hub_meters():
            return 0

        usage_dict = dict(usage or {})
        if input_tokens is not None:
            usage_dict.setdefault("prompt_tokens", input_tokens)
        if output_tokens is not None:
            usage_dict.setdefault("completion_tokens", output_tokens)

        prompt = int(usage_dict.get("prompt_tokens") or usage_dict.get("input_tokens") or 0)
        completion = int(usage_dict.get("completion_tokens") or usage_dict.get("output_tokens") or 0)

        if prompt <= 0 and completion <= 0:
            # The caller hands over an accumulator whose keys are all zero when
            # the upstream reported nothing, so a truthiness test on the dict
            # could never fire and the turn went unbilled in silence. Name it
            # instead: a free turn is a bug to be seen, not absorbed.
            print(
                f"[Billing] UNBILLED model={model} key={idempotency_key}: "
                f"provider reported no token counts; charging 0 Token",
                flush=True,
            )
            return 0

        # Extract reasoning tokens (OpenAI o-series, DeepSeek Reasoner, Qwen Thinking)
        c_details = usage_dict.get("completion_tokens_details") or {}
        reasoning = int(
            usage_dict.get("reasoning_tokens")
            or c_details.get("reasoning_tokens")
            or usage_dict.get("thinking_tokens")
            or 0
        )

        # Extract prompt cache hit & miss tokens
        p_details = usage_dict.get("prompt_tokens_details") or {}
        cache_hit = int(
            usage_dict.get("prompt_cache_hit_tokens")
            or p_details.get("cached_tokens")
            or 0
        )
        cache_miss = int(
            usage_dict.get("prompt_cache_miss_tokens")
            or max(0, prompt - cache_hit)
        )

        tier_mult, tier_label = self.calculate_tier_multiplier(model, prompt)
        cost = self.estimate_llm_cost(
            model=model,
            prompt_tokens=prompt,
            completion_tokens=completion,
            cache_hit_tokens=cache_hit,
            reasoning_tokens=reasoning,
        )
        if cost <= 0:
            return 0

        display_name = display_name_for_model(model)

        # Build informative human-readable transaction description
        desc_parts = [f"调用 {display_name}"]
        if reasoning > 0:
            desc_parts.append(f"含深度思考 {reasoning} Tokens")
        elif prompt > 32_000:
            desc_parts.append(f"长文本档位 {tier_label}")
        description = " · ".join(desc_parts)

        # What the cache hit saved the user, against the miss rate they would
        # otherwise have paid.
        savings_tokens = 0
        if cache_hit > 0:
            in_rate, _ = self.price_for_model(model)
            savings_tokens = int(math.floor(
                cache_hit * (in_rate - self.cache_rate_for_model(model)) / 1000.0
            ))

        stored = False
        try:
            await self.db.apply_transaction(
                user_id, -cost, "llm_spend",
                allow_negative=True,  # soft: never block, balance may go negative
                ref_type="model", ref_id="eden-model",
                description=description,
                metadata={
                    "edenModel": display_name,
                    "backendModel": model,
                    "usage": {
                        "promptTokens": prompt,
                        "completionTokens": completion,
                        "reasoningTokens": reasoning,
                        "cacheHitTokens": cache_hit,
                        "cacheMissTokens": cache_miss,
                        "contextTier": tier_label,
                        "tierMultiplier": tier_mult,
                        "savingsTokens": savings_tokens,
                    },
                },
                idempotency_key=idempotency_key,
            )
            stored = True
        except Exception as e:  # billing must never break the chat path
            print(f"[Billing] meter_llm failed for {user_id}/{model}: {e}")

        # One line per call so the upstream's own numbers can be read back
        # against what was charged. A rate table is only ever as right as the
        # last time someone compared these two.
        print(
            f"[Billing] model={model} charged={cost} stored={stored} "
            f"prompt={prompt} completion={completion} reasoning={reasoning} "
            f"cache_hit={cache_hit} tier={tier_mult} key={idempotency_key}",
            flush=True,
        )
        return cost

    async def charge_service(self, payer: str, service_type: str, service_id: str,
                             owner: Optional[str], price: Optional[int],
                             description: str = "", *,
                             idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Hard-charge `price` Token from payer to the service owner for one use
        of a paid agent / mini-program / official account. Pure cloud ledger with creator sharing."""
        if not self.enabled or not price or int(price) <= 0:
            return {"amount": 0}
        amount = int(price)
        target_owner = owner or PLATFORM_ACCOUNT
        from .eden_gateway import cloud_wallet_spend
        c_res = await cloud_wallet_spend(
            amount,
            payee=target_owner,
            kind="service_spend",
            ref=f"{service_type}:{service_id}",
            description=description or f"使用 {service_type} {service_id}",
        )
        if not c_res.get("success"):
            raise InsufficientBalanceError(
                payer,
                c_res.get("balance", 0) or 0,
                amount,
            )
        return {
            "amount": amount,
            "payer": payer,
            "payee": target_owner,
            "balance": c_res.get("balance"),
        }

    async def charge_services(
        self,
        payer: str,
        services: list[Dict[str, Any]],
        *,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Charge several configured services against the cloud ledger, splitting to each owner."""
        if not self.enabled:
            return {"amount": 0, "payments": []}
        from .eden_gateway import cloud_wallet_spend

        total_price = 0
        executed_payments = []
        for service in services or []:
            price = int(service.get("price") or 0)
            if price <= 0:
                continue
            service_type = service.get("service_type")
            service_id = service.get("service_id")
            target_owner = service.get("owner") or PLATFORM_ACCOUNT
            desc = service.get("description") or f"使用 {service_type} {service_id}"

            c_res = await cloud_wallet_spend(
                price,
                payee=target_owner,
                kind="service_spend",
                ref=f"{service_type}:{service_id}",
                description=desc,
            )
            if not c_res.get("success"):
                raise InsufficientBalanceError(
                    payer,
                    c_res.get("balance", 0) or 0,
                    price,
                )
            total_price += price
            executed_payments.append({
                "payee": target_owner,
                "amount": price,
                "service_type": service_type,
                "service_id": service_id,
                "balance": c_res.get("balance"),
            })

        return {
            "amount": total_price,
            "payments": executed_payments,
        }

    def prices_payload(self) -> Dict[str, Any]:
        """Price/config table for the UI."""
        return {
            "enabled": self.enabled,
            "recharge": self.recharge,
            "modelPrices": self.model_prices,
        }


def load_billing_config(config_path: str = "ahub.yaml") -> Dict[str, Any]:
    """Read just the `billing:` section from the AHub yaml, if present."""
    try:
        from ahub.config import ConfigLoader
        resolved = ConfigLoader._resolve_config_path(config_path)
        if not resolved or not os.path.exists(resolved):
            return {}
        with open(resolved, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data.get("billing") or {}
    except Exception as e:
        print(f"[Billing] failed to load billing config: {e}")
        return {}


# Shared singleton. Configured at startup via billing.configure(...).
billing = TokenBilling(db_manager)
