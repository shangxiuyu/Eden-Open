import React, { useState } from "react";
import { MessageSquare, Pencil, Check, X, Trash2, Mail, Shield, Sparkles, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { friendsAPI } from "@/services/api";
import { useEdenStore } from "@/store/useEdenStore";
import { UserAvatar } from "@/components/common/UserAvatar";
import { getFriendUserId, normalizeFriendItem } from "@/utils/friendUtils";
import { useNavigate } from "react-router-dom";

export function FriendDetailCard({ friend, onUpdated, onDeleted }) {
  const [isEditingAlias, setIsEditingAlias] = useState(false);
  const [aliasText, setAliasText] = useState(friend?.alias || "");
  const [savingAlias, setSavingAlias] = useState(false);
  const [isStartingChat, setIsStartingChat] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const navigate = useNavigate();

  const startFriendChat = useEdenStore((state) => state.startFriendChat);
  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const fetchFriendRequests = useEdenStore((state) => state.fetchFriendRequests);
  const syncCloudGroups = useEdenStore((state) => state.syncCloudGroups);

  if (!friend) return null;

  const normalizedFriend = normalizeFriendItem(friend);
  const friendUserId = getFriendUserId(normalizedFriend);
  const rawAvatar = normalizedFriend.avatar || normalizedFriend.friend_user?.avatar;

  const handleSaveAlias = async () => {
    setSavingAlias(true);
    try {
      await friendsAPI.setAlias(friendUserId, aliasText);
      setIsEditingAlias(false);
      await fetchFriends();
      if (syncCloudGroups) await syncCloudGroups();
      if (onUpdated) onUpdated();
    } catch (err) {
      alert(err.message || "设置备注失败");
    } finally {
      setSavingAlias(false);
    }
  };

  const handleStartChat = async () => {
    setIsStartingChat(true);
    try {
      const sessionId = await startFriendChat(friendUserId);
      if (sessionId) {
        navigate("/chatroom");
      } else {
        alert("发起聊天失败，请检查网络连接或云端登录状态");
      }
    } catch (err) {
      alert(err.message || "发起聊天失败");
    } finally {
      setIsStartingChat(false);
    }
  };

  const handleDeleteFriend = async () => {
    if (!window.confirm(`确定要删除好友「${normalizedFriend.displayName}」吗？`)) {
      return;
    }
    setIsDeleting(true);
    try {
      await friendsAPI.deleteFriend(friendUserId);
      await fetchFriends();
      if (fetchFriendRequests) await fetchFriendRequests();
      if (syncCloudGroups) await syncCloudGroups();
      if (onDeleted) onDeleted();
    } catch (err) {
      alert(err.message || "删除好友失败");
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="h-full flex flex-col justify-between p-6 sm:p-10 max-w-xl mx-auto w-full">
      <div className="space-y-6">
        {/* 顶部主卡片：微信名片风格 */}
        <div className="flex items-start gap-5 p-6 rounded-3xl border border-border/50 bg-card/60 backdrop-blur-md shadow-sm relative overflow-hidden">
          <div className="absolute top-0 right-0 size-32 bg-primary/5 rounded-full blur-2xl pointer-events-none" />

          <UserAvatar
            avatar={rawAvatar}
            name={normalizedFriend.displayName}
            userId={friendUserId || normalizedFriend.email}
            size={80}
            className="rounded-2xl shadow-md border-border/60"
          />

          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-bold text-foreground truncate">
                {normalizedFriend.displayName}
              </h2>
              {normalizedFriend.alias && (
                <span className="text-xs text-muted-foreground/80 px-2 py-0.5 rounded-md bg-muted/60">
                  原名: {normalizedFriend.rawDisplayName}
                </span>
              )}
            </div>

            <div className="flex items-center gap-1.5 text-xs text-muted-foreground mt-1.5">
              <Mail className="size-3.5 opacity-60" />
              <span className="truncate">{normalizedFriend.email}</span>
            </div>

            <div className="inline-flex items-center gap-1 mt-2.5 px-2.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 text-[11px] font-medium border border-emerald-500/20">
              <Sparkles className="size-3" />
              <span>Eden 认证好友</span>
            </div>
          </div>
        </div>

        {/* 详细信息与备注栏 */}
        <div className="rounded-2xl border border-border/40 bg-card/40 divide-y divide-border/40 overflow-hidden">
          {/* 设置备注 */}
          <div className="p-4 flex items-center justify-between gap-4">
            <span className="text-xs font-medium text-muted-foreground w-16 shrink-0">
              备注名
            </span>

            {isEditingAlias ? (
              <div className="flex items-center gap-2 flex-1">
                <Input
                  value={aliasText}
                  onChange={(e) => setAliasText(e.target.value)}
                  placeholder="点击添加备注名"
                  maxLength={30}
                  className="h-8 text-xs rounded-lg"
                  autoFocus
                />
                <Button
                  size="sm"
                  disabled={savingAlias}
                  onClick={handleSaveAlias}
                  className="h-8 px-2.5 rounded-lg text-xs cursor-pointer"
                >
                  <Check className="size-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setIsEditingAlias(false)}
                  className="h-8 px-2 rounded-lg text-xs cursor-pointer"
                >
                  <X className="size-3.5" />
                </Button>
              </div>
            ) : (
              <div
                onClick={() => {
                  setAliasText(friend.alias || "");
                  setIsEditingAlias(true);
                }}
                className="flex items-center justify-between flex-1 text-xs text-foreground cursor-pointer group hover:text-primary transition-colors py-0.5"
              >
                <span>{friend.alias || "点击设置备注名"}</span>
                <Pencil className="size-3.5 text-muted-foreground/60 group-hover:text-primary transition-colors" />
              </div>
            )}
          </div>

          {/* 账号 ID */}
          <div className="p-4 flex items-center justify-between text-xs">
            <span className="font-medium text-muted-foreground">用户标识 (ID)</span>
            <span className="font-mono text-muted-foreground/80 select-all">{friendUserId}</span>
          </div>

          {/* 状态与隐私 */}
          <div className="p-4 flex items-center justify-between text-xs">
            <span className="font-medium text-muted-foreground">协同权限</span>
            <span className="text-muted-foreground flex items-center gap-1">
              <Shield className="size-3.5 text-emerald-500" />
              已建立互信通讯
            </span>
          </div>
        </div>
      </div>

      {/* 底部操作按钮 */}
      <div className="space-y-3 pt-6 border-t border-border/40">
        <Button
          onClick={handleStartChat}
          disabled={isStartingChat}
          className="w-full h-11 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white font-medium text-sm shadow-md shadow-emerald-600/20 flex items-center justify-center gap-2 cursor-pointer transition-all active:scale-[0.99]"
        >
          {isStartingChat ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <MessageSquare className="size-4" />
          )}
          <span>发消息</span>
        </Button>

        <Button
          variant="ghost"
          onClick={handleDeleteFriend}
          disabled={isDeleting}
          className="w-full h-10 rounded-2xl text-xs text-red-500 hover:text-red-600 hover:bg-red-500/10 flex items-center justify-center gap-1.5 cursor-pointer"
        >
          {isDeleting ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Trash2 className="size-3.5" />
          )}
          <span>删除联系人</span>
        </Button>
      </div>
    </div>
  );
}
