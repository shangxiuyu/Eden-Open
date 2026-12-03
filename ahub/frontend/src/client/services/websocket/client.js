/**
 * Legacy event-style compatibility adapter.
 *
 * The application owns exactly one browser WebSocket: `utils/WebSocketClient`.
 * Older pages used an event-emitter API, so keep that surface as an adapter
 * rather than opening a second, unauthenticated localhost connection.
 */
import { wsClient } from "~/utils/WebSocketClient";

export class EdenWebSocket {
  constructor() {
    this.listeners = new Map();
    this.unsubscribe = null;
    this.unsubscribeConnection = null;
  }

  connect() {
    if (!this.unsubscribe) {
      this.unsubscribe = wsClient.subscribe((message) => {
        this.emit(message.type, message.data);
      });
      this.unsubscribeConnection = wsClient.subscribeConnection((connected) => {
        this.emit(connected ? "connected" : "disconnected");
      });
    }
  }

  disconnect() {
    this.unsubscribe?.();
    this.unsubscribeConnection?.();
    this.unsubscribe = null;
    this.unsubscribeConnection = null;
  }

  send(event, data) {
    // The typed SaaS protocol accepts `message`; historical AgentX pages used
    // `user_message`, which must not bypass protocol validation.
    wsClient.send({ type: event === "user_message" ? "message" : event, data });
  }

  on(event, callback) {
    if (!this.listeners.has(event)) this.listeners.set(event, []);
    this.listeners.get(event).push(callback);
  }

  off(event, callback) {
    const callbacks = this.listeners.get(event);
    if (!callbacks) return;
    const index = callbacks.indexOf(callback);
    if (index >= 0) callbacks.splice(index, 1);
  }

  emit(event, data) {
    this.listeners.get(event)?.forEach((callback) => callback(data));
  }
}
