/**
 * [INPUT]: Button props + optional className/iconClassName/label
 * [OUTPUT]: 统一的移动端返回图标按钮（透明背景、固定点击热区）
 * [POS]: common/ 中复用的二级页返回按钮
 * [PROTOCOL]: 变更时同步替换页面内零散返回图标
 */
import React from "react";
import { ChevronLeft } from "lucide-react";
import { MobileIconButton } from "@/components/common/MobileIconButton";

export function MobileBackButton({
  className = "",
  iconClassName = "",
  label = "返回",
  children = null,
  ...props
}) {
  return (
    <MobileIconButton
      icon={ChevronLeft}
      active
      label={label}
      className={className}
      iconClassName={iconClassName}
      {...props}
    >
      {children}
    </MobileIconButton>
  );
}

export default MobileBackButton;
