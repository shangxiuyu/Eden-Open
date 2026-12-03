/**
 * [INPUT]: 依赖 react, lucide-react, @/store/useEdenStore, @/services/api/agents, @/components/ui, @/utils/agentRoster
 * [OUTPUT]: 对外提供 CreateAgentModal (别名 ConnectPiAgentDialog) 组件，用于创建自定义 Agent (基础、行为、能力三栏配置与实时预览)
 * [POS]: components/modals/CreateAgentModal.jsx
 */

import React, { useState, useEffect, useMemo } from "react";
import {
  Sparkles,
  Terminal,
  Server,
  ChevronDown,
  Search,
  RefreshCw,
  X,
  Settings,
  Layers,
  CheckCircle2,
  AlertCircle,
  Plus,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { agentsAPI } from "@/services/api/agents";
import { useEdenStore } from "@/store/useEdenStore";
import { isVisibleAgent } from "@/utils/agentRoster";
import { cn } from "@/lib/utils";
import { DEFAULT_USER_AVATARS } from "@/constants/userAvatar";

const MAX_AGENTS = 50;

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
    title: "GitHub 代码协同",
    description: "操作 Issues、PR 及文件代码搜索",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-github"],
    env: { GITHUB_PERSONAL_ACCESS_TOKEN: "" },
  },
  {
    id: "fetch",
    name: "fetch",
    title: "网页阅读与抓取 (Fetch)",
    description: "转换网页内容为 Markdown 便于 LLM 理解",
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-fetch"],
  },
  {
    id: "memory",
    name: "memory",
    title: "长时记忆知识库 (Memory)",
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
    args: ["-y", "@modelcontextprotocol/server-filesystem"],
  },
];

export const PRESET_AVATARS = [...DEFAULT_USER_AVATARS];

export function AgentPreviewCard({
  name,
  avatar,
  description,
  model,
  capabilities = {},
  mcpCount = 0,
  skills = [],
}) {
  const modelLabel =
    model === "__auto" || !model
      ? "Eden 极速版 (eden-flash)"
      : model;
  const displayName = name.trim() || "未命名 Agent";
  const displayDesc =
    description.trim() || "自由配置模型底座、人设提示词、AI 工具与本地技能。";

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
            <h5
              className="truncate text-sm font-semibold text-foreground"
              title={displayName}
            >
              {displayName}
            </h5>
            <span className="flex items-center gap-1 text-[10px] text-emerald-600 dark:text-emerald-400 font-medium shrink-0">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
              就绪
            </span>
          </div>
          <p
            className="mt-1 line-clamp-2 text-xs text-muted-foreground leading-relaxed"
            title={displayDesc}
          >
            {displayDesc}
          </p>
        </div>
      </div>

      {/* 中部：能力与扩展徽章 */}
      <div className="mt-3.5 pt-3 border-t border-border/50 flex flex-wrap gap-1.5">
        <Badge
          variant="secondary"
          className="text-[10px] font-normal px-2 py-0.5 bg-muted/80"
        >
          {modelLabel}
        </Badge>
        {capabilities.filesystem && (
          <Badge
            variant="outline"
            className="border-amber-200/80 bg-amber-50/70 text-[10px] text-amber-700 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-400 px-1.5 py-0.5"
          >
            文件读写
          </Badge>
        )}
        {capabilities.shell && (
          <Badge
            variant="outline"
            className="border-rose-200/80 bg-rose-50/70 text-[10px] text-rose-700 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-400 px-1.5 py-0.5"
          >
            终端命令
          </Badge>
        )}
        {capabilities.mcp && (
          <Badge
            variant="outline"
            className="border-sky-200/80 bg-sky-50/70 text-[10px] text-sky-700 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-400 px-1.5 py-0.5 font-medium"
          >
            MCP 工具{mcpCount > 0 ? ` (${mcpCount})` : ""}
          </Badge>
        )}
        {skills.slice(0, 4).map((skill) => (
          <Badge
            key={skill}
            variant="outline"
            className="text-[10px] px-1.5 py-0.5 text-muted-foreground font-normal"
          >
            {skill}
          </Badge>
        ))}
        {skills.length > 4 && (
          <Badge
            variant="outline"
            className="text-[10px] px-1.5 py-0.5 text-muted-foreground"
          >
            +{skills.length - 4}
          </Badge>
        )}
      </div>
    </div>
  );
}

function FormSection({ title, description, children }) {
  return (
    <section className="space-y-3 rounded-lg border border-border/60 bg-muted/10 p-3">
      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        {description && (
          <p className="mt-1 text-xs text-muted-foreground">{description}</p>
        )}
      </div>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

function normalizeSkillCatalog(skills = []) {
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
  return Array.from(byName.values()).sort((a, b) =>
    a.name.localeCompare(b.name)
  );
}

function SkillSelector({
  skills = [],
  selected = [],
  onToggle,
  onToggleRecord,
  isLoading = false,
  error = "",
  onRefresh,
  showLabel = true,
  flat = false,
}) {
  const [query, setQuery] = useState("");
  const normalizedSkills = useMemo(
    () => normalizeSkillCatalog(skills),
    [skills]
  );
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
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(keyword);
    });
  }, [normalizedSkills, query]);

  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between gap-3">
        {showLabel && <Label>Skill</Label>}
        <span
          className={`text-[11px] text-muted-foreground ${
            showLabel ? "" : "ml-auto"
          }`}
        >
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
            style={flat ? { boxShadow: "none" } : undefined}
            placeholder="搜索 skill 名称、描述、来源或路径"
          />
        </div>
        {onRefresh && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onRefresh}
            disabled={isLoading}
          >
            {isLoading ? "扫描中" : "刷新"}
          </Button>
        )}
      </div>
      <div className="max-h-52 space-y-2 overflow-y-auto rounded-lg border border-border/60 p-2">
        {isLoading ? (
          <div className="px-2 py-3 text-xs text-muted-foreground">
            正在扫描本地 Skill...
          </div>
        ) : error ? (
          <div className="px-2 py-3 text-xs text-destructive">{error}</div>
        ) : filteredSkills.length > 0 ? (
          filteredSkills.map((skill) => {
            const isSelected = selected.includes(skill.name);
            return (
              <button
                key={skill.name}
                type="button"
                onClick={() =>
                  onToggleRecord
                    ? onToggleRecord(skill)
                    : onToggle(skill.name)
                }
                className={`w-full rounded-md border px-3 py-2 text-left text-sm transition-colors ${
                  isSelected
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
                    {skill.agentLabel ? `${skill.agentLabel} · ` : ""}
                    {skill.path}
                  </div>
                )}
              </button>
            );
          })
        ) : (
          <div className="px-2 py-3 text-xs text-muted-foreground">
            {normalizedSkills.length === 0
              ? "暂无可用 Skill"
              : "没有匹配的 Skill"}
          </div>
        )}
      </div>
      <p className="text-[10px] text-muted-foreground">
        选中的 Skill 会在创建时装备给该 Agent，可通过名称、描述、来源或路径筛选。
      </p>
    </div>
  );
}

export function CreateAgentModal({ open, onOpenChange, onSuccess }) {
  const llmConfigs = useEdenStore((state) => state.llmConfigs);
  const usableLlmConfigs = (llmConfigs || []).filter(
    (config) => config.enabled && (config.hasApiKey || config.apiKey)
  );
  const [isLoading, setIsLoading] = useState(false);
  const [skillsLoading, setSkillsLoading] = useState(false);
  const [error, setError] = useState("");
  const [skillsError, setSkillsError] = useState("");
  const [localSkills, setLocalSkills] = useState([]);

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
      const skills = Array.isArray(data.allSkills)
        ? data.allSkills
        : data.skills;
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
      name: "",
      avatar: PRESET_AVATARS[Math.floor(Math.random() * PRESET_AVATARS.length)],
      description: "自定义 AI Agent",
      llm_config: "__auto",
      system_prompt: "",
      enableFilesystem: false,
      enableShell: false,
      skills: [],
      skill_paths: [],
    }));
    setSelectedMcps([]);
    setError("");
  }, [open]);

  const toggleSkill = (skillOrName) => {
    const skillName =
      typeof skillOrName === "string"
        ? skillOrName
        : String(skillOrName?.name || "").trim();
    const skillPath =
      typeof skillOrName === "object"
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
        args: Array.isArray(spec.args)
          ? spec.args
          : spec.args
          ? String(spec.args).split(/\s+/)
          : [],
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
      const servers =
        parsed.mcpServers || parsed.mcp_servers || parsed.servers || parsed;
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
      setCustomMcpError(
        "无法解析。支持粘贴 mcpServers JSON，或形如：claude mcp add name -- command args"
      );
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
        const servers =
          parsed.mcpServers || parsed.mcp_servers || parsed.servers || parsed;
        if (Array.isArray(servers)) {
          servers.forEach((s) => {
            if (s && s.name && !finalMcps.some((m) => m.name === s.name)) {
              finalMcps.push(s);
            }
          });
        } else if (servers && typeof servers === "object") {
          Object.entries(servers).forEach(([name, spec]) => {
            if (
              spec &&
              typeof spec === "object" &&
              !finalMcps.some((m) => m.name === name)
            ) {
              finalMcps.push({ name, ...spec });
            }
          });
        }
      } catch (_) {}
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
          item.args = Array.isArray(mcp.args)
            ? mcp.args
            : mcp.args
            ? String(mcp.args).trim().split(/\s+/)
            : [];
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
    const currentCount = (useEdenStore.getState().agents || []).filter(
      isVisibleAgent
    ).length;
    if (currentCount >= MAX_AGENTS) {
      setError(`Agent 数量已达到上限（最多 ${MAX_AGENTS} 个）`);
      return;
    }
    setError("");
    setIsLoading(true);
    try {
      const payload = buildPayload();
      const data = await agentsAPI.create(payload);
      if (data && data.success === false)
        throw new Error(data.error || "创建失败");

      // 立即拉取并更新 store，实现无需重启/秒级即刻显示
      try {
        const fetchedAgents = await agentsAPI.list();
        if (Array.isArray(fetchedAgents)) {
          useEdenStore.getState().setAgents(fetchedAgents);
        }
      } catch (refreshErr) {
        console.warn(
          "[CreateAgentModal] Failed to immediately refresh agents:",
          refreshErr
        );
      }

      if (onSuccess) {
        await onSuccess({
          ...data,
          name: payload.name,
          agentId: data.agentId || data.id,
        });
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
          <DialogTitle className="text-lg font-semibold tracking-tight">
            创建自定义 Agent
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground mt-0.5">
            自由配置模型底座、人设提示词、AI 工具 (MCP) 与本地技能 (Skill)。
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 overflow-hidden grid lg:grid-cols-[1fr_320px] divide-y lg:divide-y-0 lg:divide-x divide-border/50 min-h-0">
          <form
            id="pi-agent-form"
            onSubmit={handleSubmit}
            className="overflow-y-auto px-6 py-5 space-y-4 h-full"
          >
            <Tabs defaultValue="basic" className="w-full">
              <TabsList className="grid w-full grid-cols-3">
                <TabsTrigger value="basic">基础</TabsTrigger>
                <TabsTrigger value="behavior">行为</TabsTrigger>
                <TabsTrigger value="capabilities">能力</TabsTrigger>
              </TabsList>

              <TabsContent value="basic" className="space-y-4 pt-2">
                <FormSection
                  title="基础信息"
                  description="Agent 创建后会用这里的名称和描述展示在 Agent 列表中。"
                >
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
                        <Label className="text-xs text-muted-foreground">
                          头像标识
                        </Label>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="h-8 text-xs gap-1.5"
                          onClick={() => {
                            const rand =
                              PRESET_AVATARS[
                                Math.floor(Math.random() * PRESET_AVATARS.length)
                              ];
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
                        onChange={(e) =>
                          setFormData({ ...formData, name: e.target.value })
                        }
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
                        onChange={(e) =>
                          setFormData({
                            ...formData,
                            description: e.target.value,
                          })
                        }
                        placeholder="这个 Agent 擅长什么"
                        className="bg-background"
                        style={{ boxShadow: "none" }}
                      />
                    </div>
                  </div>
                </FormSection>
              </TabsContent>

              <TabsContent value="behavior" className="space-y-4 pt-2">
                <FormSection
                  title="模型"
                  description="默认继承 Eden 的 LLM 配置；也可以指定某个已启用配置。"
                >
                  <Select
                    value={formData.llm_config}
                    onValueChange={(value) =>
                      setFormData({ ...formData, llm_config: value })
                    }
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

                <FormSection
                  title="Prompt"
                  description="定义这个 Agent 的身份、偏好和边界；为空时使用默认提示词。"
                >
                  <Textarea
                    value={formData.system_prompt}
                    onChange={(e) =>
                      setFormData({
                        ...formData,
                        system_prompt: e.target.value,
                      })
                    }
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
                <div
                  className={`rounded-xl border transition-all duration-200 overflow-hidden ${
                    openCapabilities.local
                      ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10"
                      : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}
                >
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
                        <Badge
                          variant="outline"
                          className="border-amber-300 bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 text-[10px] font-normal"
                        >
                          {[
                            formData.enableFilesystem && "文件读写",
                            formData.enableShell && "终端命令",
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </Badge>
                      ) : (
                        <Badge
                          variant="secondary"
                          className="text-[10px] text-muted-foreground font-normal"
                        >
                          未开启
                        </Badge>
                      )}
                      <ChevronDown
                        className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${
                          openCapabilities.local ? "rotate-180" : ""
                        }`}
                      />
                    </div>
                  </button>

                  {openCapabilities.local && (
                    <div className="p-4 pt-3 border-t border-border/40 space-y-3 bg-background/50">
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-card p-3">
                          <div>
                            <div className="text-sm font-medium">文件读写</div>
                            <div className="text-xs text-muted-foreground">
                              允许使用 list/read/write 等本地文件工具，仅限制在当前房间目录。
                            </div>
                          </div>
                          <Switch
                            checked={formData.enableFilesystem}
                            onCheckedChange={(checked) =>
                              setFormData({
                                ...formData,
                                enableFilesystem: checked,
                              })
                            }
                          />
                        </div>
                        <div className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-card p-3">
                          <div>
                            <div className="text-sm font-medium">终端命令</div>
                            <div className="text-xs text-muted-foreground">
                              允许执行本地 shell 命令，仅应授予可信的开发型 Agent。
                            </div>
                          </div>
                          <Switch
                            checked={formData.enableShell}
                            onCheckedChange={(checked) =>
                              setFormData({
                                ...formData,
                                enableShell: checked,
                              })
                            }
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
                <div
                  className={`rounded-xl border transition-all duration-200 overflow-hidden ${
                    openCapabilities.mcp
                      ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10"
                      : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}
                >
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
                        <Badge
                          variant="outline"
                          className="border-sky-300 bg-sky-50 text-sky-700 dark:bg-sky-950/50 dark:text-sky-300 text-[10px] font-medium"
                        >
                          已选 {selectedMcps.length} 个工具
                        </Badge>
                      ) : (
                        <Badge
                          variant="secondary"
                          className="text-[10px] text-muted-foreground font-normal"
                        >
                          未配置
                        </Badge>
                      )}
                      <ChevronDown
                        className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${
                          openCapabilities.mcp ? "rotate-180" : ""
                        }`}
                      />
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
                            <span className="text-xs text-muted-foreground">
                              未添加 MCP 工具，可从下方三种方式选择接入
                            </span>
                          ) : (
                            selectedMcps.map((mcp) => (
                              <Badge
                                key={mcp.name}
                                variant="secondary"
                                className="flex items-center gap-1 py-1 px-2 text-[11px]"
                              >
                                <span className="font-semibold">{mcp.name}</span>
                                <span className="text-[10px] text-muted-foreground opacity-80">
                                  {mcp.url ? "HTTP" : mcp.command || "stdio"}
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
                      <Tabs
                        value={mcpSourceMode}
                        onValueChange={setMcpSourceMode}
                        className="w-full space-y-3"
                      >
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
                                onChange={(e) =>
                                  setLocalMcpSearch(e.target.value)
                                }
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
                              <RefreshCw
                                className={`h-3.5 w-3.5 ${
                                  localMcpsLoading ? "animate-spin" : ""
                                }`}
                              />
                            </Button>
                          </div>

                          <div className="max-h-48 overflow-y-auto space-y-1 rounded-lg border border-border/60 bg-card p-1.5">
                            {filteredLocalMcps.length > 0 ? (
                              filteredLocalMcps.map((mcp) => {
                                const isAdded = selectedMcps.some(
                                  (m) => m.name === mcp.name
                                );
                                return (
                                  <div
                                    key={`${mcp.provider}-${mcp.name}`}
                                    onClick={() => toggleOrAddMcp(mcp)}
                                    className={`flex items-center justify-between p-2 rounded-md border cursor-pointer transition-colors text-xs ${
                                      isAdded
                                        ? "border-sky-300 bg-sky-50/60 dark:bg-sky-950/30"
                                        : "border-transparent hover:bg-muted/40"
                                    }`}
                                  >
                                    <div className="min-w-0 flex-1 pr-2">
                                      <div className="font-medium truncate flex items-center gap-1.5">
                                        <span>{mcp.name}</span>
                                        <Badge
                                          variant="secondary"
                                          className="text-[9px] py-0 px-1 font-normal opacity-80"
                                        >
                                          {mcp.provider || "local"}
                                        </Badge>
                                      </div>
                                      {mcp.description && (
                                        <p className="text-[11px] text-muted-foreground truncate mt-0.5">
                                          {mcp.description}
                                        </p>
                                      )}
                                    </div>
                                    <Button
                                      type="button"
                                      variant={isAdded ? "secondary" : "outline"}
                                      size="sm"
                                      className="h-6 text-[11px] px-2 shrink-0"
                                    >
                                      {isAdded ? "移除" : "添加"}
                                    </Button>
                                  </div>
                                );
                              })
                            ) : (
                              <div className="py-6 text-center text-xs text-muted-foreground">
                                {localMcpsLoading
                                  ? "正在扫描本地 MCP 服务..."
                                  : "未扫描到本地已注册的 MCP 服务"}
                              </div>
                            )}
                          </div>
                        </TabsContent>

                        {/* Tab 2: Eden 内置预设 */}
                        <TabsContent value="builtin" className="space-y-2">
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-48 overflow-y-auto pr-1">
                            {BUILTIN_MCP_PRESETS.map((preset) => {
                              const isAdded = selectedMcps.some(
                                (m) => m.name === preset.name
                              );
                              return (
                                <div
                                  key={preset.id}
                                  onClick={() => toggleOrAddMcp(preset)}
                                  className={`p-2.5 rounded-lg border text-left cursor-pointer transition-colors ${
                                    isAdded
                                      ? "border-sky-300 bg-sky-50/60 dark:bg-sky-950/30"
                                      : "border-border/60 hover:bg-muted/30"
                                  }`}
                                >
                                  <div className="flex items-center justify-between">
                                    <span className="font-medium text-xs">
                                      {preset.title}
                                    </span>
                                    <span className="text-[10px] text-sky-600 dark:text-sky-400 font-medium">
                                      {isAdded ? "已选用" : "+ 添加"}
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-muted-foreground line-clamp-2 mt-1">
                                    {preset.description}
                                  </p>
                                </div>
                              );
                            })}
                          </div>
                        </TabsContent>

                        {/* Tab 3: 自定义配置 */}
                        <TabsContent value="custom" className="space-y-2">
                          <div className="space-y-1.5">
                            <Textarea
                              value={customMcpText}
                              onChange={(e) =>
                                setCustomMcpText(e.target.value)
                              }
                              placeholder="粘贴 Claude Desktop / Cline 中的 mcpServers JSON，或执行指令"
                              rows={3}
                              className="font-mono text-xs bg-background"
                              style={{ boxShadow: "none" }}
                            />
                            {customMcpError && (
                              <p className="text-xs text-destructive">
                                {customMcpError}
                              </p>
                            )}
                            <div className="flex justify-end">
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={parseAndAddCustomMcp}
                                className="h-7 text-xs"
                              >
                                解析并添加
                              </Button>
                            </div>
                          </div>
                        </TabsContent>
                      </Tabs>
                    </div>
                  )}
                </div>

                {/* 模块 3：本地技能 (Skill) 库 */}
                <div
                  className={`rounded-xl border transition-all duration-200 overflow-hidden ${
                    openCapabilities.skill
                      ? "border-primary/40 bg-card shadow-xs ring-1 ring-primary/10"
                      : "border-border/60 bg-muted/20 hover:bg-muted/30"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => toggleCapability("skill")}
                    className="w-full flex items-center justify-between p-3.5 text-left transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                        <Layers className="h-4 w-4" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold flex items-center gap-2">
                          <span>本地技能 (Skill) 库</span>
                        </div>
                        <div className="text-xs text-muted-foreground mt-0.5">
                          挑选从全局、Claude Code 或 Antigravity 扫描到的本地 Skill 指令集
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0 pl-2">
                      {formData.skills.length > 0 ? (
                        <Badge
                          variant="outline"
                          className="border-emerald-300 bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300 text-[10px] font-medium"
                        >
                          已装备 {formData.skills.length} 项
                        </Badge>
                      ) : (
                        <Badge
                          variant="secondary"
                          className="text-[10px] text-muted-foreground font-normal"
                        >
                          未装备
                        </Badge>
                      )}
                      <ChevronDown
                        className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${
                          openCapabilities.skill ? "rotate-180" : ""
                        }`}
                      />
                    </div>
                  </button>

                  {openCapabilities.skill && (
                    <div className="p-4 pt-3 border-t border-border/40 space-y-3 bg-background/50">
                      {/* 已选 Skill 徽章概览 */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span>已装备技能 ({formData.skills.length})</span>
                          {formData.skills.length > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                setFormData((prev) => ({
                                  ...prev,
                                  skills: [],
                                  skill_paths: [],
                                }))
                              }
                              className="text-[11px] text-muted-foreground hover:text-destructive transition-colors"
                            >
                              清空全部
                            </button>
                          )}
                        </div>
                        <div className="min-h-[40px] flex flex-wrap items-center gap-1.5 rounded-lg border border-border/60 bg-card p-2">
                          {formData.skills.length === 0 ? (
                            <span className="text-xs text-muted-foreground">
                              未装备 Skill，可从下方列表中勾选装备
                            </span>
                          ) : (
                            formData.skills.map((skill) => (
                              <Badge
                                key={skill}
                                variant="secondary"
                                className="text-[11px] gap-1 py-0.5 px-2"
                              >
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

            {error && (
              <p className="text-sm text-destructive font-medium">{error}</p>
            )}
          </form>

          {/* 右侧：固定预览面板 */}
          <div className="hidden lg:flex flex-col justify-between p-6 bg-muted/15 overflow-y-auto h-full">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-muted-foreground flex items-center gap-1.5 uppercase tracking-wider">
                  <Sparkles className="h-3.5 w-3.5 text-primary" />
                  实时卡片预览
                </span>
                <span className="text-[10px] text-muted-foreground">
                  与列表所见一致
                </span>
              </div>

              <AgentPreviewCard
                name={formData.name}
                avatar={formData.avatar}
                description={formData.description}
                model={formData.llm_config}
                capabilities={{
                  filesystem: formData.enableFilesystem,
                  shell: formData.enableShell,
                  mcp:
                    selectedMcps.length > 0 ||
                    Boolean(customMcpText.trim()),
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
                    {usableLlmConfigs.find((c) => c.name === formData.llm_config)
                      ?.model || "Eden 内置 · eden-flash"}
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
                      {selectedMcps.length > 0
                        ? `${selectedMcps.length} 个已选`
                        : "未配置"}
                    </span>
                  </div>
                  <div className="col-span-2 truncate">
                    <span>关联技能：</span>
                    <span className="font-medium text-foreground">
                      {formData.skills.length > 0
                        ? `${formData.skills.length} 个已装备 (${formData.skills.join(", ")})`
                        : "未装备"}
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

        {/* 底部固定 Footer */}
        <div className="px-6 py-3.5 border-t border-border/50 shrink-0 bg-background/95 backdrop-blur-xs flex items-center justify-between">
          <div className="text-xs text-muted-foreground">
            {formData.name.trim() ? (
              <span className="text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5 font-medium">
                <CheckCircle2 className="h-3.5 w-3.5" /> 就绪，可立即创建
              </span>
            ) : (
              <span className="text-muted-foreground">
                请在基础信息中输入 Agent 名称
              </span>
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
                  <Plus className="h-4 w-4" />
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

// 别名导出，确保兼容性
export const ConnectPiAgentDialog = CreateAgentModal;
