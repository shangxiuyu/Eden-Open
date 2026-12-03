# @ahub/channel-sdk

TypeScript reference SDK for AHub Channel Protocol v1.

Use this when the target runtime is TypeScript/JavaScript and should integrate
AHub as a native channel/plugin instead of vendoring the Python SDK.

## Native Channel Example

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

If the host Node runtime does not expose a global `WebSocket`, inject one:

```ts
import WebSocket from "ws";

const channel = new AHubChannel({
  WebSocket,
  // ...
});
```

Full wire details: `AHUB_CHANNEL_PROTOCOL.md`.
