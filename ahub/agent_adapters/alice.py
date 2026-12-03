"""Alice agent adapter (backward-compatibility wrapper for AdamAdapter)."""

from ahub.agent_adapters.adam import (
    AdamAdapter,
    ADAM_DEFAULT_SYSTEM_PROMPT as ALICE_DEFAULT_SYSTEM_PROMPT,
)


class AliceAdapter(AdamAdapter):
    """Compatibility-named Adam dispatcher owned by the Alice module."""

__all__ = ["AdamAdapter", "AliceAdapter", "ALICE_DEFAULT_SYSTEM_PROMPT"]
