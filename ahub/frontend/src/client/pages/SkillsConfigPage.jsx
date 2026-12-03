/**
 * [INPUT]: 依赖 @/components/ui (button, badge, dropdown-menu), framer-motion, @/lib/motion, lucide-react
 * [OUTPUT]: 对外提供 SkillsConfigPage 页面组件与 SkillsContent
 * [POS]: pages/ 的技能中心与技能商店（SkillHub嵌入）页
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { useState, useMemo, useEffect, useCallback, useRef } from "react";
import { createPortal } from "react-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { pageTransition, fadeInUp } from "@/lib/motion";
import {
  X,
  FolderSearch,
  RefreshCw,
  Package,
  ChevronDown,
  Filter,
  Trash2,
  Share2,
  Loader2,
  FileText,
  Store,
  UserPlus,
  ExternalLink,
  Check,
  Globe,
  Zap,
  Cpu,
  Sparkles,
} from "lucide-react";
import { NativeWebHost, USE_NATIVE_VIEW, hasNativeViewApi } from "@/components/common/NativeWebHost";
import AgentPickerDialog from "@/components/common/AgentPickerDialog";
import { MobileIconButton } from "@/components/common/MobileIconButton";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import SearchField from "@/components/common/SearchField";
import { MarkdownView } from "@/components/common/MarkdownView";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
} from "@/components/ui/dropdown-menu";
import { useEdenStore } from "~/store/useEdenStore";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { AgentAvatar } from "@/components/common/AgentAvatar";

const SKILL_HUB_URL = "https://skillhub.cn/skills?category=content-creation&sortBy=score";

// 来源徽章配色：个人/插件/系统/内置
const SOURCE_STYLES = {
  个人: "bg-blue-500/10 text-blue-500",
  插件: "bg-purple-500/10 text-purple-500",
  系统: "bg-amber-500/10 text-amber-500",
  内置: "bg-emerald-500/10 text-emerald-500",
};

function stripMarkdownFrontmatter(content) {
  if (!content?.startsWith("---")) return content || "";
  const match = content.match(/^---\s*\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)/);
  return match ? content.slice(match[0].length).trimStart() : content;
}

function OwnerAvatar({ agentId, avatar, label, ring = false }) {
  return (
    <div
      title={label}
      className={`w-5 h-5 rounded-md overflow-hidden bg-muted/50 flex items-center justify-center flex-shrink-0 text-[11px] ${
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

/** 所属 Agent 头像栈：单个显示名字，多个叠放并标「N 个 Agent 共用」。 */
function OwnerStack({ owners }) {
  const shown = owners.slice(0, 4);
  const extra = owners.length - shown.length;
  return (
    <div className="flex items-center gap-2 min-w-0">
      <div className="flex -space-x-1.5 shrink-0">
        {shown.map((o) => (
          <OwnerAvatar key={o.id} agentId={o.id} avatar={o.avatar} label={o.name} ring />
        ))}
        {extra > 0 && (
          <div className="w-5 h-5 rounded-md ring-2 ring-[var(--color-card)] bg-muted text-muted-foreground flex items-center justify-center text-[9px] font-bold flex-shrink-0">
            +{extra}
          </div>
        )}
      </div>
      <span className="truncate text-[11px] text-muted-foreground">
        {owners.length === 1 ? owners[0].name : `${owners.length} 个 Agent 共用`}
      </span>
    </div>
  );
}

/**
 * 本地 Skill 卡片：技能名、描述（优先中文）、底部显示所属 Agent。
 * 点击打开详情弹窗（查看原文 / 分享到其它 Agent / 移除）。
 */
function SkillCard({ skill, owners, cnDesc, onOpen }) {
  const desc = cnDesc || skill.description;
  return (
    <motion.div layout variants={fadeInUp} className="relative h-full">
      <button
        type="button"
        onClick={() => onOpen?.(skill)}
        className="group flex h-full min-h-[176px] w-full flex-col justify-between overflow-hidden rounded-[10px] border border-border bg-card p-4 text-left transition-colors hover:border-foreground/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20"
      >
        <div>
          <div className="mb-3 flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-muted-foreground">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1 pt-0.5">
              <h4 className="truncate text-sm font-medium text-foreground">{skill.name}</h4>
              <div className="mt-1 flex items-center gap-2 text-[10px] text-muted-foreground">
                <Badge
                  className={`h-4 shrink-0 border-none px-1.5 text-[10px] whitespace-nowrap ${
                    SOURCE_STYLES[skill.source] || "bg-muted text-muted-foreground"
                  }`}
                >
                  {skill.source || "本地"}
                </Badge>
                {skill.pluginName && (
                  <span className="truncate font-mono" title={skill.pluginName}>
                    {skill.pluginName}
                  </span>
                )}
                {skill.version && <span>v{skill.version}</span>}
              </div>
            </div>
          </div>

          <p className="line-clamp-2 text-xs leading-5 text-muted-foreground min-h-[40px]">
            {desc || "暂无描述内容"}
          </p>
        </div>

        <div className="mt-3 border-t border-border pt-3">
          <OwnerStack owners={owners} />
        </div>
      </button>
    </motion.div>
  );
}

/**
 * Skill 详情弹窗：查看原始 SKILL.md、所属/共享 Agent、分享到其它 Agent、从当前 Agent 移除。
 */
export function SkillDetailModal({ skill, cnDesc, onClose, onChanged }) {
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [targets, setTargets] = useState([]); // 全部可关联 agent（含 hasIt 标记）
  const [picker, setPicker] = useState(null); // null | "add" | "remove"
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState(null);
  const [activeRel, setActiveRel] = useState("SKILL.md"); // 当前查看的文件
  const [fileData, setFileData] = useState(null); // {content, binary, ...}
  const [fileLoading, setFileLoading] = useState(false);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`/api/skills/detail?path=${encodeURIComponent(skill.path)}`);
      const d = await res.json();
      setDetail(d);
      const files = Array.isArray(d.files) ? d.files : [];
      const first = files.find((f) => f.rel === "SKILL.md") || files[0];
      if (first) setActiveRel(first.rel);
    } catch {
      setDetail({ content: "", sharedBy: [], files: [] });
    } finally {
      setLoading(false);
    }
  }, [skill.path]);

  useEffect(() => {
    if (!activeRel) return;
    let cancelled = false;
    setFileLoading(true);
    setFileData(null);
    (async () => {
      try {
        const res = await fetch(
          `/api/skills/file?path=${encodeURIComponent(skill.path)}&rel=${encodeURIComponent(activeRel)}`
        );
        const d = await res.json();
        if (!cancelled) setFileData(d);
      } catch {
        if (!cancelled) setFileData({ content: "", error: "读取失败" });
      } finally {
        if (!cancelled) setFileLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeRel, skill.path]);

  const loadTargets = useCallback(async () => {
    try {
      const res = await fetch(`/api/skills/link-targets?path=${encodeURIComponent(skill.path)}`);
      const data = await res.json();
      setTargets(data.targets || []);
    } catch {
      /* keep old */
    }
  }, [skill.path]);

  useEffect(() => {
    loadDetail();
    loadTargets();
  }, [loadDetail, loadTargets]);

  const skillFolder = skill.path.replace(/[/\\]+$/, "").split(/[/\\]/).pop();

  const doAdd = async (agentIds) => {
    setBusy(true);
    let ok = 0;
    try {
      for (const agentId of agentIds) {
        const res = await fetch("/api/skills/link", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: skill.path, agentId }),
        })
          .then((r) => r.json())
          .catch(() => ({}));
        if (res.success) ok += 1;
      }
      setToast(ok ? `已添加到 ${ok} 个 Agent` : "添加失败");
      await loadTargets();
      await loadDetail();
      onChanged?.();
      setPicker(null);
    } finally {
      setBusy(false);
    }
  };

  const doRemove = async (agentIds) => {
    setBusy(true);
    let ok = 0;
    let sourceGone = false;
    try {
      for (const agentId of agentIds) {
        const t = targets.find((x) => x.id === agentId);
        if (!t?.dir) continue;
        const p = `${t.dir.replace(/[/\\]+$/, "")}/${skillFolder}`;
        const res = await fetch("/api/skills/unlink", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: p }),
        })
          .then((r) => r.json())
          .catch(() => ({}));
        if (res.success) {
          ok += 1;
          if (p === skill.path.replace(/[/\\]+$/, "")) sourceGone = true;
        }
      }
      onChanged?.();
      setPicker(null);
      if (sourceGone) {
        onClose();
      } else {
        setToast(ok ? `已从 ${ok} 个 Agent 移除` : "移除失败");
        await loadTargets();
        await loadDetail();
      }
    } finally {
      setBusy(false);
    }
  };

  const addable = targets.filter((t) => !t.hasIt);
  const owned = targets.filter((t) => t.hasIt);

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[110] flex items-center justify-center bg-black/50 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={onClose}
    >
      <div
        className="flex max-h-[85vh] w-[92vw] max-w-4xl flex-col rounded-xl border border-border bg-popover shadow-[0_24px_60px_-28px_rgba(0,0,0,0.45)] animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between px-5 pt-5 pb-3 border-b border-border/40">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg border border-border bg-muted text-muted-foreground">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h3 className="truncate text-base font-medium">{skill.name}</h3>
              <div className="flex items-center gap-2 mt-0.5">
                <Badge
                  className={`text-[10px] h-4 px-1.5 border-none ${
                    SOURCE_STYLES[skill.source] || "bg-muted text-muted-foreground"
                  }`}
                >
                  {skill.source}
                </Badge>
                {skill.version && (
                  <span className="text-[10px] text-muted-foreground/70">v{skill.version}</span>
                )}
                {detail?.isSymlink && (
                  <span
                    className="text-[10px] text-muted-foreground/70 flex items-center gap-0.5"
                    title="此处为软链接"
                  >
                    <Share2 className="w-3 h-3" /> 软链
                  </span>
                )}
              </div>
            </div>
          </div>
          <button
            onClick={onClose}
            className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4 nice-scrollbar">
          {/* 中文描述 */}
          <p className="text-sm text-foreground/90 leading-relaxed">
            {cnDesc || skill.description || "暂无描述"}
          </p>

          {/* 共享 Agent */}
          {detail?.sharedBy?.length > 0 && (
            <div className="flex items-center gap-2 flex-wrap text-xs">
              <span className="text-muted-foreground">共享于：</span>
              {detail.sharedBy.map((a) => (
                <span
                  key={a.id}
                  className="flex items-center gap-1 rounded-md bg-muted/50 px-2 py-0.5"
                >
                  <OwnerAvatar agentId={a.id} avatar={a.avatar} label={a.name} />
                  {a.name}
                </span>
              ))}
            </div>
          )}

          {/* 路径 */}
          <div className="text-[11px] text-muted-foreground/70 flex items-center gap-1.5">
            <FolderSearch className="w-3 h-3 flex-shrink-0" />
            <span className="break-all">{detail?.realPath || skill.path}</span>
          </div>

          {/* 文件浏览器：左侧文件列表 + 右侧文件内容 */}
          <div>
            <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <FolderSearch className="w-3.5 h-3.5" /> 技能文件
              {detail?.files?.length > 0 && (
                <span className="text-muted-foreground/60 font-normal">
                  （{detail.files.length}）
                </span>
              )}
            </div>
            {loading ? (
              <div className="flex items-center justify-center py-8 text-muted-foreground">
                <Loader2 className="w-5 h-5 animate-spin" />
              </div>
            ) : (
              <div className="flex h-[46vh] gap-3 overflow-hidden rounded-lg border border-border/50">
                {/* 左侧：文件列表 */}
                <div className="w-48 flex-shrink-0 bg-muted/20 overflow-y-auto nice-scrollbar py-1.5">
                  {(detail?.files || []).length === 0 ? (
                    <div className="text-[11px] text-muted-foreground px-3 py-2">无文件</div>
                  ) : (
                    (detail?.files || []).map((f) => {
                      const active = f.rel === activeRel;
                      const depth = f.rel.split("/").length - 1;
                      return (
                        <button
                          key={f.rel}
                          onClick={() => setActiveRel(f.rel)}
                          title={f.rel}
                          className={`w-full flex items-center gap-1.5 px-2.5 py-1.5 text-left text-[12px] transition-colors ${
                            active
                              ? "bg-[var(--color-primary)]/15 text-[var(--color-primary)] font-medium"
                              : "text-muted-foreground hover:bg-muted/50"
                          }`}
                          style={{ paddingLeft: `${10 + depth * 12}px` }}
                        >
                          <FileText className="w-3.5 h-3.5 flex-shrink-0 opacity-70" />
                          <span className="truncate">{f.name}</span>
                        </button>
                      );
                    })
                  )}
                </div>
                {/* 右侧：文件内容 */}
                <div className="flex-1 overflow-y-auto nice-scrollbar py-3 pr-3">
                  {fileLoading ? (
                    <div className="flex items-center justify-center py-8 text-muted-foreground">
                      <Loader2 className="w-5 h-5 animate-spin" />
                    </div>
                  ) : fileData?.error ? (
                    <div className="text-sm text-red-500 px-1">{fileData.error}</div>
                  ) : fileData?.binary ? (
                    <div className="text-sm text-muted-foreground px-1">
                      二进制文件，不支持预览（{(fileData.size / 1024).toFixed(1)} KB）
                    </div>
                  ) : activeRel.toLowerCase().endsWith(".md") ? (
                    <MarkdownView
                      content={stripMarkdownFrontmatter(fileData?.content) || "（空文件）"}
                      variant="article"
                      resolveBaseDir={detail?.realPath || skill.path}
                      className="px-1 text-[13px]"
                    />
                  ) : (
                    <pre className="text-[12px] leading-relaxed whitespace-pre-wrap break-words font-mono text-foreground/90 px-1">
                      {fileData?.content || "（空文件）"}
                    </pre>
                  )}
                  {fileData?.truncated && (
                    <div className="text-[11px] text-amber-500 mt-2 px-1">内容过长，已截断显示</div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Footer 操作 */}
        <div className="px-5 py-3 border-t border-border/40 flex items-center justify-between gap-3">
          <span className="text-[11px] text-muted-foreground">{toast}</span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setPicker("add")}
              className="h-9 gap-1.5 rounded-lg font-medium"
            >
              <UserPlus className="w-4 h-4" />
              添加到 Agent
            </Button>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setPicker("remove")}
              className="h-9 gap-1.5 rounded-lg border-red-500/30 font-medium text-red-500 hover:bg-red-500/10 hover:text-red-600"
            >
              {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
              移除
            </Button>
          </div>
        </div>
      </div>

      {picker === "add" && (
        <AgentPickerDialog
          title="添加到 Agent"
          subtitle={`把技能「${skill.name}」共享给以下 Agent`}
          items={addable.map((t) => ({ key: t.id, label: t.name, avatar: t.avatar }))}
          emptyText="所有 Agent 都已拥有该技能"
          actions={[{ id: "add", label: "添加", icon: <UserPlus className="w-4 h-4" /> }]}
          busy={busy}
          onConfirm={(_, ids) => doAdd(ids)}
          onClose={() => setPicker(null)}
        />
      )}
      {picker === "remove" && (
        <AgentPickerDialog
          title="从 Agent 移除"
          subtitle={`选择要移除技能「${skill.name}」的 Agent`}
          items={owned.map((t) => ({ key: t.id, label: t.name, avatar: t.avatar }))}
          emptyText="该技能尚未关联任何 Agent"
          actions={[
            { id: "remove", label: "移除", danger: true, icon: <Trash2 className="w-4 h-4" /> },
          ]}
          busy={busy}
          onConfirm={(_, ids) => doRemove(ids)}
          onClose={() => setPicker(null)}
        />
      )}
    </div>,
    document.body
  );
}

export function SkillsContent({ setMobileHeaderActions = null } = {}) {
  const [query, setQuery] = useState("");
  const [selectedAgent, setSelectedAgent] = useState("all");
  const [groups, setGroups] = useState([]); // 后端按 agent 名单分组的结果
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [descMap, setDescMap] = useState({}); // skill path -> 中文描述
  const [detailSkill, setDetailSkill] = useState(null); // 打开详情的 skill
  const [tab, setTab] = useState("local"); // local | store
  const [toast, setToast] = useState(null);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);

  // 嵌入 Store iframe 状态
  const [iframeKey, setIframeKey] = useState(0);
  const [iframeLoading, setIframeLoading] = useState(true);

  const useMobileHeaderActions = !!setMobileHeaderActions;

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 3500);
    return () => clearTimeout(timer);
  }, [toast]);

  // 检测当前是否处于 Electron 桌面客户端环境中（与 Web AI / OfficialChatWindow 逻辑保持一致）
  const isElectron =
    typeof window !== "undefined" &&
    (hasNativeViewApi() ||
      !!window.ahubNative ||
      (window.navigator?.userAgent?.toLowerCase() || "").includes("electron") ||
      window.location.search.includes("preload="));

  const storeAgents = useEdenStore((state) => state.agents);

  // 本地 skill 扫描：后端按已连 agent 名单分组（目录归属 + 类型分类）。
  const scan = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/skills/local");
      const data = await res.json();
      const ags = Array.isArray(data.agents) ? data.agents : [];
      setGroups(ags);
      if (data.error) setError(data.error);

      // 中文描述：按 path 去重收集（不同插件可共用同一 skill name），交后端 LLM 翻译（带缓存），异步回填
      const uniq = new Map();
      (data.skills || []).forEach((s) => {
        if (!uniq.has(s.path)) {
          uniq.set(s.path, { name: s.name, description: s.description || "", path: s.path });
        }
      });
      if (uniq.size > 0) {
        fetch("/api/skills/translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: Array.from(uniq.values()) }),
        })
          .then((r) => r.json())
          .then((d) => setDescMap(d.descriptions || {}))
          .catch(() => {});
      }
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

  const refreshIframe = useCallback(() => {
    setIframeLoading(true);
    setIframeKey((prev) => prev + 1);
  }, []);

  useEffect(() => {
    if (!setMobileHeaderActions) return undefined;
    if (tab === "store") {
      setMobileHeaderActions(
        <div className="flex items-center gap-1">
          <a
            href={SKILL_HUB_URL}
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
            title="在新标签页打开 SkillHub"
          >
            <ExternalLink className="w-4 h-4" />
          </a>
          <MobileIconButton
            icon={RefreshCw}
            onClick={refreshIframe}
            loading={iframeLoading}
            label="刷新 SkillHub 页面"
          />
        </div>
      );
    } else {
      setMobileHeaderActions(
        <div className="flex items-center gap-1">
          <MobileSearchButton
            onClick={() => setMobileSearchOpen((open) => !open)}
            active={mobileSearchOpen || !!query}
            label="搜索技能"
          />
          <MobileIconButton
            icon={RefreshCw}
            onClick={scan}
            loading={loading}
            label="重新扫描本地技能"
          />
        </div>
      );
    }
    return () => setMobileHeaderActions(null);
  }, [
    setMobileHeaderActions,
    mobileSearchOpen,
    query,
    loading,
    iframeLoading,
    tab,
    scan,
    refreshIframe,
  ]);

  // 头像：优先用后端给的，回退到 store 里按名匹配的（更新更及时）
  const avatarFor = useCallback(
    (group) => {
      if (group?.avatar) return group.avatar;
      const a = storeAgents.find((x) => x.id === group?.id || x.name === group?.name);
      return a?.avatar;
    },
    [storeAgents]
  );

  // 去重 + 搜索 + Agent 过滤：同一技能（path）可被共用同一 skill 目录的多个 Agent 引用，
  // 聚合成一张卡片，owners 收集所有引用它的 Agent（与 MCP 页同逻辑）。
  const view = useMemo(() => {
    const q = query.trim();
    const matchSkill = (s) =>
      !q || fuzzyMatchFields([s.name, s.description, s.pluginName], q);

    const dedup = new Map();
    for (const g of groups) {
      const owner = { id: g.id, name: g.name, avatar: avatarFor(g) };
      for (const s of g.skills || []) {
        if (!matchSkill(s)) continue;
        const ex = dedup.get(s.path);
        if (ex) {
          if (!ex.owners.some((o) => o.id === owner.id)) ex.owners.push(owner);
        } else {
          dedup.set(s.path, { skill: s, owners: [owner] });
        }
      }
    }

    let skills = [...dedup.values()].sort((a, b) => a.skill.name.localeCompare(b.skill.name));

    // 按所属 Agent 过滤（只看某个 Agent 用到的技能，卡片仍标全部共用方）
    if (selectedAgent !== "all") {
      skills = skills.filter(({ owners }) => owners.some((o) => o.id === selectedAgent));
    }

    return { skills };
  }, [groups, query, selectedAgent, avatarFor]);

  const selectedLabel =
    selectedAgent === "all"
      ? "全部 Agent"
      : groups.find((g) => g.id === selectedAgent)?.name || selectedAgent;

  const totalUnique = useMemo(() => {
    const paths = new Set();
    for (const g of groups) for (const s of g.skills || []) paths.add(s.path);
    return paths.size;
  }, [groups]);

  const nothingToShow = view.skills.length === 0;

  return (
    <div className={`flex flex-col pb-8 ${useMobileHeaderActions ? "gap-3" : "gap-4"}`}>
      {/* 顶部工具栏：本地/商店 分段 + 对应操作 */}
      <div
        className={`z-30 border-b border-border bg-background ${
          useMobileHeaderActions
            ? "-mx-4 flex flex-wrap items-center gap-2 px-4 pb-3 pt-0 md:sticky md:top-0 md:-mx-6 md:px-6 md:py-4"
            : "sticky top-0 -mx-5 flex flex-col gap-3 px-5 py-4 md:-mx-6 md:flex-row md:items-center md:justify-between md:px-6"
        }`}
      >
        {/* 本地 / 商店 分段 */}
        <div className="flex min-w-0 shrink-0 items-center gap-0.5 rounded-lg border border-border bg-muted/60 p-0.5">
          {[
            { key: "local", label: "本地", icon: Package },
            { key: "store", label: "商店", icon: Store },
          ].map((t) => {
            const active = tab === t.key;
            const Icon = t.icon;
            return (
              <button
                key={t.key}
                onClick={() => setTab(t.key)}
                className={`flex h-8 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors ${
                  active
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className="w-4 h-4" />
                {t.label}
              </button>
            );
          })}
        </div>

        {/* 本地模式工具栏：搜索 + Agent筛选 + 刷新 */}
        {tab === "local" ? (
          <div className="flex flex-1 items-center gap-2 justify-end min-w-0">
            {/* 搜索框 */}
            <div
              className={`relative min-w-0 w-full max-w-sm ${
                useMobileHeaderActions
                  ? mobileSearchOpen
                    ? "order-first w-full md:order-none"
                    : "hidden md:block"
                  : ""
              }`}
            >
              <SearchField
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索本地技能..."
                onClear={() => setQuery("")}
                className="w-full bg-card/80"
                inputClassName="text-sm"
              />
            </div>

            {/* Agent 筛选下拉 */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="outline"
                  className={`h-9 shrink-0 justify-between gap-2 rounded-lg border-border bg-card px-3 text-sm font-normal hover:border-foreground/25 hover:bg-card ${
                    useMobileHeaderActions
                      ? "min-w-0 flex-1 md:w-full md:max-w-[180px]"
                      : "w-full max-w-[180px]"
                  }`}
                >
                  <Filter className="w-4 h-4 shrink-0" />
                  <span className="truncate">{selectedLabel}</span>
                  <ChevronDown className="w-4 h-4 opacity-50 shrink-0" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                className="z-[120] max-h-[400px] w-72 overflow-y-auto rounded-lg border-border bg-[var(--color-card)] p-1 shadow-lg custom-scrollbar"
                align="start"
              >
                <DropdownMenuLabel className="px-3 py-2 text-[10px] font-medium text-muted-foreground">
                  按 Agent 过滤
                </DropdownMenuLabel>
                <DropdownMenuSeparator className="bg-border" />
                <DropdownMenuRadioGroup value={selectedAgent} onValueChange={setSelectedAgent}>
                  <DropdownMenuRadioItem
                    value="all"
                    className="flex cursor-pointer items-center justify-between rounded-md px-3 py-2 text-sm font-medium focus:bg-[var(--color-primary)]/10"
                  >
                    <span>全部 Agent</span>
                    <Badge
                      variant="secondary"
                      className="h-4 px-1.5 text-[10px] bg-muted/50 text-muted-foreground border-none"
                    >
                      {totalUnique}
                    </Badge>
                  </DropdownMenuRadioItem>
                  {groups.map((g) => (
                    <DropdownMenuRadioItem
                      key={g.id}
                      value={g.id}
                      className="flex cursor-pointer items-center justify-between rounded-md px-3 py-2 text-sm focus:bg-[var(--color-primary)]/10"
                    >
                      <span className="flex items-center gap-2 truncate mr-2">
                        <OwnerAvatar agentId={g.id} avatar={avatarFor(g)} label={g.name} />
                        {g.name}
                      </span>
                      <Badge
                        variant="secondary"
                        className={`h-4 px-1.5 text-[10px] border-none ${
                          g.count > 0
                            ? "bg-muted/50 text-muted-foreground"
                            : "bg-transparent text-muted-foreground/40"
                        }`}
                      >
                        {g.count > 0 ? g.count : "—"}
                      </Badge>
                    </DropdownMenuRadioItem>
                  ))}
                </DropdownMenuRadioGroup>
              </DropdownMenuContent>
            </DropdownMenu>

            {/* 重新扫描（图标按钮） */}
            <Button
              variant="outline"
              size="icon"
              onClick={scan}
              disabled={loading}
              className={`h-9 w-9 shrink-0 rounded-lg border-border bg-card p-0 hover:bg-muted ${
                useMobileHeaderActions ? "hidden md:inline-flex" : ""
              }`}
              title="重新扫描本地技能"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            </Button>
          </div>
        ) : (
          /* 商店模式工具栏：跳转外链 + 刷新 */
          <div className="flex items-center gap-2">
            <a
              href={SKILL_HUB_URL}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground transition-colors hover:border-foreground/25 hover:bg-muted"
              title="在浏览器新标签页中打开 SkillHub"
            >
              <Globe className="w-3.5 h-3.5 text-muted-foreground" />
              <span>打开 SkillHub</span>
              <ExternalLink className="w-3.5 h-3.5 text-muted-foreground ml-0.5" />
            </a>
            <Button
              variant="outline"
              size="icon"
              onClick={refreshIframe}
              disabled={iframeLoading}
              className={`h-9 w-9 shrink-0 rounded-lg border-border bg-card p-0 hover:bg-muted ${
                useMobileHeaderActions ? "hidden md:inline-flex" : ""
              }`}
              title="刷新页面"
            >
              <RefreshCw className={`w-4 h-4 ${iframeLoading ? "animate-spin" : ""}`} />
            </Button>
          </div>
        )}
      </div>

      {tab === "store" ? (
        /* 商店：迁移 Web AI 的官方渲染逻辑 */
        <div className="relative w-full rounded-2xl border border-border bg-card overflow-hidden shadow-sm h-[calc(100vh-170px)] min-h-[620px] flex flex-col">
          {isElectron && USE_NATIVE_VIEW && hasNativeViewApi() ? (
            /* 原生 BrowserView 渲染（体感对标浏览器标签页，彻底规避 X-Frame-Options 限制） */
            <NativeWebHost
              url={SKILL_HUB_URL}
              meta={{
                agentId: "skillhub",
                agentName: "SkillHub 技能商店",
                isMiniProgram: true,
                reloadOnAttach: true,
              }}
            />
          ) : isElectron ? (
            /* 桌面端回退方案：<webview> 标签内嵌，同样可绕过 X-Frame-Options */
            <webview
              src={SKILL_HUB_URL}
              partition="persist:skillhub"
              className="w-full h-full border-none"
              style={{ width: "100%", height: "100%" }}
              allowpopups="true"
            />
          ) : (
            /* 浏览器模式：展示与 Web AI 一致的官方直连卡片 */
            <div className="w-full h-full flex items-center justify-center p-4 sm:p-8 overflow-y-auto">
              <div className="max-w-xl w-full p-6 sm:p-8 rounded-3xl bg-card border border-border shadow-2xl text-center space-y-6 sm:space-y-7 relative overflow-hidden">
                {/* 背景光晕 */}
                <div className="absolute -top-16 -right-16 w-36 h-36 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
                <div className="absolute -bottom-16 -left-16 w-36 h-36 rounded-full bg-blue-500/10 blur-3xl pointer-events-none" />

                {/* 头部 Icon */}
                <div className="flex justify-center relative">
                  <div className="w-20 h-20 rounded-2xl bg-muted/50 border border-border flex items-center justify-center p-4 shadow-xl relative transform transition-transform hover:scale-105">
                    <Store className="w-10 h-10 text-primary" />
                    <span className="absolute -bottom-1.5 -right-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 shadow-md">
                      <Sparkles className="w-3 h-3 text-white" />
                    </span>
                  </div>
                </div>

                {/* 标题 & 描述 */}
                <div className="space-y-3">
                  <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[10px] font-bold bg-primary/10 border border-primary/20 text-primary tracking-wider">
                    ✨ 原厂直连 • 内容创作高分技能
                  </div>
                  <h3 className="text-xl sm:text-2xl font-bold tracking-tight text-foreground">
                    SkillHub 技能社区
                  </h3>
                  <p className="text-xs sm:text-sm text-muted-foreground leading-relaxed max-w-md mx-auto">
                    专为 AI 助手打造的高质量技能库，聚合海量全网精选、评分最高的内容创作类 Skills。
                  </p>
                </div>

                {/* 三大优势特性卡片 */}
                <div className="grid grid-cols-3 gap-3 text-left">
                  <div className="p-3 rounded-xl border border-border bg-muted/30 space-y-1">
                    <div className="flex items-center gap-1 text-[11px] font-bold text-foreground">
                      <Zap className="w-3.5 h-3.5 text-primary shrink-0" />
                      <span>全网高分</span>
                    </div>
                    <p className="text-[10px] text-muted-foreground leading-relaxed">
                      严格按评分与热度排序，沉淀优质提示词与指令。
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-border bg-muted/30 space-y-1">
                    <div className="flex items-center gap-1 text-[11px] font-bold text-foreground">
                      <Cpu className="w-3.5 h-3.5 text-primary shrink-0" />
                      <span>桌面端内嵌</span>
                    </div>
                    <p className="text-[10px] text-muted-foreground leading-relaxed">
                      在 Eden 桌面端中支持原生沙箱无缝内嵌浏览。
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-border bg-muted/30 space-y-1">
                    <div className="flex items-center gap-1 text-[11px] font-bold text-foreground">
                      <ExternalLink className="w-3.5 h-3.5 text-primary shrink-0" />
                      <span>即开即用</span>
                    </div>
                    <p className="text-[10px] text-muted-foreground leading-relaxed">
                      支持一键复制，随时同步关联到任意本地 Agent。
                    </p>
                  </div>
                </div>

                {/* 动作按钮 */}
                <div className="flex flex-col sm:flex-row gap-3 justify-center items-center pt-2">
                  <a
                    href={SKILL_HUB_URL}
                    target="_blank"
                    rel="noreferrer"
                    className="w-full sm:w-auto h-11 px-6 rounded-xl font-medium text-xs flex items-center justify-center gap-2 bg-primary text-primary-foreground shadow-lg shadow-primary/20 hover:opacity-90 active:scale-[0.98] transition-all cursor-pointer"
                  >
                    <span>在新窗口打开 SkillHub 浏览</span>
                    <ExternalLink className="w-4 h-4" />
                  </a>
                </div>
              </div>
            </div>
          )}
        </div>
      ) : (
        /* 本地：本地技能卡片列表 */
        <div>
          {loading ? (
            <div className="flex flex-col items-center justify-center py-20 text-muted-foreground">
              <RefreshCw className="w-8 h-8 animate-spin mb-4 opacity-50" />
              <p className="text-sm">正在扫描本地技能...</p>
            </div>
          ) : error ? (
            <div className="flex flex-col items-center justify-center py-20 text-center">
              <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-red-500/20 bg-red-500/10 text-red-500">
                <Package className="h-5 w-5" />
              </div>
              <h3 className="text-base font-medium">扫描失败</h3>
              <p className="text-muted-foreground mt-2 max-w-md text-sm">{error}</p>
            </div>
          ) : nothingToShow ? (
            <motion.div
              variants={fadeInUp}
              className="flex flex-col items-center justify-center py-20 text-center"
            >
              <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-muted/40 text-muted-foreground">
                <FolderSearch className="h-5 w-5" />
              </div>
              <h3 className="text-base font-medium">没有匹配的技能</h3>
              <p className="text-muted-foreground mt-2 max-w-xs">尝试更换关键词或切换 Agent 过滤</p>
            </motion.div>
          ) : (
            <>
              {view.skills.length > 0 && (
                <>
                  <div className="mb-3 flex items-center justify-between text-xs text-muted-foreground">
                    <span className="font-medium">本地技能</span>
                    <span className="tabular-nums">{view.skills.length} 个技能</span>
                  </div>
                  <motion.div
                    layout
                    className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 md:grid-cols-3"
                  >
                    <AnimatePresence mode="popLayout">
                      {view.skills.map(({ skill, owners }) => (
                        <SkillCard
                          key={skill.path}
                          skill={skill}
                          owners={owners}
                          cnDesc={descMap[skill.path]}
                          onOpen={setDetailSkill}
                        />
                      ))}
                    </AnimatePresence>
                  </motion.div>
                </>
              )}
            </>
          )}
        </div>
      )}

      {detailSkill && (
        <SkillDetailModal
          skill={detailSkill}
          cnDesc={descMap[detailSkill.path]}
          onClose={() => setDetailSkill(null)}
          onChanged={scan}
        />
      )}

      {toast && (
        <div className="fixed bottom-6 right-6 z-[130] flex items-center gap-2 rounded-lg border border-primary/20 bg-popover px-4 py-3 text-xs font-medium text-foreground shadow-lg animate-in slide-in-from-bottom-2 fade-in">
          <Check className="h-4 w-4 text-emerald-500" />
          <span>{toast}</span>
        </div>
      )}
    </div>
  );
}

export function SkillsConfigPage() {
  const discoverRepos = useEdenStore((state) => state.discoverRepos);
  const [isLoading, setIsLoading] = useState(false);

  const handleAction = async (fn) => {
    setIsLoading(true);
    await fn();
    setTimeout(() => setIsLoading(false), 1500);
  };

  return (
    <motion.div
      initial="initial"
      animate="animate"
      exit="exit"
      variants={pageTransition}
      className="mx-auto w-full max-w-[1440px] px-4 pb-8 pt-3 sm:px-6 md:px-8 md:pt-5"
    >
      <div className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-primary">
              <Package className="h-4 w-4" />
            </span>
            <h1 className="truncate text-xl font-medium text-foreground">技能中心</h1>
          </div>
          <Button
            variant="outline"
            className="h-9 gap-2 rounded-lg border-border font-medium"
            onClick={() => handleAction(discoverRepos)}
            disabled={isLoading}
            title="搜索系统中可能包含技能的仓库"
          >
            <FolderSearch className={`h-4 w-4 ${isLoading ? "animate-pulse" : ""}`} />
            搜索仓库
          </Button>
        </div>

        <SkillsContent />
      </div>
    </motion.div>
  );
}
