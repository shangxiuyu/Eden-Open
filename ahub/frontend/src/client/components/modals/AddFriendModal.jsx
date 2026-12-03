import React, { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Search, UserPlus, Check, Clock, UserCheck, Loader2, Sparkles, Send } from "lucide-react";
import { friendsAPI } from "@/services/api";
import { useAuthStore } from "@/store/authStore";
import { useEdenStore } from "@/store/useEdenStore";
import { UserAvatar } from "@/components/common/UserAvatar";
import { resolveUserAvatarUrl, getDefaultUserAvatar } from "@/constants/userAvatar";

export function AddFriendModal({ open, onOpenChange, onSuccess }) {
  const [searchQuery, setSearchQuery] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  const [searchResults, setSearchResults] = useState([]);
  const [hasSearched, setHasSearched] = useState(false);
  const [selectedUser, setSelectedUser] = useState(null);
  const [greetingMessage, setGreetingMessage] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [toastMessage, setToastMessage] = useState(null);

  const currentUser = useAuthStore((state) => state.user);
  const friends = useEdenStore((state) => state.friends) || [];
  const fetchFriends = useEdenStore((state) => state.fetchFriends);

  const MAX_FRIENDS = 10;
  const friendCount = friends.length;
  const isLimitReached = friendCount >= MAX_FRIENDS;

  React.useEffect(() => {
    if (open && fetchFriends) {
      fetchFriends();
    }
  }, [open, fetchFriends]);

  const myName = currentUser?.displayName || currentUser?.nickname || currentUser?.email?.split("@")[0] || "我";

  const showToast = (text, type = "success") => {
    setToastMessage({ text, type });
    setTimeout(() => setToastMessage(null), 3500);
  };

  const handleSearch = async (e) => {
    if (e) e.preventDefault();
    const query = searchQuery.trim();
    if (!query) return;

    setIsSearching(true);
    setHasSearched(true);
    try {
      const results = await friendsAPI.searchUsers(query);
      setSearchResults(results);
    } catch (err) {
      showToast(err.message || "搜索失败", "error");
    } finally {
      setIsSearching(false);
    }
  };

  const handleOpenSendDialog = (targetUser) => {
    if (isLimitReached) {
      showToast("当前好友数量已达上限（最多 10 个好友），无法继续添加", "error");
      return;
    }
    setSelectedUser(targetUser);
    setGreetingMessage(`我是 ${myName}`);
  };

  const handleSendRequest = async () => {
    if (!selectedUser) return;
    if (isLimitReached) {
      showToast("当前好友数量已达上限（最多 10 个好友）", "error");
      return;
    }
    setIsSending(true);
    try {
      const res = await friendsAPI.sendRequest(selectedUser.id, greetingMessage);
      showToast(res.message || "申请已发送", "success");
      const nextRel = res.relationship === "friend" || res.status === "accepted" ? "friend" : "request_sent";
      // 更新该用户的本地状态
      setSearchResults((prev) =>
        prev.map((u) =>
          u.id === selectedUser.id
            ? { ...u, relationship: nextRel, isFriend: nextRel === "friend" }
            : u
        )
      );
      setSelectedUser(null);
      if (onSuccess) onSuccess();
      if (fetchFriends) fetchFriends();
    } catch (err) {
      showToast(err.message || "发送申请失败", "error");
    } finally {
      setIsSending(false);
    }
  };

  const handleAcceptReceivedRequest = async (user) => {
    if (!user?.requestId) {
      handleOpenSendDialog(user);
      return;
    }
    if (isLimitReached) {
      showToast("当前好友数量已达上限（最多 10 个好友），无法通过新的好友", "error");
      return;
    }
    setIsSending(true);
    try {
      const res = await friendsAPI.acceptRequest(user.requestId);
      showToast(res?.message || "已通过好友申请", "success");
      setSearchResults((prev) =>
        prev.map((u) =>
          u.id === user.id ? { ...u, relationship: "friend", isFriend: true } : u
        )
      );
      if (onSuccess) onSuccess();
      if (fetchFriends) fetchFriends();
    } catch (err) {
      showToast(err.message || "接受申请失败", "error");
    } finally {
      setIsSending(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        if (!v) {
          setSearchQuery("");
          setSearchResults([]);
          setHasSearched(false);
          setSelectedUser(null);
        }
        onOpenChange(v);
      }}
    >
      <DialogContent className="max-w-md p-6 rounded-2xl bg-card border-border/60 shadow-2xl overflow-hidden">
        <DialogHeader className="mb-3">
          <div className="flex items-center gap-2.5">
            <div className="size-9 rounded-xl bg-primary/10 text-primary flex items-center justify-center font-bold">
              <UserPlus className="size-5" />
            </div>
            <div>
              <DialogTitle className="text-base font-semibold text-foreground">
                添加好友
              </DialogTitle>
              <DialogDescription className="text-xs text-muted-foreground mt-0.5">
                通过邮箱、Eden 账号或用户 ID 搜索并添加好友
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {/* 好友上限配额条 */}
        <div className="flex items-center justify-between px-3 py-2 rounded-xl bg-muted/40 border border-border/50 text-xs mb-3">
          <div className="flex items-center gap-2">
            <span className="text-muted-foreground">当前好友名额</span>
            <span className={`font-semibold ${isLimitReached ? "text-red-500" : "text-foreground"}`}>
              {friendCount} / {MAX_FRIENDS} 人
            </span>
            {isLimitReached ? (
              <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-red-500/15 text-red-500 border border-red-500/30">
                已达上限
              </span>
            ) : (
              <span className="text-[10px] text-muted-foreground/75">
                (上限10人)
              </span>
            )}
          </div>
          <div className="w-20 h-1.5 rounded-full bg-muted/80 overflow-hidden">
            <div
              className={`h-full transition-all duration-300 ${
                isLimitReached ? "bg-red-500" : friendCount >= 8 ? "bg-amber-500" : "bg-primary"
              }`}
              style={{ width: `${Math.min(100, (friendCount / MAX_FRIENDS) * 100)}%` }}
            />
          </div>
        </div>

        {isLimitReached && (
          <div className="mb-3 px-3 py-2 rounded-xl text-xs bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20 flex items-center gap-1.5">
            <span>⚠️ 好友名额已满（最多 10 人），如需添加新好友请先删除现有好友。</span>
          </div>
        )}

        {/* 顶部搜索框 */}
        <form onSubmit={handleSearch} className="relative flex items-center gap-2 mb-4">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground/60" />
            <Input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索 邮箱 / 昵称 / 账号"
              className="pl-9 pr-4 h-10 rounded-xl bg-muted/50 border-border/50 text-sm focus-visible:ring-1 focus-visible:ring-primary"
              autoFocus
            />
          </div>
          <Button
            type="submit"
            disabled={!searchQuery.trim() || isSearching}
            className="h-10 px-4 rounded-xl text-sm font-medium shrink-0 cursor-pointer"
          >
            {isSearching ? <Loader2 className="size-4 animate-spin" /> : "搜索"}
          </Button>
        </form>

        {/* Toast 提示 */}
        {toastMessage && (
          <div
            className={`mb-3 px-3 py-2 rounded-xl text-xs flex items-center justify-center transition-all ${
              toastMessage.type === "error"
                ? "bg-red-500/10 text-red-500 border border-red-500/20"
                : "bg-emerald-500/10 text-emerald-600 border border-emerald-500/20"
            }`}
          >
            {toastMessage.text}
          </div>
        )}

        {/* 搜索结果区域 */}
        <div className="min-h-[160px] max-h-[300px] overflow-y-auto space-y-2.5 pr-1">
          {isSearching ? (
            <div className="flex flex-col items-center justify-center h-40 text-muted-foreground text-xs gap-2">
              <Loader2 className="size-6 animate-spin text-primary" />
              <span>正在搜索用户...</span>
            </div>
          ) : hasSearched && searchResults.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-40 text-muted-foreground text-center">
              <div className="size-10 rounded-full bg-muted/60 flex items-center justify-center mb-2">
                <Search className="size-5 opacity-40" />
              </div>
              <p className="text-xs font-medium text-foreground">该用户不存在</p>
              <p className="text-[11px] text-muted-foreground mt-0.5">请检查输入的用户名、昵称或邮箱是否正确</p>
            </div>
          ) : searchResults.length > 0 ? (
            searchResults.map((user) => {
              const isFriend = user.isFriend || user.relationship === "friend";
              const isSent = user.relationship === "request_sent";
              const isReceived = user.relationship === "request_received";
              const isSelf = user.isSelf;

              return (
                <div
                  key={user.id}
                  className="flex items-center justify-between p-3 rounded-xl border border-border/40 bg-muted/20 hover:bg-muted/40 transition-colors"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <UserAvatar
                      avatar={user.avatar}
                      name={user.displayName}
                      userId={user.id || user.email}
                      size={40}
                      className="rounded-xl"
                    />
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-foreground truncate">
                        {user.displayName}
                      </div>
                      <div className="text-xs text-muted-foreground truncate">
                        {user.email}
                      </div>
                    </div>
                  </div>

                  <div>
                    {isSelf ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-muted text-muted-foreground/80 text-xs font-medium">
                        这是你自己
                      </span>
                    ) : isFriend ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-muted text-muted-foreground text-xs font-medium">
                        <UserCheck className="size-3.5" />
                        已是好友
                      </span>
                    ) : isSent ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-muted text-muted-foreground text-xs font-medium">
                        <Clock className="size-3.5" />
                        已申请
                      </span>
                    ) : isReceived ? (
                      <Button
                        size="sm"
                        disabled={isLimitReached || isSending}
                        onClick={() => handleAcceptReceivedRequest(user)}
                        className="h-8 px-3 rounded-lg text-xs font-medium bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer"
                      >
                        <Check className="size-3.5 mr-1" />
                        通过申请
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        disabled={isLimitReached}
                        onClick={() => handleOpenSendDialog(user)}
                        className={`h-8 px-3 rounded-lg text-xs font-medium cursor-pointer transition-all ${
                          isLimitReached
                            ? "opacity-50 cursor-not-allowed bg-muted text-muted-foreground hover:bg-muted"
                            : ""
                        }`}
                        title={isLimitReached ? "好友数量已达上限（最多10人）" : "添加到通讯录"}
                      >
                        {isLimitReached ? "好友已满" : "添加到通讯录"}
                      </Button>
                    )}
                  </div>
                </div>
              );
            })
          ) : (
            <div className="flex flex-col items-center justify-center h-40 text-muted-foreground/70 text-center px-4">
              <Sparkles className="size-7 opacity-50 mb-2 text-primary" />
              <p className="text-xs font-medium text-foreground">输入用户名、昵称或邮箱搜索</p>
            </div>
          )}
        </div>

        {/* 发送申请留言二级弹窗 */}
        {selectedUser && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4 animate-in fade-in duration-150">
            <div className="w-full max-w-sm rounded-2xl bg-card border border-border/80 p-5 shadow-2xl">
              <h3 className="text-sm font-semibold text-foreground mb-1">
                申请添加好友
              </h3>
              <p className="text-xs text-muted-foreground mb-3">
                发送给 <span className="font-medium text-foreground">{selectedUser.displayName}</span> 的验证消息：
              </p>

              <div className="mb-4">
                <Input
                  value={greetingMessage}
                  onChange={(e) => setGreetingMessage(e.target.value)}
                  placeholder="说点什么打个招呼..."
                  maxLength={100}
                  className="text-xs h-9 rounded-lg bg-muted/60"
                  autoFocus
                />
              </div>

              <div className="flex items-center justify-end gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={isSending}
                  onClick={() => setSelectedUser(null)}
                  className="rounded-lg text-xs cursor-pointer"
                >
                  取消
                </Button>
                <Button
                  size="sm"
                  disabled={isSending}
                  onClick={handleSendRequest}
                  className="rounded-lg text-xs flex items-center gap-1.5 cursor-pointer"
                >
                  {isSending ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Send className="size-3.5" />
                  )}
                  发送申请
                </Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
