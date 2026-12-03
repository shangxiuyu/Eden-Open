// How a failed Pi turn is explained to the user.
//
// Kept apart from pi_coding_bridge.mjs, which starts the agent as soon as it is
// loaded and so cannot be imported by a test. The wording here is user-visible
// and has been wrong before, in a way nothing caught.

// A failed model call leaves the turn with no text at all. Say why in terms a
// user can act on: the raw string is an SDK status line ("402 status code (no
// body)"), and for the built-in Eden models a 402 is the gateway's own wallet
// refusal, whose explanation never survives the round trip.
export const TURN_FAILURE_ADVICE = [
  ["insufficient_balance", /402|payment required|insufficient|out of budget|quota/i,
    "Eden 官方模型额度已用尽，本轮没有生成回复。请在设置中配置自己的 API Key，或前往 Token 钱包充值后重试。"],
  ["auth_error", /401|403|unauthorized|invalid api key|forbidden|no api key/i,
    "模型凭证无效或已过期，本轮没有生成回复。请检查当前模型的 API Key。"],
  ["rate_limited", /429|rate.?limit|too many requests/i,
    "模型服务限流，本轮没有生成回复。稍后重试即可。"],
  ["network_error", /connection|refused|reset|timed?.?out|timeout|fetch failed|socket|network|econn|enotfound/i,
    "无法连接模型服务，本轮没有生成回复。请检查网络后重试。"],
];

// Providers Eden describes itself (ahub/pi_plugins.py: EDEN_MANAGED_PROVIDER_PREFIX)
// and serves from its cloud hub under a credential the hub issued to this device.
export const EDEN_MANAGED_PROVIDER_PREFIX = "eden-";

export function isEdenManagedProvider(provider) {
  return String(provider ?? "")
    .trim()
    .toLowerCase()
    .startsWith(EDEN_MANAGED_PROVIDER_PREFIX);
}

// On the Eden-managed path there is no user-configured model key at all, so
// telling the user to check one is advice about something that does not exist.
// That is exactly what a device pointed at the wrong hub was told, forever,
// while the real problem was that its Eden credential could never be redeemed
// there. `code` is what the Python side routes on -- Eden substitutes its own
// notice for eden_session_rejected, the way it already does for a spent wallet.
export const EDEN_SESSION_REJECTED_CODE = "eden_session_rejected";

export function classifyTurnFailure(errorMessage, { edenManaged = false } = {}) {
  const raw = String(errorMessage ?? "").trim();
  for (const [code, pattern, advice] of TURN_FAILURE_ADVICE) {
    if (!pattern.test(raw)) continue;
    // 402 stays a balance refusal even here: on the Eden path it is the hub's
    // own wallet verdict, which the platform answers in its own words.
    if (code === "auth_error" && edenManaged) {
      return {
        code: EDEN_SESSION_REJECTED_CODE,
        advice:
          "Eden 官方模型拒绝了本次调用，本轮没有生成回复。\n\n" +
          "这条路用的是 Eden 云端签发给这台设备的凭证，不是本机配置的 API Key。" +
          "请到「Token 钱包」查看 Eden 账号状态，那里会显示凭证是否被当前服务器拒绝。",
      };
    }
    return { code, advice };
  }
  return {
    code: "model_error",
    advice: raw ? `模型调用失败，本轮没有生成回复：${raw}` : "模型调用失败，本轮没有生成回复。",
  };
}
