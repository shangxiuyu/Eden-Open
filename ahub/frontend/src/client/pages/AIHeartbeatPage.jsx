import React from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowUpRight,
  BellOff,
  Check,
  Clock,
  HeartPulse,
  Loader2,
  MessageCircle,
  Radio,
  Sparkles,
} from "lucide-react";
import { aiHeartbeatAPI } from "@/services/api";
import { Switch } from "@/components/ui/switch";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";

const DEFAULT_PROFILES = {
  gentle: {
    id: "gentle",
    label: "温和",
    summary: "私聊每周最多 2 次 · 朋友圈每天最多 1 条",
    weeklyLimit: 6,
  },
  balanced: {
    id: "balanced",
    label: "适中",
    summary: "私聊每天最多 1 次 · 朋友圈每天最多 2 条",
    weeklyLimit: 17,
  },
  active: {
    id: "active",
    label: "活跃",
    summary: "私聊每天最多 2 次 · 朋友圈每天最多 4 条",
    weeklyLimit: 34,
  },
};

const PROFILE_DESCRIPTIONS = {
  gentle: "适合安静陪伴，尽量不打扰",
  balanced: "私聊克制不吵人，朋友圈保持适度更新",
  active: "更积极地跟进事项与推送资讯",
};

const OUTCOME_BADGES = {
  responded: {
    label: "已回应",
    className: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  },
  posted: {
    label: "已发布",
    className: "bg-primary/10 text-primary",
  },
  pending: {
    label: "等待回应",
    className: "bg-amber-500/10 text-amber-700 dark:text-amber-300",
  },
  ignored: {
    label: "未回应",
    className: "bg-muted text-muted-foreground",
  },
  negative: {
    label: "已屏蔽该话题",
    className: "bg-destructive/10 text-destructive",
  },
};

function formatTimeLabel(ts) {
  if (!ts) return "暂无记录";
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return "暂无记录";
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return "刚刚";
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24 && date.getDate() === now.getDate()) {
    return `${diffHour} 小时前`;
  }
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function formatHour(hour) {
  return `${String(hour ?? 0).padStart(2, "0")}:00`;
}

function QuotaCard({ icon: Icon, title, subtitle, today, dailyLimit, week, weeklyLimit }) {
  const safeDaily = Math.max(1, Number(dailyLimit) || 1);
  const safeWeekly = Math.max(1, Number(weeklyLimit) || 1);
  const dailyPct = Math.min(100, Math.round(((Number(today) || 0) / safeDaily) * 100));
  const weeklyPct = Math.min(100, Math.round(((Number(week) || 0) / safeWeekly) * 100));

  return (
    <div className="rounded-lg border border-border/60 bg-card p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-primary/10 text-primary">
            <Icon className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold text-foreground">{title}</p>
            <p className="text-[11px] text-muted-foreground">{subtitle}</p>
          </div>
        </div>
        <span className="text-xs font-medium tabular-nums text-muted-foreground">
          今日 <strong className="text-foreground">{today ?? 0}</strong> / {dailyLimit ?? 0}
        </span>
      </div>

      <div className="mt-3 space-y-2.5">
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px] text-muted-foreground">
            <span>今日已用</span>
            <span className="tabular-nums">
              {today ?? 0} / {dailyLimit ?? 0}
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-[width]"
              style={{ width: `${dailyPct}%` }}
            />
          </div>
        </div>

        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px] text-muted-foreground">
            <span>本周累计</span>
            <span className="tabular-nums">
              {week ?? 0} / {weeklyLimit ?? 0} ({weeklyPct}%)
            </span>
          </div>
          <div className="h-1 w-full overflow-hidden rounded-full bg-muted/80">
            <div
              className="h-full rounded-full bg-primary/55 transition-[width]"
              style={{ width: `${weeklyPct}%` }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

export function AIHeartbeatPage() {
  const navigate = useNavigate();
  const [enabled, setEnabled] = React.useState(true);
  const [frequencyProfile, setFrequencyProfile] = React.useState("balanced");
  const [profiles, setProfiles] = React.useState(DEFAULT_PROFILES);
  const [usage, setUsage] = React.useState(null);
  const [cadence, setCadence] = React.useState(null);
  const [recentInteractions, setRecentInteractions] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [savingProfile, setSavingProfile] = React.useState(false);
  const [loadError, setLoadError] = React.useState("");
  const [saveError, setSaveError] = React.useState("");

  const loadSettings = React.useCallback(async () => {
    const res = await aiHeartbeatAPI.get();
    if (!res?.success) {
      throw new Error(res?.error || "加载心跳配置失败");
    }
    setEnabled(res.enabled !== false);
    setFrequencyProfile(res.frequencyProfile || "balanced");
    setProfiles(res.profiles || DEFAULT_PROFILES);
    setUsage(res.usage || null);
    setCadence(res.cadence || null);
    setRecentInteractions(Array.isArray(res.recentInteractions) ? res.recentInteractions : []);
    setLoadError("");
  }, []);

  React.useEffect(() => {
    let alive = true;
    loadSettings()
      .catch((err) => {
        if (alive) {
          setLoadError(err?.message || "无法读取心跳状态，请检查后端连接");
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [loadSettings]);

  const updateEnabled = async (next) => {
    const previous = enabled;
    setEnabled(next);
    setSaveError("");
    setSaving(true);
    try {
      const res = await aiHeartbeatAPI.update({ enabled: next });
      if (!res?.success) throw new Error("save failed");
      setEnabled(res.enabled !== false);
    } catch {
      setEnabled(previous);
      setSaveError("状态保存失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  };

  const updateFrequencyProfile = async (nextProfile) => {
    if (nextProfile === frequencyProfile || savingProfile) return;
    const previous = frequencyProfile;
    setFrequencyProfile(nextProfile);
    setSaveError("");
    setSavingProfile(true);
    try {
      const res = await aiHeartbeatAPI.update({ frequencyProfile: nextProfile });
      if (!res?.success) throw new Error("save failed");
      setFrequencyProfile(res.frequencyProfile || nextProfile);
      await loadSettings();
    } catch {
      setFrequencyProfile(previous);
      setSaveError("频率保存失败，请稍后重试");
    } finally {
      setSavingProfile(false);
    }
  };

  const openDeliveryTarget = ({ channel, roomId, momentId }) => {
    if (channel === "moment") {
      navigate(momentId ? `/timeline?momentId=${encodeURIComponent(momentId)}` : "/timeline");
      return;
    }
    if (roomId && !String(roomId).startsWith("__fresh__")) {
      navigate(`/chatroom?roomId=${encodeURIComponent(roomId)}`);
    } else {
      navigate("/chatroom");
    }
  };

  const activeHours = Array.isArray(cadence?.activeHours) ? cadence.activeHours : [9, 23];
  const chatUsage = usage?.chat || {
    today: 0,
    week: 0,
    dailyLimit: profiles?.[frequencyProfile]?.chat?.dailyLimit ?? 1,
    weeklyLimit: profiles?.[frequencyProfile]?.chat?.weeklyLimit ?? 5,
  };
  const momentUsage = usage?.moment || {
    today: 0,
    week: 0,
    dailyLimit: profiles?.[frequencyProfile]?.moment?.dailyLimit ?? 2,
    weeklyLimit: profiles?.[frequencyProfile]?.moment?.weeklyLimit ?? 12,
  };

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-background">
      <MobilePageHeader title="AI 心跳" onBack={() => navigate("/mine")} className="shrink-0" />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="mx-auto w-full max-w-4xl space-y-5 px-4 py-5 md:px-6 md:py-8">
          <section className="overflow-hidden rounded-lg border border-primary/20 bg-primary/[0.055] shadow-sm">
            <div className="flex flex-col gap-5 p-5 sm:flex-row sm:items-center sm:justify-between md:p-6">
              <div className="flex min-w-0 items-start gap-4">
                <div className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
                  <HeartPulse className="h-6 w-6" />
                  <span
                    className={`absolute -right-1 -top-1 h-3 w-3 rounded-full border-2 border-background ${
                      enabled ? "bg-emerald-500 animate-pulse motion-reduce:animate-none" : "bg-muted-foreground"
                    }`}
                    aria-hidden="true"
                  />
                </div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-xl font-semibold leading-tight text-foreground">主动心跳</h1>
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[11px] font-semibold ${
                        enabled
                          ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      {enabled ? <Radio className="h-3 w-3" /> : <BellOff className="h-3 w-3" />}
                      {enabled ? "运行中" : "已关闭"}
                    </span>
                  </div>
                  <p className="mt-1.5 max-w-xl text-sm leading-6 text-muted-foreground">
                    AI 会在空闲时自主判断是否主动开口：需要回应或跟进的私事会私聊给你，
                    适合碎片时间刷到的资讯与洞察会发到你的个人朋友圈。
                  </p>
                </div>
              </div>

              <div className="flex w-full items-center justify-between gap-5 rounded-lg border border-border/60 bg-background/80 px-4 py-3 shadow-sm sm:w-auto sm:min-w-48">
                <div>
                  <p className="text-sm font-semibold text-foreground">允许主动发言</p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground" aria-live="polite">
                    {saving ? "正在保存设置" : enabled ? "当前已开启" : "当前已关闭"}
                  </p>
                </div>
                {saving ? (
                  <Loader2 className="h-5 w-5 shrink-0 animate-spin text-primary motion-reduce:animate-none" />
                ) : (
                  <Switch
                    checked={enabled}
                    disabled={loading || saving}
                    onCheckedChange={updateEnabled}
                    aria-label="允许 AI 主动发言"
                  />
                )}
              </div>
            </div>

            {(loadError || saveError) && (
              <div className="border-t border-destructive/15 bg-destructive/5 px-5 py-2.5 text-xs font-medium text-destructive md:px-6">
                {saveError || loadError}
              </div>
            )}
          </section>

          <section aria-labelledby="heartbeat-quota-title">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 id="heartbeat-quota-title" className="text-base font-semibold text-foreground">
                  当前额度与节奏
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  私聊与朋友圈分开计额，发朋友圈不会挤占私聊提醒
                </p>
              </div>
              <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" />
                  活跃时段 {formatHour(activeHours[0])}–{formatHour(activeHours[1])}
                </span>
                <span>上次主动：{formatTimeLabel(usage?.lastSentAt)}</span>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <QuotaCard
                icon={MessageCircle}
                title="私聊额度"
                subtitle={`全局冷却 ${cadence?.chatGapHours ?? 16} 小时 · 单伙伴间隔 ${cadence?.agentGapDays ?? 3} 天`}
                today={chatUsage.today}
                dailyLimit={chatUsage.dailyLimit}
                week={chatUsage.week}
                weeklyLimit={chatUsage.weeklyLimit}
              />
              <QuotaCard
                icon={Sparkles}
                title="朋友圈额度"
                subtitle={`冷却间隔 ${cadence?.momentGapHours ?? 4} 小时`}
                today={momentUsage.today}
                dailyLimit={momentUsage.dailyLimit}
                week={momentUsage.week}
                weeklyLimit={momentUsage.weeklyLimit}
              />
            </div>
          </section>

          <section aria-labelledby="heartbeat-frequency-title">
            <div className="mb-3">
              <h2 id="heartbeat-frequency-title" className="text-base font-semibold text-foreground">
                联系频率
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">
                所有 AI 共用同一套私聊与朋友圈额度，按需错峰发言
              </p>
            </div>
            <div className="rounded-lg border border-border/60 bg-card p-3 shadow-sm md:p-4">
              <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="AI 心跳联系频率">
                {Object.values(profiles).map((profile) => {
                  const selected = frequencyProfile === profile.id;
                  return (
                    <button
                      key={profile.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      disabled={loading || savingProfile}
                      onClick={() => updateFrequencyProfile(profile.id)}
                      className={`relative min-h-28 rounded-lg border p-4 text-left transition-[border-color,background-color,box-shadow] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-60 ${
                        selected
                          ? "border-primary/45 bg-primary/[0.07] shadow-sm"
                          : "border-border/50 bg-background/50 hover:border-primary/25 hover:bg-muted/25"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <p className="text-sm font-semibold text-foreground">{profile.label}</p>
                          <p className="mt-1 text-xs font-medium text-primary">{profile.summary}</p>
                        </div>
                        <span
                          className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${
                            selected ? "border-primary bg-primary text-primary-foreground" : "border-border"
                          }`}
                        >
                          {selected && <Check className="h-3 w-3" />}
                        </span>
                      </div>
                      <p className="mt-3 text-[11px] leading-5 text-muted-foreground">
                        {PROFILE_DESCRIPTIONS[profile.id]}
                      </p>
                    </button>
                  );
                })}
              </div>
            </div>
          </section>

          <section aria-labelledby="heartbeat-history-title">
            <div className="mb-3">
              <h2 id="heartbeat-history-title" className="text-base font-semibold text-foreground">
                最近主动记录
              </h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                展示最近 8 条（30 天内）AI 主动发出的私聊与朋友圈，点击可直达
              </p>
            </div>

            <div className="overflow-hidden rounded-lg border border-border/60 bg-card shadow-sm">
              {loading ? (
                <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>加载中…</span>
                </div>
              ) : recentInteractions.length === 0 ? (
                <div className="px-5 py-8 text-center text-xs text-muted-foreground">
                  最近还没有主动发言记录，AI 会在空闲且有价值时自然开口。
                </div>
              ) : (
                <ul className="divide-y divide-border/50">
                  {recentInteractions.map((item) => {
                    const isMoment = (item.channel || "chat") === "moment";
                    const outcome = OUTCOME_BADGES[item.outcome] || {
                      label: item.outcome || "已发出",
                      className: "bg-muted text-muted-foreground",
                    };
                    const momentId = item.metadata?.momentId || (isMoment ? item.messageId : null);
                    return (
                      <li key={item.id}>
                        <button
                          type="button"
                          onClick={() =>
                            openDeliveryTarget({
                              channel: isMoment ? "moment" : "chat",
                              roomId: item.roomId,
                              momentId,
                            })
                          }
                          className="block w-full px-4 py-3.5 text-left transition-colors hover:bg-muted/35 md:px-5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="text-sm font-semibold text-foreground">
                                {item.agentName || item.agentId}
                              </span>
                              <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                                {isMoment ? "朋友圈" : "私聊"}
                              </span>
                              <span
                                className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium ${outcome.className}`}
                              >
                                {outcome.label}
                              </span>
                            </div>
                            <span className="inline-flex items-center gap-1 text-[11px] tabular-nums text-muted-foreground">
                              <span>{formatTimeLabel(item.sentAt)}</span>
                              <ArrowUpRight className="h-3 w-3 opacity-60" />
                            </span>
                          </div>
                          <p className="mt-1.5 line-clamp-2 text-xs leading-5 text-muted-foreground">
                            {item.message}
                          </p>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}

export default AIHeartbeatPage;
