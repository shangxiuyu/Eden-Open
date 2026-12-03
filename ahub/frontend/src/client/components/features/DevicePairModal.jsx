import React, { useEffect, useState, useRef } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  Smartphone,
  ShieldCheck,
  RefreshCw,
  CheckCircle2,
  X,
  Loader2,
  Lock,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

export function DevicePairModal({ open, onOpenChange }) {
  const [loading, setLoading] = useState(false);
  const [pairData, setPairData] = useState(null);
  const [countdown, setCountdown] = useState(180);
  const [claimedDevice, setClaimedDevice] = useState(null);
  const [error, setError] = useState("");
  const pollTimerRef = useRef(null);
  const countdownTimerRef = useRef(null);

  const fetchPairQR = async () => {
    setLoading(true);
    setError("");
    setClaimedDevice(null);
    setCountdown(180);

    try {
      const res = await fetch("/api/device/pair/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setPairData(data);
      } else {
        setError(data.detail || "生成配对码失败，请重试");
      }
    } catch (err) {
      setError(err.message || "网络异常，无法连接到配对服务");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      fetchPairQR();
    } else {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
      if (countdownTimerRef.current) clearInterval(countdownTimerRef.current);
      setPairData(null);
      setClaimedDevice(null);
    }
  }, [open]);

  // Countdown timer
  useEffect(() => {
    if (!open || !pairData || claimedDevice) return;
    countdownTimerRef.current = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          clearInterval(countdownTimerRef.current);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(countdownTimerRef.current);
  }, [open, pairData, claimedDevice]);

  // Polling for claim status
  useEffect(() => {
    if (!open || !pairData?.ticket || claimedDevice) return;

    pollTimerRef.current = setInterval(async () => {
      try {
        const res = await fetch(`/api/device/pair/status?ticket=${encodeURIComponent(pairData.ticket)}`);
        const data = await res.json();
        if (data.success && data.status === "claimed") {
          setClaimedDevice(data.claimed_by || "Eden Mobile");
          clearInterval(pollTimerRef.current);
        }
      } catch {
        // ignore poll error
      }
    }, 2000);

    return () => clearInterval(pollTimerRef.current);
  }, [open, pairData, claimedDevice]);

  const qrPayload = pairData
    ? JSON.stringify({
        action: "eden-pair",
        v: pairData.version || 1,
        channelId: pairData.channelId,
        ticket: pairData.ticket,
        relayUrl: pairData.relayUrl,
        serverUrl: pairData.serverUrl || "http://47.93.187.177:3405",
        desktopPubKey: pairData.desktopPubKey,
        deviceName: "Eden Desktop (Mac)",
      })
    : "";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[420px] bg-card border-border/80 text-foreground p-6 rounded-2xl shadow-2xl">
        <DialogHeader className="text-center space-y-1.5 pb-2">
          <div className="mx-auto w-12 h-12 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-500 mb-2">
            <Smartphone className="w-6 h-6" />
          </div>
          <DialogTitle className="text-xl font-bold tracking-tight text-center">
            移动端扫码安全绑定
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground text-center">
            打开手机端 Eden 的「扫一扫」，跨公网端到端加密直连
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col items-center justify-center py-4">
          {claimedDevice ? (
            <div className="flex flex-col items-center justify-center p-6 space-y-3 animate-in fade-in zoom-in duration-300">
              <div className="w-16 h-16 rounded-full bg-emerald-500/20 text-emerald-500 flex items-center justify-center">
                <CheckCircle2 className="w-10 h-10" />
              </div>
              <p className="font-bold text-base text-emerald-500">配对成功！</p>
              <p className="text-xs text-muted-foreground text-center">
                已与设备 <span className="text-foreground font-semibold">「{claimedDevice}」</span> 建立端到端加密信任
              </p>
            </div>
          ) : loading ? (
            <div className="w-[210px] h-[210px] rounded-xl border border-border/60 bg-accent/20 flex flex-col items-center justify-center space-y-2">
              <Loader2 className="w-7 h-7 animate-spin text-muted-foreground" />
              <span className="text-xs text-muted-foreground">正在生成加密凭据…</span>
            </div>
          ) : error ? (
            <div className="w-[210px] h-[210px] rounded-xl border border-destructive/30 bg-destructive/5 flex flex-col items-center justify-center p-4 text-center space-y-2">
              <p className="text-xs text-destructive">{error}</p>
              <button
                onClick={fetchPairQR}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg bg-accent text-foreground hover:bg-accent/80 transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" /> 重新生成
              </button>
            </div>
          ) : countdown === 0 ? (
            <div className="w-[210px] h-[210px] rounded-xl border border-border/60 bg-accent/20 flex flex-col items-center justify-center p-4 text-center space-y-2.5">
              <p className="text-xs text-muted-foreground">二维码已过期</p>
              <button
                onClick={fetchPairQR}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-primary text-primary-foreground hover:opacity-90 transition-opacity"
              >
                <RefreshCw className="w-3.5 h-3.5" /> 刷新二维码
              </button>
            </div>
          ) : (
            <div className="p-3.5 bg-white rounded-2xl shadow-inner border border-neutral-200/80 relative">
              <QRCodeSVG
                value={qrPayload}
                size={200}
                level="M"
                includeMargin={false}
              />
            </div>
          )}

          {!claimedDevice && !loading && !error && countdown > 0 && (
            <div className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
              <span>有效时间剩余：</span>
              <span className="font-mono font-semibold text-foreground">{countdown}s</span>
              <button
                onClick={fetchPairQR}
                className="ml-1 text-muted-foreground hover:text-foreground transition-colors"
                title="重新生成"
              >
                <RefreshCw className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>

        {/* Security badge footer */}
        <div className="rounded-xl bg-accent/30 border border-border/40 p-3 flex items-start gap-2.5 text-xs text-muted-foreground">
          <ShieldCheck className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <p className="font-medium text-foreground">零知识安全中继 (E2EE)</p>
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              私钥与明文仅保存在本机与手机，中继服务器仅做无状态密文透传，无任何隐私泄露风险。
            </p>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
