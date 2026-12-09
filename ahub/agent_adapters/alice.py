"""Alice agent adapter (backward-compatibility wrapper for EdenAdapter)."""

from ahub.agent_adapters.eden import (
    EdenAdapter,
    EDEN_DEFAULT_SYSTEM_PROMPT as ALICE_DEFAULT_SYSTEM_PROMPT,
)


class AliceAdapter(EdenAdapter):
    """Compatibility-named Eden dispatcher owned by the Alice module."""

__all__ = ["EdenAdapter", "AliceAdapter", "ALICE_DEFAULT_SYSTEM_PROMPT"]
