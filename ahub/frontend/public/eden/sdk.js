/**
 * @eden/sdk - Eden Mini-Program JavaScript SDK (v1.0)
 * Provides seamless Auth Gateway (OpenID / SSO) and Token Payment Gateway integration.
 * Zero-dependency, lightweight, Promise-based RPC bridge over window.postMessage.
 */
(function (global) {
  'use strict';

  if (global.eden) {
    return;
  }

  const pendingRequests = new Map();

  function generateRequestId(prefix) {
    return `${prefix || 'req'}_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
  }

  function sendHostMessage(method, params, requestId) {
    const id = requestId || generateRequestId(method.replace(/\./g, '_'));
    return new Promise((resolve, reject) => {
      pendingRequests.set(id, { resolve, reject, timer: null });

      // Timeout safety (2 minutes for payments/invites, 10s for login)
      const timeoutMs = method.includes('Payment') || method.includes('Invite') ? 120000 : 15000;
      const timer = setTimeout(() => {
        if (pendingRequests.has(id)) {
          pendingRequests.delete(id);
          const err = new Error(`[EdenSDK] Request '${method}' timed out.`);
          err.code = 'TIMEOUT';
          reject(err);
        }
      }, timeoutMs);

      const entry = pendingRequests.get(id);
      if (entry) entry.timer = timer;

      window.parent.postMessage(
        {
          jsonrpc: '2.0',
          method,
          params: { ...params, requestId: id },
        },
        '*'
      );
    });
  }

  // Listen for host responses
  window.addEventListener('message', function (event) {
    const data = event.data;
    if (!data || typeof data !== 'object') return;

    const { method, params } = data;
    if (!params || !params.requestId) return;

    const reqId = params.requestId;
    if (!pendingRequests.has(reqId)) return;

    const { resolve, reject, timer } = pendingRequests.get(reqId);
    if (timer) clearTimeout(timer);
    pendingRequests.delete(reqId);

    if (method === 'eden.login_result') {
      if (params.success) {
        resolve({
          openId: params.openId,
          nickname: params.nickname,
          avatar: params.avatar,
          code: params.code,
        });
      } else {
        const err = new Error(params.error || '登录失败');
        err.code = params.code || 'LOGIN_FAILED';
        reject(err);
      }
    } else if (method === 'eden.payment_result') {
      if (params.success) {
        resolve({
          success: true,
          orderId: params.orderId,
          txnId: params.txnId,
          receipt: params.receipt,
          outTradeNo: params.outTradeNo,
          amount: params.amount,
          extra: params.extra,
        });
      } else {
        const err = new Error(params.error || '支付未完成');
        err.code = params.code || (params.cancelled ? 'USER_CANCEL' : 'PAYMENT_FAILED');
        err.balance = params.balance;
        err.needed = params.needed;
        reject(err);
      }
    } else if (method === 'agent_invite_result') {
      if (!params.cancelled && !params.error) {
        resolve({
          cancelled: false,
          agents: params.agents || [],
          addedAgentIds: params.addedAgentIds || [],
          targetSessionIds: params.targetSessionIds || [],
        });
      } else {
        const err = new Error(params.error || '邀请已取消');
        err.code = params.cancelled ? 'USER_CANCEL' : 'INVITE_FAILED';
        reject(err);
      }
    }
  });

  const eden = {
    version: '1.0.0',

    /**
     * 🔐 账号网关：静默获取当前登录用户的 OpenID 与基本资料
     * @returns {Promise<{ openId: string, nickname: string, avatar: string, code?: string }>}
     */
    login: function () {
      return sendHostMessage('eden.login', {});
    },

    /**
     * 💳 支付网关：唤起 Eden 宿主原生收银台发起 Token 支付
     * @param {Object} options
     * @param {number} options.amount - 支付 Token 数量（正整数）
     * @param {string} options.title - 商品标题
     * @param {string} [options.description] - 商品详情描述
     * @param {string} [options.outTradeNo] - 开发者自建业务订单号
     * @param {Object} [options.extra] - 业务自定义透传对象
     * @returns {Promise<{ success: boolean, orderId: string, txnId: string, outTradeNo: string, amount: number }>}
     */
    requestPayment: function (options) {
      if (!options || typeof options !== 'object') {
        return Promise.reject(new Error('[EdenSDK] requestPayment requires an options object.'));
      }
      if (!options.amount || typeof options.amount !== 'number' || options.amount <= 0) {
        return Promise.reject(new Error('[EdenSDK] amount must be a positive integer.'));
      }
      if (!options.title || typeof options.title !== 'string') {
        return Promise.reject(new Error('[EdenSDK] title is required.'));
      }

      return sendHostMessage('eden.requestPayment', {
        amount: Math.floor(options.amount),
        title: options.title.trim(),
        description: options.description || '',
        outTradeNo: options.outTradeNo || `TRADE_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
        extra: options.extra || {},
      });
    },

    /**
     * 同步小程序状态到宿主
     * @param {Object} state
     */
    syncState: function (state) {
      window.parent.postMessage(
        {
          jsonrpc: '2.0',
          method: 'syncState',
          params: { state: state || {} },
        },
        '*'
      );
    },

    /**
     * 向关联会话派发事件/动作
     */
    emitAction: function (action, data, targetSessionId) {
      window.parent.postMessage(
        {
          jsonrpc: '2.0',
          method: 'emitAction',
          params: { action, data: data || {}, targetSessionId: targetSessionId || null },
        },
        '*'
      );
    },

    /**
     * 唤起宿主 Agent 邀请器选择 AI 搭子
     */
    openAgentInvite: function (options) {
      return sendHostMessage('openAgentInvite', options || {});
    },
  };

  global.eden = eden;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = eden;
  }
})(typeof window !== 'undefined' ? window : this);
