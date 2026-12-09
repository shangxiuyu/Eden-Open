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

import {
  ConnectPiAgentDialog,
  ConnectPiCodingAgentDialog,
  parseKeyValueLines,
  ConnectMcpServerDialog,
  ConnectChatbotDialog,
} from "./ConnectAgentDialogs";
import {
  getWeChatColors,
  FriendsPlaceholderView,
  AgentMomentsDialog,
  hostOf,
  ProviderIcon,
  AgentAvatarDialog,
  AgentSkillsSubView,
  AgentWalletSubView,
  AgentMcpSubView,
} from "./AgentDetailSubViews";
import {
  MobileRoleRow,
  AGENT_KIND_MAP,
  getAgentKind,
  RoleCard,
  StatItem,
} from "./AgentRoleCards";

export function AgentDesktopDetailPanel({
  selectedFriend,
  setSelectedFriendId,
  fetchFriends,
  selectedAgent,
  detailSubView,
  setDetailSubView,
  agentLocalSkills,
  allAvailableSkills,
  reloadSkillsData,
  setDetailSkill,
  agentLocalMcps,
  allAvailableMcps,
  reloadMcpsData,
  agentWallet,
  agentWalletLoading,
  reloadAgentWallet,
  setAvatarDialogOpen,
  editingField,
  setEditingField,
  tempFieldValue,
  setTempFieldValue,
  handleSaveInlineField,
  handleJumpToChat,
  setModelDialogOpen,
  agentSkillsList,
  agentMcpsList,
  setMomentsDialogOpen,
  selectedAgentMomentsImages,
  selectedAgentMoments,
  latestAgentMomentText,
  agentAddedDate,
}) {
  useEffect(() => {
    if (!selectedAgent?.id) return;
    const isV2 = selectedAgent?.metadata?.channelRuntime?.adapter === "local_runtime_v2";
    if (!isV2 || selectedAgent?.metadata?.localModel) return;
    let cancelled = false;
    fetch(`/api/local-runtime/agents/${encodeURIComponent(selectedAgent.id)}/models`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data?.currentModel) return;
        const cur = String(data.currentModel).trim();
        if (!cur) return;
        useEdenStore.setState((state) => ({
          agents: (state.agents || []).map((a) => {
            if (a.id !== selectedAgent.id) return a;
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
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedAgent?.id, selectedAgent?.metadata?.channelRuntime?.adapter, selectedAgent?.metadata?.localModel]);

  return (
          // 右侧沉浸式详情资料卡 (Detail View) - 独立圆角浮动卡片
          <div className="flex-1 min-w-0 md:pt-2 md:pb-2 pr-0 md:pr-2 z-10 relative flex h-full">
            <div
              aria-hidden="true"
              className="hidden md:block absolute inset-x-0 top-0 h-2 bg-[var(--color-sidebar-background)]"
              style={{ WebkitAppRegion: "drag" }}
            />
            <div className="hidden md:block absolute inset-x-0 bottom-0 h-2 bg-[var(--color-sidebar-background)]" />
            <div className="hidden md:block absolute right-0 top-2 bottom-2 w-2 bg-[var(--color-sidebar-background)]" />

            <div className="relative z-10 h-full w-full bg-premium-bg-main md:rounded-[10px] shadow-sm overflow-hidden flex flex-col">
              <div className="flex-1 h-full min-h-0 overflow-y-auto flex flex-col items-center justify-start px-6 py-10 lg:px-16 lg:py-14 bg-transparent">
                {selectedFriend ? (
                  <div className="w-full max-w-xl flex flex-col animate-in fade-in duration-150">
                    <FriendDetailCard
                      friend={selectedFriend}
                      onUpdated={() => fetchFriends()}
                      onDeleted={() => {
                        setSelectedFriendId(null);
                        fetchFriends();
                      }}
                    />
                  </div>
                ) : (
                  <>
                    {selectedAgent && detailSubView === "skills" && (
                      <AgentSkillsSubView
                        agent={selectedAgent}
                        localSkills={agentLocalSkills}
                        allAvailableSkills={allAvailableSkills}
                        onBack={() => setDetailSubView("profile")}
                        onReload={reloadSkillsData}
                        onOpenSkillDetail={(skill) => setDetailSkill(skill)}
                      />
                    )}

                    {selectedAgent && detailSubView === "mcp" && (
                      <AgentMcpSubView
                        agent={selectedAgent}
                        localMcps={agentLocalMcps}
                        allAvailableMcps={allAvailableMcps}
                        onBack={() => setDetailSubView("profile")}
                        onReload={reloadMcpsData}
                      />
                    )}

                    {selectedAgent && detailSubView === "wallet" && (
                      <AgentWalletSubView
                        agent={selectedAgent}
                        wallet={agentWallet}
                        walletLoading={agentWalletLoading}
                        onBack={() => setDetailSubView("profile")}
                        onReload={reloadAgentWallet}
                      />
                    )}

                    {selectedAgent && detailSubView === "profile" && (
                      <div className="w-full max-w-xl flex flex-col animate-in fade-in duration-150">
                        {/* 头部资料认知区 */}
                        <div className="flex items-start justify-between gap-4 mb-5">
                          <div className="flex items-start gap-4 min-w-0 flex-1">
                            <div
                              onClick={() => setAvatarDialogOpen(true)}
                              className="size-16 rounded-xl bg-card border border-border/70 overflow-hidden flex items-center justify-center shrink-0 shadow-sm relative group/avatar cursor-pointer transition-all hover:ring-2 hover:ring-primary/40"
                              title="点击更换头像"
                            >
                              <AgentAvatar
                                agentId={selectedAgent.id}
                                agentType={selectedAgent.type}
                                avatar={selectedAgent.avatar}
                                name={selectedAgent.name}
                                url={selectedAgent.metadata?.url || selectedAgent.url}
                                size={64}
                                imageClassName="w-full h-full object-contain p-1"
                                textClassName="text-3xl"
                              />
                              <div className="absolute inset-0 bg-black/45 opacity-0 group-hover/avatar:opacity-100 transition-opacity flex flex-col items-center justify-center text-white backdrop-blur-[1px]">
                                <Camera className="size-4.5" />
                                <span className="text-[10px] scale-90 font-medium mt-0.5">更换头像</span>
                              </div>
                            </div>

                            <div className="flex-1 min-w-0 pt-0.5">
                              <div className="flex items-center gap-2 group/header-name">
                                {editingField === "header-name" ? (
                                  <div className="flex items-center gap-2 flex-1">
                                    <Input
                                      value={tempFieldValue}
                                      onChange={(e) => setTempFieldValue(e.target.value)}
                                      onKeyDown={(e) => {
                                        if (e.key === "Enter") handleSaveInlineField("name", tempFieldValue);
                                        if (e.key === "Escape") setEditingField(null);
                                      }}
                                      onBlur={() => handleSaveInlineField("name", tempFieldValue)}
                                      autoFocus
                                      className="h-8 text-lg font-bold py-1 max-w-[280px]"
                                    />
                                  </div>
                                ) : (
                                  <div className="flex items-center gap-2 min-w-0">
                                    <h2 className="text-xl font-bold text-foreground truncate tracking-tight">{selectedAgent.name}</h2>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingField("header-name");
                                        setTempFieldValue(selectedAgent.name || "");
                                      }}
                                      className="opacity-0 group-hover/header-name:opacity-100 transition-opacity p-1 text-muted-foreground hover:text-primary cursor-pointer"
                                      title="修改名称"
                                    >
                                      <Pencil className="size-3.5" />
                                    </button>
                                  </div>
                                )}
                              </div>
                              <div className="text-xs text-muted-foreground mt-1.5 flex items-center gap-2">
                                <span>智能体</span>
                                <span className="text-border/80">·</span>
                                <span className="inline-flex items-center gap-1 text-[11px] text-emerald-500">
                                  <span className="size-1.5 rounded-full bg-emerald-500 animate-pulse" />
                                  运行中
                                </span>
                              </div>
                            </div>
                          </div>

                          {/* 顶部发送消息按钮 */}
                          <Button
                            type="button"
                            onClick={() => handleJumpToChat(selectedAgent.id, selectedAgent)}
                            className="h-8.5 px-4 rounded-lg bg-primary hover:bg-primary/90 text-primary-foreground flex items-center gap-1.5 text-xs font-medium shadow-sm transition-all cursor-pointer shrink-0 mt-1"
                          >
                            <MessageSquare className="size-3.5" />
                            <span>发消息</span>
                          </Button>
                        </div>

                        {/* 分割线 1 */}
                        <div className="h-px w-full bg-border/40 my-4" />

                        {/* 智能体资料 */}
                        <div className="py-2">
                          <div className="space-y-3 text-xs sm:text-sm">
                            {/* 名称 */}
                            <div className="flex items-center group/field min-h-6">
                              <span className="w-28 shrink-0 text-muted-foreground">名称</span>
                              {editingField === "name" ? (
                                <div className="flex items-center gap-2 flex-1">
                                  <Input
                                    value={tempFieldValue}
                                    onChange={(e) => setTempFieldValue(e.target.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") handleSaveInlineField("name", tempFieldValue);
                                      if (e.key === "Escape") setEditingField(null);
                                    }}
                                    onBlur={() => handleSaveInlineField("name", tempFieldValue)}
                                    autoFocus
                                    className="h-7 text-xs sm:text-sm py-1 max-w-[240px]"
                                  />
                                  <span className="text-[11px] text-muted-foreground">回车保存</span>
                                </div>
                              ) : (
                                <div className="flex items-center gap-2 flex-1">
                                  <span className="text-foreground font-medium">{selectedAgent.name}</span>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingField("name");
                                      setTempFieldValue(selectedAgent.name || "");
                                    }}
                                    className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground hover:text-primary cursor-pointer"
                                    title="编辑名称"
                                  >
                                    <Pencil className="size-3.5" />
                                  </button>
                                </div>
                              )}
                            </div>

                            {/* 运行方式 */}
                            <div className="flex items-start">
                              <span className="w-28 shrink-0 text-muted-foreground">运行方式</span>
                              <span className="text-foreground font-medium">
                                {getAgentKind(selectedAgent.category, selectedAgent.type).label}
                              </span>
                            </div>

                            {/* 模型 */}
                            <div
                              onClick={() => setModelDialogOpen(true)}
                              className="flex items-center group/field min-h-6 cursor-pointer -mx-1 px-1 py-0.5 rounded-md hover:bg-muted/30 transition-colors"
                              title="点击切换模型"
                            >
                              <span className="w-28 shrink-0 text-muted-foreground">模型</span>
                              <div className="flex items-center gap-2 flex-1 min-w-0">
                                <span className="text-foreground font-medium truncate">
                                  {resolveAgentDisplayModel(selectedAgent)}
                                </span>
                                <span className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground group-hover/field:text-primary">
                                  <Pencil className="size-3.5" />
                                </span>
                              </div>
                            </div>

                            {/* 专长描述 */}
                            <div className="flex items-start group/field min-h-6">
                              <span className="w-28 shrink-0 text-muted-foreground pt-0.5">专长描述</span>
                              {editingField === "description" ? (
                                <div className="flex-1 space-y-1.5">
                                  <Textarea
                                    value={tempFieldValue}
                                    onChange={(e) => setTempFieldValue(e.target.value)}
                                    onBlur={() => handleSaveInlineField("description", tempFieldValue)}
                                    autoFocus
                                    rows={2}
                                    className="text-xs sm:text-sm resize-none py-1.5 min-h-[60px]"
                                    placeholder="请输入专长描述"
                                  />
                                  <div className="text-[11px] text-muted-foreground">失焦后自动保存</div>
                                </div>
                              ) : (
                                <div className="flex items-start gap-2 flex-1">
                                  <span className="text-muted-foreground leading-relaxed text-xs flex-1">
                                    {selectedAgent.description || selectedAgent.specialty || "暂无描述"}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingField("description");
                                      setTempFieldValue(selectedAgent.description || selectedAgent.specialty || "");
                                    }}
                                    className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground hover:text-primary cursor-pointer shrink-0"
                                    title="编辑专长描述"
                                  >
                                    <Pencil className="size-3.5" />
                                  </button>
                                </div>
                              )}
                            </div>

                            {/* skill */}
                            <div
                              onClick={() => setDetailSubView("skills")}
                              className="flex items-start group/field min-h-6 cursor-pointer -mx-1 px-1 py-0.5 rounded-md hover:bg-muted/30 transition-colors"
                              title="点击进入 Skill 技能管理"
                            >
                              <span className="w-28 shrink-0 text-muted-foreground pt-0.5">skill</span>
                              <div className="flex items-center justify-between flex-1 min-w-0 gap-2">
                                {agentSkillsList.length > 0 ? (
                                  <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                                    {agentSkillsList.slice(0, 4).map((s, idx) => (
                                      <Badge
                                        key={idx}
                                        variant="secondary"
                                        className="text-[11px] px-1.5 py-0 font-normal bg-muted/60 hover:bg-muted text-foreground border border-border/50 max-w-[120px] truncate"
                                      >
                                        {s.name}
                                      </Badge>
                                    ))}
                                    {agentSkillsList.length > 4 && (
                                      <span className="text-[11px] text-muted-foreground">
                                        +{agentSkillsList.length - 4}
                                      </span>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-muted-foreground text-xs pt-0.5">未配置</span>
                                )}
                                <span className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground group-hover/field:text-primary shrink-0">
                                  <ChevronRight className="size-3.5" />
                                </span>
                              </div>
                            </div>

                            {/* mcp */}
                            <div
                              onClick={() => setDetailSubView("mcp")}
                              className="flex items-start group/field min-h-6 cursor-pointer -mx-1 px-1 py-0.5 rounded-md hover:bg-muted/30 transition-colors"
                              title="点击进入 MCP 工具管理"
                            >
                              <span className="w-28 shrink-0 text-muted-foreground pt-0.5">mcp</span>
                              <div className="flex items-center justify-between flex-1 min-w-0 gap-2">
                                {agentMcpsList.length > 0 ? (
                                  <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                                    {agentMcpsList.slice(0, 4).map((m, idx) => (
                                      <Badge
                                        key={idx}
                                        variant="secondary"
                                        className="text-[11px] px-1.5 py-0 font-normal bg-muted/60 hover:bg-muted text-foreground border border-border/50 max-w-[120px] truncate"
                                      >
                                        {m.name}
                                      </Badge>
                                    ))}
                                    {agentMcpsList.length > 4 && (
                                      <span className="text-[11px] text-muted-foreground">
                                        +{agentMcpsList.length - 4}
                                      </span>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-muted-foreground text-xs pt-0.5">未配置</span>
                                )}
                                <span className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground group-hover/field:text-primary shrink-0">
                                  <ChevronRight className="size-3.5" />
                                </span>
                              </div>
                            </div>

                            {/* Token钱包 */}
                            <div
                              onClick={() => setDetailSubView("wallet")}
                              className="flex items-center group/field min-h-6 cursor-pointer -mx-1 px-1 py-0.5 rounded-md hover:bg-muted/30 transition-colors"
                              title="点击进入 Token 钱包明细"
                            >
                              <span className="w-28 shrink-0 text-muted-foreground">Token钱包</span>
                              <div className="flex items-center justify-between flex-1 min-w-0 gap-2">
                                <div className="flex items-center gap-1.5 min-w-0">
                                  {agentWalletLoading ? (
                                    <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                                  ) : (
                                    <span className="text-foreground font-medium text-xs sm:text-sm">
                                      {formatTokenAmount(agentWallet?.balance ?? 0)} Token
                                    </span>
                                  )}
                                </div>
                                <span className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-muted-foreground group-hover/field:text-primary shrink-0">
                                  <ChevronRight className="size-3.5" />
                                </span>
                              </div>
                            </div>
                          </div>
                        </div>

                        {/* 分割线 2 */}
                        <div className="h-px w-full bg-border/40 my-4" />

                        {/* 朋友圈入口 */}
                        <div className="py-2">
                          <button
                            type="button"
                            onClick={() => setMomentsDialogOpen(true)}
                            className="w-full flex items-center justify-between py-1 -mx-1.5 px-1.5 rounded-lg hover:bg-muted/40 transition-colors cursor-pointer group text-left text-xs sm:text-sm"
                          >
                            <div className="flex items-center gap-0 min-w-0 flex-1">
                              <span className="w-28 shrink-0 text-muted-foreground">朋友圈</span>
                              <div className="flex-1 min-w-0 pr-2">
                                {selectedAgentMomentsImages.length > 0 ? (
                                  <div className="flex items-center gap-1.5 overflow-hidden">
                                    {selectedAgentMomentsImages.slice(0, 4).map((img, idx) => (
                                      <img
                                        key={idx}
                                        src={img}
                                        alt="动态图片"
                                        className="size-8 rounded-md object-cover border border-border/40 shrink-0 bg-muted/20"
                                      />
                                    ))}
                                  </div>
                                ) : selectedAgentMoments.length > 0 ? (
                                  <p className="text-xs sm:text-sm text-muted-foreground truncate">
                                    {latestAgentMomentText}
                                  </p>
                                ) : (
                                  <span className="text-xs sm:text-sm text-muted-foreground/80">暂无动态</span>
                                )}
                              </div>
                            </div>
                            <div className="flex items-center gap-1 text-muted-foreground/60 group-hover:text-foreground shrink-0">
                              <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" />
                            </div>
                          </button>
                        </div>

                        {/* 分割线 3 */}
                        <div className="h-px w-full bg-border/40 my-4" />

                        {/* 添加时间 */}
                        <div className="py-2">
                          <div className="text-xs sm:text-sm">
                            <div className="flex items-start">
                              <span className="w-28 shrink-0 text-muted-foreground">添加时间</span>
                              <span className="text-foreground font-medium">{agentAddedDate}</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    )}

                    {!selectedAgent && (
                      <div className="flex flex-col items-center justify-center min-h-[300px] text-center text-muted-foreground">
                        <Bot className="size-12 opacity-30 mb-3" />
                        <p className="text-sm">请在左侧选择智能体或朋友查看详情</p>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
  );
}

export function AgentMobileRosterView({
  isDesktop,
  colors,
  rosterTab,
  setRosterTab,
  filteredAgents,
  filteredFriends,
  checkCanAddAgent,
  createDialogOpen,
  setCreateDialogOpen,
  setIsAddFriendModalOpen,
  handleRefreshAgents,
  setSelectedFriendId,
  setSelectedItemId,
  pendingFriendRequestsCount,
  searchQuery,
  setSearchQuery,
  setIsFriendRequestsModalOpen,
  sortedFriendLetters,
  groupedFriends,
  setMobileFriendModalOpen,
  sortedLetters,
  grouped,
  activeRowId,
  setActiveRowId,
  setDetailSubView,
  showLetterOverlay,
  setShowLetterOverlay,
}) {
  if (isDesktop) return null;
  return (
      <>
        <div className="flex flex-col min-h-screen pb-20" style={{ backgroundColor: colors.bg }}>
          {/* 顶部固定导航栏 - 100% 微信风 */}
          <header
            className="h-14 flex items-center justify-between px-4 fixed top-0 left-0 right-0 z-50 select-none [-webkit-app-region:drag]"
            style={{
              backgroundColor: colors.headerBg,
              borderBottom: `0.5px solid ${colors.border}`,
              color: colors.headerText,
              WebkitAppRegion: "drag",
            }}
          >
            <div className="w-8" />
            <span className="font-medium text-base pointer-events-none select-none">
              {rosterTab === "agents" ? `Agent (${filteredAgents.length}/${MAX_AGENTS})` : `朋友 (${filteredFriends.length})`}
            </span>
            <div className="flex items-center gap-3 [-webkit-app-region:no-drag]" style={{ WebkitAppRegion: "no-drag" }}>
              {rosterTab === "agents" ? (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 rounded-md [-webkit-app-region:no-drag]"
                  style={{ WebkitAppRegion: "no-drag" }}
                  onClick={() => {
                    if (checkCanAddAgent()) setCreateDialogOpen(true);
                  }}
                  title="添加 AI Agent"
                >
                  <Plus className="h-5 w-5" />
                </Button>
              ) : (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 rounded-md [-webkit-app-region:no-drag]"
                  style={{ WebkitAppRegion: "no-drag" }}
                  onClick={() => setIsAddFriendModalOpen(true)}
                  title="添加朋友"
                >
                  <UserPlus className="h-5 w-5 text-foreground" />
                </Button>
              )}

              <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
                <DialogContent className="sm:max-w-[620px] max-h-[85vh] flex flex-col p-6 rounded-2xl bg-card border-border/60 shadow-2xl overflow-hidden">
                  <DialogHeader className="mb-2">
                    <div className="flex items-center gap-2.5">
                      <div className="size-9 rounded-xl bg-primary/10 text-primary flex items-center justify-center font-bold">
                        <UserPlus className="size-5" />
                      </div>
                      <div>
                        <DialogTitle className="text-base font-semibold text-foreground">添加 AI Agent</DialogTitle>
                        <DialogDescription className="text-xs text-muted-foreground mt-0.5">像添加好友一样通过名称或 ID 搜索并添加，或从官方内置支持的 AI 中直接连接</DialogDescription>
                      </div>
                    </div>
                  </DialogHeader>
                  <CreateAgentForm
                    onSuccess={() => {
                      setCreateDialogOpen(false);
                      handleRefreshAgents();
                    }}
                    onCancel={() => setCreateDialogOpen(false)}
                    onSelectAgent={(agentItem) => {
                      setCreateDialogOpen(false);
                      const found = (useEdenStore.getState().agents || []).find(
                        (a) => a.id === agentItem.agentId || a.name === agentItem.name
                      );
                      if (found) {
                        setSelectedFriendId(null);
                        setSelectedItemId(found.id);
                      }
                    }}
                  />
                </DialogContent>
              </Dialog>
            </div>
          </header>

          {/* Spacer to prevent fixed header from overlapping the content */}
          <div className="h-14 flex-shrink-0" />

          {/* Tab 切换 + 搜索框 (WeChat-style) */}
          <div className="px-4 pt-2.5 pb-2 flex-shrink-0 flex flex-col gap-2" style={{ backgroundColor: colors.bg }}>
            <div className="inline-flex h-8 items-center rounded-lg bg-muted/80 p-1 text-muted-foreground border border-border/40 self-start">
              <button
                type="button"
                onClick={() => setRosterTab("agents")}
                className={cn(
                  "inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-md px-2.5 py-0.5 text-xs font-medium transition-all cursor-pointer",
                  rosterTab === "agents"
                    ? "bg-background text-foreground shadow-xs font-semibold"
                    : "text-muted-foreground"
                )}
              >
                <Bot className="size-3" />
                智能体
              </button>
              <button
                type="button"
                onClick={() => setRosterTab("friends")}
                className={cn(
                  "relative inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-md px-2.5 py-0.5 text-xs font-medium transition-all cursor-pointer",
                  rosterTab === "friends"
                    ? "bg-background text-foreground shadow-xs font-semibold"
                    : "text-muted-foreground"
                )}
              >
                <Users className="size-3" />
                <span>朋友</span>
                {pendingFriendRequestsCount > 0 && (
                  <span className="ml-0.5 px-1 py-0.2 text-[10px] font-bold text-white bg-red-500 rounded-full leading-none">
                    {pendingFriendRequestsCount}
                  </span>
                )}
              </button>
            </div>

            <SearchField
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={rosterTab === "agents" ? "搜索 Agent" : "搜索朋友"}
              className="w-full border-[0.5px] shadow-2xs transition-colors"
              containerStyle={{
                backgroundColor: colors.card,
                borderColor: `${colors.border}40`,
              }}
              inputClassName="text-sm placeholder:text-muted-foreground/60"
              onClear={() => setSearchQuery("")}
              clearAriaLabel="清空搜索"
              style={{
                color: colors.text,
              }}
              iconClassName="flex-shrink-0"
            />
          </div>

          {/* 列表区域 / 朋友列表区域 */}
          {rosterTab === "friends" ? (
            <div className="flex-grow overflow-y-auto pr-6" style={{ backgroundColor: colors.bg }}>
              {/* 置顶项：新的朋友 */}
              <div
                onClick={() => setIsFriendRequestsModalOpen(true)}
                className="flex items-center justify-between px-4 py-3 transition-colors cursor-pointer select-none mb-1 border-b"
                style={{ backgroundColor: colors.card, borderColor: `${colors.border}20` }}
              >
                <div className="flex items-center gap-3">
                  <div className="h-9 w-9 rounded-md bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                    <UserCheck className="size-5" />
                  </div>
                  <div>
                    <h3 className="font-medium text-sm" style={{ color: colors.text }}>
                      新的朋友
                    </h3>
                    <p className="text-xs" style={{ color: colors.textMuted }}>
                      {pendingFriendRequestsCount > 0
                        ? `${pendingFriendRequestsCount} 位好友申请待处理`
                        : "好友申请与验证"}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {pendingFriendRequestsCount > 0 && (
                    <span className="px-2 py-0.5 text-xs font-bold text-white bg-red-500 rounded-full">
                      {pendingFriendRequestsCount}
                    </span>
                  )}
                  <ChevronRight className="w-4 h-4 opacity-40" style={{ color: colors.textMuted }} />
                </div>
              </div>

              {/* 好友分组列表 */}
              {sortedFriendLetters.length > 0 ? (
                sortedFriendLetters.map((letter) => (
                  <div key={letter} id={`friend-group-${letter}`} style={{ scrollMarginTop: "56px" }}>
                    <div
                      className="px-4 py-1 text-xs font-bold sticky top-0 z-20 backdrop-blur-sm select-none"
                      style={{
                        backgroundColor: `${colors.bg}e5`,
                        color: colors.textMuted,
                        borderBottom: `0.5px solid ${colors.border}20`,
                      }}
                    >
                      {letter}
                    </div>

                    <div
                      className="flex flex-col"
                      style={{
                        backgroundColor: colors.card,
                        borderTop: `0.5px solid ${colors.border}10`,
                        borderBottom: `0.5px solid ${colors.border}10`,
                      }}
                    >
                      {groupedFriends[letter].map((friend, index) => (
                        <div key={friend.id}>
                          <div
                            onClick={() => {
                              setSelectedFriendId(friend.id);
                              setMobileFriendModalOpen(true);
                            }}
                            className="flex items-center justify-between px-4 py-2.5 transition-colors cursor-pointer select-none"
                          >
                            <div className="flex items-center gap-3 min-w-0">
                              <UserAvatar
                                avatar={friend.avatar || friend.friend_user?.avatar}
                                name={friend.displayName}
                                userId={friend.id || friend.email}
                                size={36}
                                className="rounded-md shrink-0"
                              />
                              <div className="min-w-0">
                                <h3 className="font-medium text-sm truncate" style={{ color: colors.text }}>
                                  {friend.displayName}
                                </h3>
                                <p className="text-xs truncate mt-0.5" style={{ color: colors.textMuted }}>
                                  {friend.email || `@${friend.username}`}
                                </p>
                              </div>
                            </div>
                            <ChevronRight className="w-4 h-4 opacity-30" style={{ color: colors.textMuted }} />
                          </div>

                          {index < groupedFriends[letter].length - 1 && (
                            <div className="pl-[68px]" style={{ backgroundColor: colors.card }}>
                              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border, opacity: 0.2 }} />
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              ) : (
                <div className="py-20 text-center select-none flex flex-col items-center justify-center" style={{ color: colors.textMuted }}>
                  <Users className="size-12 opacity-30 mb-3" />
                  <p className="text-sm mb-3">暂无匹配的好友</p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setIsAddFriendModalOpen(true)}
                  >
                    <UserPlus className="size-4 mr-1.5" />
                    添加朋友
                  </Button>
                </div>
              )}

              <div className="h-10 shrink-0" style={{ backgroundColor: colors.bg }} />
            </div>
          ) : (
            <div className="flex-grow overflow-y-auto pr-6" style={{ backgroundColor: colors.bg }}>
              {sortedLetters.length > 0 ? (
                sortedLetters.map((letter) => (
                  <div key={letter} id={`group-${letter}`} style={{ scrollMarginTop: "56px" }}>
                    {/* 粘性分组字母头部 */}
                    <div
                      className="px-4 py-1 text-xs font-bold sticky top-0 z-20 backdrop-blur-sm select-none"
                      style={{
                        backgroundColor: `${colors.bg}e5`,
                        color: colors.textMuted,
                        borderBottom: `0.5px solid ${colors.border}20`,
                      }}
                    >
                      {letter}
                    </div>

                    {/* 分组内角色列表 */}
                    <div className="flex flex-col" style={{ backgroundColor: colors.card, borderTop: `0.5px solid ${colors.border}10`, borderBottom: `0.5px solid ${colors.border}10` }}>
                      {grouped[letter].map((agent, index) => (
                        <div key={agent.id}>
                          <div
                            onMouseDown={() => setActiveRowId(agent.id)}
                            onMouseUp={() => setActiveRowId(null)}
                            onMouseLeave={() => setActiveRowId(null)}
                            onTouchStart={() => setActiveRowId(agent.id)}
                            onTouchEnd={() => setActiveRowId(null)}
                            onClick={() => {
                              setSelectedItemId(agent.id);
                              setDetailSubView("profile");
                            }}
                            className="flex items-center justify-between px-4 py-2.5 transition-colors cursor-pointer select-none"
                            style={{ backgroundColor: activeRowId === agent.id ? colors.activeBg : colors.card }}
                          >
                            <div className="flex items-center gap-3 min-w-0">
                              {/* 微信级方形圆角头像 */}
                              <div
                                className="h-9 w-9 rounded-md overflow-hidden flex items-center justify-center text-xl flex-shrink-0"
                                style={{
                                  backgroundColor: `${colors.border}10`,
                                }}
                              >
                                <AgentAvatar
                                  agentId={agent.id}
                                  agentType={agent.type}
                                  avatar={agent.avatar}
                                  name={agent.name}
                                  url={agent.metadata?.url || agent.url}
                                  size={36}
                                  imageClassName="w-full h-full object-contain p-[2px]"
                                  brandClassName="p-[2px]"
                                  textClassName="text-xl"
                                />
                              </div>

                              {/* 角色名称与信息 */}
                              <div className="min-w-0">
                                <h3 className="font-medium text-sm truncate" style={{ color: colors.text }}>
                                  {agent.name}
                                </h3>
                                <p className="text-xs truncate mt-0.5" style={{ color: colors.textMuted }}>
                                  {agent.role} · {resolveAgentDisplayModel(agent)}
                                </p>
                              </div>
                            </div>

                            <ChevronRight className="w-4 h-4 opacity-30" style={{ color: colors.textMuted }} />
                          </div>

                          {/* 像素级对齐线（pl-[68px]） */}
                          {index < grouped[letter].length - 1 && (
                            <div className="pl-[68px]" style={{ backgroundColor: colors.card }}>
                              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border, opacity: 0.2 }} />
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              ) : (
                <div className="py-20 text-center select-none" style={{ color: colors.textMuted }}>
                  暂无匹配的 Agent
                </div>
              )}

              {/* 底部隔离占位 */}
              <div className="h-10 shrink-0" style={{ backgroundColor: colors.bg }} />
            </div>
          )}

          {/* 右侧字母导航条 */}
          <div
            className="fixed right-1 z-40 flex flex-col items-center select-none py-2 px-0.5 rounded-full gap-[1.5px]"
            style={{
              color: colors.textMuted,
              top: "52%",
              transform: "translateY(-50%)",
              WebkitTransform: "translateY(-50%)",
            }}
          >
            {ALPHABET.map((letter) => {
              const hasItems = rosterTab === "agents" ? !!grouped[letter] : !!groupedFriends[letter];
              return (
                <div
                  key={letter}
                  onClick={() => {
                    if (hasItems) {
                      const prefix = rosterTab === "agents" ? "group" : "friend-group";
                      const el = document.getElementById(`${prefix}-${letter}`);
                      if (el) {
                        el.scrollIntoView({ behavior: "smooth", block: "start" });
                        setShowLetterOverlay(letter);
                      }
                    }
                  }}
                  className="w-3.5 h-3.5 flex items-center justify-center rounded-full transition-colors font-extrabold select-none p-0 m-0 border-0 bg-transparent text-center"
                  style={{
                    opacity: hasItems ? 1 : 0.2,
                    cursor: hasItems ? "pointer" : "default",
                    color: hasItems ? "var(--color-primary)" : "inherit",
                    fontSize: '9px',
                    lineHeight: 1,
                  }}
                >
                  {letter}
                </div>
              );
            })}
          </div>


          {/* 微信级大字母悬浮提示 (WeChat-style Letter Toast Overlay) */}
          {showLetterOverlay && (
            <div
              className="fixed top-1/2 left-1/2 transform -translate-x-1/2 -translate-y-1/2 z-50 w-20 h-20 rounded-2xl flex items-center justify-center text-3xl font-bold shadow-2xl border select-none animate-in fade-in zoom-in-75 duration-100"
              style={{
                backgroundColor: colors.card,
                borderColor: colors.border,
                color: colors.text,
              }}
            >
              {showLetterOverlay}
            </div>
          )}
        </div>
      
    </>
  );
}

export function AgentPageModalsAndMenus({
  agentContextMenu,
  setAgentContextMenu,
  agentContextMenuRef,
  handleJumpToChat,
  setSelectedItemId,
  setModelDialogOpen,
  toggleStar,
  starredIds,
  openDeleteAgentDialog,
  deleteDialogOpen,
  setDeleteDialogOpen,
  closeDeleteAgentDialog,
  isDeletingAgent,
  agentToDelete,
  deleteError,
  handleDeleteAgent,
  deleteToast,
  setDeleteToast,
  colors,
  connectChatbotDialogOpen,
  setConnectChatbotDialogOpen,
   setDetailSubView,
  connectMcpDialogOpen,
  setConnectMcpDialogOpen,
  handleRefreshAgents,
  connectPiDialogOpen,
  setConnectPiDialogOpen,
  connectPiCodingDialogOpen,
  setConnectPiCodingDialogOpen,
  momentsDialogOpen,
  setMomentsDialogOpen,
  selectedAgent,
  avatarDialogOpen,
  setAvatarDialogOpen,
  modelDialogOpen,
  detailSkill,
  setDetailSkill,
  reloadSkillsData,
  isAddFriendModalOpen,
  setIsAddFriendModalOpen,
  fetchFriendRequests,
  fetchFriends,
  isFriendRequestsModalOpen,
  setIsFriendRequestsModalOpen,
  fetchPendingFriendRequestsCount,
  mobileFriendModalOpen,
  setMobileFriendModalOpen,
  selectedFriend,
  setSelectedFriendId,
}) {
  return (
    <>
      {/* 智能体右键快捷操作卡片 */}
      {agentContextMenu && (
        <div
          ref={agentContextMenuRef}
          className="fixed z-[100] min-w-[150px] bg-popover/95 backdrop-blur-md border border-border/60 shadow-xl rounded-xl p-1 text-xs select-none animate-in fade-in zoom-in-95 duration-100"
          style={{
            left: `${agentContextMenu.x}px`,
            top: `${agentContextMenu.y}px`,
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="px-2.5 py-1.5 text-[11px] font-medium text-muted-foreground truncate border-b border-border/30 mb-1">
            {agentContextMenu.agent.name}
          </div>

          <button
            type="button"
            onClick={() => {
              const targetId = agentContextMenu.agent.id;
              const targetAgent = agentContextMenu.agent;
              setAgentContextMenu(null);
              handleJumpToChat(targetId, targetAgent);
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-foreground hover:bg-accent hover:text-accent-foreground transition-colors cursor-pointer text-left"
          >
            <MessageSquare className="size-3.5 opacity-70" />
            <span>发消息</span>
          </button>

          <button
            type="button"
            onClick={() => {
              const targetAgent = agentContextMenu.agent;
              setAgentContextMenu(null);
              setSelectedItemId(targetAgent.id);
              setModelDialogOpen(true);
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-foreground hover:bg-accent hover:text-accent-foreground transition-colors cursor-pointer text-left"
          >
            <SlidersHorizontal className="size-3.5 opacity-70" />
            <span>切换模型</span>
          </button>

          <button
            type="button"
            onClick={() => {
              const targetId = agentContextMenu.agent.id;
              setAgentContextMenu(null);
              toggleStar(targetId);
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-foreground hover:bg-accent hover:text-accent-foreground transition-colors cursor-pointer text-left"
          >
            <Star className={cn("size-3.5", starredIds.includes(agentContextMenu.agent.id) ? "fill-amber-400 text-amber-400" : "opacity-70")} />
            <span>{starredIds.includes(agentContextMenu.agent.id) ? "取消置顶" : "置顶智能体"}</span>
          </button>

          <div className="h-px bg-border/40 my-1" />

          <button
            type="button"
            onClick={() => {
              const targetAgent = agentContextMenu.agent;
              setAgentContextMenu(null);
              openDeleteAgentDialog(targetAgent);
            }}
            className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-red-500 hover:bg-red-500/10 hover:text-red-600 dark:hover:text-red-400 transition-colors cursor-pointer text-left font-medium"
          >
            <Trash2 className="size-3.5 text-red-500" />
            <span>删除智能体</span>
          </button>
        </div>
      )}

      {/* 删除确认对话框 */}
      <Dialog open={deleteDialogOpen} onOpenChange={(open) => {
        if (open) {
          setDeleteDialogOpen(true);
        } else {
          closeDeleteAgentDialog();
        }
      }}>
        <DialogContent className="sm:max-w-[425px]" hideClose={isDeletingAgent}>
          <DialogHeader>
            <DialogTitle>删除智能体</DialogTitle>
            <DialogDescription>
              确定要删除智能体 "{agentToDelete?.name}" 吗？此操作无法撤销。
            </DialogDescription>
          </DialogHeader>
          {deleteError && (
            <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>删除失败：{deleteError}</span>
            </div>
          )}
          <DialogFooter className="gap-2 sm:gap-0">
            <Button variant="outline" onClick={closeDeleteAgentDialog} disabled={isDeletingAgent}>
              取消
            </Button>
            <Button variant="destructive" onClick={handleDeleteAgent} isLoading={isDeletingAgent}>
              {isDeletingAgent ? "删除中" : "确认删除"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {deleteToast && (
        <div
          className="fixed bottom-6 left-1/2 z-[100] flex max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-3 rounded-md border px-4 py-2.5 text-sm shadow-lg animate-in fade-in slide-in-from-bottom-2 duration-200"
          style={{
            backgroundColor: colors.card,
            borderColor: deleteToast.type === "success" ? "var(--color-primary)" : "var(--color-destructive)",
            color: colors.text,
          }}
          role="status"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" />
          <span className="min-w-0 break-words">{deleteToast.message}</span>
          {deleteToast.action && (
            <Button
              size="sm"
              variant="default"
              className="h-7 px-3 text-xs rounded-md ml-1 shrink-0 font-medium"
              onClick={() => {
                deleteToast.action.onClick?.();
                setDeleteToast(null);
              }}
            >
              {deleteToast.action.label}
            </Button>
          )}
        </div>
      )}

      <ConnectChatbotDialog
        open={connectChatbotDialogOpen}
        onOpenChange={setConnectChatbotDialogOpen}
        onSelectAgent={(agentId) => {
          setSelectedItemId(agentId);
          setDetailSubView("profile");
        }}
      />

      <ConnectMcpServerDialog
        open={connectMcpDialogOpen}
        onOpenChange={setConnectMcpDialogOpen}
        onSuccess={(created) => {
          const agentId = created?.agentId;
          const agentName = created?.name || "MCP Agent";
          setDeleteToast({
            type: "success",
            message: `角色“${agentName}”创建成功，已即刻就绪可用！`,
            action: agentId ? {
              label: "立即对话",
              onClick: () => handleJumpToChat(agentId),
            } : undefined,
          });
          handleRefreshAgents();
        }}
      />

      <ConnectPiAgentDialog
        open={connectPiDialogOpen}
        onOpenChange={setConnectPiDialogOpen}
        onSuccess={(created) => {
          const agentId = created?.agentId;
          const agentName = created?.name || "自定义 Agent";
          setDeleteToast({
            type: "success",
            message: `角色“${agentName}”创建成功，已即刻就绪可用！`,
            action: agentId ? {
              label: "立即对话",
              onClick: () => handleJumpToChat(agentId),
            } : undefined,
          });
          handleRefreshAgents();
        }}
      />

      <ConnectPiCodingAgentDialog
        open={connectPiCodingDialogOpen}
        onOpenChange={setConnectPiCodingDialogOpen}
        onSuccess={(created) => {
          const agentId = created?.agentId;
          const agentName = created?.name || "Pi Developer";
          setDeleteToast({
            type: "success",
            message: `角色“${agentName}”创建成功，已即刻就绪可用！`,
            action: agentId ? {
              label: "立即对话",
              onClick: () => handleJumpToChat(agentId),
            } : undefined,
          });
          handleRefreshAgents();
        }}
      />

      <AgentMomentsDialog
        open={momentsDialogOpen}
        onOpenChange={setMomentsDialogOpen}
        agent={selectedAgent}
      />

      <AgentAvatarDialog
        open={avatarDialogOpen}
        onOpenChange={setAvatarDialogOpen}
        agent={selectedAgent}
        onSaveSuccess={() => {
          wsClient.send({ type: "get_agents", data: {} });
          handleRefreshAgents();
        }}
      />

      <AgentSwitchModelDialog
        open={modelDialogOpen}
        onOpenChange={setModelDialogOpen}
        agent={selectedAgent}
        onSuccess={() => {
          // Model switch is already updated in store and persisted via HTTP/WS
        }}
      />

      {detailSkill && (
        <SkillDetailModal
          skill={detailSkill}
          onClose={() => setDetailSkill(null)}
          onChanged={() => {
            reloadSkillsData();
          }}
        />
      )}

      {/* 微信好友系统弹窗 */}
      <AddFriendModal
        open={isAddFriendModalOpen}
        onOpenChange={setIsAddFriendModalOpen}
        onSuccess={() => {
          fetchFriendRequests();
          fetchFriends();
        }}
      />

      <FriendRequestsModal
        open={isFriendRequestsModalOpen}
        onOpenChange={setIsFriendRequestsModalOpen}
        onAccepted={() => {
          fetchFriends();
          fetchPendingFriendRequestsCount();
        }}
      />

      <Dialog open={mobileFriendModalOpen} onOpenChange={setMobileFriendModalOpen}>
        <DialogContent className="sm:max-w-[480px] p-0 overflow-hidden bg-transparent border-none shadow-none">
          {selectedFriend && (
            <FriendDetailCard
              friend={selectedFriend}
              onUpdated={() => fetchFriends()}
              onDeleted={() => {
                setMobileFriendModalOpen(false);
                setSelectedFriendId(null);
                fetchFriends();
              }}
            />
          )}
        </DialogContent>
      </Dialog>

    </>
  );
}
