import { useState, useEffect, useRef, useMemo } from "react";
import {
  Search,
  ChevronDown,
  Check,
  X,
  ArrowUp,
} from "lucide-react";
import { useEdenStore } from "../../store/useEdenStore";
import { ChatWindow } from "../layout/ChatWindow";
import { ModelSwitcher } from "./ModelSwitcher";
import { isFavoritesContactAgent } from "~/constants/favoritesContact";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { AgentAvatar } from "@/components/common/AgentAvatar";

interface HomeViewProps {
  onSendMessage: (content: string, agentId?: string) => void;
  activeSessionId?: string | null;
}

export function HomeView({ onSendMessage, activeSessionId }: HomeViewProps) {
  const agents = useEdenStore((state) => state.agents);
  const [selectedAgentIds, setSelectedAgentIds] = useState<string[]>([]);
  const [searchTerm, setSearchTerm] = useState("");
  const [showAgentGrid, setShowAgentGrid] = useState(false);
  const [inputValue, setInputValue] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [sentContent, setSentContent] = useState("");
  const [transitionComplete, setTransitionComplete] = useState(false);
  const gridRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  // Initial check for transition completion
  useEffect(() => {
    if (isSending) {
      const timer = setTimeout(() => {
        setTransitionComplete(true);
      }, 800); // Wait for animation (700ms) + buffer
      return () => clearTimeout(timer);
    }
  }, [isSending]);

  // Reset state when activeSessionId is cleared
  useEffect(() => {
    if (!activeSessionId) {
      setIsSending(false);
      setTransitionComplete(false);
      setSentContent("");
      // inputValue is already managed by user input, but we might want to clear it if we just sent
    }
  }, [activeSessionId]);

  // Set default selected agent when agents are loaded
  useEffect(() => {
    if (agents.length > 0 && selectedAgentIds.length === 0) {
      // Prefer universal agent first, then orchestrator
      const universal = agents.find((a) => a.id === "universal");
      const orchestrator = agents.find((a) => a.id === "orchestrator");
      const firstChatAgent = agents.find((a) => !isFavoritesContactAgent(a));

      if (universal) {
        setSelectedAgentIds([universal.id]);
      } else if (orchestrator) {
        setSelectedAgentIds([orchestrator.id]);
      } else if (firstChatAgent || agents[0]) {
        setSelectedAgentIds([(firstChatAgent || agents[0]).id]);
      }
    }
  }, [agents, selectedAgentIds.length]);

  // Handle click outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        gridRef.current &&
        !gridRef.current.contains(event.target as Node) &&
        triggerRef.current &&
        !triggerRef.current.contains(event.target as Node)
      ) {
        setShowAgentGrid(false);
      }
    };

    if (showAgentGrid) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [showAgentGrid]);

  const chatAgents = useMemo(() => agents.filter((a) => !isFavoritesContactAgent(a)), [agents]);
  const selectedAgents = useMemo(() => chatAgents.filter((a) => selectedAgentIds.includes(a.id)), [chatAgents, selectedAgentIds]);
  const filteredAgents = useMemo(
    () =>
      chatAgents.filter(
        (a) => fuzzyMatchFields([a.name, a.description], searchTerm)
      ),
    [chatAgents, searchTerm]
  );

  const handleSend = () => {
    if (inputValue.trim() && selectedAgentIds.length > 0) {
      // Start animation first
      setIsSending(true);
      setSentContent(inputValue);

      // Invoke callback
      onSendMessage(inputValue, selectedAgentIds.join(","));

      // Clear input but don't reset state immediately as we want to show the transition
      setInputValue("");
    }
  };

  const toggleAgent = (agentId: string) => {
    setSelectedAgentIds((prev) =>
      prev.includes(agentId)
        ? prev.length > 1
          ? prev.filter((id) => id !== agentId)
          : prev
        : [...prev, agentId]
    );
  };

  if (activeSessionId && (!isSending || transitionComplete)) {
    return <ChatWindow sessionId={activeSessionId} />;
  }

  return (
    <div className="relative flex h-full flex-col overflow-hidden bg-background px-4 sm:px-6">
      {/* Top Spacer - transitions from 1 to 1 (stays expanding) but effectively pushes content down as bottom shrinks */}
      <div className="flex-1 transition-all duration-700 ease-in-out" />

      <div className="z-10 mx-auto w-full max-w-[720px] transition-all duration-700 ease-in-out">

        {/* Sent Message Preview */}
        <div
          className={`transition-all duration-500 ease-in-out mb-6 flex justify-end ${
            isSending
              ? "opacity-100 translate-y-0"
              : "opacity-0 translate-y-[20px] h-0 overflow-hidden"
          }`}
        >
          {isSending && (
            <div className="max-w-[85%] rounded-xl rounded-tr-sm bg-primary px-5 py-3 text-[15px] leading-relaxed text-primary-foreground animate-in fade-in slide-in-from-bottom-4 duration-500">
              {sentContent}
            </div>
          )}
        </div>

        <div
          className={`group relative transition-all duration-700 ease-in-out
                        ${
                          isSending
                            ? "rounded-none border-t border-border shadow-[0_-4px_20px_-10px_rgba(0,0,0,0.05)]"
                            : "rounded-xl border border-border bg-card shadow-[0_16px_40px_-28px_rgba(15,23,42,0.45)]"
                        }`}
          style={{
            maxWidth: isSending ? "100%" : "42rem",
            width: "100%",
          }}
        >
          <div
            className={`mx-auto transition-all duration-700 ${isSending ? "max-w-4xl p-4" : "w-full"}`}
          >
            {/* 输入框区域 */}
            <div
              className={`flex items-start transition-all duration-700 
                            ${
                              isSending
                                ? "space-x-0 rounded-lg border border-border bg-muted/60 px-4 py-2"
                                : "space-x-0 border-transparent bg-transparent px-4 pb-3 pt-4 sm:px-5 sm:pt-5"
                            }`}
            >
              <textarea
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
                placeholder={isSending ? "继续输入..." : "询问任何内容，或者 @ 一个 Agent..."}
                className={`flex-1 bg-transparent border-none outline-none focus:outline-none resize-none text-foreground placeholder:text-muted-foreground focus:ring-0 transition-all duration-700
                                    ${isSending ? "min-h-[56px] text-[15px] py-2" : "min-h-[72px] max-h-[200px] text-base leading-6 py-0"}`}
                disabled={isSending}
              />
            </div>
          </div>

          {/* 底部工具条 */}
          <div
            className={`flex flex-wrap items-center justify-between gap-3 border-t border-border bg-muted/45 px-4 py-3 transition-all duration-300 sm:px-5
                        ${isSending ? "h-0 overflow-hidden border-0 py-0 opacity-0" : "rounded-b-xl"}`}
          >
            <div className="flex min-w-0 items-center gap-2">
              {/* Model Switcher */}
              <ModelSwitcher variant="chat" />

              {/* Agent 选择入口 */}
              <div className="relative">
                <button
                  ref={triggerRef}
                  onClick={() => setShowAgentGrid(!showAgentGrid)}
                  className="flex h-9 max-w-[190px] items-center gap-2 rounded-lg border border-border bg-card px-3 text-sm font-medium text-foreground transition-colors hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20"
                >
                  <div className="flex -space-x-2 mr-1">
                    {selectedAgents.slice(0, 3).map((agent, index) => (
                      <div
                        key={agent.id}
                        className="relative flex h-5 w-5 items-center justify-center overflow-hidden rounded-full border border-card bg-primary/10 ring-2 ring-card"
                        style={{ zIndex: selectedAgents.length - index }}
                      >
                        <AgentAvatar
                          agentId={agent.id}
                          agentType={agent.type}
                          avatar={agent.avatar}
                          name={agent.name}
                          url={typeof agent.metadata?.url === "string" ? agent.metadata.url : undefined}
                          size={20}
                          imageClassName="w-full h-full object-cover"
                          brandClassName="p-0.5"
                          textClassName="text-[10px] text-primary"
                        />
                      </div>
                    ))}
                  </div>
                  <span className="max-w-[120px] truncate">
                    {selectedAgents.length === 1
                      ? selectedAgents[0].name
                      : `${selectedAgents[0]?.name || ""} + ${selectedAgents.length - 1}`}
                  </span>
                  <ChevronDown
                    size={14}
                    className={`transition-transform duration-200 ${showAgentGrid ? "rotate-180" : ""}`}
                  />
                </button>

                {/* Agent 选择网格 */}
                {showAgentGrid && (
                  <div
                    ref={gridRef}
                    className="absolute bottom-full left-0 z-50 mb-3 w-[min(320px,calc(100vw-2rem))] rounded-xl border border-border bg-popover p-3 text-popover-foreground shadow-[0_18px_45px_-20px_rgba(15,23,42,0.35)] animate-in fade-in slide-in-from-bottom-2 duration-200"
                  >
                    <div className="flex items-center justify-between mb-3 border-b border-border pb-2">
                      <div className="text-xs font-medium text-muted-foreground">
                        选择群聊成员
                      </div>
                      <div className="text-[11px] font-medium text-primary">
                        {selectedAgentIds.length} 已选
                      </div>
                    </div>

                    {/* 搜索框 */}
                    <div className="relative mb-3">
                      <Search
                        size={14}
                        className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"
                      />
                      <input
                        type="text"
                        placeholder="搜索 Agent..."
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        className="w-full rounded-lg border border-border bg-muted/60 py-1.5 pl-8 pr-8 text-xs outline-none focus:border-primary/50"
                      />
                      {searchTerm && (
                        <button
                          onClick={() => setSearchTerm("")}
                          className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-primary"
                        >
                          <X size={14} />
                        </button>
                      )}
                    </div>

                    <div className="grid grid-cols-1 gap-1 max-h-72 overflow-y-auto pr-1 eden-scrollbar">
                      {filteredAgents.map((agent) => {
                        const isSelected = selectedAgentIds.includes(agent.id);
                        return (
                          <button
                            key={agent.id}
                            onClick={() => toggleAgent(agent.id)}
                            className={`flex items-center space-x-3 rounded-lg p-2 transition-colors ${isSelected ? "bg-primary/10 text-primary" : "hover:bg-muted"}`}
                          >
                            <div className="w-10 h-10 rounded-lg bg-muted flex items-center justify-center overflow-hidden flex-shrink-0">
                              <AgentAvatar
                                agentId={agent.id}
                                agentType={agent.type}
                                avatar={agent.avatar}
                                name={agent.name}
                                url={typeof agent.metadata?.url === "string" ? agent.metadata.url : undefined}
                                size={40}
                                imageClassName="w-full h-full object-cover"
                                brandClassName="p-1"
                                textClassName="font-bold"
                              />
                            </div>
                            <div className="text-left flex-1 min-w-0">
                              <div className="truncate text-sm font-medium">{agent.name}</div>
                              <div className="truncate text-[10px] text-muted-foreground">
                                {agent.description}
                              </div>
                            </div>
                            {isSelected && <Check size={16} />}
                          </button>
                        );
                      })}
                      {filteredAgents.length === 0 && (
                        <div className="py-8 text-center text-xs text-muted-foreground italic">
                          未找到匹配的 Agent
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>

            <button
              onClick={handleSend}
              disabled={!inputValue.trim()}
              className={`flex h-9 items-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/25 ${
                inputValue.trim()
                  ? "bg-primary text-primary-foreground hover:brightness-95"
                  : "cursor-not-allowed bg-muted text-muted-foreground opacity-70"
              }`}
            >
              <span>发送</span>
              <ArrowUp size={15} strokeWidth={2.2} aria-hidden="true" />
            </button>
          </div>
        </div>

      </div>

      {/* Bottom Spacer - Shrinks when sending to push content to bottom */}
      <div
        className={`transition-all duration-700 ease-in-out min-h-[20px] ${
          isSending ? "flex-[0.01]" : "flex-[1]"
        }`}
      />
    </div>
  );
}
