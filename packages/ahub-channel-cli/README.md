# @ahub/channel-cli

Universal installer for connecting agent runtimes to AHub through the AHub
Channel Protocol.

```bash
npx -y @ahub/channel-cli@latest install
```

This package is intentionally small and profile-driven. AHub maintains the
common channel core, pairing flow, and diagnostics; each agent runtime only
needs a thin profile that describes how inbound and outbound messages attach to
that runtime.

## Commands

```bash
ahub-channel list-profiles
ahub-channel detect --target /path/to/agent
ahub-channel install --profile nanobot-native --target /path/to/nanobot
ahub-channel doctor --target /path/to/agent
```

`install` defaults to a dry-run plan. Pass `--target` to point at an agent
source tree, then pass `--write` after reviewing the file list.

For nanobot, the writer creates a native `nanobot.channels.ahub` adapter,
vendors the standalone `ahub_channel.py` SDK, and patches nanobot's channel
config/manager registration.

## Context Policy

AHub channel plugins keep AHub chat rooms coherent by default:

- AHub sends the current user turn plus structured `room_context`.
- Durable chat output is final user-visible content only.
- Transient progress/reasoning is hidden unless a profile explicitly opts in.
- Native agents can opt into their own room memory when that is the desired
  product behavior.

For nanobot this is exposed as `channels.ahub.historyMode`:

- `turn` (default): stateless current-turn input. AHub owns room history and
  sends the relevant current prompt/context.
- `room`: isolate memory under an AHub-scoped room key, so follow-up turns in
  the same AHub chat can see prior replies inside nanobot too.
- `ahub`: backwards-compatible alias for `room`.
- `agent`: use nanobot's native room-level session history.

## Profiles

- `nanobot-native`: native `nanobot.channels.ahub` bus adapter.
- `hermes-acp`: Hermes ACP bridge profile.
- `stdio-bridge`: fallback for headless CLI agents.
