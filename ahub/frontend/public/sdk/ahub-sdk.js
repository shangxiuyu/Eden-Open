/**
 * AHub Mini-Program Client SDK (v1.0.0)
 * 智能体原生小程序通信 SDK
 *
 * 适用于纯前端应用、全栈应用以及任何第三方在线网站。
 * 引入本脚本后，可通过统一规范的 AHub 对象与 AHub 宿主容器及 AI 智能体进行双向协同。
 */
(function (global) {
  'use strict';

  if (global.AHub) {
    return;
  }

  const actionHandlers = new Map();
  const stateSyncListeners = new Set();
  let currentState = {};

  // 监听来自 AHub 宿主容器的 PostMessage 消息
  window.addEventListener('message', function (event) {
    const data = event.data;
    if (!data || typeof data !== 'object') return;

    // 1. 处理状态同步
    if (data.method === 'syncState' && data.params) {
      currentState = data.params.state || {};
      stateSyncListeners.forEach(function (listener) {
        try {
          listener(currentState);
        } catch (err) {
          console.error('[AHub SDK] Error in state sync listener:', err);
        }
      });
    }

    // 2. 处理 AI / 宿主下发的动作 (mp_action / action)
    if ((data.method === 'mp_action' || data.method === 'emitAction') && data.params) {
      const action = data.params.action || data.params.name;
      const params = data.params.data || data.params.params || {};

      if (action && actionHandlers.has(action)) {
        const handler = actionHandlers.get(action);
        try {
          handler(params);
        } catch (err) {
          console.error(`[AHub SDK] Error in action handler '${action}':`, err);
        }
      }
    }
  });

  const AHub = {
    version: '1.0.0',

    /**
     * 判断当前是否运行在 AHub 容器内
     */
    isInContainer: function () {
      return window.parent && window.parent !== window;
    },

    /**
     * 获取当前小程序的最新快照状态
     */
    getState: function () {
      return currentState;
    },

    /**
     * 监听来自 AI 或宿主的状态同步
     * @param {function(object)} callback
     */
    onStateSync: function (callback) {
      if (typeof callback === 'function') {
        stateSyncListeners.add(callback);
        // 如果当前已有状态，立即触发一次
        if (Object.keys(currentState).length > 0) {
          callback(currentState);
        }
      }
      return function unsubscribe() {
        stateSyncListeners.delete(callback);
      };
    },

    /**
     * 向 AHub 宿主同步小程序数据状态（AI 会在 get_state 时读取到该状态）
     * @param {object} newState
     */
    syncState: function (newState) {
      currentState = Object.assign({}, currentState, newState);
      if (this.isInContainer()) {
        window.parent.postMessage(
          {
            method: 'syncState',
            params: { state: currentState }
          },
          '*'
        );
      }
    },

    /**
     * 注册监听 AI / 宿主下发的动作指令
     * @param {string} actionName
     * @param {function(object)} handler
     */
    onAction: function (actionName, handler) {
      if (typeof actionName === 'string' && typeof handler === 'function') {
        actionHandlers.set(actionName, handler);
      }
    },

    /**
     * 主动向 AHub 宿主发送动作通知
     * @param {string} actionName
     * @param {object} data
     * @param {string} [targetSessionId]
     */
    emitAction: function (actionName, data, targetSessionId) {
      if (this.isInContainer()) {
        window.parent.postMessage(
          {
            method: 'emitAction',
            params: {
              action: actionName,
              data: data || {},
              targetSessionId: targetSessionId
            }
          },
          '*'
        );
      }
    },

    /**
     * 唤起 AHub Token 支付收银台
     * @param {object} options
     * @param {number} options.amount - 支付 Token 数量
     * @param {string} [options.title] - 商品/服务名称
     * @param {string} [options.description] - 支付说明
     * @param {string} [options.orderId] - 业务订单号
     */
    requestPayment: function (options) {
      if (this.isInContainer()) {
        window.parent.postMessage(
          {
            method: 'requestPayment',
            params: options || {}
          },
          '*'
        );
      }
    },

    /**
     * 唤起 AHub 智能体邀请网关
     * @param {object} options
     * @param {string} [options.targetAgentId]
     * @param {string} [options.taskDescription]
     */
    inviteAgent: function (options) {
      if (this.isInContainer()) {
        window.parent.postMessage(
          {
            method: 'inviteAgent',
            params: options || {}
          },
          '*'
        );
      }
    }
  };

  global.AHub = AHub;

  // 网页加载就绪时，向宿主声明就绪
  if (AHub.isInContainer()) {
    window.parent.postMessage({ method: 'mpReady' }, '*');
  }
})(typeof window !== 'undefined' ? window : this);
