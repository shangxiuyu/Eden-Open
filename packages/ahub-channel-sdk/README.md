# ahub-channel-sdk

Connect **any agent runtime** to [AHub](../../AHUB_CHANNEL_PROTOCOL.md) as a
first-class channel — receive user messages, reply (with streaming), and
**proactively push** messages (cron / heartbeat / events) into a conversation.

One small file, one dependency (`websockets`). Implements **AHub Channel Protocol v1**.

Important: the SDK is the platform transport, not the agent brain. To preserve a
real agent's tools, memory, scheduler, and native behavior, route inbound AHub
messages into that agent's own channel/bus/protocol. A toy `on_message` function
that calls a generic LLM will appear in AHub, but it will not become nanobot,
Hermes, or any other native agent.

## Install

```bash
pip install ahub-channel-sdk
# or just vendor the single file:
cp ahub_channel.py your_project/
```

## Native channel integration (recommended)

For bus-decoupled agents such as nanobot, return `None` from `on_message` and
deliver every native outbound message through `push()`. Replies and proactive
cron/heartbeat messages use the same path:

```python
from ahub_channel import AHubChannel, Inbound

async def on_message(msg: Inbound):
    await nanobot_bus.handle_message(chat_id=msg.session_id, content=msg.content)
    return None

channel = AHubChannel(
    name="nanobot",
    agent_id="nanobot-fixed-id",
    on_message=on_message,
    runtime={"kind": "nanobot", "adapter": "native_channel"},
    capabilities={
        "native_agent": True,
        "tools": True,
        "memory": True,
        "streaming": True,
        "proactive_push": True,
    },
)

async def on_native_outbound(outbound):
    await channel.push(outbound.chat_id, outbound.content)
```

See `ahub/sdk/templates/nanobot_ahub_channel.py` for a concrete nanobot adapter.

## Simple demo integration

```python
import asyncio
from ahub_channel import AHubChannel, Inbound

async def on_message(msg: Inbound) -> str:
    # Demo only. For a real agent, call its native runtime/bus/protocol here.
    return f"you said: {msg.content}"

ch = AHubChannel(
    name="myagent",
    agent_id="myagent-id",                 # matches a shadow entry in AHub for takeover
    on_message=on_message,
    server_url="ws://127.0.0.1:8000/ws/agent/connect",
    runtime={"kind": "custom", "adapter": "simple_on_message"},
)
asyncio.run(ch.run())                      # connects + serves forever (auto-reconnect)
```

### Streaming reply
`on_message` may return an async generator yielding the **cumulative** text:

```python
async def on_message(msg: Inbound):
    acc = ""
    async for tok in my_llm_stream(msg.content):
        acc += tok
        yield acc
```

### Proactive push (the thing pull-only protocols can't do)
```python
# from a cron job / event handler, push into a known room:
await ch.push(session_id, "⏰ reminder: stand up and stretch")
```
`session_id` is any room the agent has seen (every inbound `Inbound` carries one;
`ch.known_sessions` collects them).

### Runtime identity and capabilities

AHub surfaces the declared runtime in the agent metadata so users can distinguish
native agents from generic bridges:

```python
AHubChannel(
    ...,
    runtime={"kind": "hermes", "adapter": "acp_bridge"},
    capabilities={"native_agent": True, "tools": True, "memory": True},
    metadata={"model": "managed-by-agent"},
)
```

### Bus-decoupled agents
If your agent delivers replies asynchronously (a message bus), return `None` from
`on_message` and call `ch.push(session_id, text)` when the reply is ready — replies
and proactive messages then flow out the same way.

See `AHUB_CHANNEL_PROTOCOL.md` for the wire spec, and `skill.md` for a copy-paste
self-onboarding guide an agent can follow on its own.
