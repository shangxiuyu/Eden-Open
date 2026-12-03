/**
 * WebSocket Client - WebSocket 客户端
 *
 * 管理与服务器的 WebSocket 连接
 */

import type {
  WSMessage,
  CreateSessionRequest,
  SendMessageRequest,
  A2UIUserAction,
} from "@shared/types";

import { getAccessToken, useAuthStore } from "~/store/authStore";

export type WSMessageHandler = (message: WSMessage) => void;

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: any[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

export class WebSocketClient {
  private ws: WebSocket | null = null;
  private handlers: Set<WSMessageHandler> = new Set();
  private connectionHandlers: Set<(connected: boolean) => void> = new Set();
  private reconnectTimer: number | null = null;
  private messageQueue: WSMessage[] = [];
  private url: string;
  private reconnectEnabled = false;
  private authRefreshInProgress = false;
  private reconnectAttempts = 0;

  constructor(url: string) {
    this.url = url;
  }

  /**
   * 连接到服务器
   */
  connect(): Promise<void> {
    this.reconnectEnabled = true;
    if (this.ws?.readyState === WebSocket.OPEN) {
      debugLog("✅ WebSocket already connected");
      return Promise.resolve();
    }

    if (this.ws?.readyState === WebSocket.CONNECTING) {
      debugLog("⏳ WebSocket already connecting");
      return new Promise((resolve, reject) => {
        const checkInterval = setInterval(() => {
          if (this.ws?.readyState === WebSocket.OPEN) {
            clearInterval(checkInterval);
            resolve();
          } else if (!this.ws || this.ws.readyState === WebSocket.CLOSED) {
            clearInterval(checkInterval);
            reject(new Error("Connection failed"));
          }
        }, 100);
      });
    }

    return new Promise((resolve, reject) => {
      try {
        debugLog(`[WebSocketClient] Connecting to ${this.url}...`);
        const socket = new WebSocket(this.url);
        this.ws = socket;

        socket.onopen = () => {
          if (this.ws !== socket) return;
          debugLog(`✅ WebSocket connected to ${this.url}`);
          this.reconnectAttempts = 0;
          this.notifyConnection(true);
          this.clearReconnectTimer();
          // WS handshake auth (SaaS stage 1, M3/M5): send the bearer token as the
          // first frame so the backend can bind this connection to the real user
          // before any business message. Harmless when auth is disabled.
          const token = getAccessToken();
          // Guest mode is the unauthenticated local runtime. Sending its
          // synthetic token as an auth frame makes the local server reject an
          // otherwise valid socket and leaves responsive/mobile views empty.
          if (token && token !== "guest-token" && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "auth", data: { token } }));
          }
          this.flushQueue();
          resolve();
        };

        socket.onmessage = (event) => {
          if (this.ws !== socket) return;
          try {
            const message: WSMessage = JSON.parse(event.data);
            // Auth handshake failed (token expired/invalid): refresh once and
            // reconnect; if that fails the session is dead -> back to login.
            if (message.type === "auth_error") {
              console.warn("[WebSocketClient] auth_error from server");
              this.refreshAfterAuthenticationFailure(socket);
              return;
            }
            this.handlers.forEach((handler) => handler(message));
          } catch (error) {
            console.error("❌ Error parsing message:", error);
          }
        };

        socket.onerror = (error) => {
          console.error("❌ WebSocket error:", error);
          // Only reject if we're still in the connecting phase
          if (this.ws === socket && socket.readyState === WebSocket.CONNECTING) {
            reject(error);
          }
        };

        socket.onclose = () => {
          if (this.ws !== socket) return;
          debugLog("👋 WebSocket disconnected");
          this.ws = null;
          this.notifyConnection(false);
          if (this.reconnectEnabled) this.scheduleReconnect();
        };
      } catch (error) {
        reject(error);
      }
    });
  }

  /**
   * 断开连接
   */
  disconnect(): void {
    this.reconnectEnabled = false;
    this.authRefreshInProgress = false;
    this.reconnectAttempts = 0;
    this.clearReconnectTimer();
    this.messageQueue = [];
    const socket = this.ws;
    this.ws = null;
    if (socket) {
      this.notifyConnection(false);
      socket.close();
    }
  }

  /**
   * 发送消息
   */
  send(message: WSMessage): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      debugLog("[WebSocketClient] Sending message:", message);
      this.ws.send(JSON.stringify(message));
      debugLog("[WebSocketClient] Message sent successfully");
    } else {
      if (!this.reconnectEnabled && !this.authRefreshInProgress) {
        debugLog("[WebSocketClient] Dropping message after disconnect:", message.type);
        return;
      }
      debugLog("[WebSocketClient] WebSocket not ready, queuing message:", message.type);
      if (this.messageQueue.length >= 500) {
        this.messageQueue.shift();
      }
      this.messageQueue.push(message);

      // If closed/null, try to connect
      if (this.reconnectEnabled && (!this.ws || this.ws.readyState === WebSocket.CLOSED)) {
        this.connect().catch((err) => console.error("[WebSocketClient] Auto-connect failed:", err));
      }
    }
  }

  /**
   * 发送队列中的消息
   */
  private flushQueue(): void {
    if (this.messageQueue.length > 0) {
      debugLog(`[WebSocketClient] Flushing ${this.messageQueue.length} queued messages`);
      while (this.messageQueue.length > 0 && this.ws && this.ws.readyState === WebSocket.OPEN) {
        const msg = this.messageQueue.shift()!;
        this.ws.send(JSON.stringify(msg));
      }
    }
  }

  /**
   * 订阅消息
   */
  subscribe(handler: WSMessageHandler): () => void {
    this.handlers.add(handler);
    debugLog(`[WebSocketClient] Subscribe called. Handlers count: ${this.handlers.size}`);
    return () => {
      this.handlers.delete(handler);
    };
  }

  /** Subscribe to transport state without creating another socket owner. */
  subscribeConnection(handler: (connected: boolean) => void): () => void {
    this.connectionHandlers.add(handler);
    handler(this.ws?.readyState === WebSocket.OPEN);
    return () => this.connectionHandlers.delete(handler);
  }

  /**
   * 获取会话列表
   */
  getSessionList(): void {
    this.send({ type: "session_list", data: {} });
  }

  /**
   * 创建会话
   */
  createSession(request: CreateSessionRequest): void {
    this.send({ type: "create_session", data: request });
  }

  /**
   * 强制总结会话标题
   */
  forceSummarizeSession(sessionId: string): void {
    this.send({ type: "force_summarize_session", data: { sessionId } });
  }

  /**
   * 删除聊天
   */
  deleteSession(sessionId: string): void {
    this.send({ type: "delete_session", data: { sessionId } });
  }

  /**
   * 更新聊天会话信息（重命名、修改元数据等）
   */
  updateSession(sessionId: string, updates: Record<string, any>): void {
    this.send({ type: "update_session", data: { sessionId, updates } });
  }

  /**
   * 获取消息历史
   */
  getMessageHistory(sessionId: string): void {
    this.send({ type: "message_history", data: { sessionId } });
  }

  /**
   * 发送消息
   */
  sendMessage(request: SendMessageRequest): void {
    debugLog("💬 sendMessage called:", request);
    const id = request.id || globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
    this.send({ type: "message", data: { ...request, id } });
  }

  /**
   * 发红包（Token 红包，仿微信）。一期仅发送，后端扣 Token 入托管并广播红包卡片。
   */
  sendRedPacket(request: {
    id?: string;
    sessionId: string;
    amount: number;
    count: number;
    mode: "lucky" | "exclusive";
    greeting?: string;
    recipientId?: string;
    recipientName?: string;
  }): void {
    const id = request.id || globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
    this.send({ type: "red_packet", data: { ...request, id } });
  }

  /**
   * 领取/拆红包
   */
  claimRedPacket(request: {
    sessionId: string;
    redPacketId: string;
    messageId?: string;
  }): void {
    this.send({ type: "claim_red_packet", data: request });
  }

  addComment(momentId: string, content: string, replyToId?: string, replyToName?: string): void {
    this.send({ type: "add_comment", data: { momentId, content, replyToId, replyToName } });
  }

  createUserMoment(
    content: string,
    avatar?: string,
    clientRequestId?: string,
    extras?: { files?: any[]; images?: string[]; videos?: string[] }
  ): void {
    this.send({
      type: "create_user_moment",
      data: {
        content,
        avatar,
        clientRequestId,
        ...(extras?.files?.length ? { files: extras.files } : {}),
        ...(extras?.images?.length ? { images: extras.images } : {}),
        ...(extras?.videos?.length ? { videos: extras.videos } : {}),
      },
    });
  }

  /**
   * 获取技能列表
   */
  getSkills(): void {
    this.send({ type: "get_skills", data: {} });
  }

  /**
   * 发现本地技能
   */
  discoverSkills(): void {
    this.send({ type: "discover_skills", data: {} });
  }

  /**
   * 初始化本地技能
   */
  initSkills(): void {
    this.send({ type: "init_skills", data: {} });
  }

  /**
   * 发现技能仓库
   */
  discoverRepos(): void {
    this.send({ type: "discover_repos", data: {} });
  }

  /**
   * 选择技能仓库
   */
  selectRepo(repoPath: string): void {
    this.send({ type: "select_repo", data: { path: repoPath } });
  }

  /**
   * 切换技能启用状态
   */
  toggleSkill(skillPath: string): void {
    this.send({ type: "toggle_skill", data: { path: skillPath } });
  }

  /**
   * 更新技能参数
   */
  updateSkillParams(skillPath: string, params: any): void {
    this.send({ type: "configure_skill_params", data: { path: skillPath, params } });
  }

  /**
   * 更新 Agent 挂载的技能
   */
  updateAgentSkills(agentId: string, skills: string[]): void {
    this.send({ type: "update_agent_skills", data: { agentId, skills } });
  }

  /**
   * Discovery
   */
  getInterests(): void {
    this.send({ type: "get_interests", data: {} });
  }

  addInterest(keyword: string): void {
    this.send({ type: "add_interest", data: { keyword } });
  }

  removeInterest(id: string): void {
    this.send({ type: "remove_interest", data: { id } });
  }

  likeMoment(momentId: string): void {
    this.send({ type: "like_moment", data: { momentId } });
  }

  getLlmConfigs(): void {
    this.send({ type: "get_llm_configs", data: {} });
  }

  updateLlmConfig(id: string, updates: any): void {
    this.send({ type: "update_llm_config", data: { id, updates } });
  }

  addLlmConfig(config: any): void {
    this.send({ type: "add_llm_config", data: config });
  }

  deleteLlmConfig(id: string): void {
    this.send({ type: "delete_llm_config", data: { id } });
  }

  scanLocalModels(sources?: string[]): void {
    this.send({ type: "scan_local_models", data: { sources } });
  }

  probeLlmConfigs(ids?: string[]): void {
    this.send({ type: "probe_llm_configs", data: { ids } });
  }

  /**
   * A2UI Protocol Methods
   */
  getAgentConfigUI(agentId: string): void {
    this.send({ type: "get_agent_config_ui", data: { agentId } });
  }

  sendA2UIUserAction(agentId: string, action: A2UIUserAction): void {
    this.send({ type: "a2ui_user_action", data: { agentId, action } });
  }

  getMiniPrograms(): void {
    this.send({ type: "get_mini_programs", data: {} });
  }

  deleteMiniProgram(appId: string): void {
    this.send({ type: "delete_mini_program", data: { appId } });
  }

  getMiniProgramState(sessionId: string, appId: string): void {
    this.send({ type: "get_mp_state", data: { sessionId, appId } });
  }

  syncMiniProgramState(sessionId: string, appId: string, state: any): void {
    this.send({ type: "sync_mp_state", data: { sessionId, appId, state } });
  }

  emitMiniProgramAction(sessionId: string, appId: string, action: string, data: any, targetSessionId?: string | null): void {
    this.send({ type: "emit_mp_action", data: { sessionId, appId, action, data, targetSessionId } });
  }

  startMiniProgram(appId: string): void {
    this.send({ type: "start_mini_program", data: { appId } });
  }

  stopMiniProgram(appId: string): void {
    this.send({ type: "stop_mini_program", data: { appId } });
  }

  getMpRuntimeStatus(appId: string): void {
    this.send({ type: "get_mp_runtime_status", data: { appId } });
  }

  getMpLogs(appId: string): void {
    this.send({ type: "get_mp_logs", data: { appId } });
  }

  /**
   * Official Accounts / Articles
   */
  getArticles(limit: number = 50): void {
    this.send({
      type: "get_articles",
      data: { limit },
    });
  }

  /** 新建/编辑一个公众号主题。id 留空=新建。 */
  upsertAccount(payload: {
    id?: string;
    agentId: string;
    name: string;
    avatar?: string;
    description?: string;
  }): void {
    this.send({ type: "upsert_account", data: payload });
  }

  deleteAccount(id: string): void {
    this.send({ type: "delete_account", data: { id } });
  }

  approveArticle(articleId: string): void {
    this.send({ type: "approve_article", data: { articleId } });
  }

  rejectArticle(articleId: string): void {
    this.send({ type: "reject_article", data: { articleId } });
  }

  generateAiDaily(force: boolean = false): void {
    this.send({ type: "generate_ai_daily", data: { force } });
  }

  getMoments(limit: number = 50): void {
    this.send({
      type: "get_moments",
      data: { limit },
    });
  }

  getSubscriptions(userId: string = "WebUser"): void {
    this.send({ type: "get_subscriptions", data: { userId } });
  }

  subscribeToAgent(agentId: string, userId: string = "WebUser"): void {
    this.send({ type: "subscribe", data: { agentId, userId } });
  }

  unsubscribeFromAgent(agentId: string, userId: string = "WebUser"): void {
    this.send({ type: "unsubscribe", data: { agentId, userId } });
  }

  /**
   * 计划重连（指数退避算法 + Jitter 扰动，避免雪崩效应）
   */
  private scheduleReconnect(): void {
    if (!this.reconnectEnabled) return;
    this.clearReconnectTimer();

    // 基础延时 3000ms（与单测及服务端预期严格兼容），随失败次数按 1.5 倍递增，最高封顶 15000ms
    const baseDelay = Math.min(3000 * Math.pow(1.5, this.reconnectAttempts), 15000);
    // 重试第 2 次及以后注入 0~300ms 随机抖动，避免集群雪崩
    const jitter = this.reconnectAttempts > 0 ? Math.floor(Math.random() * 300) : 0;
    const delay = Math.round(baseDelay + jitter);

    this.reconnectAttempts++;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.reconnectEnabled) return;
      debugLog(`🔄 Attempting to reconnect (attempt #${this.reconnectAttempts}, delay ${delay}ms)...`);
      this.connect().catch((error) => {
        console.error("❌ Reconnect failed:", error);
      });
    }, delay);
  }

  /**
   * 清除重连定时器
   */
  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private notifyConnection(connected: boolean): void {
    this.connectionHandlers.forEach((handler) => handler(connected));
  }

  private refreshAfterAuthenticationFailure(socket: WebSocket): void {
    if (this.authRefreshInProgress || this.ws !== socket) return;
    this.authRefreshInProgress = true;
    const shouldReconnect = this.reconnectEnabled;
    this.reconnectEnabled = false;
    this.clearReconnectTimer();
    this.ws = null;
    socket.close();
    this.notifyConnection(false);

    useAuthStore.getState().refresh().then((ok: boolean) => {
      this.authRefreshInProgress = false;
      if (ok && shouldReconnect) {
        this.reconnectEnabled = true;
        this.scheduleReconnect();
      } else if (!ok) {
        void useAuthStore.getState().logout();
      }
    }).catch(() => {
      this.authRefreshInProgress = false;
      void useAuthStore.getState().logout();
    });
  }
}

// 创建单例

// Helper to determine WS URL
function getWebSocketURL() {
  // In development, connect directly to backend to avoid Vite proxy issues
  // @ts-ignore
  if (import.meta.env?.DEV) {
    // @ts-ignore
    const backendPort = String(import.meta.env?.VITE_DEV_BACKEND_PORT || "8000");
    return `ws://127.0.0.1:${backendPort}/ws/chat`;
  }
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const host = window.location.host;
  return `${protocol}//${host}/ws/chat`;
}

// Create singleton with dynamic URL
const finalUrl = getWebSocketURL();
debugLog(`[WebSocketClient] Final WebSocket URL: ${finalUrl}`);
export const wsClient = new WebSocketClient(finalUrl);
