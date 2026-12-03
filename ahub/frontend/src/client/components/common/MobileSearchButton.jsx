/**
 * [INPUT]: Button props + active/className/iconClassName/label
 * [OUTPUT]: 统一的移动端搜索图标按钮（透明背景、固定点击热区）
 * [POS]: common/ 中复用的移动端标题栏搜索入口
 * [PROTOCOL]: 变更时同步替换页面内零散搜索图标
 */
import React from "react";
import { Search } from "lucide-react";
import { MobileIconButton } from "@/components/common/MobileIconButton";

export function MobileSearchButton({
  active = false,
  className = "",
  iconClassName = "",
  label = "搜索",
  ...props
}) {
  return (
    <MobileIconButton
      icon={Search}
      active={active}
      label={label}
      className={className}
      iconClassName={iconClassName}
      {...props}
    />
  );
}

export default MobileSearchButton;
