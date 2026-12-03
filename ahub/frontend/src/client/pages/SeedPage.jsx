/**
 * INPUT: 无（读 useSeedStore / useEdenStore / window.ahubCapture）
 * OUTPUT: Seed（对话采集）来源授权、对话数据管理与查看页
 * POS: /seed 路由，从「我的」进入
 * PROTOCOL: 变更时更新头部并检查 pages/CLAUDE.md
 *
 * Seed = 把用户与已入驻 AI 的对话作为重要资源采集下来（仅存本机），作为 Tree 的种子。
 * 注意：开启 Tree 沉淀后，被沉淀的内容会随提炼请求发送给用户配置的模型服务。
 * 页面按 AI 来源管理授权，按对话展示与检索采集数据；移动端使用来源横滑、按需搜索和采集设置弹层。
 */
import React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ChevronRight,
  Clock3,
  Code2,
  Eye,
  Layers,
  MessageSquareText,
  Search,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { useEdenStore } from "@/store/useEdenStore";
import { useSeedStore, captureKeyForAgent } from "@/store/useSeedStore";
import { sessionHistoryDB } from "@/services/storage/sessionHistory";
import { wsClient } from "@/utils/WebSocketClient";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { MarkdownView } from "@/components/common/MarkdownView";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { MobileIconButton } from "@/components/common/MobileIconButton";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import { SearchField } from "@/components/common/SearchField";
import { AgentAvatar as StandardAgentAvatar } from "@/components/common/AgentAvatar";

const EDEN_ROOM_CAPTURE_KEY = "eden-room";
const GROUP_SOURCE_ID = "__eden_groups__";

function capApi() {
  return typeof window !== "undefined" ? window.ahubCapture : undefined;
}

function isWebAgent(agent) {
  return agent?.type === "web" || agent?.category === "web";
}

// 后端按「采集桶 + 会话 id」认一场对话，前端两个 id 拼起来就能对上
function seedLookupKey(captureKey, convId) {
  return `${captureKey}\u001f${convId}`;
}

export function SeedPage() {
  const navigate = useNavigate();
  const agents = useEdenStore((s) => s.agents);
  const sessions = useEdenStore((s) => s.sessions);
  const storeMessages = useEdenStore((s) => s.messages);
  const { enabled, setEnabled, disabledIds, setAuthorized } = useSeedStore();

  const [filterTab, setFilterTab] = React.useState("all"); // "all" | "web" | "cli" | "group"
  const [sourceData, setSourceData] = React.useState({}); // agentId -> conversations (web capture)
  const [nativeMessagesMap, setNativeMessagesMap] = React.useState({}); // sessionId -> messages (local / group / seed fallback)
  const [excludedRoomIds, setExcludedRoomIds] = React.useState([]);
  const [selectedAgentId, setSelectedAgentId] = React.useState(null);
  const [selectedConversationId, setSelectedConversationId] = React.useState(null);
  const [detailOpen, setDetailOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const [submittedQuery, setSubmittedQuery] = React.useState("");
  const isComposingRef = React.useRef(false);
  const [mobileSearchOpen, setMobileSearchOpen] = React.useState(false);
  const [captureSettingsOpen, setCaptureSettingsOpen] = React.useState(false);

  // 输入即搜防抖（200ms），支持实时检索与输入法拼音合成保护
  React.useEffect(() => {
    if (isComposingRef.current) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setSubmittedQuery("");
      return;
    }
    const timer = setTimeout(() => {
      setSubmittedQuery(trimmed);
    }, 200);
    return () => clearTimeout(timer);
  }, [query]);

  const nativeAvailable = !!capApi();

  // 所有入驻 Agent
  const allAgents = React.useMemo(
    () => (agents || []).filter((a) => a && a.id),
    [agents]
  );

  // 网页 AI
  const webAgents = React.useMemo(
    () => allAgents.filter(isWebAgent),
    [allAgents]
  );

  // 本地 CLI / 原生 Agent
  const cliAgents = React.useMemo(
    () => allAgents.filter((a) => !isWebAgent(a)),
    [allAgents]
  );

  const refreshCollections = React.useCallback(async () => {
    const api = capApi();
    if (!api) return;
    const next = {};
    for (const a of webAgents) {
      try {
        const res = await api.get(captureKeyForAgent(a.id));
        next[a.id] = res?.conversations || [];
      } catch {
        next[a.id] = [];
      }
    }
    setSourceData(next);
  }, [webAgents]);

  React.useEffect(() => {
    refreshCollections();
  }, [refreshCollections]);

  // 后端 Seed 的沉淀进度（覆盖网页 AI、本地 CLI 与站内群聊全源上下文）
  const [seedState, setSeedState] = React.useState({});

  const refreshSeedState = React.useCallback(async () => {
    try {
      const res = await fetch("/api/seed/conversations?limit=500");
      const data = await res.json();
      if (!data?.success) return;
      const next = {};
      for (const item of data.conversations || []) {
        next[seedLookupKey(item.captureKey, item.conversationId)] = item;
      }
      setSeedState(next);
    } catch {
      /* 沉淀进度只是附带信息，取不到就先不显示 */
    }
  }, []);

  React.useEffect(() => {
    refreshSeedState();
  }, [refreshSeedState]);

  React.useEffect(() => {
    fetch("/api/tree/auto-distill/config")
      .then((res) => res.json())
      .then((data) => {
        if (data?.success && Array.isArray(data?.config?.excluded_room_ids)) {
          setExcludedRoomIds(data.config.excluded_room_ids);
        }
      })
      .catch(() => {});
  }, []);

  React.useEffect(() => {
    const api = capApi();
    if (!api?.onUpdate) return;
    const off = api.onUpdate(() => {
      refreshCollections();
      refreshSeedState();
    });
    return () => {
      try {
        off && off();
      } catch {}
    };
  }, [refreshCollections, refreshSeedState]);

  const seedRecordFor = React.useCallback(
    (agent, conversation) => {
      if (!agent || !conversation) return null;
      if (!isWebAgent(agent)) {
        return seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, conversation.convId)] || null;
      }
      return seedState[seedLookupKey(captureKeyForAgent(agent.id), conversation.convId)] || null;
    },
    [seedState]
  );

  // Tree 里「来源」链接指回这里（/seed?conversation=<pk>），选中对应来源与对话并展开详情。
  const [searchParams, setSearchParams] = useSearchParams();
  const conversationParam = searchParams.get("conversation");
  React.useEffect(() => {
    if (!conversationParam || !Object.keys(seedState).length) return;
    const record = Object.values(seedState).find((item) => item.id === conversationParam);
    if (!record) return;
    if (record.captureKey === EDEN_ROOM_CAPTURE_KEY) {
      const targetAgent =
        record.metadata?.roomType === "group" || !record.metadata?.agentId
          ? GROUP_SOURCE_ID
          : record.metadata.agentId;
      setSelectedAgentId(targetAgent);
    } else {
      const agentId = String(record.captureKey || "").replace(/^web-agent:/, "");
      if (agentId) setSelectedAgentId(agentId);
    }
    setSelectedConversationId(record.conversationId);
    setDetailOpen(true);
    const next = new URLSearchParams(searchParams);
    next.delete("conversation");
    setSearchParams(next, { replace: true });
  }, [conversationParam, seedState]);

  // 重置是唯一一处明知会让同一批内容二次进 Tree 的操作，所以只由用户显式触发
  const [seedResetting, setSeedResetting] = React.useState(false);
  const resetSeedCursor = React.useCallback(
    async (conversationPk) => {
      if (!conversationPk) return;
      setSeedResetting(true);
      try {
        await fetch(`/api/seed/conversations/${encodeURIComponent(conversationPk)}/reset`, {
          method: "POST",
        });
        await refreshSeedState();
      } catch {
        /* 重置失败就维持原状，用户可以再点一次 */
      } finally {
        setSeedResetting(false);
      }
    },
    [refreshSeedState]
  );

  const buildSessionConversation = React.useCallback(
    (s, seedRec, fallbackTitle = "本地对话") => {
      const sid = s?.id || seedRec?.conversationId;
      const sMsgs = storeMessages?.get(sid);
      const cachedMsgs = nativeMessagesMap[sid];
      let messages = [];

      if (Array.isArray(sMsgs) && sMsgs.length > 0) {
        messages = sMsgs.map((m) => ({
          id: m.id,
          role: m.sender === "user" || m.isUser ? "user" : "assistant",
          senderName: m.senderName || m.sender || "",
          content: m.content || "",
          timestamp: m.timestamp,
          toolCalls: m.toolCalls,
          toolResults: m.toolResults,
          reasoning: m.reasoning,
        }));
      } else if (Array.isArray(cachedMsgs) && cachedMsgs.length > 0) {
        messages = cachedMsgs;
      } else if (s?.lastMessage?.content) {
        messages = [{
          role: s.lastMessage.sender === "user" || s.lastMessage.isUser ? "user" : "assistant",
          senderName: s.lastMessage.senderName || s.lastMessage.sender || "",
          content: s.lastMessage.content,
          timestamp: s.lastMessage.timestamp,
        }];
      }

      const previewText =
        s?.lastMessage?.content || s?.summary || (messages[messages.length - 1]?.content) || "";
      return {
        convId: sid,
        title: s?.name || seedRec?.title || (previewText ? previewText.slice(0, 40) : fallbackTitle),
        updatedAt: s?.updatedAt || s?.createdAt || seedRec?.sourceUpdatedAt || Date.now(),
        isNativeSession: true,
        sessionId: sid,
        messages,
      };
    },
    [nativeMessagesMap, storeMessages]
  );

  // 全量来源数据组装（包含 网页 AI、本地 CLI / 原生 AI 与 站内群聊房间）
  const allSourceRows = React.useMemo(() => {
    const activeSearch = submittedQuery.trim();
    const edenSeedRecords = Object.values(seedState).filter(
      (item) => item?.captureKey === EDEN_ROOM_CAPTURE_KEY
    );
    const agentRows = allAgents.map((agent) => {
      const isWeb = isWebAgent(agent);
      if (isWeb) {
        const conversations = sourceData[agent.id] || [];
        const matchCount = activeSearch
          ? conversations.filter((c) => matchConversation(c, activeSearch)).length
          : null;
        return {
          agent,
          isWeb: true,
          isGroup: false,
          kind: "web",
          authorized: !disabledIds.includes(agent.id),
          conversations,
          count: conversations.length,
          matchCount,
          updatedAt: latestConversationTime(conversations),
        };
      }

      // 本地 CLI / 原生 Agent：从 sessions 与后端 Seed 索引合并匹配该 agent 的会话
      const agentSessions = (sessions || []).filter(
        (s) => (s.type === "direct" && s.agentId === agent.id) || s.id === agent.id
      );

      const validSessions = agentSessions.filter((s) => {
        const sMsgs = storeMessages?.get(s.id);
        const hasStoreMsgs = Array.isArray(sMsgs) && sMsgs.length > 0;
        const hasLocalMsgs = Array.isArray(nativeMessagesMap[s.id]) && nativeMessagesMap[s.id].length > 0;
        const hasLastMessage = Boolean(s.lastMessage?.content && String(s.lastMessage.content).trim());
        const hasSeedRec = Boolean(seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)]);
        return hasStoreMsgs || hasLocalMsgs || hasLastMessage || hasSeedRec;
      });
      const displaySessions = validSessions.length > 0 ? validSessions : agentSessions;

      const convMap = new Map();
      for (const s of displaySessions) {
        const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)];
        convMap.set(s.id, buildSessionConversation(s, seedRec, "本地对话"));
      }
      for (const rec of edenSeedRecords) {
        if (rec?.metadata?.agentId === agent.id && !convMap.has(rec.conversationId)) {
          convMap.set(rec.conversationId, buildSessionConversation(null, rec, "本地对话"));
        }
      }

      const conversations = Array.from(convMap.values()).sort((a, b) => {
        const tA = new Date(a.updatedAt).getTime() || 0;
        const tB = new Date(b.updatedAt).getTime() || 0;
        return tB - tA;
      });

      const roomKeys = [agent.id, ...conversations.map((c) => c.convId)];
      const authorized = !roomKeys.some((k) => excludedRoomIds.includes(k));
      const matchCount = activeSearch
        ? conversations.filter((c) => matchConversation(c, activeSearch)).length
        : null;

      return {
        agent,
        isWeb: false,
        isGroup: false,
        kind: "cli",
        authorized,
        conversations,
        count: conversations.length,
        matchCount,
        updatedAt: latestConversationTime(conversations),
      };
    });

    // 站内群聊房间（type === "group" 或后端 Seed 中标记为 group 的房间）
    const groupConvMap = new Map();
    const directIds = new Set(
      (sessions || [])
        .filter((s) => s.type === "direct")
        .map((s) => s.id)
    );
    for (const s of (sessions || []).filter((item) => item.type === "group")) {
      const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)];
      groupConvMap.set(s.id, buildSessionConversation(s, seedRec, "站内群聊"));
    }
    for (const rec of edenSeedRecords) {
      const isDirect = rec?.metadata?.roomType === "direct" || directIds.has(rec.conversationId);
      if (!isDirect && !groupConvMap.has(rec.conversationId)) {
        groupConvMap.set(rec.conversationId, buildSessionConversation(null, rec, "站内群聊"));
      }
    }
    const groupConversations = Array.from(groupConvMap.values()).sort((a, b) => {
      const tA = new Date(a.updatedAt).getTime() || 0;
      const tB = new Date(b.updatedAt).getTime() || 0;
      return tB - tA;
    });
    const groupMatchCount = activeSearch
      ? groupConversations.filter((c) => matchConversation(c, activeSearch)).length
      : null;
    const groupRow = {
      agent: { id: GROUP_SOURCE_ID, name: "站内群聊", type: "group" },
      isWeb: false,
      isGroup: true,
      kind: "group",
      authorized: ![GROUP_SOURCE_ID, ...groupConversations.map((c) => c.convId)].some((k) =>
        excludedRoomIds.includes(k)
      ),
      conversations: groupConversations,
      count: groupConversations.length,
      matchCount: groupMatchCount,
      updatedAt: latestConversationTime(groupConversations),
    };

    return [groupRow, ...agentRows];
  }, [
    allAgents,
    disabledIds,
    buildSessionConversation,
    excludedRoomIds,
    nativeMessagesMap,
    seedState,
    sessions,
    sourceData,
    storeMessages,
    submittedQuery,
  ]);

  // 全局搜索结果：跨越 Web AI、本地 CLI 与站内群聊的全部聊天记录
  const globalSearchResults = React.useMemo(() => {
    const q = submittedQuery.trim();
    if (!q) return [];
    const results = [];
    for (const row of allSourceRows) {
      for (const conv of row.conversations) {
        if (matchConversation(conv, q)) {
          results.push({
            ...conv,
            agent: row.agent,
            isWeb: row.isWeb,
          });
        }
      }
    }
    results.sort((a, b) => {
      const tA = new Date(a.updatedAt).getTime() || 0;
      const tB = new Date(b.updatedAt).getTime() || 0;
      return tB - tA;
    });
    return results;
  }, [allSourceRows, submittedQuery]);

  // 根据当前选择的 Tab 与搜索关键词进行过滤：搜索状态下仅展示有命中结果的来源
  const filteredSourceRows = React.useMemo(() => {
    let rows = allSourceRows;
    if (submittedQuery.trim()) {
      rows = rows.filter((r) => (r.matchCount || 0) > 0);
    }
    if (filterTab === "web") return rows.filter((r) => r.kind === "web");
    if (filterTab === "cli") return rows.filter((r) => r.kind === "cli");
    if (filterTab === "group") return rows.filter((r) => r.kind === "group");
    return rows;
  }, [allSourceRows, filterTab, submittedQuery]);

  React.useEffect(() => {
    if (filteredSourceRows.length === 0) {
      setSelectedAgentId(null);
      return;
    }
    const stillExists = filteredSourceRows.some((row) => row.agent.id === selectedAgentId);
    if (stillExists) return;
    const preferred = filteredSourceRows.find((row) => row.authorized && row.count > 0) || filteredSourceRows[0];
    setSelectedAgentId(preferred.agent.id);
  }, [filteredSourceRows, selectedAgentId]);

  const selectedRow =
    filteredSourceRows.find((row) => row.agent.id === selectedAgentId) || filteredSourceRows[0] || null;
  const selectedConversations = selectedRow?.conversations || [];

  const selectedConversation = React.useMemo(() => {
    if (submittedQuery.trim()) {
      if (selectedConversationId) {
        const match = globalSearchResults.find((c) => c.convId === selectedConversationId);
        if (match) return match;
      }
      return globalSearchResults[0] || null;
    }

    if (selectedConversationId) {
      const match = selectedConversations.find((c) => c.convId === selectedConversationId);
      if (match) return match;
    }
    // 优先选取首个有消息的会话作为默认项
    const firstWithMsg = selectedConversations.find((c) => Array.isArray(c.messages) && c.messages.length > 0);
    return firstWithMsg || selectedConversations[0] || null;
  }, [globalSearchResults, selectedConversationId, selectedConversations, submittedQuery]);

  const activeAgent = React.useMemo(() => {
    if (submittedQuery.trim() && selectedConversation?.agent) {
      return selectedConversation.agent;
    }
    return selectedRow?.agent || null;
  }, [selectedConversation, selectedRow, submittedQuery]);

  React.useEffect(() => {
    if (!selectedConversation) {
      setSelectedConversationId(null);
      return;
    }
    if (selectedConversation.convId !== selectedConversationId) {
      setSelectedConversationId(selectedConversation.convId);
    }
  }, [selectedConversation, selectedConversationId]);

  // 批量预热并加载所有本地会话的历史消息，确保全局搜索能覆盖所有本地会话的多轮记录
  React.useEffect(() => {
    if (!sessions || sessions.length === 0) return;
    const sessionIds = sessions.map((s) => s.id).filter(Boolean);
    if (sessionIds.length === 0) return;
    let cancelled = false;
    sessionHistoryDB
      .getMessagesForSessions(sessionIds, { limitPerSession: 300 })
      .then((grouped) => {
        if (cancelled) return;
        setNativeMessagesMap((prev) => {
          let changed = false;
          const next = { ...prev };
          for (const [sid, msgs] of Object.entries(grouped)) {
            if (Array.isArray(msgs) && msgs.length > 0 && (!next[sid] || next[sid].length < msgs.length)) {
              next[sid] = msgs.map((m) => ({
                id: m.id,
                role: m.sender === "user" || m.isUser ? "user" : "assistant",
                content: m.content || "",
                timestamp: m.timestamp || m.createdAt,
                toolCalls: m.toolCalls,
                toolResults: m.toolResults,
                reasoning: m.reasoning,
              }));
              changed = true;
            }
          }
          return changed ? next : prev;
        });
      })
      .catch((err) => {
        console.warn("[Seed] Failed to preload local sessions from IndexedDB:", err);
      });
    return () => {
      cancelled = true;
    };
  }, [sessions]);

  // 异步按需加载选中的本地会话完整历史：双通道（WebSocket 请求后端持久库 + IndexedDB 缓存兜底）
  React.useEffect(() => {
    if (!selectedConversationId) return;
    const isNative = selectedConversation?.isNativeSession;
    if (!isNative) return;

    // 1. 发起 WebSocket 请求向 Eden 后端获取权威历史消息
    try {
      wsClient.getMessageHistory(selectedConversationId);
    } catch (err) {
      console.warn("[Seed] wsClient.getMessageHistory failed:", err);
    }

    // 2. 本地缓存读取兜底
    if (!nativeMessagesMap[selectedConversationId]) {
      let cancelled = false;
      sessionHistoryDB.getMessages(selectedConversationId, { limit: 300 })
        .then((msgs) => {
          if (cancelled || !Array.isArray(msgs) || msgs.length === 0) return;
          const mapped = msgs.map((m) => ({
            id: m.id,
            role: m.sender === "user" || m.isUser ? "user" : "assistant",
            content: m.content || "",
            timestamp: m.timestamp || m.createdAt,
            toolCalls: m.toolCalls,
            toolResults: m.toolResults,
            reasoning: m.reasoning,
          }));
          setNativeMessagesMap((prev) => ({ ...prev, [selectedConversationId]: mapped }));
        })
        .catch((err) => {
          console.warn("[Seed] Failed to load cached session messages:", err);
        });
      return () => {
        cancelled = true;
      };
    }
  }, [selectedConversationId, selectedConversation?.isNativeSession, nativeMessagesMap]);

  // 完整解析当前选中的会话：实时响应 storeMessages 与 nativeMessagesMap
  const activeConversationWithDetails = React.useMemo(() => {
    if (!selectedConversation) return null;
    if (selectedConversation.isNativeSession) {
      const sMsgs = storeMessages?.get(selectedConversation.convId);
      if (Array.isArray(sMsgs) && sMsgs.length > 0) {
        return {
          ...selectedConversation,
          messages: sMsgs.map((m) => ({
            id: m.id,
            role: m.sender === "user" || m.isUser ? "user" : "assistant",
            senderName: m.senderName || m.sender || "",
            content: m.content || "",
            timestamp: m.timestamp,
            toolCalls: m.toolCalls,
            toolResults: m.toolResults,
            reasoning: m.reasoning,
          })),
        };
      }
      if (Array.isArray(nativeMessagesMap[selectedConversation.convId]) && nativeMessagesMap[selectedConversation.convId].length > 0) {
        return {
          ...selectedConversation,
          messages: nativeMessagesMap[selectedConversation.convId],
        };
      }
    }
    return selectedConversation;
  }, [selectedConversation, storeMessages, nativeMessagesMap]);

  // 若选中的站内/群聊会话还没有完整消息（如历史房间或重启前对话），直接从 Seed 后端补齐消息
  React.useEffect(() => {
    if (!selectedConversation?.isNativeSession || !selectedConversation?.convId) return;
    const convId = selectedConversation.convId;
    const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, convId)];
    if (!seedRec?.id) return;
    const existingCount = activeConversationWithDetails?.messages?.length || 0;
    if (existingCount >= (seedRec.messageCount || 0) && existingCount > 0) return;

    let cancelled = false;
    fetch(`/api/seed/conversations/${encodeURIComponent(seedRec.id)}`)
      .then((res) => res.json())
      .then((data) => {
        if (cancelled || !data?.success || !Array.isArray(data.messages) || data.messages.length === 0) return;
        const mapped = data.messages.map((m) => ({
          id: m.metadata?.source_message_id || m.messageKey,
          role: m.role,
          senderName: m.metadata?.sender_name || m.metadata?.sender_id || "",
          content: m.content || "",
          timestamp: m.metadata?.timestamp || m.createdAt,
        }));
        setNativeMessagesMap((prev) => {
          const prevLen = Array.isArray(prev[convId]) ? prev[convId].length : 0;
          if (mapped.length <= prevLen) return prev;
          return { ...prev, [convId]: mapped };
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedConversation, seedState, activeConversationWithDetails?.messages?.length]);

  const handleSourceAuthorizedChange = React.useCallback(
    async (row, value) => {
      if (!row) return;
      if (row.isWeb) {
        setAuthorized(row.agent.id, value);
        return;
      }
      const targetIds = new Set([
        row.isGroup ? GROUP_SOURCE_ID : row.agent.id,
        ...(row.conversations || []).map((c) => c.convId).filter(Boolean),
      ]);
      const nextExcluded = value
        ? excludedRoomIds.filter((id) => !targetIds.has(id))
        : Array.from(new Set([...excludedRoomIds, ...targetIds]));
      setExcludedRoomIds(nextExcluded);
      try {
        await fetch("/api/tree/auto-distill/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ excluded_room_ids: nextExcluded }),
        });
      } catch {
        /* 保存失败不阻塞交互 */
      }
    },
    [excludedRoomIds, setAuthorized]
  );

  const clearRecords = async (agent) => {
    if (!agent) return;
    if (isWebAgent(agent)) {
      await capApi()?.clear?.(captureKeyForAgent(agent.id));
      setSourceData((current) => ({ ...current, [agent.id]: [] }));
      setSelectedConversationId(null);
      refreshCollections();
    } else {
      const confirmed = window.confirm(`确定清空与 ${agent.name} 的本地会话记录吗？`);
      if (!confirmed) return;
      const agentSessions = (sessions || []).filter((s) =>
        agent.id === GROUP_SOURCE_ID
          ? s.type === "group"
          : (s.type === "direct" && s.agentId === agent.id) || s.id === agent.id
      );
      for (const s of agentSessions) {
        await sessionHistoryDB.clearHistory(s.id).catch(() => {});
        useEdenStore.getState().deleteSession?.(s.id);
      }
      setNativeMessagesMap({});
      setSelectedConversationId(null);
    }
  };

  const totalConversations = allSourceRows.reduce((sum, row) => sum + row.count, 0);
  const webAuthorizedCount = allSourceRows.filter((row) => row.isWeb && row.authorized).length;
  const cliCount = cliAgents.length;
  const latestAt = latestConversationTime(allSourceRows.flatMap((row) => row.conversations));

  const tabCounts = React.useMemo(() => {
    const isSearching = Boolean(submittedQuery.trim());
    const baseRows = isSearching ? allSourceRows.filter((r) => (r.matchCount || 0) > 0) : allSourceRows;
    return {
      all: baseRows.length,
      web: baseRows.filter((r) => r.kind === "web").length,
      cli: baseRows.filter((r) => r.kind === "cli").length,
      group: baseRows.filter((r) => r.kind === "group").length,
    };
  }, [allSourceRows, submittedQuery]);

  const sourcePanelDetail = React.useMemo(() => {
    const isSearching = Boolean(submittedQuery.trim());
    if (isSearching) {
      const matchRows = allSourceRows.filter((r) => (r.matchCount || 0) > 0);
      const totalMatches = matchRows.reduce((sum, r) => sum + (r.matchCount || 0), 0);
      return `${matchRows.length} 个命中来源 · ${totalMatches} 条结果`;
    }
    return `${allSourceRows.length} 个来源 · ${totalConversations} 对话`;
  }, [allSourceRows, submittedQuery, totalConversations]);

  return (
    <div className="h-full w-full flex flex-col bg-background overflow-hidden">
      <MobilePageHeader
        title={detailOpen ? "会话详情" : "Seed"}
        onBack={detailOpen ? () => setDetailOpen(false) : () => navigate("/mine")}
        backLabel={detailOpen ? "返回对话列表" : "返回"}
        className="fixed inset-x-0 top-0 z-[80] h-12 px-3 lg:hidden"
        titleClassName="text-[18px]"
        right={
          !detailOpen ? (
            <div className="flex items-center gap-0.5">
              <MobileSearchButton
                active={mobileSearchOpen || !!query}
                onClick={() => setMobileSearchOpen((open) => !open)}
                label={mobileSearchOpen ? "收起搜索" : "搜索对话"}
              />
              <MobileIconButton
                icon={ShieldCheck}
                active={captureSettingsOpen}
                onClick={() => setCaptureSettingsOpen(true)}
                label="采集设置"
              />
            </div>
          ) : null
        }
      />
      <div className="h-12 shrink-0 lg:hidden" aria-hidden="true" />
      <MobilePageHeader
        title="Seed"
        onBack={() => navigate("/mine")}
        className="hidden h-14 shrink-0 px-4 lg:flex"
      />

      {!detailOpen && mobileSearchOpen ? (
        <div className="flex items-center gap-2 shrink-0 border-b border-border/40 bg-background px-3 py-2 lg:hidden">
          <div className="relative flex-1 flex items-center">
            <Search size={14} className="absolute left-2.5 text-muted-foreground pointer-events-none" />
            <input
              type="text"
              value={query}
              onCompositionStart={() => {
                isComposingRef.current = true;
              }}
              onCompositionEnd={(e) => {
                isComposingRef.current = false;
                const val = e.target.value;
                setQuery(val);
                setSubmittedQuery(val.trim());
              }}
              onChange={(e) => {
                const val = e.target.value;
                setQuery(val);
                if (!val.trim()) setSubmittedQuery("");
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  if (isComposingRef.current) return;
                  e.preventDefault();
                  setSubmittedQuery(query.trim());
                } else if (e.key === "Escape") {
                  setQuery("");
                  setSubmittedQuery("");
                }
              }}
              placeholder="搜索全部聊天记录 (输入即搜)..."
              className="h-9 w-full rounded-md border border-border/60 bg-card pl-8 pr-16 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary/50 focus:outline-none"
              autoFocus
            />
            <div className="absolute right-1.5 flex items-center gap-1">
              {query && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setSubmittedQuery("");
                  }}
                  className="p-1 text-muted-foreground hover:text-foreground"
                  aria-label="清空搜索"
                  title="清空"
                >
                  <X size={13} />
                </button>
              )}
              <button
                type="button"
                onClick={() => setSubmittedQuery(query.trim())}
                disabled={!query.trim()}
                className={`rounded px-2 py-1 text-xs font-medium transition-colors ${
                  query.trim() ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground/50"
                }`}
                title="立即搜索"
              >
                搜索
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-y-auto lg:overflow-hidden">
        <main className="mx-auto w-full max-w-[1680px] px-0 py-0 lg:flex lg:h-full lg:min-h-0 lg:flex-col lg:px-4 lg:pb-4">
          <section className="flex min-h-0 flex-1 flex-col bg-card lg:overflow-hidden lg:rounded-md lg:border lg:border-border/55">
            <div className="hidden h-[68px] shrink-0 items-center justify-between gap-4 border-b border-border/45 px-4 lg:flex">
              <div className="min-w-0 shrink">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-base font-medium">本地对话</h2>
                  <span
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground/75"
                    title="采集内容存在本机；开启 Tree 沉淀后，被沉淀的内容会发送给你配置的模型服务"
                  >
                    <ShieldCheck size={13} className="text-primary" /> 仅保存在本机 · 沉淀时除外
                  </span>
                  {!nativeAvailable && (
                    <span className="inline-flex items-center gap-1 text-xs font-medium text-destructive">
                      <AlertTriangle size={13} /> 网页端采集需在桌面端运行
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-muted-foreground truncate">
                  全源上下文统一入口，Tree 仅从 Seed 增量蒸馏：汇聚第三方网页 AI、本地 CLI 与站内群聊/单聊
                </p>
              </div>

              <div className="flex shrink-0 items-center gap-3 xl:gap-4">
                {/* 统一全源搜索框（融合模糊与具体搜索，回车触发） */}
                <div className="flex items-center gap-2">
                  <div className="relative flex items-center">
                    <Search size={14} className="absolute left-2.5 text-muted-foreground pointer-events-none" />
                    <input
                      type="text"
                      value={query}
                      onCompositionStart={() => {
                        isComposingRef.current = true;
                      }}
                      onCompositionEnd={(e) => {
                        isComposingRef.current = false;
                        const val = e.target.value;
                        setQuery(val);
                        setSubmittedQuery(val.trim());
                      }}
                      onChange={(e) => {
                        const val = e.target.value;
                        setQuery(val);
                        if (!val.trim()) setSubmittedQuery("");
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          if (isComposingRef.current) return;
                          e.preventDefault();
                          setSubmittedQuery(query.trim());
                        } else if (e.key === "Escape") {
                          setQuery("");
                          setSubmittedQuery("");
                        }
                      }}
                      placeholder="搜索全部聊天记录 (输入即搜)..."
                      className="h-8 w-56 lg:w-72 xl:w-80 rounded-md border border-border/60 bg-muted/30 pl-8 pr-16 text-xs text-foreground placeholder:text-muted-foreground focus:border-primary/50 focus:bg-background focus:outline-none focus:ring-1 focus:ring-primary/40 transition-all"
                    />
                    <div className="absolute right-1.5 flex items-center gap-1">
                      {query && (
                        <button
                          type="button"
                          onClick={() => {
                            setQuery("");
                            setSubmittedQuery("");
                          }}
                          className="text-muted-foreground hover:text-foreground p-0.5"
                          aria-label="清空搜索"
                          title="清空"
                        >
                          <X size={12} />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setSubmittedQuery(query.trim())}
                        disabled={!query.trim()}
                        className={`rounded px-1.5 py-0.5 text-[10px] font-medium transition-colors ${
                          query.trim()
                            ? "bg-primary/15 text-primary hover:bg-primary/25 cursor-pointer"
                            : "bg-muted text-muted-foreground/40 cursor-default"
                        }`}
                        title="立即搜索"
                      >
                        搜索
                      </button>
                    </div>
                  </div>
                </div>

                <div className="h-5 w-px bg-border/60" aria-hidden="true" />
                <label className="flex cursor-pointer items-center gap-2.5 text-sm font-medium shrink-0">
                  <span>{enabled ? "网页采集开启" : "网页采集暂停"}</span>
                  <Switch checked={enabled} onCheckedChange={setEnabled} aria-label="对话采集总开关" />
                </label>
              </div>
            </div>

            <MobileSourcePicker
              rows={filteredSourceRows}
              filterTab={filterTab}
              onFilterChange={setFilterTab}
              counts={tabCounts}
              selectedAgentId={selectedRow?.agent.id}
              hidden={detailOpen}
              onSelect={(agentId) => {
                setSelectedAgentId(agentId);
                setSelectedConversationId(null);
                setDetailOpen(false);
                setQuery("");
              }}
            />

            <div className="flex min-h-0 flex-1 flex-col lg:grid lg:grid-cols-[285px_minmax(0,1fr)] xl:grid-cols-[285px_368px_minmax(0,1fr)] 2xl:grid-cols-[300px_400px_minmax(0,1fr)]">
            <aside className="hidden min-w-0 border-border/45 lg:flex lg:min-h-0 lg:flex-col lg:border-r">
              <PanelTitle
                title="AI 来源"
                detail={sourcePanelDetail}
              />

              {/* 来源分类 Tab 过滤 */}
              <div className="flex items-center gap-1 border-b border-border/40 bg-muted/20 px-3 py-1.5 shrink-0 overflow-x-auto [scrollbar-width:none]">
                {[
                  { key: "all", label: "全部", count: tabCounts.all },
                  { key: "web", label: "网页 AI", count: tabCounts.web },
                  { key: "cli", label: "本地 CLI", count: tabCounts.cli },
                  { key: "group", label: "群聊", count: tabCounts.group },
                ].map((tab) => (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => setFilterTab(tab.key)}
                    className={`flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-xs transition-colors ${
                      filterTab === tab.key
                        ? "bg-background text-foreground shadow-xs font-medium"
                        : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
                    }`}
                  >
                    <span>{tab.label}</span>
                    <span className="text-[10px] opacity-70">({tab.count})</span>
                  </button>
                ))}
              </div>

              {filteredSourceRows.length === 0 ? (
                <div className="p-8 text-center text-xs text-muted-foreground">
                  <Search size={18} className="mx-auto mb-2 text-muted-foreground/40" />
                  <div className="font-semibold text-foreground/80">
                    {submittedQuery.trim() ? "未检索到匹配的 AI 来源" : "暂无 AI 来源"}
                  </div>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    {submittedQuery.trim()
                      ? `所有来源中均无包含「${submittedQuery.trim()}」的聊天`
                      : "当前分类下暂无已接入的对话来源"}
                  </p>
                </div>
              ) : (
                <div className="max-h-none py-1 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:scrollbar-thin lg:scrollbar-track-transparent lg:scrollbar-thumb-muted-foreground/20">
                  {filteredSourceRows.map((row) => (
                    <SourceRow
                      key={row.agent.id}
                      row={row}
                      enabled={enabled}
                      selected={row.agent.id === selectedRow?.agent.id}
                      onSelect={() => {
                        setSelectedAgentId(row.agent.id);
                        setSelectedConversationId(null);
                        setDetailOpen(false);
                        setQuery("");
                      }}
                      onAuthorizedChange={(value) => handleSourceAuthorizedChange(row, value)}
                    />
                  ))}
                </div>
              )}
              {!enabled && (filterTab === "all" || filterTab === "web") && webAgents.length > 0 && (
                <div className="m-3 rounded-lg bg-muted/45 px-3 py-2 text-xs leading-5 text-muted-foreground">
                  网页 AI 需打开上方总开关后才能采集。
                </div>
              )}
            </aside>

            <div
              className={`min-w-0 border-border/45 lg:min-h-0 lg:flex-1 lg:flex-col xl:border-r ${detailOpen ? "hidden xl:flex" : "block lg:flex"}`}
            >
              {submittedQuery.trim() ? (
                <>
                  <div className="border-b border-border/40 px-4 py-3 bg-muted/20">
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-semibold text-foreground">全源搜索结果</span>
                          <span className="rounded-full bg-primary/10 px-2 py-0.5 text-xs font-semibold text-primary">
                            {globalSearchResults.length} 条命中
                          </span>
                        </div>
                        <div className="mt-0.5 text-xs text-muted-foreground truncate">
                          在所有聊天记录中检索「<span className="text-foreground font-medium">{submittedQuery.trim()}</span>」
                        </div>
                      </div>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setQuery("");
                          setSubmittedQuery("");
                        }}
                        className="h-7 text-xs text-muted-foreground hover:text-foreground shrink-0"
                      >
                        退出搜索
                      </Button>
                    </div>
                  </div>

                  <div className="lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:scrollbar-thin lg:scrollbar-track-transparent lg:scrollbar-thumb-muted-foreground/20">
                    {globalSearchResults.length === 0 ? (
                      <div className="p-8 text-center text-sm text-muted-foreground">
                        <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-muted text-muted-foreground mb-3">
                          <Search size={18} />
                        </div>
                        <div className="font-semibold text-foreground">未检索到匹配的聊天</div>
                        <p className="mt-1 text-xs text-muted-foreground">
                          在全部 Web AI 与本地 CLI Agent 中均未找到包含「{submittedQuery.trim()}」的聊天记录。
                        </p>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setQuery("");
                            setSubmittedQuery("");
                          }}
                          className="mt-4 text-xs"
                        >
                          清除搜索条件
                        </Button>
                      </div>
                    ) : (
                      <div className="py-1">
                        {globalSearchResults.map((conversation, index) => (
                          <ConversationListItem
                            key={`${conversation.agent?.id}_${conversation.convId || index}`}
                            conversation={conversation}
                            showAgentBadge={true}
                            searchQuery={submittedQuery.trim()}
                            active={conversation.convId === selectedConversation?.convId}
                            onClick={() => {
                              setSelectedAgentId(conversation.agent.id);
                              setSelectedConversationId(conversation.convId);
                              setDetailOpen(true);
                            }}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                </>
              ) : selectedRow ? (
                <>
                  <div className="hidden border-b border-border/40 px-4 py-3 lg:block">
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <AgentAvatar agent={selectedRow.agent} />
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-sm font-medium">{selectedRow.agent.name}</span>
                            <span
                              className={`rounded px-1.5 py-0.2 text-[10px] font-medium ${
                                selectedRow.isWeb
                                  ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                                  : selectedRow.isGroup
                                    ? "bg-violet-500/10 text-violet-600 dark:text-violet-400"
                                    : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                              }`}
                            >
                              {selectedRow.isWeb ? "网页 AI" : selectedRow.isGroup ? "群聊" : "本地 CLI"}
                            </span>
                          </div>
                          <div className="mt-0.5 text-xs text-muted-foreground">
                            <span className="lg:hidden">{selectedRow.count} 条对话</span>
                            <span className="hidden lg:inline">
                              {selectedRow.isWeb
                                ? selectedRow.authorized ? "采集已授权" : "采集未授权"
                                : selectedRow.authorized ? "已纳入 Seed" : "未纳入 Seed"} · {selectedRow.count} 条对话
                            </span>
                          </div>
                        </div>
                      </div>
                      <div className="hidden shrink-0 items-center gap-2 lg:flex">
                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => clearRecords(selectedRow.agent)}
                          disabled={selectedRow.count === 0}
                          className="h-8 w-8 rounded-lg text-muted-foreground hover:text-destructive"
                          title="清空该来源"
                          aria-label="清空该来源"
                        >
                          <Trash2 size={14} />
                        </Button>
                      </div>
                    </div>
                  </div>

                  <div className="lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:scrollbar-thin lg:scrollbar-track-transparent lg:scrollbar-thumb-muted-foreground/20">
                    {selectedConversations.length === 0 ? (
                      <EmptyConversations agent={selectedRow.agent} authorized={selectedRow.authorized} />
                    ) : (
                      <div className="py-1">
                        {selectedConversations.map((conversation, index) => (
                          <ConversationListItem
                            key={conversation.convId || index}
                            conversation={conversation}
                            seedRecord={seedRecordFor(selectedRow.agent, conversation)}
                            searchQuery={submittedQuery.trim()}
                            active={conversation.convId === selectedConversation?.convId}
                            onClick={() => {
                              setSelectedConversationId(conversation.convId);
                              setDetailOpen(true);
                            }}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                </>
              ) : (
                <div className="min-h-[320px] flex items-center justify-center p-6 text-center text-sm text-muted-foreground">
                  选择一个 AI 来源后，就能查看它采集到的对话。
                </div>
              )}
            </div>

            <div
              className={`min-w-0 lg:min-h-0 lg:flex-1 ${detailOpen ? "block" : "hidden xl:block"}`}
            >
              <ConversationDetailPanel
                agent={activeAgent}
                conversation={activeConversationWithDetails}
                seedRecord={seedRecordFor(activeAgent, selectedConversation)}
                seedResetting={seedResetting}
                onResetSeed={resetSeedCursor}
                total={submittedQuery.trim() ? globalSearchResults.length : selectedConversations.length}
                onBack={() => setDetailOpen(false)}
              />
            </div>
            </div>
          </section>
        </main>
      </div>

      <CaptureSettingsDialog
        open={captureSettingsOpen}
        onOpenChange={setCaptureSettingsOpen}
        enabled={enabled}
        onEnabledChange={setEnabled}
        row={selectedRow}
        onAuthorizedChange={(value) => selectedRow && handleSourceAuthorizedChange(selectedRow, value)}
        onClear={() => selectedRow && clearRecords(selectedRow.agent)}
        nativeAvailable={nativeAvailable}
      />
    </div>
  );
}

function SummaryItem({ label, value, className = "" }) {
  return (
    <div className={`flex items-baseline gap-1.5 whitespace-nowrap ${className}`}>
      <span className="text-sm font-medium text-foreground">{value}</span>
      <span className="text-xs text-muted-foreground">{label}</span>
    </div>
  );
}

function CaptureSettingsDialog({
  open,
  onOpenChange,
  enabled,
  onEnabledChange,
  row,
  onAuthorizedChange,
  onClear,
  nativeAvailable,
}) {
  const agentName = row?.agent?.name || "当前来源";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="bottom-0 left-0 top-auto max-h-[78vh] max-w-none gap-0 rounded-t-xl border-x-0 border-b-0 p-0 [--dialog-content-transform:none] sm:bottom-auto sm:left-1/2 sm:top-1/2 sm:max-w-md sm:rounded-lg sm:border sm:[--dialog-content-transform:translate(-50%,-50%)]"
      >
        <DialogHeader className="px-5 pb-3 pt-4 pr-12 text-left">
          <DialogTitle className="text-base">采集设置</DialogTitle>
          <DialogDescription className="text-xs">
            采集内容保存在当前设备。开启 Tree 沉淀后，被沉淀的内容会发送给你配置的模型服务。
          </DialogDescription>
        </DialogHeader>

        <div className="mx-5 rounded-md bg-muted/35 px-3">
          <SettingRow
            title="对话采集"
            detail={
              enabled
                ? "新对话会按来源授权自动保存，并按 Tree 的沉淀开关送入提炼"
                : "所有来源已暂停采集，也不再送入提炼"
            }
          >
            <Switch checked={enabled} onCheckedChange={onEnabledChange} aria-label="对话采集总开关" />
          </SettingRow>

          {row ? (
            <SettingRow
              title={agentName}
              detail={row.authorized ? `已授权 · ${row.count} 条对话` : "未授权采集"}
              avatar={<AgentAvatar agent={row.agent} />}
            >
              <Switch
                checked={row.authorized}
                disabled={!enabled}
                onCheckedChange={onAuthorizedChange}
                aria-label={`${row.authorized ? "关闭" : "开启"} ${agentName} 采集授权`}
              />
            </SettingRow>
          ) : null}
        </div>

        {!nativeAvailable ? (
          <div className="mx-5 mb-3 rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
            请在桌面端使用对话采集。
          </div>
        ) : null}

        <div className="px-5 py-3 pb-[calc(12px+env(safe-area-inset-bottom))]">
          <Button
            variant="ghost"
            onClick={onClear}
            disabled={!row || row.count === 0}
            className="h-10 w-full justify-start gap-2 rounded-lg px-0 text-destructive hover:bg-transparent hover:text-destructive"
          >
            <Trash2 size={16} />
            清空 {agentName} 的对话
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SettingRow({ title, detail, avatar, children }) {
  return (
    <div className="flex min-h-[68px] items-center gap-3 py-3">
      {avatar}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold">{title}</div>
        <div className="mt-0.5 truncate text-xs text-muted-foreground">{detail}</div>
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function MobileSourcePicker({ rows, selectedAgentId, hidden, onSelect, filterTab, onFilterChange, counts }) {
  if (rows.length === 0) {
    return (
      <div className={`${hidden ? "hidden" : "block"} border-b border-border/45 px-4 py-3 text-xs text-muted-foreground lg:hidden`}>
        {counts && (
          <div className="flex items-center gap-1.5 mb-2">
            {[
              { key: "all", label: "全部", count: counts.all },
              { key: "web", label: "网页 AI", count: counts.web },
              { key: "cli", label: "本地 CLI", count: counts.cli },
              { key: "group", label: "群聊", count: counts.group },
            ].map((t) => (
              <button
                key={t.key}
                type="button"
                onClick={() => onFilterChange?.(t.key)}
                className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                  filterTab === t.key ? "bg-primary/15 text-primary font-semibold" : "text-muted-foreground"
                }`}
              >
                {t.label} ({t.count})
              </button>
            ))}
          </div>
        )}
        暂无可用的 AI 来源
      </div>
    );
  }

  return (
    <div className={`${hidden ? "hidden" : "block"} border-b border-border/45 lg:hidden`}>
      {counts && (
        <div className="flex items-center gap-1.5 px-3 pt-2 pb-1">
          {[
            { key: "all", label: "全部", count: counts.all },
            { key: "web", label: "网页 AI", count: counts.web },
            { key: "cli", label: "本地 CLI", count: counts.cli },
          ].map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => onFilterChange?.(t.key)}
              className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                filterTab === t.key ? "bg-primary/15 text-primary font-semibold" : "text-muted-foreground"
              }`}
            >
              {t.label} ({t.count})
            </button>
          ))}
        </div>
      )}
      <div className="flex snap-x snap-mandatory gap-0.5 overflow-x-auto px-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {rows.map((row) => {
          const selected = row.agent.id === selectedAgentId;
          return (
            <button
              key={row.agent.id}
              type="button"
              onClick={() => onSelect(row.agent.id)}
              className={`relative flex w-[66px] shrink-0 snap-start flex-col items-center gap-1.5 px-1 pb-2.5 pt-2.5 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring ${
                selected ? "text-foreground" : "text-muted-foreground"
              }`}
              aria-current={selected ? "true" : undefined}
            >
              <span className="relative">
                <AgentAvatar agent={row.agent} />
                {row.authorized ? (
                  <span
                    className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-card ${
                      row.isWeb ? "bg-sky-500" : "bg-emerald-500"
                    }`}
                    title={row.isWeb ? "采集已授权" : "已纳入 Seed"}
                  />
                ) : null}
              </span>
              <span className="w-full truncate text-xs font-medium">{row.agent.name}</span>
              {selected ? <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-t bg-primary" /> : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function PanelTitle({ title, detail }) {
  return (
    <div className="flex h-[61px] items-center justify-between gap-3 border-b border-border/45 px-4">
      <div className="min-w-0">
        <div className="truncate text-sm font-medium">{title}</div>
        <div className="mt-0.5 truncate text-xs text-muted-foreground">{detail}</div>
      </div>
    </div>
  );
}

function SourceRow({ row, enabled, selected, onSelect, onAuthorizedChange }) {
  const { agent, authorized, count, updatedAt, isWeb, isGroup, matchCount } = row;
  const isSearchActive = matchCount !== null;
  return (
    <div className={`mx-1 grid min-h-[60px] grid-cols-[minmax(0,1fr)_40px] items-center gap-2 rounded-md px-2.5 py-2 transition-colors ${
      selected ? "bg-primary/[0.06]" : isSearchActive && matchCount > 0 ? "bg-primary/[0.03] hover:bg-muted/50" : "hover:bg-muted/40"
    }`}>
      <button
        type="button"
        onClick={onSelect}
        className="min-w-0 flex-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 rounded-lg"
      >
        <div className="flex items-center gap-2.5">
          <AgentAvatar agent={agent} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <span className="truncate text-sm font-medium">{agent.name}</span>
              <span
                className={`rounded px-1 py-0.2 text-[9px] font-medium leading-none ${
                  isWeb
                    ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                    : isGroup
                      ? "bg-violet-500/10 text-violet-600 dark:text-violet-400"
                      : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                }`}
              >
                {isWeb ? "Web" : isGroup ? "群聊" : "CLI"}
              </span>
            </div>
            <div className="mt-1 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
              {isSearchActive ? (
                <span className={`shrink-0 font-medium ${matchCount > 0 ? "text-primary font-semibold" : "opacity-45"}`}>
                  {matchCount > 0 ? `匹配 ${matchCount} 条` : "无匹配"}
                </span>
              ) : (
                <span className="shrink-0">{count} 条对话</span>
              )}
              {updatedAt ? <><span className="shrink-0" aria-hidden="true">·</span><span className="truncate">{formatRelativeTime(updatedAt)}</span></> : null}
            </div>
          </div>
        </div>
      </button>
      <Switch
        checked={authorized}
        disabled={isWeb && !enabled}
        onCheckedChange={onAuthorizedChange}
        className="origin-right scale-[0.82] justify-self-end"
        aria-label={`${authorized ? "关闭" : "开启"} ${agent.name} ${isWeb ? "采集授权" : "Seed 索引"}`}
        title={isWeb ? "网页端采集授权" : "纳入 Seed 索引"}
      />
    </div>
  );
}

/**
 * 一场对话的沉淀进度。返回 null 表示无从谈起——本地会话不经过 Seed，
 * 网页采集在推送落地前也还没有后端记录。
 */
function seedProgress(seedRecord) {
  if (!seedRecord) return null;
  const pending = seedRecord.pendingCount || 0;
  const distilled = (seedRecord.lastDistilledSeq || 0) > 0;
  if (!distilled) {
    return { tone: "todo", short: `${pending} 条待沉淀`, long: "尚未沉淀到 Tree" };
  }
  if (pending > 0) {
    return {
      tone: "partial",
      short: `${pending} 条新内容`,
      long: `已沉淀过，之后又有 ${pending} 条新内容`,
    };
  }
  return { tone: "done", short: "已沉淀", long: "已全部沉淀到 Tree" };
}

const SEED_TONE_CLASS = {
  todo: "bg-muted text-muted-foreground",
  partial: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  done: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
};

function SeedProgressBadge({ seedRecord }) {
  const progress = seedProgress(seedRecord);
  if (!progress) return null;
  return (
    <span
      className={`shrink-0 rounded px-1.5 py-0.2 text-[10px] font-medium ${SEED_TONE_CLASS[progress.tone]}`}
    >
      {progress.short}
    </span>
  );
}

function escapeRegExp(string) {
  return string.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function HighlightText({ text, highlight }) {
  if (!highlight || !text) return <>{text || ""}</>;
  const trimmed = highlight.trim();
  if (!trimmed) return <>{text || ""}</>;
  const escaped = escapeRegExp(trimmed);
  const regex = new RegExp(`(${escaped})`, "gi");
  const parts = String(text).split(regex);
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === trimmed.toLowerCase() ? (
          <mark key={i} className="bg-primary/20 text-primary font-semibold rounded px-0.5 not-italic">
            {part}
          </mark>
        ) : (
          part
        )
      )}
    </>
  );
}

function getMatchedSnippet(conversation, query) {
  if (!query) return null;
  const qLower = query.toLowerCase().trim();
  if (!qLower) return null;
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  for (const m of messages) {
    const c = String(m?.content || "");
    const idx = c.toLowerCase().indexOf(qLower);
    if (idx !== -1) {
      const start = Math.max(0, idx - 25);
      const end = Math.min(c.length, idx + qLower.length + 45);
      const prefix = start > 0 ? "..." : "";
      const suffix = end < c.length ? "..." : "";
      const rolePrefix = isUserRole(m.role) ? "你: " : "AI: ";
      return rolePrefix + prefix + c.slice(start, end).replace(/\s+/g, " ") + suffix;
    }
  }
  return null;
}

function ConversationListItem({ conversation, active, onClick, seedRecord = null, showAgentBadge = false, searchQuery = "" }) {
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const title = getConversationTitle(conversation);
  const matchedSnippet = searchQuery ? getMatchedSnippet(conversation, searchQuery) : null;
  const preview = matchedSnippet || getConversationPreview(conversation);
  const userCount = messages.filter((m) => isUserRole(m.role)).length;
  const aiCount = messages.filter((m) => !isUserRole(m.role)).length;

  return (
    <button
      type="button"
      onClick={onClick}
      className={`group mx-1.5 w-[calc(100%-0.75rem)] rounded-md px-3 py-2.5 text-left transition-colors focus-visible:relative focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring lg:px-3 lg:py-3 ${
        active
          ? "bg-primary/[0.06]"
          : "hover:bg-muted/40"
      }`}
    >
      <div className="flex items-start gap-2.5">
        {showAgentBadge && conversation.agent ? (
          <AgentAvatar agent={conversation.agent} />
        ) : (
          <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-muted/70 ${active ? "text-primary" : "text-muted-foreground"}`}>
            <MessageSquareText size={15} />
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-sm font-semibold">
              <HighlightText text={title} highlight={searchQuery} />
            </span>
            {showAgentBadge && conversation.agent && (
              <span
                className={`rounded px-1.5 py-0.2 text-[10px] font-medium shrink-0 ${
                  conversation.isWeb
                    ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                    : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                }`}
              >
                {conversation.agent.name}
              </span>
            )}
            <SeedProgressBadge seedRecord={seedRecord} />
          </div>
        </div>
        <ChevronRight size={14} className="mt-1 shrink-0 text-muted-foreground/40 transition-transform group-hover:translate-x-0.5" />
      </div>
      <div className="mt-1.5 line-clamp-1 break-words text-xs leading-5 text-muted-foreground lg:mt-2 lg:line-clamp-2">
        <HighlightText text={preview} highlight={searchQuery} />
      </div>
      <div className="mt-1 flex items-center gap-1 text-xs text-muted-foreground lg:mt-2 lg:text-[11px]">
        <Clock3 size={12} />
        <span>{formatDateTime(conversation?.updatedAt)}</span>
        <span className="ml-1 hidden lg:inline" aria-hidden="true">·</span>
        <span className="hidden lg:inline">你 {userCount}</span>
        <span className="hidden lg:inline" aria-hidden="true">·</span>
        <span className="hidden lg:inline">AI {aiCount}</span>
        <span className="hidden lg:inline" aria-hidden="true">·</span>
        <span className="hidden lg:inline">共 {messages.length} 条</span>
      </div>
    </button>
  );
}

function EmptyConversations({ agent, authorized }) {
  const isWeb = isWebAgent(agent);
  return (
    <div className="p-6 min-h-[220px] flex flex-col items-center justify-center text-center">
      <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted text-muted-foreground">
        <Eye size={18} />
      </div>
      <div className="mt-3 text-sm font-semibold">
        {isWeb ? "还没有采集到对话" : "还没有本地历史对话"}
      </div>
      <p className="mt-1.5 max-w-xs text-xs leading-5 text-muted-foreground">
        {isWeb
          ? authorized
            ? `去和 ${agent.name} 对话后，新的网页内容会自动采集到这里。`
            : `打开 ${agent.name} 的授权后，再去对话即可开始采集。`
          : `在聊天室中与 ${agent.name} 对话，产生的工程与代码上下文将自动归档至此。`}
      </p>
    </div>
  );
}

function ConversationDetailPanel({
  agent,
  conversation,
  seedRecord = null,
  seedResetting = false,
  onResetSeed,
  total,
  onBack,
}) {
  if (!conversation) {
    return (
      <div className="min-h-[320px] flex items-center justify-center p-6 text-center text-sm text-muted-foreground">
        {total > 0 ? "选择左侧任意对话查看内容。" : "这里会展示选中对话的完整上下文内容。"}
      </div>
    );
  }

  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const title = getConversationTitle(conversation);
  const agentName = agent?.name || "AI";

  return (
    <div className="min-w-0 lg:flex lg:h-full lg:min-h-0 lg:flex-col">
      <div className="hidden border-b border-border/40 bg-card p-3 lg:block lg:shrink-0">
        <div className="flex items-start gap-2.5">
          <MobileBackButton
            onClick={onBack}
            className="h-8 w-8 xl:hidden"
            iconClassName="h-4 w-4"
            label="返回对话列表"
          />
          <AgentAvatar agent={agent || { name: agentName }} />
          <div className="min-w-0 flex-1">
            <div className="line-clamp-2 text-sm font-medium">{title}</div>
            <div className="mt-1 text-[11px] text-muted-foreground">
              {agentName} · {messages.length} 条消息 · {formatDateTime(conversation?.updatedAt)}
            </div>
          </div>
        </div>
      </div>

      {seedRecord ? (
        <div className="flex items-center gap-2 border-b border-border/40 bg-muted/20 px-3 py-2">
          <Sparkles size={13} className="shrink-0 text-muted-foreground" />
          <div className="min-w-0 flex-1 text-[11px] leading-4 text-muted-foreground">
            {seedProgress(seedRecord)?.long}
            {seedRecord.lastDistilledAt
              ? ` · 最近一次 ${formatDateTime(seedRecord.lastDistilledAt)}`
              : ""}
          </div>
          <SeedProgressBadge seedRecord={seedRecord} />
          <button
            type="button"
            disabled={seedResetting || !seedRecord.lastDistilledSeq}
            onClick={() => onResetSeed?.(seedRecord.id)}
            title="清掉这场对话的沉淀水位线，允许重新蒸馏"
            className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
          >
            重置
          </button>
        </div>
      ) : null}

      <div className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:scrollbar-thin lg:scrollbar-track-transparent lg:scrollbar-thumb-muted-foreground/20">
        {messages.length === 0 ? (
          <div className="rounded-lg bg-muted/30 p-6 text-center text-sm text-muted-foreground">
            这个会话暂时没有可展示的消息。
          </div>
        ) : (
          <div className="space-y-3">
            {messages.map((message, index) => (
              <ConversationMessage key={message.id || index} message={message} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function ConversationMessage({ message }) {
  const isUser = isUserRole(message?.role);
  const content = String(message?.content || "").trim();
  const reasoning = String(message?.reasoning || "").trim();
  const toolCalls = Array.isArray(message?.toolCalls) ? message.toolCalls : [];
  const [reasoningExpanded, setReasoningExpanded] = React.useState(false);
  const [toolsExpanded, setToolsExpanded] = React.useState(false);

  if (!content && !reasoning && toolCalls.length === 0) return null;

  return (
    <div className={`flex w-full ${isUser ? "justify-end" : "justify-start"}`}>
      <div className={`flex max-w-[94%] md:max-w-[85%] gap-2 ${isUser ? "flex-row-reverse" : "flex-row"}`}>
        <div
          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[10px] font-medium ${
            isUser ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"
          }`}
        >
          {isUser ? "你" : "AI"}
        </div>
        <div className="min-w-0 flex-1 space-y-1.5">
          {!isUser && message?.senderName ? (
            <div className="px-0.5 text-[11px] font-medium text-muted-foreground">
              {message.senderName}
            </div>
          ) : null}
          {/* 思考过程 Reasoning */}
          {reasoning && !isUser && (
            <div className="rounded-lg border border-border/40 bg-muted/20 text-xs overflow-hidden">
              <button
                type="button"
                onClick={() => setReasoningExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-1.5 text-muted-foreground hover:text-foreground text-left"
              >
                <span className="flex items-center gap-1.5 font-mono text-[11px]">
                  <Sparkles size={12} className="text-amber-500" />
                  思考过程
                </span>
                <ChevronRight
                  size={12}
                  className={`transition-transform duration-200 ${reasoningExpanded ? "rotate-90" : ""}`}
                />
              </button>
              {reasoningExpanded && (
                <div className="px-3 pb-2.5 pt-1 text-muted-foreground/90 leading-relaxed border-t border-border/20 text-[11px]">
                  <MarkdownView content={reasoning} variant="agent" />
                </div>
              )}
            </div>
          )}

          {/* 工具调用 Tool Calls */}
          {toolCalls.length > 0 && !isUser && (
            <div className="rounded-lg border border-border/40 bg-muted/20 text-xs overflow-hidden">
              <button
                type="button"
                onClick={() => setToolsExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-1.5 text-muted-foreground hover:text-foreground text-left"
              >
                <span className="flex items-center gap-1.5 font-mono text-[11px]">
                  <Code2 size={12} className="text-primary" />
                  工具调用 ({toolCalls.length})
                </span>
                <ChevronRight
                  size={12}
                  className={`transition-transform duration-200 ${toolsExpanded ? "rotate-90" : ""}`}
                />
              </button>
              {toolsExpanded && (
                <div className="space-y-1.5 px-2.5 pb-2 pt-1 border-t border-border/20">
                  {toolCalls.map((tc, idx) => (
                    <div key={tc.id || idx} className="rounded bg-background/80 p-2 font-mono text-[11px] border border-border/30">
                      <div className="font-semibold text-primary">{tc.name || "Tool"}</div>
                      {tc.arguments && (
                        <pre className="mt-1 max-h-36 overflow-auto text-[10px] text-muted-foreground whitespace-pre-wrap break-all">
                          {typeof tc.arguments === "string" ? tc.arguments : JSON.stringify(tc.arguments, null, 2)}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* 消息正文 */}
          {content && (
            <div
              className={`min-w-0 overflow-hidden rounded-lg px-3 py-2 ${
                isUser
                  ? "rounded-tr-sm bg-primary text-primary-foreground"
                  : "ai-msg-bubble rounded-tl-sm text-foreground"
              }`}
            >
              <MarkdownView content={content} variant={isUser ? "user" : "agent"} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function matchConversation(conversation, query) {
  const normalized = String(query || "").trim();
  if (!normalized) return true;

  const title = getConversationTitle(conversation);
  const preview = getConversationPreview(conversation);
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];

  const qLower = normalized.toLowerCase();

  // 具体搜索：纯正的子串包含匹配（支持中文词句、代码片段、标点符号、日志文本等精确命中）
  if (title.toLowerCase().includes(qLower)) return true;
  if (preview.toLowerCase().includes(qLower)) return true;
  for (const m of messages) {
    const c = String(m?.content || "").toLowerCase();
    const r = String(m?.reasoning || "").toLowerCase();
    if (c.includes(qLower) || r.includes(qLower)) return true;
  }

  return false;
}

function filterConversations(conversations, query) {
  const normalized = String(query || "").trim();
  if (!normalized) return conversations;
  return conversations.filter((conversation) => matchConversation(conversation, normalized));
}

function latestConversationTime(conversations) {
  const times = conversations
    .map((conversation) => new Date(conversation?.updatedAt).getTime())
    .filter((time) => Number.isFinite(time));
  if (times.length === 0) return null;
  return new Date(Math.max(...times)).toISOString();
}

function getConversationPreview(conversation) {
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const previewMessage = [...messages].reverse().find((m) => String(m?.content || "").trim());
  return String(previewMessage?.content || "暂无消息内容").replace(/\s+/g, " ").trim();
}

function isUserRole(role) {
  return role === "user" || role === "human";
}

function getConversationTitle(conversation, fallback = "会话详情") {
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const firstUserMessage = messages.find((m) => isUserRole(m?.role) && String(m?.content || "").trim());
  const userTitle = normalizeTitleText(firstUserMessage?.content);
  if (userTitle) return userTitle;
  return normalizeTitleText(conversation?.title) || fallback;
}

function normalizeTitleText(text) {
  return String(text || "")
    .replace(/\s+/g, " ")
    .trim();
}

function formatDateTime(ts) {
  if (!ts) return "未知时间";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "未知时间" : d.toLocaleString();
}

function formatRelativeTime(ts) {
  if (!ts) return "暂无";
  const time = new Date(ts).getTime();
  if (!Number.isFinite(time)) return "暂无";
  const diff = Date.now() - time;
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diff < minute) return "刚刚";
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`;
  if (diff < 7 * day) return `${Math.floor(diff / day)} 天前`;
  return new Date(ts).toLocaleDateString();
}

function AgentAvatar({ agent, size = "md" }) {
  const sizeClass = size === "lg" ? "w-10 h-10 rounded-xl" : "w-8 h-8 rounded-lg";
  if (agent?.id === GROUP_SOURCE_ID) {
    return (
      <div className={`${sizeClass} bg-violet-500/10 text-violet-600 dark:text-violet-400 flex items-center justify-center shrink-0`}>
        <MessageSquareText size={size === "lg" ? 20 : 16} />
      </div>
    );
  }
  return (
    <div className={`${sizeClass} overflow-hidden bg-muted flex items-center justify-center shrink-0`}>
      <StandardAgentAvatar
        agentId={agent?.id}
        agentType={agent?.type}
        avatar={agent?.avatar}
        name={agent?.name}
        url={agent?.metadata?.url}
        size={size === "lg" ? 40 : 32}
        imageClassName="w-full h-full object-cover"
        brandClassName={size === "lg" ? "p-1.5" : "p-1"}
        textClassName={size === "lg" ? "text-lg" : "text-sm"}
      />
    </div>
  );
}
