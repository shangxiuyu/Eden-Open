/**
 * useWebSocket Hook - WebSocket 连接管理
 *
 * 管理 WebSocket 连接和消息处理
 */

import { useEffect, useState, useCallback, useRef } from "react";
import { wsClient } from "~/utils/WebSocketClient";
import type { WSMessage } from "@shared/types";

/**
 * @param onMessage Optional handler invoked for EVERY incoming message. Prefer
 *   this over `lastMessage` for side effects: `lastMessage` is a single slot and
 *   silently drops a message when two arrive in the same tick. The handler is
 *   delivered every message reliably. The latest closure is always used (via a
 *   ref), so you can pass an inline function without causing re-subscription.
 */
export function useWebSocket(onMessage?: (message: WSMessage) => void) {
  // Kept for backward compatibility. Lossy by design — do not use for side
  // effects that must not be missed; pass `onMessage` instead.
  const [lastMessage, setLastMessage] = useState<WSMessage | null>(null);

  const handlerRef = useRef(onMessage);
  handlerRef.current = onMessage;

  // Single subscription: delivers every message to the handler (reliable). Only
  // keep `lastMessage` hot for legacy callers that actually read it; otherwise a
  // passive caller would re-render on every streaming chunk.
  useEffect(() => {
    const unsubscribe = wsClient.subscribe((message: WSMessage) => {
      handlerRef.current?.(message);
      if (!handlerRef.current) {
        setLastMessage(message);
      }
    });
    return () => {
      unsubscribe();
    };
  }, []);

  const sendMessage = useCallback((message: WSMessage) => {
    wsClient.send(message);
  }, []);

  return {
    sendMessage,
    lastMessage,
  };
}
