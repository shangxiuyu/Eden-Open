import React from "react";
import { useNavigate } from "react-router-dom";
import {
  LogOut,
  User,
  ChevronRight,
  Bell,
  Shield,
  HelpCircle,
  Brain,
  Upload,
  Wallet,
  Palette,
  Check,
  Info,
  Database,
  Link2,
  HeartPulse,
  TreePine,
  Sun,
  Moon,
  Monitor,
  ALargeSmall,
  Wrench,
  Globe,
  Smartphone,
  MessageCircle,
} from "lucide-react";
import { DevicePairModal } from "@/components/features/DevicePairModal";
import { WeChatConnectModal } from "@/components/features/WeChatConnectModal";
import { authAPI } from "@/services/api";
import { UserAvatar } from "@/components/common/UserAvatar";
import { useWalletStore, honestBalance } from "@/store/walletStore";
import { useThemeStore, isDarkTheme } from "@/store/themeStore";
import { useUiSettingsStore } from "@/store/uiSettingsStore";
import { NotificationService } from "@/services/NotificationService";
import { useAuthStore } from "@/store/authStore";
import { formatUserEdenId } from "@/utils/edenId";
import { DEFAULT_USER_AVATAR, DEFAULT_USER_AVATARS, getDefaultUserAvatar } from "@/constants/userAvatar";
import {
  BOT_AVATAR_PRESETS,
  BOT_AVATAR_COLORS,
  formatBotAvatarUri,
  parseBotAvatarUri,
} from "@/constants/botAvatars";
import { BotAvatarCanvas } from "@/components/common/BotAvatarCanvas";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

const PRESET_AVATARS = [...DEFAULT_USER_AVATARS];

const AVATAR_UPLOAD_MAX_BYTES = 5 * 1024 * 1024;

const FONT_SIZE_OPTIONS = [
  { id: "small", name: "小", scale: "90%", desc: "界面紧凑，呈现更多信息", px: "14.5px", isDefault: true },
  { id: "compact", name: "偏小", scale: "95%", desc: "轻巧舒适，视觉均衡细腻", px: "15.2px" },
  { id: "standard", name: "标准", scale: "100%", desc: "标准字号，清晰规整", px: "16px" },
  { id: "expanded", name: "偏大", scale: "105%", desc: "微幅放大，轻松阅览", px: "16.8px" },
  { id: "large", name: "大", scale: "110%", desc: "字号放大，清晰易读", px: "17.6px" },
];

const APPEARANCE_MODES = [
  { id: "system", name: "跟随系统", desc: "自动同步系统明暗" },
  { id: "light", name: "浅色模式", desc: "极致亮白，清新雅致" },
  { id: "dark", name: "深色模式", desc: "深邃沉浸，舒适护眼" },
];

const THEME_ACCENTS = [
  { id: "classic", name: "极简经典", lightColor: "#5f5148", darkColor: "#e7e0d8" },
  { id: "burgundy", name: "朱砂暗红", lightColor: "#c24b52", darkColor: "#e05d64" },
  { id: "sage", name: "鼠尾草绿", lightColor: "#5c8273", darkColor: "#6ab092" },
  { id: "indigo", name: "普鲁士蓝", lightColor: "#2b4c7e", darkColor: "#5c8ee0" },
  { id: "caramel", name: "焦糖琥珀", lightColor: "#b87c4c", darkColor: "#d99258" },
  { id: "lavender", name: "灰丁香紫", lightColor: "#70588c", darkColor: "#a183c7" },
  { id: "rose", name: "烟粉玫瑰", lightColor: "#9c5172", darkColor: "#d97d9f" },
  { id: "teal", name: "松石黛青", lightColor: "#236f6b", darkColor: "#42bab3" },
];

const MINE_SECTION_BG = {
  light: "#edeae8",
  burgundy: "#edeae8",
  sage: "#edeae8",
  indigo: "#edeae8",
  caramel: "#edeae8",
  lavender: "#edeae8",
  rose: "#edeae8",
  azure: "#edeae8",
  terracotta: "#edeae8",
  teal: "#edeae8",
  dark: "#111111",
  "dark-burgundy": "#111111",
  "dark-sage": "#111111",
  "dark-indigo": "#111111",
  "dark-caramel": "#111111",
  "dark-lavender": "#111111",
  "dark-rose": "#111111",
  "dark-azure": "#111111",
  "dark-terracotta": "#111111",
  "dark-teal": "#111111",
};

const MINE_ICON_COLORS = {
  wallet: "#D98B3A",
  theme: "#8B72BB",
  fontSize: "#4E86C6",
  notification: "#44A6B5",
  thinking: "#9870BD",
  toolCalls: "#747CC8",
  link: "#579866",
  seed: "#4E86C6",
  tree: "#6f8b7a",
  heartbeat: "#44A6B5",
  google: "#4E86C6",
  help: "#747CC8",
  privacy: "#3FA66A",
  design: "#8B72BB",
  about: "#747CC8",
};

export function MinePage() {
  const { logout, user, refreshToken, updateProfile } = useAuthStore();
  const { balance, cloudWallet, fetchWallet } = useWalletStore();
  const { theme, mode, accent, setMode, setAccent } = useThemeStore();
  const isCurrentDark = isDarkTheme(theme);
  const {
    fontSize = "small",
    setFontSize,
    showThinking,
    setShowThinking,
    showToolCalls = false,
    setShowToolCalls,
    openLinksInSidebar,
    setOpenLinksInSidebar,
    messageNotifications = true,
    setMessageNotifications,
  } = useUiSettingsStore();
  const [showMobilePairModal, setShowMobilePairModal] = React.useState(false);
  const [showWeChatModal, setShowWeChatModal] = React.useState(false);
  const [wechatStatus, setWechatStatus] = React.useState(null);
  const [treeStatus, setTreeStatus] = React.useState(null);
  const [treeInstalling, setTreeInstalling] = React.useState(false);
  const navigate = useNavigate();

  React.useEffect(() => {
    fetch("/api/channels/wechat/status")
      .then((r) => r.json())
      .then((data) => setWechatStatus(data))
      .catch(() => { });
    fetch("/api/tree/status")
      .then((r) => r.json())
      .then((data) => {
        if (data?.success && data?.status) {
          setTreeStatus(data.status);
        }
      })
      .catch(() => { });
  }, []);

  const handleOpenTree = async () => {
    if (treeStatus && !treeStatus.initialized && treeStatus.bundledAvailable && !treeInstalling) {
      setTreeInstalling(true);
      try {
        const res = await fetch("/api/tree/install", { method: "POST" });
        const data = await res.json();
        if (data?.success && data?.status) {
          setTreeStatus(data.status);
        }
      } catch (_) {
        // 即使安装失败也允许进入页面查看状态
      } finally {
        setTreeInstalling(false);
      }
    }
    navigate("/tree");
  };

  // 哪个数才是"你的余额"由 honestBalance 一处决定，钱包页读的是同一个
  // 函数 —— 两边各算各的，正是它们显示不同数字的原因。
  const shown = honestBalance({ balance, cloudWallet });
  // 读不出来时以前整行留空，和「还没加载完」长得一模一样 —— 而 agent 那边
  // 拒绝的时候正是指着这一行让人来查看。被拒要说出来，不然那句话落空。
  const walletRowText =
    shown === null
      ? (cloudWallet?.credentialRejected ? "凭证被拒" : null)
      : `${shown.toLocaleString()} Token`;

  const handleToggleNotifications = async (checked) => {
    setMessageNotifications?.(checked);
    if (checked && typeof window !== "undefined" && !window.ahubDesktop) {
      await NotificationService.requestPermission();
    }
  };

  const [isEditModalOpen, setIsEditModalOpen] = React.useState(false);
  const [themeDialogOpen, setThemeDialogOpen] = React.useState(false);
  const [fontSizeDialogOpen, setFontSizeDialogOpen] = React.useState(false);
  const [editNickname, setEditNickname] = React.useState("");
  const [editAvatar, setEditAvatar] = React.useState("");
  const [avatarTab, setAvatarTab] = React.useState("bot");
  const [previewBotMood, setPreviewBotMood] = React.useState("idle");
  const [profileSaving, setProfileSaving] = React.useState(false);
  const [profileError, setProfileError] = React.useState("");
  const [pendingAvatarUpload, setPendingAvatarUpload] = React.useState(null);
  const [avatarLoadError, setAvatarLoadError] = React.useState(false);
  const [previewAvatarError, setPreviewAvatarError] = React.useState(false);
  const [googleAccountStatus, setGoogleAccountStatus] = React.useState({ connected: false, email: null });
  const [googleAccountDialogOpen, setGoogleAccountDialogOpen] = React.useState(false);
  const [googleAccountDisconnecting, setGoogleAccountDisconnecting] = React.useState(false);
  const [chromeProfilesLoading, setChromeProfilesLoading] = React.useState(false);
  const [chromeProfilesSupported, setChromeProfilesSupported] = React.useState(true);
  const [chromeProfiles, setChromeProfiles] = React.useState([]);
  const [selectedChromeProfileId, setSelectedChromeProfileId] = React.useState("Default");
  const [chromeImportScope, setChromeImportScope] = React.useState("all");
  const [chromeImporting, setChromeImporting] = React.useState(false);
  const [chromeImportFeedback, setChromeImportFeedback] = React.useState(null);
  const fileInputRef = React.useRef(null);

  const isDesktopApp = typeof window !== "undefined" && !!window.ahubDesktop;

  const loadChromeProfiles = React.useCallback(async () => {
    if (!isDesktopApp || !window.ahubDesktop?.listChromeProfiles) {
      setChromeProfilesSupported(false);
      setChromeProfiles([]);
      return;
    }
    setChromeProfilesLoading(true);
    try {
      const res = await window.ahubDesktop.listChromeProfiles();
      setChromeProfilesSupported(res?.supported !== false);
      const list = Array.isArray(res?.profiles) ? res.profiles : [];
      setChromeProfiles(list);
      const preferred = list.find((p) => p.hasCookies && p.email) || list.find((p) => p.hasCookies) || list[0];
      if (preferred?.id) {
        setSelectedChromeProfileId(preferred.id);
      }
    } catch (_) {
      setChromeProfiles([]);
    } finally {
      setChromeProfilesLoading(false);
    }
  }, [isDesktopApp]);

  React.useEffect(() => {
    if (!isDesktopApp || !window.ahubDesktop.getGoogleAccountStatus) return;
    window.ahubDesktop.getGoogleAccountStatus().then((status) => {
      if (status) setGoogleAccountStatus(status);
    }).catch(() => { });
    const unsubscribe = window.ahubDesktop.onGoogleAccountStatusChanged?.((status) => {
      if (status) setGoogleAccountStatus(status);
    });
    return () => unsubscribe?.();
  }, [isDesktopApp]);

  const handleGoogleAccountRowClick = () => {
    if (!isDesktopApp) {
      alert("该功能仅桌面端支持");
      return;
    }
    setChromeImportFeedback(null);
    setGoogleAccountDialogOpen(true);
    loadChromeProfiles();
  };

  const handleImportFromChrome = async () => {
    if (!isDesktopApp || !window.ahubDesktop?.importChromeProfile || !selectedChromeProfileId) return;
    setChromeImporting(true);
    setChromeImportFeedback(null);
    try {
      const res = await window.ahubDesktop.importChromeProfile({
        profileId: selectedChromeProfileId,
        scope: chromeImportScope,
      });
      if (res?.ok) {
        if (res.status) setGoogleAccountStatus(res.status);
        const lsCount = Number(res.localStorageEntryCount || 0);
        setChromeImportFeedback({
          type: "success",
          text: lsCount > 0
            ? `已迁移 ${res.profile?.email || res.profile?.name || selectedChromeProfileId}：同步 ${res.importedCount || 0} 条 Cookie、${lsCount} 项本地登录凭证（覆盖 ${res.importedDomains || 0} 个网站）`
            : `已迁移 ${res.profile?.email || res.profile?.name || selectedChromeProfileId}：同步 ${res.importedCount || 0} 条 Cookie（覆盖 ${res.importedDomains || 0} 个网站）`,
        });
      } else {
        setChromeImportFeedback({
          type: "error",
          text: res?.error || "迁移失败，请确认已在系统弹窗中允许访问钥匙串",
        });
      }
    } catch (err) {
      setChromeImportFeedback({
        type: "error",
        text: err?.message || "从 Chrome 导入失败",
      });
    } finally {
      setChromeImporting(false);
    }
  };

  const handleManualGoogleConnect = () => {
    setGoogleAccountDialogOpen(false);
    window.ahubDesktop?.connectGoogleAccount?.();
  };

  const handleDisconnectGoogleAccount = async () => {
    if (!isDesktopApp) return;
    setGoogleAccountDisconnecting(true);
    try {
      const result = await window.ahubDesktop.disconnectGoogleAccount?.();
      if (result?.status) setGoogleAccountStatus(result.status);
      setGoogleAccountDialogOpen(false);
    } finally {
      setGoogleAccountDisconnecting(false);
    }
  };

  React.useEffect(() => {
    setAvatarLoadError(false);
  }, [user?.avatar]);

  React.useEffect(() => {
    setPreviewAvatarError(false);
  }, [editAvatar]);

  React.useEffect(() => {
    fetchWallet(true);
    const onFocus = () => fetchWallet(true);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [fetchWallet]);

  const handleFileUpload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    if (file.size > AVATAR_UPLOAD_MAX_BYTES) {
      alert("图片大小不能超过 5MB！");
      return;
    }
    if (!file.type.startsWith("image/")) {
      alert("请选择图片文件");
      return;
    }

    const reader = new FileReader();
    reader.onload = (event) => {
      if (event.target?.result) {
        setEditAvatar(event.target.result);
        setPendingAvatarUpload({
          filename: file.name || "avatar.png",
          mime: file.type || "image/png",
          content: event.target.result,
        });
      }
    };
    reader.readAsDataURL(file);
  };

  const handleLogout = () => {
    logout();
    navigate("/");
  };

  const handleSave = async () => {
    setProfileSaving(true);
    setProfileError("");
    try {
      let avatarUrl = editAvatar;
      if (pendingAvatarUpload && user?.id !== "guest") {
        const uploaded = await authAPI.uploadAvatar(pendingAvatarUpload);
        if (uploaded?.avatar) {
          avatarUrl = uploaded.avatar;
        }
      }
      const result = await updateProfile(editNickname, avatarUrl);
      if (!result?.success) throw new Error(result?.error || "保存个人资料失败");
      setPendingAvatarUpload(null);
      setIsEditModalOpen(false);
    } catch (err) {
      setProfileError(err.message || "保存个人资料失败");
    } finally {
      setProfileSaving(false);
    }
  };

  const modeLabelMap = {
    system: "跟随系统",
    light: "浅色",
    dark: "深色",
  };
  const currentAccentObj = THEME_ACCENTS.find((a) => a.id === accent);
  const currentThemeLabel = `${modeLabelMap[mode] || "跟随系统"} · ${currentAccentObj?.name || "经典"}`;
  const sectionBg = MINE_SECTION_BG[theme] || MINE_SECTION_BG.light;
  const displayName = user?.displayName || user?.nickname || user?.username || user?.email || "Guest";
  const userAvatar = user?.avatar || getDefaultUserAvatar(user?.id || user?.email);
  const isImageAvatar = userAvatar && (userAvatar.startsWith("http") || userAvatar.startsWith("/") || userAvatar.startsWith("data:image"));

  return (
    <div className="min-h-full pb-20" style={{ backgroundColor: sectionBg, "--mine-section-bg": sectionBg }}>
      <div className="mx-auto w-full max-w-2xl">
        {/* 资料头 —— 通栏 */}
        <Band className="h-6" />
        <div
          onClick={() => {
            const currentAvatar = user?.avatar || "";
            setEditNickname(user?.nickname || user?.displayName || user?.username || "");
            setEditAvatar(currentAvatar);
            setAvatarTab(currentAvatar.startsWith("oba://") || !currentAvatar ? "bot" : "classic");
            setPreviewBotMood("idle");
            setPendingAvatarUpload(null);
            setProfileError("");
            setIsEditModalOpen(true);
          }}
          className="flex items-center gap-4 px-5 py-6 cursor-pointer select-none bg-card hover:bg-accent/40 transition-colors"
          title="点击编辑个人资料"
        >
          <UserAvatar
            avatar={user?.avatar}
            name={displayName}
            userId={user?.id || user?.email}
            size={64}
            className="rounded-2xl shadow-sm shrink-0"
          />
          <div className="flex-1 min-w-0">
            <h1 className="text-lg font-semibold truncate text-foreground">{displayName}</h1>
            <p className="text-xs mt-0.5 truncate text-muted-foreground">
              Eden 号：{formatUserEdenId(user)}
            </p>
          </div>
          <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground/40" />
        </div>

        <Band />

        {/* 我的钱包 */}
        <WeGroup>
          <WeRow
            icon={Wallet}
            iconColor={MINE_ICON_COLORS.wallet}
            label="Token 钱包"
            rightText={walletRowText}
            onClick={() => navigate("/wallet")}
          />
        </WeGroup>

        <Band />

        {/* 偏好设置 */}
        <WeGroup>
          <WeRow
            icon={Palette}
            iconColor={MINE_ICON_COLORS.theme}
            label="主题外观"
            rightText={currentThemeLabel}
            onClick={() => setThemeDialogOpen(true)}
          />
          <WeRow
            icon={ALargeSmall}
            iconColor={MINE_ICON_COLORS.fontSize}
            label="字体大小"
            rightText={FONT_SIZE_OPTIONS.find((f) => f.id === fontSize)?.name || "小"}
            onClick={() => setFontSizeDialogOpen(true)}
          />
          <WeRow
            icon={Bell}
            iconColor={MINE_ICON_COLORS.notification}
            label="消息通知"
            sub="开启后，在后台或切换到其他会话时接收系统消息提醒"
            right={
              <Switch
                checked={messageNotifications}
                onCheckedChange={handleToggleNotifications}
              />
            }
          />
          <WeRow
            icon={Brain}
            iconColor={MINE_ICON_COLORS.thinking}
            label="显示“已思考”模块"
            sub="关闭后，AI 回复中的思考过程将不再展示"
            right={<Switch checked={showThinking} onCheckedChange={setShowThinking} />}
          />
          <WeRow
            icon={Wrench}
            iconColor={MINE_ICON_COLORS.toolCalls}
            label="显示工具调用模块"
            sub="关闭后，AI 回复中的工具调用记录将不再展示"
            right={<Switch checked={showToolCalls} onCheckedChange={setShowToolCalls} />}
          />
          <WeRow
            icon={Link2}
            iconColor={MINE_ICON_COLORS.link}
            label="链接在侧栏打开"
            sub="开启后，聊天里的网页链接会在右侧预览"
            right={<Switch checked={openLinksInSidebar} onCheckedChange={setOpenLinksInSidebar} />}
          />
          <WeRow
            icon={Database}
            iconColor={MINE_ICON_COLORS.seed}
            label="Seed"
            sub="采集你与已授权 AI 的对话（仅存本机），作为 Tree 的种子"
            onClick={() => navigate("/seed")}
          />
          <WeRow
            icon={TreePine}
            iconColor={MINE_ICON_COLORS.tree}
            label="Tree"
            sub={
              treeStatus?.vaultPath
                ? `个人上下文系统（${treeStatus.vaultPath}）`
                : "通过 Tree Skill 管理本地个人上下文系统，跨 AI 共享"
            }
            rightText={
              treeInstalling
                ? "安装中..."
                : treeStatus?.initialized
                  ? "已接入"
                  : treeStatus?.bundledAvailable
                    ? "一键启用"
                    : undefined
            }
            onClick={handleOpenTree}
          />
          <WeRow
            icon={HeartPulse}
            iconColor={MINE_ICON_COLORS.heartbeat}
            label="AI 心跳"
            sub="控制 AI 主动发言的节奏与总开关"
            rightText="已接入"
            onClick={() => navigate("/ai-heartbeat")}
          />
          <WeRow
            icon={Globe}
            iconColor={MINE_ICON_COLORS.google}
            label="Chrome 账号与 Cookie 一键迁移"
            sub="直接同步 Chrome 已登录的 Google 邮箱与网站登录态，在 Eden 中无需重登"
            rightText={
              googleAccountStatus.connected
                ? (googleAccountStatus.email || (googleAccountStatus.source === "chrome" ? "已从 Chrome 同步" : "已连接"))
                : "一键迁移"
            }
            onClick={handleGoogleAccountRowClick}
          />
          <WeRow
            icon={Smartphone}
            iconColor="#3FA66A"
            label="移动端扫码安全绑定"
            sub="使用手机 Eden 扫码，跨公网端到端加密直连电脑"
            rightText="扫码连接"
            onClick={() => setShowMobilePairModal(true)}
          />
          <WeRow
            icon={MessageCircle}
            iconColor="#07C160"
            label="微信连接"
            sub="微信扫码接入 Eden 智能体，直接在手机微信中与 AI 对话"
            rightText={
              wechatStatus?.connected
                ? wechatStatus?.paired
                  ? `已连接 (${wechatStatus?.target_agent?.name || "Adam"})`
                  : "待配对"
                : "扫码连接"
            }
            onClick={() => setShowWeChatModal(true)}
          />
        </WeGroup>

        <Band />

        {/* 帮助与支持 */}
        <WeGroup>
          <WeRow icon={HelpCircle} iconColor={MINE_ICON_COLORS.help} label="帮助与反馈" onClick={() => { }} />
          <WeRow icon={Shield} iconColor={MINE_ICON_COLORS.privacy} label="隐私政策" onClick={() => { }} />
          <WeRow
            icon={Info}
            iconColor={MINE_ICON_COLORS.about}
            label="关于 Eden"
            rightText="v1.0.0"
            onClick={() => navigate("/about-eden")}
          />
        </WeGroup>

        <Band />

        {/* 退出登录 */}
        <WeGroup>
          <button
            onClick={handleLogout}
            className="w-full flex items-center justify-center py-3 text-sm font-medium text-red-500 hover:bg-accent/40 transition-colors"
          >
            退出登录
          </button>
        </WeGroup>

        <DevicePairModal open={showMobilePairModal} onOpenChange={setShowMobilePairModal} />
        <WeChatConnectModal
          open={showWeChatModal}
          onOpenChange={setShowWeChatModal}
          onStatusChange={setWechatStatus}
        />
      </div>

      {/* 主题外观选择弹窗 */}
      <Dialog open={themeDialogOpen} onOpenChange={setThemeDialogOpen}>
        <DialogContent className="sm:max-w-[450px] border-border/40">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold flex items-center gap-2">
              <Palette className="w-5 h-5 text-primary" />
              主题外观
            </DialogTitle>
            <DialogDescription className="text-muted-foreground/70">
              设置外观明暗模式与界面主题配色
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {/* 维度一：外观模式 */}
            <div>
              <div className="text-xs font-semibold text-muted-foreground mb-2 px-0.5">
                外观模式
              </div>
              <div className="grid grid-cols-3 gap-2.5">
                {APPEARANCE_MODES.map((m) => {
                  const isSelected = mode === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setMode(m.id)}
                      className={cn(
                        "relative flex flex-col items-center gap-2 p-3 rounded-xl border transition-all text-center select-none cursor-pointer",
                        isSelected
                          ? "border-primary bg-primary/10 shadow-xs"
                          : "border-border/50 hover:border-border hover:bg-accent/30"
                      )}
                    >
                      <span
                        className="relative w-9 h-9 rounded-full border border-border flex items-center justify-center shadow-xs"
                        style={{
                          background:
                            m.id === "system"
                              ? "linear-gradient(135deg, #ffffff 0 50%, #1a1a1c 50% 100%)"
                              : m.id === "light"
                                ? "#ffffff"
                                : "#1a1a1c",
                        }}
                      >
                        <span
                          className="w-3.5 h-3.5 rounded-full"
                          style={{
                            background:
                              m.id === "system"
                                ? "linear-gradient(135deg, #5f5148 0 50%, #e7e0d8 50% 100%)"
                                : m.id === "light"
                                  ? "#5f5148"
                                  : "#e7e0d8",
                          }}
                        />
                        {isSelected && (
                          <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-primary flex items-center justify-center shadow">
                            <Check className="w-2.5 h-2.5 text-primary-foreground" strokeWidth={3} />
                          </span>
                        )}
                      </span>
                      <span className="text-xs font-medium text-foreground">{m.name}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* 维度二：主题配色 */}
            <div className="border-t border-border/40 pt-3">
              <div className="flex items-center justify-between mb-2 px-0.5">
                <span className="text-xs font-semibold text-muted-foreground">主题配色</span>
                <span className="text-[11px] text-muted-foreground/80 px-2 py-0.5 rounded-full bg-muted/40">
                  {isCurrentDark ? "深色底适配预览" : "浅色底适配预览"}
                </span>
              </div>
              <div className="grid grid-cols-4 gap-2.5">
                {THEME_ACCENTS.map((t) => {
                  const isSelected = accent === t.id;
                  const circleBg = isCurrentDark ? "#1e1e1e" : "#ffffff";
                  const circleBorder = isCurrentDark ? "#3a3a3a" : "#e4e4e7";
                  const innerColor = isCurrentDark ? t.darkColor : t.lightColor;

                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setAccent(t.id)}
                      title={t.name}
                      className={cn(
                        "flex flex-col items-center gap-2 p-2.5 rounded-xl border transition-all select-none cursor-pointer",
                        isSelected
                          ? "border-primary bg-primary/10 shadow-xs"
                          : "border-border/50 hover:border-border hover:bg-accent/30"
                      )}
                    >
                      <span
                        className="relative w-9 h-9 rounded-full flex items-center justify-center shadow-xs transition-colors duration-200"
                        style={{
                          backgroundColor: circleBg,
                          border: `1px solid ${circleBorder}`,
                        }}
                      >
                        <span
                          className="w-3.5 h-3.5 rounded-full transition-colors duration-200"
                          style={{
                            backgroundColor: innerColor,
                          }}
                        />
                        {isSelected && (
                          <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-primary flex items-center justify-center shadow">
                            <Check className="w-2.5 h-2.5 text-primary-foreground" strokeWidth={3} />
                          </span>
                        )}
                      </span>
                      <span className="text-[11px] text-foreground text-center leading-tight">
                        {t.name}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* 字体大小选择弹窗 */}
      <Dialog open={fontSizeDialogOpen} onOpenChange={setFontSizeDialogOpen}>
        <DialogContent className="sm:max-w-[490px] border-border/40">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold flex items-center gap-2">
              <ALargeSmall className="w-5 h-5 text-primary" />
              字体大小
            </DialogTitle>
            <DialogDescription className="text-muted-foreground/70">
              调整全站文字与界面字号大小，设置后即时生效并保存
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {/* 效果实时预览区域 */}
            <div className="rounded-2xl border border-border/60 bg-muted/25 p-4 space-y-3">
              <div className="text-xs font-semibold text-muted-foreground">
                效果实时预览
              </div>
              <div className="space-y-2.5">
                {/* 模拟助手气泡 */}
                <div className="flex items-start gap-2.5">
                  <div className="w-7 h-7 rounded-full bg-primary/20 text-primary flex items-center justify-center text-xs font-bold shrink-0">
                    AI
                  </div>
                  <div className="bg-card text-foreground rounded-2xl rounded-tl-sm px-3.5 py-2 text-sm border border-border/40 shadow-2xs max-w-[85%] leading-relaxed">
                    你好！我是你的智能助手，调整字号后全站界面文字将同步自适应。
                  </div>
                </div>
                {/* 模拟用户气泡 */}
                <div className="flex items-start justify-end gap-2.5">
                  <div className="bg-primary text-primary-foreground rounded-2xl rounded-tr-sm px-3.5 py-2 text-sm shadow-2xs max-w-[85%] leading-relaxed">
                    看到字体大小的变化了吗？现在阅读更舒适了。
                  </div>
                </div>
              </div>
            </div>

            {/* 字号档位选择 */}
            <div>
              <div className="text-xs font-semibold text-muted-foreground mb-2 px-0.5">
                字号档位
              </div>
              <div className="grid grid-cols-5 gap-2">
                {FONT_SIZE_OPTIONS.map((opt) => {
                  const isSelected = fontSize === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setFontSize(opt.id)}
                      className={cn(
                        "relative flex flex-col items-center gap-1.5 p-2 sm:p-2.5 rounded-xl border transition-all text-center select-none cursor-pointer",
                        isSelected
                          ? "border-primary bg-primary/10 shadow-xs"
                          : "border-border/50 hover:border-border hover:bg-accent/30"
                      )}
                    >
                      <span
                        className="relative w-9 h-9 sm:w-10 sm:h-10 rounded-full border border-border flex items-center justify-center shadow-xs bg-card"
                      >
                        <span
                          className={cn(
                            "font-bold text-foreground transition-all",
                            opt.id === "small" && "text-xs",
                            opt.id === "compact" && "text-[13.5px]",
                            opt.id === "standard" && "text-base",
                            opt.id === "expanded" && "text-[17px]",
                            opt.id === "large" && "text-lg"
                          )}
                        >
                          Aa
                        </span>
                        {isSelected && (
                          <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-primary flex items-center justify-center shadow">
                            <Check className="w-2.5 h-2.5 text-primary-foreground" strokeWidth={3} />
                          </span>
                        )}
                      </span>
                      <div className="flex flex-col items-center w-full">
                        <span className="text-[11px] sm:text-xs font-medium text-foreground flex items-center justify-center flex-wrap leading-tight">
                          {opt.name}
                          {opt.isDefault && (
                            <span className="text-[9px] sm:text-[10px] text-primary font-normal ml-0.5 whitespace-nowrap">
                              (默认)
                            </span>
                          )}
                        </span>
                        <span className="text-[9px] sm:text-[10px] text-muted-foreground mt-0.5">{opt.scale}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Chrome 账号与 Cookie 一键迁移弹窗 */}
      <Dialog open={googleAccountDialogOpen} onOpenChange={setGoogleAccountDialogOpen}>
        <DialogContent className="sm:max-w-[480px] border-border/40">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold flex items-center gap-2">
              <Globe className="w-5 h-5 text-primary" />
              Chrome 账号与站点登录一键迁移
            </DialogTitle>
            <DialogDescription className="text-muted-foreground/75">
              直接将 Google Chrome 中已登录的邮箱、Cookie 与本地登录凭证（Local Storage）同步到 Eden，网页与 AI 站点可直接使用
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {googleAccountStatus.connected && (
              <div className="rounded-xl border border-border/60 bg-muted/30 p-3 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-sm font-medium text-foreground truncate">
                    当前已同步：{googleAccountStatus.email || "Google 账号"}
                  </div>
                  <div className="text-xs text-muted-foreground mt-0.5">
                    {googleAccountStatus.source === "chrome"
                      ? `来自 Chrome (${googleAccountStatus.profileName || googleAccountStatus.profileId || "Default"})${googleAccountStatus.importedCount ? ` · ${googleAccountStatus.importedCount} 条 Cookie` : ""}${googleAccountStatus.localStorageEntryCount ? ` · ${googleAccountStatus.localStorageEntryCount} 项凭证` : ""}`
                      : "来自手动网页登录"}
                  </div>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleDisconnectGoogleAccount}
                  disabled={googleAccountDisconnecting || chromeImporting}
                  className="rounded-lg shrink-0 text-destructive border-destructive/30 hover:bg-destructive/10"
                >
                  {googleAccountDisconnecting ? "断开中..." : "断开"}
                </Button>
              </div>
            )}

            {chromeProfilesLoading ? (
              <div className="rounded-xl border border-border/50 bg-muted/20 p-4 text-xs text-muted-foreground text-center">
                正在检测本机 Google Chrome 账号配置...
              </div>
            ) : chromeProfilesSupported && chromeProfiles.length > 0 ? (
              <div className="space-y-3">
                <div>
                  <div className="text-xs font-semibold text-muted-foreground mb-1.5">
                    选择要迁移的 Chrome 配置
                  </div>
                  <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
                    {chromeProfiles.map((p) => {
                      const isSelected = selectedChromeProfileId === p.id;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          disabled={!p.hasCookies || chromeImporting}
                          onClick={() => setSelectedChromeProfileId(p.id)}
                          className={cn(
                            "w-full flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-left transition-all",
                            isSelected
                              ? "border-primary bg-primary/10"
                              : "border-border/50 hover:border-border hover:bg-accent/30",
                            !p.hasCookies && "opacity-50 cursor-not-allowed"
                          )}
                        >
                          <div className="min-w-0">
                            <div className="text-sm font-medium text-foreground truncate">
                              {p.email || p.name}
                            </div>
                            <div className="text-[11px] text-muted-foreground truncate">
                              {p.email ? `${p.name} (${p.id})` : `${p.id} · 仅站点 Cookie`}
                              {!p.hasCookies ? " · 无 Cookie 数据" : ""}
                            </div>
                          </div>
                          {isSelected && (
                            <span className="w-5 h-5 rounded-full bg-primary flex items-center justify-center shrink-0">
                              <Check className="w-3 h-3 text-primary-foreground" strokeWidth={3} />
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <div className="text-xs font-semibold text-muted-foreground mb-1.5">
                    迁移范围
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={chromeImporting}
                      onClick={() => setChromeImportScope("all")}
                      className={cn(
                        "rounded-xl border px-3 py-2 text-left text-xs transition-all",
                        chromeImportScope === "all"
                          ? "border-primary bg-primary/10 text-foreground font-medium"
                          : "border-border/50 text-muted-foreground hover:bg-accent/30"
                      )}
                    >
                      <div>全部网站 + Google 账号</div>
                      <div className="text-[10px] opacity-75 mt-0.5">在 Eden 打开常用网站免重登</div>
                    </button>
                    <button
                      type="button"
                      disabled={chromeImporting}
                      onClick={() => setChromeImportScope("google-and-ai")}
                      className={cn(
                        "rounded-xl border px-3 py-2 text-left text-xs transition-all",
                        chromeImportScope === "google-and-ai"
                          ? "border-primary bg-primary/10 text-foreground font-medium"
                          : "border-border/50 text-muted-foreground hover:bg-accent/30"
                      )}
                    >
                      <div>仅 Google 与常用 AI 站</div>
                      <div className="text-[10px] opacity-75 mt-0.5">精简导入，聚焦 AI 与协作站点</div>
                    </button>
                  </div>
                </div>

                <p className="text-[11px] text-muted-foreground/80 leading-relaxed">
                  首次迁移时，请在弹出的 macOS 钥匙串授权框中点击「允许」，仅用于本地解密 Chrome Cookie，不会上传至任何服务器。
                </p>
              </div>
            ) : (
              <div className="rounded-xl border border-border/50 bg-muted/20 p-3.5 text-xs text-muted-foreground leading-relaxed">
                {chromeProfilesSupported
                  ? "未检测到可用的本机 Google Chrome Cookie 配置，你可以直接使用下方手动网页登录。"
                  : "当前系统暂不支持直接读取 Chrome 钥匙串，请使用下方手动网页登录 Google 账号。"}
              </div>
            )}

            {chromeImportFeedback && (
              <div
                className={cn(
                  "rounded-xl px-3 py-2 text-xs leading-relaxed border",
                  chromeImportFeedback.type === "success"
                    ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-300"
                    : "bg-destructive/10 border-destructive/30 text-destructive"
                )}
              >
                {chromeImportFeedback.text}
              </div>
            )}

            <div className="flex items-center justify-between gap-2 pt-1">
              <button
                type="button"
                onClick={handleManualGoogleConnect}
                disabled={chromeImporting}
                className="text-xs text-muted-foreground hover:text-foreground underline underline-offset-4 cursor-pointer"
              >
                使用手动网页登录 →
              </button>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  onClick={() => setGoogleAccountDialogOpen(false)}
                  disabled={chromeImporting}
                  className="rounded-xl px-4"
                >
                  关闭
                </Button>
                {chromeProfilesSupported && chromeProfiles.some((p) => p.hasCookies) && (
                  <Button
                    onClick={handleImportFromChrome}
                    disabled={chromeImporting || !selectedChromeProfileId}
                    className="rounded-xl px-5"
                  >
                    {chromeImporting
                      ? "正在迁移..."
                      : googleAccountStatus.connected
                        ? "重新一键迁移"
                        : "一键迁移邮箱与 Cookie"}
                  </Button>
                )}
              </div>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Edit Profile Dialog */}
      <Dialog open={isEditModalOpen} onOpenChange={setIsEditModalOpen}>
        <DialogContent className="sm:max-w-[480px] border-border/40 bg-card/95 backdrop-blur-2xl">
          <DialogHeader>
            <DialogTitle className="text-xl font-bold flex items-center gap-2">
              <User className="w-5 h-5 text-primary" />
              编辑个人资料
            </DialogTitle>
            <DialogDescription className="text-muted-foreground/70">
              设置您的昵称以及在 Eden 社区展示的个性头像
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-5 py-4">
            {/* Avatar Preview */}
            {(() => {
              const parsedBot = parseBotAvatarUri(editAvatar);
              return (
                <div className="flex flex-col items-center gap-2">
                  <div
                    onClick={() => {
                      if (parsedBot) {
                        setPreviewBotMood((prev) =>
                          prev === "idle" ? "happy" : prev === "happy" ? "thinking" : "idle"
                        );
                      }
                    }}
                    title={parsedBot ? "点击切换头像情绪（待机 / 开心 / 思考）" : "头像预览"}
                    className={cn(
                      "h-24 w-24 rounded-full bg-muted/20 border-2 border-primary/20 flex items-center justify-center overflow-hidden shadow-md relative",
                      parsedBot && "cursor-pointer p-2 hover:border-primary/50 transition-colors"
                    )}
                  >
                    {parsedBot ? (
                      <BotAvatarCanvas
                        definition={parsedBot.preset.definition}
                        color={parsedBot.color}
                        mood={previewBotMood}
                        followPointer={true}
                        size="100%"
                      />
                    ) : editAvatar && (editAvatar.startsWith("http") || editAvatar.startsWith("/") || editAvatar.startsWith("data:image")) && !previewAvatarError ? (
                      <img
                        src={editAvatar}
                        alt="Preview"
                        onError={() => setPreviewAvatarError(true)}
                        className="w-full h-full object-cover block"
                      />
                    ) : (
                      <div className="w-full h-full bg-gradient-to-tr from-primary/80 to-blue-500/80 flex items-center justify-center text-white font-bold text-3xl select-none">
                        {editAvatar ? editAvatar.slice(0, 2) : (editNickname ? editNickname[0]?.toUpperCase() : "U")}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-muted-foreground">
                      {parsedBot ? `${parsedBot.preset.label} · 眼神跟随` : "头像预览"}
                    </span>
                    {parsedBot && (
                      <div className="flex items-center gap-1">
                        {[
                          { id: "idle", label: "待机" },
                          { id: "happy", label: "开心" },
                          { id: "thinking", label: "思考" },
                        ].map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() => setPreviewBotMood(m.id)}
                            className={cn(
                              "px-1.5 py-0.5 rounded text-[10px] border transition-colors",
                              previewBotMood === m.id
                                ? "bg-primary text-primary-foreground border-primary"
                                : "bg-muted/30 text-muted-foreground border-border/40 hover:border-border"
                            )}
                          >
                            {m.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })()}

            {/* Nickname Input */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-muted-foreground">个人昵称</label>
                <span className="text-[11px] text-muted-foreground/75 font-mono">
                  Eden 号：{formatUserEdenId({ ...user, displayName: editNickname || displayName })}
                </span>
              </div>
              <Input
                type="text"
                value={editNickname}
                onChange={(e) => setEditNickname(e.target.value)}
                maxLength={20}
                placeholder="输入您的昵称..."
              />
              <p className="text-[11px] text-muted-foreground/60">
                昵称支持中文；Eden 号自动按中文音化为英文并绑定 @eden.ai 后缀
              </p>
            </div>

            {/* Custom Avatar Upload */}
            <div className="flex items-center justify-between gap-2">
              <label className="text-xs font-semibold text-muted-foreground">上传本地头像</label>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                title="上传本地图片（支持 PNG, JPG, GIF, WEBP，最大 5MB）"
                className="h-9 w-9 shrink-0 rounded-full bg-primary/10 hover:bg-primary/20 flex items-center justify-center text-primary hover:scale-105 active:scale-95 transition-all"
              >
                <Upload className="h-4 w-4" />
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleFileUpload}
                  className="hidden"
                />
              </button>
            </div>

            {/* Preset Avatars Selection */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-muted-foreground flex items-center gap-1">
                  推荐预设头像
                </label>
                <div className="inline-flex rounded-lg bg-muted/40 p-0.5 border border-border/40 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setAvatarTab("bot")}
                    className={cn(
                      "px-2.5 py-1 rounded-md font-medium transition-all",
                      avatarTab === "bot"
                        ? "bg-card text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    ✨ 灵动 3D 头像
                  </button>
                  <button
                    type="button"
                    onClick={() => setAvatarTab("classic")}
                    className={cn(
                      "px-2.5 py-1 rounded-md font-medium transition-all",
                      avatarTab === "classic"
                        ? "bg-card text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    🍎 经典水果
                  </button>
                </div>
              </div>

              {avatarTab === "bot" ? (
                <>
                  {/* Color Swatches & Random Picker */}
                  {(() => {
                    const activeBot = parseBotAvatarUri(editAvatar);
                    const activeColor = (activeBot?.color || "#ff5a36").toLowerCase();
                    return (
                      <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-muted/25 border border-border/30">
                        <div className="flex items-center gap-1.5">
                          {BOT_AVATAR_COLORS.map((c) => {
                            const isColorActive = activeColor === c.hex.toLowerCase();
                            return (
                              <button
                                key={c.id}
                                type="button"
                                title={c.name}
                                onClick={() => {
                                  const targetId = activeBot?.preset.id || BOT_AVATAR_PRESETS[0].id;
                                  setEditAvatar(formatBotAvatarUri(targetId, c.hex));
                                  setPendingAvatarUpload(null);
                                }}
                                style={{ backgroundColor: c.hex }}
                                className={cn(
                                  "w-4 h-4 rounded-full transition-transform",
                                  isColorActive
                                    ? "scale-120 ring-2 ring-primary ring-offset-1 ring-offset-background"
                                    : "opacity-80 hover:opacity-100 hover:scale-110"
                                )}
                              />
                            );
                          })}
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            const randPreset = BOT_AVATAR_PRESETS[Math.floor(Math.random() * BOT_AVATAR_PRESETS.length)];
                            const randColor = BOT_AVATAR_COLORS[Math.floor(Math.random() * BOT_AVATAR_COLORS.length)];
                            setEditAvatar(formatBotAvatarUri(randPreset.id, randColor.hex));
                            setPreviewBotMood("happy");
                            setTimeout(() => setPreviewBotMood("idle"), 1200);
                            setPendingAvatarUpload(null);
                          }}
                          className="px-2.5 py-1 rounded-md text-[11px] font-medium bg-primary/15 text-primary hover:bg-primary/25 active:scale-95 transition-all flex items-center gap-1 shrink-0"
                          title="随机挑选一款 3D 形象与主题配色"
                        >
                          🎲 随机盲盒
                        </button>
                      </div>
                    );
                  })()}

                  {/* 3D Bot Avatars Grid */}
                  <div className="grid grid-cols-5 auto-rows-max gap-2 max-h-56 overflow-y-auto p-1.5 bg-background/50 rounded-xl border border-border/30">
                    {BOT_AVATAR_PRESETS.map((preset) => {
                      const activeBot = parseBotAvatarUri(editAvatar);
                      const isSelected = activeBot?.preset.id === preset.id;
                      const displayColor = isSelected ? activeBot.color : preset.color;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          title={preset.label}
                          onClick={() => {
                            setEditAvatar(formatBotAvatarUri(preset.id, preset.color));
                            setPreviewBotMood("happy");
                            setTimeout(() => setPreviewBotMood("idle"), 1100);
                            setPendingAvatarUpload(null);
                          }}
                          className={cn(
                            "w-full aspect-square rounded-xl border flex items-center justify-center p-2 overflow-hidden shadow-sm hover:scale-105 active:scale-95 transition-all relative",
                            isSelected
                              ? "border-primary ring-2 ring-primary/20 bg-primary/5 scale-105"
                              : "border-border/40 bg-card hover:border-border/80"
                          )}
                        >
                          <BotAvatarCanvas
                            definition={preset.definition}
                            color={displayColor}
                            followPointer={true}
                            size="100%"
                          />
                        </button>
                      );
                    })}
                  </div>
                </>
              ) : (
                <div className="grid grid-cols-5 auto-rows-max gap-2 max-h-48 overflow-y-auto p-1 bg-background/50 rounded-xl border border-border/30">
                  {PRESET_AVATARS.map((avatar) => {
                    const isSelected = editAvatar === avatar;
                    return (
                      <button
                        key={avatar}
                        type="button"
                        onClick={() => {
                          setEditAvatar(avatar);
                          setPendingAvatarUpload(null);
                        }}
                        className={cn(
                          "w-full aspect-square rounded-xl border flex items-center justify-center text-xl overflow-hidden shadow-sm hover:scale-105 active:scale-95 transition-all",
                          isSelected
                            ? "border-primary ring-2 ring-primary/20 bg-primary/5 scale-105"
                            : "border-border/40 bg-card hover:border-border/80"
                        )}
                      >
                        <img src={avatar} alt="Eden icon avatar" className="w-full h-full object-contain p-2" />
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          <div className="flex gap-3 justify-end mt-4">
            {profileError && (
              <div className="mr-auto self-center text-xs text-red-500">
                {profileError}
              </div>
            )}
            <Button
              variant="outline"
              onClick={() => setIsEditModalOpen(false)}
              disabled={profileSaving}
              className="rounded-xl px-5"
            >
              取消
            </Button>
            <Button
              onClick={handleSave}
              disabled={profileSaving}
              className="rounded-xl px-5"
            >
              {profileSaving ? "保存中..." : "保存修改"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/** 通栏灰色间隔条（用页面背景色，制造微信式分块层次） */
function Band({ className = "h-2.5" }) {
  return <div className={cn("shrink-0", className)} style={{ backgroundColor: "var(--mine-section-bg)" }} />;
}

/** 通栏分组：模块靠页面底色区分，子项间保留缩进发丝分隔线 */
function WeGroup({ children }) {
  const items = React.Children.toArray(children);
  return (
    <div className="bg-card">
      {items.map((child, i) => (
        <React.Fragment key={i}>
          {i > 0 && (
            <div className="pl-[48px]">
              <div className="h-px bg-border/50" />
            </div>
          )}
          {child}
        </React.Fragment>
      ))}
    </div>
  );
}

/** 列表行：低饱和功能图标 + 标题(可带副标题) + 右侧文字/开关 + 箭头（字号/配色对齐发现页） */
function WeRow({ icon: Icon, iconColor, label, sub, rightText, right, onClick }) {
  const interactive = !!onClick;
  return (
    <div
      onClick={onClick}
      className={cn(
        "w-full flex items-center gap-3 px-4",
        sub ? "py-2.5 sm:py-3" : "py-2.5 sm:py-3",
        interactive && "cursor-pointer hover:bg-accent/40 transition-colors"
      )}
    >
      <Icon
        className="w-[18px] h-[18px] shrink-0"
        style={{ color: iconColor || "oklch(var(--muted-foreground))" }}
        strokeWidth={1.9}
      />
      <div className="flex-1 min-w-0">
        <div className="text-sm font-medium text-foreground truncate">{label}</div>
        {sub && <p className="text-[11.5px] text-muted-foreground/80 leading-snug mt-0.5">{sub}</p>}
      </div>
      {rightText && (
        <span className="text-xs text-muted-foreground/85 tabular-nums shrink-0">{rightText}</span>
      )}
      {right}
      {interactive && <ChevronRight className="h-3.5 w-3.5 text-muted-foreground/40 shrink-0" />}
    </div>
  );
}
