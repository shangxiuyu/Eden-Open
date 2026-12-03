/**
 * [INPUT]: Button props + icon/active/loading/label/className/iconClassName
 * [OUTPUT]: 统一的移动端顶部图标按钮（透明背景、固定点击热区、统一状态）
 * [POS]: common/ 中复用的移动端 header/action icon button
 * [PROTOCOL]: 变更时让返回、搜索、刷新等移动端顶部按钮复用此组件
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function MobileIconButton({
  icon: Icon,
  active = false,
  loading = false,
  label,
  className,
  iconClassName,
  children,
  disabled,
  ...props
}) {
  const title = label || props.title;

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={title}
      title={title}
      disabled={disabled || loading}
      className={cn(
        "h-9 w-9 shrink-0 rounded-full !bg-transparent hover:!bg-transparent active:!bg-transparent disabled:opacity-40",
        active ? "text-foreground" : "text-muted-foreground hover:text-foreground active:text-foreground",
        className
      )}
      {...props}
    >
      {loading ? (
        <Loader2 className={cn("h-5 w-5 animate-spin", iconClassName)} />
      ) : children ? (
        children
      ) : Icon ? (
        <Icon className={cn("h-5 w-5", iconClassName)} />
      ) : null}
    </Button>
  );
}

export default MobileIconButton;
