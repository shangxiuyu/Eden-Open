/**
 * [INPUT]: 依赖 @/components/ui (card, button, input, dialog, badge, label)，framer-motion、@/lib/motion、lucide-react
 * [OUTPUT]: 对外提供 ModelsPage 页面组件
 * [POS]: pages/ 的模型管理页
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import React, { useState, useEffect, useMemo, useCallback } from "react";
import { motion } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { pageTransition, fadeInUp } from "@/lib/motion";
import { useNavigate } from "react-router-dom";
import {
  Settings,
  Brain,
  Check,
  Plus,
  ScanLine,
  Activity,
  Loader2,
  X,
  Eye,
  EyeOff,
  Trash2,
  Sparkles,
  Coins,
  ArrowRight,
  Zap,
} from "lucide-react";

import { MODEL_PROVIDERS, EDEN_OFFICIAL_PROVIDER } from "../constants/models";
import { useEdenStore } from "../store/useEdenStore";
import { useWalletStore } from "../store/walletStore";
import { modelsAPI } from "../services/api/models";
import {
  liveModelKey,
  loadSavedCatalogs,
  saveCatalogs,
  versionsFrom,
} from "../lib/modelCatalog";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { MobileIconButton } from "@/components/common/MobileIconButton";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import SearchField from "@/components/common/SearchField";
import { fuzzyMatchFields } from "@/utils/fuzzySearch";
import { AgentAvatar } from "@/components/common/AgentAvatar";

// "https://api.deepseek.com/v1" -> "api.deepseek.com"
const hostOf = (url) => {
  if (!url) return "";
  try {
    return new URL(url).host;
  } catch {
    return url.replace(/^https?:\/\//, "").split("/")[0];
  }
};

// Local desktop mode may include apiKey so the owner can reveal it on demand.
// Hosted mode only sends hasApiKey and keeps the secret server-side.
const hasConfiguredApiKey = (config) => Boolean(config?.hasApiKey || config?.apiKey);

// A config only answers requests when it carries a key — unless the provider
// never needed one. Entries that reference an environment variable have no
// stored key and resolve theirs server-side, so they count as keyless here.
const providerNeedsNoKey = (providerId) => {
  const provider = MODEL_PROVIDERS.find((p) => p.id === providerId);
  return !provider || provider.requiresApiKey === false;
};
const isConfigReady = (config) =>
  providerNeedsNoKey(config?.provider) || hasConfiguredApiKey(config);

// Says which variable to set when there is one, instead of the flat
// "unconfigured" a user cannot act on.
const missingKeyLabel = (config) =>
  config?.apiKeyEnv ? `未设置 $${config.apiKeyEnv}` : "未配置密钥";

const nextConfigName = (provider, configs = []) => {
  const existing = new Set(configs.map((config) => String(config.name || "").toLowerCase()));
  if (!existing.has(provider.name.toLowerCase())) return provider.name;

  let suffix = 2;
  while (existing.has(`${provider.name} ${suffix}`.toLowerCase())) suffix += 1;
  return `${provider.name} ${suffix}`;
};

const ProviderIcon = ({ id, className = "" }) => {
  if (id === "eden") {
    return (
      <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/15 text-primary ${className}`}>
        <Sparkles className="h-4 w-4" />
      </div>
    );
  }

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
  const identity = identityMap[id];

  if (identity) {
    return (
      <div className={`flex items-center justify-center overflow-hidden rounded-full ${className}`}>
        <AgentAvatar agentId={id} name={identity} size={36} brandClassName="p-[10%]" textClassName="text-base" />
      </div>
    );
  }

  return id === "custom" ? <Settings className={className} /> : <Brain className={className} />;
};

// 只读版本目录：优先展示 Eden 维护的推荐版本，不可选/不绑定。
// 模型页只负责"目录"，真正给 Agent 选版本在 Agent 详情页进行。
const VersionCatalog = ({ versions, loading, live, detail, syncError, source = "curated" }) => {
  const top = (versions || []).slice(0, 10);
  const liveRequestFailed = !loading && Boolean(syncError || (!live && detail));
  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between">
        <Label>可用模型版本</Label>
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] text-muted-foreground inline-flex items-center gap-1">
            {loading ? (
              <><Loader2 className="w-3 h-3 animate-spin" /> 正在获取最新模型…</>
            ) : source === "live" && live ? (
              <span className="text-emerald-500">● 实时目录 · 前 {top.length}</span>
            ) : source === "cached" ? (
              <span title={detail}>○ 已保存目录 · 前 {top.length}</span>
            ) : liveRequestFailed ? (
              <span className="text-amber-500" title={detail}>○ 未同步实时目录</span>
            ) : (
              <span title={detail || "Eden 推荐版本列表"}>○ 推荐列表 · 前 {top.length}</span>
            )}
          </span>
        </div>
      </div>
      {liveRequestFailed && (
        <p className="text-[11px] text-amber-600 dark:text-amber-400">
          刷新未成功：{syncError || detail}，当前显示{source === "cached" ? "上次保存的目录" : "推荐列表"}。
        </p>
      )}
      <div className="grid max-h-[180px] grid-cols-1 gap-1.5 overflow-y-auto rounded-lg border border-border bg-muted/20 p-1">
        {top.map(v => (
          <div
            key={v.id}
            className="flex items-center justify-between px-3 py-2 rounded-lg text-sm text-foreground"
          >
            <span className="truncate">{v.name}</span>
            <span className="shrink-0 ml-2 text-[11px] font-mono text-muted-foreground">{v.id}</span>
          </div>
        ))}
      </div>
      <p className="text-[11px] text-muted-foreground">
        仅作目录展示。具体版本在各 Agent 详情页选择切换。
      </p>
    </div>
  );
};

export function ModelsContent({ setMobileHeaderActions = null } = {}) {
  const navigate = useNavigate();
  const { balance, fetchWallet } = useWalletStore();
  const llmConfigs = useEdenStore((state) => state.llmConfigs);

  useEffect(() => {
    fetchWallet();
  }, [fetchWallet]);
  const updateLlmConfig = useEdenStore((state) => state.updateLlmConfig);
  const addLlmConfig = useEdenStore((state) => state.addLlmConfig);
  const deleteLlmConfig = useEdenStore((state) => state.deleteLlmConfig);
  const getLlmConfigs = useEdenStore((state) => state.getLlmConfigs);
  const llmHealth = useEdenStore((state) => state.llmHealth);
  const scanLocalModels = useEdenStore((state) => state.scanLocalModels);
  const probeLlmConfigs = useEdenStore((state) => state.probeLlmConfigs);
  const lastScanResult = useEdenStore((state) => state.lastScanResult);
  const setLastScanResult = useEdenStore((state) => state.setLastScanResult);
  const [searchQuery, setSearchQuery] = useState("");
  const [scanning, setScanning] = useState(false);
  const [probing, setProbing] = useState(false);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const useMobileHeaderActions = !!setMobileHeaderActions;
  const probedOnce = React.useRef(false);
  const [configDialogOpen, setConfigDialogOpen] = useState(false);
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [edenDialogOpen, setEdenDialogOpen] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState(null);
  const [editingModel, setEditingModel] = useState(null);
  const [revealedApiKeys, setRevealedApiKeys] = useState(() => new Set());
  const [keyDrafts, setKeyDrafts] = useState({});
  // 实时模型目录：成功结果会持久化，以便重启或临时离线时仍能展示最近同步的版本。
  const [liveModels, setLiveModels] = useState(loadSavedCatalogs);
  const [modelsLoading, setModelsLoading] = useState(false);
  const autoSyncedConfigs = React.useRef(new Set());

  const [newModel, setNewModel] = useState({
    name: "",
    provider: "openai",
    model: "",
    baseUrl: "",
    apiKey: "",
    enabled: true,
  });

  useEffect(() => {
    getLlmConfigs();
  }, []);

  // Auto-probe connectivity once configs first arrive, so the cards show
  // their 🟢/🔴 status without the user having to click "检测连接".
  useEffect(() => {
    if (!probedOnce.current && (llmConfigs || []).length > 0) {
      probedOnce.current = true;
      probeLlmConfigs();
    }
  }, [llmConfigs]);

  const handleScan = useCallback(() => {
    setScanning(true);
    setLastScanResult({
      discovered: 0,
      imported: [],
      skipped: 0,
      status: "scanning",
    });
    scanLocalModels();
    // The list + scan result arrive via WS; re-probe shortly after import.
    setTimeout(() => {
      setScanning(false);
      probeLlmConfigs();
    }, 1500);
  }, [probeLlmConfigs, scanLocalModels, setLastScanResult]);

  const handleProbe = useCallback(() => {
    setProbing(true);
    probeLlmConfigs();
    setTimeout(() => setProbing(false), 2500);
  }, [probeLlmConfigs]);

  useEffect(() => {
    if (!setMobileHeaderActions) return undefined;
    setMobileHeaderActions(
      <div className="flex items-center gap-1">
        <MobileSearchButton
          onClick={() => setMobileSearchOpen((open) => !open)}
          active={mobileSearchOpen || !!searchQuery}
          label="搜索模型"
        />
        <MobileIconButton
          icon={ScanLine}
          onClick={handleScan}
          loading={scanning}
          label="扫描本地模型配置"
        />
        <MobileIconButton
          icon={Activity}
          onClick={handleProbe}
          disabled={probing || (llmConfigs || []).length === 0}
          loading={probing}
          label="检测连接"
        />
      </div>
    );
    return () => setMobileHeaderActions(null);
  }, [
    setMobileHeaderActions,
    mobileSearchOpen,
    searchQuery,
    scanning,
    probing,
    llmConfigs,
    handleScan,
    handleProbe,
  ]);

  // Map a probe status to a colored dot + human label.
  const healthDot = (status) => {
    switch (status) {
      case "ok": return { color: "bg-emerald-500", label: "连接正常", ring: "shadow-[0_0_0_3px_rgba(16,185,129,0.15)]" };
      case "auth_failed": return { color: "bg-rose-500", label: "密钥无效或已过期", ring: "shadow-[0_0_0_3px_rgba(244,63,94,0.15)]" };
      case "proxy_error": return { color: "bg-rose-500", label: "代理不可用", ring: "shadow-[0_0_0_3px_rgba(244,63,94,0.15)]" };
      case "unreachable": return { color: "bg-rose-500", label: "无法连接", ring: "shadow-[0_0_0_3px_rgba(244,63,94,0.15)]" };
      case "no_balance": return { color: "bg-amber-500", label: "余额不足或配额超限", ring: "shadow-[0_0_0_3px_rgba(245,158,11,0.15)]" };
      case "error": return { color: "bg-amber-500", label: "连接异常", ring: "shadow-[0_0_0_3px_rgba(245,158,11,0.15)]" };
      default: return null;
    }
  };

  // Build a lookup: provider id → list of configured llmConfigs
  const configuredByProvider = useMemo(() => {
    const map = {};
    (llmConfigs || []).forEach(cfg => {
      const pid = cfg.provider || "custom";
      if (!map[pid]) map[pid] = [];
      map[pid].push(cfg);
    });
    return map;
  }, [llmConfigs]);

  // 判定某 provider 的「使用状态」：-1=Eden官方(绝对置顶) 0=使用中(已启用且可用) 1=已配置(未启用/缺密钥) 2=未配置
  const providerRank = (p) => {
    if (p.id === "eden") return -1;
    const configs = configuredByProvider[p.id] || [];
    if (configs.length === 0) return 2;
    const active = configs.find(c => c.enabled) || configs[0];
    const usable = active?.enabled && (p.requiresApiKey === false || hasConfiguredApiKey(active));
    return usable ? 0 : 1;
  };

  // Filter providers by search，并按使用状态排序：Eden(首位) → 使用中 → 已配置 → 未配置
  const filteredProviders = useMemo(() => {
    const q = searchQuery.trim();
    const matched = MODEL_PROVIDERS.filter(p =>
      fuzzyMatchFields([p.name, p.description], q)
    );
    // 保留同档内的原始顺序（stable sort）
    return matched
      .map((p, i) => ({ p, i }))
      .sort((a, b) => {
        const ra = providerRank(a.p);
        const rb = providerRank(b.p);
        return ra !== rb ? ra - rb : a.i - b.i;
      })
      .map(({ p }) => p);
  }, [searchQuery, configuredByProvider]);

  // Keyless placeholders (entries that only declare an environment variable)
  // are stored configs but not usable providers, so they must not inflate this.
  const configuredCount = (llmConfigs || []).filter(isConfigReady).length;
  const enabledCount = (llmConfigs || []).filter(m => m.enabled && isConfigReady(m)).length;

  // Pull the live model catalog for a provider from its /models endpoint.
  // Cached per provider for the page lifetime; on failure the dialog falls back
  // to the static versions in constants/models.js.
  const loadProviderModels = async (provider, override = {}, force = false) => {
    if (!provider || provider.id === "custom") return;
    const key = liveModelKey(provider, override);
    if (!force && liveModels[key]?.status === "ok") return; // already have a live list
    setModelsLoading(true);
    try {
      const res = await modelsAPI.listProviderModels({
        provider: provider.id,
        baseUrl: override.baseUrl,
        apiKey: override.apiKey,
      });
      if (res.provider && res.provider !== provider.id) return;
      setLiveModels(prev => {
        if (res.status === "ok" && res.models?.length) {
          const next = { ...prev, [key]: { ...res, updatedAt: new Date().toISOString() } };
          saveCatalogs(next);
          return next;
        }
        const cached = prev[key];
        if (cached?.models?.length) {
          return { ...prev, [key]: { ...cached, status: "cached", syncError: res.detail || "请求失败" } };
        }
        return { ...prev, [key]: res };
      });
    } catch {
      setLiveModels(prev => ({ ...prev, [key]: { status: "error", models: [], detail: "请求失败" } }));
    } finally {
      setModelsLoading(false);
    }
  };

  // A configured provider is refreshed once whenever the model page opens.
  // The persisted result becomes the fallback if the next connection fails.
  useEffect(() => {
    for (const config of llmConfigs || []) {
      if (!config?.provider || !hasConfiguredApiKey(config)) continue;
      const provider = MODEL_PROVIDERS.find(p => p.id === config.provider);
      if (!provider) continue;
      const key = liveModelKey(provider, { baseUrl: config.baseUrl });
      if (autoSyncedConfigs.current.has(key)) continue;
      autoSyncedConfigs.current.add(key);
      loadProviderModels(provider, { baseUrl: config.baseUrl }, true);
    }
  }, [llmConfigs]);

  // Prefer the most recently saved live catalog; static entries remain the
  // offline fallback when the provider has never been synced successfully.
  const versionsFor = (provider, override = {}) =>
    versionsFrom(provider, liveModels[liveModelKey(provider, override)]);

  const versionSourceFor = (provider, override = {}) => {
    const key = liveModelKey(provider, override);
    const live = liveModels[key];
    if (live?.status === "ok" && live.models?.length) return "live";
    if (live?.status === "cached" && live.models?.length) return "cached";
    if (provider?.versions?.length) return "curated";
    return live?.status === "ok" && live.models?.length ? "live" : "none";
  };

  // Open 'add' dialog for a provider (unconfigured)
  const openAddDialog = (provider) => {
    setSelectedProvider(provider);
    setNewModel({
      name: nextConfigName(provider, configuredByProvider[provider.id] || []),
      provider: provider.id,
      model: provider.defaultModel || (provider.versions[0]?.id ?? ""),
      baseUrl: provider.baseUrl,
      apiKey: "",
      enabled: true,
    });
    setAddDialogOpen(true);
  };

  // Open the provider dialog with one editable draft per configured API key.
  const openEditDialog = (configuredModel) => {
    const providerConfigs = configuredByProvider[configuredModel.provider] || [configuredModel];
    setEditingModel({ ...configuredModel });
    setKeyDrafts(
      Object.fromEntries(providerConfigs.map((config) => [config.id, config.apiKey || ""])),
    );
    const prov = MODEL_PROVIDERS.find(p => p.id === configuredModel.provider) || MODEL_PROVIDERS.find(p => p.id === "custom");
    setSelectedProvider(prov);
    setConfigDialogOpen(true);
  };

  const handleAdd = () => {
    const name = newModel.name.trim();
    if (newModel.provider !== "custom" && !newModel.apiKey) {
      const provDef = MODEL_PROVIDERS.find(p => p.id === newModel.provider);
      if (provDef?.requiresApiKey !== false) return; // Ollama doesn't need key
    }
    if (!name || !newModel.model) return;
    addLlmConfig({ ...newModel, name, apiKey: newModel.apiKey.trim() });
    setAddDialogOpen(false);
  };

  const handleUpdate = () => {
    for (const config of configsForEditProvider) {
      const draft = keyDrafts[config.id];
      if (draft === undefined) continue;
      const replacementKey = draft.trim();
      if (replacementKey && replacementKey !== config.apiKey) {
        updateLlmConfig(config.id, { apiKey: replacementKey });
      }
    }
    setConfigDialogOpen(false);
  };

  const handleDelete = (config) => {
    if (confirm(`确定要删除“${config.name}”吗？`)) {
      deleteLlmConfig(config.id);
      setKeyDrafts((drafts) => {
        const next = { ...drafts };
        delete next[config.id];
        return next;
      });
      if (config.id === editingModel?.id) {
        const nextConfig = configsForEditProvider.find((item) => item.id !== config.id);
        if (nextConfig) setEditingModel({ ...nextConfig });
        else setConfigDialogOpen(false);
      }
    }
  };

  const toggleApiKeyVisibility = (configId) => {
    setRevealedApiKeys((visible) => {
      const next = new Set(visible);
      if (next.has(configId)) next.delete(configId);
      else next.add(configId);
      return next;
    });
  };

  const providerForAdd = selectedProvider;
  const providerForEdit = useMemo(() => {
    if (!editingModel) return null;
    return (
      MODEL_PROVIDERS.find(p => p.id === editingModel.provider) ||
      MODEL_PROVIDERS.find(p => p.id === "custom")
    );
  }, [editingModel]);
  const configsForEditProvider = editingModel
    ? (configuredByProvider[editingModel.provider] || [])
    : [];
  const editLiveKey = liveModelKey(providerForEdit, {
    baseUrl: editingModel?.baseUrl,
  });

  return (
    <div className={`flex flex-col ${useMobileHeaderActions ? "gap-3" : "gap-4"}`}>
      {/* 工具栏 */}
      <div
        className={`z-30 flex flex-wrap items-center gap-3 border-b border-border bg-background [-webkit-app-region:no-drag] ${
          useMobileHeaderActions
            ? "-mx-4 px-4 pb-2 pt-0 md:sticky md:top-0 md:-mx-6 md:flex-nowrap md:px-6 md:py-4"
            : "sticky top-0 -mx-5 px-5 py-4 md:-mx-6 md:flex-nowrap md:px-6"
        }`}
      >
        <div
          className={`relative min-w-0 flex-1 ${
            useMobileHeaderActions
              ? mobileSearchOpen
                ? "w-full"
                : "hidden md:block"
              : "w-full max-w-xs"
          }`}
        >
          <SearchField
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="搜索模型提供商..."
            onClear={() => setSearchQuery("")}
            className="w-full bg-card/80"
            inputClassName="text-sm"
          />
        </div>
        <div className={`${useMobileHeaderActions ? "hidden md:flex" : "flex"} items-center gap-2`}>
          <Button
            variant="outline"
            size="icon"
            className="h-9 w-9 rounded-lg border-border bg-card p-0"
            onClick={handleScan}
            disabled={scanning}
            title="扫描本机环境变量与 CLI 工具配置，自动导入已配置的模型"
          >
            {scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : <ScanLine className="h-4 w-4" />}
          </Button>
          <Button
            variant="outline"
            size="icon"
            className="h-9 w-9 rounded-lg border-border bg-card p-0"
            onClick={handleProbe}
            disabled={probing || (llmConfigs || []).length === 0}
            title="向各家发送一个最小请求，检测密钥是否有效、是否有余额"
          >
            {probing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Activity className="h-4 w-4" />}
          </Button>
        </div>
        <div className={`${useMobileHeaderActions ? "w-full text-right md:ml-auto md:w-auto" : "ml-auto"} whitespace-nowrap text-xs text-muted-foreground`}>
          {configuredCount} 个已配置 · {enabledCount} 启用
        </div>
      </div>

      {/* 扫描结果摘要 */}
      {lastScanResult && (
        <div className={`flex items-start gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
          lastScanResult.status === "error"
            ? "border-destructive/25 bg-destructive/10 text-destructive"
            : "border-border bg-muted/40"
        }`}>
          {lastScanResult.status === "scanning" ? (
            <Loader2 className="w-4 h-4 mt-0.5 shrink-0 animate-spin text-primary" />
          ) : (
            <ScanLine className={`w-4 h-4 mt-0.5 shrink-0 ${lastScanResult.status === "error" ? "text-destructive" : "text-primary"}`} />
          )}
          <div className="flex-1 min-w-0">
            <span className="font-medium">
              {lastScanResult.status === "scanning"
                ? "正在扫描本机环境变量与 CLI 工具配置…"
                : lastScanResult.status === "error"
                  ? `本地扫描失败：${lastScanResult.error || "未知错误"}`
                  : `本地扫描完成：发现 ${lastScanResult.discovered} 个，新导入 ${lastScanResult.imported.length} 个${lastScanResult.skipped > 0 ? `，跳过 ${lastScanResult.skipped} 个已存在` : ""}。`}
            </span>
            {lastScanResult.status === "scanning" && (
              <div className="mt-0.5 text-muted-foreground">
                如果没有结果，请确认后端是本地模式，并且 key 在启动 Eden 后端时已经存在于环境变量或 CLI 配置里。
              </div>
            )}
            {lastScanResult.imported.length > 0 && (
              <div className="mt-1 text-muted-foreground">
                {lastScanResult.imported.map((m) => (
                  <span key={m.name} className="inline-flex items-center gap-1 mr-2.5">
                    <span className={`w-1.5 h-1.5 rounded-full ${m.hasKey ? "bg-emerald-500" : "bg-amber-500"}`} />
                    {m.provider}/{m.model}{m.hasKey ? "" : "（缺密钥）"}
                  </span>
                ))}
              </div>
            )}
            {lastScanResult.status === "error" && lastScanResult.code === "local_capability_disabled" && (
              <div className="mt-0.5 text-destructive/80">
                需要以本地模式启动后端，扫描本机配置才会开放。
              </div>
            )}
            {lastScanResult.status !== "scanning" && lastScanResult.status !== "error" && lastScanResult.discovered === 0 && (
              <div className="mt-0.5 text-muted-foreground">
                未发现本地配置。桌面端可能读不到你 shell 里 export 的环境变量；可手动点卡片配置。
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setLastScanResult(null)}
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
            title="关闭扫描结果"
            aria-label="关闭扫描结果"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 添加模型 Dialog */}
      <Dialog open={addDialogOpen} onOpenChange={setAddDialogOpen}>
        <DialogContent className="rounded-xl sm:max-w-[480px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base font-medium">
              <ProviderIcon id={providerForAdd?.id} className="w-5 h-5" />
              配置 {providerForAdd?.name}
            </DialogTitle>
            <DialogDescription>
              {providerForAdd?.description}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-4">
            {/* Custom providers have no catalog, so their model ID remains manual. */}
            {(providerForAdd?.id === "custom" || versionsFor(providerForAdd, {
              baseUrl: newModel.baseUrl,
              apiKey: newModel.apiKey,
            }).length === 0) && (
              <div className="grid gap-2">
                <Label>模型 ID</Label>
                <Input
                  placeholder="例如：gpt-4o"
                  value={newModel.model}
                  onChange={e => setNewModel({ ...newModel, model: e.target.value })}
                />
              </div>
            )}

            {/* Base URL —— 常见大厂端点固定，无需展示；仅自定义/本地(Ollama)可改 */}
            {(providerForAdd?.id === "custom" || providerForAdd?.requiresApiKey === false) && (
              <div className="grid gap-2">
                <Label>API Base URL</Label>
                <Input
                  placeholder="https://api.example.com/v1"
                  value={newModel.baseUrl}
                  onChange={e => setNewModel({ ...newModel, baseUrl: e.target.value })}
                />
              </div>
            )}

            {/* API Key – 本地模型可选 */}
            {providerForAdd?.requiresApiKey !== false && (
              <div className="grid gap-2">
                <Label>
                  API Key
                  {providerForAdd?.id === "ollama" && (
                    <span className="ml-1 text-[11px] text-muted-foreground">(本地模型可留空)</span>
                  )}
                </Label>
                <Input
                  type="password"
                  placeholder="sk-..."
                  value={newModel.apiKey}
                  onChange={e => setNewModel({ ...newModel, apiKey: e.target.value })}
                />
              </div>
            )}

            <div className="grid gap-2">
              <Label>配置名称</Label>
              <Input
                placeholder={`${providerForAdd?.name || "模型"} 2`}
                value={newModel.name}
                onChange={e => setNewModel({ ...newModel, name: e.target.value })}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAddDialogOpen(false)}>取消</Button>
            <Button
              onClick={handleAdd}
              disabled={!newModel.model || (providerForAdd?.requiresApiKey !== false && !newModel.apiKey && providerForAdd?.id !== "ollama")}
            >
              <Check className="w-4 h-4 mr-2" />
              完成配置
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 编辑模型 Dialog */}
      <Dialog open={configDialogOpen} onOpenChange={setConfigDialogOpen}>
        <DialogContent className="rounded-xl sm:max-w-[560px]">
          <DialogHeader>
            <DialogTitle className="text-base font-medium">{providerForEdit?.name || editingModel?.name}</DialogTitle>
            <DialogDescription>查看模型版本并管理全部 API Key</DialogDescription>
          </DialogHeader>
          {editingModel && (
            <div className="grid gap-5 py-4">
              {versionsFor(providerForEdit, {
                baseUrl: editingModel?.baseUrl,
              }).length > 0 && (
                <VersionCatalog
                  versions={versionsFor(providerForEdit, {
                    baseUrl: editingModel?.baseUrl,
                  })}
                  loading={modelsLoading}
                  live={liveModels[editLiveKey]?.status === "ok"}
                  detail={liveModels[editLiveKey]?.detail}
                  syncError={liveModels[editLiveKey]?.syncError}
                  source={versionSourceFor(providerForEdit, {
                    baseUrl: editingModel?.baseUrl,
                  })}
                />
              )}

              <div className="grid gap-2">
                <div className="flex items-center justify-between">
                  <Label>API Keys（{configsForEditProvider.length}）</Label>
                  <button
                    type="button"
                    onClick={() => {
                      setConfigDialogOpen(false);
                      openAddDialog(providerForEdit);
                    }}
                    className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-border/60 bg-card px-2.5 text-[11px] font-medium text-foreground hover:bg-muted/60 transition-colors shadow-2xs"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    添加 Key
                  </button>
                </div>
                <div className="overflow-hidden rounded-xl border border-border/60 bg-muted/10 divide-y divide-border/40">
                  {configsForEditProvider.map((config) => {
                    const isVisible = revealedApiKeys.has(config.id);
                    const value = keyDrafts[config.id] ?? config.apiKey ?? "";
                    return (
                      <div key={config.id} className="flex items-center gap-3 px-3.5 py-2.5 hover:bg-muted/20 transition-colors">
                        <span className="w-28 shrink-0 truncate text-xs font-medium text-foreground" title={config.name}>
                          {config.name}
                        </span>
                        <div className="relative min-w-0 flex-1">
                          <Input
                            type={isVisible ? "text" : "password"}
                            value={value}
                            placeholder={hasConfiguredApiKey(config)
                              ? "已保存"
                              : config.apiKeyEnv
                                ? `未设置 · 环境变量 $${config.apiKeyEnv}`
                                : "输入 API Key"}
                            onChange={(event) => setKeyDrafts((drafts) => ({
                              ...drafts,
                              [config.id]: event.target.value,
                            }))}
                            className="h-9 pr-9 font-mono text-xs bg-card/90"
                          />
                          <button
                            type="button"
                            onClick={() => toggleApiKeyVisibility(config.id)}
                            className="absolute right-1 top-1/2 -translate-y-1/2 flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                            title={isVisible ? "隐藏 API Key" : "显示 API Key"}
                            aria-label={isVisible ? "隐藏 API Key" : "显示 API Key"}
                          >
                            {isVisible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                          </button>
                        </div>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="h-8 w-8 rounded-lg p-0 text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors shrink-0"
                          onClick={() => handleDelete(config)}
                          title={`删除 ${config.name}`}
                          aria-label={`删除 ${config.name}`}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setConfigDialogOpen(false)}>取消</Button>
            <Button onClick={handleUpdate}>保存更改</Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Eden 官方大模型详情 Dialog */}
      <Dialog open={edenDialogOpen} onOpenChange={setEdenDialogOpen}>
        <DialogContent className="rounded-xl sm:max-w-[520px]">
          <DialogHeader>
            <div className="flex items-center justify-between gap-2 pr-6">
              <DialogTitle className="flex items-center gap-2 text-base font-medium">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <Sparkles className="h-4 w-4" />
                </div>
                Eden 官方内置大模型
              </DialogTitle>
              <Badge className="border-primary/30 bg-primary/10 text-[11px] font-medium text-primary">
                官方原生 · 免配置密钥
              </Badge>
            </div>
            <DialogDescription className="text-xs leading-relaxed pt-1">
              内置聚合通义千问、DeepSeek-V4、MiniMax 等国内顶级模型池，支持任务智能路由与 KV Cache 高速缓存，全功能由 Eden Token 驱动。
            </DialogDescription>
          </DialogHeader>

          <div className="grid gap-4 py-2">
            {/* 钱包余额卡片 */}
            <div className="flex items-center justify-between rounded-lg border border-border bg-muted/30 px-3.5 py-2.5">
              <div className="space-y-0.5">
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Coins className="h-3.5 w-3.5 text-primary" />
                  <span>Eden Token 当前余额</span>
                </div>
                <div className="text-base font-bold tabular-nums text-foreground">
                  {typeof balance === "number" ? balance.toLocaleString() : "..."}
                  <span className="ml-1 text-xs font-normal text-muted-foreground">Token</span>
                </div>
              </div>
              <Button
                size="sm"
                variant="outline"
                className="h-8 rounded-lg border-primary/30 text-xs text-primary hover:bg-primary/10"
                onClick={() => {
                  setEdenDialogOpen(false);
                  navigate("/wallet");
                }}
              >
                充值 Token
              </Button>
            </div>

            {/* 官方规格版本清单 */}
            <div className="grid gap-2">
              <Label className="text-xs text-muted-foreground">可用官方规格版本 ({EDEN_OFFICIAL_PROVIDER.versions.length})</Label>
              <div className="grid max-h-[260px] grid-cols-1 gap-2 overflow-y-auto rounded-lg border border-border bg-muted/20 p-2">
                {EDEN_OFFICIAL_PROVIDER.versions.map((v) => (
                  <div
                    key={v.id}
                    className="flex items-start justify-between rounded-lg border border-border/60 bg-card/80 p-2.5 text-left"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-foreground">{v.name}</span>
                        {v.tag && (
                          <Badge variant="outline" className="text-[10px] px-1.5 py-0 h-4 text-muted-foreground border-border/80">
                            {v.tag}
                          </Badge>
                        )}
                      </div>
                      <p className="text-[11px] text-muted-foreground leading-snug">
                        {v.description}
                      </p>
                    </div>
                    <span className="shrink-0 ml-2 font-mono text-xs font-bold text-primary">
                      {v.rate}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <DialogFooter className="flex items-center justify-between sm:justify-between pt-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setEdenDialogOpen(false)}
              className="text-xs"
            >
              关闭
            </Button>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                onClick={() => {
                  setEdenDialogOpen(false);
                  navigate("/chat");
                }}
                className="h-8 rounded-lg text-xs"
              >
                进入对话
                <ArrowRight className="ml-1 h-3.5 w-3.5" />
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 提供商网格 */}
      <motion.div
        initial="hidden"
        animate="visible"
        className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 md:grid-cols-3"
      >
        {filteredProviders.map(provider => {
          const isEden = provider.id === "eden";
          const configs = configuredByProvider[provider.id] || [];
          const isConfigured = isEden || configs.length > 0;
          const activeConfig = configs.find(c => c.enabled) || configs[0];

          return (
            <motion.div key={provider.id} layout variants={fadeInUp} className="h-full">
              {(() => {
                const usable = isEden ? true : (activeConfig?.enabled && (provider.requiresApiKey === false || hasConfiguredApiKey(activeConfig)));
                const health = !isEden && isConfigured ? llmHealth[activeConfig?.id] : null;
                const dot = health ? healthDot(health.status) : null;
                const statusLabel = isEden
                  ? "已启用"
                  : !isConfigured
                    ? "未配置"
                    : activeConfig?.enabled
                      ? (usable ? "已启用" : missingKeyLabel(activeConfig))
                      : "已停用";
                const displayStatus = dot?.label || statusLabel;
                const statusColor = dot?.color || (isEden || usable
                  ? "bg-emerald-500"
                  : !isConfigured
                    ? "bg-muted-foreground/30"
                    : "bg-amber-500");
                // Only entries that really hold a key may be counted as keys;
                // a configured-but-keyless entry used to inflate this line.
                const keyedCount = configs.filter(hasConfiguredApiKey).length;
                const keylessOk = provider.requiresApiKey === false;
                const footerLabel = keyedCount > 0
                  ? `${keyedCount} 个 API Key`
                  : keylessOk
                    ? "本地运行 · 无需密钥"
                    : activeConfig?.apiKeyEnv
                      ? "未设置密钥"
                      : "未配置密钥";
                const footerTitle = isEden
                  ? "官方原生 · 免配置密钥 · 由 Eden Token 驱动"
                  : keyedCount > 0
                    ? `${keyedCount} 个 API Key · ${hostOf(activeConfig.baseUrl) || "官方端点"}`
                    : keylessOk
                      ? "本地运行 · 无需密钥"
                      : activeConfig?.apiKeyEnv
                        ? `密钥尚未设置：请设置环境变量 $${activeConfig.apiKeyEnv}，或直接填入 API Key`
                        : "尚未配置 API Key";

                return (
              <div
                role="button"
                tabIndex={0}
                className={`group flex h-full min-h-[184px] cursor-pointer flex-col overflow-hidden rounded-[10px] border border-border bg-card p-4 text-left transition-colors hover:border-foreground/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 ${isConfigured
                  ? ""
                  : "border-dashed opacity-75 hover:opacity-100"
                  }`}
                onClick={() => {
                  if (isEden) {
                    setEdenDialogOpen(true);
                  } else if (isConfigured) {
                    openEditDialog(activeConfig);
                  } else {
                    openAddDialog(provider);
                  }
                }}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" && event.key !== " ") return;
                  event.preventDefault();
                  if (isEden) setEdenDialogOpen(true);
                  else if (isConfigured) openEditDialog(activeConfig);
                  else openAddDialog(provider);
                }}
              >
                <div className="flex items-start gap-3">
                  <ProviderIcon id={provider.id} className="h-9 w-9 shrink-0" />
                  <div className="min-w-0 flex-1 pt-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-foreground">{provider.name}</span>
                      <span
                        className="flex max-w-[112px] shrink-0 items-center gap-1.5 truncate text-[10px] text-muted-foreground"
                        title={displayStatus}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${statusColor}`} />
                        <span className="truncate">{displayStatus}</span>
                      </span>
                    </div>
                    <div className="mt-1 truncate font-mono text-[10px] text-muted-foreground/70">
                      {isEden ? `${provider.versions?.length || EDEN_OFFICIAL_PROVIDER.versions.length} 个官方内置版本` : (activeConfig?.model || provider.defaultModel || "选择模型版本")}
                    </div>
                  </div>
                </div>

                <p className="mt-3 line-clamp-2 text-xs leading-5 text-muted-foreground">
                  {provider.description || "配置并管理这个模型提供商。"}
                </p>

                <div className="mt-auto flex min-h-8 items-center justify-between gap-3 border-t border-border pt-3">
                  <div
                    className="min-w-0 truncate text-[10px] text-muted-foreground"
                    title={isEden ? "官方原生 · 免配置密钥 · 由 Eden Token 驱动" : (isConfigured ? footerTitle : undefined)}
                  >
                    {isEden ? (
                      <span>{provider.versions?.length || EDEN_OFFICIAL_PROVIDER.versions.length} 个版本 · 官方原生</span>
                    ) : (
                      <>
                        <span>{isConfigured ? footerLabel : provider.versions.length > 0 ? `${provider.versions.length} 个版本` : "自定义配置"}</span>
                        {isConfigured && (keyedCount > 0 || keylessOk) && (
                          <span className="ml-1.5 text-muted-foreground/70">
                            · {hostOf(activeConfig.baseUrl) || "官方端点"}
                          </span>
                        )}
                      </>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                  {isEden ? (
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 rounded-md border-border px-2.5 text-[11px] font-medium text-foreground hover:bg-muted"
                      onClick={(e) => {
                        e.stopPropagation();
                        setEdenDialogOpen(true);
                      }}
                    >
                      查看
                    </Button>
                  ) : isConfigured ? (
                      <Button
                        size="icon"
                        variant="outline"
                        className="h-7 w-7 rounded-md border-border p-0 text-muted-foreground"
                        onClick={e => {
                          e.stopPropagation();
                          openAddDialog(provider);
                        }}
                        title="添加 API Key"
                        aria-label={`${provider.name} 添加 API Key`}
                      >
                        <Plus className="h-3.5 w-3.5" />
                      </Button>
                  ) : (
                    <Button size="sm" className="h-7 rounded-md px-2.5 text-[11px] font-medium">
                      配置
                    </Button>
                  )}
                  </div>
                </div>
              </div>
                );
              })()}
            </motion.div>
          );
        })}
      </motion.div>
    </div>
  );
}

export function ModelsPage() {
  const navigate = useNavigate();

  return (
    <motion.div
      initial="initial"
      animate="animate"
      exit="exit"
      variants={pageTransition}
      className="mx-auto w-full max-w-[1440px] px-4 pb-8 pt-3 sm:px-6 md:px-8 md:pt-5"
    >
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2.5">
          <MobileBackButton onClick={() => navigate(-1)} />
          <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-card text-primary">
            <Brain className="h-4 w-4" />
          </span>
          <h1 className="text-xl font-medium text-foreground">模型管理</h1>
        </div>

        <ModelsContent />
      </div>
    </motion.div>
  );
}
