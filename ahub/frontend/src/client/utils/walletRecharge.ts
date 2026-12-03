/** The top-up dialog's state machine and formatting, kept out of the page.
 *
 *  WalletPage is over a thousand lines already; a payment flow with its own
 *  clock and stop conditions does not belong inside it, and as pure functions
 *  this half is testable without a DOM or a network.
 */

export type RechargePhase =
  | "choose" // picking a tier
  | "creating" // waiting on the hub to open a WeChat order
  | "pay" // QR on screen, polling
  | "success"
  | "expired"
  | "failed";

export interface CloudPlan {
  tokens: number;
  price: string;
}

/** What the hub reports for one order. */
export interface RechargeOrderStatus {
  status?: string;
  credited?: boolean;
}

/** How often to re-ask the hub while a QR is on screen.
 *
 *  2000ms, not the 350ms used elsewhere for agent status: an order lives up to
 *  30 minutes, and 350ms would be ~5000 upstream reads for one payment. The
 *  hub also reconciles against XorPay on read, so this poll is the only thing
 *  that recovers a lost callback — which is why it is not slower.
 */
export const RECHARGE_POLL_MS = 2000;

/** Map one hub reply onto what the payer sees.
 *
 *  `credited` (our ledger) beats `status` (XorPay's): a payment that XorPay
 *  accepted but we have not credited is not yet spendable, and telling the user
 *  otherwise would be a promise we have not kept. */
export function mapOrderStatusToPhase(order: RechargeOrderStatus): RechargePhase {
  if (order.credited) return "success";
  switch (order.status) {
    case "payed":
    case "success":
      // Paid upstream, credit in flight. Keep the QR up rather than showing an
      // error the payer cannot act on.
      return "pay";
    case "expire":
    case "not_exist":
      return "expired";
    case "review":
      // We quoted one price and the callback reported another, so the order is
      // parked for a human. It is not a dead end: crediting only ever consults
      // `credited_at`, so the next poll re-reads XorPay and credits this order at
      // the price we quoted. Showing "这笔订单未能完成" here would be a lie the
      // payer acts on -- keep the QR up and let `credited` decide.
      return "pay";
    default:
      if (order.status?.startsWith("failed:")) return "failed";
      // "new", anything unrecognised, and every status we cannot read: waiting.
      return "pay";
  }
}

function isTerminalPhase(phase: RechargePhase): boolean {
  return phase === "success" || phase === "expired" || phase === "failed";
}

/** Delay until the next poll, or null to stop.
 *
 *  Stopping is a decision rather than a side effect: a terminal phase cannot
 *  change any more, and a closed dialog has nobody to show it to. */
export function nextPollDelayMs(
  phase: RechargePhase,
  opts: { dialogOpen: boolean }
): number | null {
  if (!opts.dialogOpen) return null;
  if (isTerminalPhase(phase)) return null;
  return RECHARGE_POLL_MS;
}

/** 1000000 -> "100万 Token". Token counts are read in 万 here. */
export function planLabel(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return "—";
  if (tokens >= 10_000) {
    const wan = tokens / 10_000;
    return `${Number.isInteger(wan) ? wan : wan.toFixed(1)}万 Token`;
  }
  return `${tokens} Token`;
}

/** Seconds left on an order, floored at 0. `expireAt` is unix seconds. */
export function secondsRemaining(
  expireAt: number | undefined,
  nowMs: number
): number {
  if (!expireAt) return 0;
  return Math.max(0, Math.ceil(expireAt - nowMs / 1000));
}

export function formatCountdown(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Why the hub says recharge is unavailable, in words a payer can use.
 *
 *  Kept distinct on purpose: "not signed in to Eden Cloud" and "the hub is
 *  down" look identical to a user if both render as one sentence, and only one
 *  of them is something they can fix. */
export function rechargeUnavailableReason(reason?: string | null): string {
  switch (reason) {
    case "no_cloud_account":
      return "这台设备还没有 Eden 云端账号，登录后即可充值。";
    case "unconfigured":
      return "云端尚未开通支付通道，暂时无法充值。";
    case "unreachable":
      return "连不上 Eden 云端，请检查网络后重试。";
    default:
      return "暂时无法充值，请稍后再试。";
  }
}
