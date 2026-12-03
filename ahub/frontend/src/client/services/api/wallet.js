/**
 * Token Wallet API Service
 * 对接后端 /api/wallet 与 /api/billing 接口（平台内虚拟货币 Token）。
 */

async function asJson(response, fallbackMsg) {
  if (!response.ok) {
    let msg = fallbackMsg;
    try {
      const err = await response.json();
      if (typeof err?.detail === "string" && err.detail) {
        msg = err.detail;
      } else if (typeof err?.error === "string" && err.error) {
        msg = err.error;
      } else if (typeof err?.error?.message === "string" && err.error.message) {
        msg = err.error.message;
      } else if (typeof err?.message === "string" && err.message) {
        msg = err.message;
      }
    } catch (_) {}
    throw new Error(msg);
  }
  return response.json();
}

export const walletAPI = {
  /** 获取当前用户的钱包余额 { userId, balance, currency } */
  async getWallet() {
    const res = await fetch("/api/wallet");
    return asJson(res, "获取钱包失败");
  },

  /** 云端钱包（Eden 官方模型真正扣费的那本）
   *  返回 { hasCloudAccount, balance, totalSpent? }；balance 为 null 表示读不到 */
  async getCloudWallet() {
    const res = await fetch("/api/wallet/cloud");
    return asJson(res, "获取云端钱包失败");
  },

  /** 本机过渡账本兼容桩 */
  async localGrant(amount) {
    const res = await fetch("/api/wallet", {
      method: "GET",
    });
    return asJson(res, "获取钱包失败");
  },

  /** 兑换真实卡密 / 福利补偿码，返回 { success, tokens, balance, message } */
  async redeem(code) {
    const res = await fetch("/api/wallet/redeem", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: (code || "").trim().toUpperCase() }),
    });
    return asJson(res, "兑换失败");
  },

  /** 云端充值套餐，返回 { available, plans: [{tokens, price}], reason? }
   *  price 是服务端给的字符串（如 "10.00"），客户端原样显示、不做任何换算。 */
  async getRechargePlans() {
    const res = await fetch("/api/wallet/cloud/plans");
    return asJson(res, "获取充值套餐失败");
  },

  /** 用某个 Token 档位下单，返回
   *  { success, orderId, qr, tokens, price, expireAt } | { success: false, reason, message }
   *
   *  **只上报 Token 档位。** 价格由服务端拿自己的白名单解析，所以调价不用重新打包
   *  客户端 —— 一旦这里能传价格，这个前提就没了。 */
  async createRechargeOrder(tokens) {
    const res = await fetch("/api/wallet/cloud/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tokens }),
    });
    return asJson(res, "下单失败");
  },

  /** 轮询一笔充值订单
   *  { success, status, tokens, price, credited, creditedAt, balance } */
  async getRechargeOrder(orderId) {
    const res = await fetch(
      `/api/wallet/cloud/orders/${encodeURIComponent(orderId)}`
    );
    return asJson(res, "查询订单失败");
  },

  /** 获取充值订单历史列表，返回 { success, orders: [...] } */
  async getRechargeOrders(limit = 50, offset = 0) {
    try {
      const res = await fetch(
        `/api/wallet/cloud/orders?limit=${limit}&offset=${offset}`
      );
      return await asJson(res, "获取订单列表失败");
    } catch {
      return { success: false, orders: [] };
    }
  },

  /** 交易流水（台账），返回 { transactions: [...] } */
  async getTransactions(limit = 50, offset = 0) {
    const res = await fetch(`/api/wallet/transactions?limit=${limit}&offset=${offset}`);
    return asJson(res, "获取交易明细失败");
  },

  /** 某个 agent 自己的 Token 钱包 { agentId, balance, currency, transactions } */
  async getAgentWallet(agentId, limit = 10) {
    const res = await fetch(`/api/agents/${encodeURIComponent(agentId)}/wallet?limit=${limit}`);
    return asJson(res, "获取 Agent 钱包失败");
  },

  /** 价格表 { enabled, rechargeEnabled, rechargeReason, cloudPlans, recharge, modelPrices }
   *  rechargeEnabled 说的是「云端能不能卖」，不是「本构建是不是桌面端」。 */
  async getPrices() {
    const res = await fetch("/api/billing/prices");
    return asJson(res, "获取价格表失败");
  },
};
