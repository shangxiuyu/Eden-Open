# Eden Pi Runtime

This package hosts Eden's JSONL sidecar for `pi_agent` connections.

One Node process serves one Eden room. The process keeps Pi's `Agent` state for
that room, receives one user message per stdin line, and emits Eden-compatible
chat events as JSON Lines on stdout.

The sidecar is launched by `ahub.agent_factory`. It expects these environment
variables:

- `PI_MODEL`, `PI_API_KEY`, `PI_BASE_URL`
- `PI_SYSTEM_PROMPT`
- `PI_MAX_TURNS` (optional, defaults to 25; capped at 64)
- `PI_FILESYSTEM_ENABLED`, `PI_SHELL_ENABLED`
- `PI_MCP_SERVERS_JSON`
- `PI_SKILLS_JSON`

Filesystem operations are contained to the sidecar's current working directory,
including symlink checks. Shell access is disabled unless explicitly enabled by
the agent policy. When enabled, shell commands run with that directory as their
working directory and a reduced environment, but they are not an operating
system sandbox.

`PI_MCP_SERVERS_JSON` accepts standard `mcpServers` configuration. The sidecar
connects to local stdio and Streamable HTTP servers once per Eden room, exposes
their discovered tools to Pi, and preserves the MCP session for that room.
`startup_calls` on an individual MCP spec run after connection.

`PI_SKILLS_JSON` is prepared by Eden from selected local `SKILL.md` folders.
Pi receives their instructions, can read files inside those folders through
skill-scoped tools, and can run a supported script inside a selected Skill only
when the Agent has explicitly enabled shell access.

Each stdin input is bounded to a finite number of internal Pi turns. This stops
an accidental tool-call chain from continuing without another user request.
