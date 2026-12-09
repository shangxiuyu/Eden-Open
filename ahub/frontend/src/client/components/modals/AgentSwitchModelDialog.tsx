import React, { useState, useEffect, useMemo, useCallback } from "react";
import { useEdenStore } from "~/store/useEdenStore";
import { MODEL_PROVIDERS } from "@/constants/models";
import { modelsAPI } from "@/services/api/models";
import { agentsAPI } from "@/services/api/agents";
import { liveModelKey, versionsFrom, loadSavedCatalogs, saveCatalogs } from "@/lib/modelCatalog";
import { wsClient } from "~/utils/WebSocketClient";
import { isLifestyleAgent } from "~/utils/lifestyleHub";
import { cn } from "@/lib/utils";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import {
  Brain,
  Check,
  ChevronDown,
  Sparkles,
  Layers,
  Loader2,
  Settings,
  SlidersHorizontal,
  Terminal,
  RefreshCw,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";

function hostOf(url?: string) {
  if (!url) return "";
  try {
    return new URL(url).host;
  } catch {
    return url.replace(/^https?:\/\//, "").split("/")[0];
  }
}

export function resolveAgentDisplayModel(agent?: any): string {
  if (!agent) return "默认模型";

  const isLocalRuntimeV2 = agent.metadata?.channelRuntime?.adapter === "local_runtime_v2";
  const boundConfigName = agent.metadata?.llm_config || agent.llm_config;
  const rawModel = (agent.model || agent.metadata?.model || "").trim();

  // 本地运行时且处于原生模式（未绑定 Eden / 第三方供应商）时，优先展示探测到的本机模型
  if (isLocalRuntimeV2 && (!boundConfigName || boundConfigName === "__native__")) {
    const nativeLocal = String(agent.metadata?.localModel || "").trim();
    if (nativeLocal) {
      if (nativeLocal.startsWith("eden-")) {
        return resolveAgentDisplayModel({
          ...agent,
          model: nativeLocal,
          metadata: { ...agent.metadata, llm_config: "Eden 官方内置大模型", model: nativeLocal },
        });
      }
      return nativeLocal;
    }
  }

  // 1. 如果明确是 Eden 官方层级模型 (eden-main, eden-flash, eden-code, eden-think)
  if (rawModel.startsWith("eden-")) {
    if (rawModel.includes("main") || rawModel.includes("pro")) {
      return "Eden 主力版 (eden-main)";
    }
    if (rawModel.includes("code") || rawModel.includes("coder")) {
      return "Eden 编程版 (eden-code)";
    }
    if (rawModel.includes("think") || rawModel.includes("reasoner")) {
      return "Eden 思考版 (eden-think)";
    }
    return "Eden 极速版 (eden-flash)";
  }

  // 2. 如果有具体的第三方真实模型名（如 deepseek-chat, deepseek-flash, gpt-4o 等），直接展示真实模型名
  if (rawModel && rawModel !== "__auto") {
    return rawModel;
  }

  // 3. 检查绑定的供应商 LLM Config 中的实际配置模型
  if (boundConfigName) {
    if (boundConfigName === "Eden 官方内置大模型" || boundConfigName === "eden") {
      return "Eden 极速版 (eden-flash)";
    }
    const allConfigs = useEdenStore.getState().llmConfigs || [];
    const matched = allConfigs.find((c: any) => c.id === boundConfigName || c.name === boundConfigName);
    if (matched && matched.model) {
      return matched.model;
    }
  }

  // 4. 检查 CLI 探测到的本地模型
  if (agent.metadata?.localModel && typeof agent.metadata.localModel === "string" && agent.metadata.localModel.trim()) {
    const local = agent.metadata.localModel.trim();
    if (local.startsWith("eden-")) {
      return resolveAgentDisplayModel({ ...agent, model: local, metadata: { ...agent.metadata, model: local } });
    }
    return local;
  }

  // 5. 云端或网页端智能体
  const isCloud = agent.category === "cloud" || agent.category === "web" || agent.type === "web";
  if (isCloud) {
    return "Web AI";
  }

  // 6. 客户端原生账号驱动的 ACP 智能体（未绑定 Eden 供应商时显示真实账号模型来源）
  const channelKind = String(agent.metadata?.channelRuntime?.kind || "").toLowerCase();
  const idOrName = `${agent.id || ""} ${agent.name || ""}`.toLowerCase();
  if (channelKind === "antigravity" || idOrName.includes("antigravity")) {
    return "Antigravity 原生模型";
  }
  if (channelKind === "workbuddy" || idOrName.includes("workbuddy")) {
    return "WorkBuddy 原生模型";
  }
  if (channelKind === "deepseek-harness" || idOrName.includes("deepseek-harness") || idOrName.includes("deepseek harness")) {
    return "DeepSeek Harness 原生模型";
  }
  if (channelKind === "minimax-code" || idOrName.includes("minimax-code")) {
    return "MiniMax Code 原生模型";
  }

  return "默认模型";
}

export const ProviderIcon = ({ id, className = "", size = 22 }: { id?: string; className?: string; size?: number }) => {
  const identityMap: Record<string, string> = {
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
  const identity = id ? identityMap[id] || id.charAt(0).toUpperCase() + id.slice(1) : "";

  if (id === "native" || id === "__native__") {
    return (
      <div
        className={cn(
          "flex items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 shrink-0 shadow-2xs",
          className
        )}
        style={{ width: size, height: size }}
      >
        <Terminal className="w-3 h-3" />
      </div>
    );
  }

  if (id === "eden" || id === "Eden 官方内置大模型") {
    return (
      <div
        className={cn(
          "flex items-center justify-center rounded-lg bg-gradient-to-tr from-primary/20 via-primary/10 to-primary/5 text-primary border border-primary/30 shrink-0 shadow-2xs",
          className
        )}
        style={{ width: size, height: size }}
      >
        <Sparkles className="w-3 h-3 text-primary" />
      </div>
    );
  }

  if (id && identityMap[id]) {
    return (
      <div className={cn("flex items-center justify-center overflow-hidden rounded-lg shrink-0 shadow-2xs", className)}>
        <AgentAvatar agentId={id} name={identity} size={size} brandClassName="p-[10%]" textClassName="text-xs font-semibold" />
      </div>
    );
  }

  return (
    <div
      className={cn(
        "flex items-center justify-center rounded-lg bg-muted/60 text-muted-foreground border border-border/80 shrink-0 shadow-2xs",
        className
      )}
      style={{ width: size, height: size }}
    >
      {id === "custom" ? <Settings className="w-3 h-3" /> : <Brain className="w-3 h-3" />}
    </div>
  );
};

interface AgentSwitchModelDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  agent: any;
  onSuccess?: () => void;
}

export function AgentSwitchModelDialog({ open, onOpenChange, agent, onSuccess }: AgentSwitchModelDialogProps) {
  const llmConfigs = useEdenStore((state) => state.llmConfigs);
  const [providerMenuOpen, setProviderMenuOpen] = useState(false);
  const [versionMenuOpen, setVersionMenuOpen] = useState(false);
  const [customModelInput, setCustomModelInput] = useState("");
  const [isCustomMode, setIsCustomMode] = useState(false);

  const [switchConfigId, setSwitchConfigId] = useState<string | null>(null);
  const [switchVersion, setSwitchVersion] = useState("");
  const [liveCatalogs, setLiveCatalogs] = useState<any>(loadSavedCatalogs);
  const [catalogLoadingKey, setCatalogLoadingKey] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const isLocalRuntimeV2 = agent?.metadata?.channelRuntime?.adapter === "local_runtime_v2";
  const [nativeModels, setNativeModels] = useState<Array<{ id: string; label: string; description?: string }>>([]);
  const [nativeCurrentModel, setNativeCurrentModel] = useState<string>("");
  const [nativeSelectedModel, setNativeSelectedModel] = useState<string>("");
  const [nativeCustomModel, setNativeCustomModel] = useState<string>("");
  const [nativeLoading, setNativeLoading] = useState<boolean>(false);
  const [nativeError, setNativeError] = useState<string | null>(null);
  const [nativeProbeError, setNativeProbeError] = useState<string | null>(null);
  const [nativeNeedsAuth, setNativeNeedsAuth] = useState<boolean>(false);

  const NATIVE_PROVIDER_CONFIG = useMemo(
    () => ({
      id: "__native__",
      provider: "native",
      name: `本机 CLI 原生 (${agent?.metadata?.channelRuntime?.kind || agent?.name || "CLI"})`,
      model: "",
      enabled: true,
      isNative: true,
      description: "实时探测本机 CLI 登录账号模型 · 热切换",
    }),
    [agent?.metadata?.channelRuntime?.kind, agent?.name]
  );

  const EDEN_PROVIDER_CONFIG = useMemo(
    () => ({
      id: "Eden 官方内置大模型",
      provider: "eden",
      name: "Eden 官方",
      model: "eden-main",
      enabled: true,
      isOfficial: true,
      description: "Eden Token 驱动 · 开箱即用",
    }),
    []
  );

  const providerConfigs = useMemo(() => {
    const thirdParties = (llmConfigs || []).filter((c: any) => {
      if (!c.enabled) return false;
      const prov = MODEL_PROVIDERS.find((p: any) => p.id === c.provider);
      if (prov && (prov as any).requiresApiKey === false) return true;
      return Boolean(c.hasApiKey || c.apiKey);
    });
    if (isLocalRuntimeV2) {
      return [NATIVE_PROVIDER_CONFIG, EDEN_PROVIDER_CONFIG, ...thirdParties];
    }
    return [EDEN_PROVIDER_CONFIG, ...thirdParties];
  }, [llmConfigs, EDEN_PROVIDER_CONFIG, NATIVE_PROVIDER_CONFIG, isLocalRuntimeV2]);

  const isEdenBuiltinAgent = useMemo(() => {
    const rawName = (agent?.name || "").toLowerCase();
    const rawId = (agent?.id || "").toLowerCase();
    return (
      rawName === "eden" ||
      rawName === "eve" ||
      rawName === "adam" ||
      rawId === "eden" ||
      rawId === "eve" ||
      rawId === "adam" ||
      rawId.startsWith("eden@") ||
      rawId.startsWith("eve@") ||
      rawId.startsWith("adam@") ||
      isLifestyleAgent(agent)
    );
  }, [agent]);

  const sortedProviderConfigs = useMemo(() => {
    const currentConfigName = agent?.metadata?.llm_config || agent?.llm_config;
    let list = [...providerConfigs];
    if (isEdenBuiltinAgent) {
      list = list.filter((c: any) => c.isOfficial || c.id === "Eden 官方内置大模型" || c.id === "eden");
    }
    return list.sort((a: any, b: any) => {
      const aCurrent =
        a.id === currentConfigName ||
        (a.isOfficial && currentConfigName === "Eden 官方内置大模型") ||
        (a.isNative && (!currentConfigName || currentConfigName === "__native__"));
      const bCurrent =
        b.id === currentConfigName ||
        (b.isOfficial && currentConfigName === "Eden 官方内置大模型") ||
        (b.isNative && (!currentConfigName || currentConfigName === "__native__"));
      if (aCurrent !== bCurrent) return aCurrent ? -1 : 1;
      if (Boolean(a.isNative) !== Boolean(b.isNative)) return a.isNative ? -1 : 1;
      if (Boolean(a.isOfficial) !== Boolean(b.isOfficial)) return a.isOfficial ? -1 : 1;
      const aWeight = a.default ? 1 : 0;
      const bWeight = b.default ? 1 : 0;
      return bWeight - aWeight;
    });
  }, [providerConfigs, agent?.metadata?.llm_config, agent?.llm_config, isEdenBuiltinAgent]);

  const selectedConfig = useMemo(() => {
    return providerConfigs.find((c: any) => c.id === switchConfigId) || sortedProviderConfigs[0] || null;
  }, [providerConfigs, sortedProviderConfigs, switchConfigId]);

  const catalogKeyForConfig = (config: any, prov: any) =>
    liveModelKey(prov, { baseUrl: config?.baseUrl });

  const ensureCatalog = useCallback(
    async (config: any) => {
      const prov = config && MODEL_PROVIDERS.find((p: any) => p.id === config.provider);
      if (!prov || (prov as any).id === "custom" || (prov as any).id === "eden") return;
      const key = catalogKeyForConfig(config, prov);
      if (liveCatalogs[key]?.status === "ok") return;
      setCatalogLoadingKey(key);
      try {
        const res: any = await modelsAPI.listProviderModels({
          provider: (prov as any).id,
          baseUrl: config.baseUrl,
          apiKey: config.apiKey,
        });
        if (res.provider && res.provider !== (prov as any).id) return;
        setLiveCatalogs((prev: any) => {
          if (!(res.status === "ok" && res.models?.length)) {
            const cached = prev[key];
            if (!cached?.models?.length) return prev;
            return { ...prev, [key]: { ...cached, status: "cached" } };
          }
          const next = { ...prev, [key]: { ...res, updatedAt: new Date().toISOString() } };
          saveCatalogs(next);
          return next;
        });
      } finally {
        setCatalogLoadingKey((cur) => (cur === key ? null : cur));
      }
    },
    [liveCatalogs]
  );

  const versionsForConfig = useCallback(
    (config: any) => {
      if (!config) return [];
      const prov = MODEL_PROVIDERS.find((p: any) => p.id === config.provider);
      if (!prov) return [];
      if ((prov as any).id === "eden") return (prov as any).versions || [];
      const entry = liveCatalogs[catalogKeyForConfig(config, prov)];
      return versionsFrom(prov, entry);
    },
    [liveCatalogs]
  );

  const availableVersions = useMemo(() => {
    return versionsForConfig(selectedConfig);
  }, [versionsForConfig, selectedConfig]);

  const catalogIsLoading = useMemo(() => {
    if (!selectedConfig) return false;
    const prov = MODEL_PROVIDERS.find((p: any) => p.id === selectedConfig.provider);
    return !!prov && catalogLoadingKey === catalogKeyForConfig(selectedConfig, prov);
  }, [selectedConfig, catalogLoadingKey]);

  const loadNativeModels = useCallback(
    async (refresh = false) => {
      if (!isLocalRuntimeV2 || !agent?.id) return;
      setNativeLoading(true);
      setNativeError(null);
      setNativeProbeError(null);
      setNativeNeedsAuth(false);
      try {
        const resp = await fetch(
          `/api/local-runtime/agents/${encodeURIComponent(agent.id)}/models?refresh=${refresh ? "true" : "false"}`
        );
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        const list = Array.isArray(data.models) ? data.models : [];
        const cur = String(data.currentModel || "").trim();
        const probeErr = typeof data.error === "string" && data.error.trim() ? data.error.trim() : null;
        setNativeModels(list);
        setNativeCurrentModel(cur);
        setNativeSelectedModel(cur || list[0]?.id || "");
        setNativeProbeError(probeErr);
        setNativeNeedsAuth(Boolean(data.needsAuth));
        if (cur) {
          useEdenStore.setState((state: any) => ({
            agents: (state.agents || []).map((a: any) => {
              if (a.id !== agent.id) return a;
              const boundCfg = a.metadata?.llm_config || a.llm_config;
              const isNativeMode = !boundCfg || boundCfg === "__native__";
              return {
                ...a,
                model: isNativeMode ? cur : a.model,
                metadata: {
                  ...(a.metadata || {}),
                  localModel: cur,
                  ...(isNativeMode ? { model: cur } : {}),
                },
              };
            }),
          }));
        }
      } catch (err: any) {
        setNativeError(`探测本机模型失败：${err?.message || "请确认 CLI 已就绪"}`);
      } finally {
        setNativeLoading(false);
      }
    },
    [isLocalRuntimeV2, agent?.id]
  );

  // 当切换供应商时
  const handleSelectProvider = (config: any) => {
    setSwitchConfigId(config.id);
    setProviderMenuOpen(false);
    setIsCustomMode(false);
    setCustomModelInput("");
    setNativeError(null);

    if (config.isNative) {
      if (nativeModels.length === 0 && !nativeLoading) {
        loadNativeModels(false);
      }
      return;
    }

    ensureCatalog(config);

    const versions = versionsForConfig(config);
    const currentModel = agent?.model || agent?.metadata?.model || "";
    const currentConfigName = agent?.metadata?.llm_config || agent?.llm_config || "";

    const versionExists = versions.some((v: any) => v.id === currentModel);
    const preferred =
      (currentConfigName === config.id && currentModel) ||
      (versionExists ? currentModel : null) ||
      config.model ||
      versions[0]?.id ||
      "";
    setSwitchVersion(preferred);
  };

  // 初始化设置
  useEffect(() => {
    if (open && agent) {
      const currentConfigName = agent?.metadata?.llm_config || agent?.llm_config;
      const activeCfg = isEdenBuiltinAgent
        ? sortedProviderConfigs[0] || EDEN_PROVIDER_CONFIG
        : (isLocalRuntimeV2 && (!currentConfigName || currentConfigName === "__native__"))
          ? NATIVE_PROVIDER_CONFIG
          : providerConfigs.find((c: any) => c.id === currentConfigName) ||
            sortedProviderConfigs[0] ||
            providerConfigs[0];
      if (activeCfg) {
        setSwitchConfigId(activeCfg.id);
        if ((activeCfg as any).isNative) {
          loadNativeModels(false);
        } else {
          ensureCatalog(activeCfg);
          const rawModel = agent?.model || agent?.metadata?.model || (activeCfg as any).model || "";
          const currentModel =
            isEdenBuiltinAgent && !String(rawModel).startsWith("eden-")
              ? "eden-flash"
              : rawModel;
          setSwitchVersion(currentModel);
        }
      }
      setIsCustomMode(false);
      setCustomModelInput("");
      setNativeCustomModel("");
      setNativeError(null);
      setProviderMenuOpen(false);
      setVersionMenuOpen(false);
      setIsSubmitting(false);
    }
  }, [open, agent]);

  const activeProviderName = useMemo(() => {
    const raw = agent?.metadata?.llm_config || agent?.llm_config;
    if (isLocalRuntimeV2 && (!raw || raw === "__native__")) return "本机 CLI 原生";
    if (raw === "Eden 官方内置大模型" || raw === "eden") return "Eden 官方";
    const matched = providerConfigs.find((c: any) => c.id === raw || c.name === raw);
    return matched ? matched.name : raw || "默认供应商";
  }, [agent?.metadata?.llm_config, agent?.llm_config, providerConfigs, isLocalRuntimeV2]);

  const activeModelDisplay = useMemo(() => {
    return resolveAgentDisplayModel(agent);
  }, [agent]);

  const currentSelectedVersionMeta = useMemo(() => {
    return availableVersions.find((v: any) => v.id === switchVersion) || null;
  }, [availableVersions, switchVersion]);

  const isNativeSelected = Boolean(selectedConfig?.isNative);

  const handleConfirm = async () => {
    const config: any = providerConfigs.find((c: any) => c.id === switchConfigId);
    if (!config || !agent || isSubmitting) return;

    // 分支 A：本机 CLI 原生模型热切换
    if (config.isNative) {
      const target = (nativeCustomModel.trim() || nativeSelectedModel.trim());
      if (!target) return;
      setIsSubmitting(true);
      setNativeError(null);
      try {
        const resp = await fetch(
          `/api/local-runtime/agents/${encodeURIComponent(agent.id)}/model`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model: target }),
          }
        );
        if (!resp.ok) throw new Error(await resp.text());
        setNativeCurrentModel(target);
        useEdenStore.setState((state: any) => ({
          agents: (state.agents || []).map((a: any) =>
            a.id === agent.id
              ? {
                  ...a,
                  model: target,
                  llm_config: "__native__",
                  metadata: {
                    ...(a.metadata || {}),
                    llm_config: "__native__",
                    localModel: target,
                    model: target,
                  },
                }
              : a
          ),
        }));
        wsClient.send({ type: "get_agents", data: {} });
        onSuccess?.();
        onOpenChange(false);
      } catch (err: any) {
        setNativeError(`切换本机模型失败：${err?.message || "未知错误"}`);
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    // 分支 B：Eden 官方内置大模型 / 第三方自配供应商（BYOK）
    const model = (isCustomMode ? customModelInput : switchVersion).trim();
    const effectiveModel = model || config.model || "";
    setIsSubmitting(true);

    // 1. 本地 Store 原子更新 + 15 秒回滚锁保护
    useEdenStore.getState().updateAgentModel?.(agent.id, {
      llm_config: config.id,
      model: effectiveModel,
    });
    if (agent.name && agent.name !== agent.id) {
      useEdenStore.getState().updateAgentModel?.(agent.name, {
        llm_config: config.id,
        model: effectiveModel,
      });
    }
    if (isLocalRuntimeV2) {
      useEdenStore.setState((state: any) => ({
        agents: (state.agents || []).map((a: any) =>
          a.id === agent.id
            ? {
                ...a,
                model: effectiveModel,
                llm_config: config.id,
                metadata: {
                  ...(a.metadata || {}),
                  llm_config: config.id,
                  model: effectiveModel,
                  localModel: effectiveModel,
                },
              }
            : a
        ),
      }));
    }

    // 2. 发送 WebSocket 消息持久化与后端运行时生效（广播到所有客户端与会话）
    try {
      wsClient.send({
        type: "update_agent_config" as any,
        data: {
          agentId: agent.id,
          updates: { llm_config: config.id, model: effectiveModel },
        },
      });
    } catch (wsErr) {
      console.warn("[AgentSwitchModelDialog] WS update failed:", wsErr);
    }

    // 3. 同时调用 HTTP 接口强行落盘（双保险），即使 WebSocket 慢或者离线也能确保落盘
    try {
      await agentsAPI.updateModel(agent.id, {
        llm_config: config.id,
        model: effectiveModel,
      });
    } catch (httpErr) {
      console.warn("[AgentSwitchModelDialog] HTTP updateModel fallback error:", httpErr);
    } finally {
      setIsSubmitting(false);
      onOpenChange(false);
      onSuccess?.();
    }
  };

  const canConfirm = isNativeSelected
    ? Boolean(nativeCustomModel.trim() || nativeSelectedModel.trim())
    : Boolean(switchConfigId && (isCustomMode ? customModelInput.trim() : switchVersion.trim()));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[460px] p-0 overflow-visible rounded-2xl border border-border/80 shadow-2xl bg-background flex flex-col">
        {/* Compact Clean Header */}
        <div className="px-6 pr-11 py-4 border-b border-border/60 bg-muted/20 rounded-t-2xl">
          <div className="flex items-center justify-between gap-2 min-w-0">
            <DialogTitle className="text-base font-semibold text-foreground flex items-center gap-1.5 leading-none shrink-0">
              <span>切换模型</span>
              <span className="text-xs text-muted-foreground font-normal truncate max-w-[110px]">
                · {agent?.name}
              </span>
            </DialogTitle>
            <DialogDescription className="sr-only">
              为 {agent?.name} 配置模型供应商与版本
            </DialogDescription>

            {/* 当前生效状态展示（纯文本展示） */}
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0 select-none">
              <span className="relative flex h-1.5 w-1.5 shrink-0">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-emerald-500"></span>
              </span>
              <span className="truncate">
                当前：<span className="font-medium text-foreground">{activeProviderName}</span>
                <span className="mx-1 text-muted-foreground/40 font-mono">/</span>
                <span className="font-mono font-semibold text-foreground">{activeModelDisplay}</span>
              </span>
            </div>
          </div>
        </div>

        {/* Core Form Section: 两个级联下拉选择框 */}
        <div className="px-6 py-5 space-y-4">
          {/* 下拉框 1: 选择模型厂商 */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-semibold text-foreground">
                1. 选择模型厂商
              </Label>
              <span className="text-[11px] text-muted-foreground">
                共 {sortedProviderConfigs.length} 个已配置
              </span>
            </div>

            <DropdownMenu open={providerMenuOpen} onOpenChange={setProviderMenuOpen}>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  className={cn(
                    "flex items-center justify-between w-full h-10 px-3 py-2 rounded-lg border bg-background text-foreground text-sm cursor-pointer transition-all select-none shadow-2xs outline-none hover:border-primary/50",
                    providerMenuOpen
                      ? "border-primary ring-2 ring-primary/20 bg-muted/10"
                      : "border-border/80 hover:bg-muted/10"
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <ProviderIcon id={selectedConfig?.provider || selectedConfig?.id} size={22} />
                    <span className="font-medium text-xs truncate">
                      {selectedConfig?.isNative
                        ? selectedConfig.name
                        : selectedConfig?.isOfficial || selectedConfig?.id === "Eden 官方内置大模型"
                          ? "Eden 官方"
                          : selectedConfig?.name || "选择模型厂商"}
                    </span>
                    {selectedConfig?.isNative && (
                      <Badge variant="outline" className="text-[9px] px-1.5 py-0 h-4 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30 shrink-0">
                        原生
                      </Badge>
                    )}
                    {selectedConfig?.isOfficial && (
                      <Badge variant="outline" className="text-[9px] px-1.5 py-0 h-4 bg-primary/10 text-primary border-primary/30 shrink-0">
                        内置
                      </Badge>
                    )}
                    {selectedConfig && !selectedConfig.isNative && (
                      <span className="text-[11px] text-muted-foreground font-mono truncate hidden sm:inline">
                        ({selectedConfig.isOfficial ? "Token 驱动" : hostOf(selectedConfig.baseUrl) || "官方端点"})
                      </span>
                    )}
                  </div>
                  <ChevronDown
                    className={cn(
                      "w-4 h-4 text-muted-foreground transition-transform duration-200 shrink-0 ml-2",
                      providerMenuOpen && "rotate-180 text-primary"
                    )}
                  />
                </button>
              </DropdownMenuTrigger>

              <DropdownMenuContent
                align="start"
                sideOffset={4}
                className="w-[var(--radix-dropdown-menu-trigger-width)] min-w-[320px] max-h-[300px] overflow-y-auto rounded-lg border border-border/80 bg-popover/98 backdrop-blur-md shadow-2xl p-1 z-[100]"
              >
                {sortedProviderConfigs.map((c: any) => {
                  const isSelected = switchConfigId === c.id;
                  const currentCfg = agent?.metadata?.llm_config || agent?.llm_config;
                  const isCurrent = c.isNative
                    ? (!currentCfg || currentCfg === "__native__")
                    : currentCfg === c.id;
                  return (
                    <DropdownMenuItem
                      key={c.id}
                      onClick={() => handleSelectProvider(c)}
                      className={cn(
                        "flex items-center justify-between py-2 px-2.5 rounded-md cursor-pointer transition-colors text-xs select-none",
                        isSelected ? "bg-primary/15 text-primary font-medium" : "hover:bg-muted/60 text-foreground"
                      )}
                    >
                      <div className="flex items-center gap-2.5 min-w-0 flex-1">
                        <ProviderIcon id={c.provider || c.id} size={20} />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate font-medium">
                              {c.isNative
                                ? c.name
                                : c.isOfficial || c.id === "Eden 官方内置大模型"
                                  ? "Eden 官方"
                                  : c.name}
                            </span>
                            {c.isNative && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/25">
                                原生
                              </Badge>
                            )}
                            {c.isOfficial && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 bg-primary/10 text-primary border-primary/20">
                                内置
                              </Badge>
                            )}
                            {isCurrent && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 text-muted-foreground border-border">
                                生效中
                              </Badge>
                            )}
                          </div>
                          <div className="text-[10px] text-muted-foreground truncate font-mono mt-0.5">
                            {c.isNative
                              ? c.description
                              : c.isOfficial
                                ? "Eden Token 驱动 · 免配置"
                                : hostOf(c.baseUrl) || "官方默认端点"}
                          </div>
                        </div>
                      </div>
                      {isSelected && <Check className="w-4 h-4 text-primary shrink-0 ml-2" />}
                    </DropdownMenuItem>
                  );
                })}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>

          {/* 下拉框 2: 选择具体版本（原生 CLI 实时探测 vs Eden/第三方渠道目录） */}
          {isNativeSelected ? (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                  <span>2. 选择本机 CLI 模型</span>
                  {nativeLoading && (
                    <span className="text-[10px] font-normal text-muted-foreground flex items-center gap-1">
                      <Loader2 className="w-3 h-3 animate-spin text-primary" />
                      探测中…
                    </span>
                  )}
                </Label>
                <button
                  type="button"
                  disabled={nativeLoading}
                  onClick={() => loadNativeModels(true)}
                  className="inline-flex items-center gap-1 text-[11px] text-primary hover:underline disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className={cn("w-3 h-3", nativeLoading && "animate-spin")} />
                  <span>重新探测</span>
                </button>
              </div>

              {nativeError && (
                <div className="text-xs text-rose-500 bg-rose-500/10 border border-rose-500/20 rounded-lg px-3 py-2">
                  {nativeError}
                </div>
              )}

              {nativeProbeError && (
                <div className="text-[11px] leading-relaxed text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/25 rounded-lg px-3 py-2 space-y-1">
                  <div className="font-medium">
                    {nativeNeedsAuth ? "本机 CLI 尚未登录，无法拉取原生模型列表" : "本机 CLI 未能返回模型列表"}
                  </div>
                  <div className="font-mono text-[10px] opacity-85 break-all">{nativeProbeError}</div>
                  <div className="text-muted-foreground pt-0.5">
                    可在终端完成登录后点「重新探测」，或直接在上方切换为「Eden 官方」/「第三方供应商」免登录使用。
                  </div>
                </div>
              )}

              <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
                {nativeLoading && nativeModels.length === 0 ? (
                  <div className="flex items-center justify-center py-6 text-xs text-muted-foreground gap-2">
                    <Loader2 className="size-4 animate-spin" />
                    <span>正在向本机 CLI 探测可用模型...</span>
                  </div>
                ) : nativeModels.length > 0 ? (
                  nativeModels.map((m) => {
                    const active = !nativeCustomModel.trim() && nativeSelectedModel === m.id;
                    const isCur = nativeCurrentModel === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => {
                          setNativeSelectedModel(m.id);
                          setNativeCustomModel("");
                        }}
                        className={cn(
                          "w-full text-left px-3 py-2 rounded-lg border text-xs transition-colors flex items-center justify-between gap-2 cursor-pointer",
                          active
                            ? "border-primary bg-primary/8 text-foreground"
                            : "border-border/60 hover:bg-muted/40 text-foreground"
                        )}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono font-medium truncate">{m.label || m.id}</span>
                            {isCur && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 text-muted-foreground border-border shrink-0">
                                当前
                              </Badge>
                            )}
                          </div>
                          {m.description && (
                            <div className="text-[11px] text-muted-foreground truncate mt-0.5">
                              {m.description}
                            </div>
                          )}
                        </div>
                        {active && <Check className="size-4 text-primary shrink-0" />}
                      </button>
                    );
                  })
                ) : !nativeProbeError ? (
                  <div className="text-xs text-muted-foreground py-3 text-center">
                    该 CLI 未返回静态列表，可在下方直接输入模型 ID，或切换为 Eden 官方 / 第三方渠道。
                  </div>
                ) : null}
              </div>

              <Input
                value={nativeCustomModel}
                onChange={(e) => setNativeCustomModel(e.target.value)}
                placeholder="或手动输入本机 CLI 模型 ID（可选）"
                className="h-9 text-xs font-mono"
              />
            </div>
          ) : (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                  <span>2. 选择具体模型版本</span>
                  {catalogIsLoading && (
                    <span className="text-[10px] font-normal text-muted-foreground flex items-center gap-1">
                      <Loader2 className="w-3 h-3 animate-spin text-primary" />
                      拉取最新目录…
                    </span>
                  )}
                </Label>
                <span className="text-[11px] text-muted-foreground">
                  {isCustomMode ? "自定义输入模式" : `共 ${availableVersions.length} 个可用版本`}
                </span>
              </div>

              {/* Version Select Trigger or Custom Input */}
              {isCustomMode ? (
                <div className="space-y-1.5">
                  <div className="relative flex items-center">
                    <Input
                      value={customModelInput}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                        setCustomModelInput(e.target.value);
                        setSwitchVersion(e.target.value);
                      }}
                      placeholder="输入具体的模型型号 ID（如 gpt-4o-mini 或 deepseek-chat）"
                      className="h-10 text-xs font-mono pr-20 bg-background"
                      autoFocus
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsCustomMode(false);
                        setSwitchVersion(availableVersions[0]?.id || "");
                      }}
                      className="absolute right-1.5 h-7 px-2 text-[11px] text-muted-foreground hover:text-foreground"
                    >
                      从列表选择
                    </Button>
                  </div>
                </div>
              ) : (
                <DropdownMenu open={versionMenuOpen} onOpenChange={setVersionMenuOpen}>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      className={cn(
                        "flex items-center justify-between w-full h-10 px-3 py-2 rounded-lg border bg-background text-foreground text-sm cursor-pointer transition-all select-none shadow-2xs outline-none hover:border-primary/50",
                        versionMenuOpen
                          ? "border-primary ring-2 ring-primary/20 bg-muted/10"
                          : "border-border/80 hover:bg-muted/10"
                      )}
                    >
                      <div className="flex items-center gap-2 min-w-0 flex-1">
                        <div className="p-1 rounded-md bg-primary/10 text-primary border border-primary/20 shrink-0">
                          <Layers className="w-3.5 h-3.5" />
                        </div>
                        <div className="flex items-center gap-1.5 min-w-0 flex-1">
                          <span className="font-mono text-xs font-medium truncate">
                            {currentSelectedVersionMeta?.name || switchVersion || "请选择模型版本"}
                          </span>
                          {currentSelectedVersionMeta?.tag && (
                            <Badge variant="outline" className="text-[9px] px-1.5 py-0 h-4 bg-primary/10 text-primary border-primary/25 shrink-0">
                              {currentSelectedVersionMeta.tag}
                            </Badge>
                          )}
                          {currentSelectedVersionMeta?.rate && (
                            <span className="text-[10px] text-muted-foreground shrink-0 font-mono">
                              ({currentSelectedVersionMeta.rate})
                            </span>
                          )}
                        </div>
                      </div>
                      <ChevronDown
                        className={cn(
                          "w-4 h-4 text-muted-foreground transition-transform duration-200 shrink-0 ml-2",
                          versionMenuOpen && "rotate-180 text-primary"
                        )}
                      />
                    </button>
                  </DropdownMenuTrigger>

                  <DropdownMenuContent
                    align="start"
                    sideOffset={4}
                    className="w-[var(--radix-dropdown-menu-trigger-width)] min-w-[320px] max-h-[300px] overflow-y-auto rounded-lg border border-border/80 bg-popover/98 backdrop-blur-md shadow-2xl p-1 z-[100]"
                  >
                    {availableVersions.length > 0 ? (
                      availableVersions.map((v: any) => {
                        const isSelected = switchVersion === v.id;
                        const isCurrent = activeModelDisplay.trim() === v.id.trim() || activeModelDisplay.trim() === (v.name || "").trim();
                        return (
                          <DropdownMenuItem
                            key={v.id}
                            onClick={() => {
                              setSwitchVersion(v.id);
                              setVersionMenuOpen(false);
                            }}
                            className={cn(
                              "flex items-center justify-between py-2 px-2.5 rounded-md cursor-pointer transition-colors text-xs select-none",
                              isSelected ? "bg-primary/15 text-primary font-medium" : "hover:bg-muted/60 text-foreground"
                            )}
                          >
                            <div className="min-w-0 flex-1 pr-2">
                              <div className="flex items-center gap-1.5">
                                <span className="font-mono text-xs truncate">
                                  {v.name || v.id}
                                </span>
                                {v.tag && (
                                  <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 bg-primary/10 text-primary border-primary/20">
                                    {v.tag}
                                  </Badge>
                                )}
                                {v.rate && (
                                  <span className="text-[10px] text-muted-foreground font-mono">
                                    {v.rate}
                                  </span>
                                )}
                                {isCurrent && (
                                  <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5 text-muted-foreground border-border">
                                    当前
                                  </Badge>
                                )}
                              </div>
                              {(v.desc || v.description) && (
                                <div className="text-[10px] text-muted-foreground truncate mt-0.5">
                                  {v.desc || v.description}
                                </div>
                              )}
                            </div>
                            {isSelected && <Check className="w-4 h-4 text-primary shrink-0" />}
                          </DropdownMenuItem>
                        );
                      })
                    ) : (
                      <div className="text-center py-4 text-xs text-muted-foreground">暂无可用版本</div>
                    )}

                    <DropdownMenuSeparator />

                    {/* 自定义输入选项 */}
                    <DropdownMenuItem
                      onClick={() => {
                        setIsCustomMode(true);
                        setCustomModelInput(switchVersion);
                        setVersionMenuOpen(false);
                      }}
                      className="flex items-center gap-2 py-2 px-2.5 rounded-md text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                    >
                      <SlidersHorizontal className="w-3.5 h-3.5 text-primary" />
                      <span>自定义输入其他模型型号 ID…</span>
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <DialogFooter className="px-6 py-3.5 border-t border-border/60 bg-muted/20 flex sm:justify-end gap-2 rounded-b-2xl">
          <Button
            variant="outline"
            size="sm"
            onClick={() => onOpenChange(false)}
            disabled={isSubmitting}
            className="rounded-lg"
          >
            取消
          </Button>
          <Button
            size="sm"
            onClick={handleConfirm}
            disabled={!canConfirm || isSubmitting}
            className="rounded-lg px-5 bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm"
          >
            {isSubmitting ? (
              <span className="flex items-center gap-1.5">
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                切换中…
              </span>
            ) : isNativeSelected ? (
              "立即热切换"
            ) : (
              "确认切换"
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
