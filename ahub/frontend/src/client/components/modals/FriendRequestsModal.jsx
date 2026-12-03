import React, { useEffect, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Users, Check, X, Clock, MessageSquare, Loader2 } from "lucide-react";
import { friendsAPI } from "@/services/api";
import { useEdenStore } from "@/store/useEdenStore";
import { UserAvatar } from "@/components/common/UserAvatar";
import { normalizeFriendRequestItem } from "@/utils/friendUtils";
import { useNavigate } from "react-router-dom";

export function FriendRequestsModal({ open, onOpenChange, onAccepted }) {
  const [loading, setLoading] = useState(false);
  const [processingId, setProcessingId] = useState(null);
  const [requests, setRequests] = useState([]);
  const navigate = useNavigate();

  const fetchFriends = useEdenStore((state) => state.fetchFriends);
  const fetchPendingFriendRequestsCount = useEdenStore((state) => state.fetchPendingFriendRequestsCount);
  const startFriendChat = useEdenStore((state) => state.startFriendChat);
  const syncCloudGroups = useEdenStore((state) => state.syncCloudGroups);

  const loadRequests = async () => {
    setLoading(true);
    try {
      const res = await friendsAPI.fetchRequests();
      const normalized = (res.requests || []).map(normalizeFriendRequestItem);
      setRequests(normalized);
      useEdenStore.setState({
        friendRequests: normalized,
        pendingFriendRequestsCount: res.pendingCount || 0,
      });
    } catch (err) {
      console.error("[FriendRequestsModal] load failed:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      loadRequests();
    }
  }, [open]);

  const handleAccept = async (requestId, otherUserId) => {
    setProcessingId(requestId);
    try {
      const res = await friendsAPI.acceptRequest(requestId);
      setRequests((prev) =>
        prev.map((r) => (r.id === requestId ? { ...r, status: "accepted" } : r))
      );
      await fetchFriends();
      await fetchPendingFriendRequestsCount();
      if (syncCloudGroups) await syncCloudGroups();
      if (onAccepted) onAccepted(otherUserId, res?.sessionId);
    } catch (err) {
      alert(err.message || "接受申请失败");
    } finally {
      setProcessingId(null);
    }
  };

  const handleReject = async (requestId) => {
    setProcessingId(requestId);
    try {
      await friendsAPI.rejectRequest(requestId);
      setRequests((prev) =>
        prev.map((r) => (r.id === requestId ? { ...r, status: "rejected" } : r))
      );
      await fetchPendingFriendRequestsCount();
    } catch (err) {
      alert(err.message || "拒绝申请失败");
    } finally {
      setProcessingId(null);
    }
  };

  const handleStartChat = async (otherUserId) => {
    onOpenChange(false);
    const sessionId = await startFriendChat(otherUserId);
    if (sessionId) {
      navigate("/chatroom");
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg p-6 rounded-2xl bg-card border-border/60 shadow-2xl overflow-hidden">
        <DialogHeader className="mb-4">
          <div className="flex items-center gap-2.5">
            <div className="size-9 rounded-xl bg-emerald-500/10 text-emerald-600 flex items-center justify-center font-bold">
              <Users className="size-5" />
            </div>
            <div>
              <DialogTitle className="text-base font-semibold text-foreground">
                新的朋友
              </DialogTitle>
              <DialogDescription className="text-xs text-muted-foreground mt-0.5">
                收到的好友申请与验证消息
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="min-h-[220px] max-h-[380px] overflow-y-auto space-y-2.5 pr-1">
          {loading ? (
            <div className="flex flex-col items-center justify-center h-48 text-muted-foreground text-xs gap-2">
              <Loader2 className="size-6 animate-spin text-primary" />
              <span>正在加载申请列表...</span>
            </div>
          ) : requests.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-48 text-muted-foreground text-center">
              <div className="size-12 rounded-full bg-muted/60 flex items-center justify-center mb-2.5">
                <Users className="size-6 opacity-40" />
              </div>
              <p className="text-xs font-medium text-foreground">暂无新的好友申请</p>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                当其他用户申请添加你为好友时，将在此处显示
              </p>
            </div>
          ) : (
            requests.map((rawReq) => {
              const req = normalizeFriendRequestItem(rawReq);
              const user = req.user || {};
              const isIncoming = req.direction === "incoming";
              const isPending = req.status === "pending";
              const isAccepted = req.status === "accepted";
              const isRejected = req.status === "rejected";
              const isBusy = processingId === req.id;

              return (
                <div
                  key={req.id}
                  className="flex items-center justify-between p-3.5 rounded-xl border border-border/40 bg-muted/20 hover:bg-muted/30 transition-colors gap-3"
                >
                  <div className="flex items-start gap-3 min-w-0">
                    <UserAvatar
                      avatar={user.avatar}
                      name={user.displayName}
                      userId={user.id || user.email}
                      size={44}
                      className="rounded-xl mt-0.5"
                    />
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-foreground truncate">
                          {user.displayName}
                        </span>
                        {!isIncoming && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                            我发出的
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-muted-foreground truncate">
                        {user.email}
                      </div>
                      {req.message && (
                        <div className="text-xs text-foreground/80 bg-background/80 px-2.5 py-1 rounded-lg mt-1.5 border border-border/40 inline-block max-w-full truncate">
                          附言：{req.message}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="shrink-0 flex items-center gap-1.5">
                    {isIncoming && isPending ? (
                      <>
                        <Button
                          size="sm"
                          disabled={isBusy}
                          onClick={() => handleAccept(req.id, user.id)}
                          className="h-8 px-3 rounded-lg text-xs font-medium bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer"
                        >
                          {isBusy ? <Loader2 className="size-3.5 animate-spin" /> : "接受"}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={isBusy}
                          onClick={() => handleReject(req.id)}
                          className="h-8 px-2.5 rounded-lg text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                        >
                          拒绝
                        </Button>
                      </>
                    ) : isAccepted ? (
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-emerald-600 font-medium flex items-center gap-1">
                          <Check className="size-3.5" />
                          已添加
                        </span>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleStartChat(user.id)}
                          className="h-7 px-2 rounded-lg text-xs text-primary hover:bg-primary/10 cursor-pointer"
                        >
                          <MessageSquare className="size-3.5 mr-1" />
                          发消息
                        </Button>
                      </div>
                    ) : isRejected ? (
                      <span className="text-xs text-muted-foreground">已拒绝</span>
                    ) : (
                      <span className="text-xs text-muted-foreground flex items-center gap-1">
                        <Clock className="size-3.5" />
                        等待验证
                      </span>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
