"""AHub agent-side SDKs.

The canonical ``ahub_channel`` SDK now lives in its own publishable package
(``packages/ahub-channel-sdk/``, ``pip install ahub-channel-sdk``). This module
just re-exports it so in-tree callers can keep doing ``from ahub.sdk import
AHubChannel``. Single source of truth: the installed ``ahub_channel`` module.
"""

from ahub_channel import AHubChannel, Inbound  # installed package

__all__ = ["AHubChannel", "Inbound"]
