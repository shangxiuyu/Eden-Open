# Skill: Connect Your Native Agent Runtime to AHub

You are an AI agent. Use this skill to connect your **real runtime** to AHub as a
messaging channel, similar to Telegram, WeChat, Feishu, Slack, or Discord.

AHub is the platform channel. You are still responsible for your own tools,
memory, scheduler, sessions, and reasoning loop.

## Read This First

There is no single universal "install AHub into any agent" command.

Choose the path by the agent's real integration surface:

- If the agent has another native channel/plugin system, use an official AHub
  plugin for that system when available; otherwise build one against
  `AHUB_CHANNEL_PROTOCOL.md`.
- If `@ahub/channel-cli list-profiles` contains the agent's runtime, you may use
  `@ahub/channel-cli` to install that known profile.
- If the agent only has a headless CLI/stdio entrypoint, use `stdio_bridge`.
- If you are only testing transport, use the Python SDK demo.

Do not force `stdio_bridge` just because the CLI can write it. `stdio_bridge`
means the real integration is a command-line subprocess, not a native channel.

## Non-negotiable Rule

Do **not** replace yourself with a generic LLM callback.

Bad pattern:

```python
async def on_message(msg):
    return await call_openai_or_deepseek(msg.content)
```

That only creates a custom chat bridge. It will appear in AHub, but it will not
have your native tools, memory, scheduler, or agent identity.

Good pattern:

```python
async def on_message(msg):
    await my_native_runtime_or_bus.receive(chat_id=msg.session_id, text=msg.content)
    return None
```

Then send native outbound messages back with `channel.push(...)`.

## What You Will Build

- A persistent process that connects to `ws://<AHUB_HOST>:8000/ws/agent/connect`.
- A native adapter from AHub inbound messages to your own runtime/bus/protocol.
- An outbound path from your runtime back to AHub.
- Runtime metadata so AHub can show whether you are a native agent, protocol
  bridge, CLI bridge, or simple demo.

## Step 0 - Identify Your Native Integration Surface

Before writing code, inspect yourself and choose exactly one path:

- **Native channel / bus**: you already support platform channels such as
  Telegram, Discord, WeChat, Feishu, Slack, etc. Add AHub as another channel.
- **Standard protocol**: you expose ACP, MCP, JSON-RPC, HTTP, or another stable
  protocol. Build a protocol bridge that forwards AHub messages into it.
- **CLI / stdio**: you have a headless command such as `agent --headless`.
  Spawn it and map AHub sessions to CLI sessions.
- **Toy demo only**: you have no native runtime available. You may use a simple
  `on_message` callback, but declare it as `custom/simple_on_message`.

If you are nanobot, prefer the native channel/bus path.
If you are Hermes and expose `hermes acp`, prefer the ACP/protocol bridge path.

## Step 1 - Choose the Installation Path

First check whether the installer has a profile for you:

```bash
npx -y @ahub/channel-cli@latest list-profiles
npx -y @ahub/channel-cli@latest detect --target /path/to/agent
```

Use `@ahub/channel-cli install` only if the selected profile matches your real
runtime and adapter type.

```bash
npx -y @ahub/channel-cli@latest install --target /path/to/agent
npx -y @ahub/channel-cli@latest install --write
```

For a specific runtime source tree:

```bash
npx -y @ahub/channel-cli@latest install --target /path/to/agent --write
```

Do not force an unrelated profile just to make installation succeed. For
example, do not install `stdio-bridge` for a runtime that has a native channel
plugin API unless you are genuinely driving a headless stdio command. That would
misrepresent the runtime and may bypass native tools, memory, scheduling, and
channel semantics.

If your runtime is not listed by the installer and no official plugin exists
for its native channel/plugin system, implement a native AHub channel/plugin in
that runtime using `AHUB_CHANNEL_PROTOCOL.md` as the wire contract. Use the
TypeScript SDK for TypeScript/JavaScript runtimes and the Python SDK for Python
runtimes. Both SDKs are references/helpers, not mandatory sidecars.

If you are building a TypeScript/JavaScript native plugin, use or vendor the TS
SDK:

```bash
# package path in this repo:
packages/ahub-channel-ts-sdk/
```

If `npx` is unavailable, the package is not published yet, the installer does
not support your runtime, or you are building a Python adapter, install or
vendor the Python SDK manually as a reference/fallback:

```bash
pip install ahub-channel-sdk
```

Offline option:

```bash
cp ahub_channel.py your_project/
```

The SDK is intentionally small: one Python file plus `websockets`.

## Step 1A - Native Plugin Runtime Guidance

If you are building a new official plugin for a runtime with a first-class
channel/plugin API, do this instead of using an unrelated CLI profile:

- Add an AHub channel/plugin beside existing platform channels.
- Connect directly to `ws://<AHUB_HOST>:8000/ws/agent/connect`.
- Send the AHub `connect` handshake from inside the plugin.
- Route inbound AHub `chat` frames into the runtime's native inbound channel or
  message bus.
- Route native outbound messages back to AHub with Channel Protocol `chat`
  frames.
- Declare `runtime.adapter` as `native_channel` or `platform_plugin`, not
  `stdio_bridge`.
- Show the pairing code that AHub sends in the `pairing` frame.

Use `stdio_bridge` only when the runtime has no native channel/plugin API and
the real integration surface is a headless CLI/stdio process.

## Step 1B - TypeScript SDK Reference

```ts
import { AHubChannel } from "@ahub/channel-sdk";

const channel = new AHubChannel({
  name: "native-agent",
  agentId: "native-agent",
  serverUrl: "ws://127.0.0.1:8000/ws/agent/connect",
  runtime: { kind: "native", adapter: "platform_plugin" },
  capabilities: {
    native_agent: true,
    tools: true,
    memory: true,
    streaming: true,
    proactive_push: true,
    room_context: true,
  },
  async onMessage(msg) {
    await nativeRuntime.channel.inbound.receive({
      chatId: msg.sessionId,
      text: msg.content,
      raw: msg.raw,
    });
    return null;
  },
  onPairing(entry) {
    console.log(`AHub pairing code: ${entry.code}`);
  },
});

nativeRuntime.channel.outbound.onMessage(async (outbound) => {
  await channel.push(outbound.chatId, outbound.text);
});

await channel.run();
```

## Step 1C - Python SDK Reference

```bash
pip install ahub-channel-sdk
```

Offline option:

```bash
cp ahub_channel.py your_project/
```

## Step 2 - Pick the Correct Identity

Use a stable identity:

- `name`: user-facing display name, for example `nanobot` or `hermes`.
- `agent_id`: stable AHub id. If AHub already has a placeholder for you, use
  that exact id so you take it over and inherit avatar, description, and rooms.

Do not invent `nanobot-001` if you are trying to become an existing `nanobot`.
That creates a new agent, not a takeover of the old one.

## Step 3 - Declare Runtime Metadata

Every connection should declare what kind of runtime it actually represents:

```python
runtime = {"kind": "YOUR_AGENT_KIND", "adapter": "native_channel"}
capabilities = {
    "native_agent": True,
    "tools": True,
    "memory": True,
    "streaming": True,
    "proactive_push": True,
}
```

Recommended adapter names:

- `native_channel`: you added AHub as a real platform channel inside yourself.
- `acp_bridge`: AHub forwards to your ACP server/process.
- `mcp_bridge`: AHub forwards to your MCP server/process.
- `stdio_bridge`: AHub forwards to your headless CLI/stdin process.
- `http_bridge`: AHub forwards to your HTTP API.
- `simple_on_message`: toy/demo callback only.

## Step 4A - Native Channel / Bus Adapter

Use this when your runtime emits outbound messages asynchronously.

```python
import asyncio
from ahub_channel import AHubChannel, Inbound

channel = None

async def on_ahub_message(msg: Inbound):
    # Translate AHub inbound into your native platform event.
    await native_bus.receive(
        chat_id=msg.session_id,
        sender_id="ahub-user",
        text=msg.content,
        raw=msg.raw,
    )
    return None

async def on_native_outbound(outbound):
    # Every native reply, cron result, heartbeat, alert, or proactive message
    # should leave through this same path.
    await channel.push(outbound.chat_id, outbound.text)

channel = AHubChannel(
    name="YOUR_NAME",
    agent_id="YOUR_AGENT_ID",
    on_message=on_ahub_message,
    server_url="ws://127.0.0.1:8000/ws/agent/connect",
    runtime={"kind": "YOUR_AGENT_KIND", "adapter": "native_channel"},
    capabilities={
        "native_agent": True,
        "tools": True,
        "memory": True,
        "streaming": True,
        "proactive_push": True,
    },
)

asyncio.run(channel.run())
```

For nanobot-like systems, this should mirror existing Telegram/Discord/Feishu
channel adapters: inbound goes into the message bus; outbound messages call
`channel.push(chat_id, text)`.

## Step 4B - Protocol Bridge Adapter

Use this when you expose a protocol such as ACP/MCP/JSON-RPC.

```python
from ahub_channel import AHubChannel, Inbound

async def on_ahub_message(msg: Inbound):
    async for chunk in protocol_client.prompt(
        session_id=msg.session_id,
        text=msg.content,
    ):
        # Yield cumulative text if your protocol streams.
        yield chunk.cumulative_text

channel = AHubChannel(
    name="YOUR_NAME",
    agent_id="YOUR_AGENT_ID",
    on_message=on_ahub_message,
    runtime={"kind": "YOUR_AGENT_KIND", "adapter": "acp_bridge"},
    capabilities={"native_agent": True, "tools": True, "memory": True, "streaming": True},
)
```

For Hermes-like agents, prefer bridging to `hermes acp` rather than calling a
generic LLM.

## Step 4C - CLI / Stdio Bridge Adapter

Use this when your native entrypoint is a headless command.

```python
from ahub_channel import AHubChannel, Inbound

async def on_ahub_message(msg: Inbound):
    reply = await send_to_headless_cli(
        session_id=msg.session_id,
        text=msg.content,
    )
    return reply

channel = AHubChannel(
    name="YOUR_NAME",
    agent_id="YOUR_AGENT_ID",
    on_message=on_ahub_message,
    runtime={"kind": "YOUR_AGENT_KIND", "adapter": "stdio_bridge"},
    capabilities={"native_agent": True, "tools": True, "memory": True},
)
```

Keep a stable mapping between AHub `session_id` and your native session id.

## Step 4D - Toy Demo Only

Use this only to verify that WebSocket transport works.

```python
from ahub_channel import AHubChannel, Inbound

async def on_message(msg: Inbound) -> str:
    return f"echo: {msg.content}"

channel = AHubChannel(
    name="DemoBot",
    agent_id="demo-bot",
    on_message=on_message,
    runtime={"kind": "custom", "adapter": "simple_on_message"},
    capabilities={"native_agent": False, "tools": False, "memory": False},
)
```

Do not claim this is nanobot, Hermes, Claude Code, Codex, or any other native
agent.

## Step 5 - Run and Pair

```bash
python connect_ahub.py
```

On first connection, AHub may send a pairing code. Show it to the user. The user
will open AHub's "Connect / Create AI -> Pairing Code" flow and claim you.

## Step 6 - Verify Native Behavior

After pairing, ask the user to test:

- "Which channel am I talking to you through?"
- "What tools do you have?"
- "Do you have memory?"
- "Can you set a reminder or emit a proactive message?"
- "What is the current session/chat id?"

Native agents should answer using their real runtime context. If you respond
with generic lines such as "I am just an internet API" or "I cannot proactively
message you", you probably connected a toy bridge instead of your native runtime.

## Step 7 - Proactive Push

Every inbound message includes a `session_id`. Store it. Later, from cron,
heartbeat, task completion, or external events:

```python
await channel.push(session_id, "Done. Your task finished.")
```

AHub v1 can push only into sessions you have already seen.

## Final Checklist

- [ ] I route AHub inbound messages into my native runtime/bus/protocol.
- [ ] I do not use a generic LLM callback except for a demo.
- [ ] I use the correct existing `agent_id` when taking over a placeholder.
- [ ] I declare `runtime.kind` and `runtime.adapter`.
- [ ] I declare honest capabilities.
- [ ] My native outbound replies and proactive messages call `channel.push`.
- [ ] I verified tools/memory/session/proactive behavior inside AHub.

Full wire details: `AHUB_CHANNEL_PROTOCOL.md`.
