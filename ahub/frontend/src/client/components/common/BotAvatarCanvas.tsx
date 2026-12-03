import React, { useEffect, useRef } from "react";
import type { AvatarDefinition, AvatarMotion } from "open-bot-avatar";
import { mountAvatar, type MountedAvatar } from "open-bot-avatar/dom";
import { cn } from "@/lib/utils";

export interface BotAvatarCanvasProps {
  definition: AvatarDefinition;
  color?: string;
  eyeColor?: string;
  mood?: AvatarMotion;
  depth?: number;
  followPointer?: boolean;
  still?: boolean;
  view?: { yaw: number; pitch: number };
  size?: number | string;
  className?: string;
}

export const BotAvatarCanvas = React.memo(function BotAvatarCanvas({
  definition,
  color = "#ff5a36",
  eyeColor = "#151515",
  mood = "idle",
  depth = 9,
  followPointer = true,
  still = false,
  view,
  size = "100%",
  className,
}: BotAvatarCanvasProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<MountedAvatar | null>(null);

  useEffect(() => {
    if (!hostRef.current) return;
    instanceRef.current = mountAvatar(hostRef.current, {
      definition,
      color,
      eyeColor,
      mood,
      depth,
      followPointer,
      still,
      view,
      label: definition.name,
    });
    return () => {
      instanceRef.current?.destroy();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    instanceRef.current?.update({
      definition,
      color,
      eyeColor,
      mood,
      depth,
      followPointer,
      still,
      view,
      label: definition.name,
    });
  }, [definition, color, eyeColor, mood, depth, followPointer, still, view]);

  const sizeStyle =
    typeof size === "number"
      ? { width: size, height: size }
      : { width: size, height: size };

  return (
    <div
      ref={hostRef}
      style={sizeStyle}
      className={cn("aspect-square flex items-center justify-center select-none", className)}
    />
  );
});

export default BotAvatarCanvas;
