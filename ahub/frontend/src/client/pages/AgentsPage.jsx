/**
 * [INPUT]: 依赖 @/components/ui (card, button, input, dialog, badge, label)，framer-motion、@/lib/motion、lucide-react
 * [OUTPUT]: 对外提供 AgentsPage 页面组件
 * [POS]: pages/ 的 AI 列表页，角色列表；首屏 syncBuiltins 自动把本地检测到、
 *         用户还没有的 Eden 内置 agent 入驻进既有网格（无独立 UI；目录见
 *         ahub/builtin_agents.py，去重按 name）。本地未安装的内置 agent
 *         (后端 installed===false) 不进网格，只在「连接 AI」目录里给安装入口；
 *         运行状态仅展示，不提供用户手动启停。
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { useState, useEffect, useMemo, useCallback, useRef, memo } from "react";
import { motion } from "framer-motion";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { SearchField } from "@/components/common/SearchField";
import {
  Settings,
  Plus,
  Sparkles,
  Trash2,
  ChevronRight,
  Bot,
  Server,
  Search,
  ChevronDown,
  AlertCircle,
  CheckCircle2,
  Loader2,
  Globe,
  X,
  Check,
  RefreshCw,
  Terminal,
  Boxes,
  Wrench,
  Shield,
  MessageSquare,
  Users,
  UserPlus,
  Star,
  Pencil,
  Aperture,
  ThumbsUp,
  MessageCircle,
  Camera,
  Upload,
  Link as LinkIcon,
  Brain,
  Wallet,
  ChevronLeft,
  Zap,
  SlidersHorizontal,
  UserCheck,
} from "lucide-react";
import { SkillDetailModal } from "./SkillsConfigPage";
import { AddFriendModal } from "@/components/modals/AddFriendModal";
import { FriendRequestsModal } from "@/components/modals/FriendRequestsModal";
import { FriendDetailCard } from "@/components/modals/FriendDetailCard";
import { AgentSwitchModelDialog, resolveAgentDisplayModel } from "@/components/modals/AgentSwitchModelDialog";
import { modelsAPI } from "../services/api/models";
import { MODEL_PROVIDERS } from "../constants/models";
import {
  isLiveEntry,
  liveModelKey,
  loadSavedCatalogs,
  saveCatalogs,
  versionsFrom,
} from "../lib/modelCatalog";
import { Switch } from "@/components/ui/switch";
import { useThemeStore } from "@/store/themeStore";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { agentsAPI, walletAPI } from "@/services/api";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { isVisibleAgent } from "~/utils/agentRoster";
import { cn } from "@/lib/utils";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { UserAvatar } from "@/components/common/UserAvatar";
import { MarkdownView } from "@/components/common/MarkdownView";
import { DEFAULT_USER_AVATARS, getDefaultUserAvatar, resolveUserAvatarUrl } from "@/constants/userAvatar";

import {
  formatTokenAmount,
  formatWalletTime,
  debugLog,
  MAX_AGENTS,
  ALPHABET,
  useMediaQuery,
  ZH_PINYIN_BOUNDARIES,
  getFirstLetter,
  normalizeSkillCatalog,
  SkillSelector,
  FormSection,
  normalizeWebAgentForDisplay,
  agentModelLabel,
  BuiltinAvatar,
  DEFAULT_CHATBOTS,
  BuiltinCatalog,
  WebChatbotsCatalog,
  CreateAgentForm,
  BUILTIN_MCP_PRESETS,
  PRESET_AVATARS,
  AgentPreviewCard,
} from "./agents/AgentsPageCatalog";
export { MAX_AGENTS };

import {
  ConnectPiAgentDialog,
  ConnectPiCodingAgentDialog,
  parseKeyValueLines,
  ConnectMcpServerDialog,
  ConnectChatbotDialog,
} from "./agents/ConnectAgentDialogs";
import {
  getWeChatColors,
  FriendsPlaceholderView,
  AgentMomentsDialog,
  hostOf,
  ProviderIcon,
  AgentAvatarDialog,
  AgentSkillsSubView,
  AgentWalletSubView,
  AgentMcpSubView,
} from "./agents/AgentDetailSubViews";
import {
  MobileRoleRow,
  AGENT_KIND_MAP,
  getAgentKind,
  RoleCard,
  StatItem,
} from "./agents/AgentRoleCards";

import {
  AgentDesktopDetailPanel,
  AgentMobileRosterView,
  AgentPageModalsAndMenus,
} from "./agents/AgentsPageSections";

export function AgentsPage() {
  const agentsFromStore = useEdenStore((state) => state.agents);
  const removeAgent = useEdenStore((state) => state.removeAgent);
  const sessions = useEdenStore((state) => state.sessions);
  const moments = useEdenStore((state) => state.moments) || [];
  const [rosterTab, setRosterTab] = useState("agents"); // "agents" | "friends"
  const friends = useEdenStore((state) => state.friends) || [];
  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const fetchFriendRequests = useEdenStore((state) => state.fetchFriendRequests);
  const pendingFriendRequestsCount = useEdenStore((state) => state.pendingFriendRequestsCount);
  const fetchPendingFriendRequestsCount = useEdenStore((state) => state.fetchPendingFriendRequestsCount);
  const [isAddFriendModalOpen, setIsAddFriendModalOpen] = useState(false);
  const [isFriendRequestsModalOpen, setIsFriendRequestsModalOpen] = useState(false);
  const [selectedFriendId, setSelectedFriendId] = useState(null);
  const [mobileFriendModalOpen, setMobileFriendModalOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    fetchFriends();
    fetchPendingFriendRequestsCount();
  }, [fetchFriends, fetchPendingFriendRequestsCount]);

  const filteredFriends = useMemo(() => {
    if (!searchQuery || !searchQuery.trim()) return friends;
    const q = searchQuery.trim().toLowerCase();
    return friends.filter((f) => {
      const name = (f.displayName || "").toLowerCase();
      const raw = (f.rawDisplayName || "").toLowerCase();
      const email = (f.email || "").toLowerCase();
      return name.includes(q) || raw.includes(q) || email.includes(q);
    });
  }, [friends, searchQuery]);

  const groupedFriends = useMemo(() => {
    const map = {};
    for (const f of filteredFriends) {
      const letter = getFirstLetter(f.displayName || f.rawDisplayName || f.email);
      if (!map[letter]) map[letter] = [];
      map[letter].push(f);
    }
    return map;
  }, [filteredFriends]);

  const sortedFriendLetters = useMemo(() => {
    return Object.keys(groupedFriends).sort((a, b) => {
      if (a === "#") return 1;
      if (b === "#") return -1;
      return a.localeCompare(b);
    });
  }, [groupedFriends]);

  const selectedFriend = useMemo(() => {
    if (selectedFriendId) {
      return friends.find((f) => f.id === selectedFriendId) || null;
    }
    return null;
  }, [friends, selectedFriendId]);

  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [connectChatbotDialogOpen, setConnectChatbotDialogOpen] = useState(false);
  const [connectMcpDialogOpen, setConnectMcpDialogOpen] = useState(false);
  const [connectPiDialogOpen, setConnectPiDialogOpen] = useState(false);
  const [connectPiCodingDialogOpen, setConnectPiCodingDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [agentToDelete, setAgentToDelete] = useState(null);
  const [isDeletingAgent, setIsDeletingAgent] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [deleteToast, setDeleteToast] = useState(null);
  const [momentsDialogOpen, setMomentsDialogOpen] = useState(false);
  const navigate = useNavigate();

  const [avatarDialogOpen, setAvatarDialogOpen] = useState(false);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [editingField, setEditingField] = useState(null); // "name" | "header-name" | "description" | null
  const [tempFieldValue, setTempFieldValue] = useState("");
  const [agentContextMenu, setAgentContextMenu] = useState(null); // { agent, x, y } | null
  const agentContextMenuRef = useRef(null);

  useEffect(() => {
    if (!agentContextMenu) return;
    const handleClickOutside = (e) => {
      if (agentContextMenuRef.current && !agentContextMenuRef.current.contains(e.target)) {
        setAgentContextMenu(null);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === "Escape") setAgentContextMenu(null);
    };
    const handleScroll = () => setAgentContextMenu(null);

    window.addEventListener("mousedown", handleClickOutside);
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("scroll", handleScroll, true);
    return () => {
      window.removeEventListener("mousedown", handleClickOutside);
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, [agentContextMenu]);

  const handleSaveInlineField = async (field, value) => {
    if (!selectedAgent) return;
    setEditingField(null);
    const trimmed = (value || "").trim();
    if (field === "name" && !trimmed) return;
    if (field === "name" && trimmed === selectedAgent.name) return;
    if (field === "description" && trimmed === (selectedAgent.description || selectedAgent.specialty || "")) return;

    const updates = field === "name" ? { name: trimmed } : { description: trimmed };

    // 1. Optimistic update in agents store
    useEdenStore.getState().updateAgent?.(selectedAgent.id, updates);

    // 2. Real-time update via WebSocket
    try {
      wsClient.send({
        type: "update_agent_config",
        data: {
          agentId: selectedAgent.id,
          updates,
        },
      });
    } catch (_) { }

    // 3. HTTP API persistence
    try {
      if (field === "name") {
        await agentsAPI.updateProfile(selectedAgent.id, { name: trimmed });
      } else if (field === "description") {
        await agentsAPI.updateProfile(selectedAgent.id, { description: trimmed });
      }
    } catch (err) {
      console.warn("HTTP updateProfile fallback:", err);
    }

    try {
      wsClient.send({ type: "get_agents", data: {} });
    } catch (_) { }
    handleRefreshAgents();
    window.dispatchEvent(new CustomEvent('refresh-agents-list'));
  };

  const isDesktop = useMediaQuery("(min-width: 768px)");
  const { theme } = useThemeStore();
  const colors = useMemo(() => getWeChatColors(theme), [theme]);
  const [activeRowId, setActiveRowId] = useState(null);
  const [showLetterOverlay, setShowLetterOverlay] = useState(null);

  // Auto-dismiss letter toast overlay
  useEffect(() => {
    if (showLetterOverlay) {
      const timer = setTimeout(() => setShowLetterOverlay(null), 800);
      return () => clearTimeout(timer);
    }
  }, [showLetterOverlay]);

  useEffect(() => {
    if (!deleteToast) return undefined;
    const timer = setTimeout(() => setDeleteToast(null), 2800);
    return () => clearTimeout(timer);
  }, [deleteToast]);

  // Listen for custom event to refresh agents after create/connect flows.
  useEffect(() => {
    const handleRefresh = () => handleRefreshAgents();
    window.addEventListener('refresh-agents-list', handleRefresh);
    // Initial fetch on mount
    handleRefreshAgents();
    return () => {
      window.removeEventListener('refresh-agents-list', handleRefresh);
    };
  }, []);

  // On first visit, auto-onboard any locally-detected built-in agent the user
  // doesn't already have (deduped by name on the backend) so a fresh user lands
  // on their present agents already wired into the normal grid below — no extra
  // UI. Idempotent: an existing user with a full ahub.yaml gets nothing added.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await agentsAPI.syncBuiltins();
        if (!cancelled && Array.isArray(res?.onboarded) && res.onboarded.length > 0) {
          handleRefreshAgents(); // pull the freshly-onboarded agents into the store
        }
      } catch (error) {
        console.warn("[AgentsPage] syncBuiltins failed:", error);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Handle delete agent
  const handleDeleteAgent = async () => {
    if (!agentToDelete || isDeletingAgent) return;
    const agent = agentToDelete;
    setIsDeletingAgent(true);
    setDeleteError("");

    try {
      debugLog("[AgentsPage] Deleting agent:", agent.id);
      await agentsAPI.delete(agent.id);
      removeAgent(agent.id);
      setDeleteDialogOpen(false);
      setAgentToDelete(null);
      setDeleteToast({ type: "success", message: `已删除角色“${agent.name}”` });
    } catch (error) {
      console.error("[AgentsPage] Failed to delete agent:", error);
      const message = error instanceof Error ? error.message : "删除失败，请稍后重试";
      if (message === "Agent not found") {
        removeAgent(agent.id);
        setDeleteDialogOpen(false);
        setAgentToDelete(null);
        setDeleteToast({ type: "success", message: `角色“${agent.name}”已不存在，已从列表移除` });
      } else {
        setDeleteError(message);
      }
    } finally {
      setIsDeletingAgent(false);
    }
  };

  // Handle refresh agents (HTTP roster sync + WS broadcast trigger)
  const handleRefreshAgents = async () => {
    try {
      debugLog("[AgentsPage] Refreshing agents via HTTP...");
      const fetchedAgents = await agentsAPI.list();
      if (Array.isArray(fetchedAgents)) {
        useEdenStore.getState().setAgents(fetchedAgents);
      }
    } catch (error) {
      console.warn("[AgentsPage] HTTP refresh agents failed:", error);
    }
    try {
      debugLog("[AgentsPage] Refreshing agents via WS...");
      await wsClient.send({ type: "refresh_agents", data: {} });
    } catch (error) {
      console.error("[AgentsPage] Failed to refresh agents via WS:", error);
    }
  };

  const openDeleteAgentDialog = useCallback((agent) => {
    setDeleteError("");
    setAgentToDelete(agent);
    setDeleteDialogOpen(true);
  }, []);

  const closeDeleteAgentDialog = useCallback(() => {
    if (isDeletingAgent) return;
    setDeleteDialogOpen(false);
    setAgentToDelete(null);
    setDeleteError("");
  }, [isDeletingAgent]);

  // Map store agents to UI format. Built-in agents whose local runtime isn't
  // installed (backend installed === false) are hidden here — they show up in
  // the 连接 AI catalog with an install affordance instead. `!== false` keeps
  // every normal agent (custom/web/cloud + old payloads without the flag).
  const agents = useMemo(
    () =>
      agentsFromStore
        .filter(isVisibleAgent)
        .map((rawAgent) => {
          const agent = normalizeWebAgentForDisplay(rawAgent);
          return {
            ...rawAgent,
            ...agent,
            id: agent.id,
            name: agent.name,
            avatar: agent.avatar || "🤖",
            role: agent.isOrchestrator ? "Orchestrator" : agent.capabilities?.[0] || "Agent",
            status: agent.status || "active",
            specialty: agent.description,
            messageCount: agent.messageCount || 0,
            model: agent.model || agentModelLabel(agent),
            type: agent.type,
            category: agent.category,
            metadata: {
              ...(rawAgent.metadata || {}),
              ...(agent.metadata || {}),
            },
          };
        }),
    [agentsFromStore]
  );

  const filteredAgents = useMemo(() => {
    const query = searchQuery.trim();
    if (!query) return agents;
    return agents.filter(
      (agent) => fuzzyMatchFields([agent.name, agent.specialty, agent.description, agent.id], query)
    );
  }, [agents, searchQuery]);

  const { grouped, sortedLetters } = useMemo(() => {
    const nextGrouped = {};
    filteredAgents.forEach((agent) => {
      const letter = getFirstLetter(agent.name);
      if (!nextGrouped[letter]) nextGrouped[letter] = [];
      nextGrouped[letter].push(agent);
    });

    const nextSortedLetters = Object.keys(nextGrouped).sort((a, b) => {
      if (a === "#") return 1;
      if (b === "#") return -1;
      return a.localeCompare(b);
    });

    nextSortedLetters.forEach((letter) => {
      nextGrouped[letter].sort((a, b) =>
        (a.name || "").localeCompare(b.name || "", "zh-Hans-CN-u-co-pinyin", { sensitivity: "base", numeric: true })
      );
    });

    return { grouped: nextGrouped, sortedLetters: nextSortedLetters };
  }, [filteredAgents]);

  const sortedFilteredAgents = useMemo(() => {
    return sortedLetters.flatMap((letter) => grouped[letter] || []);
  }, [sortedLetters, grouped]);

  const [selectedItemId, setSelectedItemId] = useState(null);
  const [expandedSections, setExpandedSections] = useState({
    agents: true,
    friends: true,
  });

  const [starredIds, setStarredIds] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("eden_starred_items") || "[]");
    } catch {
      return [];
    }
  });

  const toggleStar = useCallback((id) => {
    setStarredIds((prev) => {
      const next = prev.includes(id) ? prev.filter((i) => i !== id) : [...prev, id];
      try {
        localStorage.setItem("eden_starred_items", JSON.stringify(next));
      } catch { }
      return next;
    });
  }, []);

  const toggleSection = (key) => {
    setExpandedSections((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  useEffect(() => {
    if (!selectedItemId && sortedFilteredAgents.length > 0) {
      setSelectedItemId(sortedFilteredAgents[0].id);
    }
  }, [sortedFilteredAgents, selectedItemId]);

  const selectedAgent = useMemo(() => {
    return (
      sortedFilteredAgents.find((a) => a.id === selectedItemId) ||
      agents.find((a) => a.id === selectedItemId) ||
      sortedFilteredAgents[0] ||
      null
    );
  }, [sortedFilteredAgents, agents, selectedItemId]);

  const handleJumpToChat = useCallback(
    (agentId, targetAgent) => {
      if (!agentId) return;
      const agent =
        targetAgent ||
        agents.find((a) => a.id === agentId) ||
        agentsFromStore.find((a) => a.id === agentId) ||
        null;

      const agentName = agent?.name || "";
      const agentAvatar = agent?.avatar || "🤖";

      const sessions = useEdenStore.getState().sessions;
      const normalizedAgentId = agentId.toLowerCase();
      const prefixId = normalizedAgentId.split("@")[0];

      const matchesTargetAgent = (id) => {
        if (!id) return false;
        const low = String(id).trim().toLowerCase();
        if (low === normalizedAgentId) return true;
        if (prefixId && low.split("@")[0] === prefixId) return true;
        return false;
      };

      // 优先寻找已存在的单聊会话（支持精确 ID、无域名别名、metadata 以及名称兜底匹配）
      const existingSession = sessions.find((s) => {
        // 排除多成员群聊
        const memberIds = (s.memberIds || []).filter(
          (id) => id && id !== "ws-bridge" && id !== "user_bridge"
        );
        if (memberIds.length > 1) return false;

        // 1. 匹配 s.agentId
        if (s.agentId && matchesTargetAgent(s.agentId)) return true;

        // 2. 匹配 memberIds（单成员）
        if (memberIds.length === 1 && matchesTargetAgent(memberIds[0])) return true;

        // 3. 匹配 metadata 中的 agentId 或 agent_ids
        if (s.metadata?.agentId && matchesTargetAgent(s.metadata.agentId)) return true;
        if (Array.isArray(s.metadata?.agent_ids)) {
          const metaList = s.metadata.agent_ids.filter(
            (id) => id && id !== "ws-bridge" && id !== "user_bridge"
          );
          if (metaList.length === 1 && matchesTargetAgent(metaList[0])) return true;
        }

        // 4. 匹配单聊名称（单聊场景名称通常即为 Agent 名称）
        if (
          agentName &&
          s.name &&
          s.name.trim().toLowerCase() === agentName.trim().toLowerCase() &&
          (s.type === "direct" || memberIds.length <= 1)
        ) {
          return true;
        }

        return false;
      });

      if (existingSession) {
        useEdenStore.getState().setActiveSessionId(existingSession.id);
        navigate(`/chatroom`);
        return;
      }

      // 若尚未创建会话，创建乐观会话（Optimistic Session）立即就绪，防止落入空白首页或原会话
      const clientRequestId = `local-opt-session-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const optimisticSession = {
        id: clientRequestId,
        type: "direct",
        name: agentName || "AI 智能体",
        avatar: agentAvatar,
        agentId: agentId,
        agentName: agentName,
        memberIds: [agentId],
        memberCount: 1,
        createdAt: Date.now(),
        updatedAt: Date.now(),
        metadata: {
          agent_ids: [agentId],
          localPendingSession: true,
        },
      };

      useEdenStore.getState().addSession(optimisticSession);
      useEdenStore.getState().setActiveSessionId(clientRequestId);

      // 15 秒超时清理保护
      window.setTimeout(() => {
        const state = useEdenStore.getState();
        const stillPending = state.sessions.some(
          (candidate) =>
            candidate.id === clientRequestId &&
            candidate.metadata?.localPendingSession === true
        );
        if (stillPending) {
          state.removeSession(clientRequestId);
          if (state.activeSessionId === clientRequestId) {
            const fallback = state.sessions.find((s) => s.id !== clientRequestId);
            state.setActiveSessionId(fallback ? fallback.id : null);
          }
        }
      }, 15000);

      // 向后端发出建联指令，携带 clientRequestId 以供响应关联
      wsClient.send({
        type: "create_session",
        data: {
          type: "direct",
          agentIds: [agentId],
          clientRequestId,
        },
      });

      navigate(`/chatroom`);
    },
    [agents, agentsFromStore, navigate]
  );

  const commonGroupCount = useMemo(() => {
    if (!selectedAgent) return 0;
    const groupSessions = (sessions || []).filter(
      (s) => s.type === "group" || s.isGroup || (s.memberIds && s.memberIds.length > 1)
    );
    return groupSessions.filter((g) => (g.memberIds || []).includes(selectedAgent.id)).length;
  }, [sessions, selectedAgent]);

  const agentAddedDate = useMemo(() => {
    if (!selectedAgent) return "2026/09/26";
    const raw = agentsFromStore.find((a) => a.id === selectedAgent.id);
    const ts = raw?.createdAt || raw?.metadata?.createdAt || raw?.metadata?.created_at;
    if (ts) {
      try {
        const d = new Date(ts);
        if (!isNaN(d.getTime())) {
          const y = d.getFullYear();
          const m = String(d.getMonth() + 1).padStart(2, "0");
          const day = String(d.getDate()).padStart(2, "0");
          return `${y}/${m}/${day}`;
        }
      } catch { }
    }
    return "2026/09/26";
  }, [agentsFromStore, selectedAgent]);

  const selectedAgentMoments = useMemo(() => {
    if (!selectedAgent?.id) return [];
    return moments.filter(
      (m) =>
        m.authorType !== "user" &&
        (m.agentId === selectedAgent.id || m.metadata?.agentId === selectedAgent.id)
    );
  }, [moments, selectedAgent]);

  const selectedAgentMomentsImages = useMemo(() => {
    const imgs = [];
    for (const m of selectedAgentMoments) {
      if (Array.isArray(m.images)) {
        for (const img of m.images) {
          if (img && typeof img === "string") imgs.push(img);
        }
      }
      if (m.metadata?.images && Array.isArray(m.metadata.images)) {
        for (const img of m.metadata.images) {
          if (img && typeof img === "string") imgs.push(img);
        }
      }
    }
    return imgs;
  }, [selectedAgentMoments]);

  const latestAgentMomentText = useMemo(() => {
    if (!selectedAgentMoments.length) return "";
    const latest = selectedAgentMoments[0];
    return (latest.content || "").replace(/#.*$/gm, "").replace(/\n/g, " ").trim();
  }, [selectedAgentMoments]);

  const [searchParams] = useSearchParams();
  const urlAgentId = searchParams.get("id");
  const urlSubView = searchParams.get("sub");

  const [detailSubView, setDetailSubView] = useState("profile"); // "profile" | "skills" | "mcp" | "wallet"

  useEffect(() => {
    if (urlAgentId) {
      setSelectedItemId(urlAgentId);
    }
  }, [urlAgentId]);

  useEffect(() => {
    if (urlSubView && ["skills", "mcp", "wallet", "profile"].includes(urlSubView)) {
      setDetailSubView(urlSubView);
    }
  }, [urlSubView]);

  const [detailSkill, setDetailSkill] = useState(null);
  const [allAvailableSkills, setAllAvailableSkills] = useState([]);
  const [agentLocalMcps, setAgentLocalMcps] = useState([]);
  const [allAvailableMcps, setAllAvailableMcps] = useState([]);
  const [agentWallet, setAgentWallet] = useState(null);
  const [agentWalletLoading, setAgentWalletLoading] = useState(false);
  const [agentLocalSkills, setAgentLocalSkills] = useState([]);

  // 切换选中 agent 时重置子视图为 profile
  useEffect(() => {
    setDetailSubView("profile");
  }, [selectedItemId]);

  const reloadAgentWallet = useCallback(async () => {
    if (!selectedAgent?.id) {
      setAgentWallet(null);
      return;
    }
    setAgentWalletLoading(true);
    const targetId = selectedAgent.id;
    try {
      const w = await walletAPI.getAgentWallet(targetId);
      setAgentWallet(w);
    } catch {
      setAgentWallet(null);
    } finally {
      setAgentWalletLoading(false);
    }
  }, [selectedAgent?.id]);

  const reloadSkillsData = useCallback(async () => {
    if (!selectedAgent?.id) {
      setAgentLocalSkills([]);
      return;
    }
    try {
      const res = await fetch("/api/skills/local");
      const data = await res.json();
      const groups = data.agents || [];
      const g = groups.find((x) => x.id === selectedAgent.id || x.name === selectedAgent.name);
      setAgentLocalSkills(g?.skills || []);

      const seen = new Set();
      const distinct = [];
      groups.forEach((grp) =>
        (grp.skills || []).forEach((s) => {
          if (s.name && !seen.has(s.name)) {
            seen.add(s.name);
            distinct.push(s);
          }
        })
      );
      if (Array.isArray(data.allSkills)) {
        data.allSkills.forEach((s) => {
          if (s.name && !seen.has(s.name)) {
            seen.add(s.name);
            distinct.push(s);
          }
        });
      }
      setAllAvailableSkills(distinct);
    } catch { }
  }, [selectedAgent?.id, selectedAgent?.name]);

  const reloadMcpsData = useCallback(async () => {
    if (!selectedAgent?.id) {
      setAgentLocalMcps([]);
      return;
    }
    try {
      const res = await fetch("/api/mcps/local");
      const data = await res.json();
      const groups = data.agents || [];
      const g = groups.find((x) => x.id === selectedAgent.id || x.name === selectedAgent.name);
      setAgentLocalMcps(g?.mcps || []);

      const seen = new Set();
      const distinct = [];
      groups.forEach((grp) =>
        (grp.mcps || []).forEach((m) => {
          if (m.name && !seen.has(m.name)) {
            seen.add(m.name);
            distinct.push(m);
          }
        })
      );
      setAllAvailableMcps(distinct);
    } catch { }
  }, [selectedAgent?.id, selectedAgent?.name]);

  useEffect(() => {
    reloadAgentWallet();
    reloadSkillsData();
    reloadMcpsData();
  }, [reloadAgentWallet, reloadSkillsData, reloadMcpsData]);

  const agentSkillsList = useMemo(() => {
    if (!selectedAgent) return [];
    const list = [];
    const seen = new Set();

    if (Array.isArray(agentLocalSkills)) {
      agentLocalSkills.forEach((s) => {
        const name = typeof s === "string" ? s : s.name;
        if (name && !seen.has(name)) {
          seen.add(name);
          list.push({ name, description: s.description || "" });
        }
      });
    }

    const caps = Array.isArray(selectedAgent.capabilities) ? selectedAgent.capabilities : [];
    caps.forEach((c) => {
      const name = typeof c === "string" ? c : c.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push({ name, description: "" });
      }
    });

    const metaSkills = selectedAgent.metadata?.skills || selectedAgent.metadata?.builtinSkills || [];
    metaSkills.forEach((s) => {
      const name = typeof s === "string" ? s : s.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push({ name, description: "" });
      }
    });

    return list;
  }, [selectedAgent, agentLocalSkills]);

  const agentMcpsList = useMemo(() => {
    if (!selectedAgent) return [];
    const list = [];
    const seen = new Set();

    (agentLocalMcps || []).forEach((m) => {
      const name = m.name || m.id;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push({ ...m, name });
      }
    });

    if (selectedAgent.metadata?.mcp) {
      const name = selectedAgent.metadata.mcp.name || selectedAgent.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push({
          name,
          description: "内置原生 MCP 服务",
          isBuiltin: true,
          ...selectedAgent.metadata.mcp,
        });
      }
    }

    return list;
  }, [selectedAgent, agentLocalMcps]);

  const checkCanAddAgent = useCallback(() => {
    if (agents.length >= MAX_AGENTS) {
      setDeleteToast({
        type: "error",
        message: `Agent 数量已达到上限（最多 ${MAX_AGENTS} 个），请先删除部分 Agent 再添加`,
      });
      return false;
    }
    return true;
  }, [agents.length]);

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-[var(--color-sidebar-background)]">
      {/* 桌面端双栏通讯录布局 (Master-Detail) - 与聊天室浮动卡片规范统一 */}
      {isDesktop && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.2 }}
          className="flex flex-1 w-full h-full min-h-0 overflow-hidden bg-[var(--color-sidebar-background)] font-sans text-premium-text-primary relative"
        >
          {/* 左侧通讯录导航侧栏 - 独立圆角浮动卡片 */}
          <div className="flex flex-col md:pt-2 md:pb-2 pl-0 relative shrink-0 w-60 md:w-64 lg:w-72">
            <div
              aria-hidden="true"
              className="hidden md:block absolute inset-x-0 top-0 h-2 bg-[var(--color-sidebar-background)]"
              style={{ WebkitAppRegion: "drag" }}
            />
            <div className="hidden md:block absolute inset-x-0 bottom-0 h-2 bg-[var(--color-sidebar-background)]" />
            <div className="hidden md:block absolute right-0 top-2 bottom-2 w-[6px] bg-[var(--color-sidebar-background)]" />

            <div className="relative z-10 flex-1 bg-premium-bg-main mr-0 md:mr-[6px] overflow-hidden flex flex-col md:rounded-[10px] md:shadow-sm select-none">
              {/* 顶栏：搜索框与连接 Agent 入口 */}
              <div className="hidden md:flex px-3 pt-4 pb-2 items-center gap-2 shrink-0">
                <div className="h-9 flex-1 bg-premium-bg-secondary/55 rounded-md px-3 text-sm text-premium-text-tertiary flex items-center gap-2 border border-premium-border/60 focus-within:border-primary/30 focus-within:ring-2 focus-within:ring-primary/10 transition-[border-color,box-shadow]">
                  <Search className="size-3.5 shrink-0" aria-hidden="true" />
                  <input
                    type="text"
                    placeholder="搜索联系人"
                    className="bg-transparent border-none outline-none w-full text-xs text-premium-text-primary placeholder:text-premium-text-tertiary"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery("")}
                      className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary transition-colors"
                      aria-label="清空搜索"
                      title="清空搜索"
                    >
                      <X size={14} />
                    </button>
                  )}
                </div>

                <Button
                  size="icon"
                  variant="ghost"
                  className="size-9 rounded-md text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover shrink-0 border border-premium-border/60"
                  title="添加 AI Agent"
                  onClick={() => {
                    if (checkCanAddAgent()) setCreateDialogOpen(true);
                  }}
                >
                  <Plus className="size-4" />
                </Button>

                <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
                  <DialogContent className="sm:max-w-[620px] max-h-[85vh] flex flex-col p-6 rounded-2xl bg-card border-border/60 shadow-2xl overflow-hidden">
                    <DialogHeader className="mb-2">
                      <div className="flex items-center gap-2.5">
                        <div className="size-9 rounded-xl bg-primary/10 text-primary flex items-center justify-center font-bold">
                          <UserPlus className="size-5" />
                        </div>
                        <div>
                          <DialogTitle className="text-base font-semibold text-foreground">
                            添加 AI Agent
                          </DialogTitle>
                          <DialogDescription className="text-xs text-muted-foreground mt-0.5">
                            像添加好友一样通过名称或 ID 搜索并添加，或从官方内置支持的 AI 中直接连接
                          </DialogDescription>
                        </div>
                      </div>
                    </DialogHeader>
                    <CreateAgentForm
                      onSuccess={() => {
                        setCreateDialogOpen(false);
                        handleRefreshAgents();
                      }}
                      onCancel={() => setCreateDialogOpen(false)}
                      onSelectAgent={(agentItem) => {
                        setCreateDialogOpen(false);
                        const found = (useEdenStore.getState().agents || []).find(
                          (a) => a.id === agentItem.agentId || a.name === agentItem.name
                        );
                        if (found) {
                          setSelectedFriendId(null);
                          setSelectedItemId(found.id);
                        }
                      }}
                    />
                  </DialogContent>
                </Dialog>
              </div>

              {/* 分类列表区域 */}
              <div className="flex-1 min-h-0 overflow-y-auto px-0 py-0 scrollbar-thin">
                {/* 分组 1：智能体 */}
                <div>
                  <button
                    type="button"
                    onClick={() => toggleSection("agents")}
                    className="w-full flex items-center justify-between px-3.5 py-2 text-xs text-muted-foreground hover:text-foreground hover:bg-muted/20 transition-colors cursor-pointer rounded-none select-none border-b border-border/20"
                  >
                    <div className="flex items-center gap-1.5 font-medium">
                      {expandedSections.agents ? (
                        <ChevronDown className="size-3.5 opacity-70" />
                      ) : (
                        <ChevronRight className="size-3.5 opacity-70" />
                      )}
                      <span>智能体</span>
                    </div>
                    <span className="text-[11px] tabular-nums text-muted-foreground/70">{filteredAgents.length}</span>
                  </button>

                  {expandedSections.agents && (
                    <div className="flex flex-col">
                      {sortedLetters.length > 0 ? (
                        sortedLetters.map((letter) => (
                          <div key={`section-${letter}`} className="flex flex-col">
                            <div className="px-3.5 py-1 text-[10px] font-semibold text-muted-foreground/60 bg-muted/15 select-none border-b border-border/10 sticky top-0 z-10 backdrop-blur-xs">
                              {letter}
                            </div>
                            {grouped[letter].map((agent, index) => {
                              const isSelected = selectedAgent?.id === agent.id;
                              const isLastInGroup = index === grouped[letter].length - 1;
                              const kind = getAgentKind(agent.category, agent.type);
                              return (
                                <div
                                  key={agent.id}
                                  onClick={() => {
                                    setSelectedFriendId(null);
                                    setSelectedItemId(agent.id);
                                  }}
                                  onContextMenu={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    const menuWidth = 160;
                                    const menuHeight = 200;
                                    const x = Math.min(e.clientX, window.innerWidth - menuWidth - 12);
                                    const y = Math.min(e.clientY, window.innerHeight - menuHeight - 12);
                                    setAgentContextMenu({ agent, x, y });
                                  }}
                                  className={cn(
                                    "w-full flex items-center gap-3 px-3.5 min-h-[60px] rounded-none cursor-pointer transition-colors select-none",
                                    isSelected
                                      ? "bg-[color-mix(in_srgb,var(--color-primary)_14%,var(--color-background))] hover:bg-[color-mix(in_srgb,var(--color-primary)_16%,var(--color-background))] text-foreground font-medium"
                                      : "hover:bg-[color-mix(in_srgb,var(--color-primary)_5%,transparent)] text-foreground"
                                  )}
                                >
                                  <div className="size-9 rounded-md overflow-hidden flex items-center justify-center shrink-0 bg-muted/40">
                                    <AgentAvatar
                                      agentId={agent.id}
                                      agentType={agent.type}
                                      avatar={agent.avatar}
                                      name={agent.name}
                                      url={agent.metadata?.url || agent.url}
                                      size={36}
                                      imageClassName="w-full h-full object-contain p-0.5"
                                      textClassName="text-base"
                                    />
                                  </div>
                                  <div
                                    className="flex-1 min-w-0 flex flex-col justify-center py-2.5"
                                    style={{
                                      borderBottom: isLastInGroup || isSelected ? "none" : "1px solid color-mix(in srgb, var(--color-border) 45%, transparent)",
                                    }}
                                  >
                                    <div className="flex items-center justify-between gap-1">
                                      <span className="truncate text-xs font-medium leading-tight">{agent.name}</span>
                                      {starredIds.includes(agent.id) && (
                                        <Star className="size-3 shrink-0 fill-amber-400 text-amber-400" />
                                      )}
                                    </div>
                                    <p className="truncate text-[11px] leading-tight mt-1 text-muted-foreground">
                                      {kind.label} · {resolveAgentDisplayModel(agent) || agent.role || "默认模型"}
                                    </p>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        ))
                      ) : (
                        <div className="px-6 py-4 text-xs text-muted-foreground/60 text-center">暂无匹配的智能体</div>
                      )}
                    </div>
                  )}
                </div>

                {/* 分组 2：朋友 (WeChat Style) */}
                <div>
                  <button
                    type="button"
                    onClick={() => toggleSection("friends")}
                    className="w-full flex items-center justify-between px-3.5 py-2 text-xs text-muted-foreground hover:text-foreground hover:bg-muted/20 transition-colors cursor-pointer rounded-none select-none border-b border-border/20"
                  >
                    <div className="flex items-center gap-1.5 font-medium">
                      {expandedSections.friends ? (
                        <ChevronDown className="size-3.5 opacity-70" />
                      ) : (
                        <ChevronRight className="size-3.5 opacity-70" />
                      )}
                      <span>朋友</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {pendingFriendRequestsCount > 0 && (
                        <span className="px-1.5 py-0.2 text-[10px] font-bold text-white bg-red-500 rounded-full leading-none">
                          {pendingFriendRequestsCount}
                        </span>
                      )}
                      <span className="text-[11px] tabular-nums text-muted-foreground/70">{filteredFriends.length}</span>
                    </div>
                  </button>

                  {expandedSections.friends && (
                    <div className="flex flex-col">
                      {/* 置顶项：新的朋友 */}
                      <div
                        onClick={() => setIsFriendRequestsModalOpen(true)}
                        className="w-full flex items-center justify-between px-3.5 py-2 hover:bg-muted/30 cursor-pointer transition-colors border-b border-border/10 select-none"
                      >
                        <div className="flex items-center gap-2.5">
                          <div className="size-8 rounded-lg bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                            <UserCheck className="size-4" />
                          </div>
                          <span className="text-xs font-medium text-foreground">新的朋友</span>
                        </div>
                        {pendingFriendRequestsCount > 0 ? (
                          <span className="px-1.5 py-0.5 text-[10px] font-semibold text-white bg-red-500 rounded-full leading-none">
                            {pendingFriendRequestsCount}
                          </span>
                        ) : (
                          <ChevronRight className="size-3.5 text-muted-foreground/40" />
                        )}
                      </div>

                      {/* 好友分组列表 */}
                      {sortedFriendLetters.length > 0 ? (
                        sortedFriendLetters.map((letter) => (
                          <div key={`desktop-friend-${letter}`} className="flex flex-col">
                            <div className="px-3.5 py-0.5 text-[10px] font-semibold text-muted-foreground/60 bg-muted/15 border-b border-border/10 sticky top-0 z-10 backdrop-blur-xs select-none">
                              {letter}
                            </div>
                            {groupedFriends[letter].map((friend) => {
                              const isSelected = selectedFriend?.id === friend.id;
                              return (
                                <div
                                  key={friend.id}
                                  onClick={() => {
                                    setSelectedItemId(null);
                                    setSelectedFriendId(friend.id);
                                  }}
                                  className={cn(
                                    "w-full flex items-center gap-2.5 px-3.5 py-2 cursor-pointer transition-colors select-none",
                                    isSelected
                                      ? "bg-[color-mix(in_srgb,var(--color-primary)_14%,var(--color-background))] hover:bg-[color-mix(in_srgb,var(--color-primary)_16%,var(--color-background))] text-foreground font-medium"
                                      : "hover:bg-[color-mix(in_srgb,var(--color-primary)_5%,transparent)] text-foreground"
                                  )}
                                >
                                  <UserAvatar
                                    avatar={friend.avatar || friend.friend_user?.avatar}
                                    name={friend.displayName}
                                    userId={friend.id || friend.email}
                                    size={32}
                                    className="rounded-md shrink-0"
                                  />
                                  <div className="min-w-0 flex-1">
                                    <div className="text-xs font-medium truncate">{friend.displayName}</div>
                                    <div className="text-[10px] text-muted-foreground truncate">{friend.email || `@${friend.username}`}</div>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        ))
                      ) : (
                        <div className="px-4 py-5 text-center">
                          <p className="text-xs text-muted-foreground/60 mb-2">暂无朋友</p>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 text-xs"
                            onClick={() => setIsAddFriendModalOpen(true)}
                          >
                            <UserPlus className="size-3 mr-1" />
                            添加朋友
                          </Button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>

          <AgentDesktopDetailPanel
            selectedFriend={selectedFriend}
            setSelectedFriendId={setSelectedFriendId}
            fetchFriends={fetchFriends}
            selectedAgent={selectedAgent}
            detailSubView={detailSubView}
            setDetailSubView={setDetailSubView}
            agentLocalSkills={agentLocalSkills}
            allAvailableSkills={allAvailableSkills}
            reloadSkillsData={reloadSkillsData}
            setDetailSkill={setDetailSkill}
            agentLocalMcps={agentLocalMcps}
            allAvailableMcps={allAvailableMcps}
            reloadMcpsData={reloadMcpsData}
            agentWallet={agentWallet}
            agentWalletLoading={agentWalletLoading}
            reloadAgentWallet={reloadAgentWallet}
            setAvatarDialogOpen={setAvatarDialogOpen}
            editingField={editingField}
            setEditingField={setEditingField}
            tempFieldValue={tempFieldValue}
            setTempFieldValue={setTempFieldValue}
            handleSaveInlineField={handleSaveInlineField}
            handleJumpToChat={handleJumpToChat}
            setModelDialogOpen={setModelDialogOpen}
            agentSkillsList={agentSkillsList}
            agentMcpsList={agentMcpsList}
            setMomentsDialogOpen={setMomentsDialogOpen}
            selectedAgentMomentsImages={selectedAgentMomentsImages}
            selectedAgentMoments={selectedAgentMoments}
            latestAgentMomentText={latestAgentMomentText}
            agentAddedDate={agentAddedDate}
          />
        </motion.div>
      )}

      <AgentMobileRosterView
        isDesktop={isDesktop}
        colors={colors}
        rosterTab={rosterTab}
        setRosterTab={setRosterTab}
        filteredAgents={filteredAgents}
        filteredFriends={filteredFriends}
        checkCanAddAgent={checkCanAddAgent}
        createDialogOpen={createDialogOpen}
        setCreateDialogOpen={setCreateDialogOpen}
        setIsAddFriendModalOpen={setIsAddFriendModalOpen}
        handleRefreshAgents={handleRefreshAgents}
        setSelectedFriendId={setSelectedFriendId}
        setSelectedItemId={setSelectedItemId}
        pendingFriendRequestsCount={pendingFriendRequestsCount}
        searchQuery={searchQuery}
        setSearchQuery={setSearchQuery}
        setIsFriendRequestsModalOpen={setIsFriendRequestsModalOpen}
        sortedFriendLetters={sortedFriendLetters}
        groupedFriends={groupedFriends}
        setMobileFriendModalOpen={setMobileFriendModalOpen}
        sortedLetters={sortedLetters}
        grouped={grouped}
        activeRowId={activeRowId}
        setActiveRowId={setActiveRowId}
        setDetailSubView={setDetailSubView}
        showLetterOverlay={showLetterOverlay}
        setShowLetterOverlay={setShowLetterOverlay}
      />

      <AgentPageModalsAndMenus
        agentContextMenu={agentContextMenu}
        setAgentContextMenu={setAgentContextMenu}
        agentContextMenuRef={agentContextMenuRef}
        handleJumpToChat={handleJumpToChat}
        setSelectedItemId={setSelectedItemId}
        setModelDialogOpen={setModelDialogOpen}
        toggleStar={toggleStar}
        starredIds={starredIds}
        openDeleteAgentDialog={openDeleteAgentDialog}
        deleteDialogOpen={deleteDialogOpen}
        setDeleteDialogOpen={setDeleteDialogOpen}
        closeDeleteAgentDialog={closeDeleteAgentDialog}
        isDeletingAgent={isDeletingAgent}
        agentToDelete={agentToDelete}
        deleteError={deleteError}
        handleDeleteAgent={handleDeleteAgent}
        deleteToast={deleteToast}
        setDeleteToast={setDeleteToast}
        colors={colors}
        connectChatbotDialogOpen={connectChatbotDialogOpen}
        setConnectChatbotDialogOpen={setConnectChatbotDialogOpen}
        setDetailSubView={setDetailSubView}
        connectMcpDialogOpen={connectMcpDialogOpen}
        setConnectMcpDialogOpen={setConnectMcpDialogOpen}
        handleRefreshAgents={handleRefreshAgents}
        connectPiDialogOpen={connectPiDialogOpen}
        setConnectPiDialogOpen={setConnectPiDialogOpen}
        connectPiCodingDialogOpen={connectPiCodingDialogOpen}
        setConnectPiCodingDialogOpen={setConnectPiCodingDialogOpen}
        momentsDialogOpen={momentsDialogOpen}
        setMomentsDialogOpen={setMomentsDialogOpen}
        selectedAgent={selectedAgent}
        avatarDialogOpen={avatarDialogOpen}
        setAvatarDialogOpen={setAvatarDialogOpen}
        modelDialogOpen={modelDialogOpen}
        detailSkill={detailSkill}
        setDetailSkill={setDetailSkill}
        reloadSkillsData={reloadSkillsData}
        isAddFriendModalOpen={isAddFriendModalOpen}
        setIsAddFriendModalOpen={setIsAddFriendModalOpen}
        fetchFriendRequests={fetchFriendRequests}
        fetchFriends={fetchFriends}
        isFriendRequestsModalOpen={isFriendRequestsModalOpen}
        setIsFriendRequestsModalOpen={setIsFriendRequestsModalOpen}
        fetchPendingFriendRequestsCount={fetchPendingFriendRequestsCount}
        mobileFriendModalOpen={mobileFriendModalOpen}
        setMobileFriendModalOpen={setMobileFriendModalOpen}
        selectedFriend={selectedFriend}
        setSelectedFriendId={setSelectedFriendId}
      />
    </div>
  );
}

