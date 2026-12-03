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
  Download,
  ExternalLink,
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


const tokenNumberFormatter = new Intl.NumberFormat("zh-CN");
export function formatTokenAmount(value) {
  return tokenNumberFormatter.format(Number(value) || 0);
}

const walletTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatWalletTime(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : walletTimeFormatter.format(date);
}

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
export const debugLog = (...args) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

export const MAX_AGENTS = 50;

export const ALPHABET = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "#"];

export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined") return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);

  return matches;
}

export const ZH_PINYIN_BOUNDARIES = [
  { letter: "A", char: "啊" },
  { letter: "B", char: "芭" },
  { letter: "C", char: "擦" },
  { letter: "D", char: "搭" },
  { letter: "E", char: "蛾" },
  { letter: "F", char: "发" },
  { letter: "G", char: "噶" },
  { letter: "H", char: "哈" },
  { letter: "J", char: "击" },
  { letter: "K", char: "喀" },
  { letter: "L", char: "垃" },
  { letter: "M", char: "妈" },
  { letter: "N", char: "拿" },
  { letter: "O", char: "哦" },
  { letter: "P", char: "啪" },
  { letter: "Q", char: "期" },
  { letter: "R", char: "然" },
  { letter: "S", char: "撒" },
  { letter: "T", char: "塌" },
  { letter: "W", char: "挖" },
  { letter: "X", char: "昔" },
  { letter: "Y", char: "压" },
  { letter: "Z", char: "匝" },
];

export function getFirstLetter(name) {
  if (!name || typeof name !== "string") return "#";
  const trimmed = name.trim();
  const first = trimmed.charAt(0);
  if (!first) return "#";
  if (/[a-zA-Z]/.test(first)) {
    return first.toUpperCase();
  }
  if (/[\u4e00-\u9fa5]/.test(first)) {
    for (let i = ZH_PINYIN_BOUNDARIES.length - 1; i >= 0; i--) {
      if (first.localeCompare(ZH_PINYIN_BOUNDARIES[i].char, "zh-Hans-CN-u-co-pinyin") >= 0) {
        return ZH_PINYIN_BOUNDARIES[i].letter;
      }
    }
  }
  return "#";
}

export function normalizeSkillCatalog(skills = []) {
  const byName = new Map();
  skills.forEach((skill) => {
    const name = String(skill?.name || "").trim();
    if (!name) return;
    const prev = byName.get(name);
    const next = {
      ...skill,
      name,
      description: skill.description || "",
      path: skill.path || "",
      provider: skill.provider || "",
      source: skill.source || "",
      agentLabel: skill.agentLabel || "",
    };
    if (!prev) {
      byName.set(name, { ...next, locations: next.path ? [next.path] : [] });
      return;
    }
    byName.set(name, {
      ...prev,
      description: prev.description || next.description,
      provider: prev.provider || next.provider,
      source: prev.source || next.source,
      agentLabel: prev.agentLabel || next.agentLabel,
      locations: [...(prev.locations || []), ...(next.path ? [next.path] : [])],
    });
  });
  return Array.from(byName.values()).sort((a, b) => a.name.localeCompare(b.name));
}

export function SkillSelector({ skills = [], selected = [], onToggle, onToggleRecord, isLoading = false, error = "", onRefresh, showLabel = true, flat = false }) {
  const [query, setQuery] = useState("");
  const normalizedSkills = useMemo(() => normalizeSkillCatalog(skills), [skills]);
  const filteredSkills = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return normalizedSkills;
    return normalizedSkills.filter((skill) => {
      const haystack = [
        skill.name,
        skill.description,
        skill.provider,
        skill.source,
        skill.agentLabel,
        skill.path,
        ...(skill.locations || []),
      ].join(" ").toLowerCase();
      return haystack.includes(keyword);
    });
  }, [normalizedSkills, query]);

  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between gap-3">
        {showLabel && <Label>Skill</Label>}
        <span className={`text-[11px] text-muted-foreground ${showLabel ? "" : "ml-auto"}`}>
          已选 {selected.length} / 本地 {normalizedSkills.length}
        </span>
      </div>
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className={cn("pl-9", flat && "bg-background")}
            placeholder="搜索 skill 名称、描述、来源或路径"
          />
        </div>
        {onRefresh && (
          <Button type="button" variant="outline" size="sm" onClick={onRefresh} disabled={isLoading}>
            {isLoading ? "扫描中" : "刷新"}
          </Button>
        )}
      </div>
      <div className="max-h-52 space-y-2 overflow-y-auto rounded-lg border border-border/60 p-2">
        {isLoading ? (
          <div className="px-2 py-3 text-xs text-muted-foreground">正在扫描本地 Skill...</div>
        ) : error ? (
          <div className="px-2 py-3 text-xs text-destructive">{error}</div>
        ) : filteredSkills.length > 0 ? (
          filteredSkills.map((skill) => {
            const isSelected = selected.includes(skill.name);
            return (
              <button
                key={skill.name}
                type="button"
                onClick={() => onToggleRecord ? onToggleRecord(skill) : onToggle(skill.name)}
                className={`w-full rounded-md border px-3 py-2 text-left text-sm transition-colors ${isSelected
                  ? "border-primary bg-primary/10 text-primary"
                  : "border-transparent bg-muted/30 hover:bg-muted/50"
                  }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="font-medium truncate">{skill.name}</div>
                  {(skill.source || skill.provider) && (
                    <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[10px] text-muted-foreground">
                      {[skill.source, skill.provider].filter(Boolean).join(" · ")}
                    </span>
                  )}
                </div>
                {skill.description && (
                  <div className="line-clamp-1 text-xs text-muted-foreground">
                    {skill.description}
                  </div>
                )}
                {(skill.agentLabel || skill.path) && (
                  <div className="mt-1 line-clamp-1 text-[10px] text-muted-foreground/80">
                    {skill.agentLabel ? `${skill.agentLabel} · ` : ""}{skill.path}
                  </div>
                )}
              </button>
            );
          })
        ) : (
          <div className="px-2 py-3 text-xs text-muted-foreground">
            {normalizedSkills.length === 0 ? "暂无可用 Skill" : "没有匹配的 Skill"}
          </div>
        )}
      </div>
      <p className="text-[10px] text-muted-foreground">
        选中的 Skill 会在创建时装备给该 Agent，可通过名称、描述、来源或路径筛选。
      </p>
    </div>
  );
}

export function FormSection({ title, description, children }) {
  return (
    <section className="space-y-3 rounded-lg border border-border/60 bg-muted/10 p-3">
      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        {description && <p className="mt-1 text-xs text-muted-foreground">{description}</p>}
      </div>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

export function normalizeWebAgentForDisplay(agent) {
  const url = agent?.metadata?.url || agent?.url || "";
  if (!url) return agent;

  try {
    const host = new URL(url).hostname.toLowerCase();
    const fallbackName = host.replace(/^www\./, "");
    const knownWebSites = {
      "work.trae.ai": {
        name: "TRAE",
        avatar: "https://work.trae.ai/favicon.ico",
      },
      "aily.feishu.cn": {
        name: "Aily",
        avatar: "https://aily.feishu.cn/favicon.ico",
      },
      "xyq.jianying.com": {
        name: "小云雀",
        avatar: "https://p26-piu.byteimg.com/tos-cn-i-8jisjyls3a/6c764ca8350d46218d462fe23ea42072~tplv-8jisjyls3a-3:0:0:q75.png",
      },
      "xiaoyunque.jianying.com": {
        name: "小云雀",
        avatar: "https://p26-piu.byteimg.com/tos-cn-i-8jisjyls3a/6c764ca8350d46218d462fe23ea42072~tplv-8jisjyls3a-3:0:0:q75.png",
      },
      "notebook.google.com": {
        name: "NotebookLM",
        avatar: "https://www.gstatic.com/tailwind/_/static/branding/v6/light_mode/favicon/apple-touch-icon.png",
      },
      "notebooklm.google.com": {
        name: "NotebookLM",
        avatar: "https://www.gstatic.com/tailwind/_/static/branding/v6/light_mode/favicon/apple-touch-icon.png",
      },
    };
    const known = knownWebSites[host];
    if (!known) return agent;

    const generatedFavicon = typeof agent.avatar === "string" && agent.avatar.includes("google.com/s2/favicons");
    const name = !agent.name || agent.name === "自定义 Web Agent" || agent.name === fallbackName
      ? known.name
      : agent.name;
    const avatar = !agent.avatar || agent.avatar === "🌐" || agent.avatar.endsWith("/favicon.ico") || generatedFavicon
      ? known.avatar
      : agent.avatar;
    return { ...agent, name, avatar };
  } catch {
    return agent;
  }

  return agent;
}

export function agentModelLabel(agent) {
  const metadata = agent?.metadata || {};
  if (metadata.model) return metadata.model;
  if (metadata.localModel) return metadata.localModel;
  if (agent?.category === "local") return "本地 CLI";
  if (agent?.category === "web" || agent?.type === "web") return "Web AI";
  return "Agent";
}

export function BuiltinAvatar({ agentId, agentType, avatar, name, url }) {
  return (
    <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-muted text-lg">
      <AgentAvatar
        agentId={agentId}
        agentType={agentType}
        avatar={avatar}
        name={name}
        url={url}
        size={36}
        imageClassName="h-full w-full object-contain"
      />
    </div>
  );
}

export const DEFAULT_CHATBOTS = [
  { name: "DeepSeek", url: "https://chat.deepseek.com", description: "DeepSeek 官方网页版，国产开源推理模型，思维链全程可见+代码数学能力突出，成本极低" },
  { name: "ChatGPT", url: "https://chatgpt.com", description: "OpenAI 官方网页版，插件/GPTs 生态最成熟，联网搜索与多模态能力最全面" },
  { name: "Claude", url: "https://claude.ai/new", description: "Anthropic 官方网页版，独家 Artifacts 可视化面板+超强代码/长文写作能力，业界公认最会写代码的对话模型" },
  { name: "Gemini", url: "https://gemini.google.com/app", description: "Google 官方网页版，原生打通搜索/Gmail/Workspace/YouTube，实时联网信息最新最全" },
  { name: "通义千问", url: "https://tongyi.aliyun.com/qianwen/", description: "阿里官方网页版，打通淘宝/钉钉/高德生态，电商选品与企业办公场景知识是独有优势" },
  { name: "Kimi", url: "https://kimi.moonshot.cn/", description: "月之暗面官方网页版，独家 200 万字超长上下文，一次性啃完整本书/长合同是它的招牌能力" },
  { name: "豆包", "url": "https://www.doubao.com/chat/", description: "字节官方网页版，打通抖音内容生态+语音实时对话体验最流畅，C 端产品打磨最细" },
  { name: "元宝", url: "https://yuanbao.tencent.com/", description: "腾讯官方网页版，独家打通微信生态——能读公众号文章、搜微信内容，这是其他 AI 都做不到的" },
  { name: "小红书点点", url: "https://www.xiaohongshu.com/ai_chat", description: "小红书官方网页版，打通海量生活笔记与真实经验，专注旅游攻略、美食穿搭与生活决策搜索" },
  { name: "什么值得买·海纳", url: "https://ai.zhidemai.com/haina", avatar: "/avatars/smzdm.png", description: "什么值得买官方 AI 消费助手（海纳 Agent），基于全网消费大模型与消费数据，专注好价搜索、商品对比与选购决策" },
  { name: "OpenMAIC", url: "https://open.maic.chat/", avatar: "/avatars/openmaic.png", description: "清华 OpenMAIC 开源多智能体交互课堂，上传教材或输入主题即可生成多智能体沉浸式互动教学体验" },
];

/**
 * Eden 官方支持的内置与精选 Agent 目录（支持按名称/ID像添加联系人一样搜索并添加）
 */
export function BuiltinCatalog({ onSelectAgent, searchQuery = "" }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyKey, setBusyKey] = useState("");
  const [installingKey, setInstallingKey] = useState("");
  const [installProgress, setInstallProgress] = useState({});
  const [hintKey, setHintKey] = useState("");

  const load = async () => {
    setError("");
    try {
      setItems(await agentsAPI.listBuiltins());
    } catch (e) {
      setError(e.message || "加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const handleConnect = async (item) => {
    const currentCount = (useEdenStore.getState().agents || []).filter(isVisibleAgent).length;
    if (currentCount >= MAX_AGENTS) {
      setError(`Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`);
      return;
    }
    setBusyKey(item.key);
    setError(""); setNotice("");
    try {
      const res = await agentsAPI.connectBuiltin(item.key);
      await load();
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      setNotice(res.message || `「${item.name}」添加成功！已加入日常智能体列表。`);
    } catch (e) {
      setError(e.message || "添加失败");
    } finally {
      setBusyKey("");
    }
  };

  const handleOpenDownload = (item) => {
    const url = item.install?.downloadUrl;
    if (!url) return;
    setError("");
    window.open(url, "_blank", "noopener,noreferrer");
    setNotice(`已打开「${item.name}」官方下载页，安装客户端后点击「重新检测」即可添加使用。`);
  };

  const handleInstall = async (item) => {
    setInstallingKey(item.key);
    setError(""); setNotice("");
    setInstallProgress(prev => ({
      ...prev,
      [item.key]: { percent: 10, stageText: `正在准备 ${item.name} 安装环境...`, status: "installing" }
    }));

    let pollTimer = setInterval(async () => {
      try {
        const prog = await agentsAPI.getInstallProgress(item.key);
        if (prog && prog.percent > 0) {
          setInstallProgress(prev => {
            const cur = prev[item.key]?.percent || 0;
            return {
              ...prev,
              [item.key]: {
                percent: Math.max(cur, prog.percent),
                stageText: prog.stageText || "正在安装中...",
                status: prog.status || "installing",
              }
            };
          });
        } else {
          setInstallProgress(prev => {
            const cur = prev[item.key]?.percent || 10;
            if (cur < 92) {
              const step = cur < 40 ? 3 : (cur < 70 ? 2 : 1);
              return {
                ...prev,
                [item.key]: {
                  percent: cur + step,
                  stageText: prev[item.key]?.stageText || "正在部署依赖...",
                  status: "installing",
                }
              };
            }
            return prev;
          });
        }
      } catch (_) { }
    }, 350);

    try {
      const res = await agentsAPI.installBuiltin(item.key);
      clearInterval(pollTimer);
      setInstallProgress(prev => ({
        ...prev,
        [item.key]: { percent: 100, stageText: "安装完成！已成功连接上线", status: "success" }
      }));
      await load();
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      setNotice(res.message || `${item.name} 安装成功！已加入列表。`);
      setTimeout(() => {
        setInstallingKey("");
        setInstallProgress(prev => {
          const next = { ...prev };
          delete next[item.key];
          return next;
        });
      }, 1600);
    } catch (e) {
      clearInterval(pollTimer);
      setInstallProgress(prev => ({
        ...prev,
        [item.key]: { percent: 0, stageText: `安装未完成: ${e.message || "未知错误"}`, status: "failed" }
      }));
      setError(e.message || "安装失败");
      setTimeout(() => {
        setInstallingKey("");
        setInstallProgress(prev => {
          const next = { ...prev };
          delete next[item.key];
          return next;
        });
      }, 3500);
    }
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-12 text-xs text-muted-foreground gap-2">
        <Loader2 className="size-5 animate-spin text-primary/70" />
        <span>正在加载已支持的官方 AI 目录...</span>
      </div>
    );
  }

  // 排序：未连接的已就绪优先呈现引导添加，支持一键安装其次，已连接的在后
  const sortedItems = [...items].sort((a, b) => {
    const scoreA = a.connected ? 0 : (a.installed ? 2 : (a.install ? 1 : 0.5));
    const scoreB = b.connected ? 0 : (b.installed ? 2 : (b.install ? 1 : 0.5));
    return scoreB - scoreA;
  });

  const query = searchQuery.trim().toLowerCase();
  const filteredItems = sortedItems.filter((item) => {
    if (!query) return true;
    const name = (item.name || "").toLowerCase();
    const id = (item.agentId || item.key || "").toLowerCase();
    const desc = (item.description || "").toLowerCase();
    return name.includes(query) || id.includes(query) || desc.includes(query);
  });

  return (
    <div className="space-y-2 py-1">
      {/* 状态反馈 */}
      {error && <p className="whitespace-pre-line text-xs text-destructive bg-destructive/10 border border-destructive/20 p-2 rounded-lg">{error}</p>}
      {notice && (
        <div className="text-xs text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 p-2 rounded-lg flex items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 min-w-0">
            <CheckCircle2 className="size-3.5 shrink-0" />
            <span className="truncate">{notice}</span>
          </span>
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-1 shrink-0 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium hover:bg-emerald-500/20 transition-colors"
          >
            <RefreshCw className="size-3" /> 重新检测
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-[420px] overflow-y-auto pr-1 scrollbar-thin">
        {filteredItems.map((item) => {
          return (
            <div
              key={item.key}
              className={cn(
                "group relative rounded-xl border p-3 transition-all duration-150 flex flex-col justify-between",
                item.connected
                  ? "bg-muted/10 border-border/60 hover:border-border"
                  : "bg-card border-border/80 hover:border-primary/40 hover:shadow-xs"
              )}
            >
              <div>
                {/* 顶部：头像 + 名称/ID + 右上角操作 */}
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0 flex-1">
                    <BuiltinAvatar
                      agentId={item.agentId}
                      agentType={item.type}
                      avatar={item.avatar}
                      name={item.name}
                      url={item.url}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-semibold text-xs sm:text-sm text-foreground" title={item.name}>
                          {item.name}
                        </span>
                      </div>
                      {item.agentId && (
                        <span className="block truncate font-mono text-[10px] text-muted-foreground/75" title={item.agentId}>
                          {item.agentId}
                        </span>
                      )}
                    </div>
                  </div>

                  {/* 右上角快捷动作 */}
                  <div className="shrink-0">
                    {item.connected ? (
                      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400 font-medium bg-emerald-500/10 px-2 py-0.5 rounded-md">
                        <Check className="size-3" /> 已添加
                      </span>
                    ) : item.installed ? (
                      <Button
                        type="button"
                        size="sm"
                        disabled={busyKey === item.key}
                        onClick={() => handleConnect(item)}
                        className="h-6 px-2.5 text-xs bg-primary text-primary-foreground hover:bg-primary/90 font-medium rounded-md shadow-2xs"
                      >
                        {busyKey === item.key ? (
                          <Loader2 className="size-3 animate-spin" />
                        ) : (
                          <>
                            <UserPlus className="size-3 mr-1" /> 添加
                          </>
                        )}
                      </Button>
                    ) : item.install?.downloadUrl ? (
                      <Button
                        type="button"
                        size="sm"
                        className="h-6 px-2 text-xs bg-sky-600 hover:bg-sky-700 text-white font-medium rounded-md shadow-2xs"
                        onClick={() => handleOpenDownload(item)}
                      >
                        <ExternalLink className="size-3 mr-1" /> 官网下载
                      </Button>
                    ) : item.install ? (
                      <Button
                        type="button"
                        size="sm"
                        className="h-6 px-2 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-medium rounded-md shadow-2xs"
                        disabled={installingKey === item.key}
                        onClick={() => handleInstall(item)}
                      >
                        {installProgress[item.key] ? (
                          `${installProgress[item.key].percent}%`
                        ) : (
                          <>
                            <Sparkles className="size-3 mr-0.5" /> 安装
                          </>
                        )}
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-2 text-[10px]"
                        onClick={() => setHintKey(hintKey === item.key ? "" : item.key)}
                      >
                        指引
                      </Button>
                    )}
                  </div>
                </div>

                {/* 描述 */}
                <p className="mt-2 text-[11px] text-muted-foreground line-clamp-2 leading-relaxed h-[32px] overflow-hidden" title={item.description}>
                  {item.description}
                </p>
              </div>

              {/* 内嵌微进度条与动态步骤反馈 */}
              {installProgress[item.key] && (
                <div className="mt-2.5 pt-2 border-t border-border/50 animate-in fade-in slide-in-from-top-1 duration-200">
                  <div className="flex items-center justify-between text-[11px] mb-1.5">
                    <span className="flex items-center gap-1.5 text-muted-foreground font-medium truncate max-w-[80%]">
                      {installProgress[item.key].status === "success" ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                      ) : installProgress[item.key].status === "failed" ? (
                        <AlertCircle className="h-3.5 w-3.5 text-destructive shrink-0" />
                      ) : (
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-500 shrink-0" />
                      )}
                      <span className="truncate">{installProgress[item.key].stageText}</span>
                    </span>
                    <span className="font-mono text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                      {installProgress[item.key].percent}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary/80">
                    <div
                      className={cn(
                        "h-full rounded-full transition-all duration-300 ease-out",
                        installProgress[item.key].status === "failed"
                          ? "bg-destructive"
                          : "bg-gradient-to-r from-emerald-500 via-teal-400 to-cyan-400 shadow-[0_0_8px_rgba(16,185,129,0.35)]"
                      )}
                      style={{ width: `${Math.min(100, Math.max(5, installProgress[item.key].percent))}%` }}
                    />
                  </div>
                </div>
              )}

              {!item.installed && item.install && (
                <button
                  type="button"
                  className="mt-1 text-[10px] text-muted-foreground underline-offset-2 hover:underline text-left"
                  onClick={() => setHintKey(hintKey === item.key ? "" : item.key)}
                >
                  {hintKey === item.key ? "收起说明" : (item.install.downloadUrl ? "安装说明" : "手动安装说明")}
                </button>
              )}

              {hintKey === item.key && !item.installed && (
                <div className="mt-1.5 rounded-md bg-muted/40 p-2 text-[11px]">
                  {item.install ? (
                    <>
                      <p className="mb-1 text-muted-foreground">
                        {item.install.cmd ? "可执行此命令安装：" : item.install.hint}
                      </p>
                      {item.install.downloadUrl && (
                        <a
                          href={item.install.downloadUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline break-all"
                        >
                          <Download className="size-3 shrink-0" />
                          {item.install.downloadUrl}
                        </a>
                      )}
                      {item.install.cmd && (
                        <code className="block select-all break-all rounded bg-background px-1.5 py-0.5 font-mono text-[10px]">
                          {item.install.cmd}
                        </code>
                      )}
                    </>
                  ) : (
                    <p className="text-muted-foreground">
                      请在本机安装环境后连接。
                    </p>
                  )}
                </div>
              )}
            </div>
          );
        })}

        {filteredItems.length === 0 && (
          <div className="py-8 text-center text-muted-foreground text-xs border border-dashed border-border/60 rounded-xl bg-muted/10 my-2">
            <Search className="size-8 mx-auto mb-2 opacity-30 text-muted-foreground" />
            <p className="font-medium text-foreground/80">未找到匹配「{searchQuery}」的内置 AI</p>
            <p className="mt-1 text-[11px] text-muted-foreground/70">
              请检查名字或 ID 拼写，也可切换到上方「自定义命令」接入本地终端命令。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

export function WebChatbotsCatalog({ onSelectAgent, onSuccess, searchQuery = "" }) {
  const [customUrl, setCustomUrl] = useState("");
  const [connectLoading, setConnectLoading] = useState(false);
  const [connectingBotName, setConnectingBotName] = useState(null);
  const [notice, setNotice] = useState(null);
  const [chatbots, setChatbots] = useState(DEFAULT_CHATBOTS);
  const agentsFromStore = useEdenStore((state) => state.agents) || [];

  useEffect(() => {
    fetch("/api/presets/web-chatbots")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && Array.isArray(data.chatbots) && data.chatbots.length > 0) {
          setChatbots(data.chatbots);
        }
      })
      .catch(() => { });
  }, []);

  const findConnectedAgent = (bot) => {
    return agentsFromStore.find((a) => {
      const aName = (a.name || "").trim().toLowerCase();
      const bName = (bot.name || "").trim().toLowerCase();
      if (aName === bName) return true;
      const aUrl = (a.url || a.metadata?.url || "").trim().toLowerCase().replace(/\/$/, "");
      const bUrl = (bot.url || "").trim().toLowerCase().replace(/\/$/, "");
      if (aUrl && bUrl && aUrl === bUrl) return true;
      return false;
    });
  };

  const handleConnect = async (bot) => {
    const existing = findConnectedAgent(bot);
    if (existing) {
      onSelectAgent?.(existing);
      return;
    }

    if (agentsFromStore.filter(isVisibleAgent).length >= MAX_AGENTS) {
      setNotice({
        type: "error",
        message: `Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`,
      });
      return;
    }

    setNotice(null);
    setConnectingBotName(bot.name);
    try {
      await agentsAPI.create({
        name: bot.name,
        type: "web",
        url: bot.url,
        avatar: bot.avatar,
        description: bot.description,
      });
      setNotice({
        type: "success",
        message: `已成功连接 ${bot.name}！已加入列表。`,
      });
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      onSuccess?.();
    } catch (e) {
      console.error("Failed to connect chatbot:", e);
      setNotice({
        type: "error",
        message: e.message || "连接失败，请稍后重试",
      });
    } finally {
      setConnectingBotName(null);
    }
  };

  const normalizeCustomUrl = (value) => {
    const trimmed = value.trim();
    if (!trimmed) return "";
    return /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  };

  const fallbackCustomMetadata = (url) => {
    try {
      const parsed = new URL(url);
      const host = parsed.hostname.replace(/^www\./, "");
      return {
        name: host || "自定义 Web Agent",
        avatar: `https://www.google.com/s2/favicons?domain=${parsed.hostname}&sz=128`,
        description: host ? `网页版 AI 助手 · ${host}` : "自定义网页版 AI 助手",
        url,
      };
    } catch {
      return {
        name: "自定义 Web Agent",
        avatar: "🌐",
        description: "自定义网页版 AI 助手",
        url,
      };
    }
  };

  const fetchCustomMetadata = async (url) => {
    const fallback = fallbackCustomMetadata(url);
    try {
      const response = await fetch("/api/url-metadata", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.success === false) {
        throw new Error(data.error || "Failed to parse URL metadata");
      }
      return {
        ...fallback,
        ...(data.metadata || {}),
      };
    } catch (e) {
      console.warn("Failed to parse custom URL metadata, using fallback:", e);
      return fallback;
    }
  };

  const handleConnectCustom = async () => {
    const normalizedUrl = normalizeCustomUrl(customUrl);
    if (!normalizedUrl || connectLoading) return;

    if (agentsFromStore.filter(isVisibleAgent).length >= MAX_AGENTS) {
      setNotice({
        type: "error",
        message: `Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`,
      });
      return;
    }

    setNotice(null);
    setConnectLoading(true);
    try {
      const metadata = await fetchCustomMetadata(normalizedUrl);
      await agentsAPI.create({
        name: metadata.name || "自定义 Web Agent",
        type: "web",
        avatar: metadata.avatar || "🌐",
        description: metadata.description || "自定义网页版 AI 助手",
        url: metadata.url || normalizedUrl,
      });
      setNotice({
        type: "success",
        message: "自定义 Web Agent 连接成功！已加入列表。",
      });
      setCustomUrl("");
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      onSuccess?.();
    } catch (e) {
      console.error("Failed to connect custom URL:", e);
      setNotice({
        type: "error",
        message: e.message || "连接失败，请检查 URL 或 Agent 名称是否冲突",
      });
    } finally {
      setConnectLoading(false);
    }
  };

  return (
    <div className="space-y-3 py-1">
      <div className="text-xs text-muted-foreground">
        点击一键接入主流网页版 AI 助手，或在下方输入任意网址快速连接：
      </div>

      <div className="max-h-[300px] overflow-y-auto pr-1 scrollbar-thin">
        {(() => {
          const query = searchQuery.trim().toLowerCase();
          const filteredChatbots = chatbots.filter((bot) => {
            if (!query) return true;
            const name = (bot.name || "").toLowerCase();
            const desc = (bot.description || "").toLowerCase();
            const url = (bot.url || "").toLowerCase();
            return name.includes(query) || desc.includes(query) || url.includes(query);
          });

          if (filteredChatbots.length === 0) {
            return (
              <div className="py-8 text-center text-muted-foreground text-xs border border-dashed border-border/60 rounded-xl bg-muted/10 my-1">
                <Search className="size-6 mx-auto mb-1.5 opacity-30 text-muted-foreground" />
                <p>未找到匹配「{searchQuery}」的网页端 AI</p>
              </div>
            );
          }

          return (
            <div className="grid grid-cols-4 gap-2.5 py-1">
              {filteredChatbots.map((bot) => {
                const connectedAgent = findConnectedAgent(bot);
                const isConnected = !!connectedAgent;
                const isConnecting = connectingBotName === bot.name;

                return (
                  <div
                    key={bot.name}
                    onClick={() => !isConnecting && handleConnect(bot)}
                    className={cn(
                      "group relative flex flex-col items-center justify-between p-3 rounded-xl border transition-all duration-150 cursor-pointer select-none text-center",
                      "border-border/60 bg-muted/15 hover:bg-muted/40 hover:border-border",
                      isConnecting && "opacity-60 pointer-events-none"
                    )}
                    title={isConnected ? `${bot.name}（已在列表中，点击打开）` : `连接 ${bot.name}`}
                  >
                    <div className="w-10 h-10 rounded-lg flex items-center justify-center p-1.5 bg-background border border-border/40 shadow-2xs group-hover:scale-105 transition-transform">
                      <AgentAvatar
                        name={bot.name}
                        url={bot.url}
                        avatar={bot.avatar}
                        size={32}
                        imageClassName="h-full w-full object-contain"
                        textClassName="text-2xl"
                      />
                    </div>

                    <div className="mt-2 w-full">
                      <div className="text-xs font-medium text-foreground truncate leading-tight">
                        {bot.name}
                      </div>
                      <div className="mt-1 flex items-center justify-center gap-1 text-[11px] leading-none">
                        {isConnecting ? (
                          <span className="text-muted-foreground animate-pulse">连接中...</span>
                        ) : isConnected ? (
                          <span className="inline-flex items-center gap-1 text-muted-foreground/75 group-hover:text-foreground transition-colors">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500/90 shrink-0" />
                            <span>已添加</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-0.5 text-primary/70 group-hover:text-primary transition-colors">
                            <Plus className="w-2.5 h-2.5 shrink-0" />
                            <span>添加</span>
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })()}
      </div>

      {notice && (
        <div
          className={cn(
            "flex items-center gap-2 p-2.5 rounded-lg text-xs leading-relaxed transition-all",
            notice.type === "error" && "bg-destructive/10 text-destructive border border-destructive/20",
            notice.type === "success" && "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
          )}
        >
          {notice.type === "error" && <AlertCircle className="w-3.5 h-3.5 shrink-0" />}
          {notice.type === "success" && <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />}
          <span>{notice.message}</span>
        </div>
      )}

      {/* 自定义网址连接 */}
      <div className="pt-2 border-t border-border/40 space-y-2">
        <div className="text-[11px] font-medium text-muted-foreground">或连接自定义网址：</div>
        <div className="flex items-center gap-2">
          <div className="relative flex-1">
            <Globe className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground/50 pointer-events-none" />
            <Input
              placeholder="输入网页地址 (例如: https://chat.example.com)"
              value={customUrl}
              onChange={(e) => setCustomUrl(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleConnectCustom()}
              className="pl-8 text-xs h-8 bg-muted/20 border-border/60 focus-visible:bg-background"
            />
          </div>
          <Button
            onClick={handleConnectCustom}
            disabled={connectLoading || !customUrl.trim()}
            size="sm"
            className="h-8 px-3 text-xs shrink-0"
          >
            {connectLoading ? "解析中..." : "连接"}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function CreateAgentForm({ onSuccess, onCancel, onSelectAgent }) {
  const [activeCategory, setActiveCategory] = useState("builtin"); // "builtin" | "web" | "custom"
  const [searchQuery, setSearchQuery] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [formData, setFormData] = useState({
    name: "",
    command: "",
  });

  const handleSubmit = async (e) => {
    e.preventDefault();
    const currentCount = (useEdenStore.getState().agents || []).filter(isVisibleAgent).length;
    if (currentCount >= MAX_AGENTS) {
      setError(`Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`);
      return;
    }
    if (!formData.name.trim() || !formData.command.trim()) {
      setError("请填写 Agent 名称和启动命令");
      return;
    }
    setError("");
    setIsLoading(true);

    try {
      await agentsAPI.create({
        name: formData.name.trim(),
        type: "terminal",
        command: formData.command.trim(),
        skills: [],
      });
      onSuccess();
    } catch (err) {
      setError(err.message || "创建失败");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-3 py-1">
      {/* 顶部红框位置：像添加联系人一样搜索添加 AI */}
      {activeCategory !== "custom" && (
        <div className="relative">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 size-4 text-muted-foreground/70" />
          <Input
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="搜索添加已支持的 AI（输入名字如 微信AI、即刻、Claude 或 ID）..."
            className="pl-9 pr-9 h-10 text-xs sm:text-sm bg-muted/30 border-border/70 rounded-xl focus-visible:ring-primary/20"
            autoFocus
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery("")}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground/60 hover:text-foreground p-0.5"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      )}

      {/* 搜索框下方：精简的分类切换 Pill 与自定义命令入口 */}
      <div className="flex items-center justify-between gap-2 px-0.5">
        <div className="inline-flex items-center p-0.5 rounded-lg bg-muted/50 text-xs">
          <button
            type="button"
            onClick={() => setActiveCategory("builtin")}
            className={cn(
              "px-3 py-1 rounded-md font-medium transition-all text-xs",
              activeCategory === "builtin"
                ? "bg-background text-foreground shadow-2xs font-semibold"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            已支持的官方 AI
          </button>
          <button
            type="button"
            onClick={() => setActiveCategory("web")}
            className={cn(
              "px-3 py-1 rounded-md font-medium transition-all text-xs",
              activeCategory === "web"
                ? "bg-background text-foreground shadow-2xs font-semibold"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            常用网页端 AI
          </button>
        </div>

        <button
          type="button"
          onClick={() => setActiveCategory(activeCategory === "custom" ? "builtin" : "custom")}
          className={cn(
            "text-xs hover:underline flex items-center gap-1 transition-colors",
            activeCategory === "custom" ? "font-semibold text-primary" : "text-muted-foreground"
          )}
        >
          {activeCategory === "custom" ? "← 返回已支持的 AI 列表" : "+ 自定义本地命令"}
        </button>
      </div>

      {/* 搜索框下面：已支持的 AI 卡片列表（小卡片网格方式） */}
      {activeCategory === "builtin" && (
        <BuiltinCatalog onSelectAgent={onSelectAgent} searchQuery={searchQuery} />
      )}

      {activeCategory === "web" && (
        <WebChatbotsCatalog onSelectAgent={onSelectAgent} onSuccess={onSuccess} searchQuery={searchQuery} />
      )}

      {activeCategory === "custom" && (
        <form onSubmit={handleSubmit} className="space-y-4 py-2 border border-border/60 rounded-xl p-4 bg-muted/10">
          <div className="grid gap-2">
            <Label className="text-xs font-medium">Agent 名称</Label>
            <Input
              value={formData.name}
              onChange={e => setFormData({ ...formData, name: e.target.value })}
              placeholder="例如: 我的终端助手"
              className="h-9 text-xs"
              required
            />
          </div>

          <div className="grid gap-2">
            <Label className="text-xs font-medium">启动命令 (Command)</Label>
            <Input
              value={formData.command}
              onChange={e => setFormData({ ...formData, command: e.target.value })}
              placeholder="例如: bash, python3 main.py, claude-code"
              className="h-9 text-xs"
              required
            />
            <p className="text-[11px] text-muted-foreground">
              指定该 Agent 启动时在本地终端运行的命令，Eden 会将其输入输出接入聊天窗口。
            </p>
          </div>

          {error && <p className="text-xs text-destructive">{error}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setActiveCategory("builtin")} disabled={isLoading} className="h-8 text-xs">
              取消
            </Button>
            <Button type="submit" size="sm" disabled={isLoading} className="h-8 text-xs">
              {isLoading ? "创建中..." : "创建 Agent"}
            </Button>
          </div>
        </form>
      )}

      {activeCategory !== "custom" && (
        <DialogFooter className="mt-1 pt-2 border-t border-border/40">
          <Button type="button" variant="outline" size="sm" onClick={onCancel} className="h-8 px-4 text-xs font-medium">
            完成
          </Button>
        </DialogFooter>
      )}
    </div>
  );
}


export const BUILTIN_MCP_PRESETS = [
  {
    id: "notion",
    name: "notion",
    title: "Notion 知识库",
    description: "官方远程协议连接 Notion 笔记与页面",
    command: "npx",
    args: ["-y", "mcp-remote", "https://mcp.notion.com/mcp"],
  },
  {
    id: "flomo",
    name: "flomo",
    title: "Flomo 浮墨笔记",
    description: "记录想法并自动同步到 Flomo",
    command: "npx",
    args: ["-y", "@chatmcp/mcp-server-flomo"],
    env: { FLOMO_API_URL: "" },
  },
  {
    id: "github",
    name: "github",
    title: "GitHub 助手",
    description: "代码仓库、PR、Issue 检索与管理",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-github"],
    env: { GITHUB_PERSONAL_ACCESS_TOKEN: "" },
  },
  {
    id: "fetch",
    name: "fetch",
    title: "网页阅读与抓取 (Fetch)",
    description: "高效抓取并提取任意网页内容为 Markdown",
    command: "uvx",
    args: ["mcp-server-fetch"],
  },
  {
    id: "memory",
    name: "memory",
    title: "知识图谱记忆 (Memory)",
    description: "基于知识图谱的关系存储与长期记忆",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-memory"],
  },
  {
    id: "filesystem",
    name: "filesystem",
    title: "本地文件系统 (Filesystem)",
    description: "访问和操作指定本地目录下的文件",
    command: "npx",
    // No directory baked in: which folders this server may touch is the
    // user's call, and a shipped default can only name one machine's home.
    args: ["-y", "@modelcontextprotocol/server-filesystem"],
  },
];

export const PRESET_AVATARS = [...DEFAULT_USER_AVATARS];

export function AgentPreviewCard({ name, avatar, description, model, capabilities, mcpCount = 0, skills = [] }) {
  const modelLabel =
    model === "__auto" || !model
      ? "Eden 极速版 (eden-flash)"
      : model;
  const displayName = name.trim() || "未命名 Agent";
  const displayDesc = description.trim() || "自由配置模型底座、人设提示词、AI 工具与本地技能。";

  return (
    <div className="rounded-2xl border border-border/80 bg-card p-4 shadow-sm hover:shadow-md transition-shadow relative overflow-hidden group">
      {/* 顶部优雅渐变条 */}
      <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-primary/60 via-sky-500/60 to-primary/60 opacity-90" />

      {/* 头部：头像 + 名字 + 状态 */}
      <div className="flex items-start gap-3 mt-1">
        <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-muted/60 border border-border/60 text-2xl shadow-2xs overflow-hidden">
          <AgentAvatar
            avatar={avatar}
            name={displayName}
            size={48}
            imageClassName="w-full h-full object-contain p-1"
            textClassName="text-xl"
          />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-1">
            <h5 className="truncate text-sm font-semibold text-foreground" title={displayName}>
              {displayName}
            </h5>
            <span className="flex items-center gap-1 text-[10px] text-emerald-600 dark:text-emerald-400 font-medium shrink-0">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
              就绪
            </span>
          </div>
          <p className="mt-1 line-clamp-2 text-xs text-muted-foreground leading-relaxed" title={displayDesc}>
            {displayDesc}
          </p>
        </div>
      </div>

      {/* 中部：能力与扩展徽章 */}
      <div className="mt-3.5 pt-3 border-t border-border/50 flex flex-wrap gap-1.5">
        <Badge variant="secondary" className="text-[10px] font-normal px-2 py-0.5 bg-muted/80">
          {modelLabel}
        </Badge>
        {capabilities.filesystem && (
          <Badge variant="outline" className="border-amber-200/80 bg-amber-50/70 text-[10px] text-amber-700 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-400 px-1.5 py-0.5">
            文件读写
          </Badge>
        )}
        {capabilities.shell && (
          <Badge variant="outline" className="border-rose-200/80 bg-rose-50/70 text-[10px] text-rose-700 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-400 px-1.5 py-0.5">
            终端命令
          </Badge>
        )}
        {capabilities.mcp && (
          <Badge variant="outline" className="border-sky-200/80 bg-sky-50/70 text-[10px] text-sky-700 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-400 px-1.5 py-0.5 font-medium">
            MCP 工具{mcpCount > 0 ? ` (${mcpCount})` : ""}
          </Badge>
        )}
        {skills.slice(0, 4).map((skill) => (
          <Badge key={skill} variant="outline" className="text-[10px] px-1.5 py-0.5 text-muted-foreground font-normal">
            {skill}
          </Badge>
        ))}
        {skills.length > 4 && (
          <Badge variant="outline" className="text-[10px] px-1.5 py-0.5 text-muted-foreground">
            +{skills.length - 4}
          </Badge>
        )}
      </div>
    </div>
  );
}
