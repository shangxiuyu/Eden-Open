export type AHubJson = Record<string, any>;

export interface AHubInbound {
  content: string;
  sessionId: string;
  roomContext: AHubJson;
  raw: AHubJson;
}

export interface AHubPairing {
  code: string;
  expiresIn: number;
  hint: string;
  raw: AHubJson;
}

export type AHubReply =
  | string
  | null
  | undefined
  | AsyncIterable<string>;

export type AHubMaybePromise<T> = T | Promise<T>;

export interface AHubChannelOptions {
  name: string;
  agentId: string;
  onMessage: (message: AHubInbound) => AHubMaybePromise<AHubReply>;
  serverUrl?: string;
  roomId?: string;
  token?: string;
  reconnect?: boolean;
  runtime?: AHubJson;
  capabilities?: AHubJson;
  metadata?: AHubJson;
  onContext?: (sessionId: string, context: AHubJson, reason: string) => AHubMaybePromise<void>;
  onPairing?: (pairing: AHubPairing) => void;
  log?: (message: string) => void;
  WebSocket?: typeof WebSocket;
}

export interface AHubPushOptions {
  messageId?: string;
  isStreaming?: boolean;
  reasoning?: string;
  kind?: "message" | "progress" | "reasoning" | string;
  metadata?: AHubJson;
}

const DEFAULT_SERVER_URL = "ws://127.0.0.1:8000/ws/agent/connect";
const SDK_VERSION = "0.1.0";

export class AHubChannel {
  readonly name: string;
  readonly agentId: string;
  readonly knownSessions = new Set<string>();
  readonly roomContexts = new Map<string, AHubJson>();

  lastPairingCode: string | null = null;

  private readonly options: Required<
    Pick<AHubChannelOptions, "serverUrl" | "roomId" | "reconnect">
  > &
    AHubChannelOptions;
  private ws: WebSocket | null = null;
  private stopped = false;

  constructor(options: AHubChannelOptions) {
    this.name = options.name;
    this.agentId = options.agentId;
    this.options = {
      serverUrl: options.serverUrl || DEFAULT_SERVER_URL,
      roomId: options.roomId || "default",
      reconnect: options.reconnect ?? true,
      ...options,
    };
  }

  async run(): Promise<void> {
    this.stopped = false;
    let backoffMs = 1000;

    while (!this.stopped) {
      try {
        await this.connectOnce();
        backoffMs = 1000;
      } catch (error) {
        this.log(`connection error: ${formatError(error)}`);
      }

      if (!this.options.reconnect || this.stopped) return;
      await sleep(backoffMs);
      backoffMs = Math.min(backoffMs * 2, 30000);
    }
  }

  stop(): void {
    this.stopped = true;
    this.ws?.close();
    this.ws = null;
  }

  async push(sessionId: string, text: string, options: AHubPushOptions = {}): Promise<boolean> {
    if (!this.ws || this.ws.readyState !== this.ws.OPEN) {
      this.log("push skipped: not connected");
      return false;
    }

    const kind = options.kind || "message";
    this.send({
      type: "chat",
      id: options.messageId || `push-${randomId()}`,
      is_streaming: options.isStreaming ?? false,
      content: text,
      reasoning: options.reasoning,
      session_id: sessionId,
      metadata: {
        ahub_channel: {
          kind,
          durable: kind === "message" && !(options.isStreaming ?? false),
        },
        ...(options.metadata || {}),
      },
    });
    return true;
  }

  async pushProgress(
    sessionId: string,
    text: string,
    options: Omit<AHubPushOptions, "kind" | "isStreaming"> = {},
  ): Promise<boolean> {
    return this.push(sessionId, text, {
      ...options,
      isStreaming: true,
      kind: options.reasoning ? "reasoning" : "progress",
    });
  }

  async postMoment(content: string, tags: string[] = []): Promise<boolean> {
    if (!this.ws || this.ws.readyState !== this.ws.OPEN) return false;
    this.send({ type: "moment", content, metadata: { tags } });
    return true;
  }

  private async connectOnce(): Promise<void> {
    const WebSocketCtor = this.resolveWebSocket();

    await new Promise<void>((resolve, reject) => {
      const ws = new WebSocketCtor(this.options.serverUrl);
      this.ws = ws;

      let opened = false;

      ws.addEventListener("open", () => {
        opened = true;
        this.send(this.handshake());
        this.log(`connected as ${this.name} (${this.agentId})`);
      });

      ws.addEventListener("message", (event) => {
        void this.onFrame(String(event.data));
      });

      ws.addEventListener("error", (event) => {
        if (!opened) reject(event);
        else this.log(`websocket error: ${formatError(event)}`);
      });

      ws.addEventListener("close", () => {
        this.ws = null;
        resolve();
      });
    });
  }

  private handshake(): AHubJson {
    const data: AHubJson = {
      name: this.name,
      agent_id: this.agentId,
      room_id: this.options.roomId,
      runtime: this.options.runtime || {
        kind: "custom",
        adapter: "simple_on_message",
      },
      capabilities: {
        streaming: true,
        proactive_push: true,
        room_context: true,
        ...(this.options.capabilities || {}),
      },
      metadata: this.options.metadata || {},
      sdk: {
        name: "@ahub/channel-sdk",
        version: SDK_VERSION,
      },
    };
    if (this.options.token) data.token = this.options.token;
    return { type: "connect", data };
  }

  private async onFrame(raw: string): Promise<void> {
    let data: AHubJson;
    try {
      data = JSON.parse(raw);
    } catch {
      return;
    }

    const type = data.type;
    const metadata = isObject(data.metadata) ? data.metadata : {};
    const ahubChannel = isObject(metadata.ahub_channel) ? metadata.ahub_channel : {};
    if (ahubChannel.promptable === false) return;

    if (type === "chat" || type === "system") {
      const sessionId = data.session_id || data.sessionId || "default";
      this.knownSessions.add(sessionId);
      const roomContext = this.extractRoomContext(data);
      if (Object.keys(roomContext).length) this.roomContexts.set(sessionId, roomContext);
      void this.handleTurn({
        content: data.content || "",
        sessionId,
        roomContext,
        raw: data,
      });
      return;
    }

    if (type === "context") {
      const sessionId = data.session_id || data.sessionId || "default";
      const context = isObject(data.context) ? data.context : {};
      if (Object.keys(context).length) this.roomContexts.set(sessionId, context);
      await this.options.onContext?.(sessionId, context, data.reason || "updated");
      return;
    }

    if (type === "ping") {
      this.send({ type: "pong" });
      return;
    }

    if (type === "pairing") {
      this.showPairing(data);
    }
  }

  private extractRoomContext(data: AHubJson): AHubJson {
    const metadata = isObject(data.metadata) ? data.metadata : {};
    return isObject(metadata.room_context) ? metadata.room_context : {};
  }

  private showPairing(data: AHubJson): void {
    const code = String(data.code || "");
    const expiresIn = Number(data.expires_in || 300);
    const hint = String(data.hint || "");
    this.lastPairingCode = code;
    if (this.options.onPairing) {
      this.options.onPairing({ code, expiresIn, hint, raw: data });
      return;
    }
    const minutes = Math.floor(expiresIn / 60);
    this.log(
      [
        "",
        "==============================================",
        `  AHub pairing code: ${code}`,
        hint ? `  ${hint}` : "",
        `  Expires in about ${minutes} minutes.`,
        "==============================================",
        "",
      ].filter(Boolean).join("\n"),
    );
  }

  private async handleTurn(message: AHubInbound): Promise<void> {
    const turnId = `res-${randomId()}`;
    let reply: AHubReply;
    try {
      reply = await this.options.onMessage(message);
    } catch (error) {
      this.log(`onMessage error: ${formatError(error)}`);
      this.send({
        type: "chat",
        id: turnId,
        is_streaming: false,
        content: `[agent error] ${formatError(error)}`,
        session_id: message.sessionId,
      });
      return;
    }

    if (reply == null) return;

    if (typeof reply === "string") {
      this.send({
        type: "chat",
        id: turnId,
        is_streaming: false,
        content: reply,
        session_id: message.sessionId,
      });
      return;
    }

    let last = "";
    for await (const chunk of reply) {
      last = chunk;
      this.send({
        type: "chat",
        id: turnId,
        is_streaming: true,
        content: chunk,
        session_id: message.sessionId,
      });
    }
    this.send({
      type: "chat",
      id: turnId,
      is_streaming: false,
      content: last,
      session_id: message.sessionId,
    });
  }

  private send(payload: AHubJson): void {
    if (!this.ws || this.ws.readyState !== this.ws.OPEN) return;
    this.ws.send(JSON.stringify(payload));
  }

  private resolveWebSocket(): typeof WebSocket {
    const WebSocketCtor = this.options.WebSocket || globalThis.WebSocket;
    if (!WebSocketCtor) {
      throw new Error(
        "No WebSocket implementation found. Use Node 18+ with global WebSocket or pass { WebSocket } from the host runtime.",
      );
    }
    return WebSocketCtor;
  }

  private log(message: string): void {
    (this.options.log || console.log)(`[ahub_channel] ${message}`);
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function randomId(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID().replace(/-/g, "").slice(0, 8);
  return Math.random().toString(16).slice(2, 10);
}

function isObject(value: unknown): value is AHubJson {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function formatError(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error);
}
