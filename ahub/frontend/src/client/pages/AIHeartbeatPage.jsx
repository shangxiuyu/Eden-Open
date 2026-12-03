import React from "react";
import { useNavigate } from "react-router-dom";
import {
  BellOff,
  Check,
  HeartPulse,
  Loader2,
  Radio,
} from "lucide-react";
import { aiHeartbeatAPI } from "@/services/api";
import { Switch } from "@/components/ui/switch";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";

const DEFAULT_PROFILES = {
  gentle: { id: "gentle", label: "温和", summary: "所有 AI 合计每周最多 3 次", weeklyLimit: 3 },
  balanced: { id: "balanced", label: "适中", summary: "所有 AI 合计每天最多 1 次", weeklyLimit: 7 },
  active: { id: "active", label: "活跃", summary: "所有 AI 合计每天最多 3 次", weeklyLimit: 21 },
};

const PROFILE_DESCRIPTIONS = {
  gentle: "适合安静陪伴，尽量不打扰",
  balanced: "保持适度联系，兼顾存在感",
  active: "更积极地跟进不同事项",
};

export function AIHeartbeatPage() {
  const navigate = useNavigate();
  const [enabled, setEnabled] = React.useState(true);
  const [frequencyProfile, setFrequencyProfile] = React.useState("balanced");
  const [profiles, setProfiles] = React.useState(DEFAULT_PROFILES);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [savingProfile, setSavingProfile] = React.useState(false);
  const [saveError, setSaveError] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    aiHeartbeatAPI
      .get()
      .then((res) => {
        if (!alive) return;
        setEnabled(res?.enabled !== false);
        setFrequencyProfile(res?.frequencyProfile || "balanced");
        setProfiles(res?.profiles || DEFAULT_PROFILES);
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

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
    } catch {
      setFrequencyProfile(previous);
      setSaveError("频率保存失败，请稍后重试");
    } finally {
      setSavingProfile(false);
    }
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
                    AI 会在空闲时错峰判断，并只在有价值时主动开口：只跟你有关的事会私聊给你，
                    值得其他伙伴也看到的会发到朋友圈。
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
            {saveError && (
              <div className="border-t border-destructive/15 bg-destructive/5 px-5 py-2.5 text-xs font-medium text-destructive md:px-6">
                {saveError}
              </div>
            )}
          </section>

          <section aria-labelledby="heartbeat-frequency-title">
            <div className="mb-3">
              <h2 id="heartbeat-frequency-title" className="text-base font-semibold text-foreground">
                联系频率
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">所有 AI 共用同一份联系额度，不会各自频繁发送</p>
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
                        <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${
                          selected ? "border-primary bg-primary text-primary-foreground" : "border-border"
                        }`}>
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
        </main>
      </div>
    </div>
  );
}

export default AIHeartbeatPage;
