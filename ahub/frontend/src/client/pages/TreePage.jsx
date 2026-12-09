/**
 * INPUT: treeAPI 本地文件接口、react-router-dom 导航
 * OUTPUT: Tree 本地 Markdown 文件树页面（含蒸馏审核、自检、使用台账）
 * POS: /tree 路由，从「我的」进入
 * PROTOCOL: Tree 文件是用户资产；页面只读写 /api/tree 暴露的本地 Tree 根目录
 */
import React from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ChevronsUpDown,
  ChevronRight,
  ChevronsDownUp,
  Clock,
  Copy,
  Edit3,
  Eye,
  FilePlus,
  FileText,
  Folder,
  FolderPlus,
  FolderOpen,
  GitBranch,
  Link2,
  Loader2,
  PenLine,
  RefreshCcw,
  RefreshCw,
  Search,
  Save,
  ScanSearch,
  Sparkles,
  Bot,
  Trash2,
  RotateCcw,
  ShieldCheck,
  CheckCircle2,
} from "lucide-react";
import { treeAPI } from "@/services/api";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { MarkdownView } from "@/components/common/MarkdownView";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

function firstMarkdownPath(nodes) {
  for (const node of nodes || []) {
    if (node.type === "file" && node.path.endsWith(".md")) return node.path;
    const child = firstMarkdownPath(node.children || []);
    if (child) return child;
  }
  return "";
}

function splitFrontmatter(text) {
  if (!text || (!text.startsWith("---\n") && !text.startsWith("---\r\n"))) {
    return { frontmatter: "", body: text || "" };
  }
  const match = text.match(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n)*/);
  if (!match) return { frontmatter: "", body: text };
  return {
    frontmatter: match[0],
    body: text.slice(match[0].length),
  };
}

function fileNameLabel(path) {
  const name = String(path || "").split("/").pop() || "";
  return name.endsWith(".md") ? name.slice(0, -3) : name;
}

function countMdFiles(nodes) {
  let count = 0;
  for (const node of nodes || []) {
    if (node.type === "file" && node.path.endsWith(".md")) count += 1;
    if (node.children) count += countMdFiles(node.children);
  }
  return count;
}

function filterTree(nodes, query) {
  const trimmed = query.trim().toLowerCase();
  if (!trimmed) return nodes;
  return (nodes || []).reduce((acc, node) => {
    if (node.name.toLowerCase().includes(trimmed)) {
      acc.push(node);
    } else if (node.type === "folder" && node.children) {
      const filtered = filterTree(node.children, trimmed);
      if (filtered.length) acc.push({ ...node, children: filtered });
    }
    return acc;
  }, []);
}

function collectFolderPaths(nodes, set) {
  for (const node of nodes || []) {
    if (node.type === "folder") {
      // 05-来源与证据 属于底层流水账与机器事实依据，默认折叠收起，把主干视野完全留给 01~04 核心知识
      if (!node.path.startsWith("05-来源与证据")) {
        set.add(node.path);
      }
      collectFolderPaths(node.children, set);
    }
  }
}

export function TreePage() {
  const navigate = useNavigate();
  const [tree, setTree] = React.useState([]);
  const [selectedPath, setSelectedPath] = React.useState("");
  const [file, setFile] = React.useState(null);
  const [draft, setDraft] = React.useState("");
  const [mode, setMode] = React.useState("preview");
  const [loading, setLoading] = React.useState(true);
  const [searchQuery, setSearchQuery] = React.useState("");
  const [expandedPaths, setExpandedPaths] = React.useState(new Set());
  const [fileLoading, setFileLoading] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState("");
  const [lintOpen, setLintOpen] = React.useState(false);
  const [lintReport, setLintReport] = React.useState(null);
  const [lintLoading, setLintLoading] = React.useState(false);
  const [lintError, setLintError] = React.useState("");
  const [usageOpen, setUsageOpen] = React.useState(false);
  const [usageReport, setUsageReport] = React.useState(null);
  const [usageLoading, setUsageLoading] = React.useState(false);
  const [usageError, setUsageError] = React.useState("");
  const [clearingReviewPath, setClearingReviewPath] = React.useState("");

  const { frontmatter: originalFrontmatter, body: originalBody } = React.useMemo(
    () => splitFrontmatter(file?.content || ""),
    [file]
  );
  const dirty = Boolean(file && draft !== originalBody);

  const filteredTree = React.useMemo(() => filterTree(tree, searchQuery), [tree, searchQuery]);
  const isSearchActive = searchQuery.trim().length > 0;
  const [treeRootPath, setTreeRootPath] = React.useState("");

  // 右键菜单与文件管理状态
  const [treeContextMenu, setTreeContextMenu] = React.useState(null);
  const treeContextMenuRef = React.useRef(null);
  const menuOpenedAtRef = React.useRef(0);
  const [treeToast, setTreeToast] = React.useState(null);

  const [fsCreateDialog, setFsCreateDialog] = React.useState({
    open: false,
    type: "file",
    parentDir: "",
    name: "",
    error: "",
    submitting: false,
  });

  const [fsRenameDialog, setFsRenameDialog] = React.useState({
    open: false,
    targetNode: null,
    newName: "",
    error: "",
    submitting: false,
  });

  const [fsDeleteDialog, setFsDeleteDialog] = React.useState({
    open: false,
    targetNode: null,
    submitting: false,
  });

  // 监听全局 pointerdown，在菜单外部点击时关闭菜单；加入 150ms 保护期，避免 Mac 触控板双指轻点抬起时误触发关闭
  React.useEffect(() => {
    if (!treeContextMenu?.visible) return;

    const handlePointerDown = (e) => {
      if (Date.now() - menuOpenedAtRef.current < 150) return;
      if (treeContextMenuRef.current && !treeContextMenuRef.current.contains(e.target)) {
        setTreeContextMenu(null);
      }
    };

    const handleKeyDown = (e) => {
      if (e.key === "Escape") setTreeContextMenu(null);
    };

    const handleScroll = () => {
      setTreeContextMenu(null);
    };

    window.addEventListener("pointerdown", handlePointerDown, true);
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("scroll", handleScroll, true);
    return () => {
      window.removeEventListener("pointerdown", handlePointerDown, true);
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, [treeContextMenu?.visible]);

  React.useEffect(() => {
    if (!treeToast) return;
    const timer = setTimeout(() => setTreeToast(null), 2500);
    return () => clearTimeout(timer);
  }, [treeToast]);

  const loadTree = React.useCallback(async (keepSelected = true) => {
    setLoading(true);
    setError("");
    try {
      const res = await treeAPI.get();
      if (!res?.success) throw new Error(res?.error || "读取 Tree 失败");
      if (res.rootPath) setTreeRootPath(res.rootPath);
      const nextTree = res.tree || [];
      setTree(nextTree);
      if (!keepSelected || !selectedPath) {
        const nextPath = firstMarkdownPath(nextTree);
        if (nextPath) setSelectedPath(nextPath);
      }
    } catch (err) {
      setError(err.message || "读取 Tree 失败");
    } finally {
      setLoading(false);
    }
  }, [selectedPath]);

  const handleItemContextMenu = (e, node) => {
    e.preventDefault();
    e.stopPropagation();
    menuOpenedAtRef.current = Date.now();
    const menuWidth = 176;
    const menuHeight = node.type === "folder" ? 220 : 140;
    const x = Math.max(10, Math.min(e.clientX, window.innerWidth - menuWidth - 10));
    const y = Math.max(10, Math.min(e.clientY, window.innerHeight - menuHeight - 10));
    const parentPath = node.type === "folder"
      ? node.path
      : (node.path.includes("/") ? node.path.substring(0, node.path.lastIndexOf("/")) : "");
    setTreeContextMenu({
      visible: true,
      x,
      y,
      target: {
        type: "item",
        node,
        parentPath,
      },
    });
  };

  const handleBlankContextMenu = (e) => {
    e.preventDefault();
    e.stopPropagation();
    menuOpenedAtRef.current = Date.now();
    const menuWidth = 176;
    const menuHeight = 150;
    const x = Math.max(10, Math.min(e.clientX, window.innerWidth - menuWidth - 10));
    const y = Math.max(10, Math.min(e.clientY, window.innerHeight - menuHeight - 10));
    setTreeContextMenu({
      visible: true,
      x,
      y,
      target: {
        type: "blank",
        parentPath: "",
      },
    });
  };

  const handleCopyPath = (node) => {
    setTreeContextMenu(null);
    const fullPath = treeRootPath ? `${treeRootPath}/${node.path}` : node.path;
    navigator.clipboard.writeText(fullPath);
    setTreeToast({ message: "已复制完整路径", type: "info" });
  };

  const openCreateDialog = (type, parentDir) => {
    setTreeContextMenu(null);
    setFsCreateDialog({
      open: true,
      type,
      parentDir: parentDir || "",
      name: "",
      error: "",
      submitting: false,
    });
  };

  const handleCreateSubmit = async (e) => {
    e?.preventDefault();
    const rawName = fsCreateDialog.name.trim();
    if (!rawName) {
      setFsCreateDialog((prev) => ({ ...prev, error: "名称不能为空" }));
      return;
    }
    if (rawName.includes("/") || rawName.includes("\\")) {
      setFsCreateDialog((prev) => ({ ...prev, error: "名称不能包含路径分隔符" }));
      return;
    }
    const finalName = fsCreateDialog.type === "file" && !rawName.includes(".") ? `${rawName}.md` : rawName;
    const targetPath = fsCreateDialog.parentDir ? `${fsCreateDialog.parentDir}/${finalName}` : finalName;

    setFsCreateDialog((prev) => ({ ...prev, submitting: true, error: "" }));
    try {
      let data;
      if (fsCreateDialog.type === "file") {
        const title = finalName.replace(/\.md$/i, "");
        data = await treeAPI.saveFile(targetPath, `# ${title}\n\n`);
      } else {
        data = await treeAPI.createDir(targetPath);
      }
      if (!data?.success) {
        setFsCreateDialog((prev) => ({ ...prev, submitting: false, error: data?.error || "创建失败" }));
        return;
      }

      setFsCreateDialog((prev) => ({ ...prev, open: false, submitting: false }));
      setTreeToast({ message: `已创建${fsCreateDialog.type === "file" ? "文件" : "文件夹"}“${finalName}”`, type: "success" });

      // 展开父目录
      if (fsCreateDialog.parentDir) {
        setExpandedPaths((prev) => new Set([...prev, fsCreateDialog.parentDir]));
      }

      // 优先同步返回的树并重新加载以保序
      if (Array.isArray(data.tree)) {
        setTree(data.tree);
      } else {
        await loadTree(true);
      }

      // 如果创建的是文件，自动选中并进入编辑模式
      if (fsCreateDialog.type === "file" && finalName.endsWith(".md")) {
        setSelectedPath(data.file?.path || targetPath);
        setMode("edit");
      }
    } catch (err) {
      setFsCreateDialog((prev) => ({ ...prev, submitting: false, error: err.message || "请求失败" }));
    }
  };

  const openRenameDialog = (node) => {
    setTreeContextMenu(null);
    setFsRenameDialog({
      open: true,
      targetNode: node,
      newName: node.name,
      error: "",
      submitting: false,
    });
  };

  const handleRenameSubmit = async (e) => {
    e?.preventDefault();
    const newName = fsRenameDialog.newName.trim();
    if (!newName) {
      setFsRenameDialog((prev) => ({ ...prev, error: "新名称不能为空" }));
      return;
    }
    if (newName === fsRenameDialog.targetNode?.name) {
      setFsRenameDialog((prev) => ({ ...prev, open: false }));
      return;
    }
    if (newName.includes("/") || newName.includes("\\")) {
      setFsRenameDialog((prev) => ({ ...prev, error: "新名称不能包含路径分隔符" }));
      return;
    }

    setFsRenameDialog((prev) => ({ ...prev, submitting: true, error: "" }));
    try {
      const data = await treeAPI.renamePath(fsRenameDialog.targetNode.path, newName);
      if (!data?.success) {
        setFsRenameDialog((prev) => ({ ...prev, submitting: false, error: data?.error || "重命名失败" }));
        return;
      }

      const oldPath = fsRenameDialog.targetNode.path;
      const parentDir = oldPath.includes("/") ? oldPath.substring(0, oldPath.lastIndexOf("/")) : "";
      const newPath = data.newPath || (parentDir ? `${parentDir}/${newName}` : newName);
      const displayName = newPath.split("/").pop() || newName;

      setFsRenameDialog((prev) => ({ ...prev, open: false, submitting: false }));
      setTreeToast({ message: `已重命名为“${displayName}”`, type: "success" });

      if (selectedPath === oldPath) {
        setSelectedPath(newPath);
      } else if (selectedPath && selectedPath.startsWith(`${oldPath}/`)) {
        setSelectedPath(selectedPath.replace(`${oldPath}/`, `${newPath}/`));
      }

      if (Array.isArray(data.tree)) {
        setTree(data.tree);
      } else {
        await loadTree(true);
      }
    } catch (err) {
      setFsRenameDialog((prev) => ({ ...prev, submitting: false, error: err.message || "请求失败" }));
    }
  };

  const openDeleteDialog = (node) => {
    setTreeContextMenu(null);
    setFsDeleteDialog({
      open: true,
      targetNode: node,
      submitting: false,
    });
  };

  const handleDeleteSubmit = async () => {
    const targetNode = fsDeleteDialog.targetNode;
    if (!targetNode) return;
    setFsDeleteDialog((prev) => ({ ...prev, submitting: true }));
    try {
      const data = await treeAPI.deletePath(targetNode.path);
      if (!data?.success) {
        setFsDeleteDialog((prev) => ({ ...prev, submitting: false }));
        setTreeToast({ message: data?.error || "删除失败", type: "error" });
        return;
      }

      setFsDeleteDialog({ open: false, targetNode: null, submitting: false });
      setTreeToast({ message: `已删除“${targetNode.name}”`, type: "success" });

      if (selectedPath === targetNode.path || (selectedPath && selectedPath.startsWith(`${targetNode.path}/`))) {
        setSelectedPath("");
        setFile(null);
        setDraft("");
      }

      if (Array.isArray(data.tree)) {
        setTree(data.tree);
      } else {
        await loadTree(false);
      }
    } catch (err) {
      setFsDeleteDialog((prev) => ({ ...prev, submitting: false }));
      setTreeToast({ message: err.message || "网络请求失败", type: "error" });
    }
  };

  React.useEffect(() => {
    loadTree();
    // 初次加载只需要执行一次；后续刷新由按钮触发。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  React.useEffect(() => {
    if (!selectedPath) return;
    let cancelled = false;
    setFileLoading(true);
    setError("");
    treeAPI
      .getFile(selectedPath)
      .then((res) => {
        if (cancelled) return;
        if (!res?.success) throw new Error(res?.error || "读取文件失败");
        setFile(res.file);
        setDraft(splitFrontmatter(res.file?.content || "").body);
        // 记一笔用户阅读，供"使用台账"区分热门页与从没人看的页
        treeAPI.trackRead(selectedPath).catch(() => {});
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || "读取文件失败");
      })
      .finally(() => {
        if (!cancelled) setFileLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPath]);

  const saveFile = async () => {
    if (!selectedPath || !dirty) return;
    setSaving(true);
    setError("");
    try {
      const contentToSave = originalFrontmatter ? `${originalFrontmatter}${draft}` : draft;
      const res = await treeAPI.saveFile(selectedPath, contentToSave);
      if (!res?.success) throw new Error(res?.error || "保存失败");
      setFile(res.file);
      setDraft(splitFrontmatter(res.file?.content || "").body);
      setTree(res.tree || tree);
      setMode("preview");
    } catch (err) {
      setError(err.message || "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const runTreeLint = async () => {
    setLintOpen(true);
    setLintLoading(true);
    setLintError("");
    try {
      const res = await treeAPI.lint();
      if (!res?.success) throw new Error(res?.error || "Tree 自检失败");
      setLintReport(res.report);
    } catch (err) {
      setLintError(err.message || "Tree 自检失败");
    } finally {
      setLintLoading(false);
    }
  };

  const runUsageSummary = async () => {
    setUsageOpen(true);
    setUsageLoading(true);
    setUsageError("");
    try {
      const res = await treeAPI.getUsageSummary();
      if (!res?.success) throw new Error(res?.error || "读取使用台账失败");
      setUsageReport(res.report);
    } catch (err) {
      setUsageError(err.message || "读取使用台账失败");
    } finally {
      setUsageLoading(false);
    }
  };

  const clearPageReview = async (path) => {
    setClearingReviewPath(path);
    try {
      const res = await treeAPI.clearReview(path);
      if (!res?.success) throw new Error(res?.error || "放行失败");
      await runUsageSummary();
    } catch (err) {
      setUsageError(err.message || "放行失败");
    } finally {
      setClearingReviewPath("");
    }
  };

  const [autoDistillOpen, setAutoDistillOpen] = React.useState(false);
  const [autoDistillConfig, setAutoDistillConfig] = React.useState({
    enabled: true,
    mode: "daily_schedule",
    daily_hour: 3,
    daily_minute: 0,
  });
  const [autoDistillHistory, setAutoDistillHistory] = React.useState([]);
  const [autoDistillLoading, setAutoDistillLoading] = React.useState(false);
  const [rollbackLoadingId, setRollbackLoadingId] = React.useState(null);
  const [autoDistillMsg, setAutoDistillMsg] = React.useState("");

  const [gitSyncConfig, setGitSyncConfig] = React.useState(null);
  const [gitSyncLoading, setGitSyncLoading] = React.useState(false);
  const [gitSyncTesting, setGitSyncTesting] = React.useState(false);

  const loadGitSyncConfig = async () => {
    try {
      const res = await treeAPI.getGitSyncConfig();
      if (res?.success && res.config) {
        setGitSyncConfig(res.config);
        return res.config;
      }
    } catch (err) {
      console.error("加载 Git 同步配置失败:", err);
    }
    return null;
  };

  const handleUpdateGitSyncConfig = async (payload) => {
    try {
      const res = await treeAPI.updateGitSyncConfig(payload);
      if (res?.success && res.config) {
        setGitSyncConfig(res.config);
      }
      return res;
    } catch (err) {
      console.error("更新 Git 同步配置异常:", err);
      throw err;
    }
  };

  const handleTestGitSync = async () => {
    setGitSyncTesting(true);
    try {
      const res = await treeAPI.testGitSync();
      await loadGitSyncConfig();
      return res;
    } finally {
      setGitSyncTesting(false);
    }
  };

  const handleTriggerGitSync = async () => {
    setGitSyncLoading(true);
    try {
      const res = await treeAPI.triggerGitSync();
      await loadGitSyncConfig();
      return res;
    } finally {
      setGitSyncLoading(false);
    }
  };

  const [autoDistillInitialTab, setAutoDistillInitialTab] = React.useState("distill");
  const [autoDistillRunningNow, setAutoDistillRunningNow] = React.useState(false);

  const openAutoDistillModal = async (defaultTab = "distill") => {
    setAutoDistillInitialTab(defaultTab);
    setAutoDistillOpen(true);
    setAutoDistillLoading(true);
    setAutoDistillMsg("");
    try {
      const [statusRes, histRes] = await Promise.all([
        treeAPI.getAutoDistillStatus(""),
        treeAPI.listAutoDistillHistory(20),
        loadGitSyncConfig(),
      ]);
      if (statusRes?.success && statusRes.status) {
        setAutoDistillConfig(statusRes.status);
      } else {
        const cfgRes = await treeAPI.getAutoDistillConfig();
        if (cfgRes?.success) setAutoDistillConfig(cfgRes.config);
      }
      if (histRes?.success) setAutoDistillHistory(histRes.history || []);
    } catch (err) {
      setAutoDistillMsg(err.message || "加载自动蒸馏数据失败");
    } finally {
      setAutoDistillLoading(false);
    }
  };

  const updateAutoDistillSetting = async (patch) => {
    const prevConfig = autoDistillConfig;
    const next = { ...autoDistillConfig, ...patch };
    setAutoDistillConfig(next);
    try {
      const res = await treeAPI.updateAutoDistillConfig(patch);
      if (!res?.success) {
        setAutoDistillConfig(prevConfig);
        setAutoDistillMsg("❌ " + (res?.error || "保存设置失败"));
        return;
      }
      if (res.config) {
        setAutoDistillConfig((prev) => ({ ...prev, ...res.config }));
      }
    } catch (err) {
      setAutoDistillConfig(prevConfig);
      setAutoDistillMsg("❌ " + (err.message || "保存设置失败"));
    }
  };

  const handleTriggerTidyNow = async () => {
    if (autoDistillRunningNow || autoDistillConfig?.is_distilling) return;
    setAutoDistillRunningNow(true);
    setAutoDistillMsg("");
    try {
      const res = await treeAPI.triggerAutoDistill("");
      if (!res?.success) throw new Error(res?.error || "整理执行失败");
      const status = res.result?.status;
      const summary = res.result?.summary || "已完成本次 Tree 增量整理";
      if (status === "failed" || status === "timed_out") {
        setAutoDistillMsg("❌ " + summary);
      } else if (status === "skipped") {
        setAutoDistillMsg("ℹ️ " + summary);
      } else {
        setAutoDistillMsg("✅ " + summary);
      }
      const [statusRes, histRes] = await Promise.all([
        treeAPI.getAutoDistillStatus(""),
        treeAPI.listAutoDistillHistory(20),
      ]);
      if (statusRes?.success && statusRes.status) setAutoDistillConfig(statusRes.status);
      if (histRes?.success) setAutoDistillHistory(histRes.history || []);
      loadTree();
    } catch (err) {
      setAutoDistillMsg("❌ " + (err.message || "整理执行失败"));
    } finally {
      setAutoDistillRunningNow(false);
    }
  };

  const handleRollbackRun = async (runId) => {
    if (!runId || rollbackLoadingId) return;
    if (!window.confirm("确定要回滚本次提炼并恢复当时的文件内容吗？")) return;
    setRollbackLoadingId(runId);
    try {
      const res = await treeAPI.rollbackDistillRun(runId);
      if (!res?.success) throw new Error(res?.error || "回滚失败");
      if (res.tree) setTree(res.tree);
      setAutoDistillHistory((prev) =>
        prev.map((h) => (h.run_id === runId ? { ...h, rolled_back: true } : h))
      );
      setAutoDistillMsg("✅ 已成功回滚并恢复对应文件版本");
      loadTree();
    } catch (err) {
      setAutoDistillMsg("❌ " + (err.message || "回滚失败"));
    } finally {
      setRollbackLoadingId(null);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-background text-foreground">
      <MobilePageHeader
        title="Tree"
        subtitle="本地 Markdown 上下文"
        onBack={() => navigate("/mine")}
        className="h-14 shrink-0 border-border/40 bg-background/95"
        right={
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => openAutoDistillModal("distill")}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground md:hidden"
              title="每日自动蒸馏"
            >
              <Bot className="h-4 w-4 text-primary" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => openAutoDistillModal("git")}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground md:hidden"
              title="GitHub 云端同步"
            >
              <GitBranch className="h-4 w-4 text-primary" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={runUsageSummary}
              disabled={usageLoading}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground md:hidden"
              title="使用台账"
            >
              {usageLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Activity className="h-4 w-4" />}
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={runTreeLint}
              disabled={lintLoading}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground md:hidden"
              title="Tree 自检"
            >
              {lintLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ScanSearch className="h-4 w-4" />}
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={loadTree}
              disabled={loading}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground"
              title="刷新 Tree"
            >
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCcw className="h-4 w-4" />}
            </Button>
          </div>
        }
      />

      <main className="mx-auto grid min-h-0 w-full max-w-[1680px] flex-1 grid-rows-[auto_minmax(0,1fr)] gap-4 p-3 lg:grid-cols-[320px_minmax(0,1fr)] lg:grid-rows-1 lg:p-5">
        <section className="glass shadow-soft flex min-h-0 flex-col overflow-hidden rounded-xl border border-border/50">
          <div className="flex h-11 shrink-0 items-center justify-between border-b border-border/40 px-3">
            <div className="flex min-w-0 items-center gap-2">
              <div className="flex h-6 w-6 items-center justify-center rounded-md bg-primary/10 text-primary">
                <GitBranch className="h-3.5 w-3.5" />
              </div>
              <h2 className="truncate text-sm font-semibold">我的树</h2>
              <span className="rounded-full bg-muted/70 px-1.5 py-0.5 text-[10px] tabular-nums text-muted-foreground">
                {countMdFiles(tree)}
              </span>
            </div>
            <div className="flex items-center gap-0.5">
              <button
                type="button"
                onClick={() => {
                  const all = new Set();
                  collectFolderPaths(tree, all);
                  setExpandedPaths(all);
                }}
                disabled={!tree.length}
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground disabled:opacity-40"
                title="全部展开"
              >
                <ChevronsDownUp className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setExpandedPaths(new Set())}
                disabled={!tree.length}
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground disabled:opacity-40"
                title="全部折叠"
              >
                <ChevronsUpDown className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={loadTree}
                disabled={loading}
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground disabled:opacity-40"
                title="刷新"
              >
                {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCcw className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>
          <div className="border-b border-border/30 px-3 py-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="搜索节点..."
                className="h-8 w-full rounded-lg border border-border/40 bg-muted/30 pl-8 pr-3 text-xs text-foreground outline-none transition-colors placeholder:text-muted-foreground/60 focus:border-primary/50 focus:bg-muted/50"
              />
            </div>
          </div>
          <div
            className="min-h-0 flex-1 overflow-y-auto p-2 chat-message-scrollbar flex flex-col"
            onContextMenu={(e) => handleBlankContextMenu(e)}
            onPointerDown={(e) => {
              if (e.ctrlKey && e.button === 0) {
                e.preventDefault();
                e.stopPropagation();
                handleBlankContextMenu(e);
              }
            }}
          >
            {loading ? (
              <div className="flex h-32 items-center justify-center text-muted-foreground">
                <Loader2 className="h-5 w-5 animate-spin" />
              </div>
            ) : filteredTree.length ? (
              <div className="flex-1 flex flex-col min-h-full">
                <div className="flex-shrink-0">
                  {filteredTree.map((node) => (
                    <TreeNode
                      key={node.path}
                      node={node}
                      depth={0}
                      selectedPath={selectedPath}
                      onSelect={setSelectedPath}
                      expandedPaths={expandedPaths}
                      onToggleExpanded={setExpandedPaths}
                      isSearchActive={isSearchActive}
                      onContextMenu={handleItemContextMenu}
                    />
                  ))}
                </div>
                {/* 树下方撑满剩余空间的空白点击区域 */}
                <div
                  className="flex-1 min-h-[160px] w-full cursor-default"
                  onContextMenu={(e) => handleBlankContextMenu(e)}
                  onPointerDown={(e) => {
                    if (e.ctrlKey && e.button === 0) {
                      e.preventDefault();
                      e.stopPropagation();
                      handleBlankContextMenu(e);
                    }
                  }}
                />
              </div>
            ) : (
              <div
                className="flex-1 flex items-center justify-center px-3 py-8 text-center text-sm text-muted-foreground cursor-default"
                onContextMenu={(e) => handleBlankContextMenu(e)}
                onPointerDown={(e) => {
                  if (e.ctrlKey && e.button === 0) {
                    e.preventDefault();
                    e.stopPropagation();
                    handleBlankContextMenu(e);
                  }
                }}
              >
                {searchQuery.trim() ? "没有匹配的节点" : "Tree 暂无文件（右键空白处可新建）"}
              </div>
            )}
          </div>
        </section>

        <section className="glass shadow-soft flex min-h-0 flex-col overflow-hidden rounded-xl border border-border/50">
          <div className="flex min-h-12 shrink-0 items-center justify-between gap-3 border-b border-border/40 px-3 md:px-4">
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                <FileText className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <h2 className="truncate text-sm font-semibold">
                  {fileNameLabel(selectedPath) || "选择文件"}
                </h2>
                <p className="truncate text-[11px] text-muted-foreground">{selectedPath || "—"}</p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Tabs value={mode} onValueChange={setMode} className="hidden sm:block">
                <TabsList className="h-8">
                  <TabsTrigger value="edit" className="gap-1.5 text-xs">
                    <PenLine className="h-3.5 w-3.5" />
                    编辑
                  </TabsTrigger>
                  <TabsTrigger value="preview" className="gap-1.5 text-xs">
                    <Eye className="h-3.5 w-3.5" />
                    预览
                  </TabsTrigger>
                </TabsList>
              </Tabs>
              <div className="flex rounded-lg border border-border/50 bg-muted/70 p-0.5 sm:hidden">
                <button
                  type="button"
                  onClick={() => setMode("edit")}
                  className={cn(
                    "inline-flex h-7 items-center gap-1 rounded-md px-2.5 text-xs font-medium transition-colors",
                    mode === "edit" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <PenLine className="h-3.5 w-3.5" />
                  编辑
                </button>
                <button
                  type="button"
                  onClick={() => setMode("preview")}
                  className={cn(
                    "inline-flex h-7 items-center gap-1 rounded-md px-2.5 text-xs font-medium transition-colors",
                    mode === "preview" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <Eye className="h-3.5 w-3.5" />
                  预览
                </button>
              </div>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => openAutoDistillModal("distill")}
                className="hidden h-8 rounded-lg px-2.5 md:inline-flex gap-1.5"
                title="每日自动蒸馏设置与历史回滚"
              >
                <Bot className="h-3.5 w-3.5 text-primary" />
                自动蒸馏
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => openAutoDistillModal("git")}
                className="hidden h-8 rounded-lg px-2.5 md:inline-flex gap-1.5"
                title="配置 GitHub 远程仓库与云端同步"
              >
                <GitBranch className="h-3.5 w-3.5 text-primary" />
                云端同步
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={runUsageSummary}
                disabled={usageLoading}
                className="hidden h-8 rounded-lg px-2.5 md:inline-flex"
                title="查看哪些页面真在被使用"
              >
                {usageLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Activity className="h-3.5 w-3.5" />}
                台账
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={runTreeLint}
                disabled={lintLoading}
                className="hidden h-8 rounded-lg px-2.5 md:inline-flex"
              >
                {lintLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ScanSearch className="h-3.5 w-3.5" />}
                自检
              </Button>
              <Button
                size="sm"
                onClick={saveFile}
                disabled={!dirty || saving || fileLoading}
                className="h-8 rounded-lg px-3"
              >
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                保存
              </Button>
            </div>
          </div>

          {error ? (
            <div className="m-3 flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
              <AlertCircle className="h-4 w-4" />
              <span className="min-w-0 flex-1">{error}</span>
            </div>
          ) : null}

          <div className="min-h-0 flex-1 overflow-hidden bg-muted/20">
            {fileLoading ? (
              <div className="flex h-full min-h-[260px] items-center justify-center text-muted-foreground">
                <Loader2 className="h-5 w-5 animate-spin" />
              </div>
            ) : mode === "preview" ? (
              <div
                className="h-full overflow-y-auto px-5 py-6 md:px-9"
                onDoubleClick={() => setMode("edit")}
                title="双击进入编辑"
              >
                {draft ? (
                  <MarkdownView
                    content={draft}
                    className="prose-sm max-w-none text-foreground/90 leading-relaxed"
                    onLinkClick={(e, href) => {
                      if (href && (href.startsWith("/chatroom") || href.startsWith("/"))) {
                        e.preventDefault();
                        navigate(href);
                      }
                    }}
                  />
                ) : (
                  <div className="flex h-64 flex-col items-center justify-center gap-3 text-muted-foreground">
                    <p className="text-sm">该文档暂无内容</p>
                    <Button variant="outline" size="sm" onClick={() => setMode("edit")}>
                      <PenLine className="mr-1.5 h-3.5 w-3.5" />
                      开始编写
                    </Button>
                  </div>
                )}
              </div>
            ) : (
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                spellCheck={false}
                className="h-full min-h-[360px] w-full resize-none border-0 bg-transparent px-5 py-5 font-mono text-[13px] leading-6 text-foreground outline-none placeholder:text-muted-foreground/60 md:px-7"
                placeholder="# 新节点"
              />
            )}
          </div>
        </section>
      </main>

      <LintDialog
        open={lintOpen}
        onOpenChange={setLintOpen}
        report={lintReport}
        loading={lintLoading}
        error={lintError}
        onRun={runTreeLint}
        onSelectPath={(path) => {
          setSelectedPath(path);
          setLintOpen(false);
        }}
      />
      <UsageDialog
        open={usageOpen}
        onOpenChange={setUsageOpen}
        report={usageReport}
        loading={usageLoading}
        error={usageError}
        onRun={runUsageSummary}
        clearingPath={clearingReviewPath}
        onClearReview={clearPageReview}
        onSelectPath={(path) => {
          setSelectedPath(path);
          setUsageOpen(false);
        }}
      />
      <AutoDistillDialog
        open={autoDistillOpen}
        onOpenChange={setAutoDistillOpen}
        initialTab={autoDistillInitialTab}
        config={autoDistillConfig}
        onUpdateConfig={updateAutoDistillSetting}
        history={autoDistillHistory}
        loading={autoDistillLoading}
        runningNow={autoDistillRunningNow}
        onTriggerNow={handleTriggerTidyNow}
        rollbackLoadingId={rollbackLoadingId}
        onRollback={handleRollbackRun}
        message={autoDistillMsg}
        onSelectPath={(path) => {
          setSelectedPath(path);
          setAutoDistillOpen(false);
        }}
        gitSyncConfig={gitSyncConfig}
        onUpdateGitSyncConfig={handleUpdateGitSyncConfig}
        onTestGitSync={handleTestGitSync}
        onTriggerGitSync={handleTriggerGitSync}
        gitSyncLoading={gitSyncLoading}
        gitSyncTesting={gitSyncTesting}
      />

      {/* 知识树右键上下文菜单 */}
      {treeContextMenu?.visible && typeof document !== "undefined" && createPortal(
        <div
          ref={treeContextMenuRef}
          data-tree-context-menu
          style={{
            top: `${treeContextMenu.y}px`,
            left: `${treeContextMenu.x}px`,
          }}
          className="fixed z-[10000] w-44 rounded-lg border border-border/80 bg-background/95 p-1 shadow-2xl backdrop-blur-md select-none text-xs text-foreground animate-in fade-in zoom-in-95 duration-75 pointer-events-auto"
          onClick={(e) => e.stopPropagation()}
          onContextMenu={(e) => {
            e.preventDefault();
            e.stopPropagation();
          }}
        >
          {treeContextMenu.target.type === "item" ? (
            <>
              <button
                type="button"
                onClick={() => handleCopyPath(treeContextMenu.target.node)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <Copy className="h-3.5 w-3.5 text-muted-foreground" />
                <span>复制路径</span>
              </button>
              <button
                type="button"
                onClick={() => openRenameDialog(treeContextMenu.target.node)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <Edit3 className="h-3.5 w-3.5 text-muted-foreground" />
                <span>重命名</span>
              </button>
              {treeContextMenu.target.node?.type === "folder" && (
                <>
                  <div className="my-1 border-t border-border/50" />
                  <button
                    type="button"
                    onClick={() => openCreateDialog("file", treeContextMenu.target.node.path)}
                    className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
                  >
                    <FilePlus className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>在此新建文件</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openCreateDialog("dir", treeContextMenu.target.node.path)}
                    className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
                  >
                    <FolderPlus className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>在此新建文件夹</span>
                  </button>
                </>
              )}
              <div className="my-1 border-t border-border/50" />
              <button
                type="button"
                onClick={() => openDeleteDialog(treeContextMenu.target.node)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-red-500 hover:bg-red-500/10 transition-colors text-left font-medium"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>删除</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => openCreateDialog("file", "")}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <FilePlus className="h-3.5 w-3.5 text-muted-foreground" />
                <span>新建文件</span>
              </button>
              <button
                type="button"
                onClick={() => openCreateDialog("dir", "")}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <FolderPlus className="h-3.5 w-3.5 text-muted-foreground" />
                <span>新建文件夹</span>
              </button>
              <div className="my-1 border-t border-border/50" />
              <button
                type="button"
                onClick={() => {
                  setTreeContextMenu(null);
                  loadTree();
                }}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <RefreshCw className="h-3.5 w-3.5 text-muted-foreground" />
                <span>刷新树</span>
              </button>
            </>
          )}
        </div>,
        document.body
      )}

      {/* 轻量 Toast 提示 */}
      {treeToast && typeof document !== "undefined" && createPortal(
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[10001] flex items-center gap-2 rounded-lg border border-border/80 bg-background/95 px-3.5 py-2 text-xs font-medium shadow-xl backdrop-blur-md select-none animate-in fade-in slide-in-from-bottom-2 duration-150">
          <span className={treeToast.type === "error" ? "text-red-500" : treeToast.type === "success" ? "text-emerald-500" : "text-primary"}>
            ●
          </span>
          <span className="text-foreground">{treeToast.message}</span>
        </div>,
        document.body
      )}

      {/* 新建文件 / 文件夹 对话框 */}
      <Dialog
        open={fsCreateDialog.open}
        onOpenChange={(open) => !fsCreateDialog.submitting && setFsCreateDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>新建{fsCreateDialog.type === "file" ? "文件" : "文件夹"}</DialogTitle>
            <DialogDescription>
              {fsCreateDialog.parentDir ? `在目录 “${fsCreateDialog.parentDir}” 下新建` : "在根目录下新建"}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateSubmit} className="space-y-4 pt-2">
            <div>
              <input
                type="text"
                autoFocus
                placeholder={fsCreateDialog.type === "file" ? "输入文件名（例如 note.md）" : "输入文件夹名"}
                value={fsCreateDialog.name}
                onChange={(e) => setFsCreateDialog((prev) => ({ ...prev, name: e.target.value, error: "" }))}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
              {fsCreateDialog.error && (
                <p className="mt-1.5 text-xs text-red-500">{fsCreateDialog.error}</p>
              )}
            </div>
            <DialogFooter className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setFsCreateDialog((prev) => ({ ...prev, open: false }))}
                disabled={fsCreateDialog.submitting}
              >
                取消
              </Button>
              <Button type="submit" size="sm" disabled={fsCreateDialog.submitting}>
                {fsCreateDialog.submitting ? (
                  <>
                    <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                    创建中...
                  </>
                ) : (
                  "确定"
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 重命名 对话框 */}
      <Dialog
        open={fsRenameDialog.open}
        onOpenChange={(open) => !fsRenameDialog.submitting && setFsRenameDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>重命名</DialogTitle>
            <DialogDescription>
              为 “{fsRenameDialog.targetNode?.name}” 输入新的名称
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleRenameSubmit} className="space-y-4 pt-2">
            <div>
              <input
                type="text"
                autoFocus
                value={fsRenameDialog.newName}
                onChange={(e) => setFsRenameDialog((prev) => ({ ...prev, newName: e.target.value, error: "" }))}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
              {fsRenameDialog.error && (
                <p className="mt-1.5 text-xs text-red-500">{fsRenameDialog.error}</p>
              )}
            </div>
            <DialogFooter className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setFsRenameDialog((prev) => ({ ...prev, open: false }))}
                disabled={fsRenameDialog.submitting}
              >
                取消
              </Button>
              <Button type="submit" size="sm" disabled={fsRenameDialog.submitting}>
                {fsRenameDialog.submitting ? (
                  <>
                    <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                    保存中...
                  </>
                ) : (
                  "确定"
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 删除确认 对话框 */}
      <Dialog
        open={fsDeleteDialog.open}
        onOpenChange={(open) => !fsDeleteDialog.submitting && setFsDeleteDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-red-600">
              <AlertTriangle className="h-5 w-5" />
              确认删除
            </DialogTitle>
            <DialogDescription>
              确定要删除{fsDeleteDialog.targetNode?.type === "folder" ? "文件夹" : "文件"}
              <span className="font-semibold text-foreground mx-1">
                “{fsDeleteDialog.targetNode?.name}”
              </span>
              吗？此操作不可恢复。
              {fsDeleteDialog.targetNode?.type === "folder" && (
                <span className="block mt-1 text-red-500 text-xs">
                  注意：该文件夹下的所有子文件与目录将被一并清空。
                </span>
              )}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setFsDeleteDialog((prev) => ({ ...prev, open: false }))}
              disabled={fsDeleteDialog.submitting}
            >
              取消
            </Button>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              onClick={handleDeleteSubmit}
              disabled={fsDeleteDialog.submitting}
            >
              {fsDeleteDialog.submitting ? (
                <>
                  <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  删除中...
                </>
              ) : (
                "确认删除"
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function TreeNode({ node, depth, selectedPath, onSelect, expandedPaths, onToggleExpanded, isSearchActive, onContextMenu }) {
  const isFolder = node.type === "folder";
  const selected = node.path === selectedPath;
  const controlledOpen = isSearchActive || expandedPaths.has(node.path);
  const open = isFolder && controlledOpen;
  const isEvidence = node.path.startsWith("05-来源与证据");
  const Icon = isFolder ? (open ? FolderOpen : Folder) : FileText;

  const toggle = () => {
    if (!isFolder) return;
    onToggleExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(node.path)) next.delete(node.path);
      else next.add(node.path);
      return next;
    });
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={(e) => {
          if (e.ctrlKey || e.button !== 0) return;
          if (isFolder) toggle();
          else onSelect(node.path);
        }}
        onContextMenu={(e) => onContextMenu?.(e, node)}
        onPointerDown={(e) => {
          if (e.ctrlKey && e.button === 0) {
            e.preventDefault();
            e.stopPropagation();
            onContextMenu?.(e, node);
          }
        }}
        className={cn(
          "group relative flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-sm transition-colors",
          selected
            ? "bg-primary/15 text-primary-foreground"
            : "text-foreground/80 hover:bg-muted/60"
        )}
        style={{ paddingLeft: `${8 + depth * 16}px` }}
      >
        {selected && (
          <span className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-primary" />
        )}
        {isFolder ? (
          <ChevronRight
            onClick={(event) => {
              event.stopPropagation();
              toggle();
            }}
            className={cn(
              "h-3.5 w-3.5 shrink-0 cursor-pointer text-muted-foreground transition-transform duration-200 hover:text-foreground",
              open && "rotate-90"
            )}
          />
        ) : (
          <span className="w-3.5 shrink-0" />
        )}
        <Icon className={cn("h-4 w-4 shrink-0", isFolder ? (isEvidence ? "text-muted-foreground/60" : "text-primary") : "text-muted-foreground")} />
        <span className={cn("min-w-0 flex-1 truncate", selected && "font-medium", isEvidence && !selected && "text-muted-foreground/75")}>
          {fileNameLabel(node.name)}
        </span>
        {node.path === "05-来源与证据" && (
          <span className="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-muted/80 text-muted-foreground/70 font-normal">
            事实依据
          </span>
        )}
      </button>
      {isFolder && open ? (
        <div className="relative ml-[19px] border-l border-border/20">
          {(node.children || []).map((child) => (
            <TreeNode
              key={child.path}
              node={child}
              depth={depth + 1}
              selectedPath={selectedPath}
              onSelect={onSelect}
              expandedPaths={expandedPaths}
              onToggleExpanded={onToggleExpanded}
              isSearchActive={isSearchActive}
              onContextMenu={onContextMenu}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

const LINT_SEVERITY_LABELS = {
  error: "错误",
  warning: "警告",
  info: "提示",
};

const LINT_RULE_LABELS = {
  broken_source_page: "来源断链",
  missing_evidence: "缺少证据",
  orphan_page: "孤立页面",
  placeholder_page: "占位页面",
  stale_open_question: "过期待确认",
  possible_contradiction: "疑似冲突",
  duplicate_project: "重复项目",
  loose_page: "未归类页面",
  duplicate_topic_folder: "重复主题文件夹",
  needs_review: "待复审",
};

function LintDialog({ open, onOpenChange, report, loading, error, onRun, onSelectPath }) {
  const groupedIssues = React.useMemo(() => {
    const groups = { error: [], warning: [], info: [] };
    for (const issue of report?.issues || []) {
      const severity = groups[issue.severity] ? issue.severity : "info";
      groups[severity].push(issue);
    }
    return groups;
  }, [report]);
  const summary = report?.summary || {};
  const severityCounts = summary.by_severity || {};

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl gap-0 overflow-hidden border-border/60 bg-background p-0">
        <DialogHeader className="border-b border-border/45 px-5 py-4 pr-12">
          <DialogTitle className="flex items-center gap-2 text-base">
            <ScanSearch className="h-4 w-4 text-primary" />
            Tree 自检
          </DialogTitle>
          <DialogDescription>
            检查本地 Wiki 的来源、证据、重复分支和疑似冲突。
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[62vh] overflow-y-auto px-5 py-4">
          {loading ? (
            <div className="flex h-48 items-center justify-center text-muted-foreground">
              <Loader2 className="h-5 w-5 animate-spin" />
            </div>
          ) : error ? (
            <div className="rounded-md border border-destructive/35 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {error}
            </div>
          ) : report ? (
            <div className="space-y-4">
              <div className="grid gap-2 sm:grid-cols-4">
                <LintMetric label="问题" value={summary.issue_count || 0} />
                <LintMetric label="错误" value={severityCounts.error || 0} tone="error" />
                <LintMetric label="警告" value={severityCounts.warning || 0} tone="warning" />
                <LintMetric label="页面" value={summary.page_count || 0} />
              </div>

              {summary.issue_count ? (
                <div className="space-y-4">
                  {["error", "warning", "info"].map((severity) =>
                    groupedIssues[severity].length ? (
                      <section key={severity} className="space-y-2">
                        <div className="flex items-center justify-between gap-3">
                          <h3 className="text-xs font-semibold text-muted-foreground">
                            {LINT_SEVERITY_LABELS[severity]} · {groupedIssues[severity].length}
                          </h3>
                        </div>
                        <div className="divide-y divide-border/40 rounded-md border border-border/45 bg-card">
                          {groupedIssues[severity].map((issue) => (
                            <LintIssue key={issue.id} issue={issue} onSelectPath={onSelectPath} />
                          ))}
                        </div>
                      </section>
                    ) : null
                  )}
                </div>
              ) : (
                <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-8 text-center text-sm text-muted-foreground">
                  没有发现结构性问题。
                </div>
              )}
            </div>
          ) : (
            <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-8 text-center text-sm text-muted-foreground">
              运行一次自检后会显示报告。
            </div>
          )}
        </div>

        <DialogFooter className="border-t border-border/45 px-5 py-4">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            关闭
          </Button>
          <Button onClick={onRun} disabled={loading} isLoading={loading}>
            重新自检
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function UsageDialog({ open, onOpenChange, report, loading, error, onRun, onSelectPath, onClearReview, clearingPath }) {
  const totals = report?.totals || {};
  const pages = report?.pages || [];
  const neverRead = report?.never_read || [];
  // 待复审取当前标记而非累计纠正次数：放行过的页面要立刻从待办里消失
  const flagged = pages.filter((page) => page.needs_review);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl gap-0 overflow-hidden border-border/60 bg-background p-0">
        <DialogHeader className="border-b border-border/45 px-5 py-4 pr-12">
          <DialogTitle className="flex items-center gap-2 text-base">
            <Activity className="h-4 w-4 text-primary" />
            使用台账
          </DialogTitle>
          <DialogDescription>
            哪些页面真在被 AI 使用、哪些是纠正过的、哪些从来没人看。只统计本地读取，不上传。
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[62vh] overflow-y-auto px-5 py-4">
          {loading ? (
            <div className="flex h-48 items-center justify-center text-muted-foreground">
              <Loader2 className="h-5 w-5 animate-spin" />
            </div>
          ) : error ? (
            <div className="rounded-md border border-destructive/35 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {error}
            </div>
          ) : report ? (
            <div className="space-y-4">
              <div className="grid gap-2 sm:grid-cols-4">
                <LintMetric label="被读过的页面" value={totals.tracked_pages || 0} />
                <LintMetric label="总读取次数" value={totals.total_reads || 0} />
                <LintMetric
                  label="待复审"
                  value={totals.pending_review_pages || 0}
                  tone={totals.pending_review_pages ? "error" : undefined}
                />
                <LintMetric label="从未被读" value={totals.never_read_pages || 0} />
              </div>

              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">待复审 · {flagged.length}</h3>
                {flagged.length ? (
                  <div className="divide-y divide-border/40 rounded-md border border-border/45 bg-card">
                    {flagged.map((page) => (
                      <UsageRow
                        key={page.path}
                        page={page}
                        flagged
                        clearing={clearingPath === page.path}
                        onSelectPath={onSelectPath}
                        onClearReview={onClearReview}
                      />
                    ))}
                  </div>
                ) : (
                  <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-4 text-center text-sm text-muted-foreground">
                    没有待复审的页面。
                  </div>
                )}
              </section>

              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">使用排行 · {pages.length}</h3>
                {pages.length ? (
                  <div className="divide-y divide-border/40 rounded-md border border-border/45 bg-card">
                    {pages.map((page) => (
                      <UsageRow
                        key={page.path}
                        page={page}
                        onSelectPath={onSelectPath}
                      />
                    ))}
                  </div>
                ) : (
                  <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-4 text-center text-sm text-muted-foreground">
                    还没有读取记录。AI 调阅 Tree 页面后会出现在这里。
                  </div>
                )}
              </section>

              <section className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">
                  从未被读 · {neverRead.length}
                </h3>
                <p className="text-xs leading-5 text-muted-foreground">
                  这些页面蒸馏出来后没有任何入口读过。考虑补充进大纲、合并进其他页，或者归档。
                </p>
                {neverRead.length ? (
                  <div className="flex flex-wrap gap-1.5">
                    {neverRead.map((path) => (
                      <button
                        key={path}
                        type="button"
                        onClick={() => {
                          onSelectPath(path);
                          onOpenChange(false);
                        }}
                        className="max-w-full truncate rounded bg-muted px-2 py-1 text-[11px] text-muted-foreground hover:text-foreground"
                      >
                        {fileNameLabel(path)}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-4 text-center text-sm text-muted-foreground">
                    每个页面都至少被读过一次。
                  </div>
                )}
              </section>
            </div>
          ) : (
            <div className="rounded-md border border-border/45 bg-muted/30 px-3 py-8 text-center text-sm text-muted-foreground">
              运行一次统计后会显示台账。
            </div>
          )}
        </div>

        <DialogFooter className="border-t border-border/45 px-5 py-4">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            关闭
          </Button>
          <Button onClick={onRun} disabled={loading} isLoading={loading}>
            刷新统计
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function UsageRow({ page, flagged, clearing, onSelectPath, onClearReview }) {
  const lastRead = relativeTime(page.last_read_at);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-2.5">
      <button
        type="button"
        onClick={() => onSelectPath(page.path)}
        className="min-w-0 flex-1 truncate text-left text-sm font-medium hover:text-primary"
        title={page.path}
      >
        {fileNameLabel(page.path)}
      </button>
      <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
        <span className="tabular-nums">AI 读 {page.ai_reads}</span>
        <span className="tabular-nums">我读 {page.user_reads}</span>
        {page.corrections > 0 && (
          <span className="rounded bg-destructive/12 px-1.5 py-0.5 tabular-nums text-destructive">
            纠正 {page.corrections}
          </span>
        )}
        {lastRead && <span>{lastRead}</span>}
      </div>
      {flagged && (
        <div className="flex w-full items-center gap-3">
          {page.review_reason && (
            <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={page.review_reason}>
              你的纠正：{page.review_reason}
            </p>
          )}
          {onClearReview && (
            <Button
              variant="outline"
              size="sm"
              className="h-7 shrink-0 px-2 text-xs"
              disabled={clearing}
              onClick={() => onClearReview(page.path)}
            >
              {clearing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "放行"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function relativeTime(value) {
  if (!value) return "";
  const then = new Date(value).getTime();
  if (Number.isNaN(then)) return "";
  const diff = Date.now() - then;
  if (diff < 60_000) return "刚刚";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  return `${Math.floor(diff / 86_400_000)} 天前`;
}

function LintMetric({ label, value, tone }) {
  const toneClass =
    tone === "error"
      ? "text-destructive"
      : tone === "warning"
        ? "text-amber-600 dark:text-amber-300"
        : "text-foreground";
  return (
    <div className="rounded-md border border-border/45 bg-card px-3 py-2">
      <div className={cn("text-lg font-semibold tabular-nums", toneClass)}>{value}</div>
      <div className="mt-0.5 text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

function LintIssue({ issue, onSelectPath }) {
  const canOpen = String(issue.path || "").endsWith(".md");
  return (
    <div className="px-3 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
          {LINT_RULE_LABELS[issue.rule] || issue.rule}
        </span>
        <span className="text-sm font-semibold">{issue.title || fileNameLabel(issue.path)}</span>
      </div>
      <p className="mt-1.5 text-sm leading-5 text-foreground/80">{issue.message}</p>
      <p className="mt-1 text-xs leading-5 text-muted-foreground">{issue.suggestion}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        {canOpen ? (
          <button
            type="button"
            onClick={() => onSelectPath(issue.path)}
            className="max-w-full truncate rounded bg-muted px-2 py-1 text-left hover:text-foreground"
          >
            {issue.path}
          </button>
        ) : (
          <span className="max-w-full truncate rounded bg-muted px-2 py-1">{issue.path}</span>
        )}
        {(issue.evidence || []).slice(0, 3).map((item) => (
          <span key={item} className="max-w-full truncate rounded bg-muted/70 px-2 py-1">
            {item}
          </span>
        ))}
      </div>
    </div>
  );
}

function AutoDistillDialog({
  open,
  onOpenChange,
  initialTab = "distill",
  config,
  onUpdateConfig,
  history = [],
  loading = false,
  runningNow = false,
  onTriggerNow,
  rollbackLoadingId = null,
  onRollback,
  message = "",
  onSelectPath,
  gitSyncConfig,
  onUpdateGitSyncConfig,
  onTestGitSync,
  onTriggerGitSync,
  gitSyncLoading = false,
  gitSyncTesting = false,
}) {
  const [activeTab, setActiveTab] = React.useState(initialTab || "distill");

  React.useEffect(() => {
    if (open) {
      setActiveTab(initialTab || "distill");
    }
  }, [open, initialTab]);

  // --- Git Sync 状态 ---
  const [gitRepoUrl, setGitRepoUrl] = React.useState(gitSyncConfig?.repo_url || "");
  const [gitToken, setGitToken] = React.useState("");
  const [gitMsg, setGitMsg] = React.useState("");
  const [gitMsgType, setGitMsgType] = React.useState("info");
  const [gitSaving, setGitSaving] = React.useState(false);

  React.useEffect(() => {
    if (gitSyncConfig) {
      setGitRepoUrl(gitSyncConfig.repo_url || "");
    }
  }, [gitSyncConfig]);

  const handleSaveGit = async () => {
    if (!onUpdateGitSyncConfig) return;
    setGitSaving(true);
    setGitMsg("");
    try {
      const trimmedUrl = gitRepoUrl.trim();
      const payload = {
        enabled: Boolean(trimmedUrl),
        repo_url: trimmedUrl,
        branch: "main",
        auto_push_on_daily: true,
      };
      if (gitToken) {
        payload.token = gitToken;
      }
      const res = await onUpdateGitSyncConfig(payload);
      if (res?.success) {
        setGitMsg(trimmedUrl ? "✅ GitHub 仓库已配置，每日会自动将变动同步到云端。" : "✅ 已清空 GitHub 仓库配置。");
        setGitMsgType("success");
        setGitToken("");
      } else {
        setGitMsg("❌ 保存失败：" + (res?.error || "未知异常"));
        setGitMsgType("error");
      }
    } catch (err) {
      setGitMsg("❌ 保存异常：" + (err.message || "网络错误"));
      setGitMsgType("error");
    } finally {
      setGitSaving(false);
    }
  };

  const handleTestConnection = async () => {
    if (!onTestGitSync) return;
    setGitMsg("");
    if (gitToken || gitRepoUrl !== gitSyncConfig?.repo_url) {
      await handleSaveGit();
    }
    try {
      const res = await onTestGitSync();
      if (res?.success) {
        setGitMsg("✅ " + (res.message || "远程仓库连通性与权限校验通过！"));
        setGitMsgType("success");
      } else {
        setGitMsg("❌ 连接验证失败：" + (res?.error || "无法访问远程仓库"));
        setGitMsgType("error");
      }
    } catch (err) {
      setGitMsg("❌ 测试异常：" + (err.message || "网络超时"));
      setGitMsgType("error");
    }
  };

  const handleSyncNow = async () => {
    if (!onTriggerGitSync) return;
    setGitMsg("");
    if (gitToken || gitRepoUrl !== gitSyncConfig?.repo_url) {
      await handleSaveGit();
    }
    try {
      const res = await onTriggerGitSync();
      if (res?.success) {
        setGitMsg("✅ " + (res.message || "Tree 已成功推送到 GitHub 远程仓库！"));
        setGitMsgType("success");
      } else {
        setGitMsg("❌ 同步推送失败：" + (res?.error || "推送被拒绝"));
        setGitMsgType("error");
      }
    } catch (err) {
      setGitMsg("❌ 推送异常：" + (err.message || "网络故障"));
      setGitMsgType("error");
    }
  };

  // --- Distill 状态 ---
  const isEnabled = config?.enabled !== false;
  const todayDone = Boolean(config?.today_done);
  const lastDailyRunDate = config?.last_daily_run_date || config?.last_checked_date || "";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl gap-0 overflow-hidden border-border/60 bg-background p-0">
        <DialogHeader className="border-b border-border/45 px-5 py-4 pr-12">
          <div className="flex items-center justify-between">
            <DialogTitle className="flex items-center gap-2 text-base">
              {activeTab === "git" ? (
                <>
                  <GitBranch className="h-4 w-4 text-primary" />
                  GitHub 云端同步
                </>
              ) : (
                <>
                  <Bot className="h-4 w-4 text-primary" />
                  每日自动蒸馏设置与历史
                </>
              )}
            </DialogTitle>
            <div className="flex items-center rounded-lg bg-muted/60 p-0.5 border border-border/40 text-xs">
              <button
                type="button"
                onClick={() => setActiveTab("distill")}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1 rounded-md font-medium transition-colors",
                  activeTab === "distill"
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                <Bot className="h-3.5 w-3.5" />
                每日蒸馏
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("git")}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1 rounded-md font-medium transition-colors",
                  activeTab === "git"
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                <GitBranch className="h-3.5 w-3.5" />
                云端同步
              </button>
            </div>
          </div>
          <DialogDescription className="mt-1">
            {activeTab === "git"
              ? "填写你的 GitHub 仓库地址，Tree 每天会自动将变动推送到云端作为安全备份。"
              : "每天首次打开电脑清醒稳态后，后台静默整理昨日及之前的新增对话入 Tree（覆盖 Eden 与本机其他 AI）；无新对话零 Token 跳过，每次写入均生成 Git 提交支持一键撤销。"}
          </DialogDescription>
        </DialogHeader>

        {activeTab === "git" ? (
          <div className="px-5 py-5 space-y-4 text-xs">
            {gitMsg && (
              <div
                className={cn(
                  "rounded-lg border px-3 py-2 text-xs",
                  gitMsgType === "success"
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                    : "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400"
                )}
              >
                {gitMsg}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-foreground font-medium flex items-center justify-between">
                <span>GitHub 仓库地址</span>
                <span className="text-[11px] text-muted-foreground font-normal">支持 HTTPS / SSH</span>
              </label>
              <input
                type="text"
                value={gitRepoUrl}
                onChange={(e) => setGitRepoUrl(e.target.value)}
                placeholder="例如：https://github.com/username/my-tree.git"
                className="w-full rounded-lg border border-border/70 bg-background px-3 py-2 text-xs text-foreground placeholder:text-muted-foreground/50 focus:border-primary focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-foreground font-medium flex items-center justify-between">
                <span>Personal Access Token（选填）</span>
                {gitSyncConfig?.has_token && (
                  <span className="text-[10px] text-emerald-500 font-mono">已配置: {gitSyncConfig.token_masked}</span>
                )}
              </label>
              <input
                type="password"
                value={gitToken}
                onChange={(e) => setGitToken(e.target.value)}
                placeholder={gitSyncConfig?.has_token ? "留空保持原 Token，输入新 Token 覆盖" : "私有仓库走 HTTPS 时填写，需具备 repo 读写权限"}
                className="w-full rounded-lg border border-border/70 bg-background px-3 py-2 text-xs text-foreground placeholder:text-muted-foreground/50 focus:border-primary focus:outline-none"
              />
              <p className="text-[11px] text-muted-foreground">
                注：公开仓库或本机已配置 SSH 密钥时，Token 可留空。
              </p>
            </div>

            <div className="rounded-lg border border-border/40 bg-muted/20 px-3 py-2.5 flex items-center justify-between text-[11px] text-muted-foreground">
              <div>
                {gitSyncConfig?.last_sync_status === "success" && (
                  <span className="text-emerald-500 flex items-center gap-1 font-medium">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    上次同步成功：{gitSyncConfig.last_sync_at ? gitSyncConfig.last_sync_at.replace("T", " ").slice(0, 19) : "刚才"}
                  </span>
                )}
                {gitSyncConfig?.last_sync_status === "error" && (
                  <span className="text-red-500 flex items-center gap-1 font-medium">
                    <AlertCircle className="h-3.5 w-3.5" />
                    上次同步异常：{gitSyncConfig.last_sync_message || "推送失败"}
                  </span>
                )}
                {!gitSyncConfig?.last_sync_status && (
                  <span>状态：{gitRepoUrl.trim() ? "已填写仓库，每日自动同步" : "未填写仓库"}</span>
                )}
              </div>
            </div>
          </div>
        ) : (
          <div className="max-h-[64vh] overflow-y-auto px-5 py-4 space-y-5">
            {message && (
              <div className="rounded-md border border-primary/30 bg-primary/10 px-3 py-2 text-xs text-foreground">
                {message}
              </div>
            )}

            {/* 控制面板卡片 */}
            <div className="rounded-xl border border-border/60 bg-muted/20 p-4 space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-sm font-semibold flex items-center gap-1.5">
                    <span>Tree 每日自动蒸馏</span>
                    <span
                      className={cn(
                        "text-[10px] px-1.5 py-0.5 rounded-full font-medium",
                        isEnabled
                          ? "bg-emerald-500/15 text-emerald-500 border border-emerald-500/30"
                          : "bg-muted text-muted-foreground"
                      )}
                    >
                      {isEnabled ? "每日定时运行中" : "已停用"}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    开启后由系统每日自动汇总 Seed 中新增会话并合入 Tree，无需手动点击触发。
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onUpdateConfig && onUpdateConfig({ enabled: !isEnabled })}
                  className={cn(
                    "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
                    isEnabled ? "bg-primary" : "bg-muted-foreground/30"
                  )}
                >
                  <span
                    className={cn(
                      "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out",
                      isEnabled ? "translate-x-5" : "translate-x-0"
                    )}
                  />
                </button>
              </div>

              {isEnabled && (
                <div className="pt-3 border-t border-border/40 flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Clock className="h-3.5 w-3.5 text-muted-foreground" />
                    <span className="text-muted-foreground">触发方式：</span>
                    <span className="px-2 py-0.5 rounded-md border border-primary/30 bg-primary/10 text-primary font-medium">
                      每日首次开机静默整理昨日对话
                    </span>
                    <span
                      className={cn(
                        "px-2 py-0.5 rounded-md text-[11px] font-medium",
                        todayDone
                          ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                          : "bg-muted text-muted-foreground"
                      )}
                    >
                      {todayDone ? "今日已完成" : "今日待整理"}
                    </span>
                  </div>

                  {lastDailyRunDate && (
                    <span className="text-[11px] text-muted-foreground">
                      最近整理：{lastDailyRunDate}
                    </span>
                  )}
                </div>
              )}
            </div>

            {/* 蒸馏运行历史记录列表 */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                  <span>后台自动蒸馏与提炼记录</span>
                  <span className="text-[10px] text-muted-foreground font-normal">
                    （保留最近 20 次，可安全一键回滚撤销）
                  </span>
                </span>
                {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
              </div>

              {!loading && (!history || history.length === 0) ? (
                <div className="rounded-xl border border-dashed border-border/60 p-8 text-center text-xs text-muted-foreground space-y-1">
                  <p className="font-medium text-foreground">暂无后台自动蒸馏流水</p>
                  <p>系统每天到达设定时间后，将自动从 Seed 全量新增对话中提炼并合入 Tree。</p>
                </div>
              ) : (
                <div className="divide-y divide-border/40 rounded-xl border border-border/50 bg-card overflow-hidden shadow-xs">
                  {(history || []).map((item) => {
                    const isRolling = rollbackLoadingId === item.run_id;
                    const isRolledBack = Boolean(item.rolled_back);
                    const canRollback = Boolean(
                      onRollback && item.run_id && (Number(item.applied_count || 0) > 0 || (item.changed_paths?.length || 0) > 0)
                    );
                    const parsedDate = item.timestamp ? new Date(item.timestamp) : null;
                    const timeStr = parsedDate && !Number.isNaN(parsedDate.getTime())
                      ? parsedDate.toLocaleString("zh-CN", { hour12: false })
                      : (item.timestamp ? String(item.timestamp).replace("T", " ").slice(0, 19) : "刚才");
                    const displayTitle =
                      item.conversation_title || item.room_name || (item.source === "web_capture" ? "网页 AI 采集" : "聊天会话");
                    return (
                      <div key={item.id || item.run_id} className="p-3.5 space-y-2 hover:bg-muted/20 transition-colors">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-xs font-semibold text-foreground">
                                {displayTitle}
                              </span>
                              {item.source === "web_capture" && (
                                <span className="text-[10px] px-1.5 py-0.2 rounded bg-blue-500/10 text-blue-500 font-medium">
                                  网页采集
                                </span>
                              )}
                              <span className="text-[10px] text-muted-foreground font-mono">
                                {timeStr}
                              </span>
                              <span className="text-[10px] px-1.5 py-0.2 rounded bg-primary/10 text-primary font-medium">
                                自动合入 {item.applied_count || 0} 页
                              </span>
                              {isRolledBack && (
                                <span className="text-[10px] px-1.5 py-0.2 rounded bg-amber-500/15 text-amber-500 font-medium">
                                  已撤销
                                </span>
                              )}
                            </div>
                            <p className="text-xs text-foreground/80 mt-1 leading-relaxed">
                              {item.summary}
                            </p>
                          </div>
                          {canRollback && (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => onRollback(item.run_id)}
                              disabled={isRolling || isRolledBack}
                              className="h-7 px-2.5 text-xs text-amber-600 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-950/30 shrink-0 gap-1 disabled:opacity-50"
                              title={isRolledBack ? "本次提炼已回滚" : "撤销本次自动提炼，恢复当时文件内容"}
                            >
                              {isRolling ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <RotateCcw className="h-3 w-3" />
                              )}
                              <span>{isRolledBack ? "已撤销" : "一键撤销"}</span>
                            </Button>
                          )}
                        </div>

                        {/* 变更路径快速链接 */}
                        {item.changed_paths?.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {item.changed_paths.map((p) => (
                              <button
                                key={p}
                                type="button"
                                onClick={() => onSelectPath && onSelectPath(p)}
                                className="text-[10px] px-2 py-0.5 rounded bg-muted hover:bg-primary/15 hover:text-primary transition-colors font-mono text-muted-foreground"
                                title="点击在编辑器中打开此文档"
                              >
                                📄 {p.split("/").pop()}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        )}

        <DialogFooter className="border-t border-border/45 px-5 py-3 flex items-center justify-between sm:justify-between">
          {activeTab === "git" ? (
            <>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleTestConnection}
                disabled={gitSyncTesting || !gitRepoUrl.trim()}
                className="h-8 text-xs px-2.5"
              >
                {gitSyncTesting ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <CheckCircle2 className="h-3.5 w-3.5 mr-1" />}
                测试连接
              </Button>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleSaveGit}
                  disabled={gitSaving}
                  className="h-8 text-xs px-3"
                >
                  {gitSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <Save className="h-3.5 w-3.5 mr-1" />}
                  保存
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={handleSyncNow}
                  disabled={gitSyncLoading || !gitRepoUrl.trim()}
                  className="h-8 text-xs px-3 gap-1.5"
                >
                  {gitSyncLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                  立即同步
                </Button>
              </div>
            </>
          ) : (
            <div className="w-full flex items-center justify-between">
              {onTriggerNow ? (
                <Button
                  type="button"
                  size="sm"
                  onClick={onTriggerNow}
                  disabled={runningNow || Boolean(config?.is_distilling) || !isEnabled}
                  className="h-8 text-xs px-3 gap-1.5"
                >
                  {runningNow || config?.is_distilling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  {runningNow || config?.is_distilling ? "正在增量整理…" : "立即整理一次"}
                </Button>
              ) : <span />}
              <Button variant="outline" size="sm" onClick={() => onOpenChange(false)} className="h-8 text-xs px-4">
                关闭
              </Button>
            </div>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

