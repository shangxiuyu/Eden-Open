/**
 * [INPUT]: 依赖 @/components/ui (card, button, input, badge, separator, switch)，framer-motion、@/lib/motion、lucide-react、react-router
 * [OUTPUT]: 对外提供 McpsPage 页面组件与 McpsContent（同名 MCP 跨 CLI 合并为一张卡，展示中文简介/能力而非命令）
 * [POS]: pages/ 的 MCP 管理页（模型A：MCP=各 CLI agent 的工具来源；同名 MCP 合并→variants 收多 provider、owners 收多 agent；能力经 /api/mcps/tools 探测）
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { createPortal } from "react-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { pageTransition, fadeInUp } from "@/lib/motion";
import {
  Server,
  RefreshCw,
  Loader2,
  X,
  Terminal,
  Globe,
  KeyRound,
  Wrench,
  FileCode,
  ChevronDown,
  Boxes,
  Trash2,
  UserPlus,
  PauseCircle,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useEdenStore } from "~/store/useEdenStore";
import AgentPickerDialog from "@/components/common/AgentPickerDialog";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { MobileIconButton } from "@/components/common/MobileIconButton";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import SearchField from "@/components/common/SearchField";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { AgentAvatar } from "@/components/common/AgentAvatar";

// provider → 展示名/配色
const PROVIDER_META = {
  claude: { label: "Claude Code", cls: "bg-orange-500/10 text-orange-500" },
  codex: { label: "Codex", cls: "bg-sky-500/10 text-sky-500" },
  gemini: { label: "Gemini", cls: "bg-blue-500/10 text-blue-500" },
  opencode: { label: "OpenCode", cls: "bg-violet-500/10 text-violet-500" },
  pi: { label: "Pi", cls: "bg-emerald-500/10 text-emerald-500" },
};


// 已知 MCP 的中文一句话简介（MCP 协议本身只有英文工具名，没有中文介绍，
// 故按名字/命令包名维护一份 curated 映射；命中则卡片优先展示它，命不中回退到工具名）。
const MCP_INTRO = {
  insforge: "Insforge 后端即服务（BaaS）：经 MCP 操作数据库、认证与文件存储等后端能力",
  pencil: "Pencil（Antigravity IDE 桥接）：把 IDE 的编辑 / 运行等能力开放给 CLI Agent",
  tree: "Tree 知识库：管理知识卡片，查询可用技能与 MCP 注册表",
  node_repl: "Node REPL：在隔离的 Node 运行时执行 JS、按需安装依赖、重置环境",
};
// 名字对不上时按命令里的包名/路径兜底识别。
const MCP_INTRO_ALIASES = [
  [/@insforge\/mcp/i, "insforge"],
  [/antigravity_ide|[/\\]\.pencil[/\\]/i, "pencil"],
  [/node[_-]?repl/i, "node_repl"],
];
function introFor(mcp) {
  if (MCP_INTRO[mcp.name]) return MCP_INTRO[mcp.name];
  const cmd = [mcp.command, ...(mcp.args || [])].join(" ");
  for (const [re, key] of MCP_INTRO_ALIASES) if (re.test(cmd)) return MCP_INTRO[key];
  return "";
}

// --- 能力（工具）探测：卡片上展示 MCP 提供的能力而非命令。 ---------------------
// 探测要真起一个 MCP 子进程、较慢，所以：①结果缓存到 id（同会话不重复探）；
// ②全局并发限流，避免一进页面就把所有 MCP 子进程一次性拉起拖垮。
const toolsCache = new Map(); // id -> { list:[{name,description}] } | { error }
let _activeProbes = 0;
const _probeQueue = [];
const MAX_CONCURRENT_PROBES = 2;

function _pumpProbes() {
  while (_activeProbes < MAX_CONCURRENT_PROBES && _probeQueue.length) {
    const job = _probeQueue.shift();
    _activeProbes += 1;
    job().finally(() => {
      _activeProbes -= 1;
      _pumpProbes();
    });
  }
}

/** 探测某个 MCP 的工具列表（带缓存 + 并发限流）。成功结果写入缓存。 */
function probeCapabilities(mcp) {
  if (toolsCache.has(mcp.id)) return Promise.resolve(toolsCache.get(mcp.id));
  return new Promise((resolve) => {
    _probeQueue.push(async () => {
      let val;
      try {
        const res = await fetch(
          `/api/mcps/tools?provider=${encodeURIComponent(mcp.provider)}&name=${encodeURIComponent(mcp.name)}`
        );
        const d = await res.json();
        val = d.error ? { error: d.error } : { list: d.tools || [] };
      } catch {
        val = { error: "读取失败" };
      }
      toolsCache.set(mcp.id, val);
      resolve(val);
    });
    _pumpProbes();
  });
}

/** 卡片上的「能力」区：优先展示中文简介，其次工具能力摘要（替代原命令预览）。
 *  连通状态由标题旁的小圆点表达，这里不再展示探测中/待探测等占位文案。 */
function CapabilityBox({ caps, intro }) {
  const box =
    "mb-3 flex min-h-[3rem] flex-col justify-center gap-1.5 text-[11px]";
  const list = caps?.list;

  // 工具能力摘要（探测成功时的一行：N 项能力 · 名1、名2 …）
  const capLine =
    list && list.length ? (
      <div
        className="flex items-center gap-1.5 text-[10px] text-[var(--color-primary)]/80 font-medium"
        title={list.map((t) => t.name).join(", ")}
      >
        <Wrench className="w-3 h-3 flex-shrink-0" />
        <span className="truncate">
          {list.length} 项能力 · {list.slice(0, 4).map((t) => t.name).join("、")}
          {list.length > 4 ? " …" : ""}
        </span>
      </div>
    ) : null;

  // 有中文简介：简介为主，能力摘要为辅
  if (intro) {
    return (
      <div className={box}>
        <div className="text-[11px] text-foreground/75 leading-snug line-clamp-2">{intro}</div>
        {capLine}
      </div>
    );
  }

  // 无中文简介：展示工具名标签
  if (list && list.length) {
    const shown = list.slice(0, 4);
    const extra = list.length - shown.length;
    return (
      <div className={box}>
        <div className="flex items-center gap-1.5 text-[10px] font-bold text-[var(--color-primary)]/80">
          <Wrench className="w-3 h-3" /> {list.length} 项能力
        </div>
        <div className="flex flex-wrap gap-1">
          {shown.map((t) => (
            <span
              key={t.name}
              title={t.description || t.name}
              className="px-1.5 py-0.5 rounded-md bg-[var(--color-card)] text-foreground/70 text-[10px] font-medium max-w-[120px] truncate"
            >
              {t.name}
            </span>
          ))}
          {extra > 0 && (
            <span className="px-1.5 py-0.5 rounded-md bg-muted text-muted-foreground text-[10px] font-bold">
              +{extra}
            </span>
          )}
        </div>
      </div>
    );
  }
  return (
    <div className={box}>
      <span className="text-[11px] text-muted-foreground/60">
        {caps?.error ? "能力信息不可用" : "正在读取能力信息"}
      </span>
    </div>
  );
}

function OwnerAvatar({ agentId, avatar, label, ring = false, size = "w-5 h-5" }) {
  return (
    <div
      title={label}
      className={`${size} rounded-md overflow-hidden bg-muted/50 flex items-center justify-center flex-shrink-0 text-[11px] ${
        ring ? "ring-2 ring-[var(--color-card)]" : "border border-border/40"
      }`}
    >
      <AgentAvatar
        agentId={agentId}
        avatar={avatar}
        name={label}
        size={20}
        imageClassName="w-full h-full object-cover"
        textClassName="text-[11px]"
      />
    </div>
  );
}

function TransportBadge({ transport }) {
  const stdio = transport === "stdio";
  return (
    <Badge variant="outline" className="text-[10px] h-4 px-1.5 border-muted-foreground/30 text-muted-foreground gap-0.5">
      {stdio ? <Terminal className="w-2.5 h-2.5" /> : <Globe className="w-2.5 h-2.5" />}
      {transport}
    </Badge>
  );
}

/** 连通状态小圆点：online=绿（畅通）/ offline=红（不通）/ unknown=灰（停用或探测中）。 */
function HealthDot({ status }) {
  const meta = {
    online: { cls: "bg-green-500", title: "连接正常" },
    offline: { cls: "bg-red-500", title: "连接失败" },
    unknown: { cls: "bg-muted-foreground/30", title: "状态未知" },
  }[status] || { cls: "bg-muted-foreground/30", title: "状态未知" };
  return (
    <span
      title={meta.title}
      className={`h-1.5 w-1.5 flex-shrink-0 rounded-full ${meta.cls}`}
    />
  );
}

/** 选代表性变体：优先「启用的 stdio」（能探能力），否则启用的，再否则第一个。 */
function pickRepresentative(variants) {
  return (
    variants.find((v) => v.enabled && v.transport === "stdio") ||
    variants.find((v) => v.enabled) ||
    variants[0]
  );
}

/** 一张 MCP 卡片：同名 MCP 跨多个 CLI 合并成一张，标出全部 provider。
 *  标题旁小圆点表示连通状态；点击进详情按 provider 启停 / 分享到其它 Agent / 移除。
 *  底部展示接入的各 CLI（provider 标签）。 */
function McpCard({ entry, onOpen }) {
  const { name, variants, owners } = entry;
  const rep = pickRepresentative(variants);
  const anyEnabled = variants.some((v) => v.enabled);
  const intro = introFor(rep);
  const envCount = Object.keys(rep.env || {}).length;
  const [caps, setCaps] = useState(() => toolsCache.get(rep.id) || null);

  // 连通状态：探测成功（能列出工具）=畅通(绿)，探测报错=不通(红)，停用/探测中=未知(灰)。
  const health = !anyEnabled
    ? "unknown"
    : caps?.list
    ? "online"
    : caps?.error
    ? "offline"
    : "unknown";
  const healthLabel = !anyEnabled
    ? "已停用"
    : health === "online"
    ? "连接正常"
    : health === "offline"
    ? "连接异常"
    : "检测中";

  // 渲染后异步探测能力（仅对代表性变体、且启用的 stdio；远程/停用不起子进程）。
  useEffect(() => {
    if (caps || rep.transport !== "stdio" || !rep.enabled) return;
    let alive = true;
    probeCapabilities(rep).then((v) => alive && setCaps(v));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rep.id, rep.transport, rep.enabled]);

  return (
    <motion.div layout variants={fadeInUp} className="relative h-full">
      <button
        type="button"
        onClick={() => onOpen?.(entry)}
        className={`group h-full min-h-[164px] w-full overflow-hidden rounded-[10px] border border-border bg-card text-left transition-colors hover:border-foreground/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 ${anyEnabled ? "" : "opacity-70"}`}
      >
        <div className="flex h-full flex-col p-4">
          <div className="mb-3 flex items-start gap-3">
            <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-muted-foreground">
              <Server className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1 pt-0.5">
              <h4 className="line-clamp-1 min-w-0 text-sm font-medium text-foreground">
                {name}
              </h4>
              <div className="mt-1 flex items-center gap-1.5 text-[10px] text-muted-foreground">
                <HealthDot status={health} />
                <span>{healthLabel}</span>
                <span className="text-border">/</span>
                <span>{variants.length} 个 CLI 配置</span>
              </div>
            </div>
          </div>

          <CapabilityBox caps={caps} intro={intro} />

          <div className="mt-auto flex min-h-7 items-center justify-between gap-3 border-t border-border pt-3 text-[11px] text-muted-foreground">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              {variants.slice(0, 2).map((v) => {
                const m = PROVIDER_META[v.provider] || { label: v.provider, cls: "bg-muted text-muted-foreground" };
                return (
                  <Badge
                    key={v.id}
                    title={v.enabled ? `${m.label}：已启用` : `${m.label}：已停用`}
                    className={`text-[10px] h-4 px-1.5 border-none ${
                      v.enabled ? m.cls : "bg-muted/40 text-muted-foreground/50 line-through"
                    }`}
                  >
                    {m.label}
                  </Badge>
                );
              })}
              {variants.length > 2 && (
                <Badge
                  title={variants.slice(2).map((v) => PROVIDER_META[v.provider]?.label || v.provider).join("、")}
                  className="h-4 border-none bg-muted px-1.5 text-[10px] text-muted-foreground"
                >
                  +{variants.length - 2}
                </Badge>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {envCount > 0 && (
                <span className="flex items-center gap-1 text-muted-foreground/60" title={`${envCount} 个环境变量`}>
                  <KeyRound className="h-3 w-3" />
                  {envCount}
                </span>
              )}
              {owners?.length > 0 && (
                <div className="flex -space-x-1" title={`${owners.length} 个 Agent 使用`}>
                  {owners.slice(0, 3).map((owner) => (
                    <OwnerAvatar
                      key={owner.id}
                      agentId={owner.id}
                      avatar={owner.avatar}
                      label={owner.name}
                      ring
                      size="h-5 w-5"
                    />
                  ))}
                  {owners.length > 3 && (
                    <span className="relative flex h-5 w-5 items-center justify-center rounded-md bg-muted text-[9px] ring-2 ring-card">
                      +{owners.length - 3}
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </button>
    </motion.div>
  );
}

/** 详情弹窗：中文简介、接入的各 CLI（按 provider 分别启停）、命令/参数、env（打码）、
 *  按需探测工具、分享到其它 Agent。入参是合并后的 entry（同名 MCP 的多 provider 变体）。 */
function McpDetailModal({ entry, onClose, onChanged }) {
  const rep = pickRepresentative(entry.variants);
  const mcp = rep; // 命令/env/工具/分享均以代表性变体为准
  const intro = introFor(rep);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tools, setTools] = useState(() => toolsCache.get(mcp.id) || null); // null=未探测
  const [toolsLoading, setToolsLoading] = useState(false);
  const [targets, setTargets] = useState([]); // 可分享到的其它 CLI（含 hasIt）
  const [picker, setPicker] = useState(null); // null | "add" | "remove"
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");
  // 每个 provider 变体的启停状态（详情里可分别操作）
  const [varEnabled, setVarEnabled] = useState(() =>
    Object.fromEntries(entry.variants.map((v) => [v.id, v.enabled]))
  );

  const toggleVariant = async (v, enabled) => {
    setVarEnabled((prev) => ({ ...prev, [v.id]: enabled })); // 乐观
    try {
      const res = await fetch("/api/mcps/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: v.provider, name: v.name, enabled }),
      });
      const d = await res.json();
      if (!d.success && !d.noop) {
        setVarEnabled((prev) => ({ ...prev, [v.id]: !enabled })); // 回滚
        setToast(d.error || "操作失败");
      } else {
        onChanged?.();
      }
    } catch {
      setVarEnabled((prev) => ({ ...prev, [v.id]: !enabled }));
      setToast("操作失败");
    }
  };

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(
        `/api/mcps/detail?provider=${encodeURIComponent(mcp.provider)}&name=${encodeURIComponent(mcp.name)}`
      );
      setDetail(await res.json());
    } catch {
      setDetail({ error: "读取失败" });
    } finally {
      setLoading(false);
    }
  }, [mcp.provider, mcp.name]);

  useEffect(() => {
    load();
  }, [load]);

  const probe = async () => {
    setToolsLoading(true);
    setTools(null);
    try {
      const res = await fetch(
        `/api/mcps/tools?provider=${encodeURIComponent(mcp.provider)}&name=${encodeURIComponent(mcp.name)}&refresh=1`
      );
      const d = await res.json();
      const val = d.error ? { error: d.error } : { list: d.tools || [] };
      setTools(val);
      toolsCache.set(mcp.id, val); // 同步给卡片的能力区
    } catch {
      setTools({ error: "探测失败" });
    } finally {
      setToolsLoading(false);
    }
  };

  // 可分享到的其它 CLI（带 hasIt 标记），添加弹窗用。
  const loadTargets = useCallback(async () => {
    try {
      const res = await fetch(
        `/api/mcps/share-targets?provider=${encodeURIComponent(mcp.provider)}&name=${encodeURIComponent(mcp.name)}`
      );
      const d = await res.json();
      setTargets(d.targets || []);
    } catch { /* keep */ }
  }, [mcp.provider, mcp.name]);

  useEffect(() => {
    loadTargets();
  }, [loadTargets]);

  // 批量添加：把该 MCP 复制到所选 CLI 的配置（格式自动翻译）。
  const doShare = async (providers) => {
    setBusy(true);
    let ok = 0;
    try {
      for (const targetProvider of providers) {
        const r = await fetch("/api/mcps/share", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ provider: mcp.provider, name: mcp.name, targetProvider }),
        }).then((x) => x.json()).catch(() => ({}));
        if (r.success) ok += 1;
      }
      setToast(ok ? `已添加到 ${ok} 个 CLI` : "添加失败");
      await loadTargets();
      onChanged?.();
      setPicker(null);
    } finally {
      setBusy(false);
    }
  };

  // 批量暂停 / 删除：对所选 CLI 上的该 MCP。
  //  action="pause" → 停用（移入 stash，可再启用）；action="delete" → 从配置彻底删除。
  const doManage = async (action, providers) => {
    setBusy(true);
    const url = action === "delete" ? "/api/mcps/remove" : "/api/mcps/toggle";
    let ok = 0;
    try {
      for (const provider of providers) {
        const body = action === "delete"
          ? { provider, name: mcp.name }
          : { provider, name: mcp.name, enabled: false };
        const r = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }).then((x) => x.json()).catch(() => ({}));
        if (r.success) {
          ok += 1;
          if (action === "pause") {
            const v = entry.variants.find((x) => x.provider === provider);
            if (v) setVarEnabled((prev) => ({ ...prev, [v.id]: false }));
          }
        }
      }
      onChanged?.();
      setPicker(null);
      if (action === "delete") {
        onClose(); // 变体已删除，关闭弹窗，列表会刷新
      } else {
        setToast(ok ? `已暂停 ${ok} 个 CLI` : "操作失败");
      }
    } finally {
      setBusy(false);
    }
  };

  const addable = targets.filter((t) => !t.hasIt);

  const d = detail || {};

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[110] flex items-center justify-center bg-black/50 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={onClose}
    >
      <div
        className="flex max-h-[85vh] w-[92vw] max-w-2xl flex-col rounded-xl border border-border bg-popover shadow-[0_24px_60px_-28px_rgba(0,0,0,0.45)] animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between px-5 pt-5 pb-3 border-b border-border/40">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg border border-border bg-muted text-muted-foreground">
              <Server className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h3 className="truncate text-base font-medium">{mcp.name}</h3>
              <div className="flex flex-wrap items-center gap-1.5 mt-0.5">
                {entry.variants.map((v) => {
                  const m = PROVIDER_META[v.provider] || { label: v.provider, cls: "bg-muted text-muted-foreground" };
                  return (
                    <Badge
                      key={v.id}
                      className={`text-[10px] h-4 px-1.5 border-none ${
                        varEnabled[v.id] ? m.cls : "bg-muted/40 text-muted-foreground/50 line-through"
                      }`}
                    >
                      {m.label}
                    </Badge>
                  );
                })}
                <TransportBadge transport={mcp.transport} />
              </div>
            </div>
          </div>
          <button onClick={onClose} className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted">
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4 nice-scrollbar">
          {loading ? (
            <div className="flex items-center justify-center py-8 text-muted-foreground">
              <Loader2 className="w-5 h-5 animate-spin" />
            </div>
          ) : d.error ? (
            <div className="text-sm text-red-500">{d.error}</div>
          ) : (
            <>
              {/* 中文简介 */}
              {intro && (
                <div className="rounded-lg bg-[var(--color-primary)]/5 p-3 text-[13px] leading-relaxed text-foreground/80">
                  {intro}
                </div>
              )}

              {/* 接入的 CLI（按 provider 分别启停） */}
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <Boxes className="w-3.5 h-3.5" /> 接入的 CLI（可分别启停）
                </div>
                <div className="divide-y divide-border/40 rounded-lg border border-border/50">
                  {entry.variants.map((v) => {
                    const m = PROVIDER_META[v.provider] || { label: v.provider, cls: "bg-muted text-muted-foreground" };
                    const cmd = v.transport === "stdio"
                      ? [v.command, ...(v.args || [])].join(" ")
                      : v.url || "";
                    return (
                      <div key={v.id} className="flex items-center gap-3 px-3 py-2">
                        <div className="min-w-0 flex-1">
                          <Badge className={`text-[10px] h-4 px-1.5 border-none ${m.cls}`}>{m.label}</Badge>
                          <div className="text-[11px] font-mono text-muted-foreground/70 mt-1 truncate" title={cmd}>
                            {cmd || "（无命令）"}
                          </div>
                        </div>
                        <Switch
                          checked={!!varEnabled[v.id]}
                          onCheckedChange={(on) => toggleVariant(v, on)}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* env（打码） */}
              {Object.keys(d.env || {}).length > 0 && (
                <div>
                  <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                    <KeyRound className="w-3.5 h-3.5" /> 环境变量（值已打码）
                  </div>
                  <div className="divide-y divide-border/40 rounded-lg border border-border/50 text-[12px]">
                    {Object.entries(d.env).map(([k, v]) => (
                      <div key={k} className="flex items-center justify-between gap-3 px-3 py-1.5">
                        <span className="font-mono text-foreground/80 truncate">{k}</span>
                        <span className="font-mono text-muted-foreground/70 truncate">{v}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 工具探测 */}
              <div>
                <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-muted-foreground">
                  <span className="flex items-center gap-1.5"><Wrench className="w-3.5 h-3.5" /> 提供的工具</span>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={toolsLoading || mcp.transport !== "stdio"}
                    onClick={probe}
                    className="h-7 rounded-lg text-[11px] gap-1"
                  >
                    {toolsLoading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                    {toolsLoading ? "探测中" : "探测工具"}
                  </Button>
                </div>
                {tools?.error ? (
                  <div className="text-[12px] text-amber-500 px-1">{tools.error}</div>
                ) : tools?.list ? (
                  tools.list.length === 0 ? (
                    <div className="text-[12px] text-muted-foreground px-1">未发现工具</div>
                  ) : (
                    <div className="space-y-1.5">
                      {tools.list.map((t) => (
                        <div key={t.name} className="rounded-lg border border-border/50 bg-muted/30 px-3 py-2">
                          <div className="text-[12px] font-mono font-medium">{t.name}</div>
                          {t.description && (
                            <div className="text-[11px] text-muted-foreground line-clamp-2 mt-0.5">{t.description}</div>
                          )}
                        </div>
                      ))}
                    </div>
                  )
                ) : (
                  <div className="text-[11px] text-muted-foreground/60 px-1">
                    {mcp.transport === "stdio" ? "点击「探测工具」连接服务器列出工具" : "仅 stdio 传输支持工具探测"}
                  </div>
                )}
              </div>

              {/* 配置文件路径 */}
              <div className="text-[11px] text-muted-foreground/70 flex items-center gap-1.5">
                <FileCode className="w-3 h-3 flex-shrink-0" />
                <span className="break-all">{d.configPath}</span>
              </div>

            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-border/40 flex items-center justify-between gap-3">
          <span className="text-[11px] text-muted-foreground">{toast}</span>
          <div className="flex items-center gap-2">
            <Button variant="outline" disabled={busy || loading} onClick={() => setPicker("add")} className="h-9 gap-1.5 rounded-lg font-medium">
              <UserPlus className="w-4 h-4" />
              添加到 CLI
            </Button>
            <Button
              variant="outline"
              disabled={busy || loading}
              onClick={() => setPicker("remove")}
              className="h-9 gap-1.5 rounded-lg border-red-500/30 font-medium text-red-500 hover:bg-red-500/10 hover:text-red-600"
            >
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
              暂停 / 删除
            </Button>
          </div>
        </div>
      </div>

      {picker === "add" && (
        <AgentPickerDialog
          title="添加到 CLI"
          subtitle={`把 MCP「${mcp.name}」复制到以下 CLI（多个 Agent 可共用同一 CLI）`}
          items={addable.map((t) => {
            const m = PROVIDER_META[t.provider] || { label: t.provider, cls: "bg-muted text-muted-foreground" };
            return { key: t.provider, label: m.label, avatar: t.avatar, accentClass: m.cls };
          })}
          emptyText="没有其它可添加的 CLI"
          actions={[{ id: "add", label: "添加", icon: <UserPlus className="w-4 h-4" /> }]}
          busy={busy}
          onConfirm={(_, providers) => doShare(providers)}
          onClose={() => setPicker(null)}
        />
      )}
      {picker === "remove" && (
        <AgentPickerDialog
          title="暂停 / 删除"
          subtitle={`选择要操作 MCP「${mcp.name}」的 CLI。暂停可再启用，删除将从配置移除`}
          items={entry.variants.map((v) => {
            const m = PROVIDER_META[v.provider] || { label: v.provider, cls: "bg-muted text-muted-foreground" };
            return {
              key: v.provider,
              label: m.label,
              accentClass: m.cls,
              hint: varEnabled[v.id] ? "已启用" : "已停用",
            };
          })}
          emptyText="该 MCP 未接入任何 CLI"
          actions={[
            { id: "pause", label: "暂停", icon: <PauseCircle className="w-4 h-4" /> },
            { id: "delete", label: "删除", danger: true, icon: <Trash2 className="w-4 h-4" /> },
          ]}
          busy={busy}
          onConfirm={(action, providers) => doManage(action, providers)}
          onClose={() => setPicker(null)}
        />
      )}
    </div>
    ,
    document.body
  );
}

export function McpsContent({ setMobileHeaderActions = null } = {}) {
  const [query, setQuery] = useState("");
  const [agentFilter, setAgentFilter] = useState("__all__");
  const [agentMenuOpen, setAgentMenuOpen] = useState(false);
  const agentMenuRef = useRef(null);
  const [groups, setGroups] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [detailMcp, setDetailMcp] = useState(null);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const useMobileHeaderActions = !!setMobileHeaderActions;

  const storeAgents = useEdenStore((s) => s.agents);

  const scan = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/mcps/local");
      const data = await res.json();
      setGroups(Array.isArray(data.agents) ? data.agents : []);
      if (data.error) setError(data.error);
    } catch (e) {
      setError(String(e));
      setGroups([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    scan();
  }, [scan]);

  useEffect(() => {
    if (!setMobileHeaderActions) return undefined;
    setMobileHeaderActions(
      <div className="flex items-center gap-1">
        <MobileSearchButton
          onClick={() => setMobileSearchOpen((open) => !open)}
          active={mobileSearchOpen || !!query}
          label="搜索 MCP 服务"
        />
        <MobileIconButton
          icon={RefreshCw}
          onClick={scan}
          loading={loading}
          label="重新扫描 MCP 配置"
        />
      </div>
    );
    return () => setMobileHeaderActions(null);
  }, [setMobileHeaderActions, mobileSearchOpen, query, loading, scan]);

  const avatarFor = useCallback(
    (group) => {
      if (group?.avatar) return group.avatar;
      const a = storeAgents.find((x) => x.id === group?.id || x.name === group?.name);
      return a?.avatar;
    },
    [storeAgents]
  );

  const view = useMemo(() => {
    const q = query.trim();
    const match = (m) =>
      !q ||
      fuzzyMatchFields([m.name, m.command], q);

    // 合并：同名 MCP 即便被装进不同 CLi（provider）也聚合成一张卡。
    //   variants = 该名字在各 provider 下的配置（命令/env/启停可不同）；
    //   owners   = 所有引用它的 Agent（跨 provider 取并集）。
    const dedup = new Map(); // name -> { name, variants:[m], owners:[] }
    for (const g of groups) {
      const owner = { id: g.id, name: g.name, avatar: avatarFor(g) };
      for (const m of g.mcps || []) {
        if (!match(m)) continue;
        let ex = dedup.get(m.name);
        if (!ex) {
          ex = { name: m.name, variants: [], owners: [] };
          dedup.set(m.name, ex);
        }
        if (!ex.variants.some((v) => v.id === m.id)) ex.variants.push(m);
        if (!ex.owners.some((o) => o.id === owner.id)) ex.owners.push(owner);
      }
    }
    let entries = [...dedup.values()].sort((a, b) => {
      // 任一变体启用的排前，其次按名称
      const ae = a.variants.some((v) => v.enabled);
      const be = b.variants.some((v) => v.enabled);
      if (ae !== be) return ae ? -1 : 1;
      return a.name.localeCompare(b.name);
    });

    // 按所属 Agent 过滤（只看某个 Agent 用到的 MCP，卡片仍标全部共用方）
    if (agentFilter !== "__all__") {
      entries = entries.filter(({ owners }) => owners.some((o) => o.id === agentFilter));
    }

    return { entries };
  }, [groups, query, agentFilter, avatarFor]);

  // 有 MCP 的 Agent 作为下拉选项（带各自的 MCP 数量）
  const agentOptions = useMemo(
    () =>
      groups
        .filter((g) => (g.mcps || []).length > 0)
        .map((g) => ({ id: g.id, name: g.name, avatar: avatarFor(g), count: (g.mcps || []).length })),
    [groups, avatarFor]
  );

  const selectedAgent = agentOptions.find((a) => a.id === agentFilter);

  // 合并后的去重 MCP 数（按名字，用于「全部 Agent」一项）
  const totalUnique = useMemo(() => {
    const names = new Set();
    for (const g of groups) for (const m of g.mcps || []) names.add(m.name);
    return names.size;
  }, [groups]);

  // 点击下拉外部关闭
  useEffect(() => {
    if (!agentMenuOpen) return;
    const onDown = (e) => {
      if (agentMenuRef.current && !agentMenuRef.current.contains(e.target)) {
        setAgentMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [agentMenuOpen]);

  const nothing = view.entries.length === 0;
  const enabledCount = view.entries.filter((entry) =>
    entry.variants.some((variant) => variant.enabled)
  ).length;

  return (
    <div className={`flex flex-col pb-10 ${useMobileHeaderActions ? "gap-3" : "gap-4"}`}>
      {/* 搜索 + Agent 筛选 + 重新扫描（顶部固定，不随列表滚动） */}
      <div
        className={`z-30 border-b border-border bg-background ${
          useMobileHeaderActions
            ? "-mx-4 px-4 pb-3 pt-0 md:sticky md:top-0 md:-mx-6 md:px-6 md:py-4"
            : "sticky top-0 -mx-5 px-5 py-4 md:-mx-6 md:px-6"
        }`}
      >
        <div className="flex flex-col items-center gap-2 sm:flex-row md:gap-3">
          <div
            className={`relative flex-1 w-full ${
              useMobileHeaderActions
                ? mobileSearchOpen
                  ? ""
                  : "hidden md:block"
                : ""
            }`}
          >
            <SearchField
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索 MCP 服务名称或命令..."
              onClear={() => setQuery("")}
              className="w-full bg-card/80"
              inputClassName="text-sm"
            />
          </div>

          {/* Agent 下拉筛选（自定义：显示名称+各自 MCP 数，点外部关闭） */}
          <div ref={agentMenuRef} className="relative w-full flex-shrink-0 sm:w-[200px]">
            <button
              type="button"
              onClick={() => setAgentMenuOpen((o) => !o)}
              className="flex h-9 w-full items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 text-sm transition-colors hover:border-foreground/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
            >
              <span className="flex items-center gap-2 min-w-0">
                {selectedAgent ? (
                  <>
                    <OwnerAvatar agentId={selectedAgent.id} avatar={selectedAgent.avatar} label={selectedAgent.name} />
                    <span className="truncate">{selectedAgent.name}</span>
                  </>
                ) : (
                  <>
                    <Boxes className="w-4 h-4 text-muted-foreground" />
                    <span className="text-muted-foreground">全部 Agent</span>
                  </>
                )}
              </span>
              <ChevronDown
                className={`w-4 h-4 text-muted-foreground transition-transform flex-shrink-0 ${agentMenuOpen ? "rotate-180" : ""}`}
              />
            </button>
            {agentMenuOpen && (
              <div className="absolute right-0 z-40 mt-1.5 max-h-72 w-full min-w-[200px] overflow-y-auto rounded-lg border border-border bg-popover p-1 shadow-lg nice-scrollbar">
                <button
                  type="button"
                  onClick={() => {
                    setAgentFilter("__all__");
                    setAgentMenuOpen(false);
                  }}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-sm transition-colors ${
                    agentFilter === "__all__" ? "bg-[var(--color-primary)]/10 text-[var(--color-primary)]" : "hover:bg-muted"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <Boxes className="w-4 h-4" /> 全部 Agent
                  </span>
                  <Badge variant="secondary" className="h-4 px-1.5 text-[10px] bg-muted/60 border-none text-muted-foreground">
                    {totalUnique}
                  </Badge>
                </button>
                {agentOptions.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => {
                      setAgentFilter(a.id);
                      setAgentMenuOpen(false);
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-sm transition-colors ${
                      agentFilter === a.id ? "bg-[var(--color-primary)]/10 text-[var(--color-primary)]" : "hover:bg-muted"
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <OwnerAvatar agentId={a.id} avatar={a.avatar} label={a.name} />
                      <span className="truncate">{a.name}</span>
                    </span>
                    <Badge variant="secondary" className="h-4 px-1.5 text-[10px] bg-muted/60 border-none text-muted-foreground flex-shrink-0">
                      {a.count}
                    </Badge>
                  </button>
                ))}
              </div>
            )}
          </div>

          <Button
            variant="outline"
            size="icon"
            onClick={scan}
            disabled={loading}
            className={`h-9 w-9 flex-shrink-0 rounded-lg p-0 ${
              useMobileHeaderActions ? "hidden md:inline-flex" : ""
            }`}
            title={loading ? "扫描中" : "重新扫描"}
            aria-label={loading ? "正在扫描 MCP 配置" : "重新扫描 MCP 配置"}
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="flex flex-col items-center justify-center py-20 text-muted-foreground">
          <RefreshCw className="w-8 h-8 animate-spin mb-4 opacity-50" />
          <p className="text-sm">正在扫描 MCP 配置...</p>
        </div>
      ) : error ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-red-500/20 bg-red-500/10 text-red-500">
            <Server className="h-5 w-5" />
          </div>
          <h3 className="text-base font-medium">扫描失败</h3>
          <p className="text-muted-foreground mt-2 max-w-md text-sm">{error}</p>
        </div>
      ) : nothing ? (
        <motion.div variants={fadeInUp} className="flex flex-col items-center justify-center py-20 text-center">
          <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-muted/40 text-muted-foreground">
            <Wrench className="h-5 w-5" />
          </div>
          <h3 className="text-base font-medium">没有匹配的 MCP 服务</h3>
          <p className="mt-2 max-w-xs text-sm text-muted-foreground">尝试更换关键词或重新扫描</p>
        </motion.div>
      ) : (
        <div>
          {view.entries.length > 0 && (
            <>
              <div className="mb-3 flex items-center justify-between text-xs text-muted-foreground">
                <span className="font-medium">MCP 服务</span>
                <span className="tabular-nums">{enabledCount} / {view.entries.length} 已启用</span>
              </div>
              <motion.div layout className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 md:grid-cols-3">
                <AnimatePresence mode="popLayout">
                  {view.entries.map((entry) => (
                    <McpCard key={entry.name} entry={entry} onOpen={setDetailMcp} />
                  ))}
                </AnimatePresence>
              </motion.div>
            </>
          )}
        </div>
      )}

      {detailMcp && (
        <McpDetailModal entry={detailMcp} onClose={() => setDetailMcp(null)} onChanged={scan} />
      )}
    </div>
  );
}

export function McpsPage() {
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
            <Server className="h-4 w-4" />
          </span>
          <h1 className="text-xl font-medium text-foreground">MCP 管理</h1>
        </div>
        <McpsContent />
      </div>
    </motion.div>
  );
}
