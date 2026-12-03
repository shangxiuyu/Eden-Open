/**
 * [INPUT]: Input props + icon + clear button
 * [OUTPUT]: 统一的带前置图标搜索输入框
 * [POS]: common/ 中复用的搜索框外壳
 * [PROTOCOL]: 变更时同步替换页面内重复的搜索输入结构
 */

import { Search, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export function SearchField({
  value,
  onChange,
  placeholder,
  className,
  containerStyle,
  inputClassName,
  onClear,
  icon = Search,
  iconClassName,
  clearAriaLabel = "清空搜索",
  style,
  ...props
}) {
  const Icon = icon;
  const inputStyle = {
    backgroundColor: "transparent",
    boxShadow: "none",
    ...style,
  };

  return (
    <div
      className={cn(
        "flex items-center gap-2 px-3 h-9 rounded-lg bg-premium-bg-main border border-premium-border/60 focus-within:border-premium-primary/70 transition-colors",
        className
      )}
      style={containerStyle}
    >
      <Icon size={15} className={cn("text-premium-text-tertiary flex-shrink-0", iconClassName)} />
      <Input
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        className={cn(
          "flex-1 h-auto border-none bg-transparent px-0 py-0 text-sm shadow-none focus-visible:ring-0 focus-visible:ring-offset-0",
          inputClassName
        )}
        style={inputStyle}
        {...props}
      />
      {value && onClear && (
        <button
          type="button"
          onClick={onClear}
          className="text-premium-text-tertiary hover:text-premium-text-primary"
          aria-label={clearAriaLabel}
          title={clearAriaLabel}
        >
          <X size={13} />
        </button>
      )}
    </div>
  );
}

export default SearchField;
