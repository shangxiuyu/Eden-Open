import { resolveUserAvatarUrl } from "@/constants/userAvatar";

/**
 * Resolve the friend's actual user ID regardless of whether the item came from
 * cloud `/api/friends/list` (where `id` may be `f_...` and `friend_id` is the user ID)
 * or local fallback (where `id` is directly the user ID).
 */
export function getFriendUserId(friend: any): string {
  if (!friend) return "";
  return String(
    friend.friend_id ||
      friend.friendUserId ||
      friend.friend_user_id ||
      friend.friend_user?.id ||
      friend.id ||
      ""
  );
}

/**
 * Normalize a friend record from either cloud or local backend into a single shape.
 */
export function normalizeFriendItem(friend: any): any {
  if (!friend || typeof friend !== "object") return friend;
  const rawUser = friend.friend_user || {};
  const friendUserId = getFriendUserId(friend);
  const email = rawUser.email || friend.email || "";
  const rawDisplayName =
    friend.rawDisplayName ||
    rawUser.displayName ||
    rawUser.display_name ||
    friend.displayName ||
    (email ? email.split("@")[0] : "好友");
  const alias = friend.alias || "";
  const displayName = alias || friend.displayName || rawDisplayName;
  const resolvedAvatar = resolveUserAvatarUrl(rawUser.avatar || friend.avatar) || rawUser.avatar || friend.avatar || "";

  return {
    ...friend,
    id: friendUserId || friend.id,
    friend_id: friendUserId || friend.friend_id,
    friendship_id: friend.friendship_id || (friend.id && friend.id !== friendUserId ? friend.id : undefined),
    email,
    alias,
    displayName,
    display_name: displayName,
    rawDisplayName,
    avatar: resolvedAvatar,
    friend_user: {
      ...rawUser,
      id: friendUserId || rawUser.id,
      email,
      displayName: rawDisplayName,
      display_name: rawDisplayName,
      avatar: resolvedAvatar,
    },
  };
}

/**
 * Normalize a friend request record from either cloud (`is_incoming`, `from_user`, `to_user`)
 * or local (`direction`, `user`) backend into a single shape.
 */
export function normalizeFriendRequestItem(req: any): any {
  if (!req || typeof req !== "object") return req;
  const isIncoming = req.direction ? req.direction === "incoming" : Boolean(req.is_incoming);
  const direction = isIncoming ? "incoming" : "outgoing";
  const rawUser = req.user || (isIncoming ? req.from_user : req.to_user) || {};
  const email = rawUser.email || "";
  const displayName =
    rawUser.displayName ||
    rawUser.display_name ||
    (email ? email.split("@")[0] : "用户");
  const avatar = resolveUserAvatarUrl(rawUser.avatar) || rawUser.avatar || "";

  const normalizedUser = {
    ...rawUser,
    id: rawUser.id || (isIncoming ? req.from_user_id : req.to_user_id) || "",
    email,
    displayName,
    display_name: displayName,
    avatar,
  };

  return {
    ...req,
    is_incoming: isIncoming,
    direction,
    from_user_id: req.from_user_id || (isIncoming ? normalizedUser.id : undefined),
    to_user_id: req.to_user_id || (!isIncoming ? normalizedUser.id : undefined),
    from_user: req.from_user || (isIncoming ? normalizedUser : undefined),
    to_user: req.to_user || (!isIncoming ? normalizedUser : undefined),
    createdAt:
      req.createdAt ||
      (typeof req.created_at === "number" ? new Date(req.created_at * 1000).toISOString() : undefined),
    updatedAt:
      req.updatedAt ||
      (typeof req.updated_at === "number" ? new Date(req.updated_at * 1000).toISOString() : undefined),
    user: normalizedUser,
  };
}
