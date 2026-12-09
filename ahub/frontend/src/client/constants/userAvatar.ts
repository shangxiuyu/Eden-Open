export const DEFAULT_USER_AVATAR = "/icons/default-avatar-red.png";

export const DEFAULT_USER_AVATARS = [
  "/icons/default-avatar-red.png",
  "/icons/default-avatar-orange.png",
  "/icons/default-avatar-strawberry.png",
  "/icons/default-avatar-peach.png",
  "/icons/default-avatar-watermelon.png",
  "/icons/default-avatar-lemon.png",
  "/icons/default-avatar-cherry.png",
  "/icons/default-avatar-grape.png",
  "/icons/default-avatar-avocado.png",
  "/icons/default-avatar-banana.png",
  "/icons/default-avatar-pineapple.png",
  "/icons/default-avatar-blueberry.png",
];

let dynamicUserAvatars = [...DEFAULT_USER_AVATARS];

if (typeof window !== "undefined") {
  fetch("/api/presets/user-avatars")
    .then((r) => r.ok ? r.json() : null)
    .then((data) => {
      if (data && Array.isArray(data.avatars) && data.avatars.length > 0) {
        dynamicUserAvatars = data.avatars;
      }
    })
    .catch(() => { });
}

/**
 * 根据用户标识（ID、邮箱等）稳定计算对应的默认彩色苹果头像，
 * 若未提供标识则随机挑选一个。
 */
export function getDefaultUserAvatar(seed?: string | null): string {
  if (!seed) {
    const randomIndex = Math.floor(Math.random() * dynamicUserAvatars.length);
    return dynamicUserAvatars[randomIndex] || DEFAULT_USER_AVATAR;
  }
  let hash = 0;
  for (let i = 0; i < seed.length; i++) {
    hash = (hash << 5) - hash + seed.charCodeAt(i);
    hash |= 0;
  }
  const index = Math.abs(hash) % dynamicUserAvatars.length;
  return dynamicUserAvatars[index] || DEFAULT_USER_AVATAR;
}

export const CLOUD_GATEWAY_URL = "http://47.93.187.177:3405";

/**
 * 解析用户/好友头像 URL。
 * 若为云端网关的上传路径（/uploads/...），自动拼接云端服务地址；
 * 若为绝对路径、data URL 或普通预设路径，则原样保留。
 */
export function resolveUserAvatarUrl(avatar?: string | null): string {
  if (!avatar || typeof avatar !== "string") return "";
  const trimmed = avatar.trim();
  if (!trimmed) return "";
  if (trimmed.startsWith("oba://")) return trimmed;
  if (trimmed.startsWith("data:") || trimmed.startsWith("blob:")) return trimmed;
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  if (trimmed.startsWith("/uploads/")) {
    return `${CLOUD_GATEWAY_URL}${trimmed}`;
  }
  if (trimmed.startsWith("/avatars/")) {
    const rawFilename = trimmed.replace("/avatars/", "").toLowerCase();
    const cleanFilename = rawFilename.split("?")[0].split("#")[0];

    // 特别保护：生活大管家及所有内置智能体本地头像优先在前端加载，不打到远端网关
    if (
      cleanFilename.includes("life-steward") ||
      cleanFilename.includes("lifesteward") ||
      cleanFilename.includes("life_steward")
    ) {
      return trimmed;
    }

    const isBuiltin = [
      "adam.png",
      "alice.png",
      "secretary.png",
      "crystal_ai_core.png",
      "cyber_cat.png",
      "cyberpunk_robot.png",
      "deepseek-harness.png",
      "deepseek-harness.svg",
      "eden.png",
      "eve.png",
      "fliggy.png",
      "haina.png",
      "her.png",
      "loom.png",
      "openbb.png",
      "openmaic.png",
      "smzdm.png",
      "space_astronaut.png",
      "orchestrator.png",
      "researcher.png",
      "writer.png",
      "coder.png",
      "wechat.png",
      "wechat.svg",
      "scys.png",
      "jike.png",
      "jike.svg",
      "dingdong.png",
      "dingdong.svg",
      "taobao.png",
      "taobao.svg",
      "meituan.png",
      "meituan.svg",
      "jd.png",
      "jd.svg",
      "keep.png",
      "keep.svg",
      "tree.png",
      "tree.svg",
      "life-steward.png",
    ].includes(cleanFilename);
    if (!isBuiltin) {
      return `${CLOUD_GATEWAY_URL}${trimmed}`;
    }
  }
  return trimmed;
}

