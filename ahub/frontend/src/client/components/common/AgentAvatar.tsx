import { useState, useEffect } from "react";
import { resolveUserAvatarUrl, CLOUD_GATEWAY_URL } from "@/constants/userAvatar";
import { parseBotAvatarUri, SECRETARY_WITCH_HAT_AVATAR } from "@/constants/botAvatars";
import { BotAvatarCanvas } from "@/components/common/BotAvatarCanvas";
import type { IconType } from "@lobehub/icons";
import AntigravityColor from "@lobehub/icons/es/Antigravity/components/Color";
import CapCutMono from "@lobehub/icons/es/CapCut/components/Mono";
import ChatGLMColor from "@lobehub/icons/es/ChatGLM/components/Color";
import ClaudeColor from "@lobehub/icons/es/Claude/components/Color";
import ClaudeCodeColor from "@lobehub/icons/es/ClaudeCode/components/Color";
import CodexColor from "@lobehub/icons/es/Codex/components/Color";
import DeepSeekColor from "@lobehub/icons/es/DeepSeek/components/Color";
import DeepSeekMono from "@lobehub/icons/es/DeepSeek/components/Mono";
import DoubaoColor from "@lobehub/icons/es/Doubao/components/Color";
import GeminiColor from "@lobehub/icons/es/Gemini/components/Color";
import HermesAgentMono from "@lobehub/icons/es/HermesAgent/components/Mono";
import KimiColor from "@lobehub/icons/es/Kimi/components/Color";
import LongCatColor from "@lobehub/icons/es/LongCat/components/Color";
import ManusMono from "@lobehub/icons/es/Manus/components/Mono";
import MinimaxColor from "@lobehub/icons/es/Minimax/components/Color";
import OpenAIMono from "@lobehub/icons/es/OpenAI/components/Mono";
import OpenCodeMono from "@lobehub/icons/es/OpenCode/components/Mono";
import OllamaMono from "@lobehub/icons/es/Ollama/components/Mono";
import OpenRouterColor from "@lobehub/icons/es/OpenRouter/components/Color";
import PiMono from "@lobehub/icons/es/Pi/components/Mono";
import QwenColor from "@lobehub/icons/es/Qwen/components/Color";
import TraeColor from "@lobehub/icons/es/Trae/components/Color";
import YuanbaoColor from "@lobehub/icons/es/Yuanbao/components/Color";
import { OpenMAICIcon } from "./openmaicIcon";

type BrandKey =
  | "antigravity"
  | "capcut"
  | "chatglm"
  | "claude"
  | "claudeCode"
  | "codex"
  | "deepseek"
  | "deepseekHarness"
  | "doubao"
  | "gemini"
  | "hermes"
  | "kimi"
  | "longcat"
  | "manus"
  | "minimax"
  | "openai"
  | "opencode"
  | "ollama"
  | "openmaic"
  | "openrouter"
  | "pi"
  | "qwen"
  | "trae"
  | "workbuddy"
  | "yuanbao"
  | "xiaohongshu";

const WorkBuddyIcon = (({ size = 24, className, style, ...props }: any) => (
  <img
    src="/avatars/workbuddy.svg"
    width={size}
    height={size}
    className={className}
    style={{ ...(style || {}), objectFit: "contain", display: "block", borderRadius: "22%" }}
    alt="WorkBuddy"
    {...props}
  />
)) as unknown as IconType;

const XiaohongshuIcon: IconType = ({ size = 24, className, style, ...props }) => (
  <svg
    viewBox="0 0 24 24"
    width={size}
    height={size}
    fill="currentColor"
    className={className}
    style={style}
    {...props}
  >
    <path d="M22.405 9.879c.002.016.01.02.07.019h.725a.797.797 0 0 0 .78-.972.794.794 0 0 0-.884-.618.795.795 0 0 0-.692.794c0 .101-.002.666.001.777zm-11.509 4.808c-.203.001-1.353.004-1.685.003a2.528 2.528 0 0 1-.766-.126.025.025 0 0 0-.03.014L7.7 16.127a.025.025 0 0 0 .01.032c.111.06.336.124.495.124.66.01 1.32.002 1.981 0 .01 0 .02-.006.023-.015l.712-1.545a.025.025 0 0 0-.024-.036zM.477 9.91c-.071 0-.076.002-.076.01a.834.834 0 0 0-.01.08c-.027.397-.038.495-.234 3.06-.012.24-.034.389-.135.607-.026.057-.033.042.003.112.046.092.681 1.523.787 1.74.008.015.011.02.017.02.008 0 .033-.026.047-.044.147-.187.268-.391.371-.606.306-.635.44-1.325.486-1.706.014-.11.021-.22.03-.33l.204-2.616.022-.293c.003-.029 0-.033-.03-.034zm7.203 3.757a1.427 1.427 0 0 1-.135-.607c-.004-.084-.031-.39-.235-3.06a.443.443 0 0 0-.01-.082c-.004-.011-.052-.008-.076-.008h-1.48c-.03.001-.034.005-.03.034l.021.293c.076.982.153 1.964.233 2.946.05.4.186 1.085.487 1.706.103.215.223.419.37.606.015.018.037.051.048.049.02-.003.742-1.642.804-1.765.036-.07.03-.055.003-.112zm3.861-.913h-.872a.126.126 0 0 1-.116-.178l1.178-2.625a.025.025 0 0 0-.023-.035l-1.318-.003a.148.148 0 0 1-.135-.21l.876-1.954a.025.025 0 0 0-.023-.035h-1.56c-.01 0-.02.006-.024.015l-.926 2.068c-.085.169-.314.634-.399.938a.534.534 0 0 0-.02.191.46.46 0 0 0 .23.378.981.981 0 0 0 .46.119h.59c.041 0-.688 1.482-.834 1.972a.53.53 0 0 0-.023.172.465.465 0 0 0 .23.398c.15.092.342.12.475.12l1.66-.001c.01 0 .02-.006.023-.015l.575-1.28a.025.025 0 0 0-.024-.035zm-6.93-4.937H3.1a.032.032 0 0 0-.034.033c0 1.048-.01 2.795-.01 6.829 0 .288-.269.262-.28.262h-.74c-.04.001-.044.004-.04.047.001.037.465 1.064.555 1.263.01.02.03.033.051.033.157.003.767.009.938-.014.153-.02.3-.06.438-.132.3-.156.49-.419.595-.765.052-.172.075-.353.075-.533.002-2.33 0-4.66-.007-6.991a.032.032 0 0 0-.032-.032zm11.784 6.896c0-.014-.01-.021-.024-.022h-1.465c-.048-.001-.049-.002-.05-.049v-4.66c0-.072-.005-.07.07-.07h.863c.08 0 .075.004.075-.074V8.393c0-.082.006-.076-.08-.076h-3.5c-.064 0-.075-.006-.075.073v1.445c0 .083-.006.077.08.077h.854c.075 0 .07-.004.07.07v4.624c0 .095.008.084-.085.084-.37 0-1.11-.002-1.304 0-.048.001-.06.03-.06.03l-.697 1.519s-.014.025-.008.036c.006.01.013.008.058.008 1.748.003 3.495.002 5.243.002.03-.001.034-.006.035-.033v-1.539zm4.177-3.43c0 .013-.007.023-.02.024-.346.006-.692.004-1.037.004-.014-.002-.022-.01-.022-.024-.005-.434-.007-.869-.01-1.303 0-.072-.006-.071.07-.07l.733-.003c.041 0 .081.002.12.015.093.025.16.107.165.204.006.431.002 1.153.001 1.153zm2.67.244a1.953 1.953 0 0 0-.883-.222h-.18c-.04-.001-.04-.003-.042-.04V10.21c0-.132-.007-.263-.025-.394a1.823 1.823 0 0 0-.153-.53 1.533 1.533 0 0 0-.677-.71 2.167 2.167 0 0 0-1-.258c-.153-.003-.567 0-.72 0-.07 0-.068.004-.068-.065V7.76c0-.031-.01-.041-.046-.039H17.93s-.016 0-.023.007c-.006.006-.008.012-.008.023v.546c-.008.036-.057.015-.082.022h-.95c-.022.002-.028.008-.03.032v1.481c0 .09-.004.082.082.082h.913c.082 0 .072.128.072.128V11.19s.003.117-.06.117h-1.482c-.068 0-.06.082-.06.082v1.445s-.01.068.064.068h1.457c.082 0 .076-.006.076.079v3.225c0 .088-.007.081.082.081h1.43c.09 0 .082.007.082-.08v-3.27c0-.029.006-.035.033-.035l2.323-.003c.098 0 .191.02.28.061a.46.46 0 0 1 .274.407c.008.395.003.79.003 1.185 0 .259-.107.367-.33.367h-1.218c-.023.002-.029.008-.028.033.184.437.374.871.57 1.303a.045.045 0 0 0 .04.026c.17.005.34.002.51.003.15-.002.517.004.666-.01a2.03 2.03 0 0 0 .408-.075c.59-.18.975-.698.976-1.313v-1.981c0-.128-.01-.254-.034-.38 0 .078-.029-.641-.724-.998z" />
  </svg>
);

const BRAND_ICONS: Record<BrandKey, IconType> = {
  antigravity: AntigravityColor,
  capcut: CapCutMono,
  chatglm: ChatGLMColor,
  claude: ClaudeColor,
  claudeCode: ClaudeCodeColor,
  codex: CodexColor,
  deepseek: DeepSeekColor,
  deepseekHarness: DeepSeekMono,
  doubao: DoubaoColor,
  gemini: GeminiColor,
  hermes: HermesAgentMono,
  kimi: KimiColor,
  longcat: LongCatColor,
  manus: ManusMono,
  minimax: MinimaxColor,
  openai: OpenAIMono,
  opencode: OpenCodeMono,
  ollama: OllamaMono,
  openmaic: OpenMAICIcon,
  openrouter: OpenRouterColor,
  pi: PiMono,
  qwen: QwenColor,
  trae: TraeColor,
  workbuddy: WorkBuddyIcon,
  yuanbao: YuanbaoColor,
  xiaohongshu: XiaohongshuIcon,
};

export interface AgentAvatarIdentity {
  agentId?: unknown;
  agentType?: unknown;
  avatar?: unknown;
  name?: unknown;
  url?: unknown;
}

function stringValue(value: unknown) {
  return typeof value === "string" ? value : "";
}

function identityText({ agentId, agentType, avatar, name, url }: AgentAvatarIdentity) {
  return [agentId, agentType, avatar, name, url]
    .map(stringValue)
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

const AVATAR_BUILTIN_CACHE_KEY = "20261207_eden_apple_v5";

export function resolveBrandKey(identity: AgentAvatarIdentity): BrandKey | undefined {
  const nameStr = stringValue(identity.name).toLowerCase();
  const idStr = stringValue(identity.agentId).toLowerCase();
  const avatarStr = stringValue(identity.avatar).toLowerCase();

  // Eden, Adam, and Alice have dedicated identity avatars, not generic Pi branding
  if (
    idStr === "eden" ||
    idStr.startsWith("eden@") ||
    nameStr === "eden" ||
    idStr.includes("adam") ||
    idStr.includes("alice") ||
    nameStr.includes("adam") ||
    nameStr.includes("alice") ||
    avatarStr.includes("adam") ||
    avatarStr.includes("alice")
  ) {
    return undefined;
  }

  const text = identityText(identity);
  if (!text) return undefined;

  if (text.includes("claude-code") || text.includes("claude_wrapper")) return "claudeCode";
  if (text.includes("pi_coding_agent") || /\bpi\b/.test(text)) return "pi";
  if (text.includes("opencode")) return "opencode";
  if (text.includes("workbuddy")) return "workbuddy";
  if (text.includes("codex")) return "codex";
  if (text.includes("antigravity")) return "antigravity";
  if (text.includes("hermes")) return "hermes";
  if (text.includes("gemini")) return "gemini";
  if (
    text.includes("deepseek-harness") ||
    text.includes("deepseek_harness") ||
    text.includes("deepseek harness") ||
    text.includes("dsh-") ||
    text.includes("dsh@")
  ) {
    return "deepseekHarness";
  }
  if (text.includes("deepseek")) return "deepseek";
  if (text.includes("kimi") || text.includes("moonshot")) return "kimi";
  if (text.includes("qwen") || text.includes("tongyi") || text.includes("通义")) return "qwen";
  if (text.includes("doubao") || text.includes("豆包")) return "doubao";
  if (text.includes("yuanbao") || text.includes("元宝")) return "yuanbao";
  if (text.includes("chatglm") || text.includes("智谱")) return "chatglm";
  if (text.includes("minimax") || /\bmcode\b/.test(text)) return "minimax";
  if (text.includes("manus")) return "manus";
  if (text.includes("longcat")) return "longcat";
  if (text.includes("openrouter")) return "openrouter";
  if (text.includes("ollama")) return "ollama";
  if (text.includes("trae") || text.includes("work.trae.ai")) return "trae";
  if (text.includes("jianying") || text.includes("xiaoyunque") || text.includes("小云雀")) return "capcut";
  if (text.includes("xiaohongshu") || text.includes("小红书") || text.includes("xhs") || text.includes("点点")) return "xiaohongshu";
  if (
    text.includes("openmaic") ||
    text.includes("maic.chat") ||
    text.includes("open.maic") ||
    text.includes("open maic")
  ) {
    return "openmaic";
  }
  if (text.includes("chatgpt") || text.includes("openai")) return "openai";
  if (text.includes("claude")) return "claude";

  return undefined;
}

export function resolveBrandIcon(identity: AgentAvatarIdentity): IconType | undefined {
  const brandKey = resolveBrandKey(identity);
  return brandKey ? BRAND_ICONS[brandKey] : undefined;
}

export function isImageAvatar(avatar?: unknown) {
  const value = stringValue(avatar);
  return Boolean(
    value &&
    (value.startsWith("http") ||
      value.startsWith("/") ||
      value.startsWith("data:image") ||
      /\.(png|jpe?g|webp|gif|svg|ico)$/i.test(value)),
  );
}

function avatarFallback(avatar?: unknown, name?: unknown) {
  const avatarValue = stringValue(avatar);
  const nameValue = stringValue(name);
  if (avatarValue && !isImageAvatar(avatarValue) && avatarValue.length <= 4) return avatarValue;
  return nameValue[0] || "?";
}

export function AgentAvatar({
  agentId,
  agentType,
  avatar,
  name,
  url,
  size,
  imageClassName = "h-full w-full object-contain",
  brandClassName,
  textClassName = "text-base",
}: AgentAvatarIdentity & {
  size: number;
  imageClassName?: string;
  brandClassName?: string;
  textClassName?: string;
}) {
  const [useCloudFallback, setUseCloudFallback] = useState(false);
  const [imageFailed, setImageFailed] = useState(false);

  useEffect(() => {
    setImageFailed(false);
    setUseCloudFallback(false);
  }, [avatar, name]);
  const avatarValue = stringValue(avatar);
  const nameValue = stringValue(name);
  const brandKey = resolveBrandKey({
    agentId,
    agentType,
    avatar: avatarValue,
    name: nameValue,
    url,
  });
  const BrandIcon = brandKey ? BRAND_ICONS[brandKey] : undefined;

  if (BrandIcon) {
    if (brandKey === "kimi") {
      return (
        <span
          className="flex h-full w-full items-center justify-center rounded-[inherit] bg-black"
          style={{
            background: "#000",
            borderRadius: "inherit",
          }}
        >
          <BrandIcon
            size={Math.round(size * 0.72)}
            className={brandClassName}
            style={{
              height: "72%",
              width: "72%",
            }}
          />
        </span>
      );
    }

    if (brandKey === "xiaohongshu") {
      return (
        <span
          className="flex h-full w-full items-center justify-center rounded-[inherit]"
          style={{
            background: "#ff2442",
            borderRadius: "inherit",
          }}
        >
          <BrandIcon
            size={Math.round(size * 0.72)}
            className={brandClassName}
            style={{
              height: "72%",
              width: "72%",
              color: "#ffffff",
            }}
          />
        </span>
      );
    }

    if (brandKey === "openmaic") {
      return (
        <span
          className="flex h-full w-full items-center justify-center rounded-[inherit]"
          style={{
            borderRadius: "inherit",
          }}
        >
          <BrandIcon
            size={Math.round(size * 0.9)}
            className={brandClassName}
            style={{
              height: "90%",
              width: "90%",
            }}
          />
        </span>
      );
    }

    return (
      <BrandIcon
        size={size}
        className={brandClassName}
        style={{
          color: "var(--color-foreground)",
          height: "100%",
          width: "100%",
        }}
      />
    );
  }

  const text = identityText({ agentId, agentType, name, url, avatar: avatarValue });
  const isOpenmaic =
    text.includes("openmaic") ||
    text.includes("maic.chat") ||
    text.includes("open.maic") ||
    text.includes("open maic");
  const isSecretary =
    text.includes("secretary") ||
    text.includes("秘书");
  const isLifeSteward =
    text.includes("life-steward") ||
    text.includes("lifesteward") ||
    text.includes("生活大管家") ||
    text.includes("生活管家");
  const isSmzdm =
    text.includes("zhidemai") ||
    text.includes("smzdm") ||
    text.includes("值得买") ||
    text.includes("海纳");
  const isWechat =
    text.includes("wechat") ||
    text.includes("微信");
  const isScys =
    text.includes("scys") ||
    text.includes("生财") ||
    text.includes("shengcai");
  const isJike =
    text.includes("jike") ||
    text.includes("即刻");
  const isDingdong =
    text.includes("dingdong") ||
    text.includes("叮咚") ||
    text.includes("ddmc");
  const isTaobao =
    text.includes("taobao") ||
    text.includes("淘宝") ||
    text.includes("shangou") ||
    text.includes("闪购");
  const isMeituan =
    text.includes("meituan") ||
    text.includes("美团");
  const isJd =
    text.includes("jd") ||
    text.includes("京东") ||
    text.includes("jingdong");
  const isKeep =
    text.includes("keep") ||
    text.includes("自由运动场") ||
    text.includes("运动健康");
  const isLoom =
    text.includes("loom") ||
    text.includes("视听导演") ||
    text.includes("frameloom");
  const isFliggy =
    text.includes("fliggy") ||
    text.includes("飞猪");
  const isOpenbb =
    text.includes("openbb") ||
    text.includes("投资理财");
  const nameLower = nameValue.trim().toLowerCase();
  const idLower = stringValue(agentId).trim().toLowerCase();
  const isEdenPrimary =
    idLower === "eden" ||
    idLower.startsWith("eden@") ||
    idLower.startsWith("eden-coding-worker") ||
    nameLower === "eden" ||
    nameLower === "eden ai" ||
    nameLower === "eden 工程引擎" ||
    text === "eden" ||
    text.startsWith("eden@") ||
    text.includes("工作台常驻主 ai");
  const isTree =
    text === "tree" ||
    text.startsWith("tree@") ||
    text.includes("知识树园丁");

  const isGenericPlaceholder =
    !avatarValue ||
    avatarValue === "🤖" ||
    avatarValue.startsWith("/icons/default-avatar-");

  const isLegacyEdenAvatar =
    avatarValue === "/avatars/eve.png" ||
    avatarValue === "/avatars/eden.svg";

  const dedicatedAvatar =
    (isEdenPrimary ? "/avatars/eden.png" : "") ||
    (isSecretary ? SECRETARY_WITCH_HAT_AVATAR : "") ||
    (isLifeSteward ? "/avatars/life-steward.png" : "") ||
    (isTree ? "/avatars/tree.png" : "") ||
    (isOpenmaic ? "/avatars/openmaic.png" : "") ||
    (isSmzdm ? "/avatars/smzdm.png" : "") ||
    (isWechat ? "/avatars/wechat.png" : "") ||
    (isScys ? "/avatars/scys.png" : "") ||
    (isJike ? "/avatars/jike.png" : "") ||
    (isDingdong ? "/avatars/dingdong.png" : "") ||
    (isTaobao ? "/avatars/taobao.png" : "") ||
    (isMeituan ? "/avatars/meituan.png" : "") ||
    (isJd ? "/avatars/jd.png" : "") ||
    (isKeep ? "/avatars/keep.png" : "") ||
    (isLoom ? "/avatars/loom.png" : "") ||
    (isFliggy ? "/avatars/fliggy.png" : "") ||
    (isOpenbb ? "/avatars/openbb.png" : "");

  const effectiveAvatar =
    isSecretary
      ? SECRETARY_WITCH_HAT_AVATAR
      : isLifeSteward
        ? "/avatars/life-steward.png"
        : isEdenPrimary && (isGenericPlaceholder || isLegacyEdenAvatar)
          ? "/avatars/eden.png"
          : isGenericPlaceholder && dedicatedAvatar
            ? dedicatedAvatar
            : (avatarValue || dedicatedAvatar);

  const botAvatar = parseBotAvatarUri(effectiveAvatar);
  if (botAvatar) {
    return (
      <div className="w-full h-full flex items-center justify-center p-[6%]">
        <BotAvatarCanvas
          definition={botAvatar.preset.definition}
          color={botAvatar.color}
          followPointer={true}
          size="100%"
        />
      </div>
    );
  }

  if (!imageFailed && isImageAvatar(effectiveAvatar)) {
    const resolved = resolveUserAvatarUrl(effectiveAvatar);
    let displaySrc = resolved;
    if (resolved.startsWith("/avatars/")) {
      const cleanPath = resolved.split("?")[0];
      displaySrc = `${cleanPath}?t=${AVATAR_BUILTIN_CACHE_KEY}`;
    }

    if (useCloudFallback && resolved.startsWith("/avatars/")) {
      displaySrc = `${CLOUD_GATEWAY_URL}${resolved.split("?")[0]}`;
    }

    return (
      <img
        src={displaySrc}
        alt={nameValue}
        className={imageClassName}
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => {
          if (!useCloudFallback && resolved.startsWith("/avatars/") && !resolved.includes("eden.png") && !resolved.includes("secretary") && !resolved.includes("dingdong") && !resolved.includes("jd") && !resolved.includes("taobao") && !resolved.includes("keep") && !resolved.includes("life-steward") && !resolved.includes("meituan") && !resolved.includes("wechat") && !resolved.includes("fliggy")) {
            setUseCloudFallback(true);
          } else {
            setImageFailed(true);
          }
        }}
      />
    );
  }

  return <span className={textClassName}>{avatarFallback(avatarValue, nameValue)}</span>;
}
