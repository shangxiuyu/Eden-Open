/**
 * Token 红包（仿微信红包，Eden 内为平台货币 Token）。
 *
 * 一期：仅用户端发红包。发送即从钱包扣 Token 入托管账户，红包作为一条特殊
 * 消息出现在聊天里，处于「待领取」状态。二期再实现 AI 抢红包（= 给该 LLM
 * 充值 Token）。本文件包含发红包弹窗 RedPacketComposer 与聊天气泡里的红包
 * 卡片 RedPacketCard。
 *
 * 红包类型：
 *  - lucky（拼手气）：填个数+总额，群里谁都能抢（二期）。
 *  - exclusive（专属）：选定群里某个成员（AI），单独发给他、只有他能领。
 */
import { useEffect, useState, useCallback } from "react";
import { Gift, X, Check, Sparkles, ChevronRight } from "lucide-react";
import { cn } from "~/lib/utils";
import { wsClient } from "~/utils/WebSocketClient";
import { useWalletStore } from "@/store/walletStore";
import { useAuthStore } from "@/store/authStore";
import { useEdenStore } from "@/store/useEdenStore";
import { groupsAPI } from "@/services/api/groups";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import {
  MODAL_LAYER_CLASS,
  NESTED_MODAL_LAYER_CLASS,
  ModalPortal,
} from "@/components/ui/ModalPortal";
import { AgentAvatar } from "@/components/common/AgentAvatar";

export interface RedPacketMember {
  id: string;
  name: string;
  avatar?: string;
}

export interface RedPacketInfo {
  id: string;
  senderId?: string;
  senderName?: string;
  totalAmount: number;
  count: number;
  remainingAmount: number;
  remainingCount: number;
  mode: "lucky" | "exclusive";
  greeting: string;
  status: "active" | "finished" | "refunded";
  recipientId?: string | null;
  recipientName?: string | null;
  claims?: { claimerId: string; claimerName?: string; amount: number; claimedAt?: number }[];
  luckiestId?: string | null;
  createdAt?: number;
}

const DEFAULT_GREETING = "恭喜发财，大吉大利";

/**
 * 发红包弹窗。isGroup 决定是否显示类型切换与成员选择；members 为群内 AI 成员。
 */
export function RedPacketComposer({
  sessionId,
  isGroup,
  members,
  onClose,
}: {
  sessionId: string;
  isGroup: boolean;
  members: RedPacketMember[];
  onClose: () => void;
}) {
  const [mode, setMode] = useState<"lucky" | "exclusive">("lucky");
  const [count, setCount] = useState<string>("1");
  const [amount, setAmount] = useState<string>("");
  const [greeting, setGreeting] = useState<string>("");
  const [recipientId, setRecipientId] = useState<string | null>(null);
  const [memberQuery, setMemberQuery] = useState("");
  const { balance, fetchWallet, mutateBalance } = useWalletStore();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchWallet(true);
  }, [fetchWallet]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!isGroup && members.length > 0 && !recipientId) {
      setRecipientId(members[0].id);
      setMode("exclusive");
    }
  }, [isGroup, members, recipientId]);

  const total = parseInt(amount, 10) || 0;
  const num = mode === "exclusive" ? 1 : isGroup ? parseInt(count, 10) || 0 : 1;
  const recipient = members.find((m) => m.id === recipientId) || null;
  // 群里 AI 多时（>5）展示搜索框，避免成员列表过长难找人。
  const showMemberSearch = members.length > 5;
  const q = memberQuery.trim();
  const filteredMembers = q
    ? members.filter((m) => fuzzyMatchFields([m.name, m.id], q))
    : members;

  const validate = (): string | null => {
    if (mode === "exclusive" && !recipientId && isGroup) return "请选择一位领取的成员";
    if (total <= 0) return "请输入红包金额";
    if (mode === "lucky" && isGroup && num <= 0) return "请输入红包个数";
    if (total < num) return "红包总额不能小于个数（每个至少 1 Token）";
    if (balance != null && total > balance) return `余额不足，当前 ${balance} Token`;
    return null;
  };

  const handleSend = () => {
    const err = validate();
    if (err) {
      setError(err);
      return;
    }
    const rpId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
    wsClient.sendRedPacket({
      id: rpId,
      sessionId,
      amount: total,
      count: num,
      mode,
      greeting: greeting.trim() || DEFAULT_GREETING,
      recipientId: mode === "exclusive" ? recipientId || undefined : undefined,
      recipientName: mode === "exclusive" ? recipient?.name : undefined,
    });
    mutateBalance(-total);

    // 云端好友单聊 (friend_dm_) 或多端群聊 (grp_)：同步推送到云端网关，确保好友即时收到并可拆红包
    if (sessionId.startsWith("friend_dm_") || sessionId.startsWith("grp_")) {
      const authUser = (useAuthStore as any)?.getState()?.user;
      const rpData: RedPacketInfo = {
        id: rpId,
        roomId: sessionId,
        senderId: authUser?.id || "WebUser",
        senderName: authUser?.name || authUser?.displayName || "我",
        totalAmount: total,
        count: num,
        remainingAmount: total,
        remainingCount: num,
        mode,
        greeting: greeting.trim() || DEFAULT_GREETING,
        status: "active",
        recipientId: mode === "exclusive" ? recipientId || undefined : undefined,
        recipientName: mode === "exclusive" ? recipient?.name : undefined,
        createdAt: Math.floor(Date.now() / 1000),
        claims: [],
      };
      groupsAPI.sendMessage(sessionId, greeting.trim() || DEFAULT_GREETING, {
        id: rpId,
        clientMsgId: rpId,
        extra: {
          redPacket: rpData,
        },
      }).catch((sendErr) => {
        console.error("[groupsAPI.sendMessage redPacket error]:", sendErr);
      });
    }

    onClose();
  };

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/50 backdrop-blur-sm p-4 animate-in fade-in duration-200`}
        onClick={onClose}
      >
      <div
        className="w-full max-w-sm rounded-3xl overflow-hidden shadow-2xl animate-in zoom-in-95 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 顶部红色头 */}
        <div className="relative bg-gradient-to-b from-[#f04b3f] to-[#e23b2e] px-6 pt-6 pb-8 text-center">
          <button
            onClick={onClose}
            className="absolute top-3 right-3 text-white/70 hover:text-white transition-colors"
          >
            <X size={18} />
          </button>
          <div className="mx-auto w-14 h-14 rounded-full bg-[#f9d77e] flex items-center justify-center shadow-inner">
            <Gift className="text-[#b3402f]" size={26} />
          </div>
          <div className="mt-3 text-[#f9e6b8] font-semibold tracking-wide">Token 红包</div>
        </div>

        {/* 表单 */}
        <div className="bg-card px-5 py-5 space-y-4">
          {isGroup && (
            <div className="flex gap-2">
              <button
                onClick={() => {
                  setMode("lucky");
                  setError(null);
                }}
                className={cn(
                  "flex-1 py-2 rounded-xl text-[13px] font-medium border transition-colors",
                  mode === "lucky"
                    ? "border-[#e23b2e] text-[#e23b2e] bg-[#e23b2e]/5"
                    : "border-border text-muted-foreground hover:border-foreground/30"
                )}
              >
                拼手气红包
              </button>
              <button
                onClick={() => {
                  setMode("exclusive");
                  setError(null);
                }}
                className={cn(
                  "flex-1 py-2 rounded-xl text-[13px] font-medium border transition-colors",
                  mode === "exclusive"
                    ? "border-[#e23b2e] text-[#e23b2e] bg-[#e23b2e]/5"
                    : "border-border text-muted-foreground hover:border-foreground/30"
                )}
              >
                专属红包
              </button>
            </div>
          )}

          {/* 专属红包：选择群成员 */}
          {mode === "exclusive" && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-sm text-foreground/80">发给</span>
                {members.length > 0 && (
                  <span className="text-[11px] text-muted-foreground">{members.length} 位成员</span>
                )}
              </div>
              {showMemberSearch && (
                <input
                  type="text"
                  value={memberQuery}
                  onChange={(e) => setMemberQuery(e.target.value)}
                  placeholder="搜索成员"
                  className="w-full bg-muted/40 rounded-lg px-3 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-[#e23b2e]/40"
                />
              )}
              {members.length === 0 ? (
                <div className="text-[12px] text-muted-foreground py-2">群里暂无可选成员</div>
              ) : filteredMembers.length === 0 ? (
                <div className="text-[12px] text-muted-foreground py-2">没有匹配的成员</div>
              ) : (
                <div className="max-h-52 overflow-y-auto -mx-1 px-1 space-y-1">
                  {filteredMembers.map((m) => {
                    const selected = m.id === recipientId;
                    return (
                      <button
                        key={m.id}
                        onClick={() => {
                          setRecipientId(m.id);
                          setError(null);
                        }}
                        className={cn(
                          "w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl border transition-colors text-left",
                          selected
                            ? "border-[#e23b2e] bg-[#e23b2e]/5"
                            : "border-transparent hover:bg-muted/50"
                        )}
                      >
                        <div className="w-8 h-8 rounded-full overflow-hidden flex items-center justify-center bg-muted/60 flex-shrink-0">
                          <AgentAvatar
                            agentId={m.id}
                            avatar={m.avatar}
                            name={m.name}
                            size={32}
                            imageClassName="w-full h-full object-cover"
                            brandClassName="p-1"
                            textClassName="text-lg"
                          />
                        </div>
                        <span className="flex-1 text-sm truncate">{m.name}</span>
                        {selected && <Check size={16} className="text-[#e23b2e] flex-shrink-0" />}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* 拼手气红包：个数 */}
          {mode === "lucky" && isGroup && (
            <label className="flex items-center justify-between gap-3">
              <span className="text-sm text-foreground/80">红包个数</span>
              <input
                type="number"
                min={1}
                value={count}
                onChange={(e) => {
                  setCount(e.target.value);
                  setError(null);
                }}
                className="w-28 text-right bg-transparent border-b border-border focus:border-[#e23b2e] outline-none py-1 text-sm"
                placeholder="填写个数"
              />
            </label>
          )}

          <label className="flex items-center justify-between gap-3">
            <span className="text-sm text-foreground/80">
              {mode === "exclusive" ? "红包金额" : "总金额"}
            </span>
            <div className="flex items-center gap-1">
              <input
                type="number"
                min={1}
                value={amount}
                onChange={(e) => {
                  setAmount(e.target.value);
                  setError(null);
                }}
                className="w-28 text-right bg-transparent border-b border-border focus:border-[#e23b2e] outline-none py-1 text-lg font-semibold"
                placeholder="0"
              />
              <span className="text-xs text-muted-foreground">Token</span>
            </div>
          </label>

          <input
            type="text"
            value={greeting}
            onChange={(e) => setGreeting(e.target.value)}
            maxLength={30}
            className="w-full bg-muted/40 rounded-xl px-3 py-2 text-sm outline-none focus:ring-1 focus:ring-[#e23b2e]/40"
            placeholder={DEFAULT_GREETING}
          />

          {error && <div className="text-[12px] text-red-500 text-center">{error}</div>}

          <button
            onClick={handleSend}
            className="w-full py-3 rounded-xl bg-gradient-to-b from-[#f9d77e] to-[#f0c14b] text-[#8a3b14] font-bold tracking-wide shadow-md hover:opacity-95 active:scale-[0.99] transition-all"
          >
            塞进红包
          </button>

          <div className="text-center text-[11px] text-muted-foreground">
            {balance != null ? `钱包余额 ${balance} Token` : "　"}
          </div>
        </div>
      </div>
      </div>
    </ModalPortal>
  );
}

/**
 * 聊天气泡里的红包卡片。支持用户直接点击拆红包、查看领取详情、超时退还提示。
 */
export function RedPacketCard({
  redPacket,
  messageId,
  sessionId,
}: {
  redPacket: RedPacketInfo;
  messageId?: string;
  sessionId?: string;
}) {
  const [showDetail, setShowDetail] = useState(false);
  const [showOpenModal, setShowOpenModal] = useState(false);
  const currentUser = useAuthStore((state: any) => state.user);
  const currentUserId = currentUser?.id || "WebUser";

  const isExpired = redPacket.status === "refunded";
  const isFinished = redPacket.status === "finished" || redPacket.remainingCount <= 0;
  const myClaim = redPacket.claims?.find((c) => c.claimerId === currentUserId);
  const hasClaimed = Boolean(myClaim);
  const isSender = redPacket.senderId === currentUserId;
  const isExclusive = redPacket.mode === "exclusive";
  const isTargetRecipient = !isExclusive || redPacket.recipientId === currentUserId;
  const claimedCount = redPacket.count - redPacket.remainingCount;

  let subtitle = "领取 Token 红包";
  let opened = false;

  if (isExpired) {
    subtitle = "已满24小时已退回";
    opened = true;
  } else if (hasClaimed) {
    subtitle = `已领取 ${myClaim?.amount} Token`;
    opened = true;
  } else if (isFinished) {
    subtitle = isExclusive ? "已被领取" : "红包已领完";
    opened = true;
  } else if (isExclusive && !isTargetRecipient) {
    subtitle = `专属 @${redPacket.recipientName || "指定成员"}`;
    opened = true;
  } else if (claimedCount > 0) {
    subtitle = `已领 ${claimedCount}/${redPacket.count} 个`;
  }

  const activeSessionId = useEdenStore((state: any) => state.activeSessionId);
  const effectiveSessionId = sessionId || redPacket.roomId || (redPacket as any).sessionId || activeSessionId;

  const handleClick = () => {
    // 若已领过、已领完、已过期退回、专属非本人、或发包方看自己的单聊红包 -> 直接看详情
    if (isExpired || hasClaimed || isFinished || (isExclusive && !isTargetRecipient)) {
      setShowDetail(true);
      return;
    }
    if (isSender && isExclusive && redPacket.count === 1) {
      setShowDetail(true);
      return;
    }
    // 满足领取资格 -> 打开经典的微信拆红包弹窗
    setShowOpenModal(true);
  };

  return (
    <>
      <button
        type="button"
        onClick={handleClick}
        className={cn(
          "w-[230px] text-left rounded-2xl overflow-hidden shadow-sm transition-opacity hover:opacity-95 select-none",
          opened ? "opacity-75" : ""
        )}
      >
        <div className="flex items-center gap-3 px-4 py-3 bg-gradient-to-b from-[#f04b3f] to-[#e23b2e]">
          <div className="w-9 h-9 rounded-lg bg-[#f9d77e] flex items-center justify-center flex-shrink-0 shadow-inner">
            <Gift className="text-[#b3402f]" size={18} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[13px] text-white font-medium truncate">
              {redPacket.greeting || DEFAULT_GREETING}
            </div>
            <div className="text-[11px] text-[#f9e6b8] truncate font-normal">{subtitle}</div>
          </div>
        </div>
        <div className="flex items-center justify-between px-3 py-1.5 bg-[#c9362a] text-[10px] text-[#f9e6b8]">
          <span>{isExclusive ? "专属红包" : "Token 红包"}</span>
          {isExpired ? (
            <span className="text-white/80">已退回</span>
          ) : hasClaimed ? (
            <span className="text-[#f9d77e]">已领取</span>
          ) : null}
        </div>
      </button>

      {/* 沉浸式拆红包弹窗（金色「開」按钮） */}
      {showOpenModal && (
        <RedPacketOpenModal
          redPacket={redPacket}
          sessionId={effectiveSessionId}
          messageId={messageId}
          onClose={() => setShowOpenModal(false)}
          onViewDetail={() => {
            setShowOpenModal(false);
            setShowDetail(true);
          }}
        />
      )}

      {/* 领取明细详情弹窗 */}
      {showDetail && (
        <RedPacketDetailModal
          redPacket={redPacket}
          onClose={() => setShowDetail(false)}
        />
      )}
    </>
  );
}

/**
 * 经典微信大红封开红包弹窗
 */
function RedPacketOpenModal({
  redPacket,
  sessionId,
  messageId,
  onClose,
  onViewDetail,
}: {
  redPacket: RedPacketInfo;
  sessionId?: string;
  messageId?: string;
  onClose: () => void;
  onViewDetail: () => void;
}) {
  const [isOpening, setIsOpening] = useState(false);
  const [claimedResult, setClaimedResult] = useState<{ amount: number } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const mutateBalance = useWalletStore((s) => s.mutateBalance);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // 监听后端返回的领取结果
  useEffect(() => {
    const handleClaimed = (e: any) => {
      const detail = e.detail;
      if (detail && detail.redPacketId === redPacket.id) {
        setIsOpening(false);
        setClaimedResult({ amount: detail.amount });
      }
    };
    const handleError = (e: any) => {
      const detail = e.detail;
      if (detail && (detail.redPacketId === redPacket.id || !detail.redPacketId)) {
        setIsOpening(false);
        setErrorMsg(detail.error || "领取失败");
      }
    };
    window.addEventListener("ahub:red-packet-claimed", handleClaimed);
    window.addEventListener("ahub:claim-redpacket-error", handleError);
    return () => {
      window.removeEventListener("ahub:red-packet-claimed", handleClaimed);
      window.removeEventListener("ahub:claim-redpacket-error", handleError);
    };
  }, [redPacket.id]);

  const handleOpen = async () => {
    if (isOpening || claimedResult) return;
    setErrorMsg(null);
    setIsOpening(true);

    const targetSessionId =
      sessionId ||
      redPacket.roomId ||
      (redPacket as any).sessionId ||
      useEdenStore.getState()?.activeSessionId;

    if (!targetSessionId) {
      setErrorMsg("缺少会话ID");
      setIsOpening(false);
      return;
    }

    // 云端好友单聊与多端群聊：走云端中枢领取红包，确保跨设备即时到账与状态同步
    if (targetSessionId.startsWith("friend_dm_") || targetSessionId.startsWith("grp_")) {
      try {
        const res = await groupsAPI.claimRedPacket(targetSessionId, {
          messageId,
          redPacketId: redPacket.id,
        });
        if (res && res.success) {
          const finalAmount = Number(res.claimedAmount ?? (typeof res.amount === "number" ? res.amount : 1)) || 1;
          setClaimedResult({ amount: finalAmount });
          setIsOpening(false);
          mutateBalance(finalAmount);
          if (res.redPacket) {
            useEdenStore.getState().upsertMessage(targetSessionId, messageId || res.messageId, {
              redPacket: res.redPacket,
            } as any);
          }
          return;
        }
      } catch (claimErr: any) {
        setIsOpening(false);
        setErrorMsg(claimErr?.message || "领取红包失败，请稍后重试");
        return;
      }
    }

    // 本地单机环境走 WebSocket 协议
    wsClient.claimRedPacket({
      sessionId: targetSessionId,
      redPacketId: redPacket.id,
      messageId,
    });
  };

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200`}
        onClick={onClose}
      >
        <div
          className="relative w-72 sm:w-80 h-[430px] rounded-[32px] overflow-hidden bg-gradient-to-b from-[#e23b2e] via-[#d63226] to-[#b32318] shadow-2xl flex flex-col items-center animate-in zoom-in-95 duration-200 text-center select-none"
          onClick={(e) => e.stopPropagation()}
        >
          {/* 顶部关闭按钮 */}
          <button
            onClick={onClose}
            className="absolute top-4 right-4 text-white/60 hover:text-white transition-colors z-20"
          >
            <X size={20} />
          </button>

          {/* 弧形封盖装饰 */}
          <div className="absolute top-0 inset-x-0 h-48 bg-gradient-to-b from-[#f04b3f] to-[#e23b2e] rounded-b-[50%] shadow-md -z-0 pointer-events-none" />

          {/* 发包人信息 */}
          <div className="relative z-10 pt-8 px-4 flex flex-col items-center">
            <div className="w-14 h-14 rounded-full bg-[#f9d77e] border-2 border-[#fff3cf]/40 shadow-md flex items-center justify-center overflow-hidden">
              <Gift className="text-[#b3402f]" size={28} />
            </div>
            <div className="mt-2 text-[#f9e6b8] text-xs font-medium">
              {redPacket.senderName || "用户"} 发出的红包
            </div>
            <div className="mt-2 text-white font-semibold text-base px-3 tracking-wide">
              {redPacket.greeting || DEFAULT_GREETING}
            </div>
            {redPacket.mode === "exclusive" && (
              <div className="mt-1 text-[11px] text-[#f9d77e] bg-black/15 px-2 py-0.5 rounded-full">
                专属红包
              </div>
            )}
          </div>

          {/* 核心内容区：未拆開 vs 拆開成功 */}
          {!claimedResult ? (
            <div className="relative z-10 flex-1 flex flex-col items-center justify-center w-full mt-4">
              {errorMsg && (
                <div className="text-[12px] text-amber-200 bg-black/25 px-3 py-1 rounded-full mb-3 max-w-[85%] truncate">
                  {errorMsg}
                </div>
              )}
              {/* 金色「開」字大圆按钮 */}
              <button
                type="button"
                onClick={handleOpen}
                disabled={isOpening}
                className={cn(
                  "w-[86px] h-[86px] rounded-full bg-gradient-to-b from-[#ffe79a] via-[#f7cf65] to-[#e5ad35] text-[#8a3b14] font-bold text-3xl shadow-[0_8px_20px_rgba(0,0,0,0.35)] flex items-center justify-center transition-all cursor-pointer",
                  isOpening
                    ? "animate-[spin_0.8s_linear_infinite] opacity-90 cursor-wait"
                    : "hover:scale-105 active:scale-95 shadow-inner"
                )}
                style={{
                  textShadow: "0 1px 1px rgba(255,255,255,0.6)",
                }}
              >
                開
              </button>
              <div className="mt-5 text-[11px] text-white/60">
                {isOpening ? "正在拆红包..." : "点击「開」拆红包"}
              </div>
            </div>
          ) : (
            <div className="relative z-10 flex-1 flex flex-col items-center justify-center w-full px-6 animate-in fade-in zoom-in-95 duration-200">
              <div className="flex items-center gap-1 text-[#f9d77e] text-xs font-medium mb-1">
                <Sparkles size={14} />
                恭喜抢到
              </div>
              <div className="flex items-baseline justify-center text-white font-extrabold">
                <span className="text-5xl tracking-tight">
                  {typeof claimedResult === "object" && claimedResult !== null
                    ? (claimedResult as any).amount
                    : claimedResult}
                </span>
                <span className="ml-1.5 text-base text-[#f9e6b8] font-normal">Token</span>
              </div>
              <div className="mt-2 text-[12px] text-white/70">
                已存入您的个人钱包
              </div>

              <button
                type="button"
                onClick={onViewDetail}
                className="mt-6 flex items-center gap-1 text-xs text-[#f9d77e] hover:text-white transition-colors"
              >
                查看大家手气 <ChevronRight size={14} />
              </button>
            </div>
          )}

          {/* 底部查看明细入口 */}
          {!claimedResult && (
            <div className="relative z-10 pb-5">
              <button
                type="button"
                onClick={onViewDetail}
                className="flex items-center gap-0.5 text-[11px] text-[#f9d77e]/80 hover:text-[#f9d77e] transition-colors"
              >
                看看大家手气 <ChevronRight size={12} />
              </button>
            </div>
          )}
        </div>
      </div>
    </ModalPortal>
  );
}

function RedPacketDetailModal({
  redPacket,
  onClose,
}: {
  redPacket: RedPacketInfo;
  onClose: () => void;
}) {
  const isExclusive = redPacket.mode === "exclusive";
  const claims = redPacket.claims || [];
  const isRefunded = redPacket.status === "refunded";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${NESTED_MODAL_LAYER_CLASS} flex items-center justify-center bg-black/50 backdrop-blur-sm p-4 animate-in fade-in duration-200`}
        onClick={onClose}
      >
        <div
          className="w-full max-w-xs rounded-3xl overflow-hidden bg-gradient-to-b from-[#f04b3f] to-[#d8362a] shadow-2xl animate-in zoom-in-95 duration-200"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="relative px-6 pt-7 pb-6 text-center">
            <button
              onClick={onClose}
              className="absolute top-3 right-3 text-white/60 hover:text-white transition-colors"
            >
              <X size={18} />
            </button>
            <div className="mx-auto w-14 h-14 rounded-full bg-[#f9d77e] flex items-center justify-center shadow-inner">
              <Gift className="text-[#b3402f]" size={26} />
            </div>
            <div className="mt-3 text-[#f9e6b8] text-sm">
              {redPacket.senderName || "用户"} 的红包
            </div>
            <div className="mt-1 text-white font-medium">
              {redPacket.greeting || DEFAULT_GREETING}
            </div>
            <div className="mt-5 text-[#f9e6b8]">
              <span className="text-4xl font-bold text-white">{redPacket.totalAmount}</span>
              <span className="ml-1 text-sm">Token</span>
            </div>
            <div className="mt-1 text-[12px] text-white/70">
              {isExclusive
                ? `专属红包 · 给 ${redPacket.recipientName || "指定成员"}`
                : `共 ${redPacket.count} 个 · 拼手气红包`}
            </div>
            {isRefunded && (
              <div className="mt-2 text-[11px] text-amber-200 bg-black/20 px-2.5 py-0.5 rounded-full inline-block">
                已超过24小时，剩余未领取已退回发起人
              </div>
            )}
          </div>

          {/* 领取明细列表 */}
          <div className="bg-card px-5 py-4 max-h-60 overflow-y-auto">
            {claims.length === 0 ? (
              <div className="text-center text-[12px] text-muted-foreground py-3">
                {isRefunded ? "24小时无人领取，已全额退回" : "暂无人领取，快去拆开吧"}
              </div>
            ) : (
              <>
                <div className="text-[11px] text-muted-foreground mb-2 flex justify-between">
                  <span>已领取 {claims.length}/{redPacket.count} 个</span>
                  {isRefunded && <span className="text-amber-500">剩余已退回</span>}
                </div>
                <div className="space-y-2.5">
                  {claims.map((c) => {
                    const isLuckiest = !isExclusive && c.claimerId === redPacket.luckiestId;
                    return (
                      <div key={c.claimerId} className="flex items-center gap-2">
                        <span className="flex-1 text-sm truncate font-medium">
                          {c.claimerName || c.claimerId}
                          {isLuckiest && (
                            <span className="ml-1.5 text-[10px] text-[#e23b2e] align-middle font-normal">
                              👑 手气最佳
                            </span>
                          )}
                        </span>
                        <span className="text-sm font-semibold text-[#e23b2e]">{c.amount}</span>
                        <span className="text-[10px] text-muted-foreground">Token</span>
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </ModalPortal>
  );
}
