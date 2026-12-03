import React, { useEffect, useState, useRef, useCallback } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuthStore } from "@/store/authStore";
import { authAPI } from "@/services/api/auth";
import { getDefaultUserAvatar, DEFAULT_USER_AVATAR } from "@/constants/userAvatar";
import { formatUserEdenId } from "@/utils/edenId";
import { CheckCircle2, AlertCircle, X, Loader2 } from "lucide-react";

// 微信式原生小窗口标准尺寸（紧凑精致，移除冗余留白）
const LOGIN_WINDOW_SIZE = { width: 360, height: 415 };

export function LoginPage() {
  const [osUser, setOsUser] = useState("");
  const [deviceName, setDeviceName] = useState("");
  const [username, setUsername] = useState("");
  const [isWakingBackend, setIsWakingBackend] = useState(true);
  const [customAvatar, setCustomAvatar] = useState(null);
  const [avatarLoadError, setAvatarLoadError] = useState(false);
  const [status, setStatus] = useState({ available: null, isExisting: false, reason: "" });
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const timerRef = useRef(null);
  const pollTimerRef = useRef(null);
  const isMountedRef = useRef(true);
  const deviceOnboard = useAuthStore((state) => state.deviceOnboard);
  const navigate = useNavigate();
  const location = useLocation();

  const from = location.state?.from?.pathname || "/chatroom";

  // 设置 Electron 窗口为原生紧凑小窗 (360x415)
  useEffect(() => {
    isMountedRef.current = true;
    document.documentElement.classList.add("auth-window");
    document.body.classList.add("auth-window");
    window.ahubDesktop?.setRoute?.("/login");
    window.ahubDesktop?.setLoginWindowMode?.(true, LOGIN_WINDOW_SIZE);

    return () => {
      isMountedRef.current = false;
      document.documentElement.classList.remove("auth-window");
      document.body.classList.remove("auth-window");
      window.ahubDesktop?.setLoginWindowMode?.(false);
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  // 探测后端与本机系统名（支持启动期自动轮询唤醒）
  const probeBackendIdentity = useCallback(async (isSilentRetry = false) => {
    if (!isMountedRef.current) return;
    try {
      const res = await authAPI.systemIdentity();
      if (!isMountedRef.current) return;

      setIsWakingBackend(false);
      // 本机已有账号时，prefillName 是那个账号自己的名字：后端先按设备键解析，
      // 打什么名字都回到同一个账号，所以预填的名字必须和它一致。
      const suggestedName = res.prefillName || res.osUsername || "";
      setOsUser(suggestedName);
      setDeviceName(res.deviceName || "本地设备");
      if (res.avatar) {
        setCustomAvatar(res.avatar);
      }

      if (res.isAvailable && suggestedName) {
        setUsername((prev) => prev || suggestedName);
        setStatus({
          available: true,
          isExisting: Boolean(res.isExisting),
          reason: res.reason || (res.isExisting ? `检测到已有本地账号「${suggestedName}」，点击可直接进入` : "检测到本机用户名，可直接使用"),
        });
      } else {
        setUsername((prev) => prev || "");
        setStatus({
          available: false,
          isExisting: Boolean(res.isExisting),
          reason: res.reason || "检测到通用系统名或已被占用，请设置专属名称",
        });
      }
      setError("");
    } catch {
      if (!isMountedRef.current) return;
      // 后端仍在启动/唤醒中，保持唤醒态并静默轮询重试
      setIsWakingBackend(true);
      pollTimerRef.current = setTimeout(() => {
        probeBackendIdentity(true);
      }, 400);
    }
  }, []);

  useEffect(() => {
    probeBackendIdentity();

    // 监听 Electron 桌面端主动推送的后端就绪通知
    const unsubscribe = window.ahubDesktop?.onBackendReady?.(() => {
      probeBackendIdentity();
    });

    return () => {
      unsubscribe?.();
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
    };
  }, [probeBackendIdentity]);

  // 防抖输入查重
  const handleTextChange = (e) => {
    const text = e.target.value;
    const trimmed = text.trim();
    setUsername(text);
    setError("");
    setAvatarLoadError(false);

    if (!trimmed) {
      setStatus({ available: null, isExisting: false, reason: "" });
      setCustomAvatar(null);
      return;
    }

    if (timerRef.current) clearTimeout(timerRef.current);
    setChecking(true);

    timerRef.current = setTimeout(async () => {
      try {
        const res = await authAPI.checkUsername(trimmed);
        if (!isMountedRef.current) return;
        setStatus({
          available: res.available,
          isExisting: Boolean(res.isExisting),
          reason: res.reason,
        });
        if (res.avatar) {
          setCustomAvatar(res.avatar);
        } else {
          setCustomAvatar(null);
        }
      } catch {
        if (!isMountedRef.current) return;
        setStatus({ available: null, isExisting: false, reason: "" });
      } finally {
        if (isMountedRef.current) setChecking(false);
      }
    }, 300);
  };

  const handleConfirm = async (e) => {
    e?.preventDefault();
    if (isWakingBackend) return;

    const trimmed = username.trim();
    if (!trimmed) {
      setError("请输入用户名");
      return;
    }
    if (status.available === false) {
      setError(status.reason || "该名称不可用");
      return;
    }

    setSubmitting(true);
    setError("");
    try {
      const result = await deviceOnboard(trimmed, deviceName);
      if (result.success) {
        window.ahubDesktop?.setLoginWindowMode?.(false);
        navigate(from, { replace: true });
      } else {
        setError(result.error || "进入失败，请重试");
      }
    } catch (err) {
      setError(err.message || "网络异常，请重试");
    } finally {
      if (isMountedRef.current) setSubmitting(false);
    }
  };

  const handleCloseWindow = () => {
    window.close?.();
  };

  // 用户头像智能计算：优先用户真实头像，无真实头像则按用户名 seed 映射彩色苹果头像
  const userSeed = username.trim() || osUser || "Eden";
  const displayAvatar = customAvatar || getDefaultUserAvatar(userSeed);

  return (
    <div className="flex h-screen w-screen select-none items-center justify-center overflow-hidden bg-[#faf8f5] text-[#2c2420]">
      {/* 核心小弹窗卡片：居中聚集，自然比例 */}
      <div className="relative flex h-[480px] w-[360px] flex-col items-center justify-center bg-[#faf8f5] px-7 py-8">
        {/* 顶部右上角关闭按钮（绝对定位，支持原生拖拽与点击） */}
        <div
          className="absolute left-0 top-0 flex h-10 w-full items-center justify-end px-3"
          style={{ WebkitAppRegion: "drag" }}
        >
          <button
            type="button"
            onClick={handleCloseWindow}
            className="flex h-6 w-6 items-center justify-center rounded-md text-[#8c827a] transition-colors hover:bg-black/5 hover:text-[#2c2420]"
            style={{ WebkitAppRegion: "no-drag" }}
            title="关闭"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* 弹窗内容核心容器：上下聚拢，间距优雅 */}
        <div className="flex w-full flex-col items-center">
          {/* 1. 用户头像 */}
          <div className="relative mb-3 flex h-14 w-14 items-center justify-center overflow-hidden rounded-2xl border border-[#ebdccb] bg-[#fbf6ee] shadow-[0_4px_14px_rgba(185,125,77,0.12)]">
            {!avatarLoadError && displayAvatar ? (
              <img
                src={displayAvatar}
                alt={username || "用户头像"}
                onError={() => setAvatarLoadError(true)}
                className="h-full w-full object-cover transition-transform duration-300 hover:scale-105"
              />
            ) : (
              <img
                src={DEFAULT_USER_AVATAR}
                alt="Eden Avatar"
                className="h-10 w-10 object-contain opacity-90"
              />
            )}
          </div>

          {/* 2. 标题与副标题 */}
          <h1 className="text-lg font-bold tracking-tight text-[#2c2420]">
            连接本地设备
          </h1>
          <p className="mt-1 text-xs text-[#8c827a]">
            设备即账号 · 本地数据随行
          </p>

          {/* 3. 表单区：输入框 + 按钮紧凑相连 */}
          <form onSubmit={handleConfirm} className="mt-6 w-full space-y-4">
            <div>
              <div className="mb-1.5 flex items-center justify-between text-xs font-semibold text-[#665c55]">
                <span>用户名</span>
              </div>
              <div
                className={`flex h-11 w-full items-center rounded-xl border bg-white px-3 transition-colors ${
                  status.available === true
                    ? "border-[#3fa66a] ring-1 ring-[#3fa66a]/20"
                    : status.available === false
                    ? "border-[#d04e4e] ring-1 ring-[#d04e4e]/20"
                    : "border-[#e0dad2] focus-within:border-[#b97d4d]"
                }`}
              >
                <input
                  type="text"
                  value={username}
                  onChange={handleTextChange}
                  placeholder="例如：苏河"
                  maxLength={20}
                  autoFocus
                  className="w-full bg-transparent text-sm font-medium text-[#2c2420] outline-none placeholder:text-[#a89e96]"
                />
                <div className="ml-2 flex h-4 w-4 shrink-0 items-center justify-center">
                  {checking ? (
                    <div className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-[#b97d4d] border-t-transparent" />
                  ) : status.available === true ? (
                    <CheckCircle2 className="h-4 w-4 text-[#3fa66a]" />
                  ) : status.available === false ? (
                    <AlertCircle className="h-4 w-4 text-[#d04e4e]" />
                  ) : null}
                </div>
              </div>
              {status.reason && (
                <p
                  className={`mt-1.5 px-0.5 text-xs ${
                    status.available === true
                      ? "text-[#3fa66a]"
                      : status.available === false
                      ? "text-[#d04e4e]"
                      : "text-[#8c827a]"
                  }`}
                >
                  {status.reason}
                </p>
              )}
              {username.trim() && (
                <p className="mt-1 px-0.5 text-[11px] text-[#8c827a]">
                  Eden 号：{formatUserEdenId({ displayName: username.trim() })}
                </p>
              )}
            </div>

            {/* 错误提示 */}
            {error && (
              <p className="text-center text-xs text-[#d04e4e]">
                {error}
              </p>
            )}

            {/* 操作主按钮：紧跟在输入区下方，绝不拉扯切底 */}
            <div className="pt-1">
              <button
                type="submit"
                disabled={isWakingBackend || submitting || checking || status.available === false}
                className="flex h-11 w-full items-center justify-center rounded-xl bg-[#b97d4d] text-sm font-bold text-white shadow-md transition-all hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60"
                style={{
                  boxShadow: "0 4px 14px rgba(185, 125, 77, 0.28)",
                }}
              >
                {isWakingBackend ? (
                  <div className="flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin text-white" />
                    <span>正在唤醒本地服务...</span>
                  </div>
                ) : submitting ? (
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                ) : status.isExisting ? (
                  "进入我的 Eden"
                ) : (
                  "开启我的 Eden"
                )}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
