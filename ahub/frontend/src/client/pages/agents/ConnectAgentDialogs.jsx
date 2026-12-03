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
  debugLog,
} from "./AgentsPageCatalog";
export { MAX_AGENTS };

export function ConnectPiAgentDialog({ open, onOpenChange, onSuccess }) {
  const llmConfigs = useEdenStore((state) => state.llmConfigs);
  const usableLlmConfigs = (llmConfigs || []).filter(
    (config) => config.enabled && (config.hasApiKey || config.apiKey),
  );
  const [isLoading, setIsLoading] = useState(false);
  const [skillsLoading, setSkillsLoading] = useState(false);
  const [error, setError] = useState("");
  const [skillsError, setSkillsError] = useState("");
  const [localSkills, setLocalSkills] = useState([]);
  const [showSkills, setShowSkills] = useState(false);

  // MCP 相关状态
  const [localMcps, setLocalMcps] = useState([]);
  const [localMcpsLoading, setLocalMcpsLoading] = useState(false);
  const [selectedMcps, setSelectedMcps] = useState([]);
  const [mcpSourceMode, setMcpSourceMode] = useState("local");
  const [customMcpText, setCustomMcpText] = useState("");
  const [customMcpError, setCustomMcpError] = useState("");
  const [localMcpSearch, setLocalMcpSearch] = useState("");

  // 3大能力模块手风琴折叠状态（默认收起，点击直达展开）
  const [openCapabilities, setOpenCapabilities] = useState({
    local: false,
    mcp: false,
    skill: false,
  });

  const toggleCapability = (key) => {
    setOpenCapabilities((prev) => ({
      ...prev,
      [key]: !prev[key],
    }));
  };

  const [formData, setFormData] = useState({
    name: "",
    avatar: PRESET_AVATARS[Math.floor(Math.random() * PRESET_AVATARS.length)],
    description: "自定义 AI Agent",
    llm_config: "__auto",
    system_prompt: "",
    enableFilesystem: false,
    enableShell: false,
    skills: [],
    skill_paths: [],
  });

  const loadLocalSkills = async () => {
    setSkillsLoading(true);
    setSkillsError("");
    try {
      const res = await fetch("/api/skills/local");
      const data = await res.json();
      if (data && data.error) throw new Error(data.error);
      const skills = Array.isArray(data.allSkills) ? data.allSkills : data.skills;
      setLocalSkills(Array.isArray(skills) ? skills : []);
    } catch (err) {
      setLocalSkills([]);
      setSkillsError(err.message || "本地 Skill 扫描失败");
    } finally {
      setSkillsLoading(false);
    }
  };

  const loadLocalMcps = async () => {
    setLocalMcpsLoading(true);
    try {
      const res = await fetch("/api/mcps/local");
      const data = await res.json();
      setLocalMcps(Array.isArray(data.mcps) ? data.mcps : []);
    } catch {
      setLocalMcps([]);
    } finally {
      setLocalMcpsLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    loadLocalSkills();
    loadLocalMcps();
    setFormData((prev) => ({
      ...prev,
      avatar: PRESET_AVATARS[Math.floor(Math.random() * PRESET_AVATARS.length)],
    }));
  }, [open]);

  const toggleSkill = (skillOrName) => {
    const skillName = typeof skillOrName === "string"
      ? skillOrName
      : String(skillOrName?.name || "").trim();
    const skillPath = typeof skillOrName === "object"
      ? String(skillOrName?.path || skillOrName?.locations?.[0] || "").trim()
      : "";
    if (!skillName) return;
    setFormData((prev) => ({
      ...prev,
      skills: prev.skills.includes(skillName)
        ? prev.skills.filter((name) => name !== skillName)
        : [...prev.skills, skillName],
      skill_paths: prev.skills.includes(skillName)
        ? prev.skill_paths.filter((skill) => skill.name !== skillName)
        : skillPath
          ? [...prev.skill_paths, { name: skillName, path: skillPath }]
          : prev.skill_paths,
    }));
  };

  const toggleOrAddMcp = (spec) => {
    const name = spec.name || spec.id;
    if (!name) return;
    const exists = selectedMcps.some((m) => m.name === name);
    if (exists) {
      setSelectedMcps((prev) => prev.filter((m) => m.name !== name));
    } else {
      const item = {
        name,
        command: spec.command || "",
        args: Array.isArray(spec.args) ? spec.args : (spec.args ? String(spec.args).split(/\s+/) : []),
        env: spec.env || {},
        url: spec.url || "",
        headers: spec.headers || {},
        provider: spec.provider || spec.agentLabel || "custom",
      };
      setSelectedMcps((prev) => [...prev, item]);
    }
  };

  const removeMcp = (name) => {
    setSelectedMcps((prev) => prev.filter((m) => m.name !== name));
  };

  const parseAndAddCustomMcp = () => {
    const raw = customMcpText.trim();
    if (!raw) {
      setCustomMcpError("请先粘贴 MCP 配置");
      return;
    }
    setCustomMcpError("");
    try {
      const parsed = JSON.parse(raw);
      const servers = parsed.mcpServers || parsed.mcp_servers || parsed.servers || parsed;
      let added = 0;
      if (Array.isArray(servers)) {
        servers.forEach((s) => {
          if (s && s.name) {
            toggleOrAddMcp(s);
            added++;
          }
        });
      } else if (servers && typeof servers === "object") {
        Object.entries(servers).forEach(([name, spec]) => {
          if (spec && typeof spec === "object") {
            toggleOrAddMcp({ name, ...spec });
            added++;
          }
        });
      }
      if (added === 0) {
        throw new Error("未能从 JSON 中识别出有效服务配置");
      }
      setCustomMcpText("");
    } catch (err) {
      const match = raw.match(/mcp\s+add\s+([^\s]+)\s+--\s+(.+)$/i);
      if (match) {
        const [, name, commandLine] = match;
        const parts = commandLine.trim().split(/\s+/);
        toggleOrAddMcp({
          name,
          command: parts[0],
          args: parts.slice(1),
        });
        setCustomMcpText("");
        return;
      }
      setCustomMcpError("无法解析。支持粘贴 mcpServers JSON，或形如：claude mcp add name -- command args");
    }
  };

  const filteredLocalMcps = useMemo(() => {
    if (!localMcpSearch.trim()) return localMcps;
    const q = localMcpSearch.toLowerCase();
    return localMcps.filter(
      (m) =>
        m.name?.toLowerCase().includes(q) ||
        m.provider?.toLowerCase().includes(q) ||
        m.command?.toLowerCase().includes(q)
    );
  }, [localMcps, localMcpSearch]);

  const buildPayload = () => {
    const skills = [...formData.skills];
    const payload = {
      name: formData.name.trim(),
      type: "pi_agent",
      avatar: formData.avatar?.trim() || PRESET_AVATARS[0],
      description: formData.description.trim() || "自定义 AI Agent",
      skills,
      metadata: {
        runtime: { kind: "pi_agent_core", adapter: "pi_core_jsonl" },
      },
      filesystem_policy: {
        mode: "room_workspace",
        shell: formData.enableShell ? "allowed_with_local_runtime" : "disabled",
      },
      tool_policy: {
        filesystem: formData.enableFilesystem ? "enabled" : "disabled",
        shell: formData.enableShell ? "enabled" : "disabled",
      },
    };
    if (formData.skill_paths.length) {
      payload.skill_paths = formData.skill_paths;
    }
    if (formData.system_prompt.trim()) {
      payload.system_prompt = formData.system_prompt.trim();
    }
    if (formData.llm_config && formData.llm_config !== "__auto") {
      payload.llm_config = formData.llm_config;
    }

    const finalMcps = [...selectedMcps];
    if (customMcpText.trim()) {
      try {
        const parsed = JSON.parse(customMcpText.trim());
        const servers = parsed.mcpServers || parsed.mcp_servers || parsed.servers || parsed;
        if (Array.isArray(servers)) {
          servers.forEach((s) => {
            if (s && s.name && !finalMcps.some((m) => m.name === s.name)) {
              finalMcps.push(s);
            }
          });
        } else if (servers && typeof servers === "object") {
          Object.entries(servers).forEach(([name, spec]) => {
            if (spec && typeof spec === "object" && !finalMcps.some((m) => m.name === name)) {
              finalMcps.push({ name, ...spec });
            }
          });
        }
      } catch (_) { }
    }

    if (finalMcps.length > 0) {
      payload.mcp_servers = finalMcps.map((mcp) => {
        const item = { name: mcp.name };
        if (mcp.url) {
          item.url = mcp.url;
          if (mcp.headers && Object.keys(mcp.headers).length) {
            item.headers = mcp.headers;
          }
        } else {
          item.command = mcp.command || "npx";
          item.args = Array.isArray(mcp.args) ? mcp.args : (mcp.args ? String(mcp.args).trim().split(/\s+/) : []);
          if (mcp.env && Object.keys(mcp.env).length) {
            item.env = mcp.env;
          }
        }
        return item;
      });
    }

    return payload;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const currentCount = (useEdenStore.getState().agents || []).filter(isVisibleAgent).length;
    if (currentCount >= MAX_AGENTS) {
      setError(`Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`);
      return;
    }
    setError("");
    setIsLoading(true);
    try {
      const payload = buildPayload();
      const data = await agentsAPI.create(payload);
      if (data && data.success === false) throw new Error(data.error || "创建失败");

      // 立即拉取并更新 store，实现无需重启/秒级即刻显示
      try {
        const fetchedAgents = await agentsAPI.list();
        if (Array.isArray(fetchedAgents)) {
          useEdenStore.getState().setAgents(fetchedAgents);
        }
      } catch (refreshErr) {
        console.warn("[ConnectPiAgentDialog] Failed to immediately refresh agents:", refreshErr);
      }

      if (onSuccess) {
        await onSuccess({ ...data, name: payload.name, agentId: data.agentId || data.id });
      }
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      onOpenChange(false);
    } catch (err) {
      setError(err.message || "创建失败");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[960px] w-[95vw] h-[86vh] max-h-[760px] min-h-[580px] p-0 overflow-hidden flex flex-col gap-0 border border-border/80 shadow-2xl rounded-2xl bg-background">
        <DialogHeader className="px-6 py-4 border-b border-border/50 shrink-0 bg-card/40">
          <DialogTitle className="text-lg font-semibold tracking-tight">创建自定义 Agent</DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground mt-0.5">
            自由配置模型底座、人设提示词、AI 工具 (MCP) 与本地技能 (Skill)。
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 overflow-hidden grid lg:grid-cols-[1fr_320px] divide-y lg:divide-y-0 lg:divide-x divide-border/50 min-h-0">
          <form id="pi-agent-form" onSubmit={handleSubmit} className="overflow-y-auto px-6 py-5 space-y-4 h-full">
            <Tabs defaultValue="basic" className="w-full">
              <TabsList className="grid w-full grid-cols-3">
                <TabsTrigger value="basic">基础</TabsTrigger>
                <TabsTrigger value="behavior">行为</TabsTrigger>
                <TabsTrigger value="capabilities">能力</TabsTrigger>
              </TabsList>

              <TabsContent value="basic" className="space-y-4 pt-2">
                <FormSection title="基础信息" description="Agent 创建后会用这里的名称和描述展示在 Agent 列表中。">
                  <div className="grid gap-4">
                    <div className="flex items-center gap-3">
                      <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl border border-border/60 bg-muted/40 p-1 shadow-sm">
                        <AgentAvatar
                          avatar={formData.avatar}
                          name={formData.name || "Agent"}
                          size={52}
                          imageClassName="w-full h-full object-contain p-1"
                          textClassName="text-2xl"
                        />
                      </div>
                      <div className="space-y-1">
                        <Label className="text-xs text-muted-foreground">头像标识</Label>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="h-8 text-xs gap-1.5"
                          onClick={() => {
                            const rand = PRESET_AVATARS[Math.floor(Math.random() * PRESET_AVATARS.length)];
                            setFormData({ ...formData, avatar: rand });
                          }}
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          随机换一个
                        </Button>
                      </div>
                    </div>

                    <div className="grid gap-2">
                      <Label htmlFor="pi-name">名称</Label>
                      <Input
                        id="pi-name"
                        value={formData.name}
                        onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                        placeholder="如 Qinglan Studio / Researcher / Dev Helper"
                        className="bg-background"
                        style={{ boxShadow: "none" }}
                        required
                      />
                    </div>
                    <div className="grid gap-2">
                      <Label htmlFor="pi-desc">描述</Label>
                      <Input
                        id="pi-desc"
                        value={formData.description}
                        onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                        placeholder="这个 Agent 擅长什么"
                        className="bg-background"
                        style={{ boxShadow: "none" }}
                      />
                    </div>
                  </div>
                </FormSection>
              </TabsContent>

              <TabsContent value="behavior" className="space-y-4 pt-2">
                <FormSection title="模型" description="默认继承 Eden 的 LLM 配置；也可以指定某个已启用配置。">
                  <Select
                    value={formData.llm_config}
                    onValueChange={(value) => setFormData({ ...formData, llm_config: value })}
                  >
                    <SelectTrigger>
                      <SelectValue placeholder="选择 LLM 配置" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__auto">默认（Eden 官方内置 · eden-flash）</SelectItem>
                      {usableLlmConfigs.map((config) => (
                        <SelectItem key={config.name} value={config.name}>
                          {config.name} · {config.model}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </FormSection>

                <FormSection title="Prompt" description="定义这个 Agent 的身份、偏好和边界；为空时使用默认提示词。">
                  <Textarea
                    value={formData.system_prompt}
                    onChange={(e) => setFormData({ ...formData, system_prompt: e.target.value })}
                    rows={6}
                    placeholder="例如：你是一个长期协作的研究助理，擅长拆解问题、沉淀结论，并在需要时调用工具验证事实。"
                    className="bg-background"
                    style={{ boxShadow: "none" }}
                  />
                </FormSection>
              </TabsContent>

              <TabsContent value="capabilities" className="space-y-3 pt-2">
                <div className="text-xs text-muted-foreground mb-1">
                  包含 3 大核心能力模块，点击对应卡片即可展开配置，未展开项保持默认设置：
                </div>

                {/* 模块 1：本地系统能力 */}
                <div className={`rounded-xl border transition-all duration-200 overflow-hidden ${openCapabilities.local ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10" : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}>
                  <button
                    type="button"
                    onClick={() => toggleCapability("local")}
                    className="w-full flex items-center justify-between p-3.5 text-left transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-500/10 text-amber-600 dark:text-amber-400">
                        <Terminal className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold flex items-center gap-2">
                          <span>本地系统能力</span>
                        </div>
                        <div className="text-xs text-muted-foreground mt-0.5">
                          授予 Agent 读写本地房间工作区文件与执行 Shell 命令的权限
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0 pl-2">
                      {formData.enableFilesystem || formData.enableShell ? (
                        <Badge variant="outline" className="border-amber-300 bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 text-[10px] font-normal">
                          {[formData.enableFilesystem && "文件读写", formData.enableShell && "终端命令"].filter(Boolean).join(" · ")}
                        </Badge>
                      ) : (
                        <Badge variant="secondary" className="text-[10px] text-muted-foreground font-normal">
                          未开启
                        </Badge>
                      )}
                      <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${openCapabilities.local ? "rotate-180" : ""}`} />
                    </div>
                  </button>

                  {openCapabilities.local && (
                    <div className="p-4 pt-3 border-t border-border/40 space-y-3 bg-background/50">
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-card p-3">
                          <div>
                            <div className="text-sm font-medium">文件读写</div>
                            <div className="text-xs text-muted-foreground">允许使用 list/read/write 等本地文件工具，仅限制在当前房间目录。</div>
                          </div>
                          <Switch
                            checked={formData.enableFilesystem}
                            onCheckedChange={(checked) => setFormData({ ...formData, enableFilesystem: checked })}
                          />
                        </div>
                        <div className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-card p-3">
                          <div>
                            <div className="text-sm font-medium">终端命令</div>
                            <div className="text-xs text-muted-foreground">允许执行本地 shell 命令，仅应授予可信的开发型 Agent。</div>
                          </div>
                          <Switch
                            checked={formData.enableShell}
                            onCheckedChange={(checked) => setFormData({ ...formData, enableShell: checked })}
                          />
                        </div>
                      </div>
                      <div className="rounded-md bg-muted/40 p-2.5 text-[11px] text-muted-foreground">
                        🛡️ 建议仅针对需要分析本地项目、执行测试命令的开发型 Agent 开启终端权限。
                      </div>
                    </div>
                  )}
                </div>

                {/* 模块 2：MCP 工具库 */}
                <div className={`rounded-xl border transition-all duration-200 overflow-hidden ${openCapabilities.mcp ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10" : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}>
                  <button
                    type="button"
                    onClick={() => toggleCapability("mcp")}
                    className="w-full flex items-center justify-between p-3.5 text-left transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-sky-500/10 text-sky-600 dark:text-sky-400">
                        <Server className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold flex items-center gap-2">
                          <span>MCP 工具库</span>
                        </div>
                        <div className="text-xs text-muted-foreground mt-0.5">
                          接入本地已安装、Eden 内置预设或自定义标准 MCP 服务
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0 pl-2">
                      {selectedMcps.length > 0 ? (
                        <Badge variant="outline" className="border-sky-300 bg-sky-50 text-sky-700 dark:bg-sky-950/50 dark:text-sky-300 text-[10px] font-medium">
                          已选 {selectedMcps.length} 个工具
                        </Badge>
                      ) : (
                        <Badge variant="secondary" className="text-[10px] text-muted-foreground font-normal">
                          未配置
                        </Badge>
                      )}
                      <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${openCapabilities.mcp ? "rotate-180" : ""}`} />
                    </div>
                  </button>

                  {openCapabilities.mcp && (
                    <div className="p-4 pt-3 border-t border-border/40 space-y-3 bg-background/50">
                      {/* 已选 MCP 徽章概览 */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span>已添加 MCP 工具 ({selectedMcps.length})</span>
                          {selectedMcps.length > 0 && (
                            <button
                              type="button"
                              onClick={() => setSelectedMcps([])}
                              className="text-[11px] text-muted-foreground hover:text-destructive transition-colors"
                            >
                              清空全部
                            </button>
                          )}
                        </div>
                        <div className="min-h-[40px] flex flex-wrap items-center gap-1.5 rounded-lg border border-border/60 bg-card p-2">
                          {selectedMcps.length === 0 ? (
                            <span className="text-xs text-muted-foreground">未添加 MCP 工具，可从下方三种方式选择接入</span>
                          ) : (
                            selectedMcps.map((mcp) => (
                              <Badge
                                key={mcp.name}
                                variant="secondary"
                                className="flex items-center gap-1 py-1 px-2 text-[11px]"
                              >
                                <span className="font-semibold">{mcp.name}</span>
                                <span className="text-[10px] text-muted-foreground opacity-80">
                                  {mcp.url ? "HTTP" : (mcp.command || "stdio")}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => removeMcp(mcp.name)}
                                  className="ml-1 rounded p-0.5 hover:bg-muted text-muted-foreground hover:text-destructive"
                                >
                                  <X className="h-3 w-3" />
                                </button>
                              </Badge>
                            ))
                          )}
                        </div>
                      </div>

                      {/* 多模态切换选项卡 */}
                      <Tabs value={mcpSourceMode} onValueChange={setMcpSourceMode} className="w-full space-y-3">
                        <TabsList className="grid w-full grid-cols-3">
                          <TabsTrigger value="local">本地已安装</TabsTrigger>
                          <TabsTrigger value="builtin">Eden 内置</TabsTrigger>
                          <TabsTrigger value="custom">自定义配置</TabsTrigger>
                        </TabsList>

                        {/* Tab 1: 本地已安装 */}
                        <TabsContent value="local" className="space-y-2">
                          <div className="flex items-center gap-2">
                            <div className="relative flex-1">
                              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                              <Input
                                value={localMcpSearch}
                                onChange={(e) => setLocalMcpSearch(e.target.value)}
                                placeholder="搜索本地 MCP..."
                                className="h-8 pl-8 text-xs bg-background"
                              />
                            </div>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon"
                              className="h-8 w-8 shrink-0"
                              onClick={loadLocalMcps}
                              disabled={localMcpsLoading}
                              title="刷新扫描"
                            >
                              <RefreshCw className={`h-3.5 w-3.5 ${localMcpsLoading ? "animate-spin" : ""}`} />
                            </Button>
                          </div>

                          <div className="max-h-48 overflow-y-auto space-y-1 rounded-lg border border-border/60 bg-card p-1.5">
                            {filteredLocalMcps.length > 0 ? (
                              filteredLocalMcps.map((mcp) => {
                                const isAdded = selectedMcps.some((m) => m.name === mcp.name);
                                return (
                                  <div
                                    key={`${mcp.provider}-${mcp.name}`}
                                    onClick={() => toggleOrAddMcp(mcp)}
                                    className={`flex items-center justify-between p-2 rounded-md border cursor-pointer transition-colors text-xs ${isAdded
                                        ? "border-sky-300 bg-sky-50/60 dark:bg-sky-950/30"
                                        : "border-transparent hover:bg-muted/40"
                                      }`}
                                  >
                                    <div className="min-w-0 flex-1 pr-2">
                                      <div className="font-medium truncate flex items-center gap-1.5">
                                        <span>{mcp.name}</span>
                                        {mcp.provider && (
                                          <Badge variant="outline" className="text-[9px] px-1 py-0 h-4">
                                            {mcp.provider}
                                          </Badge>
                                        )}
                                      </div>
                                      <div className="line-clamp-1 text-[11px] text-muted-foreground mt-0.5">
                                        {mcp.command ? `${mcp.command} ${mcp.args?.join(" ") || ""}` : (mcp.url || "MCP")}
                                      </div>
                                    </div>
                                    <Button
                                      type="button"
                                      size="sm"
                                      variant={isAdded ? "secondary" : "outline"}
                                      className="h-6 px-2 text-[11px] shrink-0"
                                    >
                                      {isAdded ? (
                                        <span className="flex items-center gap-1 text-sky-600 dark:text-sky-400 font-medium">
                                          <Check className="h-3 w-3" /> 已添加
                                        </span>
                                      ) : (
                                        <span className="flex items-center gap-0.5">
                                          <Plus className="h-3 w-3" /> 添加
                                        </span>
                                      )}
                                    </Button>
                                  </div>
                                );
                              })
                            ) : (
                              <div className="px-3 py-4 text-center text-xs text-muted-foreground">
                                {localMcpsLoading ? "正在扫描本地 MCP..." : "未检测到本地已安装的 MCP"}
                              </div>
                            )}
                          </div>
                        </TabsContent>

                        {/* Tab 2: Eden 内置 */}
                        <TabsContent value="builtin" className="grid grid-cols-2 gap-2">
                          {BUILTIN_MCP_PRESETS.map((preset) => {
                            const isAdded = selectedMcps.some((m) => m.name === preset.name);
                            return (
                              <div
                                key={preset.id}
                                onClick={() => toggleOrAddMcp(preset)}
                                className={`p-2.5 rounded-lg border text-left cursor-pointer transition-all flex flex-col justify-between ${isAdded
                                    ? "border-sky-300 bg-sky-50/60 dark:bg-sky-950/30 shadow-xs"
                                    : "border-border/60 bg-card hover:bg-muted/30"
                                  }`}
                              >
                                <div>
                                  <div className="flex items-center justify-between">
                                    <span className="font-semibold text-xs">{preset.title}</span>
                                    {isAdded && <Check className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />}
                                  </div>
                                  <p className="mt-1 text-[11px] text-muted-foreground line-clamp-2">
                                    {preset.description}
                                  </p>
                                </div>
                                <div className="mt-2 flex justify-end">
                                  <span className={`text-[10px] font-medium ${isAdded ? "text-sky-600 dark:text-sky-400" : "text-muted-foreground"}`}>
                                    {isAdded ? "已加入" : "+ 点击加入"}
                                  </span>
                                </div>
                              </div>
                            );
                          })}
                        </TabsContent>

                        {/* Tab 3: 自定义配置 */}
                        <TabsContent value="custom" className="space-y-2">
                          <Textarea
                            value={customMcpText}
                            onChange={(e) => {
                              setCustomMcpText(e.target.value);
                              if (customMcpError) setCustomMcpError("");
                            }}
                            className="font-mono text-xs bg-background"
                            rows={6}
                            placeholder={'支持两种格式：\n1. 粘贴 mcpServers JSON：\n{\n  "mcpServers": {\n    "github": {\n      "command": "npx",\n      "args": ["-y", "@modelcontextprotocol/server-github"]\n    }\n  }\n}\n\n2. 粘贴命令：claude mcp add mytool -- npx -y @pkg/mcp'}
                          />
                          {customMcpError && (
                            <p className="text-xs text-destructive">{customMcpError}</p>
                          )}
                          <div className="flex justify-between items-center">
                            <span className="text-[11px] text-muted-foreground">
                              支持本地 stdio 与远程 Streamable HTTP
                            </span>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              className="h-7 text-xs"
                              onClick={parseAndAddCustomMcp}
                            >
                              解析并添加到列表
                            </Button>
                          </div>
                        </TabsContent>
                      </Tabs>
                    </div>
                  )}
                </div>

                {/* 模块 3：Skill 本地技能 */}
                <div className={`rounded-xl border transition-all duration-200 overflow-hidden ${openCapabilities.skill ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10" : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}>
                  <button
                    type="button"
                    onClick={() => toggleCapability("skill")}
                    className="w-full flex items-center justify-between p-3.5 text-left transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-purple-500/10 text-purple-600 dark:text-purple-400">
                        <Boxes className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold flex items-center gap-2">
                          <span>Skill 本地技能</span>
                        </div>
                        <div className="text-xs text-muted-foreground mt-0.5">
                          注入本地已扫描的业务提示词与特定领域 Skill 技能
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0 pl-2">
                      {formData.skills.length > 0 ? (
                        <Badge variant="outline" className="border-purple-300 bg-purple-50 text-purple-700 dark:bg-purple-950/50 dark:text-purple-300 text-[10px] font-medium">
                          已装备 {formData.skills.length} 项
                        </Badge>
                      ) : (
                        <Badge variant="secondary" className="text-[10px] text-muted-foreground font-normal">
                          未装备
                        </Badge>
                      )}
                      <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${openCapabilities.skill ? "rotate-180" : ""}`} />
                    </div>
                  </button>

                  {openCapabilities.skill && (
                    <div className="p-4 pt-3 border-t border-border/40 space-y-3 bg-background/50">
                      <div className="space-y-1.5">
                        <div className="text-xs text-muted-foreground">已选技能标签：</div>
                        <div className="min-h-[36px] flex flex-wrap items-center gap-1.5 rounded-lg border border-border/60 bg-card p-2">
                          {formData.skills.length === 0 ? (
                            <span className="text-xs text-muted-foreground">暂未选择任何 Skill，可在下方勾选装备</span>
                          ) : (
                            formData.skills.map((skill) => (
                              <Badge key={skill} variant="secondary" className="text-[11px] gap-1 py-0.5 px-2">
                                {skill}
                                <button
                                  type="button"
                                  onClick={() => toggleSkill(skill)}
                                  className="ml-1 hover:text-destructive"
                                >
                                  ×
                                </button>
                              </Badge>
                            ))
                          )}
                        </div>
                      </div>

                      <div className="rounded-lg border border-border/60 bg-card p-2">
                        <SkillSelector
                          skills={localSkills}
                          selected={formData.skills}
                          onToggle={toggleSkill}
                          onToggleRecord={toggleSkill}
                          isLoading={skillsLoading}
                          error={skillsError}
                          onRefresh={loadLocalSkills}
                          showLabel={false}
                          flat
                        />
                      </div>
                    </div>
                  )}
                </div>
              </TabsContent>
            </Tabs>

            {error && <p className="text-sm text-destructive font-medium">{error}</p>}
          </form>

          {/* 右侧：固定预览面板（不会因左侧表单滚动而被挤出视口） */}
          <div className="hidden lg:flex flex-col justify-between p-6 bg-muted/15 overflow-y-auto h-full">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-muted-foreground flex items-center gap-1.5 uppercase tracking-wider">
                  <Sparkles className="h-3.5 w-3.5 text-primary" />
                  实时卡片预览
                </span>
                <span className="text-[10px] text-muted-foreground">与列表所见一致</span>
              </div>

              <AgentPreviewCard
                name={formData.name}
                avatar={formData.avatar}
                description={formData.description}
                model={formData.llm_config}
                capabilities={{
                  filesystem: formData.enableFilesystem,
                  shell: formData.enableShell,
                  mcp: selectedMcps.length > 0 || Boolean(customMcpText.trim()),
                }}
                mcpCount={selectedMcps.length}
                skills={formData.skills}
              />

              {/* 配置状态信息汇总卡片 */}
              <div className="rounded-xl border border-border/60 bg-card/60 p-3.5 space-y-2.5 text-xs shadow-2xs">
                <div className="font-medium text-foreground text-xs flex items-center justify-between">
                  <span className="flex items-center gap-1.5">
                    <Settings className="h-3.5 w-3.5 text-muted-foreground" />
                    配置摘要
                  </span>
                  <Badge variant="outline" className="text-[10px] py-0 px-1.5 font-normal">
                    {usableLlmConfigs.find((c) => c.name === formData.llm_config)?.model || "Eden 内置 · eden-flash"}
                  </Badge>
                </div>
                <div className="grid grid-cols-2 gap-2 text-[11px] text-muted-foreground pt-1.5 border-t border-border/40">
                  <div>
                    <span>本地权限：</span>
                    <span className="font-medium text-foreground">
                      {formData.enableFilesystem && formData.enableShell
                        ? "文件 + 终端"
                        : formData.enableFilesystem
                          ? "仅文件"
                          : formData.enableShell
                            ? "仅终端"
                            : "未开启"}
                    </span>
                  </div>
                  <div>
                    <span>MCP 工具：</span>
                    <span className="font-medium text-foreground">
                      {selectedMcps.length > 0 ? `${selectedMcps.length} 个已选` : "未配置"}
                    </span>
                  </div>
                  <div className="col-span-2 truncate">
                    <span>关联技能：</span>
                    <span className="font-medium text-foreground">
                      {formData.skills.length > 0 ? `${formData.skills.length} 个已装备 (${formData.skills.join(", ")})` : "未装备"}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            <div className="pt-4 text-[11px] leading-relaxed text-muted-foreground/80 border-t border-border/40 mt-4">
              💡 自定义 Agent 创建后会出现在左侧 Agent 列表中，可在任何聊天中随时调度与多 Agent 协同。
            </div>
          </div>
        </div>

        {/* 底部固定 Footer，无论表单怎么滚，按钮永远稳稳可见 */}
        <div className="px-6 py-3.5 border-t border-border/50 shrink-0 bg-background/95 backdrop-blur-xs flex items-center justify-between">
          <div className="text-xs text-muted-foreground">
            {formData.name.trim() ? (
              <span className="text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5 font-medium">
                <CheckCircle2 className="h-3.5 w-3.5" /> 就绪，可立即创建
              </span>
            ) : (
              <span className="text-muted-foreground">请在基础信息中输入 Agent 名称</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={isLoading}
              className="h-9 px-4 text-xs"
            >
              取消
            </Button>
            <Button
              type="submit"
              form="pi-agent-form"
              disabled={isLoading || !formData.name.trim()}
              className="h-9 px-5 text-xs font-medium gap-1.5 shadow-sm"
            >
              {isLoading ? (
                <>
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  正在创建...
                </>
              ) : (
                <>
                  <Plus className="h-3.5 w-3.5" />
                  创建 Agent
                </>
              )}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function ConnectPiCodingAgentDialog({ open, onOpenChange, onSuccess }) {
  const llmConfigs = useEdenStore((state) => state.llmConfigs);
  const usableLlmConfigs = (llmConfigs || []).filter(
    (config) => config.enabled && (config.hasApiKey || config.apiKey),
  );
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [formData, setFormData] = useState({
    name: "Pi Developer",
    avatar: "💻",
    description: "Pi 原生开发 Agent",
    llm_config: "__auto",
    coding_provider: "",
    cwd: "",
    system_prompt: "",
  });

  const buildPayload = () => {
    const payload = {
      name: formData.name.trim(),
      type: "pi_coding_agent",
      avatar: formData.avatar.trim() || "💻",
      description: formData.description.trim() || "Pi 原生开发 Agent",
    };
    if (formData.llm_config && formData.llm_config !== "__auto") {
      payload.llm_config = formData.llm_config;
    }
    if (formData.coding_provider.trim()) {
      payload.coding_provider = formData.coding_provider.trim();
    }
    if (formData.cwd.trim()) {
      payload.cwd = formData.cwd.trim();
    }
    if (formData.system_prompt.trim()) {
      payload.system_prompt = formData.system_prompt.trim();
    }
    return payload;
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    setIsLoading(true);
    try {
      const payload = buildPayload();
      const data = await agentsAPI.create(payload);
      if (data && data.success === false) throw new Error(data.error || "创建失败");
      try {
        const fetchedAgents = await agentsAPI.list();
        if (Array.isArray(fetchedAgents)) {
          useEdenStore.getState().setAgents(fetchedAgents);
        }
      } catch (_) { }
      if (onSuccess) {
        await onSuccess({ ...data, name: payload.name, agentId: data.agentId || data.id });
      }
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      onOpenChange(false);
    } catch (err) {
      setError(err.message || "创建失败");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] overflow-y-auto sm:max-w-[680px]">
        <DialogHeader>
          <DialogTitle>连接 Pi Coding Agent</DialogTitle>
          <DialogDescription>
            Eden 通过 Pi RPC 驱动原生开发会话；文件、编辑与终端工具由 Pi 自己管理。
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4 py-2">
          <FormSection title="基础信息">
            <div className="grid gap-3 sm:grid-cols-[1fr_110px]">
              <div className="grid gap-2">
                <Label>名称</Label>
                <Input
                  value={formData.name}
                  onChange={(event) => setFormData({ ...formData, name: event.target.value })}
                  required
                />
              </div>
              <div className="grid gap-2">
                <Label>头像</Label>
                <Input
                  value={formData.avatar}
                  onChange={(event) => setFormData({ ...formData, avatar: event.target.value })}
                />
              </div>
            </div>
            <div className="mt-3 grid gap-2">
              <Label>描述</Label>
              <Input
                value={formData.description}
                onChange={(event) => setFormData({ ...formData, description: event.target.value })}
              />
            </div>
          </FormSection>

          <FormSection title="项目">
            <div className="grid gap-2">
              <Label>默认工作目录</Label>
              <Input
                value={formData.cwd}
                onChange={(event) => setFormData({ ...formData, cwd: event.target.value })}
                placeholder="留空时使用当前 Eden 房间的工作目录"
              />
            </div>
          </FormSection>

          <FormSection title="模型">
            <div className="grid gap-2">
              <Label>LLM 配置</Label>
              <Select
                value={formData.llm_config}
                onValueChange={(value) => setFormData({ ...formData, llm_config: value })}
              >
                <SelectTrigger><SelectValue placeholder="选择 LLM 配置" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__auto">使用 Pi 本地已登录模型或 Eden 默认配置</SelectItem>
                  {usableLlmConfigs.map((config) => (
                    <SelectItem key={config.name} value={config.name}>
                      {config.name} · {config.model}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="mt-3 grid gap-2">
              <Label>Pi Provider（可选）</Label>
              <Input
                value={formData.coding_provider}
                onChange={(event) => setFormData({ ...formData, coding_provider: event.target.value })}
                placeholder="例如 openai / anthropic / deepseek"
              />
            </div>
          </FormSection>

          <FormSection title="附加指令">
            <Textarea
              value={formData.system_prompt}
              onChange={(event) => setFormData({ ...formData, system_prompt: event.target.value })}
              rows={4}
              placeholder="例如：优先理解现有代码与测试，再做小范围修改。"
            />
          </FormSection>

          {error && <p className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isLoading}>取消</Button>
            <Button type="submit" disabled={isLoading || !formData.name.trim()}>
              {isLoading ? "连接中..." : "创建 Agent"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}



export function parseKeyValueLines(text) {
  const out = {};
  String(text || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .forEach((line) => {
      const idx = line.indexOf("=");
      if (idx <= 0) return;
      const key = line.slice(0, idx).trim();
      const value = line.slice(idx + 1).trim();
      if (key) out[key] = value;
    });
  return out;
}

export function ConnectMcpServerDialog({ open, onOpenChange, onSuccess }) {
  const llmConfigs = useEdenStore((state) => state.llmConfigs);
  const [isLoading, setIsLoading] = useState(false);
  const [isProbing, setIsProbing] = useState(false);
  const [sourceMode, setSourceMode] = useState("builtin");
  const [error, setError] = useState("");
  const [tools, setTools] = useState(null);
  const [localMcps, setLocalMcps] = useState([]);
  const [localSkills, setLocalSkills] = useState([]);
  const [skillsLoading, setSkillsLoading] = useState(false);
  const [skillsError, setSkillsError] = useState("");
  const [customConfigText, setCustomConfigText] = useState("");
  const usableLlmConfigs = (llmConfigs || []).filter(
    (config) => config.enabled && (config.hasApiKey || config.apiKey),
  );
  const [formData, setFormData] = useState({
    name: "",
    avatar: "🔌",
    llm_config: "__auto",
    system_prompt: "",
    transport: "stdio",
    command: "npx",
    args: "-y ",
    url: "",
    envText: "",
    headersText: "",
    skills: [],
  });

  const loadLocalSkills = async () => {
    setSkillsLoading(true);
    setSkillsError("");
    try {
      const res = await fetch("/api/skills/local");
      const data = await res.json();
      if (data && data.error) throw new Error(data.error);
      const skills = Array.isArray(data.allSkills) ? data.allSkills : data.skills;
      setLocalSkills(Array.isArray(skills) ? skills : []);
    } catch (err) {
      setLocalSkills([]);
      setSkillsError(err.message || "本地 Skill 扫描失败");
    } finally {
      setSkillsLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    fetch("/api/mcps/local")
      .then((res) => res.json())
      .then((data) => {
        if (cancelled) return;
        setLocalMcps(Array.isArray(data.mcps) ? data.mcps : []);
      })
      .catch(() => {
        if (!cancelled) setLocalMcps([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    loadLocalSkills();
  }, [open]);

  const applyMcpSpec = (name, spec = {}) => {
    const nextData = {
      ...formData,
      name: name || spec.name || formData.name,
      transport: spec.url ? "http" : "stdio",
      command: spec.command || "npx",
      args: Array.isArray(spec.args) ? spec.args.join(" ") : (spec.args || ""),
      url: spec.url || "",
      envText: spec.env ? Object.entries(spec.env).map(([k, v]) => `${k}=${v}`).join("\n") : "",
      headersText: spec.headers ? Object.entries(spec.headers).map(([k, v]) => `${k}=${v}`).join("\n") : "",
    };
    setFormData(nextData);
    setTools(null);
    setError("");
    return nextData;
  };

  const parseCustomMcpConfig = () => {
    const raw = customConfigText.trim();
    if (!raw) {
      setError("请先粘贴 MCP 配置");
      return;
    }
    try {
      const parsed = JSON.parse(raw);
      const servers = parsed.mcpServers || parsed.mcp_servers || parsed.servers || parsed.mcp;
      const entries = Object.entries(servers || {}).filter(([, value]) => value && typeof value === "object");
      if (!entries.length) throw new Error("没有找到 mcpServers/servers 配置");
      const [name, spec] = entries[0];
      applyMcpSpec(name, spec);
      setError("");
      return;
    } catch (_) {
      const match = raw.match(/mcp\s+add\s+([^\s]+)\s+--\s+(.+)$/i);
      if (match) {
        const [, name, commandLine] = match;
        const parts = commandLine.trim().split(/\s+/);
        applyMcpSpec(name, { command: parts[0], args: parts.slice(1) });
        setError("");
        return;
      }
      setError("无法解析配置。请粘贴 mcpServers JSON，或 claude mcp add name -- command args 格式。");
    }
  };

  const buildPayloadFromData = (data) => {
    const payload = {
      name: data.name.trim(),
      type: "mcp",
      transport: data.transport,
      avatar: data.avatar?.trim() || "🔌",
      description: "带 MCP 能力的 AI Agent",
      skills: data.skills,
    };
    if (data.system_prompt.trim()) {
      payload.system_prompt = data.system_prompt.trim();
    }
    if (data.llm_config && data.llm_config !== "__auto") {
      payload.llm_config = data.llm_config;
    }
    if (data.transport === "stdio") {
      payload.command = data.command.trim();
      payload.args = data.args.trim();
      const env = parseKeyValueLines(data.envText);
      if (Object.keys(env).length) payload.env = env;
    } else {
      payload.url = data.url.trim();
      const headers = parseKeyValueLines(data.headersText);
      if (Object.keys(headers).length) payload.headers = headers;
    }
    return payload;
  };

  const handleProbePayload = async (payload) => {
    setError("");
    setTools(null);
    setIsProbing(true);
    try {
      const res = await fetch("/api/mcp-registry/probe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || "探测失败");
      setTools(data.tools || []);
    } catch (err) {
      setError(err.message || "探测失败");
    } finally {
      setIsProbing(false);
    }
  };

  const applyMcpPreset = (preset) => {
    if (preset === "notion") {
      const nextData = applyMcpSpec("notion", {
        command: "npx",
        args: ["-y", "mcp-remote", "https://mcp.notion.com/mcp"],
      });
      handleProbePayload(buildPayloadFromData(nextData));
    } else if (preset === "flomo") {
      applyMcpSpec("flomo", {
        command: "npx",
        args: ["-y", "@chatmcp/mcp-server-flomo"],
        env: { FLOMO_API_URL: "" },
      });
    }
  };

  const toggleSkill = (skillName) => {
    setFormData((prev) => ({
      ...prev,
      skills: prev.skills.includes(skillName)
        ? prev.skills.filter((name) => name !== skillName)
        : [...prev.skills, skillName],
    }));
  };

  const buildPayload = () => {
    return buildPayloadFromData(formData);
  };

  const handleProbe = async () => {
    await handleProbePayload(buildPayload());
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const currentCount = (useEdenStore.getState().agents || []).filter(isVisibleAgent).length;
    if (currentCount >= MAX_AGENTS) {
      setError(`Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`);
      return;
    }
    setError("");
    setIsLoading(true);
    try {
      const payload = buildPayload();
      const data = await agentsAPI.create(payload);
      if (data && data.success === false) throw new Error(data.error || "创建失败");
      try {
        const fetchedAgents = await agentsAPI.list();
        if (Array.isArray(fetchedAgents)) {
          useEdenStore.getState().setAgents(fetchedAgents);
        }
      } catch (_) { }
      if (onSuccess) {
        await onSuccess({ ...data, name: payload.name, agentId: data.agentId || data.id });
      }
      setTools(null);
      window.dispatchEvent(new CustomEvent("refresh-agents-list"));
      onOpenChange(false);
    } catch (err) {
      setError(err.message || "创建失败");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] overflow-y-auto sm:max-w-[760px]">
        <DialogHeader>
          <DialogTitle>创建 MCP Agent</DialogTitle>
          <DialogDescription>
            用一个 MCP Server 创建独立 Agent。它会出现在 Agent 列表中，可用于查看和调用该 MCP 暴露的工具。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4 py-2">
          <div className="rounded-lg border bg-muted/30 p-3 flex items-start gap-3">
            <Server className="w-5 h-5 mt-0.5 text-primary" />
            <div className="text-sm text-muted-foreground">
              支持本地 stdio 与远程 HTTP MCP。远程服务直接填写 url（可在自定义配置中附带 Authorization 等请求头），首次使用时按服务方要求完成授权。
            </div>
          </div>

          <FormSection title="基础信息" description="Agent 创建后会用这里的名称和头像展示在 Agent 列表中。">
            <div className="grid gap-3 sm:grid-cols-[1fr_120px]">
              <div className="grid gap-2">
                <Label>名称</Label>
                <Input
                  value={formData.name}
                  onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                  placeholder="如 flomo / filesystem / github"
                  required
                />
              </div>
              <div className="grid gap-2">
                <Label>头像</Label>
                <Input
                  value={formData.avatar}
                  onChange={(e) => setFormData({ ...formData, avatar: e.target.value })}
                  placeholder="🔌 或图片 URL"
                />
              </div>
            </div>
          </FormSection>

          <FormSection title="Prompt" description="为空时使用默认 MCP Agent 提示词；填写后会作为这个 Agent 的 system prompt。">
            <Textarea
              value={formData.system_prompt}
              onChange={(e) => setFormData({ ...formData, system_prompt: e.target.value })}
              rows={4}
              placeholder="例如：你是一个专注整理 flomo 笔记的助手。需要时主动调用 MCP 工具，并用中文给出清晰结果。"
            />
          </FormSection>

          <FormSection title="MCP" description="选择本地已安装、Eden 内置预设，或粘贴自定义 MCP 配置。">
            <Tabs value={sourceMode} onValueChange={setSourceMode} className="space-y-3">
              <TabsList className="grid w-full grid-cols-3">
                <TabsTrigger value="local">本地已安装</TabsTrigger>
                <TabsTrigger value="builtin">Eden 内置</TabsTrigger>
                <TabsTrigger value="custom">自定义配置</TabsTrigger>
              </TabsList>

              <TabsContent value="local" className="space-y-2">
                <div className="max-h-36 overflow-y-auto rounded-lg border border-border/60 p-2">
                  {localMcps.length > 0 ? (
                    localMcps.map((mcp) => (
                      <button
                        key={`${mcp.provider}-${mcp.name}`}
                        type="button"
                        onClick={() => applyMcpSpec(mcp.name, mcp)}
                        className="w-full rounded-md border border-transparent bg-muted/30 px-3 py-2 text-left text-sm hover:bg-muted/50"
                      >
                        <div className="font-medium">{mcp.name}</div>
                        <div className="line-clamp-1 text-xs text-muted-foreground">
                          {mcp.provider} · {mcp.command || mcp.url || "MCP"}
                        </div>
                      </button>
                    ))
                  ) : (
                    <div className="px-2 py-3 text-xs text-muted-foreground">
                      暂未扫描到本地已安装 MCP
                    </div>
                  )}
                </div>
              </TabsContent>

              <TabsContent value="builtin" className="grid grid-cols-2 gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={isProbing || isLoading}
                  onClick={() => applyMcpPreset("notion")}
                >
                  Notion MCP 授权
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  disabled={isProbing || isLoading}
                  onClick={() => applyMcpPreset("flomo")}
                >
                  Flomo MCP
                </Button>
              </TabsContent>

              <TabsContent value="custom" className="space-y-2">
                <Textarea
                  value={customConfigText}
                  onChange={(e) => setCustomConfigText(e.target.value)}
                  className="font-mono text-xs"
                  rows={8}
                  placeholder={'粘贴 mcpServers JSON，例如：\n{\n  "mcpServers": {\n    "rolex": {\n      "command": "npx",\n      "args": ["-y", "@rolexjs/mcp-server"]\n    }\n  }\n}\n\n或粘贴：claude mcp add rolex -- npx -y @rolexjs/mcp-server'}
                />
                <Button type="button" variant="outline" size="sm" onClick={parseCustomMcpConfig}>
                  解析并填入
                </Button>
              </TabsContent>
            </Tabs>

            <div className="grid gap-2">
              <Label>传输方式</Label>
              <Select
                value={formData.transport}
                onValueChange={(val) => setFormData({ ...formData, transport: val })}
              >
                <SelectTrigger>
                  <SelectValue placeholder="选择 MCP 传输" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="stdio">stdio（本地命令）</SelectItem>
                  <SelectItem value="http">HTTP / SSE URL</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {formData.transport === "stdio" ? (
              <>
                <div className="grid gap-2">
                  <Label>启动命令</Label>
                  <Input
                    value={formData.command}
                    onChange={(e) => setFormData({ ...formData, command: e.target.value })}
                    placeholder="npx / uvx / python / node"
                    required
                  />
                </div>
                <div className="grid gap-2">
                  <Label>参数</Label>
                  <Input
                    value={formData.args}
                    onChange={(e) => setFormData({ ...formData, args: e.target.value })}
                    placeholder="-y @modelcontextprotocol/server-filesystem /path"
                  />
                </div>
                <div className="grid gap-2">
                  <Label>环境变量</Label>
                  <Textarea
                    value={formData.envText}
                    onChange={(e) => setFormData({ ...formData, envText: e.target.value })}
                    placeholder={"TOKEN=xxx\nAPI_BASE=https://..."}
                    rows={3}
                  />
                </div>
              </>
            ) : (
              <>
                <div className="grid gap-2">
                  <Label>MCP URL</Label>
                  <Input
                    value={formData.url}
                    onChange={(e) => setFormData({ ...formData, url: e.target.value })}
                    placeholder="https://example.com/mcp"
                    required
                  />
                </div>
                <div className="grid gap-2">
                  <Label>Headers</Label>
                  <Textarea
                    value={formData.headersText}
                    onChange={(e) => setFormData({ ...formData, headersText: e.target.value })}
                    placeholder={"Authorization=Bearer xxx\nX-API-Key=xxx"}
                    rows={3}
                  />
                </div>
              </>
            )}
          </FormSection>

          <FormSection title="大模型" description="选择用于理解自然语言并调度 MCP 工具的模型配置。">
            <div className="grid gap-2">
              <Label>模型配置</Label>
              <Select
                value={formData.llm_config}
                onValueChange={(val) => setFormData({ ...formData, llm_config: val })}
              >
                <SelectTrigger>
                  <SelectValue placeholder="选择模型配置" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__auto">自动选择可用模型</SelectItem>
                  {usableLlmConfigs.map((config) => (
                    <SelectItem key={config.id} value={config.id}>
                      {config.name}（{config.model}）
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {usableLlmConfigs.length === 0 && (
                <p className="text-[10px] text-destructive">
                  还没有可用模型配置，这个 Agent 创建后无法自然语言回复。
                </p>
              )}
            </div>
          </FormSection>

          <FormSection title="Skill" description="从本机扫描到的所有 Skill 中选择，可搜索筛选。">
            <SkillSelector
              skills={localSkills}
              selected={formData.skills}
              onToggle={toggleSkill}
              isLoading={skillsLoading}
              error={skillsError}
              onRefresh={loadLocalSkills}
            />
          </FormSection>

          {tools && (
            <div className="rounded-lg border border-border/60 p-3 text-sm">
              <div className="font-medium mb-2">探测到 {tools.length} 个工具</div>
              <div className="flex flex-wrap gap-2">
                {tools.map((tool) => (
                  <Badge key={tool.name} variant="secondary">{tool.name}</Badge>
                ))}
                {tools.length === 0 && <span className="text-muted-foreground">没有返回工具</span>}
              </div>
            </div>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isLoading}>
              取消
            </Button>
            <Button type="button" variant="outline" onClick={handleProbe} disabled={isProbing || isLoading || formData.transport !== "stdio"}>
              {isProbing ? "探测中..." : "探测工具"}
            </Button>
            <Button type="submit" disabled={isLoading}>
              {isLoading ? "创建中..." : "创建 Agent"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ConnectChatbotDialog({ open, onOpenChange, onSelectAgent }) {
  const [customUrl, setCustomUrl] = useState("");
  const [connectLoading, setConnectLoading] = useState(false);
  const [connectingBotName, setConnectingBotName] = useState(null);
  const [notice, setNotice] = useState(null);
  const [chatbots, setChatbots] = useState(DEFAULT_CHATBOTS);
  const agentsFromStore = useEdenStore((state) => state.agents) || [];
  const navigate = useNavigate();

  useEffect(() => {
    if (open) {
      fetch("/api/presets/web-chatbots")
        .then((r) => r.ok ? r.json() : null)
        .then((data) => {
          if (data && Array.isArray(data.chatbots) && data.chatbots.length > 0) {
            setChatbots(data.chatbots);
          }
        })
        .catch(() => { });
    }
  }, [open]);

  useEffect(() => {
    if (!open) {
      setNotice(null);
      setCustomUrl("");
      setConnectingBotName(null);
    }
  }, [open]);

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
      onOpenChange(false);
      onSelectAgent?.(existing.id);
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
    debugLog("[AgentsPage] 连接 AI Chatbot:", bot);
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
        message: `已成功连接 ${bot.name}！`,
      });
      window.dispatchEvent(new CustomEvent('refresh-agents-list'));
      setTimeout(() => {
        onOpenChange(false);
      }, 600);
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
    debugLog("[AgentsPage] 连接自定义 URL:", normalizedUrl);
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
        message: "自定义 Web Agent 连接成功！",
      });
      setCustomUrl("");
      window.dispatchEvent(new CustomEvent('refresh-agents-list'));
      setTimeout(() => {
        onOpenChange(false);
      }, 600);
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
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[540px]">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold">连接 AI Chatbot</DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            接入常用官方网页版 AI，或输入任意自定义网址快速连接。
          </DialogDescription>
        </DialogHeader>

        <div className="grid grid-cols-4 gap-2.5 py-3">
          {chatbots.map((bot) => {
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
                {/* 居中图标容器 */}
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

                {/* 底部信息与状态 */}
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

        {notice && (
          <div
            className={cn(
              "flex items-center gap-2 p-2.5 rounded-lg text-xs leading-relaxed transition-all",
              notice.type === "error" && "bg-destructive/10 text-destructive border border-destructive/20",
              notice.type === "info" && "bg-muted text-muted-foreground border border-border/50",
              notice.type === "success" && "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
            )}
          >
            {notice.type === "error" && <AlertCircle className="w-3.5 h-3.5 shrink-0" />}
            {notice.type === "success" && <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />}
            <span>{notice.message}</span>
          </div>
        )}

        {/* 分割线 */}
        <div className="relative my-1">
          <div className="absolute inset-0 flex items-center">
            <div className="w-full border-t border-border/40" />
          </div>
          <div className="relative flex justify-center text-[11px]">
            <span className="bg-background px-2 text-muted-foreground/70">或连接自定义网址</span>
          </div>
        </div>

        {/* 自定义 URL 输入区 */}
        <div className="flex items-center gap-2 pt-1 pb-1">
          <div className="relative flex-1">
            <Globe className="absolute left-2.5 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground/50 pointer-events-none" />
            <Input
              placeholder="输入网页地址 (例如: https://chat.example.com)"
              value={customUrl}
              onChange={(e) => setCustomUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleConnectCustom();
              }}
              className="pl-8 text-xs h-9 bg-muted/20 border-border/60 focus-visible:bg-background"
            />
          </div>
          <Button
            onClick={handleConnectCustom}
            disabled={connectLoading || !customUrl.trim()}
            size="sm"
            className="h-9 px-4 text-xs shrink-0"
          >
            {connectLoading ? "解析中..." : "连接"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
