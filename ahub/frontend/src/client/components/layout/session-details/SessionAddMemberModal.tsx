import React from "react";
import { Search } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { ModalPortal, MODAL_LAYER_CLASS } from "@/components/ui/ModalPortal";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { Button } from "@/components/ui/button";
import type { AgentDefinition } from "@shared/types";

export interface SessionAddMemberModalProps {
  open: boolean;
  onClose: () => void;
  pendingMemberIds: Set<string>;
  togglePendingMember: (agentId: string) => void;
  addMemberQuery: string;
  setAddMemberQuery: (query: string) => void;
  filteredAddableAgents: AgentDefinition[];
  addableAgents: AgentDefinition[];
  handleAddMembers: () => void;
}

export function SessionAddMemberModal({
  open,
  onClose,
  pendingMemberIds,
  togglePendingMember,
  addMemberQuery,
  setAddMemberQuery,
  filteredAddableAgents,
  addableAgents,
  handleAddMembers,
}: SessionAddMemberModalProps) {
  return (
    <AnimatePresence>
      {open && (
        <ModalPortal>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/50 backdrop-blur-sm`}
            onClick={onClose}
          >
            <div
              className="w-full max-w-sm mx-4 rounded-2xl bg-background border border-border shadow-2xl overflow-hidden"
              style={{ backgroundColor: "var(--color-background)" }}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="px-5 py-4 border-b border-border flex items-center justify-between">
                <span className="text-[15px] font-bold text-foreground">添加成员</span>
                <span className="text-[12px] text-muted-foreground">{pendingMemberIds.size} 已选</span>
              </div>

              <div className="px-3 pt-3">
                <div className="h-9 bg-premium-bg-secondary/45 rounded-md px-3 text-sm text-premium-text-tertiary flex items-center gap-2 border border-premium-border/60 focus-within:border-primary/35 focus-within:ring-2 focus-within:ring-primary/10 transition-[border-color,box-shadow]">
                  <Search className="text-premium-text-tertiary flex-shrink-0" size={14} />
                  <input
                    type="text"
                    placeholder="搜索 AI"
                    value={addMemberQuery}
                    onChange={(event) => setAddMemberQuery(event.target.value)}
                    autoFocus
                    className="bg-transparent border-none outline-none w-full text-sm text-premium-text-primary placeholder:text-premium-text-tertiary"
                  />
                </div>
              </div>

              <div className="max-h-[50vh] overflow-y-auto p-3 space-y-1.5">
                {filteredAddableAgents.length === 0 ? (
                  <div className="py-10 text-center text-[13px] text-muted-foreground">
                    {addableAgents.length === 0 ? "没有可添加的 AI 了" : "没有匹配的 AI"}
                  </div>
                ) : (
                  filteredAddableAgents.map((agent) => {
                    const isSelected = pendingMemberIds.has(agent.id);
                    return (
                      <div
                        key={agent.id}
                        onClick={() => togglePendingMember(agent.id)}
                        className={`flex items-center gap-3 p-2.5 rounded-xl cursor-pointer transition-colors border ${
                          isSelected
                            ? "bg-primary/10 border-primary/50"
                            : "border-transparent hover:bg-accent"
                        }`}
                      >
                        <div className="w-[38px] h-[38px] rounded-lg bg-muted/40 overflow-hidden border border-border/50 flex items-center justify-center text-muted-foreground shrink-0">
                          <AgentAvatar
                            agentId={agent.id}
                            agentType={agent.type}
                            avatar={agent.avatar}
                            name={agent.name}
                            url={agent.metadata?.url}
                            size={38}
                            imageClassName="w-full h-full object-cover"
                            brandClassName="p-1.5"
                            textClassName="text-sm"
                          />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="text-[14px] font-medium text-foreground truncate">{agent.name}</div>
                          {(agent as any).description && (
                            <div className="text-[12px] text-muted-foreground truncate">{(agent as any).description}</div>
                          )}
                        </div>
                        <div
                          className={`w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-colors ${
                            isSelected ? "bg-primary border-primary" : "border-border"
                          }`}
                        >
                          {isSelected && (
                            <svg className="w-3 h-3 text-primary-foreground" fill="none" strokeLinecap="round" strokeLinejoin="round" strokeWidth="3" viewBox="0 0 24 24" stroke="currentColor">
                              <path d="M5 13l4 4L19 7" />
                            </svg>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="px-5 py-4 border-t border-border flex justify-end gap-3">
                <Button variant="ghost" className="h-10 rounded-xl" onClick={onClose}>
                  取消
                </Button>
                <Button
                  className="h-10 rounded-xl px-6 font-bold"
                  disabled={pendingMemberIds.size === 0}
                  onClick={handleAddMembers}
                >
                  添加{pendingMemberIds.size > 0 ? ` (${pendingMemberIds.size})` : ""}
                </Button>
              </div>
            </div>
          </motion.div>
        </ModalPortal>
      )}
    </AnimatePresence>
  );
}

