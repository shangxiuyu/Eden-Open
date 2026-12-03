/**
 * MentionDropdown - @ 提及下拉列表
 *
 * 当用户输入 @ 时显示可选的 Agent 列表
 */

import React from "react";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { AgentAvatar } from "./AgentAvatar";

interface Agent {
  id: string;
  name: string;
  avatar: string;
  description: string;
  displayName?: string;
  mentionText?: string;
  ownerUserId?: string;
  isMine?: boolean;
}

interface MentionDropdownProps {
  agents: Agent[];
  position?: { bottom: number; left: number };
  onSelect: (agentName: string) => void;
  onClose: () => void;
  filter?: string;
  className?: string;
}

// 特殊项：@所有AI —— 唤醒群内全部 AI 一起响应。
// name 会被原样插入为 "@所有AI "，后端 should_agent_process 识别该别名后让全员响应。
const ALL_MENTION: Agent = {
  id: "__all__",
  name: "所有AI",
  displayName: "所有AI",
  mentionText: "所有AI",
  avatar: "📢",
  description: "@所有 AI 成员，全员一起响应",
};

// 输入这些关键字时也能命中「@所有AI」项
const ALL_MENTION_ALIASES = ["所有ai", "所有人", "所有", "全部", "all", "everyone", "everybody", "ai"];

/**
 * MentionDropdown 组件
 */
export function MentionDropdown({
  agents,
  position,
  onSelect,
  onClose,
  filter = "",
  className = "",
}: MentionDropdownProps) {
  const [selectedIndex, setSelectedIndex] = React.useState(0);
  const dropdownRef = React.useRef<HTMLDivElement>(null);

  // 过滤 Agents，并在顶部置入「@所有AI」特殊项（群内成员 >= 2 才有意义）
  const filteredAgents = React.useMemo(() => {
    const matched = filter
      ? agents.filter((agent) =>
          fuzzyMatchFields(
            [agent.name, agent.displayName || "", agent.description, agent.id],
            filter
          )
        )
      : agents;

    // 是否展示「@所有AI」：无过滤词，或过滤词命中别名/被别名包含
    const showAll =
      agents.length >= 2 &&
      (!filter ||
        fuzzyMatchFields([ALL_MENTION.name, ALL_MENTION.description, ...ALL_MENTION_ALIASES], filter));

    return showAll ? [ALL_MENTION, ...matched] : matched;
  }, [agents, filter]);

  // 过滤结果变化时，把高亮项夹回有效范围
  React.useEffect(() => {
    setSelectedIndex((prev) =>
      prev > filteredAgents.length - 1 ? Math.max(0, filteredAgents.length - 1) : prev
    );
  }, [filteredAgents.length]);

  // 键盘导航
  React.useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSelectedIndex((prev) => (prev < filteredAgents.length - 1 ? prev + 1 : prev));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setSelectedIndex((prev) => (prev > 0 ? prev - 1 : prev));
      } else if (e.key === "Enter") {
        e.preventDefault();
        const selected = filteredAgents[selectedIndex];
        if (selected) {
          onSelect(selected.mentionText || selected.name);
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [filteredAgents, selectedIndex, onSelect, onClose]);

  // 点击外部关闭
  React.useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        onClose();
      }
    };

    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [onClose]);

  if (filteredAgents.length === 0) {
    return null;
  }

  return (
    <div
      ref={dropdownRef}
      className={`z-50 w-64 bg-popover border border-border rounded-lg shadow-xl overflow-hidden text-popover-foreground ${
        position ? "fixed" : "relative"
      } ${className}`}
      style={
        position
          ? {
              bottom: `${position.bottom}px`,
              left: `${position.left}px`,
            }
          : undefined
      }
    >
      <div className="py-1 max-h-64 overflow-y-auto">
        {filteredAgents.map((agent, index) => (
          <button
            key={agent.id}
            onClick={() => onSelect(agent.mentionText || agent.name)}
            className={`w-full px-3 py-2 flex items-center space-x-3 transition-colors ${
              index === selectedIndex
                ? "bg-accent text-accent-foreground"
                : "hover:bg-muted text-popover-foreground"
            }`}
          >
            {/* 头像 */}
            <div className="w-8 h-8 rounded bg-primary/10 flex items-center justify-center text-primary font-bold flex-shrink-0 overflow-hidden">
              <AgentAvatar
                agentId={agent.id}
                avatar={agent.avatar}
                name={agent.name}
                size={32}
                imageClassName="w-full h-full object-cover"
                textClassName="text-base"
              />
            </div>

            {/* 信息 */}
            <div className="flex-1 text-left min-w-0">
              <div className="font-medium text-sm truncate">
                @{agent.displayName || agent.name}
              </div>
              <div className={`text-xs truncate ${
                index === selectedIndex ? "opacity-80" : "text-muted-foreground"
              }`}>
                {agent.description}
              </div>
            </div>
          </button>
        ))}
      </div>

      {/* 提示 */}
      <div className="px-3 py-2 bg-muted/30 border-t border-border">
        <p className="text-xs text-muted-foreground">↑↓ 选择 · Enter 确认 · Esc 取消</p>
      </div>
    </div>
  );
}
