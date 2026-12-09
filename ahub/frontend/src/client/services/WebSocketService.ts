/**
 * WebSocket Service - WebSocket 业务逻辑处理
 *
 * 负责监听 WebSocket 消息并更新全局状态
 */

import { wsClient } from "~/utils/WebSocketClient";
import { useEdenStore } from "~/store/useEdenStore";
import { useUiSettingsStore } from "@/store/uiSettingsStore";
import { useMemoStore } from "@/store/memoStore";
import { groupsAPI } from "@/services/api/groups";
import { NotificationService } from "@/services/NotificationService";
import type {
  WSMessage,
  SessionListResponse,
  MessageHistoryResponse,
  Session,
  Moment,
} from "@shared/types";
import { hasSameSessionScope } from "~/utils/sessionCreation";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: any[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

// Rendering a complete Markdown message for every incoming token is more
// expensive than the transport itself. 30fps still feels continuous while
// reserving enough main-thread time for input, layout, and scrolling.
const STREAMING_FLUSH_INTERVAL_MS = 33;

/**
 * 把不同 agent 来源的 toolCalls 归一化为前端扁平结构 {id, name, arguments}。
 * - claude_wrapper 已是扁平 {id, name, arguments}。
 * - llm_agent (OpenAI 式) 是嵌套 {id, function:{name, arguments}}，工具名/参数埋在 function 里，
 *   不归一化会导致 ToolBox 读不到 name → 全部显示兜底「工具」。
 * arguments 统一成 JSON 字符串（对象则 stringify）。
 */
function normalizeToolCalls(raw: any): any {
  if (!Array.isArray(raw)) return raw;
  return raw.map((tc: any) => {
    if (!tc || typeof tc !== "object") return tc;
    const fn = tc.function || {};
    const name = tc.name ?? fn.name ?? "";
    let args = tc.arguments ?? fn.arguments ?? "";
    if (args != null && typeof args !== "string") {
      try { args = JSON.stringify(args); } catch { args = String(args); }
    }
    return { id: tc.id ?? tc.tool_call_id ?? "", name, arguments: args };
  });
}

function normalizeStructuredToolFields(msg: any): void {
  if (!msg || typeof msg !== "object") return;
  if (msg.tool_calls && !msg.toolCalls) {
    msg.toolCalls = msg.tool_calls;
  }
  if (msg.toolCalls) {
    msg.toolCalls = normalizeToolCalls(msg.toolCalls);
  }
  if (msg.tool_results && !msg.toolResults) {
    msg.toolResults = msg.tool_results;
  }
  if (msg.is_using_tool !== undefined && msg.isUsingTool === undefined) {
    msg.isUsingTool = Boolean(msg.is_using_tool);
  }
}

type LooseRecord = Record<string, unknown>;

function mergeByField<T extends LooseRecord>(
  existing: T[] | undefined,
  incoming: T[] | undefined,
  key: string
): T[] | undefined {
  if (!incoming || incoming.length === 0) return existing;
  const merged = [...(existing || [])];
  for (const item of incoming) {
    if (!item || typeof item !== "object") continue;
    const itemKey = item[key];
    const index = merged.findIndex((current) => current?.[key] === itemKey);
    if (index >= 0) {
      merged[index] = { ...merged[index], ...item };
    } else {
      merged.push(item);
    }
  }
  return merged;
}

/**
 * 把后端返回的朋友圈数据归一化为前端 Moment 结构。
 * 后端早期把 agentName/avatar/tags 埋在 metadata 里、时间用 publishedAt，
 * 而 MomentCard 读的是顶层 agentName/agentAvatar/tags/timestamp。这里做兜底，
 * 兼容后端已拍平和未拍平两种 payload。
 */
export function normalizeMoment(raw: any): Moment {
  const meta = raw?.metadata || {};
  return {
    id: raw.id,
    clientRequestId: raw.clientRequestId,
    agentId: raw.agentId,
    agentName: raw.agentName ?? meta.agentName ?? raw.agentId,
    agentAvatar: raw.agentAvatar ?? meta.avatar ?? "🤖",
    authorType: raw.authorType ?? meta.authorType ?? "agent",
    userId: raw.userId ?? meta.userId,
    content: raw.content ?? "",
    images: raw.images ?? meta.images,
    videos: raw.videos ?? meta.videos,
    tags: raw.tags ?? meta.tags ?? [],
    likes: raw.likes ?? 0,
    comments: raw.comments ?? 0,
    timestamp: raw.timestamp ?? raw.publishedAt ?? Date.now(),
    isLiked: raw.isLiked ?? false,
    likedAgentNames: raw.likedAgentNames,
    commentList: raw.commentList ?? [],
    articleType: raw.articleType,
    url: raw.url ?? meta.url,
    source: raw.source,
    card: raw.card ?? meta.card ?? null,
  };
}

function shouldAutoActivateSession(session: Session, rawData: any): boolean {
  const metadata = session.metadata || {};
  if (rawData?.activate === false || rawData?.silent === true) return false;
  if (metadata.activate === false || metadata.silent === true) return false;
  // 支线子任务会话是后台专家执行沙盒，绝对不允许自动激活或抢占当前用户的会话焦点
  if (metadata.is_task_session === true || metadata.parent_session_id) return false;
  if (rawData?.is_task_session === true || rawData?.parent_session_id) return false;
  if (metadata.heartbeat_mode === "fresh" || metadata.heartbeatMode === "fresh") return false;
  if (metadata.heartbeat === true) return false;
  return true;
}

function isHiddenHeartbeatDecision(message: any): boolean {
  if (!message || message.sender === "user" || message.isUser === true) return false;
  const content = typeof message.content === "string" ? message.content.trim() : "";
  if (!content) return false;
  const heartbeat =
    message.heartbeat === true ||
    message.heartbeatMode === "same_day" ||
    message.heartbeatMode === "fresh" ||
    message.heartbeat_mode === "same_day" ||
    message.heartbeat_mode === "fresh" ||
    message.metadata?.heartbeat === true;
  if (!heartbeat && !/["']?should[_-]?send["']?\s*:/i.test(content)) return false;

  const stripped = content
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "")
    .trim();
  try {
    const parsed = JSON.parse(stripped);
    return !!parsed && typeof parsed === "object" && "should_send" in parsed;
  } catch {
    // Heartbeat control output is not user-facing even when a provider emits
    // a partial JSON stream or wraps it in extra text.
    return heartbeat && /["']?should[_-]?send["']?\s*:/i.test(stripped);
  }
}

function mergeMessagePatch(existing: any, incoming: any): any {
  const incomingContent =
    typeof incoming.content === "string" && incoming.content.length > 0
      ? incoming.content
      : existing.content;
  const incomingReasoning =
    typeof incoming.reasoning === "string" && incoming.reasoning.length > 0
      ? incoming.reasoning
      : existing.reasoning;
  return {
    ...existing,
    ...incoming,
    content: incomingContent,
    reasoning: incomingReasoning,
    toolCalls: incoming.toolCalls
      ? mergeByField(existing.toolCalls, incoming.toolCalls, "id")
      : existing.toolCalls,
    toolResults: incoming.toolResults
      ? mergeByField(existing.toolResults, incoming.toolResults, "toolCallId")
      : existing.toolResults,
    isUsingTool: incoming.isUsingTool ?? existing.isUsingTool,
    awaitingUserQuestion: incoming.awaitingUserQuestion ?? existing.awaitingUserQuestion,
  };
}

export class WebSocketService {
  private initialized = false;
  private hasEverConnected = false;
  private subscription: (() => void) | null = null;
  private connectionSubscription: (() => void) | null = null;
  private initCount = 0; // 追踪初始化次数
  private messageCount = 0; // 追踪处理的消息数
  private streamingQueue = new Map<string, any>();
  private streamingFlushFrame: number | null = null;
  private lastStreamingFlushAt = 0;
  private typingQueue = new Map<string, any>();
  private typingFlushFrame: number | null = null;
  private cancelledMessageKeys = new Set<string>();
  private completedMessageKeys = new Map<string, number>();
  private activeStreamingLastSeen = new Map<string, number>();
  private cancelledSessionTimestamps = new Map<string, number>();
  private cancelledAgentTimestamps = new Map<string, number>();
  private watchdogTimer: ReturnType<typeof setInterval> | null = null;
  private readonly STREAMING_WATCHDOG_TIMEOUT_MS = 8000;
  private readonly STREAMING_COMPLETED_RETAIN_MS = 15000;
  private readonly SESSION_CANCEL_SUPPRESSION_MS = 30000;

  isSessionCancelled(sessionId?: string, agentId?: string): boolean {
    if (!sessionId) return false;
    const now = Date.now();
    const cancelledAt = this.cancelledSessionTimestamps.get(sessionId);
    if (cancelledAt) {
      if (now - cancelledAt > this.SESSION_CANCEL_SUPPRESSION_MS) {
        this.cancelledSessionTimestamps.delete(sessionId);
      } else {
        return true;
      }
    }
    if (agentId) {
      const agentKey = `${sessionId}:${agentId}`;
      const agentCancelledAt = this.cancelledAgentTimestamps.get(agentKey);
      if (agentCancelledAt) {
        if (now - agentCancelledAt > this.SESSION_CANCEL_SUPPRESSION_MS) {
          this.cancelledAgentTimestamps.delete(agentKey);
        } else {
          return true;
        }
      }
    }
    return false;
  }

  clearSessionCancelled(sessionId: string): void {
    if (sessionId) {
      this.cancelledSessionTimestamps.delete(sessionId);
      const prefix = `${sessionId}:`;
      for (const k of this.cancelledAgentTimestamps.keys()) {
        if (k.startsWith(prefix)) this.cancelledAgentTimestamps.delete(k);
      }
    }
  }

  private queueStreamingMessage(newMessage: any): void {
    const key = `${newMessage.sessionId}:${newMessage.id}`;
    if (this.cancelledMessageKeys.has(key)) return;
    const isSystemMsg =
      newMessage.sender === "system" ||
      newMessage.senderId === "system" ||
      Boolean(newMessage.is_system_notice) ||
      Boolean(newMessage.metadata?.is_system_notice);
    const isAiMessage =
      !isSystemMsg &&
      !newMessage.isUser &&
      newMessage.sender !== "user" &&
      newMessage.senderId !== "WebUser";
    const senderAgentId = newMessage.senderId || newMessage.agentId;
    if (isAiMessage && this.isSessionCancelled(newMessage.sessionId, senderAgentId)) return;
    const completedAt = this.completedMessageKeys.get(key);
    if (completedAt && Date.now() - completedAt < this.STREAMING_COMPLETED_RETAIN_MS) {
      return;
    }

    this.activeStreamingLastSeen.set(key, Date.now());
    const existing = this.streamingQueue.get(key);
    this.streamingQueue.set(key, existing ? mergeMessagePatch(existing, newMessage) : newMessage);
    if (this.streamingFlushFrame != null) return;

    const elapsed = performance.now() - this.lastStreamingFlushAt;
    const delay = Math.max(0, STREAMING_FLUSH_INTERVAL_MS - elapsed);
    this.streamingFlushFrame = window.setTimeout(() => {
      this.streamingFlushFrame = window.requestAnimationFrame(() => {
        this.streamingFlushFrame = null;
        this.lastStreamingFlushAt = performance.now();
        this.flushStreamingMessages();
      });
    }, delay);
  }

  private flushStreamingMessages(sessionId?: string, messageId?: string): void {
    if (this.streamingQueue.size === 0) return;

    const store = useEdenStore.getState();
    const now = Date.now();
    for (const [key, queuedMessage] of this.streamingQueue) {
      if (sessionId && messageId && key !== `${sessionId}:${messageId}`) continue;
      if (this.cancelledMessageKeys.has(key)) {
        this.streamingQueue.delete(key);
        this.activeStreamingLastSeen.delete(key);
        continue;
      }
      const completedAt = this.completedMessageKeys.get(key);
      if (completedAt && now - completedAt < this.STREAMING_COMPLETED_RETAIN_MS) {
        this.streamingQueue.delete(key);
        this.activeStreamingLastSeen.delete(key);
        continue;
      }
      this.streamingQueue.delete(key);
      store.upsertMessage(queuedMessage.sessionId, queuedMessage.id, {
        ...queuedMessage,
        isStreaming: true,
      }, { persist: false, updateUnread: false });
    }
  }

  private applyFinalMessage(newMessage: any): void {
    const key = `${newMessage.sessionId}:${newMessage.id}`;
    if (this.cancelledMessageKeys.has(key)) {
      this.streamingQueue.delete(key);
      this.typingQueue.delete(key);
      return;
    }
    const isSystemMsg =
      newMessage.sender === "system" ||
      newMessage.senderId === "system" ||
      Boolean(newMessage.is_system_notice) ||
      Boolean(newMessage.metadata?.is_system_notice);
    const isAiMessage =
      !isSystemMsg &&
      !newMessage.isUser &&
      newMessage.sender !== "user" &&
      newMessage.senderId !== "WebUser";
    const senderAgentId = newMessage.senderId || newMessage.agentId;
    if (isAiMessage && this.isSessionCancelled(newMessage.sessionId, senderAgentId)) {
      this.streamingQueue.delete(key);
      this.typingQueue.delete(key);
      return;
    }
    this.completedMessageKeys.set(key, Date.now());
    this.activeStreamingLastSeen.delete(key);

    if (this.completedMessageKeys.size > 200) {
      const now = Date.now();
      for (const [k, time] of this.completedMessageKeys) {
        if (now - time > this.STREAMING_COMPLETED_RETAIN_MS) this.completedMessageKeys.delete(k);
      }
    }

    if (isHiddenHeartbeatDecision(newMessage)) {
      this.streamingQueue.delete(key);
      this.typingQueue.delete(`${newMessage.sessionId}:${newMessage.id}`);
      return;
    }
    const queuedMessage = this.streamingQueue.get(key);
    const finalMessage = queuedMessage
      ? mergeMessagePatch(queuedMessage, newMessage)
      : newMessage;
    this.streamingQueue.delete(key);
    this.typingQueue.delete(`${newMessage.sessionId}:${newMessage.id}`);
    this.cancelledMessageKeys.delete(key);
    const store = useEdenStore.getState();
    store.upsertMessage(finalMessage.sessionId, finalMessage.id, {
      ...finalMessage,
      isStreaming: false,
      isUsingTool: false,
    }, { updateUnread: false });
    const isSystemCompletion =
      finalMessage.sender === "system" ||
      finalMessage.senderId === "system" ||
      Boolean(finalMessage.is_system_notice) ||
      Boolean(finalMessage.metadata?.is_system_notice);
    if (!isSystemCompletion) {
      store.markAssistantCompletionUnread(finalMessage.sessionId, finalMessage.id, finalMessage);
      store.updateSessionLastMessage(finalMessage.sessionId, finalMessage);
      store.setSessionRunningState?.(finalMessage.sessionId, null);
    }

    const isAiCompletion =
      !isSystemCompletion &&
      !finalMessage.isUser &&
      finalMessage.sender !== "user" &&
      finalMessage.senderId !== "WebUser";
    if (isAiCompletion && finalMessage.content) {
      NotificationService.notifyNewMessage({
        sessionId: finalMessage.sessionId,
        senderName: finalMessage.senderName,
        content: finalMessage.content,
      });

      if (finalMessage.sessionId?.startsWith("grp_")) {
        const sepIdx = finalMessage.sessionId.indexOf("::");
        const cloudGroupId = sepIdx === -1 ? finalMessage.sessionId : finalMessage.sessionId.slice(0, sepIdx);
        const cloudThreadId = sepIdx === -1 ? undefined : finalMessage.sessionId.slice(sepIdx + 2);
        const payload = {
          clientMsgId: finalMessage.id,
          client_msg_id: finalMessage.id,
          id: finalMessage.id,
          ...(cloudThreadId ? { threadId: cloudThreadId } : {}),
          extra: {
            senderName: finalMessage.senderName || "AI",
            senderAvatar: (finalMessage as any).avatar || (finalMessage as any).senderAvatar || "",
            senderId: finalMessage.senderId || "agent_ai",
            isAi: true,
          },
        };
        // 带退避重试的幂等云端同步，防止瞬时网络抖动导致好友端漏收 AI 回复
        (async () => {
          const delays = [0, 1500, 3500];
          for (let attempt = 0; attempt < delays.length; attempt++) {
            if (delays[attempt] > 0) {
              await new Promise((r) => setTimeout(r, delays[attempt]));
            }
            try {
              await groupsAPI.sendMessage(cloudGroupId, finalMessage.content, payload);
              return;
            } catch (err) {
              if (attempt === delays.length - 1) {
                console.warn("[WebSocketService] Failed to sync AI reply to cloud group after retries:", err);
              }
            }
          }
        })();
      }
    }
  }

  private startWatchdog(): void {
    if (this.watchdogTimer != null) return;
    this.watchdogTimer = setInterval(() => {
      this.checkStreamingWatchdog();
    }, 2500);
  }

  private stopWatchdog(): void {
    if (this.watchdogTimer != null) {
      clearInterval(this.watchdogTimer);
      this.watchdogTimer = null;
    }
  }

  private checkStreamingWatchdog(): void {
    if (this.activeStreamingLastSeen.size === 0) return;
    const now = Date.now();
    const store = useEdenStore.getState();

    for (const [key, lastSeen] of this.activeStreamingLastSeen) {
      const colonIdx = key.indexOf(":");
      if (colonIdx === -1) continue;
      const sessionId = key.slice(0, colonIdx);
      const messageId = key.slice(colonIdx + 1);

      const sessionMessages = store.messages?.get?.(sessionId) || [];
      const targetMsg = sessionMessages.find((m: any) => m.id === messageId);
      const sessionRunState = store.sessionRunningStates?.get?.(sessionId);

      // 如果消息正在执行工具/命令，长耗时属于正常状态（编译、安装、爬虫等），不能因文本静默而强行置为非流式
      const isExecutingTool = Boolean(
        targetMsg?.isUsingTool ||
        sessionRunState?.status === "using_tool" ||
        (targetMsg?.toolCalls && targetMsg.toolCalls.some((c: any) => !targetMsg.toolResults?.some((r: any) => r.toolCallId === c.id)))
      );

      // 如果模型正在进行深度思考或会话标记为生成中，允许大模型思考链和首字排队耗时
      const isThinkingOrGenerating = Boolean(
        targetMsg?.reasoning ||
        sessionRunState?.status === "thinking" ||
        sessionRunState?.status === "generating"
      );

      // 工具执行给予 10 分钟；思考链或活跃生成中给予 3 分钟；无明确上下文的静默断流块遵循基础超时
      const allowedTimeoutMs = isExecutingTool
        ? 10 * 60 * 1000
        : isThinkingOrGenerating
          ? 3 * 60 * 1000
          : this.STREAMING_WATCHDOG_TIMEOUT_MS;

      if (now - lastSeen < allowedTimeoutMs) {
        continue;
      }

      this.activeStreamingLastSeen.delete(key);
      // 注意：不要往 completedMessageKeys 里塞，避免后续 AI 真实返回时被 15 秒丢弃逻辑误杀！
      this.streamingQueue.delete(key);

      debugLog(`[WebSocketService Watchdog] Auto-settled hanging stream message: ${key}`);
      store.upsertMessage(sessionId, messageId, {
        ...(targetMsg || {}),
        isStreaming: false,
        isUsingTool: false,
      }, { persist: true, updateUnread: false });

      const hasOtherStreaming = sessionMessages.some((m: any) => m.id !== messageId && m.isStreaming === true);
      if (!hasOtherStreaming) {
        store.clearSessionRunningState?.(sessionId);
      }
    }
  }

  private queueTypingMessage(typingData: any): void {
    const key = `${typingData.sessionId || ""}:${typingData.messageId || typingData.agentId || ""}`;
    this.typingQueue.set(key, typingData);
    if (this.typingFlushFrame != null) return;

    this.typingFlushFrame = window.requestAnimationFrame(() => {
      this.typingFlushFrame = null;
      this.flushTypingMessages();
    });
  }

  private flushTypingMessages(): void {
    if (this.typingQueue.size === 0) return;

    const store = useEdenStore.getState();
    for (const typingData of this.typingQueue.values()) {
      this.applyTypingMessage(store, typingData);
    }
    this.typingQueue.clear();
  }

  private applyTypingMessage(store: ReturnType<typeof useEdenStore.getState>, typingData: any): void {
    if (typingData.status === "stopped") {
      store.setAgentStatus(typingData.agentId, null);
      if (typingData.sessionId) {
        store.clearSessionRunningState(typingData.sessionId);
      }
    } else {
      store.setAgentStatus(typingData.agentId, {
        status: typingData.status,
        toolName: typingData.toolName,
        reasoning: typingData.reasoning,
      });
      if (typingData.sessionId) {
        if (typingData.status === "using_tool") {
          store.setSessionRunningState(typingData.sessionId, {
            status: "using_tool",
            toolName: typingData.toolName,
            senderName: typingData.senderName,
            previewText: typingData.toolName,
            timestamp: Date.now(),
          });
        } else if (typingData.status === "thinking") {
          store.setSessionRunningState(typingData.sessionId, {
            status: "thinking",
            senderName: typingData.senderName,
            previewText: typingData.reasoning || "",
            timestamp: Date.now(),
          });
        }
      }
    }

    if (!typingData.messageId) return;

    if (typingData.text || typingData.reasoning) {
      // 文本增量或推理增量：这里使用 store.upsertMessage
      store.upsertMessage(typingData.sessionId, typingData.messageId, {
        senderId: typingData.agentId,
        senderName: typingData.senderName || typingData.agentId,
        content: typingData.text || "",
        reasoning: typingData.reasoning || "",
        isStreaming: true,
      }, { persist: false, updateUnread: false });
    } else if (typingData.status === "thinking") {
      store.upsertMessage(typingData.sessionId, typingData.messageId, {
        senderId: typingData.agentId,
        senderName: typingData.senderName || typingData.agentId,
        content: "",
        isStreaming: true,
      }, { persist: false, updateUnread: false });
    } else if (typingData.status === "using_tool" && typingData.toolName) {
      // 工具使用状态：更新消息的工具状态
      store.upsertMessage(typingData.sessionId, typingData.messageId, {
        senderId: typingData.agentId,
        senderName: typingData.senderName || typingData.agentId,
        isUsingTool: true,
        currentToolName: typingData.toolName,
      }, { persist: false, updateUnread: false });
    }
  }

  init() {
    this.initCount++;
    debugLog(`[WebSocketService] init() called (count: ${this.initCount})`);

    if (this.initialized) {
      debugLog("[WebSocketService] Already initialized, skipping...");
      return;
    }
    this.initialized = true;

    debugLog("[WebSocketService] Initializing for the first time...");

    if (!this.connectionSubscription) {
      this.connectionSubscription = wsClient.subscribeConnection((connected) => {
        useEdenStore.getState().setConnected(connected);
        if (connected) {
          if (this.hasEverConnected) {
            this.handleReconnect();
          } else {
            this.hasEverConnected = true;
          }
        }
      });
    }

    // 连接 WebSocket
    wsClient.connect().then(() => {
      if (!this.initialized) return;
      wsClient.getSessionList();
      // Fetch agents and skills immediately upon connection
      wsClient.send({ type: "get_agents", data: {} });
      wsClient.send({ type: "get_skills", data: {} });
      wsClient.getLlmConfigs();
      // Seed discover feeds so 朋友圈/公众号 unread dots work app-wide,
      // even before the user opens the discover page.
      wsClient.getMoments();
      wsClient.getArticles();
    });

    // 初始化通知服务联动（如桌面端通知点击唤醒与跳转）
    NotificationService.init();

    // 启动流式防卡死看门狗
    this.startWatchdog();

    // 订阅消息 - 保存取消订阅函数以防重复订阅
    if (!this.subscription) {
      this.subscription = wsClient.subscribe((message: WSMessage) => {
        this.handleMessage(message);
      });
      debugLog("[WebSocketService] Message handler subscribed");
    }
  }

  shutdown() {
    this.stopWatchdog();
    this.activeStreamingLastSeen.clear();
    this.completedMessageKeys.clear();
    this.streamingQueue.clear();
    this.typingQueue.clear();
    NotificationService.shutdown();
    wsClient.disconnect();
    this.subscription?.();
    this.subscription = null;
    this.connectionSubscription?.();
    this.connectionSubscription = null;
    this.initialized = false;
    this.hasEverConnected = false;
    this.initCount = 0;
  }

  private handleReconnect(): void {
    debugLog("[WebSocketService] 🔄 Reconnected! Initiating state recovery and synchronization...");
    const store = useEdenStore.getState();

    // 1. 同步最新会话列表
    if (typeof (wsClient as any).getSessionList === "function") {
      (wsClient as any).getSessionList();
    } else {
      wsClient.send({ type: "session_list", data: {} });
    }

    // 2. 如果当前有处于活跃激活状态的聊天会话，重新拉取最新的完整消息历史
    const activeId = store.activeSessionId;
    if (activeId) {
      debugLog(`[WebSocketService] Resyncing active session history: ${activeId}`);
      if (typeof (wsClient as any).getMessageHistory === "function") {
        (wsClient as any).getMessageHistory(activeId);
      } else {
        wsClient.send({ type: "message_history", data: { sessionId: activeId } });
      }
    }

    // 3. 自愈断线孤儿流：清除因断线丢失 stream_end 导致卡死在转圈思考状态的消息
    this.settleHangingStreamsOnReconnect();

    // 4. 静默拉取最新生态元数据、小程序运行时状态与朋友圈
    wsClient.send({ type: "get_agents", data: {} });
    wsClient.send({ type: "get_skills", data: {} });
    if (typeof (wsClient as any).getMiniPrograms === "function") {
      (wsClient as any).getMiniPrograms();
    } else {
      wsClient.send({ type: "get_mini_programs", data: {} });
    }
    if (typeof (wsClient as any).getMoments === "function") {
      (wsClient as any).getMoments();
    } else {
      wsClient.send({ type: "get_moments", data: { limit: 50 } });
    }
  }

  private settleHangingStreamsOnReconnect(): void {
    const store = useEdenStore.getState();
    const activeId = store.activeSessionId;

    this.streamingQueue.clear();
    this.typingQueue.clear();

    if (activeId) {
      const messages = store.messages?.get?.(activeId) || [];
      let hadStreaming = false;
      for (const msg of messages) {
        if (msg.isStreaming) {
          hadStreaming = true;
          store.upsertMessage(activeId, msg.id, {
            ...msg,
            isStreaming: false,
          }, { persist: true, updateUnread: false });
        }
      }
      if (hadStreaming) {
        store.clearSessionRunningState?.(activeId);
      }
    }
    this.activeStreamingLastSeen.clear();
  }

  private handleMessage(message: WSMessage): void {
    this.messageCount++;
    debugLog(
      `[WebSocketService] Handling message type: ${message.type} (count: ${this.messageCount})`
    );
    const store = useEdenStore.getState();

    switch (message.type) {
      case "session_list": {
        const sessionList = message.data as SessionListResponse;
        debugLog("[WebSocketService] Session list updated:", sessionList.sessions.length);
        const currentSessions = store.sessions || [];
        const preservedSessions = currentSessions.filter(
          (s) =>
            s.id?.startsWith("friend_dm_") ||
            s.id?.startsWith("grp_") ||
            s.metadata?.type === "direct_friend" ||
            s.metadata?.is_friend_chat ||
            s.metadata?.channel === "friend_dm" ||
            s.metadata?.localPendingSession
        );
        const incomingIds = new Set((sessionList.sessions || []).map((s) => s.id));
        const merged = [
          ...(sessionList.sessions || []),
          ...preservedSessions.filter((s) => !incomingIds.has(s.id)),
        ];
        store.setSessions(merged);
        store.fetchFriends();
        store.fetchPendingFriendRequestsCount();
        store.syncCloudGroups();
        break;
      }

      case "session_created": {
        const data = message.data as Session & { clientRequestId?: string };
        const newSession = data as Session;
        const clientRequestId = data.clientRequestId;
        const shouldActivate = shouldAutoActivateSession(newSession, message.data);
        debugLog("[WebSocketService] Session created:", newSession.id, { shouldActivate });
        if (
          typeof clientRequestId === "string" &&
          store.replaceSession(clientRequestId, newSession)
        ) {
          const currentSplit = useUiSettingsStore.getState().sessionFileSplit[clientRequestId];
          if (currentSplit) {
            useUiSettingsStore.getState().setSessionFileSplit(newSession.id, currentSplit);
          }
          if (store.activeSessionId === clientRequestId) {
            store.setActiveSessionId(newSession.id);
          }
          if (typeof window !== "undefined" && window.location.search.includes(clientRequestId)) {
            const currentUrl = new URL(window.location.href);
            currentUrl.searchParams.delete("room");
            window.history.replaceState(null, "", currentUrl.pathname + (currentUrl.search ? currentUrl.search : ""));
          }
          break;
        }
        store.addSession(newSession);
        if (shouldActivate) {
          store.setActiveSessionId(newSession.id);
        }
        break;
      }

      case "session_updated": {
        const updatedSession = message.data as Session;
        debugLog("[WebSocketService] Session updated:", updatedSession.id);
        store.setSessions(
          store.sessions.map((s) => {
            if (s.id !== updatedSession.id) return s;
            const mergedMeta = { ...(s.metadata || {}), ...(updatedSession.metadata || {}) };
            const effectiveMode =
              (updatedSession as any).executionMode ||
              (updatedSession.metadata as any)?.execution_mode ||
              (updatedSession.metadata as any)?.executionMode ||
              (s as any).executionMode ||
              (s.metadata as any)?.execution_mode;
            return {
              ...s,
              ...updatedSession,
              executionMode: effectiveMode,
              metadata: mergedMeta,
            };
          })
        );
        break;
      }

      case "friend_request_received": {
        store.fetchPendingFriendRequestsCount();
        store.fetchFriendRequests();
        NotificationService.info("收到一条新的好友申请");
        break;
      }

      case "friend_request_accepted": {
        store.fetchFriends();
        store.fetchFriendRequests();
        store.fetchPendingFriendRequestsCount();
        wsClient.getSessionList();
        NotificationService.success("好友申请已通过，可以开始聊天了！");
        break;
      }

      case "message_history": {
        const history = message.data as MessageHistoryResponse;
        history.messages = (history.messages as any[]).filter(
          (m) => !isHiddenHeartbeatDecision(m)
        );
        for (const m of history.messages as any[]) {
          normalizeStructuredToolFields(m);
          if (m && m.isStreaming === false) {
            m.isUsingTool = false;
          }
        }
        store.setMessages(history.sessionId, history.messages);
        store.setMessageHistoryLoading(history.sessionId, false);
        break;
      }

      case "session_missing": {
        const { sessionId } = message.data as any;
        if (sessionId) {
          store.setMessageHistoryLoading(sessionId, false);
        }
        const latestStore = useEdenStore.getState();
        const missingSession = sessionId
          ? latestStore.sessions?.find((session) => session.id === sessionId)
          : undefined;

        // 云端好友会话、多人群聊会话由云端托管，本地单机沙盒缺失是正常的，绝不能踢出当前活跃会话！
        if (
          sessionId?.startsWith("friend_dm_") ||
          sessionId?.startsWith("grp_") ||
          missingSession?.metadata?.is_friend_chat ||
          missingSession?.metadata?.channel === "friend_dm" ||
          missingSession?.type === "group"
        ) {
          break;
        }

        // An optimistic session is intentionally not on the server yet. A
        // stale history request for its temporary id must not eject the user
        // back to the previous real session before the create ack arrives.
        if (missingSession?.metadata?.localPendingSession === true) {
          break;
        }
        if (sessionId && latestStore.activeSessionId === sessionId) {
          const latest = [...latestStore.sessions]
            .filter(
              (s) =>
                s.id !== sessionId &&
                !(s as any).metadata?.is_task_session &&
                !(s as any).metadata?.parent_session_id
            )
            .sort((a, b) => b.updatedAt - a.updatedAt)[0];
          latestStore.setActiveSessionId(latest?.id || null);
        }
        break;
      }

      case "message": {
        const newMessage = message.data as any;

        // Normalize snake_case to camelCase for structured agents
        normalizeStructuredToolFields(newMessage);

        debugLog(
          `[WebSocketService] 📨 New message received (ID: ${newMessage.id}, Streaming: ${newMessage.isStreaming}):`,
          newMessage
        );

        const isSystemMsg =
          newMessage.sender === "system" ||
          newMessage.senderId === "system" ||
          Boolean(newMessage.is_system_notice) ||
          Boolean(newMessage.metadata?.is_system_notice);
        const isUserMsg =
          Boolean(newMessage.isUser) ||
          newMessage.sender === "user" ||
          newMessage.senderId === "WebUser";
        const isAiMessage = !isSystemMsg && !isUserMsg;

        if (isUserMsg && newMessage.sessionId) {
          this.clearSessionCancelled(newMessage.sessionId);
        }

        const senderAgentId = newMessage.senderId || newMessage.agentId;
        if (
          (this.cancelledMessageKeys.has(`${newMessage.sessionId}:${newMessage.id}`) ||
            (isAiMessage && this.isSessionCancelled(newMessage.sessionId, senderAgentId))) &&
          !newMessage.cancelled
        ) {
          debugLog("[WebSocketService] Ignored message chunk after cancellation:", newMessage.sessionId, newMessage.id);
          break;
        }
        if (isHiddenHeartbeatDecision(newMessage)) {
          this.streamingQueue.delete(`${newMessage.sessionId}:${newMessage.id}`);
          break;
        }

        // Forward mp_action tool call events to active iframe.
        // NOTE: the ws-bridge spreads message.metadata into the payload root
        // (there is no data.metadata field), so the action/params live flattened
        // on the message itself; keep the metadata form as a fallback for any
        // sender that nests it.
        const mpActionMeta =
          newMessage.metadata?.type === "mp_action"
            ? newMessage.metadata
            : newMessage.type === "mp_action" && newMessage.action
              ? newMessage
              : null;
        if (newMessage.type === "mp_action" && mpActionMeta) {
          const { action, params } = mpActionMeta;
          const iframe = document.getElementById("mp-iframe") as HTMLIFrameElement;
          if (iframe && iframe.contentWindow) {
            debugLog(`[WebSocketService] Forwarding mp_action to iframe: ${action}`, params);
            iframe.contentWindow.postMessage({
              method: "mp_action",
              action,
              params
            }, "*");
          }
        }

        // Stream chunks arrive very frequently. Coalesce them per animation frame
        // and persist only the final message to avoid IndexedDB/sidebar churn.
        if (newMessage.isStreaming) {
          this.queueStreamingMessage(newMessage);
        } else {
          this.applyFinalMessage(newMessage);
        }
        break;
      }

      case "shadow_ask_request": {
        // Ask half of the shadow web agent bridge (see ahub/shadow_bridge.py):
        // only the desktop app exposes window.ahubShadow (Electron preload). This
        // request is broadcast to every connected client, not just the desktop one
        // (the backend has no notion of "which client is the desktop app" to target
        // it directly) — so a browser/mobile client sits this one out silently rather
        // than replying. It used to reply immediately with an error, but resolving
        // the backend's pending future is first-come-first-served: an instant "I
        // can't do this" from a browser tab would always win the race against the
        // desktop app's real (much slower — it has to open a hidden window, type,
        // and wait for a reply) answer, discarding it. Desktop's own timeout inside
        // ask_shadow already covers "no desktop client is even connected".
        const { requestId, roomId, site, text, deltaText } = message.data as any;
        const shadow = (window as any).ahubShadow;
        if (shadow?.ask) {
          shadow.ask(roomId, site, text, deltaText).then((r: any) => {
            wsClient.send({ type: "shadow_ask_result", data: { requestId, ok: !!r?.ok, answer: r?.answer, images: r?.images, error: r?.error } });
          }).catch((e: any) => {
            wsClient.send({ type: "shadow_ask_result", data: { requestId, ok: false, error: String(e?.message || e) } });
          });
        }
        break;
      }

      case "shadow_close_session": {
        // Room deleted server-side: tear down the matching hidden claude.ai
        // window so it doesn't leak for the rest of the app's lifetime.
        const { roomId } = message.data as any;
        (window as any).ahubShadow?.closeSession?.(roomId);
        break;
      }

      case "message_deleted": {
        const { sessionId, messageId } = message.data as any;
        const key = `${sessionId}:${messageId}`;
        this.cancelledMessageKeys.delete(key);
        this.activeStreamingLastSeen.delete(key);
        this.completedMessageKeys.delete(key);
        this.streamingQueue.delete(key);
        store.deleteMessage(sessionId, messageId);
        break;
      }

      case "generation_cancelled": {
        const { sessionId, messageId, agentId } = message.data as any;
        this.applyLocalGenerationCancellation(sessionId, messageId, agentId);
        break;
      }

      case "red_packet_error": {
        // 发红包失败（余额不足/参数错误/会话不存在）：转成浏览器事件，由
        // ChatWindow 弹 toast 提示。
        window.dispatchEvent(
          new CustomEvent("ahub:redpacket-error", { detail: message.data })
        );
        break;
      }

      case "claim_red_packet_error": {
        window.dispatchEvent(
          new CustomEvent("ahub:claim-redpacket-error", { detail: message.data })
        );
        break;
      }

      case "red_packet_claimed": {
        window.dispatchEvent(
          new CustomEvent("ahub:red-packet-claimed", { detail: message.data })
        );
        break;
      }

      case "favorite_saved":
      case "favorite_save_error": {
        window.dispatchEvent(
          new CustomEvent("ahub:favorite-save-result", {
            detail: {
              ...message.data,
              success: message.type === "favorite_saved",
            },
          })
        );
        break;
      }

      case "favorite_contact_disabled": {
        window.dispatchEvent(
          new CustomEvent("ahub:favorite-save-result", {
            detail: {
              ...message.data,
              success: false,
            },
          })
        );
        break;
      }

      case "upload_error": {
        const data = message.data as any;
        if (data.sessionId && data.requestId) {
          store.deleteMessage(data.sessionId, data.requestId);
        } else if (!data.sessionId && data.requestId) {
          store.deleteMoment?.(`pending:${data.requestId}`);
        }
        if (data.sessionId) {
          store.clearSessionRunningState(data.sessionId);
        }
        window.dispatchEvent(new CustomEvent("ahub:upload-error", { detail: data }));
        break;
      }

      case "message_error": {
        const data = message.data as any;
        if (data.sessionId && data.requestId) {
          store.deleteMessage(data.sessionId, data.requestId);
        }
        if (data.sessionId) {
          store.clearSessionRunningState(data.sessionId);
        }
        window.dispatchEvent(new CustomEvent("ahub:message-error", { detail: data }));
        break;
      }

      case "red_packet_update": {
        // 抢红包进度/结算：把最新红包状态合并进对应消息的卡片（领取明细、手气王、
        // 状态）。upsertMessage 按 id 合并，保留消息其余字段。
        const { sessionId, messageId, redPacket } = message.data as any;
        if (sessionId && messageId && redPacket) {
          store.upsertMessage(sessionId, messageId, { redPacket } as any);
        }
        break;
      }

      case "wallet_update": {
        // 发红包成功后后端回推的新余额，供钱包相关 UI 刷新。
        window.dispatchEvent(
          new CustomEvent("ahub:wallet-update", { detail: message.data })
        );
        break;
      }

      case "agents_list": {
        const agentsData = message.data as any;
        debugLog(
          `[WebSocketService] 👥 Agents list received! Count: ${agentsData.agents?.length}`
        );
        debugLog(
          "[WebSocketService] Agent names:",
          agentsData.agents?.map((a: any) => a.name).join(", ")
        );
        store.setAgents(agentsData.agents || []);
        break;
      }

      case "agent_config_updated": {
        const updateData = message.data as any;
        if (updateData?.applied === false && updateData?.warnings?.length) {
          const warningMsg = updateData.warnings[0];
          console.warn("[WebSocketService] 智能体配置变更提示:", warningMsg);
          window.dispatchEvent(
            new CustomEvent("ahub:agent-config-warning", {
              detail: {
                agentId: updateData.agentId,
                message: warningMsg || "模型配置未生效，请检查兼容性",
              },
            })
          );
        }
        break;
      }

      case "skills_list": {
        const skillsData = message.data as any;
        debugLog("[Debug] Received skills_list data:", skillsData);
        store.setSkills(skillsData.skills || []);
        // Tenant-scoped responses deliberately omit a local filesystem path.
        // Clear a previous account's path instead of treating this as an error.
        store.setSkillPath(skillsData.path || null);
        break;
      }

      case "repos_list": {
        const reposData = message.data as any;
        store.setRepos(reposData.repos || []);
        break;
      }

      case "interests_list": {
        const interestsData = message.data as any;
        store.setInterests(interestsData.interests || []);
        break;
      }

      case "moments_list": {
        const momentsData = message.data as any;
        store.setMoments((momentsData.moments || []).map(normalizeMoment));
        break;
      }

      case "agent_typing": {
        const typingData = message.data as any;
        this.queueTypingMessage(typingData);
        break;
      }

      case "error": {
        const errorData = message.data as {
          code?: unknown;
          message?: unknown;
          error?: unknown;
        };
        const code = typeof errorData?.code === "string" ? errorData.code : null;
        const detail =
          typeof errorData?.message === "string"
            ? errorData.message
            : typeof errorData?.error === "string"
              ? errorData.error
              : "Unknown server error";
        console.error(
          `[WebSocketService] Server error${code ? ` (${code})` : ""}: ${detail}`,
          errorData
        );
        break;
      }

      case "llm_configs_list": {
        const llmConfigsData = message.data as any;
        debugLog(
          "[WebSocketService] LLM configs list received:",
          llmConfigsData.configs?.length
        );
        store.setLlmConfigs(llmConfigsData.configs || []);
        break;
      }

      case "llm_config_health": {
        const { health } = message.data as any;
        if (health) store.setLlmHealth(health);
        break;
      }

      case "local_scan_result": {
        const { discovered, imported, skipped, error, code } = message.data as any;
        debugLog(
          `[WebSocketService] Local model scan: discovered=${discovered}, imported=${imported?.length || 0}, skipped=${skipped}`
        );
        store.setLastScanResult?.({
          discovered: Number(discovered) || 0,
          imported: imported || [],
          skipped: Number(skipped) || 0,
          status: error ? "error" : "done",
          error,
          code,
        });
        break;
      }

      case "agent_exported": {
        const { exported, agentId } = message.data as any;
        debugLog(`[WebSocketService] Agent exported: ${agentId}`);
        // 触发下载
        const blob = new Blob([JSON.stringify(exported, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${agentId}_${exported.version || "1.0"}.agent.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        break;
      }

      case "agent_imported": {
        const { agent } = message.data as any;
        debugLog(`[WebSocketService] Agent imported: ${agent.name}`);
        // 刷新Agent列表
        wsClient.send({ type: "get_agents", data: {} });
        alert(`Agent ${agent.name} 导入成功!`);
        break;
      }

      case "agent_installed": {
        const { agent } = message.data as any;
        debugLog(`[WebSocketService] Agent installed: ${agent.name}`);
        alert(`Agent ${agent.name} 安装成功!`);
        break;
      }

      case "a2ui_message": {
        const { agentId, message: a2uiMsg } = message.data as any;
        debugLog(`[WebSocketService] A2UI message received for ${agentId}:`, a2uiMsg);
        store.setAgentA2UIConfig(agentId, a2uiMsg);
        break;
      }

      case "mini_programs_list": {
        const { apps } = message.data as any;
        debugLog("[WebSocketService] Mini programs list received:", apps?.length);
        store.setMiniPrograms(apps || []);
        break;
      }

      case "mp_state":
      case "mp_state_updated": {
        const { appId, state } = message.data as any;
        debugLog(`[WebSocketService] Mini program state updated for ${appId}:`, state);
        store.setMiniProgramState(appId, state);
        const iframe = document.getElementById("mp-iframe") as HTMLIFrameElement;
        if (iframe && iframe.contentWindow) {
          iframe.contentWindow.postMessage({
            method: "syncState",
            params: { state }
          }, "*");
        }
        break;
      }

      case "mp_runtime_status": {
        const status = message.data as any;
        if (status?.appId) store.setMpRuntimeStatus(status.appId, status);
        break;
      }

      case "mp_logs": {
        const { appId, logs } = message.data as any;
        if (appId) store.setMpLogs(appId, logs || []);
        break;
      }

      case "articles_list": {
        const { articles, accounts } = message.data as any;
        debugLog("[WebSocketService] Articles list received:", articles?.length);
        store.setArticles(articles || []);
        if (accounts) store.setAccounts(accounts);
        break;
      }

      case "accounts_list": {
        const { accounts } = message.data as any;
        store.setAccounts(accounts || []);
        break;
      }

      case "subscriptions_list": {
        const { subscriptions } = message.data as any;
        store.setSubscriptions(subscriptions || []);
        break;
      }

      case "new_article": {
        const newArticle = message.data as any;
        debugLog("[WebSocketService] New article received:", newArticle);
        // Upsert by id so a re-published/edited article doesn't duplicate.
        const rest = store.articles.filter((a: any) => a.id !== newArticle.id);
        store.setArticles([newArticle, ...rest]);
        break;
      }

      case "ai_daily_generated": {
        const art = message.data as any;
        if (art && art.id) {
          debugLog("[WebSocketService] AI daily generated received:", art.id);
          const rest = store.articles.filter((a: any) => a.id !== art.id);
          store.setArticles([art, ...rest]);
        }
        break;
      }

      case "cloud_groups_updated": {
        debugLog("[WebSocketService] Cloud groups push event received:", message.data);
        this.scheduleCloudGroupsSync();
        break;
      }

      case "cloud_friends_updated": {
        debugLog("[WebSocketService] Cloud friends push event received:", message.data);
        store.fetchFriends();
        store.fetchPendingFriendRequestsCount();
        break;
      }

      case "cloud_auth_expired": {
        debugLog("[WebSocketService] Cloud auth expired push received:", message.data);
        if (typeof window !== "undefined") {
          window.dispatchEvent(new CustomEvent("eden:cloud-auth-expired", { detail: message.data }));
        }
        break;
      }

      case "new_moment": {
        const newMoment = normalizeMoment(message.data as any);
        debugLog("[WebSocketService] New moment received:", newMoment);
        store.reconcileMoment(newMoment);
        break;
      }

      case "moment_updated": {
        const updatedMoment = normalizeMoment(message.data as any);
        debugLog("[WebSocketService] Moment updated:", updatedMoment);
        store.updateMoment(updatedMoment);
        break;
      }

      case "eden:memo:updated" as any: {
        try {
          const payload = (message as any).payload || (message as any).data;
          useMemoStore.getState().handleMemoUpdatedEvent(payload);
        } catch (err) {
          console.warn("[WebSocketService] Failed to handle eden:memo:updated:", err);
        }
        break;
      }

      default:
        break;
    }
  }

  private applyLocalGenerationCancellation(sessionId: string, messageId?: string, agentId?: string): void {
    if (!sessionId) return;
    if (agentId) {
      this.cancelledAgentTimestamps.set(`${sessionId}:${agentId}`, Date.now());
    } else if (!messageId) {
      this.cancelledSessionTimestamps.set(sessionId, Date.now());
    }
    const store = useEdenStore.getState();
    const sessionMessages = store.messages?.get ? store.messages.get(sessionId) || [] : [];
    const streamingMessages = sessionMessages.filter((m: any) =>
      (m.isStreaming || m.isUsingTool) &&
      (!messageId || m.id === messageId) &&
      (!agentId || m.senderId === agentId)
    );
    for (const msg of streamingMessages) {
      const key = `${sessionId}:${msg.id}`;
      this.cancelledMessageKeys.add(key);
      this.activeStreamingLastSeen.delete(key);
      this.completedMessageKeys.set(key, Date.now());
      this.streamingQueue.delete(key);
      this.typingQueue.delete(key);
      store.upsertMessage(sessionId, msg.id, {
        ...msg,
        isStreaming: false,
        isUsingTool: false,
      });
    }
    for (const [k, queued] of this.streamingQueue) {
      const queuedAgentId = queued.senderId || queued.agentId;
      if (
        queued.sessionId === sessionId &&
        (!messageId || queued.id === messageId) &&
        (!agentId || queuedAgentId === agentId)
      ) {
        this.cancelledMessageKeys.add(k);
        this.activeStreamingLastSeen.delete(k);
        this.completedMessageKeys.set(k, Date.now());
        this.streamingQueue.delete(k);
        this.typingQueue.delete(k);
      }
    }
    store.clearSessionRunningState(sessionId);
  }

  private cloudGroupsSyncTimer: ReturnType<typeof setTimeout> | null = null;

  private scheduleCloudGroupsSync(): void {
    if (this.cloudGroupsSyncTimer !== null) {
      clearTimeout(this.cloudGroupsSyncTimer);
    }
    this.cloudGroupsSyncTimer = setTimeout(() => {
      this.cloudGroupsSyncTimer = null;
      useEdenStore.getState().syncCloudGroups().catch(() => {});
    }, 250);
  }

  cancelGeneration(sessionId: string, agentId?: string) {
    if (!sessionId) return;
    wsClient.send({ type: "cancel_generation", data: { sessionId, agentId } });
    this.applyLocalGenerationCancellation(sessionId, undefined, agentId);
  }
}

export const webSocketService = new WebSocketService();
