/**
 * [INPUT]: 依赖 react、@/lib/utils
 * [OUTPUT]: 对外提供 Input 组件（微拟物风格）
 * [POS]: components/ui 的表单输入组件，内凹阴影效果
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import * as React from "react";
import { cn } from "@/lib/utils";

const Input = React.forwardRef(({ className, type, ...props }, ref) => {
  return (
    <input
      type={type}
      className={cn(
        "flex h-9 sm:h-10 w-full rounded-xl border border-input/60 px-3.5 py-2 text-sm",
        "bg-muted/20 hover:bg-muted/30 focus:bg-background text-foreground placeholder:text-muted-foreground/70",
        "transition-all duration-150 shadow-2xs",
        "focus-visible:outline-none focus-visible:border-primary/70 focus-visible:ring-2 focus-visible:ring-primary/20",
        "disabled:cursor-not-allowed disabled:opacity-50",
        "file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground",
        className
      )}
      ref={ref}
      {...props}
    />
  );
});
Input.displayName = "Input";

export { Input };
