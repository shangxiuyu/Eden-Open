/**
 * [INPUT]: @/components/ui/button、lucide-react
 * [OUTPUT]: AgentPickerDialog —— 一个多选确认弹窗，用于「添加到 / 从 …移除」这类批量操作
 * [POS]: common/ 通用组件，被 SkillsConfigPage / McpsPage 的详情弹窗复用（添加/删除二次确认）
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { X, Check } from "lucide-react";
import { MODAL_LAYER_CLASS, ModalPortal } from "@/components/ui/ModalPortal";
import { AgentAvatar } from "@/components/common/AgentAvatar";

/** 列表项头像：已识别品牌优先使用标准 SVG。 */
function ItemAvatar({ agentId, agentType, avatar, label, url }) {
  return (
    <div className="w-6 h-6 rounded-md overflow-hidden bg-muted/50 border border-border/40 flex items-center justify-center flex-shrink-0 text-[12px]">
      <AgentAvatar
        agentId={agentId}
        agentType={agentType}
        avatar={avatar}
        name={label}
        url={url}
        size={24}
        imageClassName="w-full h-full object-cover"
        textClassName="text-[12px]"
      />
    </div>
  );
}

/**
 * 多选确认弹窗。
 *  props:
 *   - title / subtitle：标题与副标题
 *   - items: [{ key, label, avatar?, agentId?, agentType?, url?, accentClass?, hint? }]
 *   - emptyText：无可选项时的占位文案
 *   - actions: [{ id, label, icon?, danger?, requireSelection?=true }]
 *              每个 action 渲染一个底部按钮；点击时回调 onConfirm(action.id, 选中的 key 数组)。
 *   - busy：操作进行中（禁用按钮 + 显示 loading 文案由调用方控制）
 *   - onConfirm(actionId, keys)
 *   - onClose()
 *
 * @param {{
 *   title: string,
 *   subtitle?: string,
 *   items?: Array<{key: string, label: string, avatar?: string, agentId?: string, agentType?: string, url?: string, accentClass?: string, hint?: string}>,
 *   emptyText?: string,
 *   actions?: Array<{id: string, label: string, icon?: import("react").ReactNode, danger?: boolean, requireSelection?: boolean}>,
 *   busy?: boolean,
 *   onConfirm?: (actionId: string, selectedKeys: string[]) => void,
 *   onClose: () => void,
 * }} props
 */
export default function AgentPickerDialog({
  title,
  subtitle,
  items = [],
  emptyText = "没有可操作的对象",
  actions = [],
  busy = false,
  onConfirm,
  onClose,
}) {
  const [selected, setSelected] = useState(() => new Set());
  const allKeys = items.map((i) => i.key);
  const allSelected = items.length > 0 && selected.size === items.length;

  const toggle = (k) =>
    setSelected((s) => {
      const n = new Set(s);
      n.has(k) ? n.delete(k) : n.add(k);
      return n;
    });
  const toggleAll = () =>
    setSelected(() => (allSelected ? new Set() : new Set(allKeys)));

  const none = selected.size === 0;

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/50 backdrop-blur-sm animate-in fade-in duration-150`}
        onClick={onClose}
      >
      <div
        className="w-[90vw] max-w-md max-h-[80vh] flex flex-col rounded-2xl bg-popover border border-premium-border shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between px-5 pt-5 pb-3 border-b border-border/40">
          <div className="min-w-0">
            <h3 className="font-bold text-base truncate">{title}</h3>
            {subtitle && <p className="text-[12px] text-muted-foreground mt-0.5">{subtitle}</p>}
          </div>
          <button
            onClick={onClose}
            className="w-7 h-7 rounded-lg flex items-center justify-center text-muted-foreground hover:bg-muted flex-shrink-0"
          >
            <X size={16} />
          </button>
        </div>

        {/* 列表 */}
        <div className="flex-1 overflow-y-auto px-3 py-2 nice-scrollbar">
          {items.length === 0 ? (
            <div className="text-sm text-muted-foreground text-center py-8">{emptyText}</div>
          ) : (
            <>
              {items.length > 1 && (
                <button
                  onClick={toggleAll}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[12px] text-muted-foreground hover:bg-muted/50 transition-colors"
                >
                  <span
                    className={`w-4 h-4 rounded border flex items-center justify-center flex-shrink-0 ${
                      allSelected
                        ? "bg-[var(--color-primary)] border-[var(--color-primary)] text-[var(--color-primary-foreground)]"
                        : "border-muted-foreground/40"
                    }`}
                  >
                    {allSelected && <Check className="w-3 h-3" />}
                  </span>
                  {allSelected ? "取消全选" : "全选"}
                </button>
              )}
              {items.map((it) => {
                const on = selected.has(it.key);
                return (
                  <button
                    key={it.key}
                    onClick={() => toggle(it.key)}
                    className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-sm transition-colors ${
                      on ? "bg-[var(--color-primary)]/10" : "hover:bg-muted/50"
                    }`}
                  >
                    <span
                      className={`w-4 h-4 rounded border flex items-center justify-center flex-shrink-0 ${
                        on
                          ? "bg-[var(--color-primary)] border-[var(--color-primary)] text-[var(--color-primary-foreground)]"
                          : "border-muted-foreground/40"
                      }`}
                    >
                      {on && <Check className="w-3 h-3" />}
                    </span>
                    <ItemAvatar
                      agentId={it.agentId || it.key}
                      agentType={it.agentType}
                      avatar={it.avatar}
                      label={it.label}
                      url={it.url}
                    />
                    <span className="flex-1 text-left min-w-0">
                      <span
                        className={`block truncate ${
                          it.accentClass ? `px-1.5 rounded ${it.accentClass}` : ""
                        }`}
                        style={it.accentClass ? { display: "inline-block" } : undefined}
                      >
                        {it.label}
                      </span>
                      {it.hint && (
                        <span className="block text-[11px] text-muted-foreground/70 truncate">{it.hint}</span>
                      )}
                    </span>
                  </button>
                );
              })}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-border/40 flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={onClose} className="h-9 rounded-xl">
            取消
          </Button>
          {items.length > 0 &&
            actions.map((a) => {
              const disabled = busy || (a.requireSelection !== false && none);
              return (
                <Button
                  key={a.id}
                  variant="outline"
                  disabled={disabled}
                  onClick={() => onConfirm?.(a.id, Array.from(selected))}
                  className={`h-9 rounded-xl gap-1.5 font-bold ${
                    a.danger
                      ? "text-red-500 hover:text-red-600 hover:bg-red-500/10 border-red-500/30"
                      : ""
                  }`}
                >
                  {a.icon}
                  {a.label}
                  {!none && a.requireSelection !== false ? `（${selected.size}）` : ""}
                </Button>
              );
            })}
        </div>
      </div>
      </div>
    </ModalPortal>
  );
}
