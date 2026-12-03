/**
 * Eden 号（Eden ID）统一格式化与音化转换工具
 *
 * 核心规范：
 * 1. Eden 号格式必须为：username@eden.ai
 * 2. 绝不包含中文字符
 * 3. 用户名（Display Name / 昵称）可以是中文，但 Eden 号必须按照其中文拼音音化转换（如“苏河” -> suhe@eden.ai）
 * 4. 仅保留英文字母、数字、下划线与连字符，统一小写
 */

import { convertToPinyin, isSupported } from "./pinyin";

export function toEdenHandle(rawName?: string | null): string {
  if (!rawName) return "user";
  let name = String(rawName).trim();
  if (name.includes("@")) {
    name = name.split("@")[0].trim();
  }
  if (!name) return "user";

  let pinyinStr = "";
  try {
    if (isSupported()) {
      pinyinStr = convertToPinyin(name, "", true);
    } else {
      pinyinStr = name;
    }
  } catch {
    pinyinStr = name;
  }

  const cleaned = pinyinStr
    .toLowerCase()
    .replace(/\s+/g, "_")
    .replace(/[^a-z0-9_-]/g, "");

  return cleaned || "user";
}

export function toEdenId(rawName?: string | null): string {
  const handle = toEdenHandle(rawName);
  return `${handle}@eden.ai`;
}

export interface UserLike {
  id?: string;
  edenId?: string;
  email?: string;
  username?: string;
  displayName?: string;
  display_name?: string;
  nickname?: string;
  [key: string]: any;
}

export function formatUserEdenId(user?: UserLike | null): string {
  if (!user) return "user@eden.ai";

  // 1. 若已有明确规范的 edenId 且不含中文、以 @eden.ai 结尾，直接使用
  if (
    user.edenId &&
    typeof user.edenId === "string" &&
    !/[\u4e00-\u9fa5]/.test(user.edenId) &&
    user.edenId.endsWith("@eden.ai")
  ) {
    return user.edenId.toLowerCase().trim();
  }

  // 2. 若 email 是标准 @eden.ai 且无中文
  if (
    user.email &&
    typeof user.email === "string" &&
    !/[\u4e00-\u9fa5]/.test(user.email) &&
    user.email.endsWith("@eden.ai")
  ) {
    return user.email.toLowerCase().trim();
  }

  // 3. 其它情况（包含中文、@eden.local、未音化的用户名等），进行拼音音化提取
  const candidate =
    user.displayName ||
    user.display_name ||
    user.nickname ||
    user.username ||
    user.email;

  return toEdenId(candidate);
}
