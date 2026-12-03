/**
 * [INPUT]: 依赖 React, @/constants/userAvatar (resolveUserAvatarUrl, getDefaultUserAvatar), @/lib/utils (cn)
 * [OUTPUT]: 对外提供统一的人类用户/好友头像组件 UserAvatar
 * [POS]: components/common/UserAvatar.tsx
 * [ROLE]: 统一全站人类头像渲染（自己、好友、群成员、名片、通讯录），内聚公网解析与确定性彩色水果默认头像降级，彻底终结黑块方块与 404
 */

import React, { useState, useEffect } from "react";
import { resolveUserAvatarUrl, getDefaultUserAvatar } from "@/constants/userAvatar";
import { parseBotAvatarUri } from "@/constants/botAvatars";
import { BotAvatarCanvas } from "@/components/common/BotAvatarCanvas";
import { cn } from "@/lib/utils";

export interface UserAvatarProps {
  avatar?: string | null;
  name?: string;
  userId?: string;
  size?: number | string;
  shape?: "square" | "circle";
  className?: string;
  imgClassName?: string;
  onClick?: (e: React.MouseEvent) => void;
  title?: string;
}

export const UserAvatar = React.memo(function UserAvatar({
  avatar,
  name,
  userId,
  size = 36,
  shape = "square",
  className,
  imgClassName,
  onClick,
  title,
}: UserAvatarProps) {
  const [hasError, setHasError] = useState(false);

  const resolvedUrl = resolveUserAvatarUrl(avatar);
  const fallbackUrl = getDefaultUserAvatar(userId || name);
  const botAvatar = parseBotAvatarUri(avatar);

  // 当外部传入的头像地址变化时重置错误状态
  useEffect(() => {
    setHasError(false);
  }, [resolvedUrl]);

  const displaySrc = (!hasError && resolvedUrl) ? resolvedUrl : fallbackUrl;
  const isCircle = shape === "circle";
  const sizeStyle = typeof size === "number" ? { width: size, height: size } : { width: size, height: size };

  if (botAvatar) {
    return (
      <div
        onClick={onClick}
        title={title || name || botAvatar.preset.label}
        style={sizeStyle}
        className={cn(
          "relative overflow-hidden bg-muted/20 shrink-0 select-none flex items-center justify-center border border-border/40 p-1",
          isCircle ? "rounded-full" : "rounded-md",
          onClick && "cursor-pointer hover:opacity-90 transition-opacity",
          className
        )}
      >
        <BotAvatarCanvas
          definition={botAvatar.preset.definition}
          color={botAvatar.color}
          followPointer={true}
          size="100%"
        />
      </div>
    );
  }

  return (
    <div
      onClick={onClick}
      title={title || name || "用户头像"}
      style={sizeStyle}
      className={cn(
        "relative overflow-hidden bg-muted/20 shrink-0 select-none flex items-center justify-center border border-border/40",
        isCircle ? "rounded-full" : "rounded-md",
        onClick && "cursor-pointer hover:opacity-90 transition-opacity",
        className
      )}
    >
      <img
        src={displaySrc}
        alt={name || "用户"}
        onError={() => {
          if (!hasError && resolvedUrl) {
            setHasError(true);
          }
        }}
        className={cn("w-full h-full object-cover block", imgClassName)}
      />
    </div>
  );
});

export default UserAvatar;
