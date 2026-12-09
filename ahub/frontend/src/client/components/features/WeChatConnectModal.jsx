import React, { useEffect, useState, useRef } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  MessageCircle,
  CheckCircle2,
  RefreshCw,
  Copy,
  Check,
  Loader2,
  Trash2,
  Bot,
  ChevronDown,
  Info,
  Sparkles,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { agentsAPI } from "@/services/api/agents";

export function WeChatConnectModal({ open, onOpenChange, onStatusChange }) {
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState(null);
  const [agents, setAgents] = useState([]);
  const [selectedAgentId, setSelectedAgentId] = useState("eden");
  const [qrData, setQrData] = useState(null);
  const [qrStatus, setQrStatus] = useState("wait");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [switchingAgent, setSwitchingAgent] = useState(false);

  const pollTimerRef = useRef(null);

  // Fetch current channel status and agent list
  const fetchInitialData = async () => {
    try {
      const [statusRes, agentsList] = await Promise.all([
        fetch("/api/channels/wechat/status").then((r) => r.json()),
        agentsAPI.list().catch(() => []),
      ]);

      setStatus(statusRes);
      if (onStatusChange) onStatusChange(statusRes);

      if (agentsList && agentsList.length > 0) {
        setAgents(agentsList);
      }

      if (statusRes?.target_agent?.id) {
        setSelectedAgentId(statusRes.target_agent.id);
      } else {
        // Default to eden
        const eden = agentsList.find(
          (a) => a.name?.toLowerCase() === "eden" || a.id?.toLowerCase().startsWith("eden@")
        );
        setSelectedAgentId(eden ? eden.id : "eden");
      }

      // If not connected, start QR login immediately
      if (!statusRes?.connected) {
        await startQRLogin(statusRes?.target_agent?.id || "eden");
      }
    } catch (err) {
      setError(err.message || "获取微信接入状态失败");
    }
  };

  const startQRLogin = async (agentId) => {
    setLoading(true);
    setError("");
    setQrData(null);
    setQrStatus("wait");

    try {
      const targetId = agentId || selectedAgentId || "eden";
      const res = await fetch(`/api/channels/wechat/qrcode?agent_id=${encodeURIComponent(targetId)}`, {
        method: "POST",
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setQrData(data);
      } else {
        setError(data.detail || "生成微信二维码失败，请检查网络");
      }
    } catch (err) {
      setError(err.message || "请求微信授权服务超时");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      fetchInitialData();
    } else {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
      setQrData(null);
      setError("");
      setQrStatus("wait");
    }
  }, [open]);

  // QR Code Status Polling
  useEffect(() => {
    if (!open) return;

    if (status?.connected && !status?.paired) {
      // Already connected, polling for pairing code completion
      pollTimerRef.current = setInterval(async () => {
        try {
          const res = await fetch("/api/channels/wechat/status");
          const cur = await res.json();
          if (cur.connected && cur.paired) {
            setStatus(cur);
            if (onStatusChange) onStatusChange(cur);
            clearInterval(pollTimerRef.current);
          }
        } catch {
          // ignore
        }
      }, 2000);
      return () => clearInterval(pollTimerRef.current);
    }

    if (!qrData?.session_id || status?.connected) return;

    pollTimerRef.current = setInterval(async () => {
      try {
        const res = await fetch(
          `/api/channels/wechat/qrcode-status?session_id=${encodeURIComponent(qrData.session_id)}`
        );
        const data = await res.json();
        setQrStatus(data.status);

        if (data.status === "confirmed") {
          clearInterval(pollTimerRef.current);
          const statusRes = await fetch("/api/channels/wechat/status").then((r) => r.json());
          setStatus(statusRes);
          if (onStatusChange) onStatusChange(statusRes);
        } else if (data.status === "expired") {
          clearInterval(pollTimerRef.current);
        }
      } catch {
        // ignore network jitter
      }
    }, 1500);

    return () => clearInterval(pollTimerRef.current);
  }, [open, qrData, status]);

  const handleCopyPairCommand = () => {
    if (!status?.pairing_code) return;
    navigator.clipboard.writeText(`/pair ${status.pairing_code}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleSwitchAgent = async (newAgentId) => {
    setSelectedAgentId(newAgentId);
    setSwitchingAgent(true);
    try {
      const res = await fetch("/api/channels/wechat/switch-agent", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: newAgentId }),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        const statusRes = await fetch("/api/channels/wechat/status").then((r) => r.json());
        setStatus(statusRes);
        if (onStatusChange) onStatusChange(statusRes);
      }
    } catch (err) {
      setError(err.message || "切换智能体失败");
    } finally {
      setSwitchingAgent(false);
    }
  };

  const handleDisconnect = async () => {
    if (!confirm("确定要断开微信连接吗？断开后微信私信将不再触发当前 AI。")) return;
    setLoading(true);
    try {
      await fetch("/api/channels/wechat/disconnect", { method: "POST" });
      const statusRes = await fetch("/api/channels/wechat/status").then((r) => r.json());
      setStatus(statusRes);
      if (onStatusChange) onStatusChange(statusRes);
      await startQRLogin();
    } catch (err) {
      setError(err.message || "断开连接失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[450px] bg-card border-border/80 text-foreground p-6 rounded-2xl shadow-2xl">
        <DialogHeader className="text-center space-y-1.5 pb-2">
          <div className="mx-auto w-12 h-12 rounded-2xl bg-[#07C160]/10 border border-[#07C160]/20 flex items-center justify-center text-[#07C160] mb-2 shadow-sm">
            <MessageCircle className="w-6 h-6" />
          </div>
          <DialogTitle className="text-xl font-bold tracking-tight text-center flex items-center justify-center gap-1.5">
            微信扫码接入 AI
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground text-center">
            基于官方微信 Bot 协议，直接在手机微信中向你的 Eden 智能体下达指令
          </DialogDescription>
        </DialogHeader>

        {/* 智能体选择器 */}
        <div className="px-1 py-2">
          <label className="text-xs font-semibold text-muted-foreground mb-1.5 flex items-center justify-between">
            <span className="flex items-center gap-1">
              <Bot className="w-3.5 h-3.5 text-primary" />
              接入的 Eden 智能体
            </span>
            <span className="text-[11px] text-muted-foreground/80">默认推荐：Eden</span>
          </label>
          <div className="relative">
            <select
              value={selectedAgentId}
              disabled={loading || switchingAgent}
              onChange={(e) => handleSwitchAgent(e.target.value)}
              className="w-full h-10 px-3 pr-8 rounded-xl bg-accent/40 border border-border/60 text-foreground text-xs font-medium focus:outline-none focus:ring-1 focus:ring-[#07C160] transition-all appearance-none cursor-pointer"
            >
              {agents.map((ag) => (
                <option key={ag.id} value={ag.id}>
                  {ag.name || ag.id} {ag.name?.toLowerCase() === "eden" ? "（默认旗舰 AI）" : ""}
                </option>
              ))}
              {agents.length === 0 && <option value="eden">Eden（默认旗舰 AI）</option>}
            </select>
            <ChevronDown className="w-4 h-4 text-muted-foreground absolute right-3 top-3 pointer-events-none" />
          </div>
        </div>

        {error && (
          <div className="mx-1 p-2.5 rounded-lg bg-destructive/10 border border-destructive/20 text-xs text-destructive text-center">
            {error}
          </div>
        )}

        {/* 核心状态呈现区 */}
        <div className="flex flex-col items-center justify-center py-2">
          {/* CASE 1: 已连接并已配对成功 */}
          {status?.connected && status?.paired ? (
            <div className="w-full flex flex-col items-center justify-center p-5 rounded-2xl bg-emerald-500/5 border border-emerald-500/20 space-y-4 animate-in fade-in zoom-in duration-200">
              <div className="w-14 h-14 rounded-full bg-emerald-500/20 text-emerald-500 flex items-center justify-center shadow-inner">
                <CheckCircle2 className="w-8 h-8" />
              </div>
              <div className="text-center space-y-1">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/15 text-emerald-600">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  已连接 · 随时待命
                </div>
                <h4 className="font-bold text-sm text-foreground pt-1">
                  当前绑定智能体：{status.target_agent?.name || "Eden"}
                </h4>
                <p className="text-xs text-muted-foreground max-w-xs mx-auto">
                  微信私信接收的消息将实时交由电脑端 Eden AI 思考并回复。
                </p>
              </div>

              <div className="w-full pt-2 flex items-center justify-center gap-3">
                <button
                  onClick={handleDisconnect}
                  disabled={loading}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg text-destructive hover:bg-destructive/10 transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  断开微信连接
                </button>
              </div>
            </div>
          ) : status?.connected && !status?.paired ? (
            /* CASE 2: 已扫码授权，等待私信配对指令 */
            <div className="w-full flex flex-col items-center justify-center p-4 rounded-2xl bg-amber-500/5 border border-amber-500/20 space-y-3.5">
              <div className="text-center space-y-1">
                <span className="inline-block px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/15 text-amber-600">
                  最后一步：私信发送配对指令
                </span>
                <p className="text-xs text-muted-foreground">
                  在手机微信中打开刚才授权的机器人私信窗口，发送下方指令完成所有者绑定：
                </p>
              </div>

              <div className="w-full max-w-sm flex items-center justify-between px-3.5 py-2.5 rounded-xl bg-card border border-border shadow-sm">
                <code className="text-sm font-mono font-bold text-primary select-all">
                  /pair {status.pairing_code}
                </code>
                <button
                  onClick={handleCopyPairCommand}
                  className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded-lg bg-primary text-primary-foreground hover:opacity-90 transition-opacity shadow-sm"
                >
                  {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                  {copied ? "已复制" : "复制"}
                </button>
              </div>

              <div className="w-full p-2.5 rounded-xl bg-accent/40 text-[11px] text-muted-foreground space-y-1">
                <p>1. 打开刚才手机扫码弹出的微信机器人私信窗口；</p>
                <p>2. 将配对指令直接发送给机器人；</p>
                <p>3. 收到机器人的确认回复后，此弹窗将自动完成配对。</p>
              </div>
            </div>
          ) : (
            /* CASE 3: 未连接，展示微信授权二维码 */
            <div className="flex flex-col items-center justify-center space-y-3">
              {loading || !qrData ? (
                <div className="w-[190px] h-[190px] rounded-2xl border border-border/60 bg-accent/20 flex flex-col items-center justify-center space-y-2">
                  <Loader2 className="w-6 h-6 animate-spin text-[#07C160]" />
                  <span className="text-xs text-muted-foreground">正在获取微信授权二维码…</span>
                </div>
              ) : qrStatus === "expired" ? (
                <div className="w-[190px] h-[190px] rounded-2xl border border-border/60 bg-accent/20 flex flex-col items-center justify-center space-y-2.5 p-4 text-center">
                  <span className="text-xs text-muted-foreground">二维码已过期</span>
                  <button
                    onClick={() => startQRLogin()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-xl bg-[#07C160] text-white hover:bg-[#07C160]/90 transition-all shadow-sm"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    刷新二维码
                  </button>
                </div>
              ) : (
                <div className="p-3 bg-white rounded-2xl shadow-md border border-border/40 relative group">
                  <QRCodeSVG value={qrData.qrcode_img_content} size={180} level="M" />
                  {qrStatus === "scaned" && (
                    <div className="absolute inset-0 bg-white/95 rounded-2xl flex flex-col items-center justify-center p-3 text-center space-y-1.5 animate-in fade-in duration-200">
                      <CheckCircle2 className="w-8 h-8 text-[#07C160]" />
                      <p className="text-xs font-bold text-foreground">已成功扫码</p>
                      <p className="text-[11px] text-muted-foreground">请在手机微信上点击确认授权</p>
                    </div>
                  )}
                </div>
              )}

              <div className="text-center space-y-1">
                <p className="text-xs font-medium text-foreground">
                  {qrStatus === "scaned"
                    ? "已扫码，请在手机端确认授权"
                    : "使用微信「扫一扫」授权 AI 接入"}
                </p>
                <p className="text-[11px] text-muted-foreground">
                  使用官方微信 iLink AI Bot 通道，安全合规、无封号风险
                </p>
              </div>

              {!loading && qrData && qrStatus !== "expired" && (
                <button
                  onClick={() => startQRLogin()}
                  className="text-[11px] text-muted-foreground hover:text-foreground inline-flex items-center gap-1 transition-colors pt-1"
                >
                  <RefreshCw className="w-3 h-3" />
                  刷新二维码
                </button>
              )}
            </div>
          )}
        </div>

        {/* 底部运行提示 */}
        <div className="pt-2 border-t border-border/40 flex items-start gap-2 text-[11px] text-muted-foreground/80">
          <Info className="w-3.5 h-3.5 shrink-0 text-muted-foreground mt-0.5" />
          <span>
            提示：微信交互时电脑端 Eden 需保持运行并联网，所有私信对话均在本地 AI 运行时中完成。
          </span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
