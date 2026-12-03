const FAVORITES_RETRY_DELAYS_MS = [300, 1000];

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchFavorites() {
  let lastError = null;

  for (let attempt = 0; attempt <= FAVORITES_RETRY_DELAYS_MS.length; attempt += 1) {
    try {
      const response = await fetch("/api/favorites");
      if (!response.ok) {
        throw new Error(`收藏接口请求失败：${response.status}`);
      }

      const data = await response.json();
      if (!Array.isArray(data)) {
        throw new Error("收藏接口返回了无效数据");
      }
      return data;
    } catch (error) {
      lastError = error instanceof Error ? error : new Error("收藏加载失败");
      if (attempt < FAVORITES_RETRY_DELAYS_MS.length) {
        await wait(FAVORITES_RETRY_DELAYS_MS[attempt]);
      }
    }
  }

  throw lastError || new Error("收藏加载失败");
}
