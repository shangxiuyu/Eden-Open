import React from "react";
import { ChevronDown, Check, Cloud } from "lucide-react";
import type { Session, AgentDefinition } from "@shared/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  getLifestyleSubAgents,
  switchToLifestyleSubAgent,
  type LifestyleSubAgentItem,
} from "~/utils/lifestyleHub";
import { AgentAvatar } from "@/components/common/AgentAvatar";

interface LifestyleAgentSwitcherProps {
  session: Session;
  agents: AgentDefinition[];
  sessions: Session[];
  activeSessionId: string | null;
  isCloudSession?: boolean;
  onSwitched?: (subAgent: LifestyleSubAgentItem) => void;
}

export function LifestyleAgentSwitcher({
  session,
  agents,
  sessions,
  activeSessionId,
  isCloudSession,
  onSwitched,
}: LifestyleAgentSwitcherProps) {
  const [open, setOpen] = React.useState(false);

  const subAgents = React.useMemo(() => {
    return getLifestyleSubAgents(agents, sessions, activeSessionId);
  }, [agents, sessions, activeSessionId]);

  const activeSubAgent = React.useMemo(() => {
    return subAgents.find((item) => item.isActive);
  }, [subAgents]);

  const handleSelect = (item: LifestyleSubAgentItem) => {
    setOpen(false);
    switchToLifestyleSubAgent(item);
    if (onSwitched) {
      onSwitched(item);
    }
  };

  const currentDisplayName = activeSubAgent?.name || session.name;

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="group flex items-center gap-1.5 px-2 py-1 -ml-1 rounded-lg hover:bg-premium-bg-hover active:bg-premium-bg-hover/80 text-premium-text-primary transition-all duration-150 cursor-pointer select-none outline-none [-webkit-app-region:no-drag]"
          style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          title="点击切换生活大管家及子 AI（淘宝 / 叮咚 / 京东等）"
          aria-label="切换生活子 AI"
        >
          <span className="min-w-0 font-medium text-[15px] sm:text-base truncate text-premium-text-primary">
            {currentDisplayName}
          </span>

          {isCloudSession && (
            <span
              title="当前处于云端模式（弹性云端沙盒）"
              className="inline-flex items-center shrink-0 select-none cursor-help"
            >
              <Cloud
                size={15}
                className="text-sky-400 fill-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.12)]"
              />
            </span>
          )}

          <ChevronDown
            size={14}
            className={`text-premium-text-tertiary group-hover:text-primary transition-transform duration-200 shrink-0 ${
              open ? "rotate-180 text-primary" : ""
            }`}
          />
        </button>
      </DropdownMenuTrigger>

      <DropdownMenuContent
        align="start"
        sideOffset={6}
        className="w-[280px] sm:w-[320px] p-1.5 rounded-xl border border-premium-border/80 bg-premium-bg-secondary shadow-2xl overflow-hidden z-50 animate-in fade-in-80 zoom-in-95 duration-150"
      >
        {/* 子 AI 列表 */}
        <div className="space-y-0.5 max-h-[380px] overflow-y-auto nice-scrollbar">
          {subAgents.map((item) => {
            const isSelected = item.isActive;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => handleSelect(item)}
                className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left transition-colors cursor-pointer ${
                  isSelected
                    ? "bg-primary/12 text-primary font-medium"
                    : "hover:bg-premium-bg-hover text-premium-text-primary"
                }`}
              >
                {/* 智能体头像 */}
                <div className="size-8 rounded-lg overflow-hidden shrink-0 bg-muted/20 flex items-center justify-center shadow-xs">
                  <AgentAvatar
                    agentId={item.agentId}
                    avatar={item.avatar}
                    name={item.name}
                    size={32}
                    imageClassName="w-full h-full object-contain p-0.5"
                    textClassName="text-xs font-semibold"
                  />
                </div>

                {/* 智能体名称与能力描述 */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs sm:text-[13px] font-medium truncate">
                      {item.name}
                    </span>
                    {!item.isHub && item.tag && (
                      <span className="text-[9.5px] px-1 py-0.2 rounded font-normal shrink-0 bg-muted text-premium-text-tertiary">
                        {item.tag}
                      </span>
                    )}
                  </div>
                  <p className="text-[10.5px] text-premium-text-tertiary truncate leading-tight mt-0.5">
                    {item.subtitle}
                  </p>
                </div>

                {/* 当前激活勾选标记 */}
                {isSelected && (
                  <Check size={15} className="text-primary shrink-0 stroke-[2.5]" />
                )}
              </button>
            );
          })}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
