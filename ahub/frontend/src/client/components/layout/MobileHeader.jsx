import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Sparkles, Plus, Search, Users, MessageSquare, Bot, UserPlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useEdenStore } from "~/store/useEdenStore";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { CreateTopicForm } from "@/components/forms/CreateTopicForm";
import { CreateAgentModal } from "@/components/modals/CreateAgentModal";
import { DirectChatModal } from "@/components/modals/DirectChatModal";
import { AddFriendModal } from "@/components/modals/AddFriendModal";

export function MobileHeader() {
  const navigate = useNavigate();
  const [isCreateChatroomOpen, setIsCreateChatroomOpen] = useState(false);
  const [isCreateAgentOpen, setIsCreateAgentOpen] = useState(false);
  const [isDirectChatOpen, setIsDirectChatOpen] = useState(false);
  const [isAddFriendOpen, setIsAddFriendOpen] = useState(false);
  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const [isSearchActive, setIsSearchActive] = useState(false);
  const searchQuery = useEdenStore((state) => state.searchQuery);
  const setSearchQuery = useEdenStore((state) => state.setSearchQuery);

  const handleTopicCreated = (topic) => {
    setIsCreateChatroomOpen(false);
    navigate("/chatroom");
  };

  return (
    <>
      <header 
        className="h-14 flex items-center justify-between px-4 border-b sticky top-0 z-50 md:hidden gap-3 relative overflow-hidden"
        style={{
          backgroundColor: 'var(--color-background)',
          borderBottomColor: 'var(--color-border)',
        }}
      >
        {/* 左侧 Logo - 始终保持稳固显示 */}
        <Link 
          to="/" 
          className="flex items-center flex-shrink-0"
        >
          <span className="font-bold text-base flex-shrink-0" style={{ color: 'var(--color-foreground)' }}>Eden</span>
        </Link>

        {/* 右侧交互动作区域 */}
        <div className="flex items-center gap-1.5 flex-shrink-0">
          {/* 搜索与输入一体化组件 - 从右向左平滑展开，收起态对齐统一搜索图标按钮 */}
          <div 
            className="relative h-9 rounded-full border flex items-center transition-all overflow-hidden cursor-pointer"
            style={{
              width: isSearchActive ? '190px' : '36px',
              backgroundColor: isSearchActive ? 'var(--color-muted)' : 'transparent',
              borderColor: isSearchActive ? 'var(--color-border)' : 'transparent',
              transition: 'all 500ms cubic-bezier(0.25, 1, 0.5, 1)',
            }}
            onClick={() => {
              if (!isSearchActive) setIsSearchActive(true);
            }}
          >
            {/* 搜索图标：绝对垂直居中，在展开时靠左平移，在收起时居中显示 */}
            <div 
              className="absolute top-0 bottom-0 flex items-center justify-center transition-all"
              style={{
                left: isSearchActive ? '8px' : '0px',
                width: '36px',
                color: isSearchActive ? 'var(--color-foreground)' : 'var(--color-muted-foreground)',
                transition: 'all 500ms cubic-bezier(0.25, 1, 0.5, 1)',
              }}
            >
              <Search className="h-5 w-5" />
            </div>

            {/* 输入框：通过 opacity 实现优雅显隐，并在垂直方向绝对居中 */}
            <input
              type="text"
              placeholder="搜索话题"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onBlur={() => {
                if (!searchQuery) {
                  setIsSearchActive(false);
                }
              }}
              style={{
                color: 'var(--color-foreground)',
                opacity: isSearchActive ? 1 : 0,
                transition: 'opacity 300ms ease-in-out',
                pointerEvents: isSearchActive ? 'auto' : 'none',
              }}
              className="bg-transparent border-0 outline-none p-0 pl-9 pr-12 w-full h-full text-[12px] leading-none"
              autoFocus={isSearchActive}
            />

            {/* 取消文字按钮：绝对垂直居中 */}
            <button 
              className="absolute right-3 top-0 bottom-0 flex items-center text-xs font-semibold text-primary transition-all hover:opacity-80 active:opacity-60"
              style={{
                opacity: isSearchActive ? 1 : 0,
                pointerEvents: isSearchActive ? 'auto' : 'none',
                transition: 'opacity 300ms ease-in-out',
              }}
              onClick={(e) => {
                e.stopPropagation();
                setSearchQuery("");
                setIsSearchActive(false);
              }}
            >
              取消
            </button>
          </div>

          {/* 快捷新建 + 菜单 */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="rounded-full h-8 w-8 flex-shrink-0"
              >
                <Plus className="h-5 w-5 text-primary" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              side="bottom"
              align="end"
              sideOffset={8}
              className="w-52 p-1.5 rounded-2xl bg-card/95 backdrop-blur-2xl border-border/50 shadow-2xl z-50 animate-in fade-in-0 zoom-in-95 duration-150"
            >
              {/* 1. 发起单聊 */}
              <DropdownMenuItem
                onClick={() => setIsDirectChatOpen(true)}
                className="flex items-center gap-2.5 px-3 py-2 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
              >
                <div className="w-7 h-7 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                  <MessageSquare className="w-3.5 h-3.5" />
                </div>
                <div className="flex flex-col min-w-0">
                  <span className="text-xs font-medium text-foreground">发起单聊</span>
                  <span className="text-[10px] text-muted-foreground/75 truncate">与单个 Agent 快速对话</span>
                </div>
              </DropdownMenuItem>

              {/* 2. 发起群聊 */}
              <DropdownMenuItem
                onClick={() => setIsCreateChatroomOpen(true)}
                className="flex items-center gap-2.5 px-3 py-2 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
              >
                <div className="w-7 h-7 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                  <Users className="w-3.5 h-3.5" />
                </div>
                <div className="flex flex-col min-w-0">
                  <span className="text-xs font-medium text-foreground">发起群聊</span>
                  <span className="text-[10px] text-muted-foreground/75 truncate">集结多 Agent 团队</span>
                </div>
              </DropdownMenuItem>

              {/* 3. 创建智能体 */}
              <DropdownMenuItem
                onClick={() => setIsCreateAgentOpen(true)}
                className="flex items-center gap-2.5 px-3 py-2 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
              >
                <div className="w-7 h-7 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                  <Bot className="w-3.5 h-3.5" />
                </div>
                <div className="flex flex-col min-w-0">
                  <span className="text-xs font-medium text-foreground">创建智能体</span>
                  <span className="text-[10px] text-muted-foreground/75 truncate">定制专属 AI 助手</span>
                </div>
              </DropdownMenuItem>

              {/* 4. 添加好友 */}
              <DropdownMenuItem
                onClick={() => {
                  fetchFriends();
                  setIsAddFriendOpen(true);
                }}
                className="flex items-center gap-2.5 px-3 py-2 rounded-xl cursor-pointer hover:bg-muted/60 transition-colors group text-foreground"
              >
                <div className="w-7 h-7 rounded-lg bg-muted/60 flex items-center justify-center text-muted-foreground group-hover:text-foreground group-hover:bg-muted transition-all shrink-0">
                  <UserPlus className="w-3.5 h-3.5" />
                </div>
                <div className="flex flex-col min-w-0">
                  <span className="text-xs font-medium text-foreground">添加好友</span>
                  <span className="text-[10px] text-muted-foreground/75 truncate">搜索并添加好友（上限10人）</span>
                </div>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      {/* 弹窗 1：发起群聊 */}
      <Dialog open={isCreateChatroomOpen} onOpenChange={setIsCreateChatroomOpen}>
        <DialogContent 
          className="sm:max-w-[450px] w-[90%] min-h-[480px] flex flex-col rounded-xl border"
          style={{
            backgroundColor: 'var(--color-card)',
            borderColor: 'var(--color-border)',
            color: 'var(--color-foreground)',
          }}
        >
          <DialogHeader>
            <DialogTitle className="text-xl font-bold flex items-center gap-2" style={{ color: 'var(--color-foreground)' }}>
              <Users className="w-5 h-5 text-primary" />
              聊天室
            </DialogTitle>
            <DialogDescription style={{ color: 'var(--color-muted-foreground)' }}>
              设置讨论主题并集结您的 Agent 专家团队
            </DialogDescription>
          </DialogHeader>
          <div className="mt-4 flex-1 flex flex-col">
            <CreateTopicForm onSuccess={handleTopicCreated} />
          </div>
        </DialogContent>
      </Dialog>

      {/* 弹窗 2：创建智能体 */}
      <CreateAgentModal
        open={isCreateAgentOpen}
        onOpenChange={setIsCreateAgentOpen}
      />

      {/* 弹窗 3：发起单聊 */}
      <DirectChatModal
        open={isDirectChatOpen}
        onOpenChange={setIsDirectChatOpen}
      />

      {/* 弹窗 4：添加好友 */}
      <AddFriendModal
        open={isAddFriendOpen}
        onOpenChange={setIsAddFriendOpen}
        onSuccess={() => {
          fetchFriends();
          useEdenStore.getState().fetchFriendRequests?.();
          useEdenStore.getState().fetchPendingFriendRequestsCount?.();
        }}
      />
    </>
  );
}
