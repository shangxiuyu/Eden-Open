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

export function MobileRoleRow({ agent, navigate }) {
  return (
    <div
      className="flex items-center gap-3 p-3 active:bg-accent/50 transition-colors cursor-pointer"
      onClick={() => navigate(`/agents?id=${encodeURIComponent(agent.id)}`)}
    >
      <div className="h-10 w-10 rounded-lg bg-primary/10 overflow-hidden flex items-center justify-center text-xl flex-shrink-0">
        <AgentAvatar
          agentId={agent.id}
          agentType={agent.type}
          avatar={agent.avatar}
          name={agent.name}
          url={agent.metadata?.url || agent.url}
          size={40}
          imageClassName="w-full h-full object-contain p-1"
          textClassName="text-xl"
        />
      </div>
      <div className="flex-1 min-w-0">
        <h3 className="font-semibold text-[14px] truncate">{agent.name}</h3>
        <p className="text-[12px] text-muted-foreground truncate">
          {agent.role} · {resolveAgentDisplayModel(agent)}
        </p>
      </div>
    </div>
  );
}

// 卡片底部的「接入方式」标签，映射为 本地模式 与 云端模式
export const AGENT_KIND_MAP = {
  local: { label: "本地模式", shortLabel: "本地", className: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  cloud: { label: "云端模式", shortLabel: "云端", className: "bg-sky-500/10 text-sky-600 dark:text-sky-400" },
};

export function getAgentKind(category, type) {
  if (category === "local") return AGENT_KIND_MAP.local;
  if (category === "cloud" || category === "web") return AGENT_KIND_MAP.cloud;
  const t = String(type || "").toLowerCase();
  if (t === "web" || t === "llm" || t === "mcp" || t === "cloud") return AGENT_KIND_MAP.cloud;
  return AGENT_KIND_MAP.local;
}

export const RoleCard = memo(function RoleCard({ agent, navigate, onDelete, onChat }) {
  const [isInstalling, setIsInstalling] = useState(false);

  const handleInstall = async (e) => {
    e.stopPropagation();
    setIsInstalling(true);
    try {
      const res = await agentsAPI.install(agent.id);
      // Backend reports failures as { success: false, error } with HTTP 200.
      if (res && res.success === false) {
        alert(`安装失败：${res.error || "未知错误"}`);
        return;
      }
      window.dispatchEvent(new CustomEvent('refresh-agents-list'));
      // CLI installed != usable: most CLIs still need a login or API key.
      // Binding an Eden provider config (custom base URL supported) skips that.
      if (
        confirm(
          `${agent.name} 安装成功！\n\n是否现在绑定模型供应商（API Key / 中转站）？绑定后无需 CLI 登录即可使用。`
        )
      ) {
        navigate(`/agents?id=${encodeURIComponent(agent.id)}`);
      }
    } catch (err) {
      console.error("Failed to install agent:", err);
      alert(`安装失败: ${err.message}`);
    } finally {
      setIsInstalling(false);
    }
  };

  const protectedIds = ["universal", "orchestrator", "researcher", "writer", "coder", "settlement"];
  const isProtected = protectedIds.includes(agent.id);

  const getStatusDotColor = () => {
    if (agent.status === "not_installed" || agent.status === "unconfigured") return "bg-amber-500";
    if (agent.status === "stopped") return "bg-emerald-500";
    return "bg-emerald-500";
  };

  const getStatusLabel = () => {
    if (agent.status === "not_installed") return "待激活";
    if (agent.status === "unconfigured") return "待配置/登录";
    if (agent.status === "stopped") return "就绪";
    return "运行中";
  };

  return (
    <Card
      className="group relative flex h-full min-h-[168px] cursor-pointer flex-col overflow-hidden rounded-xl border border-border/70 bg-card shadow-none transition-all duration-200 hover:border-primary/45 hover:bg-primary/[0.025] hover:shadow-md hover:shadow-primary/5 active:scale-[0.995]"
      onClick={() => navigate(`/agents?id=${encodeURIComponent(agent.id)}`)}
    >
      <CardHeader className="p-4 pb-2.5">
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-3 min-w-0">
            <div className="relative">
              <div className="size-10 rounded-lg overflow-hidden flex items-center justify-center bg-primary/[0.06] shrink-0 select-none">
                <AgentAvatar
                  agentId={agent.id}
                  agentType={agent.type}
                  avatar={agent.avatar}
                  name={agent.name}
                  url={agent.metadata?.url || agent.url}
                  size={40}
                  imageClassName="w-full h-full object-contain p-1"
                  textClassName="text-xl"
                />
              </div>
              <div className={`absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full ring-2 ring-card ${getStatusDotColor()}`} />
            </div>
            <div className="flex-1 min-w-0">
              <CardTitle className="truncate text-sm font-medium text-foreground transition-colors group-hover:text-primary">{agent.name}</CardTitle>
              <p className="mt-1 truncate text-[11px] text-muted-foreground">
                {agent.role} · {resolveAgentDisplayModel(agent)}
              </p>
            </div>
          </div>
        </div>
        <p className="mt-3 line-clamp-2 min-h-8 text-xs leading-4 text-muted-foreground">
          {agent.specialty || "暂无描述信息"}
        </p>
      </CardHeader>

      <CardContent className="mt-auto p-4 pt-2.5">
        <div className="flex min-h-8 items-center justify-between gap-3 border-t border-border/60 pt-2.5">
          {(() => {
            const kind = getAgentKind(agent.category, agent.type);
            return (
              <div className="flex min-w-0 items-center gap-2 text-[11px] text-muted-foreground">
                <div className="flex items-center gap-1.5">
                  <span className={`size-1.5 rounded-full ${getStatusDotColor()}`} />
                  <span>{getStatusLabel()}</span>
                </div>
                <span className="text-border/80">·</span>
                <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-primary/10 text-primary/90 border border-primary/15 tracking-tight">
                  {kind.label}
                </span>
              </div>
            );
          })()}

          {agent.status === "not_installed" ? (
            <Button
              size="sm"
              className="h-8 rounded-md px-2.5 text-xs font-medium gap-1.5"
              onClick={handleInstall}
              disabled={isInstalling}
            >
              <Sparkles className={`w-3.5 h-3.5 ${isInstalling ? "animate-spin" : ""}`} />
              {isInstalling ? "正在激活..." : "一键激活"}
            </Button>
          ) : (
            <div className="flex items-center gap-0.5 text-muted-foreground opacity-70 transition-opacity group-hover:opacity-100">
              {onChat && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="size-7 rounded-md hover:bg-primary/10 hover:text-primary"
                  onClick={(e) => {
                    e.stopPropagation();
                    onChat(agent.id);
                  }}
                  title="立即对话"
                  aria-label={`与 ${agent.name} 对话`}
                >
                  <MessageSquare className="size-3.5" />
                </Button>
              )}
              <Button
                size="icon"
                variant="ghost"
                className="size-7 rounded-md hover:bg-muted hover:text-foreground"
                onClick={(e) => { e.stopPropagation(); navigate(`/agents?id=${encodeURIComponent(agent.id)}`); }}
                title="设置"
                aria-label={`设置 ${agent.name}`}
              >
                <Settings className="size-3.5" />
              </Button>
              {!isProtected && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="size-7 rounded-md hover:bg-destructive/10 hover:text-destructive"
                  onClick={(e) => { e.stopPropagation(); onDelete(agent); }}
                  title="删除"
                  aria-label={`删除 ${agent.name}`}
                >
                  <Trash2 className="size-3.5" />
                </Button>
              )}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
});

export function StatItem({ icon: Icon, label, value }) {
  return (
    <div className="flex flex-col items-center gap-1 p-2 rounded-xl bg-muted/50">
      <Icon className="w-4 h-4 text-muted-foreground" />
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-sm font-semibold truncate w-full text-center" title={String(value)}>
        {value}
      </span>
    </div>
  );
}
