"""Pluggable per-agent codecs for the AHub universal connector."""

from ahub.connectors.codecs.base import AgentChunk, AgentCodec

# Registry of codec name -> factory. Kept lazy so importing a codec's heavy
# deps (e.g. agent-client-protocol) only happens when that codec is selected.
CODEC_NAMES = ("stdio_line", "acp")


def build_codec(name: str, *, command: str, cwd: str | None = None,
                env: dict | None = None, runtime_id: str | None = None,
                runtime_path: str | None = None,
                runtime_extra_args: list[str] | None = None,
                agent_name: str | None = None):
    """Instantiate a codec by name. Imports are lazy per-codec."""
    if name == "stdio_line":
        from ahub.connectors.codecs.stdio_line import StdioLineCodec
        return StdioLineCodec(command=command, cwd=cwd, env=env)
    if name == "acp":
        from ahub.connectors.codecs.acp_codec import AcpCodec
        return AcpCodec(
            command=command,
            cwd=cwd,
            env=env,
            runtime_id=runtime_id,
            runtime_path=runtime_path,
            runtime_extra_args=runtime_extra_args,
            agent_name=agent_name,
        )
    raise ValueError(f"unknown codec '{name}' (known: {', '.join(CODEC_NAMES)})")


__all__ = ["AgentChunk", "AgentCodec", "build_codec", "CODEC_NAMES"]
