import React from "react";
import { useNavigate } from "react-router-dom";
import { Coins, Wallet, ArrowRight } from "lucide-react";

/**
 * 判断一条消息是否属于 Token 额度不足错误
 */
export function isTokenExhaustedMessage(message: any): boolean {
  if (!message) return false;
  const meta = message.metadata || {};
  if (
    meta.is_token_exhausted ||
    meta.token_error ||
    meta.error_type === "eden_token_exhausted" ||
    meta.token_exhausted
  ) {
    return true;
  }

  const content = typeof message.content === "string" ? message.content : "";
  if (!content) return false;

  const lower = content.toLowerCase();
  return (
    content.includes("Eden Token 额度不足") ||
    content.includes("Token 额度已用尽") ||
    content.includes("Token 额度不足以启动本次对话") ||
    content.includes("Token 额度不足中断") ||
    content.includes("【Eden 平台提醒】") ||
    content.includes("【eden 平台提醒】") ||
    content.includes("您的 Eden Token 额度不足") ||
    lower.includes("eden_token_exhausted") ||
    (lower.includes("stream disconnected") && (lower.includes("token") || lower.includes("eden")))
  );
}

/**
 * 清洗 CLI 杂质或报错前缀，提炼纯净的平台提醒文案
 */
export function cleanTokenExhaustedNotice(rawText: string): string {
  if (!rawText || typeof rawText !== "string") {
    return "⚠️ 【Eden 平台提醒】本次对话因 Token 额度不足中断。\n\n为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。";
  }

  // 0. 清除 ANSI 转义序列及首尾多余空白
  const textWithoutAnsi = rawText.replace(/\u001b\[[0-9;]*[a-zA-Z]/g, "").trim();

  // 1. 如果包含精准的余额和所需额度数值，统一提取并格式化为标准文案
  // 匹配类似：当前余额：0 Token，本次调用至少需要 50 Token
  const balanceMatch = textWithoutAnsi.match(/当前余额[：:]\s*([0-9,]+)\s*Token.*?至少需要\s*([0-9,]+)\s*Token/i);
  if (balanceMatch) {
    const balance = balanceMatch[1];
    const minNeeded = balanceMatch[2];
    return `⚠️ 【Eden 平台提醒】您的 Eden Token 额度不足以启动本次对话（当前余额：${balance} Token，本次调用至少需要 ${minNeeded} Token）。\n\n为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。`;
  }

  // 2. 提取标准【Eden 平台提醒】单份文案（非贪婪匹配到引导充值句结束或第一句完整提示）
  // 避免匹配 CLI 客户端重试（Reconnecting... 1/2、stream disconnected）造成的多次重复
  const singleNoticeMatch = textWithoutAnsi.match(/(?:⚠️\s*)?【Eden 平台提醒】[\s\S]*?(?:请前往「Token 钱包」充值后继续畅享对话[。.]?|Token 额度不足以启动本次对话[^）\n)]*|Token 额度不足中断[。.]?)/i);
  if (singleNoticeMatch) {
    let extracted = singleNoticeMatch[0].trim();
    // 移除 markdown 错误代码块包裹如 ```\n 等，以及尾部可能残留的单边括号
    extracted = extracted
      .replace(/^```[a-z]*\s*/i, "")
      .replace(/\s*```$/i, "")
      .replace(/[)）]$/, "")
      .trim();
    if (!extracted.startsWith("⚠️")) {
      extracted = "⚠️ " + extracted;
    }
    if (!extracted.includes("请前往「Token 钱包」充值后继续畅享对话")) {
      extracted += "\n\n为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。";
    }
    return extracted;
  }

  // 3. 兜底标准提示
  return "⚠️ 【Eden 平台提醒】本次对话因 Token 额度不足中断。\n\n为保障服务顺畅，请前往「Token 钱包」充值后继续畅享对话。";
}

interface TokenExhaustedCardProps {
  content?: string;
  className?: string;
}

/**
 * Eden Token 额度不足卡片组件（对标图3样式）
 */
export const TokenExhaustedCard: React.FC<TokenExhaustedCardProps> = ({
  content = "",
  className = "",
}) => {
  const navigate = useNavigate();
  const displayNotice = cleanTokenExhaustedNotice(content);

  return (
    <div
      className={`rounded-2xl border border-amber-500/35 bg-gradient-to-br from-amber-500/12 via-amber-500/5 to-transparent p-4 sm:p-4.5 text-foreground shadow-sm max-w-lg min-w-[280px] ${className}`}
    >
      <div className="flex items-center gap-2 text-amber-600 dark:text-amber-400 font-semibold text-sm mb-2">
        <Coins className="size-4.5 flex-shrink-0 text-amber-500 animate-pulse" />
        <span>Eden Token 额度不足</span>
      </div>
      <div className="text-xs sm:text-[13px] text-muted-foreground leading-relaxed mb-3.5 whitespace-pre-wrap">
        {displayNotice}
      </div>
      <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-amber-500/20">
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            navigate("/wallet?action=recharge");
          }}
          className="inline-flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-gradient-to-r from-amber-500 to-orange-500 hover:from-amber-600 hover:to-orange-600 text-white font-medium text-xs shadow-sm shadow-amber-500/25 transition-all cursor-pointer active:scale-95"
        >
          <Wallet size={13} />
          <span>前往 Token 钱包充值</span>
          <ArrowRight size={12} className="ml-0.5" />
        </button>
        <span className="text-[11px] text-muted-foreground/75">
          开箱即用 · 充值后即可畅聊
        </span>
      </div>
    </div>
  );
};

export default TokenExhaustedCard;
