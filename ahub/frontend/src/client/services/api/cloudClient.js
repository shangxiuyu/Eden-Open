export const CLOUD_GATEWAY_URL = "http://47.93.187.177:3405";

let _authProvider = null;
let _cloudToken = null;
let _cloudTokenUserKey = null;
let _cloudTokenPromise = null;

export function registerCloudAuthProvider(providerFn) {
  _authProvider = providerFn;
}

export function clearCloudTokenCache() {
  _cloudToken = null;
  _cloudTokenUserKey = null;
  _cloudTokenPromise = null;
}

function resolveAuthSnapshot() {
  if (typeof _authProvider === "function") {
    try {
      return _authProvider() || {};
    } catch (_) {}
  }
  try {
    const raw =
      typeof localStorage !== "undefined"
        ? localStorage.getItem("eden-auth-storage") || localStorage.getItem("auth-storage")
        : null;
    if (raw) {
      const parsed = JSON.parse(raw);
      const state = parsed?.state || {};
      return { user: state.user, token: state.token };
    }
  } catch (_) {}
  return {};
}

async function resolveCloudToken(forceRefresh = false) {
  const { user, token } = resolveAuthSnapshot();
  const userKey = user?.id || user?.email || "";
  if (_cloudTokenUserKey !== userKey) {
    _cloudToken = null;
    _cloudTokenUserKey = userKey;
  }
  if (!forceRefresh && _cloudToken) {
    return _cloudToken;
  }
  if (_cloudTokenPromise && !forceRefresh) {
    return _cloudTokenPromise;
  }
  if (typeof fetch !== "function") {
    return token || null;
  }
  _cloudTokenPromise = (async () => {
    try {
      const headers = {};
      if (token && token !== "guest-token") {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const url = forceRefresh ? "/api/auth/cloud-session?refresh=1" : "/api/auth/cloud-session";
      let res = await fetch(url, { headers });
      if (res && res.status === 401 && headers["Authorization"]) {
        res = await fetch(url);
      }
      if (res && res.ok) {
        const data = await res.json();
        if (data?.token) {
          _cloudToken = data.token;
          return _cloudToken;
        }
      }
    } catch (_) {}
    return token && token !== "guest-token" ? token : null;
  })().finally(() => {
    _cloudTokenPromise = null;
  });
  return _cloudTokenPromise;
}

export function getAuthHeaders(extraHeaders = {}, overrideToken = null) {
  const headers = { ...extraHeaders };
  try {
    const { user, token } = resolveAuthSnapshot();
    const effectiveToken = overrideToken || _cloudToken || (token && token !== "guest-token" ? token : null);
    if (effectiveToken) {
      headers["Authorization"] = `Bearer ${effectiveToken}`;
    }
    if (user?.id) {
      headers["x-user-id"] = user.id;
    }
    if (user?.email) {
      headers["x-user-email"] = user.email;
    }
  } catch (_) {}
  return headers;
}

export async function fetchCloud(path, options = {}) {
  const cloudUrl = `${CLOUD_GATEWAY_URL}${path}`;
  const resolvedToken = await resolveCloudToken(false);
  const authHeaders = getAuthHeaders(options.headers, resolvedToken);
  const cloudOptions = {
    ...options,
    headers: {
      ...authHeaders,
      ...(options.headers || {}),
    },
  };
  let resp = await fetch(cloudUrl, cloudOptions);
  if (resp.status === 401 && !(options.headers && options.headers.Authorization)) {
    const freshToken = await resolveCloudToken(true);
    if (freshToken && freshToken !== resolvedToken) {
      const retryHeaders = getAuthHeaders(options.headers, freshToken);
      resp = await fetch(cloudUrl, {
        ...options,
        headers: {
          ...retryHeaders,
          ...(options.headers || {}),
        },
      });
    }
  }
  return resp;
}

export async function handleCloudResponse(response) {
  if (!response.ok) {
    let errorMsg = `请求失败：${response.status}`;
    try {
      const err = await response.json();
      if (err?.detail) {
        errorMsg = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
      }
    } catch (_) {}
    throw new Error(errorMsg);
  }
  return response.json();
}
