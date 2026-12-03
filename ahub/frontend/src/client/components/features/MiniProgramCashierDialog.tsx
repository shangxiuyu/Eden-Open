import { useState } from "react";
import {
  Coins,
  ShieldCheck,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Sparkles,
  PlusCircle,
  X,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { walletAPI } from "@/services/api";
import { useWalletStore } from "@/store/walletStore";

export interface MiniProgramOrderDetails {
  orderId: string;
  appId: string;
  title: string;
  description?: string;
  amount: number;
  outTradeNo: string;
  extra?: Record<string, any>;
}

interface MiniProgramCashierDialogProps {
  open: boolean;
  order: MiniProgramOrderDetails | null;
  appName?: string;
  appIcon?: string;
  payerBalance: number | null;
  busy: boolean;
  error?: string;
  onConfirm: () => void;
  onCancel: () => void;
  onBalanceUpdated?: (newBalance: number) => void;
}

export function MiniProgramCashierDialog({
  open,
  order,
  appName,
  appIcon,
  payerBalance,
  busy,
  error,
  onConfirm,
  onCancel,
  onBalanceUpdated,
}: MiniProgramCashierDialogProps) {
  const [showQuickRecharge, setShowQuickRecharge] = useState(false);
  const [recharging, setRecharging] = useState(false);
  const [rechargeErr, setRechargeErr] = useState("");

  if (!order) return null;

  const currentBalance = payerBalance ?? 0;
  const isBalanceSufficient = currentBalance >= order.amount;
  const deficit = Math.max(0, order.amount - currentBalance);

  const handleQuickRecharge = async (amount: number) => {
    setRecharging(true);
    setRechargeErr("");
    try {
      // 本机账本的模拟充值：这是小程序内部结算的快捷补足，不是真钱支付
      const res = await walletAPI.localGrant(amount);
      if (res && typeof res.balance === "number") {
        useWalletStore.getState().setBalance(res.balance);
        onBalanceUpdated?.(res.balance);
        setShowQuickRecharge(false);
      }
    } catch (e: any) {
      setRechargeErr(e.message || "充值失败");
    } finally {
      setRecharging(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(nextOpen: boolean) => !nextOpen && !busy && onCancel()}>
      <DialogContent className="sm:max-w-[440px] p-0 overflow-hidden border border-border/80 bg-card shadow-2xl rounded-2xl">
        {/* Top Gradient Glow Accent */}
        <div className="absolute top-0 inset-x-0 h-1.5 bg-gradient-to-r from-amber-500/80 via-primary to-accent" />

        <div className="p-6">
          {/* Header with Verified Badge */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              {appIcon ? (
                <img
                  src={appIcon}
                  alt={appName || order.appId}
                  className="size-8 rounded-lg object-contain bg-background p-1 border border-border/60 shadow-sm"
                />
              ) : (
                <div className="size-8 rounded-lg bg-primary/10 flex items-center justify-center text-primary font-bold text-sm border border-primary/20">
                  {(appName || order.appId).slice(0, 1).toUpperCase()}
                </div>
              )}
              <div>
                <DialogTitle className="text-sm font-bold text-foreground line-clamp-1 flex items-center gap-1.5">
                  <span>{appName || order.appId}</span>
                  <ShieldCheck className="size-3.5 text-emerald-500" />
                </DialogTitle>
                <div className="text-[11px] text-muted-foreground flex items-center gap-1">
                  <span>Eden 安全收银台</span>
                  <span>·</span>
                  <span className="font-mono text-[10px] opacity-75">{order.orderId.slice(0, 14)}...</span>
                </div>
              </div>
            </div>
            <button
              onClick={onCancel}
              disabled={busy}
              className="rounded-full p-1 text-muted-foreground hover:bg-muted/60 transition-colors disabled:opacity-50"
            >
              <X className="size-4" />
            </button>
          </div>

          {/* Center Amount Showcase */}
          <div className="mt-6 flex flex-col items-center justify-center p-5 rounded-xl bg-background/60 border border-border/50 text-center relative overflow-hidden">
            <div className="absolute -top-12 -left-12 size-32 rounded-full bg-primary/10 blur-2xl pointer-events-none" />
            <div className="absolute -bottom-12 -right-12 size-32 rounded-full bg-amber-500/10 blur-2xl pointer-events-none" />

            <div className="text-xs font-medium text-muted-foreground mb-1 flex items-center gap-1">
              <Sparkles className="size-3.5 text-amber-500" />
              <span>{order.title}</span>
            </div>

            <div className="flex items-baseline gap-1.5 my-1">
              <span className="text-4xl font-extrabold tracking-tight text-foreground tabular-nums">
                {order.amount.toLocaleString()}
              </span>
              <span className="text-sm font-semibold text-primary">Token</span>
            </div>

            {order.description && (
              <p className="text-[11px] text-muted-foreground/80 mt-1 max-w-[280px] line-clamp-2">
                {order.description}
              </p>
            )}
          </div>

          {/* Balance & Wallet Status Bar */}
          <div className="mt-4 p-3 rounded-lg border border-border/60 bg-muted/30 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <div className="size-7 rounded-md bg-amber-500/10 flex items-center justify-center text-amber-600 dark:text-amber-400">
                <Coins className="size-4" />
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">当前 Token 钱包余额</div>
                <div className="text-xs font-semibold text-foreground tabular-nums flex items-center gap-1.5">
                  <span>{currentBalance.toLocaleString()} Token</span>
                  {!isBalanceSufficient && (
                    <span className="text-[10px] font-normal text-rose-500">(缺 {deficit} Token)</span>
                  )}
                </div>
              </div>
            </div>

            {!isBalanceSufficient ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowQuickRecharge(true)}
                className="h-7 text-xs px-2.5 border-amber-500/40 text-amber-600 dark:text-amber-400 hover:bg-amber-500/10"
              >
                <PlusCircle className="mr-1 size-3.5" />
                充值
              </Button>
            ) : (
              <div className="flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">
                <CheckCircle2 className="size-3.5" />
                <span>余额充足</span>
              </div>
            )}
          </div>

          {/* Quick Recharge Selector (Toggled when balance insufficient) */}
          {showQuickRecharge && (
            <div className="mt-3 p-3 rounded-lg border border-amber-500/30 bg-amber-500/5 space-y-2 animate-in fade-in slide-in-from-top-1">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-foreground flex items-center gap-1">
                  <PlusCircle className="size-3 text-amber-500" />
                  快捷补足充值
                </span>
                <button
                  onClick={() => setShowQuickRecharge(false)}
                  className="text-[10px] text-muted-foreground hover:underline"
                >
                  收起
                </button>
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                {[Math.max(100, Math.ceil(deficit / 100) * 100), 500, 1000].map((amt) => (
                  <Button
                    key={amt}
                    variant="outline"
                    size="sm"
                    disabled={recharging}
                    onClick={() => handleQuickRecharge(amt)}
                    className="h-8 text-xs font-semibold tabular-nums hover:border-primary"
                  >
                    +{amt} Token
                  </Button>
                ))}
              </div>
              {rechargeErr && (
                <div className="text-[10px] text-rose-500">{rechargeErr}</div>
              )}
            </div>
          )}

          {/* Error Message if payment failed */}
          {error && (
            <div className="mt-3 p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 text-xs flex items-center gap-1.5">
              <AlertCircle className="size-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* Actions */}
          <div className="mt-6 flex items-center gap-3">
            <Button
              variant="outline"
              disabled={busy}
              onClick={onCancel}
              className="flex-1 rounded-xl h-10 border-border/80 text-xs font-medium"
            >
              取消
            </Button>

            {!isBalanceSufficient ? (
              <Button
                onClick={() => setShowQuickRecharge(true)}
                className="flex-1 rounded-xl h-10 bg-amber-500 hover:bg-amber-600 text-white font-bold text-xs shadow-lg shadow-amber-500/20"
              >
                <PlusCircle className="mr-1.5 size-4" />
                余额不足，去充值
              </Button>
            ) : (
              <Button
                disabled={busy}
                onClick={onConfirm}
                className="flex-1 rounded-xl h-10 bg-primary hover:bg-primary/90 text-primary-foreground font-bold text-xs shadow-lg shadow-primary/20 transition-transform active:scale-[0.98]"
              >
                {busy ? (
                  <>
                    <Loader2 className="mr-1.5 size-4 animate-spin" />
                    正在安全清算...
                  </>
                ) : (
                  <>
                    <ShieldCheck className="mr-1.5 size-4" />
                    确认支付 {order.amount} Token
                  </>
                )}
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
