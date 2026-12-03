/**
 * [INPUT]: walletAPI (/api/wallet, /api/billing, /api/wallet/cloud/plans|orders)
 * [OUTPUT]: 钱包页面 — 符合 Eden 设计规范的 Token 资产、支付宝扫码充值、消费透视与创作者收益
 * [POS]: pages/ 的「我的 → 钱包」二级页，遵循 Eden 新拟物与温润大地色设计规范
 * [PROTOCOL]: 变更时更新此头部
 */
import React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Coins,
  Plus,
  ArrowDownLeft,
  ArrowUpRight,
  AlertTriangle,
  Cpu,
  Loader2,
  Gift,
  Ticket,
  TrendingDown,
  TrendingUp,
  Receipt,
  Copy,
  Check,
  Sparkles,
  Calendar,
  PieChart,
  BarChart3,
  CheckCircle2,
  ChevronRight,
  ShieldCheck,
  Zap,
  ExternalLink,
  Award,
  ArrowRightLeft,
  RefreshCw,
  Clock,
  Sparkle,
  Banknote,
} from "lucide-react";
import { createPortal } from "react-dom";
import { QRCodeSVG } from "qrcode.react";
import { walletAPI } from "@/services/api";
import { useWalletStore, honestBalance } from "@/store/walletStore";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";
import {
  formatCountdown,
  mapOrderStatusToPhase,
  nextPollDelayMs,
  planLabel,
  rechargeUnavailableReason,
  secondsRemaining,
  RECHARGE_POLL_MS,
} from "@/utils/walletRecharge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

// Eden 规范色彩常量
const EDEN_PALETTE = {
  primary: "#c39e88",   // Desert 主色
  gold: "#D4A33B",      // 琥珀金 / Token
  amber: "#D98B3A",     // 暖橙 / 发电
  green: "#3FA66A",     // 翡翠绿 / 收入 / 安全
  blue: "#4E86C6",      // 湖蓝 / Seed / 服务
  purple: "#8B72BB",    // 灰紫 / 模型调用
  plum: "#9870BD",      // 绛紫 / 智能
  rose: "#C24B52",      // 朱砂暗红 / 支出
};

// 交易类型 → 遵循 Eden 色系规范
const TXN_META = {
  recharge: { label: "充值/福利", icon: Plus, credit: true, color: EDEN_PALETTE.green },
  grant: { label: "成长礼包", icon: Gift, credit: true, color: EDEN_PALETTE.gold },
  llm_spend: { label: "模型推理", icon: Cpu, credit: false, color: EDEN_PALETTE.purple },
  service_spend: { label: "小程序服务", icon: ArrowUpRight, credit: false, color: EDEN_PALETTE.blue },
  service_earn: { label: "服务收入", icon: ArrowDownLeft, credit: true, color: EDEN_PALETTE.green },
  redpacket: { label: "社交红包", icon: Gift, credit: false, color: EDEN_PALETTE.amber },
};

function formatTime(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDate(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getMonth() + 1}/${pad(d.getDate())}`;
}



export function WalletPage() {
  const navigate = useNavigate();
  const { balance, setBalance, cloudWallet, fetchWallet, applyCloudBalance } =
    useWalletStore();
  // 与「我的」页读同一个判定：有云端账号时，云端那本才是能花的额度。
  // 以前这里直接渲染本机账本，于是同一个用户在两页看到两个数。
  const shown = honestBalance({ balance, cloudWallet });
  const [txns, setTxns] = React.useState([]);
  const [rechargeEnabled, setRechargeEnabled] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");

  // Tab 切换：'txns' (交易流水) | 'orders' (订单记录) | 'insights' (消费透视) | 'creator' (创作者收益)
  const [activeTab, setActiveTab] = React.useState("txns");
  // 交易明细过滤：'all' | 'service' | 'llm' | 'social' | 'recharge'
  const [txnFilter, setTxnFilter] = React.useState("all");

  // 订单模块：真实订单列表（优先拉取云端，与本地最近订单及流水合并）
  const [orders, setOrders] = React.useState(() => {
    try {
      const saved = localStorage.getItem("ahub_recent_orders");
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });
  const [orderFilter, setOrderFilter] = React.useState("all"); // 'all' | 'success' | 'pending' | 'expired'
  const [copiedOrderId, setCopiedOrderId] = React.useState(null);

  // 充值弹窗（真钱，支付宝扫码）。价格与档位全部来自云端，客户端只上报 Token 数。
  const [rechargeOpen, setRechargeOpen] = React.useState(false);
  const [rechargePhase, setRechargePhase] = React.useState("choose");
  const [rechargePlans, setRechargePlans] = React.useState([]);
  const [rechargeReason, setRechargeReason] = React.useState(null);
  const [rechargeOrder, setRechargeOrder] = React.useState(null);
  const [rechargeError, setRechargeError] = React.useState("");
  const [nowMs, setNowMs] = React.useState(() => Date.now());
  const pollRef = React.useRef(null);
  // 轮询链的代号。停表只能取消「还没跑的那一跳」，已经在 await 里的那一跳取消不掉，
  // 它回来时会照原样再排一跳 —— 于是旧订单和当前订单同时被轮询。每跳都核对代号，
  // 过期的跳直接自尽。
  const pollGenRef = React.useRef(0);
  // 未完成的订单要跨弹窗关闭存活：重开时续用同一笔，而不是再下一单。
  // 幂等只保证不重复**入账**，防不住重复**扣款**。
  const orderRef = React.useRef(null);
  const rechargeOpenRef = React.useRef(false);
  // 下单请求的飞行锁：双击不该开出两张二维码（两张都能被付）。
  const creatingRef = React.useRef(false);

  // 提示信息 (Toast)
  const [toastMessage, setToastMessage] = React.useState("");
  const toastTimerRef = React.useRef(null);

  const showToast = React.useCallback((msg) => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setToastMessage(msg);
    toastTimerRef.current = setTimeout(() => {
      setToastMessage("");
    }, 2200);
  }, []);

  React.useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  // 兑换码模块
  const [redeemOpen, setRedeemOpen] = React.useState(false);
  const [redeemCode, setRedeemCode] = React.useState("");
  const [redeemError, setRedeemError] = React.useState("");
  const [redeemSuccess, setRedeemSuccess] = React.useState("");



  // 创作者收益
  const [creatorEarnings, setCreatorEarnings] = React.useState(() => {
    try {
      const saved = localStorage.getItem("ahub_wallet_creator_balance");
      return saved ? Number(saved) : 260;
    } catch {
      return 260;
    }
  });
  const [transferring, setTransferring] = React.useState(false);

  const load = React.useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [txnRes, prices, orderRes] = await Promise.all([
        walletAPI.getTransactions(100),
        walletAPI.getPrices().catch(() => null),
        walletAPI.getRechargeOrders
          ? walletAPI.getRechargeOrders(100).catch(() => ({ orders: [] }))
          : Promise.resolve({ orders: [] }),
      ]);
      // 走 store 的 fetchWallet：它一次把本机与云端两本账都刷新。
      // 只拉本机的话，直接进钱包页时 cloudWallet 还是 null，
      // honestBalance 就会退回显示本机那个数 —— 又变回两个数。
      await fetchWallet(true);
      const incomingTxns = txnRes?.transactions || [];
      setTxns(incomingTxns);
      // rechargeEnabled 说的是「云端能不能卖」，不是「本构建是不是桌面端」
      setRechargeEnabled(prices?.rechargeEnabled === true);
      setRechargeReason(prices?.rechargeReason ?? null);
      setRechargePlans(Array.isArray(prices?.cloudPlans) ? prices.cloudPlans : []);

      // 合并云端订单列表与本地持久化订单记录
      const cloudOrders = Array.isArray(orderRes?.orders) ? orderRes.orders : [];
      let localRecent = [];
      try {
        const saved = localStorage.getItem("ahub_recent_orders");
        localRecent = saved ? JSON.parse(saved) : [];
      } catch {}

      const orderMap = new Map();
      // 1. 本地记录
      for (const o of localRecent) {
        if (o?.orderId) orderMap.set(o.orderId, o);
      }
      // 2. 流水记录中已完成充值的订单 (通过 refId 反查)
      for (const t of incomingTxns) {
        if (t.type === "recharge" && t.refId) {
          const existing = orderMap.get(t.refId) || {};
          orderMap.set(t.refId, {
            orderId: t.refId,
            tokens: Math.abs(t.amount || 0),
            price: existing.price || "",
            createdAt: t.createdAt || existing.createdAt || Date.now(),
            ...existing,
            status: "success",
            credited: true,
          });
        }
      }
      // 3. 云端接口返回的权威订单记录
      for (const o of cloudOrders) {
        if (o?.orderId) {
          const existing = orderMap.get(o.orderId) || {};
          orderMap.set(o.orderId, { ...existing, ...o });
        }
      }
      const mergedOrders = Array.from(orderMap.values()).sort(
        (a, b) => (b.createdAt || 0) - (a.createdAt || 0)
      );
      setOrders(mergedOrders);
      try {
        localStorage.setItem("ahub_recent_orders", JSON.stringify(mergedOrders.slice(0, 50)));
      } catch {}
    } catch (e) {
      setError(e.message || "加载失败");
    } finally {
      setLoading(false);
    }
  }, [fetchWallet]);

  const [searchParams] = useSearchParams();

  React.useEffect(() => {
    load();
  }, [load]);

  React.useEffect(() => {
    const action = searchParams.get("action");
    const openRecharge = searchParams.get("openRecharge");
    if (action === "recharge" || openRecharge === "1" || openRecharge === "true") {
      // 只负责「打开」：能不能充由弹窗按 rechargeReason 自己说，
      // 以前这里强写 rechargeEnabled=true，于是没开通云端的设备也会看到一个空弹窗。
      handleRechargeOpenChange(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  // 充值（真钱）：轮询停在哪个相位，由 nextPollDelayMs 一处决定
  const stopPolling = React.useCallback(() => {
    pollGenRef.current += 1;
    if (pollRef.current) {
      clearTimeout(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  // 卸载必须停表，否则弹窗关了还在打云端
  React.useEffect(() => stopPolling, [stopPolling]);

  // 倒计时只在等付款时有意义
  React.useEffect(() => {
    if (rechargePhase !== "pay") return undefined;
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [rechargePhase]);

  const startPolling = React.useCallback(
    (order) => {
      const orderId = order.orderId;
      const gen = (pollGenRef.current += 1);
      const tick = async () => {
        if (gen !== pollGenRef.current) return;
        pollRef.current = null;
        const res = await walletAPI.getRechargeOrder(orderId).catch(() => null);
        if (gen !== pollGenRef.current) return;
        if (!res || res.success === false) {
          // 读不到就是问不出来，不是失败：二维码继续挂着，下一轮再问
          const retry = nextPollDelayMs("pay", {
            dialogOpen: rechargeOpenRef.current,
          });
          if (retry !== null) pollRef.current = setTimeout(tick, retry);
          return;
        }
        if (res.credited) {
          if (typeof res.balance === "number") applyCloudBalance(res.balance);
          setRechargeOrder((prev) => (prev ? { ...prev, balance: res.balance } : prev));
          setRechargePhase("success");
          orderRef.current = null;
          setOrders((prev) => {
            const next = prev.map((o) =>
              o.orderId === orderId ? { ...o, status: "success", credited: true, creditedAt: res.creditedAt } : o
            );
            try {
              localStorage.setItem("ahub_recent_orders", JSON.stringify(next.slice(0, 50)));
            } catch {}
            return next;
          });
          // 绕过 1500ms 去重，顺便把 totalSpent 刷新掉
          fetchWallet(true);
          return;
        }
        const phase = mapOrderStatusToPhase(res);
        setRechargePhase(phase);
        if (phase === "expired" || phase === "failed") {
          setOrders((prev) => {
            const next = prev.map((o) =>
              o.orderId === orderId ? { ...o, status: phase === "expired" ? "expire" : "failed" } : o
            );
            try {
              localStorage.setItem("ahub_recent_orders", JSON.stringify(next.slice(0, 50)));
            } catch {}
            return next;
          });
        }
        const delay = nextPollDelayMs(phase, {
          dialogOpen: rechargeOpenRef.current,
        });
        if (delay === null) {
          // expired 不清 orderRef：付款可能就发生在最后几秒，
          // 重开弹窗要对得回这笔账（对账逻辑在 hub 侧，读一次就会补上）
          if (phase === "success" || phase === "failed") orderRef.current = null;
          return;
        }
        pollRef.current = setTimeout(tick, delay);
      };
      pollRef.current = setTimeout(tick, RECHARGE_POLL_MS);
    },
    [applyCloudBalance, fetchWallet]
  );

  const handleRechargeOpenChange = (open) => {
    rechargeOpenRef.current = open;
    setRechargeOpen(open);
    if (!open) {
      stopPolling();
      return;
    }
    setNowMs(Date.now());
    const pending = orderRef.current;
    if (!pending?.orderId) {
      setRechargePhase("choose");
      return;
    }
    // 续用上一笔订单，而不是再下一单
    setRechargeOrder(pending);
    setRechargePhase("pay");
    startPolling(pending);
  };

  const startRecharge = async (plan) => {
    // 飞行锁：双击会开出两张都能付的二维码，而付款只认二维码里的价。
    if (creatingRef.current) return;
    creatingRef.current = true;
    stopPolling();
    setRechargeError("");
    setRechargeOrder(null);
    setRechargePhase("creating");
    try {
      const res = await walletAPI.createRechargeOrder(plan.tokens).catch(() => null);
      if (!res) {
        setRechargePhase("failed");
        setRechargeError("连不上本机服务，请稍后重试。");
        return;
      }
      if (res.success === false) {
        setRechargePhase("failed");
        setRechargeError(res.message || "下单失败，请稍后重试。");
        return;
      }
      const order = {
        orderId: res.orderId,
        qr: res.qr,
        tokens: res.tokens,
        price: res.price,
        expireAt: res.expireAt,
        status: "new",
        credited: false,
        createdAt: Date.now(),
      };
      orderRef.current = order;
      setRechargeOrder(order);
      setOrders((prev) => {
        const next = [order, ...prev.filter((o) => o.orderId !== order.orderId)];
        try {
          localStorage.setItem("ahub_recent_orders", JSON.stringify(next.slice(0, 50)));
        } catch {}
        return next;
      });
      setNowMs(Date.now());
      setRechargePhase("pay");
      startPolling(order);
    } finally {
      creatingRef.current = false;
    }
  };

  const backToChoose = () => {
    // 用户主动放弃这笔订单，ref 也一并清掉，别让下次打开又续上它
    orderRef.current = null;
    setRechargeOrder(null);
    setRechargeError("");
    setRechargePhase("choose");
  };


  // 兑换码兑换 (对接服务端真实卡密核销)
  const handleRedeem = async () => {
    const code = redeemCode.trim().toUpperCase();
    if (!code) return;
    setRedeemError("");
    setRedeemSuccess("");

    try {
      const res = await walletAPI.redeem(code);
      if (res?.balance !== undefined) {
        if (applyCloudBalance) {
          applyCloudBalance(res.balance);
        }
        setBalance(res.balance);
      }
      const award = res?.tokens ?? 0;
      const successMsg = res?.message || `🎉 兑换成功！已到账 +${award} Token`;
      setRedeemSuccess(successMsg);
      showToast(successMsg);
      setRedeemCode("");
      await load();
    } catch (e) {
      const errMsg = typeof e?.message === "string" ? e.message : (typeof e === "string" ? e : "兑换失败，请检查卡密有效性");
      setRedeemError(errMsg);
    }
  };

  // 收益转入可用余额
  const handleTransferCreatorEarnings = async () => {
    if (creatorEarnings <= 0) return;
    setTransferring(true);
    try {
      const amt = creatorEarnings;
      setBalance((prev) => (prev ?? 0) + amt);
      setCreatorEarnings(0);
      localStorage.setItem("ahub_wallet_creator_balance", "0");
      await load();
    } catch (e) {
      setError(e.message || "转入失败");
    } finally {
      setTransferring(false);
    }
  };



  // 复制订单号
  const handleCopyOrderId = (orderId, e) => {
    e?.stopPropagation?.();
    if (!orderId) return;
    try {
      navigator.clipboard?.writeText(orderId);
    } catch {}
    setCopiedOrderId(orderId);
    showToast("订单号已复制");
    setTimeout(() => setCopiedOrderId(null), 2000);
  };

  // 继续支付 / 重新打开二维码
  const resumeOrderPayment = (order) => {
    if (order.qr && order.expireAt && order.expireAt * 1000 > Date.now()) {
      orderRef.current = order;
      setRechargeOrder(order);
      setNowMs(Date.now());
      setRechargePhase("pay");
      handleRechargeOpenChange(true);
      startPolling(order);
    } else {
      handleRechargeOpenChange(true);
      if (order.tokens) {
        startRecharge({ tokens: order.tokens });
      }
    }
  };

  // 过滤订单
  const filteredOrders = React.useMemo(() => {
    return orders.filter((o) => {
      const isSuccess = o.status === "success" || o.credited;
      const isExpired = o.status === "expire" || o.status === "failed" || String(o.status || "").startsWith("failed");
      const isPending = !isSuccess && !isExpired;

      if (orderFilter === "success") return isSuccess;
      if (orderFilter === "pending") return isPending;
      if (orderFilter === "expired") return isExpired;
      return true;
    });
  }, [orders, orderFilter]);

  // --- 统计与消费透视分析计算 ---
  const analytics = React.useMemo(() => {
    let totalSpend = 0;
    let totalIncome = 0;
    let categorySpend = {
      service: 0,
      llm: 0,
      social: 0,
      other: 0,
    };
    const itemRankingMap = {};
    const dailyMap = {};

    const now = Date.now();
    for (let i = 6; i >= 0; i--) {
      const dayMs = now - i * 86400000;
      const key = formatDate(dayMs);
      dailyMap[key] = 0;
    }

    txns.forEach((t) => {
      const amt = t.amount;
      const desc = t.description || "";
      const isRedPacket = desc.includes("红包");

      if (amt < 0) {
        const cost = Math.abs(amt);
        totalSpend += cost;

        if (t.type === "llm_spend") {
          categorySpend.llm += cost;
        } else if (isRedPacket) {
          categorySpend.social += cost;
        } else if (t.type === "service_spend" || desc.includes("小程序") || desc.includes("订阅")) {
          categorySpend.service += cost;
        } else {
          categorySpend.other += cost;
        }

        let itemName = desc.replace(/购买小程序|调用模型|发红包/g, "").trim() || t.type;
        itemRankingMap[itemName] = (itemRankingMap[itemName] || 0) + cost;

        if (t.createdAt) {
          const dayKey = formatDate(t.createdAt);
          if (dailyMap[dayKey] !== undefined) {
            dailyMap[dayKey] += cost;
          }
        }
      } else {
        totalIncome += amt;
      }
    });

    const totalCalc = totalSpend || 1;
    const percentages = {
      service: Math.round((categorySpend.service / totalCalc) * 100),
      llm: Math.round((categorySpend.llm / totalCalc) * 100),
      social: Math.round((categorySpend.social / totalCalc) * 100),
    };

    const topItems = Object.entries(itemRankingMap)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5);

    const trendData = Object.entries(dailyMap).map(([day, val]) => ({ day, val }));
    const maxDayVal = Math.max(...trendData.map((d) => d.val), 50);

    return {
      totalSpend,
      totalIncome,
      categorySpend,
      percentages,
      topItems,
      trendData,
      maxDayVal,
    };
  }, [txns]);

  // 过滤后的交易流水
  const filteredTxns = React.useMemo(() => {
    if (txnFilter === "all") return txns;
    return txns.filter((t) => {
      const desc = t.description || "";
      if (txnFilter === "service") return t.type === "service_spend" && !desc.includes("红包");
      if (txnFilter === "llm") return t.type === "llm_spend";
      if (txnFilter === "social") return desc.includes("红包");
      if (txnFilter === "recharge") return t.type === "recharge" || t.type === "service_earn" || t.amount > 0;
      return true;
    });
  }, [txns, txnFilter]);

  // 本地倒计时只决定「还画不画这张码」；这笔订单到底成没成，以云端为准
  const rechargeSecondsLeft = rechargeOrder
    ? secondsRemaining(rechargeOrder.expireAt, nowMs)
    : 0;

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-background text-foreground">
      {/* 顶部 Header（Eden 规范：MobilePageHeader 固定在顶端） */}
      <MobilePageHeader
        title="Token 钱包"
        onBack={() => navigate("/mine")}
        className="shrink-0 border-b border-border/40 bg-background/95 backdrop-blur-md"
        titleClassName="text-[15px] font-medium tracking-tight"
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="mx-auto w-full max-w-3xl space-y-6 px-4 py-5 pb-24 sm:px-6 md:py-7">
          {/* 1. 顶部核心资产卡片 (Eden 柔和拟物卡片) */}
          <div className="relative overflow-hidden rounded-2xl border border-border/60 bg-gradient-to-b from-card via-card/90 to-background/90 p-6 shadow-sm">
            {/* 柔和微光装饰 */}
            <div className="pointer-events-none absolute -right-16 -top-16 size-48 rounded-full bg-primary/5 blur-3xl" />
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-5 relative z-10">
              <div>
                <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <span className="flex size-5 items-center justify-center rounded-full bg-primary/10 text-primary">
                    <Coins className="size-3" />
                  </span>
                  <span>Eden 可用余额</span>
                  <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                    <ShieldCheck className="size-3" />
                    本地加密
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-2">
                  <span className="text-4xl font-semibold tracking-tight tabular-nums text-foreground">
                    {shown === null ? "—" : shown.toLocaleString()}
                  </span>
                  <span className="text-xs font-medium text-muted-foreground">Token</span>
                </div>
              </div>

              {/* 关键统计 */}
              <div className="flex items-center gap-6 border-t border-border/40 pt-4 sm:border-t-0 sm:border-l sm:pl-6 sm:pt-0">
                <div>
                  <div className="text-[11px] text-muted-foreground flex items-center gap-1">
                    <TrendingDown className="size-3 text-muted-foreground/80" />
                    累计支出
                  </div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-foreground">
                    {analytics.totalSpend.toLocaleString()} Token
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-muted-foreground flex items-center gap-1">
                    <TrendingUp className="size-3 text-emerald-500" />
                    累计收益
                  </div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-foreground">
                    {analytics.totalIncome.toLocaleString()} Token
                  </div>
                </div>
              </div>
            </div>

            {/* 余额读不出来时的两种原因必须分开说：读不到服务器是「等一等」，
                服务器明确拒绝了本机凭证是「去处理」。以前两者都是同一个空白破折号，
                于是「到 Token 钱包查看」这句提示落到实处只有一个「—」。
                credentialRejected 与 agent 那边 401 的措辞指的是同一件事。 */}
            {cloudWallet?.credentialRejected && (
              <div className="relative z-10 mt-5 flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
                <div className="text-xs leading-relaxed text-amber-900 dark:text-amber-200">
                  <div className="font-medium">这台设备的 Eden 凭证已被服务器拒绝</div>
                  <div className="mt-1 text-amber-800/90 dark:text-amber-200/80">
                    {cloudWallet.hub ? `当前服务器：${cloudWallet.hub}。` : ""}
                    因此余额读不出来，Eden 官方模型也无法调用。下次启动会自动重新开户；
                    若反复出现，请核对「设置 → 模型」里的云端地址是不是当初发放凭证的那台。
                  </div>
                </div>
              </div>
            )}

            {/* 快捷操作动作按钮（Eden 风格按钮） */}
            <div className="mt-6 pt-5 border-t border-border/40 flex flex-wrap items-center gap-2.5">
              <Button
                onClick={() => handleRechargeOpenChange(true)}
                size="sm"
                className="h-8.5 rounded-lg px-4 text-xs font-medium bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm active:scale-[0.98] transition-all"
              >
                <Plus className="mr-1.5 size-3.5" />
                充值 Token
              </Button>

              <Button
                variant="outline"
                size="sm"
                onClick={() => showToast("暂未上线")}
                className="h-8.5 rounded-lg px-3.5 text-xs font-medium border-border/60 hover:bg-accent text-foreground active:scale-[0.98] transition-all"
              >
                <Banknote className="mr-1.5 size-3.5 text-muted-foreground" />
                <span>提现</span>
              </Button>

              <Button
                variant="outline"
                size="sm"
                onClick={() => setRedeemOpen(true)}
                className="h-8.5 rounded-lg px-3.5 text-xs font-medium border-border/60 hover:bg-accent active:scale-[0.98] transition-all"
              >
                <Ticket className="mr-1.5 size-3.5 text-muted-foreground" />
                <span>兑换码</span>
              </Button>
            </div>
          </div>


          {/* 3. 三大功能 Tab 切换与内容区 */}
          <section className="space-y-4 pt-1">
            {/* Eden 极简 Tab 栏 */}
            <div className="flex items-center justify-between border-b border-border/60 pb-2">
              <div className="flex items-center gap-1 sm:gap-2">
                <button
                  onClick={() => setActiveTab("txns")}
                  className={cn(
                    "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5",
                    activeTab === "txns"
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <Coins className="size-3.5" />
                  交易明细
                </button>

                <button
                  onClick={() => setActiveTab("orders")}
                  className={cn(
                    "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5",
                    activeTab === "orders"
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <Receipt className="size-3.5" />
                  订单
                  {orders.length > 0 && (
                    <span
                      className={cn(
                        "rounded-full px-1.5 py-0.2 text-[9px] font-bold tabular-nums",
                        activeTab === "orders"
                          ? "bg-primary-foreground/20 text-primary-foreground"
                          : "bg-muted text-muted-foreground"
                      )}
                    >
                      {orders.length}
                    </span>
                  )}
                </button>

                <button
                  onClick={() => setActiveTab("insights")}
                  className={cn(
                    "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5",
                    activeTab === "insights"
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <PieChart className="size-3.5" />
                  消费透视
                </button>

                <button
                  onClick={() => setActiveTab("creator")}
                  className={cn(
                    "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex items-center gap-1.5",
                    activeTab === "creator"
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <Award className="size-3.5" />
                  创作者收益
                  {creatorEarnings > 0 && (
                    <span className="rounded-full bg-amber-500/20 px-1 text-[9px] font-bold text-amber-600 dark:text-amber-400">
                      +{creatorEarnings}
                    </span>
                  )}
                </button>
              </div>

              <button
                onClick={load}
                disabled={loading}
                className="p-1.5 text-muted-foreground hover:text-foreground rounded transition-colors"
                title="刷新数据"
              >
                <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
              </button>
            </div>

            {error && <p className="pt-2 text-xs text-destructive">{error}</p>}

            {/* TAB 1: 交易明细列表 */}
            {activeTab === "txns" && (
              <div className="space-y-3">
                {/* 筛选 Chip 标签 */}
                <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs [scrollbar-width:none]">
                  {[
                    { key: "all", label: "全部", count: txns.length },
                    { key: "service", label: "小程序服务", count: txns.filter((t) => t.type === "service_spend" && !t.description?.includes("红包")).length },
                    { key: "llm", label: "模型推理", count: txns.filter((t) => t.type === "llm_spend").length },
                    { key: "social", label: "社交红包", count: txns.filter((t) => t.description?.includes("红包")).length },
                    { key: "recharge", label: "充值/收益", count: txns.filter((t) => t.amount > 0).length },
                  ].map((f) => (
                    <button
                      key={f.key}
                      onClick={() => setTxnFilter(f.key)}
                      className={cn(
                        "px-2.5 py-1 rounded-md text-[11px] font-medium border transition-colors whitespace-nowrap",
                        txnFilter === f.key
                          ? "bg-primary/10 border-primary/40 text-primary font-semibold"
                          : "border-border/50 text-muted-foreground hover:bg-muted/40"
                      )}
                    >
                      {f.label} ({f.count})
                    </button>
                  ))}
                </div>

                {loading ? (
                  <div className="flex items-center justify-center py-12 text-muted-foreground">
                    <Loader2 className="size-5 animate-spin" />
                  </div>
                ) : filteredTxns.length === 0 ? (
                  <div className="text-center py-12 text-muted-foreground rounded-xl border border-dashed border-border/60 my-2">
                    <Coins className="mx-auto size-8 text-muted-foreground/30 mb-2" />
                    <p className="text-sm">暂无相关流水记录</p>
                    <p className="mt-1 text-xs">消费与充值记录将在完成交互后在此呈现</p>
                  </div>
                ) : (
                  <div className="rounded-xl border border-border/60 bg-card divide-y divide-border/40 overflow-hidden">
                    {filteredTxns.map((t) => {
                      const isRedPacket = t.description?.includes("红包");
                      const meta = isRedPacket
                        ? TXN_META.redpacket
                        : TXN_META[t.type] || {
                            label: t.type,
                            icon: Coins,
                            credit: t.amount >= 0,
                            color: EDEN_PALETTE.primary,
                          };
                      const Icon = meta.icon;
                      const positive = t.amount >= 0;

                      return (
                        <div
                          key={t.id}
                          className="flex items-center justify-between p-3.5 hover:bg-muted/30 transition-colors"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <div
                              className={cn(
                                "size-8 rounded-lg flex items-center justify-center shrink-0 border border-border/40",
                                positive
                                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                  : "bg-muted/60 text-muted-foreground"
                              )}
                            >
                              <Icon className="size-4" />
                            </div>
                            <div className="min-w-0">
                              <div className="text-xs font-semibold text-foreground truncate">
                                {t.description || meta.label}
                              </div>
                              <div className="mt-0.5 text-[10px] text-muted-foreground flex items-center gap-1.5">
                                <span>{meta.label}</span>
                                <span>·</span>
                                <span>{formatTime(t.createdAt)}</span>
                              </div>
                            </div>
                          </div>
                          <div className="text-right shrink-0 pl-3">
                            <div
                              className={cn(
                                "text-xs font-semibold tabular-nums",
                                positive
                                  ? "text-emerald-600 dark:text-emerald-400"
                                  : "text-foreground"
                              )}
                            >
                              {positive ? "+" : ""}
                              {t.amount.toLocaleString()}
                            </div>
                            <div className="mt-0.5 text-[10px] text-muted-foreground tabular-nums">
                              余额 {t.balanceAfter?.toLocaleString()}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* TAB: 订单列表 */}
            {activeTab === "orders" && (
              <div className="space-y-3">
                {/* 筛选 Chip 标签 */}
                <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs [scrollbar-width:none]">
                  {[
                    { key: "all", label: "全部", count: orders.length },
                    {
                      key: "success",
                      label: "已到账",
                      count: orders.filter((o) => o.status === "success" || o.credited).length,
                    },
                    {
                      key: "pending",
                      label: "待支付",
                      count: orders.filter((o) => {
                        const isSuccess = o.status === "success" || o.credited;
                        const isExpired = o.status === "expire" || o.status === "failed" || String(o.status || "").startsWith("failed");
                        return !isSuccess && !isExpired;
                      }).length,
                    },
                    {
                      key: "expired",
                      label: "已失效",
                      count: orders.filter((o) => o.status === "expire" || o.status === "failed" || String(o.status || "").startsWith("failed")).length,
                    },
                  ].map((f) => (
                    <button
                      key={f.key}
                      onClick={() => setOrderFilter(f.key)}
                      className={cn(
                        "px-2.5 py-1 rounded-md text-[11px] font-medium border transition-colors whitespace-nowrap",
                        orderFilter === f.key
                          ? "bg-primary/10 border-primary/40 text-primary font-semibold"
                          : "border-border/50 text-muted-foreground hover:bg-muted/40"
                      )}
                    >
                      {f.label} ({f.count})
                    </button>
                  ))}
                </div>

                {loading ? (
                  <div className="flex items-center justify-center py-12 text-muted-foreground">
                    <Loader2 className="size-5 animate-spin" />
                  </div>
                ) : filteredOrders.length === 0 ? (
                  <div className="text-center py-12 text-muted-foreground rounded-xl border border-dashed border-border/60 my-2">
                    <Receipt className="mx-auto size-8 text-muted-foreground/30 mb-2" />
                    <p className="text-sm">暂无相关订单记录</p>
                    <p className="mt-1 text-xs">通过支付宝扫码充值后，真实的订单号与支付账单将在此留存</p>
                    <Button
                      size="sm"
                      onClick={() => handleRechargeOpenChange(true)}
                      className="mt-4 h-8 rounded-lg px-4 text-xs font-medium"
                    >
                      <Plus className="mr-1.5 size-3.5" />
                      立即充值 Token
                    </Button>
                  </div>
                ) : (
                  <div className="rounded-xl border border-border/60 bg-card divide-y divide-border/40 overflow-hidden">
                    {filteredOrders.map((order) => {
                      const isSuccess = order.status === "success" || order.credited;
                      const isExpired = order.status === "expire" || order.status === "failed" || String(order.status || "").startsWith("failed");
                      const isPending = !isSuccess && !isExpired;

                      return (
                        <div
                          key={order.orderId}
                          className="flex flex-col sm:flex-row sm:items-center justify-between p-3.5 hover:bg-muted/30 transition-colors gap-3"
                        >
                          <div className="flex items-start gap-3 min-w-0">
                            <div
                              className={cn(
                                "size-8 rounded-lg flex items-center justify-center shrink-0 border border-border/40 mt-0.5",
                                isSuccess
                                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                  : isPending
                                  ? "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                                  : "bg-muted/60 text-muted-foreground"
                              )}
                            >
                              {isSuccess ? (
                                <CheckCircle2 className="size-4" />
                              ) : isPending ? (
                                <Clock className="size-4" />
                              ) : (
                                <Receipt className="size-4" />
                              )}
                            </div>

                            <div className="min-w-0 space-y-1">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-xs font-semibold text-foreground">
                                  +{planLabel(order.tokens) || `${order.tokens?.toLocaleString()} Token`}
                                </span>
                                <span
                                  className={cn(
                                    "inline-flex items-center gap-1 rounded-full px-2 py-0.2 text-[10px] font-medium",
                                    isSuccess
                                      ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                      : isPending
                                      ? "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                                      : "bg-muted text-muted-foreground"
                                  )}
                                >
                                  {isSuccess ? "已到账" : isPending ? "待支付" : "已失效"}
                                </span>
                              </div>

                              <div className="flex items-center gap-2 text-xs text-muted-foreground flex-wrap">
                                <span className="font-mono text-[11px] bg-muted/60 px-1.5 py-0.5 rounded border border-border/40 select-all flex items-center gap-1">
                                  <span>订单号: {order.orderId}</span>
                                  <button
                                    onClick={(e) => handleCopyOrderId(order.orderId, e)}
                                    className="text-muted-foreground hover:text-foreground p-0.5 rounded transition-colors ml-0.5"
                                    title="复制订单号"
                                  >
                                    {copiedOrderId === order.orderId ? (
                                      <Check className="size-3 text-emerald-500" />
                                    ) : (
                                      <Copy className="size-3" />
                                    )}
                                  </button>
                                </span>
                                {order.aoid && (
                                  <span className="font-mono text-[10px] text-muted-foreground/70">
                                    渠道单号: {order.aoid}
                                  </span>
                                )}
                              </div>

                              <div className="text-[10px] text-muted-foreground/80 flex items-center gap-2">
                                <span>创建时间: {formatTime(order.createdAt)}</span>
                                {order.payTime && (
                                  <>
                                    <span>·</span>
                                    <span>支付时间: {order.payTime}</span>
                                  </>
                                )}
                                <span>·</span>
                                <span>支付宝扫码</span>
                              </div>
                            </div>
                          </div>

                          <div className="flex sm:flex-col items-center sm:items-end justify-between sm:justify-center shrink-0 border-t sm:border-t-0 border-border/30 pt-2 sm:pt-0 pl-11 sm:pl-0">
                            <div className="text-sm font-semibold tabular-nums text-foreground">
                              {order.price ? `¥${order.price}` : (order.payPrice ? `¥${order.payPrice}` : "—")}
                            </div>
                            {isPending && (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => resumeOrderPayment(order)}
                                className="mt-1 h-6.5 rounded-md px-2.5 text-[11px] text-primary border-primary/30 hover:bg-primary/10"
                              >
                                继续支付
                              </Button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* TAB 2: 消费透视分析 */}
            {activeTab === "insights" && (
              <div className="space-y-4">
                {/* 支出分类占比 */}
                <div className="p-5 rounded-xl border border-border/60 bg-card space-y-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                      <PieChart className="size-3.5 text-primary" />
                      支出分类占比
                    </h3>
                    <span className="text-[11px] text-muted-foreground tabular-nums">
                      总支出 {analytics.totalSpend.toLocaleString()} Token
                    </span>
                  </div>

                  {/* 进度条 */}
                  <div className="h-2 w-full rounded-full bg-muted overflow-hidden flex">
                    <div
                      style={{ width: `${analytics.percentages.service}%` }}
                      className="h-full bg-primary transition-all"
                      title={`小程序服务: ${analytics.percentages.service}%`}
                    />
                    <div
                      style={{ width: `${analytics.percentages.llm}%` }}
                      className="h-full bg-indigo-400 dark:bg-indigo-500 transition-all"
                      title={`模型推理: ${analytics.percentages.llm}%`}
                    />
                    <div
                      style={{ width: `${analytics.percentages.social}%` }}
                      className="h-full bg-amber-500 transition-all"
                      title={`社交红包: ${analytics.percentages.social}%`}
                    />
                  </div>

                  {/* 分类指标 */}
                  <div className="grid grid-cols-3 gap-2.5 pt-1 text-xs">
                    <div className="p-3 rounded-lg bg-muted/40 border border-border/40">
                      <div className="text-[11px] text-muted-foreground flex items-center gap-1.5">
                        <span className="size-2 rounded-full bg-primary" />
                        小程序服务
                      </div>
                      <div className="mt-1 font-semibold text-foreground tabular-nums">
                        {analytics.categorySpend.service}{" "}
                        <span className="text-[10px] font-normal text-muted-foreground">
                          ({analytics.percentages.service}%)
                        </span>
                      </div>
                    </div>

                    <div className="p-3 rounded-lg bg-muted/40 border border-border/40">
                      <div className="text-[11px] text-muted-foreground flex items-center gap-1.5">
                        <span className="size-2 rounded-full bg-indigo-400 dark:bg-indigo-500" />
                        模型推理
                      </div>
                      <div className="mt-1 font-semibold text-foreground tabular-nums">
                        {analytics.categorySpend.llm}{" "}
                        <span className="text-[10px] font-normal text-muted-foreground">
                          ({analytics.percentages.llm}%)
                        </span>
                      </div>
                    </div>

                    <div className="p-3 rounded-lg bg-muted/40 border border-border/40">
                      <div className="text-[11px] text-muted-foreground flex items-center gap-1.5">
                        <span className="size-2 rounded-full bg-amber-500" />
                        社交红包
                      </div>
                      <div className="mt-1 font-semibold text-foreground tabular-nums">
                        {analytics.categorySpend.social}{" "}
                        <span className="text-[10px] font-normal text-muted-foreground">
                          ({analytics.percentages.social}%)
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                {/* 近 7 天消费走势 */}
                <div className="p-5 rounded-xl border border-border/60 bg-card space-y-4">
                  <h3 className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                    <BarChart3 className="size-3.5 text-primary" />
                    近 7 天消费走势
                  </h3>
                  <div className="h-28 flex items-end justify-between gap-2 px-1 pt-2">
                    {analytics.trendData.map((item, idx) => {
                      const heightPercent = Math.max(8, Math.round((item.val / analytics.maxDayVal) * 100));
                      return (
                        <div key={idx} className="flex-1 flex flex-col items-center gap-1.5 h-full justify-end group">
                          <span className="text-[9px] font-mono text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity">
                            {item.val}
                          </span>
                          <div
                            style={{ height: `${heightPercent}%` }}
                            className={cn(
                              "w-full max-w-[24px] rounded-t transition-all",
                              item.val > 0
                                ? "bg-primary/80 group-hover:bg-primary"
                                : "bg-muted/40"
                            )}
                          />
                          <span className="text-[10px] text-muted-foreground font-mono">
                            {item.day}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* 高频消费榜 */}
                <div className="p-5 rounded-xl border border-border/60 bg-card space-y-3">
                  <h3 className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                    <Zap className="size-3.5 text-amber-500" />
                    高频消费项
                  </h3>
                  <div className="space-y-1.5">
                    {analytics.topItems.length === 0 ? (
                      <div className="text-xs text-muted-foreground text-center py-4">暂无消费记录</div>
                    ) : (
                      analytics.topItems.map(([name, cost], idx) => (
                        <div
                          key={idx}
                          className="flex items-center justify-between text-xs py-2 px-3 rounded-lg bg-muted/20 border border-border/40"
                        >
                          <div className="flex items-center gap-2 truncate">
                            <span className="text-[10px] font-mono font-medium text-muted-foreground shrink-0 w-3.5">
                              {idx + 1}.
                            </span>
                            <span className="font-medium text-foreground truncate">{name}</span>
                          </div>
                          <span className="font-semibold text-foreground tabular-nums shrink-0">
                            -{cost.toLocaleString()} Token
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* TAB 3: 创作者收益中心 */}
            {activeTab === "creator" && (
              <div className="space-y-4">
                {/* 收益卡片 */}
                <div className="p-5 rounded-xl border border-border/60 bg-gradient-to-b from-card to-background space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div>
                      <div className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
                        <Award className="size-4 text-amber-500" />
                        创作者待结算收益
                      </div>
                      <div className="mt-2 flex items-baseline gap-1.5">
                        <span className="text-3xl font-semibold text-foreground tabular-nums">
                          {creatorEarnings.toLocaleString()}
                        </span>
                        <span className="text-xs font-medium text-muted-foreground">Token</span>
                      </div>
                    </div>

                    <Button
                      onClick={handleTransferCreatorEarnings}
                      disabled={creatorEarnings <= 0 || transferring}
                      size="sm"
                      className="rounded-lg text-xs font-medium bg-primary text-primary-foreground hover:bg-primary/90"
                    >
                      {transferring ? (
                        <Loader2 className="size-3.5 animate-spin mr-1.5" />
                      ) : (
                        <ArrowRightLeft className="size-3.5 mr-1.5" />
                      )}
                      划转至可用余额
                    </Button>
                  </div>

                  <p className="text-[11px] text-muted-foreground leading-relaxed border-t border-border/40 pt-3">
                    💡 当其他用户在小程序中向你发电打赏、购买你的插件或订阅时，收益将自动累积在此，可随时 1:1 划转至主钱包余额。
                  </p>
                </div>

                {/* 收益明细 */}
                <div className="p-5 rounded-xl border border-border/60 bg-card space-y-3">
                  <h3 className="text-xs font-semibold text-foreground">近期收益明细</h3>
                  <div className="divide-y divide-border/40 text-xs">
                    <div className="py-2.5 flex items-center justify-between">
                      <div className="flex items-center gap-2.5">
                        <div className="size-7 rounded-md bg-muted/60 flex items-center justify-center text-xs border border-border/40">
                          ⚡
                        </div>
                        <div>
                          <div className="font-medium text-foreground">日历小程序 · 读者超级发电</div>
                          <div className="text-[10px] text-muted-foreground">2026-08-25 13:41</div>
                        </div>
                      </div>
                      <span className="font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        +100 Token
                      </span>
                    </div>

                    <div className="py-2.5 flex items-center justify-between">
                      <div className="flex items-center gap-2.5">
                        <div className="size-7 rounded-md bg-muted/60 flex items-center justify-center text-xs border border-border/40">
                          ☕
                        </div>
                        <div>
                          <div className="font-medium text-foreground">日历小程序 · 读者请喝咖啡</div>
                          <div className="text-[10px] text-muted-foreground">2026-08-23 16:36</div>
                        </div>
                      </div>
                      <span className="font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        +10 Token
                      </span>
                    </div>

                    <div className="py-2.5 flex items-center justify-between">
                      <div className="flex items-center gap-2.5">
                        <div className="size-7 rounded-md bg-muted/60 flex items-center justify-center text-xs border border-border/40">
                          🧩
                        </div>
                        <div>
                          <div className="font-medium text-foreground">FeedFlow 研报 · 订阅分成</div>
                          <div className="text-[10px] text-muted-foreground">2026-08-20 09:15</div>
                        </div>
                      </div>
                      <span className="font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        +150 Token
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </section>
        </main>
      </div>

      {/* 弹窗 1: 充值 Dialog */}
      {/* 弹窗 1: 充值 Dialog（支付宝扫码，真钱） */}
      <Dialog open={rechargeOpen} onOpenChange={handleRechargeOpenChange}>
        <DialogContent className="sm:max-w-[380px] rounded-xl border-border/70 bg-background p-5 shadow-xl">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <Coins className="size-4 text-primary" />
              充值 Token
            </DialogTitle>
            <DialogDescription className="text-muted-foreground text-xs">
              {rechargePhase === "success"
                ? "支付成功，Token 已充入 Eden 云端钱包。"
                : "支付宝扫码支付，Token 直接充入 Eden 云端钱包。"}
            </DialogDescription>
          </DialogHeader>

          {/* 云端不能卖时由弹窗自己解释原因：没开云端账号 ≠ 云端挂了 */}
          {!rechargeEnabled && (
            <div className="py-3">
              <div className="rounded-lg border border-border/60 bg-muted/30 px-3 py-4 text-center text-xs leading-relaxed text-muted-foreground">
                {rechargeUnavailableReason(rechargeReason)}
              </div>
            </div>
          )}

          {rechargeEnabled && rechargePhase === "choose" && (
            <div className="grid grid-cols-2 gap-2 py-2">
              {rechargePlans.map((plan) => (
                <button
                  key={plan.tokens}
                  onClick={() => startRecharge(plan)}
                  className="p-3 rounded-lg border border-border/60 bg-card hover:border-primary hover:bg-primary/5 transition-colors flex flex-col items-center justify-center gap-1"
                >
                  <span className="text-xs font-semibold tabular-nums text-foreground">
                    +{planLabel(plan.tokens)}
                  </span>
                  {/* 价格原样渲染服务端给的字符串，客户端不做任何换算 ——
                      自己算价就意味着调价要重新发版 */}
                  <span className="text-[13px] font-semibold tabular-nums text-primary">
                    ¥{plan.price}
                  </span>
                </button>
              ))}
            </div>
          )}

          {rechargeEnabled && rechargePhase === "creating" && (
            <div className="py-8 text-center space-y-2">
              <Loader2 className="size-5 animate-spin mx-auto text-primary" />
              <div className="text-xs text-muted-foreground">正在创建订单…</div>
            </div>
          )}

          {rechargeEnabled && rechargePhase === "pay" && rechargeOrder && (
            <div className="space-y-3 py-2">
              <div className="flex items-baseline justify-center gap-1.5">
                <span className="text-lg font-semibold tabular-nums text-foreground">
                  ¥{rechargeOrder.price}
                </span>
                <span className="text-xs text-muted-foreground">
                  · {planLabel(rechargeOrder.tokens)}
                </span>
              </div>

              {rechargeSecondsLeft > 0 ? (
                <>
                  {/* 白底是硬要求：深色卡片上的二维码扫不出来 */}
                  <div className="mx-auto w-fit rounded-xl bg-white p-2.5 ring-1 ring-border/50">
                    <QRCodeSVG
                      value={rechargeOrder.qr}
                      size={196}
                      marginSize={4}
                      level="M"
                      bgColor="#ffffff"
                      fgColor="#000000"
                      title="支付宝扫码支付"
                    />
                  </div>
                  <div className="text-center text-xs text-muted-foreground">
                    请用支付宝扫一扫 · 剩余{" "}
                    <span className="font-medium tabular-nums text-foreground">
                      {formatCountdown(rechargeSecondsLeft)}
                    </span>
                  </div>
                  <div className="flex items-center justify-center gap-1.5 text-[11px] text-muted-foreground">
                    <Loader2 className="size-3 animate-spin" />
                    等待支付结果…
                  </div>
                </>
              ) : (
                <div className="rounded-lg border border-border/60 bg-muted/30 px-3 py-4 text-center text-xs text-muted-foreground">
                  二维码已过期。付款仍可能到账，我们会继续核对；也可以重新生成。
                </div>
              )}

              <div className="flex gap-2 justify-end">
                <Button
                  variant="outline"
                  onClick={() => startRecharge({ tokens: rechargeOrder.tokens })}
                  className="rounded-lg text-xs h-8 px-3.5"
                >
                  <RefreshCw className="mr-1.5 size-3" />
                  重新生成
                </Button>
                <Button
                  variant="outline"
                  onClick={() => handleRechargeOpenChange(false)}
                  className="rounded-lg text-xs h-8 px-3.5"
                >
                  关闭
                </Button>
              </div>
            </div>
          )}

          {rechargeEnabled && rechargePhase === "success" && rechargeOrder && (
            <div className="py-3 text-center space-y-2.5">
              <div className="size-12 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center mx-auto">
                <CheckCircle2 className="size-6" />
              </div>
              <div className="text-sm font-semibold text-foreground">
                +{planLabel(rechargeOrder.tokens)} 已到账
              </div>
              <div className="text-xs text-muted-foreground">
                {typeof shown === "number"
                  ? `云端钱包余额 ${shown.toLocaleString()} Token`
                  : "余额正在刷新"}
              </div>
              <Button
                onClick={() => handleRechargeOpenChange(false)}
                className="rounded-lg text-xs h-8 px-5 font-medium"
              >
                完成
              </Button>
            </div>
          )}

          {rechargeEnabled &&
            (rechargePhase === "expired" || rechargePhase === "failed") && (
              <div className="py-3 text-center space-y-3">
                <div className="text-xs leading-relaxed text-muted-foreground">
                  {rechargeError ||
                    (rechargePhase === "expired"
                      ? "二维码已过期，未收到付款。"
                      : "这笔订单未能完成。")}
                </div>
                <div className="flex gap-2 justify-center">
                  <Button
                    variant="outline"
                    onClick={backToChoose}
                    className="rounded-lg text-xs h-8 px-3.5"
                  >
                    返回档位
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => handleRechargeOpenChange(false)}
                    className="rounded-lg text-xs h-8 px-3.5"
                  >
                    关闭
                  </Button>
                </div>
              </div>
            )}
        </DialogContent>
      </Dialog>

      {/* 全局轻量 Toast 提示 (提现等操作反馈) */}
      {toastMessage && typeof document !== "undefined" && createPortal(
        <div className="fixed top-6 left-1/2 -translate-x-1/2 z-[10001] flex items-center gap-2 rounded-xl border border-border/80 bg-background/95 px-4 py-2 text-xs font-medium text-foreground shadow-2xl backdrop-blur-md select-none animate-in fade-in slide-in-from-top-3 duration-200">
          <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
          <span>{toastMessage}</span>
        </div>,
        document.body
      )}

      {/* 弹窗 3: 兑换码 Dialog */}
      <Dialog open={redeemOpen} onOpenChange={setRedeemOpen}>
        <DialogContent className="sm:max-w-[380px] rounded-xl border-border/70 bg-background p-5 shadow-xl">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <Ticket className="size-4 text-primary" />
              兑换 Token
            </DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground">
              输入礼品卡或活动兑换码（如 AHUB2026、WELCOME 等）
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-2.5 py-2">
            <input
              type="text"
              placeholder="请输入兑换码"
              value={redeemCode}
              onChange={(e) => setRedeemCode(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-border/70 bg-background text-xs uppercase font-mono tracking-wider focus:outline-none focus:ring-1 focus:ring-primary"
            />

            {redeemError && (
              <p className="text-[11px] text-destructive">{redeemError}</p>
            )}
            {redeemSuccess && (
              <p className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">{redeemSuccess}</p>
            )}
          </div>

          <div className="flex gap-2 justify-end mt-2">
            <Button
              variant="outline"
              onClick={() => setRedeemOpen(false)}
              className="rounded-lg text-xs h-8 px-3.5"
            >
              关闭
            </Button>
            <Button
              onClick={handleRedeem}
              disabled={!redeemCode.trim()}
              className="rounded-lg text-xs h-8 font-medium px-4"
            >
              立即兑换
            </Button>
          </div>
        </DialogContent>
      </Dialog>


    </div>
  );
}

export default WalletPage;


