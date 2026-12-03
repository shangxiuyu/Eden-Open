import React from "react";
import { cn } from "@/lib/utils";

export function UnreadCountBadge({ count, className, max = 99, ...props }) {
  if (!Number.isFinite(count) || count <= 0) {
    return null;
  }

  const displayCount = count > max ? `${max}+` : count;

  return (
    <span
      className={cn(
        "pointer-events-none inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-[#FF3B30] px-1 text-[9px] font-semibold leading-none text-white shadow-[0_1px_3px_rgba(255,59,48,0.28)]",
        className
      )}
      title={`${count} 条未读消息`}
      aria-label={`${count} 条未读消息`}
      {...props}
    >
      {displayCount}
    </span>
  );
}
