// How many model calls one Eden prompt is allowed to make.
//
// Kept apart from pi_coding_bridge.mjs for the same reason turn_failure.mjs is:
// the bridge starts Pi the moment it is loaded and so cannot be imported by a
// test, and this is the one part of that file that is a decision rather than
// plumbing.
//
// It exists because nothing else bounds the loop. Pi runs its own agent loop
// internally and the vendored SDK's retry counter resets on every success, so a
// failing-then-succeeding round never runs out of attempts, and a model that
// keeps asking for tools has no natural end. The hub bounds an account that
// keeps asking the same question; it cannot see a client that starts a fresh
// prompt every minute, which is what a runaway heartbeat does.

export const DEFAULT_MAX_MODEL_CALLS = 60;
export const MAX_ALLOWED_MODEL_CALLS = 500;

/** Parse an env override, clamped so a typo cannot remove the bound. */
export function resolveMaxModelCalls(value) {
  const parsed = Number.parseInt(String(value ?? ""), 10);
  if (!Number.isFinite(parsed) || parsed < 1) return DEFAULT_MAX_MODEL_CALLS;
  return Math.min(parsed, MAX_ALLOWED_MODEL_CALLS);
}

/**
 * Counts the model calls of one prompt and says once when the turn is over.
 *
 * `noteModelCall` answers true exactly once per turn, on the call that crosses
 * the limit: the caller must stop the turn, and it must not stop it again on
 * every later call while the abort is still taking effect.
 */
export function createTurnBudget(maxCalls) {
  const limit = maxCalls;
  let calls = 0;
  let exhausted = false;
  return {
    get limit() {
      return limit;
    },
    get calls() {
      return calls;
    },
    get exhausted() {
      return exhausted;
    },
    noteModelCall() {
      calls += 1;
      if (calls <= limit || exhausted) return false;
      exhausted = true;
      return true;
    },
    reset() {
      calls = 0;
      exhausted = false;
    },
  };
}
