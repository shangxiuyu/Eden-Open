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
import { SkillDetailModal } from "../SkillsConfigPage";
import { AddFriendModal } from "@/components/modals/AddFriendModal";
import { FriendRequestsModal } from "@/components/modals/FriendRequestsModal";
import { FriendDetailCard } from "@/components/modals/FriendDetailCard";
import { AgentSwitchModelDialog, resolveAgentDisplayModel } from "@/components/modals/AgentSwitchModelDialog";
import { modelsAPI } from "../../services/api/models";
import { MODEL_PROVIDERS } from "../../constants/models";
import {
  isLiveEntry,
  liveModelKey,
  loadSavedCatalogs,
  saveCatalogs,
  versionsFrom,
} from "../../lib/modelCatalog";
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
import { MomentImageTile, MomentVideoItem } from "../timeline/TimelineMomentsComponents";
import { DEFAULT_USER_AVATARS, getDefaultUserAvatar, resolveUserAvatarUrl } from "@/constants/userAvatar";

import {
  formatTokenAmount,
  formatWalletTime,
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
} from "./AgentsPageCatalog";
export { MAX_AGENTS };

export const getWeChatColors = (theme) => {
  if (theme === "light") {
    return {
      bg: "#ededed",
      card: "#ffffff",
      border: "#e5e5e5",
      text: "#000000",
      textMuted: "#7f7f7f",
      headerBg: "#ededed",
      headerText: "#000000",
      activeBg: "#d9d9d9",
    };
  } else if (theme === "dark") {
    return {
      bg: "#111111",
      card: "#191919",
      border: "#252525",
      text: "#ffffff",
      textMuted: "#7f7f7f",
      headerBg: "#111111",
      headerText: "#ffffff",
      activeBg: "#2c2c2c",
    };
  } else if (theme === "burgundy") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#ebd3d4",
      text: "#1f1a1a",
      textMuted: "#a37c7e",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#f5dada",
    };
  } else if (theme === "sage") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#dae5e0",
      text: "#1f1a1a",
      textMuted: "#6b8277",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#e2ece7",
    };
  } else if (theme === "indigo") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#d3dfed",
      text: "#1f1a1a",
      textMuted: "#536d8f",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#dce5f0",
    };
  } else if (theme === "caramel") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#ebdcc9",
      text: "#1f1a1a",
      textMuted: "#a3866f",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#f5eada",
    };
  } else if (theme === "rose" || theme === "azure" || theme === "terracotta") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#f2d2de",
      text: "#20141a",
      textMuted: "#8a6174",
      headerBg: "#ffffff",
      headerText: "#20141a",
      activeBg: "#fae5ed",
    };
  } else if (theme === "lavender") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#e2dce8",
      text: "#1f1a1a",
      textMuted: "#877699",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#eeeaf2",
    };
  } else if (theme === "teal") {
    return {
      bg: "#ffffff",
      card: "#ffffff",
      border: "#cde2e0",
      text: "#142020",
      textMuted: "#5d8583",
      headerBg: "#ffffff",
      headerText: "#142020",
      activeBg: "#d8ecea",
    };
  } else if (theme.startsWith("dark-")) {
    const darkPalettes = {
      "dark-burgundy": { border: "#3d2a2d", activeBg: "#382427", textMuted: "#b38e91" },
      "dark-sage": { border: "#2c4238", activeBg: "#23362d", textMuted: "#8aa89b" },
      "dark-indigo": { border: "#293a5a", activeBg: "#23314d", textMuted: "#889ec2" },
      "dark-caramel": { border: "#3d3025", activeBg: "#382c20", textMuted: "#b89c84" },
      "dark-lavender": { border: "#3b2a4a", activeBg: "#352640", textMuted: "#a694b8" },
      "dark-rose": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-azure": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-terracotta": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-teal": { border: "#284240", activeBg: "#1e3332", textMuted: "#7ba3a0" },
    };
    const p = darkPalettes[theme] || { border: "#252525", activeBg: "#2c2c2c", textMuted: "#7f7f7f" };
    return {
      bg: "var(--color-background, #111111)",
      card: "var(--color-card, #191919)",
      border: p.border,
      text: "#ffffff",
      textMuted: p.textMuted,
      headerBg: "var(--color-background, #111111)",
      headerText: "#ffffff",
      activeBg: p.activeBg,
    };
  } else {
    // dark theme default
    return {
      bg: "#111111",
      card: "#191919",
      border: "#252525",
      text: "#ffffff",
      textMuted: "#7f7f7f",
      headerBg: "#111111",
      headerText: "#ffffff",
      activeBg: "#2c2c2c",
    };
  }
};

export function FriendsPlaceholderView({ searchQuery }) {
  if (searchQuery && searchQuery.trim()) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[320px] py-12 text-center">
        <div className="size-12 rounded-full bg-muted/60 border border-border/50 flex items-center justify-center mb-3 text-muted-foreground">
          <Users className="size-6 opacity-60" />
        </div>
        <p className="text-sm font-medium text-foreground">未找到匹配的朋友</p>
        <p className="text-xs text-muted-foreground mt-1 max-w-sm">
          真实人类好友功能正在全力支持中，届时可直接检索好友或通过链接/二维码邀请好友加入。
        </p>
      </div>
    );
  }

  return (
    <div className="py-6 flex flex-col items-center justify-center">
      <div className="w-full max-w-3xl rounded-2xl border border-border/60 bg-gradient-to-b from-card/80 via-card/40 to-background p-6 sm:p-8 backdrop-blur-sm shadow-xs relative overflow-hidden">
        {/* 背景氛围柔光 */}
        <div className="absolute -top-24 -right-24 size-48 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
        <div className="absolute -bottom-24 -left-24 size-48 rounded-full bg-primary/5 blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col items-center text-center">
          <div className="size-14 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center text-primary mb-3 shadow-inner">
            <Users className="size-7" />
          </div>

          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-primary/10 border border-primary/20 text-primary text-xs font-medium mb-3">
            <Sparkles className="size-3.5" />
            <span>真实人类协作 · 即将上线</span>
          </div>

          <h2 className="text-lg sm:text-xl font-semibold tracking-tight text-foreground">
            连接真实人类朋友与 AI 智能体
          </h2>
          <p className="text-xs sm:text-sm text-muted-foreground mt-1.5 max-w-lg leading-relaxed">
            Eden 将拓展人与人、人与智能体的全域混合协同。后续支持添加人类朋友、建立人机混合群聊以及点对点通讯。
          </p>

          {/* 规划特性卡片 */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 w-full mt-6 text-left">
            <div className="rounded-xl border border-border/50 bg-background/50 p-4 transition-colors hover:border-primary/30">
              <div className="size-8 rounded-lg bg-blue-500/10 text-blue-500 flex items-center justify-center mb-2.5">
                <MessageSquare className="size-4" />
              </div>
              <h3 className="text-xs font-semibold text-foreground">即时沟通</h3>
              <p className="text-[11px] text-muted-foreground mt-1 leading-relaxed">
                与团队伙伴、好友私信通讯，支持富文本与代码片段分享。
              </p>
            </div>

            <div className="rounded-xl border border-border/50 bg-background/60 p-4 transition-colors hover:border-primary/30">
              <div className="size-8 rounded-lg bg-purple-500/10 text-purple-500 flex items-center justify-center mb-2.5">
                <Boxes className="size-4" />
              </div>
              <h3 className="text-xs font-semibold text-foreground">人机混合群聊</h3>
              <p className="text-[11px] text-muted-foreground mt-1 leading-relaxed">
                邀请真实朋友与多种 AI 智能体进驻同一群组协同工作。
              </p>
            </div>

            <div className="rounded-xl border border-border/50 bg-background/60 p-4 transition-colors hover:border-primary/30">
              <div className="size-8 rounded-lg bg-emerald-500/10 text-emerald-500 flex items-center justify-center mb-2.5">
                <Shield className="size-4" />
              </div>
              <h3 className="text-xs font-semibold text-foreground">私密与安全</h3>
              <p className="text-[11px] text-muted-foreground mt-1 leading-relaxed">
                点对点加密机制与数据隔离，保障团队协同安全可控。
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AgentMomentsDialog({ open, onOpenChange, agent }) {
  const [serverMoments, setServerMoments] = useState([]);
  const [isLoading, setIsLoading] = useState(false);
  const storeMoments = useEdenStore((state) => state.moments) || [];

  useEffect(() => {
    if (!open || !agent?.id) return;
    setIsLoading(true);
    setServerMoments([]);

    try {
      wsClient.send({
        type: "get_agent_moments",
        data: { agentId: agent.id },
      });
    } catch { }

    const unsubscribe = wsClient.subscribe((msg) => {
      if (msg.type === "agent_moments" && msg.data?.agentId === agent.id) {
        setIsLoading(false);
        setServerMoments(msg.data.moments || []);
      }
    });

    const timer = setTimeout(() => setIsLoading(false), 1200);

    return () => {
      unsubscribe();
      clearTimeout(timer);
    };
  }, [open, agent?.id]);

  const sortedMoments = useMemo(() => {
    if (!agent?.id) return [];
    const localMoments = storeMoments.filter(
      (m) =>
        m.authorType !== "user" &&
        (m.agentId === agent.id || m.metadata?.agentId === agent.id)
    );
    const byId = new Map();
    [...serverMoments, ...localMoments].forEach((m) => {
      if (m?.id) byId.set(m.id, m);
    });
    return Array.from(byId.values()).sort((a, b) => (b.timestamp || 0) - (a.timestamp || 0));
  }, [serverMoments, storeMoments, agent?.id]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[600px] max-h-[85vh] p-0 flex flex-col overflow-hidden bg-background">
        <DialogHeader className="p-4 sm:p-5 border-b border-border/50 shrink-0 bg-muted/20">
          <div className="flex items-center gap-3">
            <div className="size-11 rounded-xl bg-card border border-border/70 overflow-hidden flex items-center justify-center shrink-0 shadow-xs">
              <AgentAvatar
                agentId={agent?.id}
                agentType={agent?.type}
                avatar={agent?.avatar}
                name={agent?.name}
                url={agent?.metadata?.url || agent?.url}
                size={44}
                imageClassName="w-full h-full object-contain p-0.5"
                textClassName="text-xl"
              />
            </div>
            <div className="flex-1 min-w-0">
              <DialogTitle className="text-base font-bold text-foreground truncate">
                {agent?.name} 的朋友圈
              </DialogTitle>
              <DialogDescription className="text-xs text-muted-foreground mt-0.5 flex items-center gap-2">
                <span>智能体专属动态</span>
                <span>·</span>
                <span className="tabular-nums">共 {sortedMoments.length} 条动态</span>
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="flex-1 min-h-0 overflow-y-auto p-4 sm:p-6 space-y-4 scrollbar-thin">
          {isLoading && sortedMoments.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-center text-muted-foreground">
              <Loader2 className="size-6 animate-spin mb-2 opacity-60" />
              <p className="text-xs">正在加载朋友圈动态...</p>
            </div>
          ) : sortedMoments.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-center text-muted-foreground border border-dashed border-border/60 rounded-xl bg-muted/10 p-6">
              <div className="size-12 rounded-full bg-[#3FA66A]/10 text-[#3FA66A] flex items-center justify-center mb-3">
                <Aperture className="size-6" />
              </div>
              <p className="text-sm font-medium text-foreground">暂无朋友圈动态</p>
              <p className="text-xs text-muted-foreground mt-1 max-w-xs">
                当该智能体在后台探索、学习或反思时，会自动记录并分享它的个人动态。
              </p>
            </div>
          ) : (
            sortedMoments.map((moment) => {
              const images = Array.isArray(moment.images)
                ? moment.images
                : Array.isArray(moment.metadata?.images)
                  ? moment.metadata.images
                  : [];
              const videos = Array.isArray(moment.videos)
                ? moment.videos
                : Array.isArray(moment.metadata?.videos)
                  ? moment.metadata.videos
                  : [];
              const dateStr = moment.timestamp
                ? new Date(moment.timestamp).toLocaleString("zh-CN", {
                  year: "numeric",
                  month: "2-digit",
                  day: "2-digit",
                  hour: "2-digit",
                  minute: "2-digit",
                })
                : "刚刚";

              return (
                <div
                  key={moment.id || moment.timestamp}
                  className="rounded-xl border border-border/60 bg-card/60 p-4 shadow-xs space-y-3"
                >
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span className="font-medium text-foreground/80">{dateStr}</span>
                  </div>

                  {Boolean(moment.content?.trim()) && (
                    <div className="text-sm text-foreground/90 leading-relaxed">
                      <MarkdownView content={moment.content} variant="agent" />
                    </div>
                  )}

                  {images.length > 0 && (
                    <div
                      className={cn(
                        "grid gap-2 pt-1",
                        images.length === 1
                          ? "grid-cols-1 max-w-sm"
                          : images.length <= 4
                            ? "grid-cols-2 max-w-sm"
                            : "grid-cols-3"
                      )}
                    >
                      {images.map((img, i) => (
                        <MomentImageTile
                          key={`${img}-${i}`}
                          src={img}
                          alt="动态配图"
                          single={images.length === 1}
                        />
                      ))}
                    </div>
                  )}

                  {videos.length > 0 && (
                    <div className="space-y-2 pt-1">
                      {videos.map((vid, i) => (
                        <MomentVideoItem key={`${vid}-${i}`} src={vid} alt="动态视频" />
                      ))}
                    </div>
                  )}

                  <div className="flex items-center justify-between pt-2 border-t border-border/30 text-[11px] text-muted-foreground">
                    <div className="flex items-center gap-4">
                      <span className="flex items-center gap-1">
                        <ThumbsUp className="size-3.5" />
                        <span className="tabular-nums">{moment.likes || 0}</span>
                      </span>
                      <span className="flex items-center gap-1">
                        <MessageCircle className="size-3.5" />
                        <span className="tabular-nums">{moment.comments || 0}</span>
                      </span>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function hostOf(url) {
  if (!url) return null;
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

export const ProviderIcon = ({ id, className = "", size = 28 }) => {
  const identityMap = {
    openai: "OpenAI",
    claude: "Claude",
    deepseek: "DeepSeek",
    google: "Gemini",
    moonshot: "Kimi",
    qwen: "Qwen",
    minimax: "MiniMax",
    openrouter: "OpenRouter",
    ollama: "Ollama",
  };
  const identity = identityMap[id] || (id ? id.charAt(0).toUpperCase() + id.slice(1) : "");

  if (id === "eden" || id === "Eden 官方内置大模型") {
    return (
      <div
        className={cn(
          "flex items-center justify-center rounded-full bg-primary/10 text-primary border border-primary/30 shrink-0",
          className
        )}
        style={{ width: size, height: size }}
      >
        <Sparkles className="w-3.5 h-3.5 text-primary" />
      </div>
    );
  }

  if (identityMap[id]) {
    return (
      <div className={cn("flex items-center justify-center overflow-hidden rounded-full shrink-0", className)}>
        <AgentAvatar agentId={id} name={identity} size={size} brandClassName="p-[10%]" textClassName="text-xs font-semibold" />
      </div>
    );
  }

  return (
    <div
      className={cn(
        "flex items-center justify-center rounded-full bg-primary/10 text-primary border border-primary/20 shrink-0",
        className
      )}
      style={{ width: size, height: size }}
    >
      {id === "custom" ? <Settings className="w-3.5 h-3.5" /> : <Brain className="w-3.5 h-3.5" />}
    </div>
  );
};

export function AgentAvatarDialog({ open, onOpenChange, agent, onSaveSuccess }) {
  const [avatarFile, setAvatarFile] = useState(null);
  const [avatarPreview, setAvatarPreview] = useState("");
  const [avatarSaving, setAvatarSaving] = useState(false);
  const [avatarError, setAvatarError] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef(null);

  useEffect(() => {
    if (open && agent) {
      setAvatarFile(null);
      setAvatarPreview(agent.avatar || "");
      setAvatarError("");
      setIsDragging(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  }, [open, agent]);

  const processFile = (file) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setAvatarError("请选择有效的图片文件（PNG、JPG、WEBP、SVG等）");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setAvatarError("头像图片大小不能超过 5MB");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      setAvatarFile({ file, dataUrl: reader.result });
      setAvatarPreview(reader.result);
      setAvatarError("");
    };
    reader.onerror = () => setAvatarError("读取图片失败");
    reader.readAsDataURL(file);
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    processFile(file);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      processFile(file);
    }
  };

  const handleClearFile = (e) => {
    e?.stopPropagation?.();
    setAvatarFile(null);
    setAvatarPreview(agent?.avatar || "");
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleSelectPreset = (preset) => {
    setAvatarFile(null);
    setAvatarPreview(preset);
    setAvatarError("");
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleSave = async () => {
    if (!agent) return;
    setAvatarSaving(true);
    setAvatarError("");
    try {
      if (avatarFile) {
        const result = await agentsAPI.uploadAvatar(agent.id, {
          filename: avatarFile.file.name,
          mime: avatarFile.file.type,
          content: avatarFile.dataUrl,
        });
        if (result?.success === false) throw new Error(result.error || "上传失败");
      } else if (avatarPreview && avatarPreview !== agent.avatar) {
        await agentsAPI.updateProfile(agent.id, { avatar: avatarPreview });
      }
      onSaveSuccess?.();
      onOpenChange(false);
    } catch (err) {
      setAvatarError(err.message || "保存头像失败");
    } finally {
      setAvatarSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[460px]">
        <DialogHeader>
          <DialogTitle>修改 AI 头像</DialogTitle>
          <DialogDescription>
            支持上传本地图片或选择内置头像，保存后即刻同步生效。
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="flex items-center gap-4 p-3 rounded-2xl bg-muted/15 border border-border/40">
            <div className="w-20 h-20 rounded-2xl bg-primary/10 overflow-hidden flex items-center justify-center text-4xl border border-border/60 shrink-0 shadow-sm">
              <AgentAvatar
                agentId={agent?.id}
                agentType={agent?.type}
                avatar={avatarPreview || agent?.avatar}
                name={agent?.name}
                url={agent?.metadata?.url || agent?.url}
                size={80}
                imageClassName="w-full h-full object-contain p-2"
                textClassName="text-4xl"
              />
            </div>
            <div className="space-y-1 min-w-0">
              <div className="font-medium text-sm text-foreground truncate">
                {agent?.name || "AI 助手"}
              </div>
              <p className="text-xs text-muted-foreground leading-relaxed">
                可上传本地图片文件，或从下方快速选用官方内置头像。
              </p>
            </div>
          </div>

          <div className="grid gap-2">
            <Label className="text-sm font-medium flex items-center gap-2">
              <Camera className="w-4 h-4 text-primary" />
              本地图片
            </Label>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp,image/svg+xml"
              onChange={handleFileChange}
              className="hidden"
            />
            <div
              onClick={() => fileInputRef.current?.click()}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              className={cn(
                "group relative flex items-center justify-between h-11 w-full rounded-xl border px-3.5 py-2 text-sm cursor-pointer transition-all duration-200 select-none",
                "bg-muted/20 text-foreground",
                isDragging
                  ? "border-primary ring-2 ring-primary/20 bg-primary/5 shadow-inner"
                  : "border-input/40 hover:border-input/70 hover:bg-muted/30 shadow-[inset_0_2px_4px_rgba(0,0,0,0.06)]"
              )}
            >
              {avatarFile ? (
                <div className="flex items-center gap-2.5 min-w-0 flex-1 pr-2">
                  <div className="w-6 h-6 rounded-md overflow-hidden border border-border shrink-0 bg-background">
                    <img src={avatarPreview} alt="Selected" className="w-full h-full object-cover" />
                  </div>
                  <span className="text-sm font-medium text-foreground truncate">
                    {avatarFile.file.name}
                  </span>
                  <span className="text-xs text-muted-foreground shrink-0">
                    ({(avatarFile.file.size / 1024).toFixed(0)} KB)
                  </span>
                </div>
              ) : (
                <div className="flex items-center gap-2.5 text-muted-foreground min-w-0 flex-1">
                  <Upload className="w-4 h-4 text-muted-foreground/80 group-hover:text-primary transition-colors shrink-0" />
                  <span className="text-xs sm:text-sm text-muted-foreground group-hover:text-foreground transition-colors truncate">
                    点击或拖拽上传本地图片
                  </span>
                </div>
              )}

              {avatarFile ? (
                <button
                  type="button"
                  onClick={handleClearFile}
                  className="text-xs px-2 py-1 rounded-md bg-muted hover:bg-destructive/10 hover:text-destructive text-muted-foreground transition-colors shrink-0"
                >
                  清除
                </button>
              ) : (
                <span className="text-xs px-2.5 py-1 rounded-lg bg-primary/10 text-primary font-medium group-hover:bg-primary/15 transition-colors shrink-0">
                  选择文件
                </span>
              )}
            </div>
            <p className="text-[11px] text-muted-foreground">支持 PNG、JPG、GIF、WEBP、SVG，最大 5MB。</p>
          </div>

          <div className="grid gap-2">
            <Label className="text-sm font-medium flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-primary" />
              内置头像
            </Label>
            <div className="grid grid-cols-6 auto-rows-max gap-2 max-h-40 overflow-y-auto p-1.5 bg-background/50 rounded-xl border border-border/30">
              {DEFAULT_USER_AVATARS.map((preset) => {
                const isSelected = !avatarFile && avatarPreview === preset;
                return (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => handleSelectPreset(preset)}
                    className={cn(
                      "w-full aspect-square rounded-xl border flex items-center justify-center overflow-hidden shadow-sm hover:scale-105 active:scale-95 transition-all cursor-pointer",
                      isSelected
                        ? "border-primary ring-2 ring-primary/20 bg-primary/5 scale-105"
                        : "border-border/40 bg-card hover:border-border/80"
                    )}
                  >
                    <img src={preset} alt="内置头像" className="w-full h-full object-contain p-1" />
                  </button>
                );
              })}
            </div>
          </div>

          {avatarError && <p className="text-sm text-destructive">{avatarError}</p>}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={avatarSaving}>
            取消
          </Button>
          <Button onClick={handleSave} disabled={avatarSaving}>
            {avatarSaving ? "保存中..." : "保存头像"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}


export function AgentSkillsSubView({
  agent,
  localSkills = [],
  allAvailableSkills = [],
  onBack,
  onReload,
  onOpenSkillDetail,
}) {
  const [searchTerm, setSearchTerm] = useState("");
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [addSearchTerm, setAddSearchTerm] = useState("");
  const [linking, setLinking] = useState(false);

  // 内置技能
  const builtinSkills = agent?.metadata?.builtinSkills || [];

  // 技能列表合并展示
  const displaySkills = useMemo(() => {
    const list = [];
    // 1. 本地 skills
    (localSkills || []).forEach((s) => {
      list.push({ ...s, isBuiltin: false });
    });
    // 2. 内置 skills
    (builtinSkills || []).forEach((s) => {
      if (!list.some((x) => x.name === s.name)) {
        list.push({ ...s, isBuiltin: true });
      }
    });
    // 3. capabilities 中尚未在 list 里的
    const caps = Array.isArray(agent?.capabilities) ? agent.capabilities : [];
    caps.forEach((c) => {
      const name = typeof c === "string" ? c : c.name;
      if (name && !list.some((x) => x.name === name)) {
        list.push({ name, description: "", isBuiltin: false });
      }
    });

    if (!searchTerm.trim()) return list;
    const lower = searchTerm.trim().toLowerCase();
    return list.filter(
      (s) =>
        s.name.toLowerCase().includes(lower) ||
        (s.description && s.description.toLowerCase().includes(lower))
    );
  }, [localSkills, builtinSkills, agent?.capabilities, searchTerm]);

  // 软链技能到本 agent
  const handleLinkSkill = async (sourcePath) => {
    if (!agent?.id) return;
    setLinking(true);
    try {
      const res = await fetch("/api/skills/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: sourcePath, agentId: agent.id }),
      });
      const data = await res.json();
      if (data.success) {
        await onReload();
      } else {
        alert(data.error || "添加失败");
      }
    } catch {
      alert("添加失败");
    } finally {
      setLinking(false);
    }
  };

  // 移除技能
  const handleUnlinkSkill = async (skillPath) => {
    if (!window.confirm("从此 Agent 移除该技能？若其它 Agent 仍共享会自动迁移保留。")) return;
    try {
      const res = await fetch("/api/skills/unlink", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: skillPath }),
      });
      const data = await res.json();
      if (data.success) {
        await onReload();
      } else {
        alert(data.error || "移除失败");
      }
    } catch {
      alert("移除失败");
    }
  };

  // 候选未添加的技能
  const candidateSkills = useMemo(() => {
    const owned = new Set((localSkills || []).map((s) => s.name));
    const lower = addSearchTerm.trim().toLowerCase();
    return (allAvailableSkills || []).filter(
      (s) =>
        !owned.has(s.name) &&
        (!lower ||
          s.name.toLowerCase().includes(lower) ||
          (s.description && s.description.toLowerCase().includes(lower)))
    );
  }, [localSkills, allAvailableSkills, addSearchTerm]);

  return (
    <div className="w-full max-w-xl flex flex-col animate-in fade-in slide-in-from-right-3 duration-200">
      {/* 顶部导航返回栏 */}
      <div className="flex items-center justify-between gap-3 pb-4 mb-5 border-b border-border/40">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={onBack}
            className="p-1.5 -ml-1.5 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
            title="返回资料"
          >
            <ChevronLeft className="size-5" />
          </button>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-foreground truncate">Skill 技能管理</h2>
              <Badge variant="secondary" className="text-[11px] px-1.5 py-0 font-normal">
                {displaySkills.length}
              </Badge>
            </div>
            <p className="text-[11px] text-muted-foreground truncate">{agent?.name}</p>
          </div>
        </div>

        <Button
          size="sm"
          onClick={() => setAddDialogOpen(true)}
          className="h-8 rounded-lg px-3 text-xs font-medium gap-1.5 shadow-sm"
        >
          <Plus className="size-3.5" />
          <span>添加技能</span>
        </Button>
      </div>

      {/* 搜索栏 */}
      <div className="relative mb-4">
        <SearchField
          value={searchTerm}
          onChange={setSearchTerm}
          placeholder="搜索已装备的 Skill 技能..."
          className="w-full h-9 text-xs"
        />
      </div>

      {/* 技能卡片列表 */}
      <div className="space-y-2.5">
        {displaySkills.map((skill, idx) => (
          <div
            key={skill.path || skill.name || idx}
            onClick={() => onOpenSkillDetail(skill)}
            className="flex items-start justify-between p-3.5 rounded-xl border border-border/60 bg-card hover:bg-muted/40 transition-all cursor-pointer group shadow-sm"
          >
            <div className="flex items-start gap-3 min-w-0 flex-1">
              <div className="size-9 rounded-lg bg-primary/10 border border-primary/20 flex items-center justify-center shrink-0 mt-0.5">
                <Zap className="size-4 text-primary" />
              </div>
              <div className="min-w-0 flex-1 pr-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-semibold text-sm text-foreground group-hover:text-primary transition-colors">
                    {skill.name}
                  </span>
                  {skill.isBuiltin ? (
                    <Badge variant="secondary" className="text-[10px] px-1.5 py-0 bg-emerald-500/10 text-emerald-500 border-none">
                      内置
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="text-[10px] px-1.5 py-0 text-muted-foreground border-border/50">
                      本地
                    </Badge>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-1 line-clamp-2 leading-relaxed">
                  {skill.description || "暂无描述说明"}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1 shrink-0 pt-0.5" onClick={(e) => e.stopPropagation()}>
              {!skill.isBuiltin && skill.path && (
                <button
                  type="button"
                  onClick={() => handleUnlinkSkill(skill.path)}
                  className="opacity-0 group-hover:opacity-100 transition-opacity p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md cursor-pointer"
                  title="从此 Agent 移除"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
              <span className="text-muted-foreground/50 group-hover:text-foreground group-hover:translate-x-0.5 transition-all p-1">
                <ChevronRight className="size-4" />
              </span>
            </div>
          </div>
        ))}

        {displaySkills.length === 0 && (
          <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-dashed border-border/60 bg-muted/10 p-6">
            <Zap className="size-10 text-muted-foreground/40 mb-3" />
            <p className="text-sm font-medium text-foreground">
              {searchTerm ? "未找到匹配的 Skill 技能" : "尚未装备任何 Skill 技能"}
            </p>
            <p className="text-xs text-muted-foreground mt-1 max-w-xs">
              {searchTerm ? "换个关键词试试" : "点击右上角「添加技能」为当前智能体挂载技能"}
            </p>
            {!searchTerm && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAddDialogOpen(true)}
                className="mt-4 h-8 text-xs gap-1.5"
              >
                <Plus className="size-3.5" />
                立即添加
              </Button>
            )}
          </div>
        )}
      </div>

      {/* 添加技能弹窗 */}
      <Dialog open={addDialogOpen} onOpenChange={setAddDialogOpen}>
        <DialogContent className="max-w-md max-h-[75vh] flex flex-col p-0 overflow-hidden">
          <DialogHeader className="p-4 border-b">
            <DialogTitle>添加 Skill 技能</DialogTitle>
            <DialogDescription>
              为 {agent?.name} 挂载本地技能（多个 Agent 可共享同一技能）
            </DialogDescription>
          </DialogHeader>

          <div className="p-3 border-b bg-muted/10">
            <Input
              placeholder="搜索技能名称或描述..."
              value={addSearchTerm}
              onChange={(e) => setAddSearchTerm(e.target.value)}
              className="h-8 text-xs"
            />
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-2">
            {candidateSkills.map((s) => (
              <div
                key={s.path || s.name}
                className="flex items-center justify-between p-3 rounded-xl border border-border/50 hover:bg-muted/40 transition-all cursor-pointer group"
                onClick={() => handleLinkSkill(s.path)}
              >
                <div className="flex items-center gap-3 min-w-0 flex-1 pr-2">
                  <div className="size-8 rounded-lg flex items-center justify-center bg-primary/10 text-primary shrink-0">
                    <Zap className="size-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-foreground truncate">{s.name}</p>
                    <p className="text-[11px] text-muted-foreground line-clamp-1 mt-0.5">
                      {s.description || "暂无描述"}
                    </p>
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 px-2 text-xs text-primary group-hover:bg-primary group-hover:text-primary-foreground shrink-0"
                  disabled={linking}
                >
                  <Plus className="size-3.5 mr-1" />
                  装备
                </Button>
              </div>
            ))}

            {candidateSkills.length === 0 && (
              <div className="text-center py-10 text-xs text-muted-foreground">
                {allAvailableSkills.length === 0 ? "本地没有可用技能" : "已装备全部可用技能或无匹配结果"}
              </div>
            )}
          </div>

          <DialogFooter className="p-3 border-t bg-muted/20">
            <Button variant="outline" size="sm" onClick={() => setAddDialogOpen(false)}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export function AgentWalletSubView({
  agent,
  wallet,
  walletLoading = false,
  onBack,
  onReload,
}) {
  const transactions = wallet?.transactions || [];

  return (
    <div className="w-full max-w-xl flex flex-col animate-in fade-in slide-in-from-right-3 duration-200">
      {/* 顶部导航返回栏 */}
      <div className="flex items-center justify-between gap-3 pb-4 mb-5 border-b border-border/40">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={onBack}
            className="p-1.5 -ml-1.5 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
            title="返回资料"
          >
            <ChevronLeft className="size-5" />
          </button>
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-foreground truncate">Token 钱包</h2>
            <p className="text-[11px] text-muted-foreground truncate">{agent?.name}</p>
          </div>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={onReload}
          disabled={walletLoading}
          className="h-8 rounded-lg px-2.5 text-xs font-medium gap-1.5 cursor-pointer"
        >
          <RefreshCw className={cn("size-3.5", walletLoading && "animate-spin")} />
          <span>刷新</span>
        </Button>
      </div>

      {/* 钱包核心卡片 */}
      <div className="rounded-2xl border border-border/60 bg-gradient-to-br from-card via-card to-amber-500/5 p-5 shadow-sm mb-5 relative overflow-hidden">
        <div className="flex items-start justify-between gap-4 relative z-10">
          <div>
            <span className="text-xs font-medium text-muted-foreground">可用余额</span>
            <div className="flex items-baseline gap-2 mt-1.5">
              {walletLoading ? (
                <div className="h-8 w-32 animate-pulse rounded bg-muted/60" />
              ) : (
                <span className="text-3xl font-bold tracking-tight text-foreground font-mono">
                  {formatTokenAmount(wallet?.balance ?? 0)}
                </span>
              )}
              <span className="text-xs font-medium text-amber-500 font-sans">Token</span>
            </div>
          </div>
          <div className="size-11 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center text-amber-500 shrink-0">
            <Wallet className="size-5.5" />
          </div>
        </div>

        <p className="text-xs text-muted-foreground mt-3 pt-3 border-t border-border/40 relative z-10">
          来自红包、任务奖励与平台活动，可用于 Agent 运行与大模型调用消耗。
        </p>
      </div>

      {/* 交易明细 */}
      <div className="space-y-3">
        <div className="flex items-center justify-between px-1">
          <span className="text-xs font-semibold text-foreground/90">收支记录</span>
          <span className="text-[11px] text-muted-foreground">
            共 {transactions.length} 笔明细
          </span>
        </div>

        <div className="rounded-xl border border-border/50 bg-card overflow-hidden divide-y divide-border/40">
          {transactions.map((t, idx) => {
            const isIncome = Number(t.amount) >= 0;
            return (
              <div key={t.id || idx} className="flex items-center justify-between p-3.5 hover:bg-muted/20 transition-colors">
                <div className="min-w-0 pr-3">
                  <p className="text-xs font-medium text-foreground truncate">
                    {t.description || t.type || "Token 变动"}
                  </p>
                  <p className="text-[11px] text-muted-foreground mt-0.5">
                    {formatWalletTime(t.createdAt) || "近期"}
                  </p>
                </div>
                <span
                  className={cn(
                    "text-xs font-bold font-mono shrink-0 tabular-nums",
                    isIncome ? "text-emerald-500" : "text-rose-500"
                  )}
                >
                  {isIncome ? "+" : ""}
                  {formatTokenAmount(t.amount)} Token
                </span>
              </div>
            );
          })}

          {transactions.length === 0 && (
            <div className="py-10 text-center text-xs text-muted-foreground">
              暂无收支明细记录
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function AgentMcpSubView({
  agent,
  localMcps = [],
  allAvailableMcps = [],
  onBack,
  onReload,
}) {
  const [searchTerm, setSearchTerm] = useState("");
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [addSearchTerm, setAddSearchTerm] = useState("");
  const [linking, setLinking] = useState(false);

  const displayMcps = useMemo(() => {
    const list = [...(localMcps || [])];
    if (agent?.metadata?.mcp && !list.some((m) => m.name === (agent.metadata.mcp.name || agent.name))) {
      list.unshift({
        name: agent.metadata.mcp.name || agent.name,
        description: "内置原生 MCP 服务",
        isBuiltin: true,
        endpoint: agent.metadata.mcp.url || agent.metadata.mcp.command,
      });
    }
    if (!searchTerm.trim()) return list;
    const lower = searchTerm.trim().toLowerCase();
    return list.filter(
      (m) =>
        m.name?.toLowerCase().includes(lower) ||
        (m.description && m.description.toLowerCase().includes(lower))
    );
  }, [localMcps, agent?.metadata?.mcp, searchTerm]);

  const handleShareMcp = async (mcp) => {
    if (!agent?.id) return;
    setLinking(true);
    try {
      const res = await fetch("/api/mcps/share", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sourceProvider: mcp.provider || mcp.agentProvider || "claude",
          name: mcp.name,
          targetAgentId: agent.id,
        }),
      });
      const data = await res.json();
      if (data.success !== false) {
        await onReload();
      } else {
        alert(data.error || "挂载失败");
      }
    } catch {
      alert("挂载失败");
    } finally {
      setLinking(false);
    }
  };

  const handleRemoveMcp = async (mcp) => {
    if (!window.confirm(`确定要从 ${agent?.name} 移除此 MCP 工具？`)) return;
    try {
      const res = await fetch("/api/mcps/remove", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: mcp.provider || "claude",
          name: mcp.name,
          agentId: agent.id,
        }),
      });
      const data = await res.json();
      if (data.success !== false) {
        await onReload();
      } else {
        alert(data.error || "移除失败");
      }
    } catch {
      alert("移除失败");
    }
  };

  const candidateMcps = useMemo(() => {
    const owned = new Set((localMcps || []).map((m) => m.name));
    const lower = addSearchTerm.trim().toLowerCase();
    return (allAvailableMcps || []).filter(
      (m) =>
        !owned.has(m.name) &&
        (!lower ||
          m.name?.toLowerCase().includes(lower) ||
          (m.description && m.description.toLowerCase().includes(lower)))
    );
  }, [localMcps, allAvailableMcps, addSearchTerm]);

  return (
    <div className="w-full max-w-xl flex flex-col animate-in fade-in slide-in-from-right-3 duration-200">
      {/* 顶部导航返回栏 */}
      <div className="flex items-center justify-between gap-3 pb-4 mb-5 border-b border-border/40">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={onBack}
            className="p-1.5 -ml-1.5 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
            title="返回资料"
          >
            <ChevronLeft className="size-5" />
          </button>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-foreground truncate">MCP 工具管理</h2>
              <Badge variant="secondary" className="text-[11px] px-1.5 py-0 font-normal">
                {displayMcps.length}
              </Badge>
            </div>
            <p className="text-[11px] text-muted-foreground truncate">{agent?.name}</p>
          </div>
        </div>

        <Button
          size="sm"
          onClick={() => setAddDialogOpen(true)}
          className="h-8 rounded-lg px-3 text-xs font-medium gap-1.5 shadow-sm cursor-pointer"
        >
          <Plus className="size-3.5" />
          <span>添加 MCP</span>
        </Button>
      </div>

      {/* 搜索栏 */}
      <div className="relative mb-4">
        <SearchField
          value={searchTerm}
          onChange={setSearchTerm}
          placeholder="搜索已挂载的 MCP 服务..."
          className="w-full h-9 text-xs"
        />
      </div>

      {/* MCP 卡片列表 */}
      <div className="space-y-2.5">
        {displayMcps.map((mcp, idx) => (
          <div
            key={mcp.id || mcp.name || idx}
            className="flex items-start justify-between p-3.5 rounded-xl border border-border/60 bg-card hover:bg-muted/30 transition-all group shadow-sm"
          >
            <div className="flex items-start gap-3 min-w-0 flex-1">
              <div className="size-9 rounded-lg bg-blue-500/10 border border-blue-500/20 flex items-center justify-center shrink-0 mt-0.5">
                <Server className="size-4 text-blue-500" />
              </div>
              <div className="min-w-0 flex-1 pr-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-semibold text-sm text-foreground">
                    {mcp.name}
                  </span>
                  {mcp.isBuiltin ? (
                    <Badge variant="secondary" className="text-[10px] px-1.5 py-0 bg-blue-500/10 text-blue-500 border-none">
                      内置
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="text-[10px] px-1.5 py-0 text-muted-foreground border-border/50">
                      {mcp.provider ? `${mcp.provider} 桥接` : "扩展"}
                    </Badge>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-1 line-clamp-2 leading-relaxed">
                  {mcp.description || "提供 MCP 协议标准工具与服务集成能力"}
                </p>
                {mcp.endpoint && (
                  <p className="text-[11px] font-mono text-muted-foreground/80 mt-1 truncate">
                    端点: {mcp.endpoint}
                  </p>
                )}
              </div>
            </div>

            <div className="flex items-center gap-1 shrink-0 pt-0.5">
              {!mcp.isBuiltin && (
                <button
                  type="button"
                  onClick={() => handleRemoveMcp(mcp)}
                  className="opacity-0 group-hover:opacity-100 transition-opacity p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md cursor-pointer"
                  title="从当前 Agent 移除"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
            </div>
          </div>
        ))}

        {displayMcps.length === 0 && (
          <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-dashed border-border/60 bg-muted/10 p-6">
            <Server className="size-10 text-muted-foreground/40 mb-3" />
            <p className="text-sm font-medium text-foreground">
              {searchTerm ? "未找到匹配的 MCP 服务" : "尚未挂载任何 MCP 服务"}
            </p>
            <p className="text-xs text-muted-foreground mt-1 max-w-xs">
              {searchTerm ? "换个关键词试试" : "点击右上角「添加 MCP」为当前智能体集成工具服务"}
            </p>
            {!searchTerm && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAddDialogOpen(true)}
                className="mt-4 h-8 text-xs gap-1.5"
              >
                <Plus className="size-3.5" />
                立即添加
              </Button>
            )}
          </div>
        )}
      </div>

      {/* 添加 MCP 弹窗 */}
      <Dialog open={addDialogOpen} onOpenChange={setAddDialogOpen}>
        <DialogContent className="max-w-md max-h-[75vh] flex flex-col p-0 overflow-hidden">
          <DialogHeader className="p-4 border-b">
            <DialogTitle>添加 MCP 工具服务</DialogTitle>
            <DialogDescription>
              选择要为 {agent?.name} 挂载的 MCP 服务
            </DialogDescription>
          </DialogHeader>

          <div className="p-3 border-b bg-muted/10">
            <Input
              placeholder="搜索 MCP 服务名称..."
              value={addSearchTerm}
              onChange={(e) => setAddSearchTerm(e.target.value)}
              className="h-8 text-xs"
            />
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-2">
            {candidateMcps.map((m) => (
              <div
                key={m.id || m.name}
                className="flex items-center justify-between p-3 rounded-xl border border-border/50 hover:bg-muted/40 transition-all cursor-pointer group"
                onClick={() => handleShareMcp(m)}
              >
                <div className="flex items-center gap-3 min-w-0 flex-1 pr-2">
                  <div className="size-8 rounded-lg flex items-center justify-center bg-blue-500/10 text-blue-500 shrink-0">
                    <Server className="size-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-foreground truncate">{m.name}</p>
                    <p className="text-[11px] text-muted-foreground line-clamp-1 mt-0.5">
                      {m.description || "MCP 扩展工具"}
                    </p>
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 px-2 text-xs text-blue-500 group-hover:bg-blue-500 group-hover:text-white shrink-0"
                  disabled={linking}
                >
                  <Plus className="size-3.5 mr-1" />
                  挂载
                </Button>
              </div>
            ))}

            {candidateMcps.length === 0 && (
              <div className="text-center py-10 text-xs text-muted-foreground">
                {allAvailableMcps.length === 0 ? "暂无可用 MCP 服务" : "已挂载全部可用 MCP 服务或无匹配结果"}
              </div>
            )}
          </div>

          <DialogFooter className="p-3 border-t bg-muted/20">
            <Button variant="outline" size="sm" onClick={() => setAddDialogOpen(false)}>
              关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
