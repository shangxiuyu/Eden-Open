"""AHub Universal Agent Connector.

A single transport (WebSocket to AHub's /ws/agent/connect) + pluggable
per-agent codecs. Onboarding a new agent type = pick/add a codec, not a new
adapter class in agent_factory. See AGENT_CONNECTOR_DESIGN.md.
"""

from ahub.connectors.codecs.base import AgentChunk, AgentCodec

__all__ = ["AgentChunk", "AgentCodec"]
