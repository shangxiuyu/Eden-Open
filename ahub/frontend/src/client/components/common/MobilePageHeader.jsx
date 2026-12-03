/**
 * [INPUT]: title/subtitle/onBack/right/fixed/className
 * [OUTPUT]: 统一的移动端二级页顶部栏
 * [POS]: common/ 中复用的钱包、Seed、发现子页等页面 header
 * [PROTOCOL]: 变更时同步二级页 header 高度、safe-area、返回和右侧 actions
 */
import React from "react";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { cn } from "@/lib/utils";

export function MobilePageHeader({
  title,
  subtitle,
  onBack,
  backLabel = "返回",
  right,
  fixed = false,
  className,
  titleClassName,
}) {
  return (
    <header
      className={cn(
        "flex items-center gap-3 border-b border-border/40 bg-background/95 backdrop-blur-xl",
        fixed
          ? "fixed left-0 right-0 top-0 z-[80] h-[calc(64px+env(safe-area-inset-top))] px-3 pt-[env(safe-area-inset-top)] md:sticky md:left-auto md:right-auto md:h-14 md:z-40 md:px-4 md:pt-0"
          : "sticky top-0 z-40 h-14 px-4",
        className
      )}
    >
      {onBack ? <MobileBackButton onClick={onBack} label={backLabel} /> : null}
      <div className="min-w-0 flex-1">
        <h1 className={cn("truncate text-[19px] font-bold tracking-tight", titleClassName)}>
          {title}
        </h1>
        {subtitle && (
          <p className="mt-0.5 truncate text-[11px] leading-4 text-muted-foreground">
            {subtitle}
          </p>
        )}
      </div>
      {right ? <div className="shrink-0">{right}</div> : null}
    </header>
  );
}

export default MobilePageHeader;
