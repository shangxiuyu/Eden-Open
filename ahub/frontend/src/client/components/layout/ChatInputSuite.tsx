import React, { useState, useEffect, useRef } from "react";
import {
  Smile,
  Plus,
  Paperclip,
  Star,
  History,
  Newspaper,
  PackageOpen,
  Gift,
  Send,
  Square,
  X,
} from "lucide-react";
import { MentionDropdown } from "../common/MentionDropdown";
import { FavoriteCard } from "../common/FavoritePicker";
import { ShareCard } from "./ChatWindow";
import { getChatDraft, storeChatDraft, clearChatDraft } from "~/utils/chatDrafts";
import type { FavoriteRef, ShareRef } from "@shared/types";

// 表情列表
const ALL_EMOJIS = [
  "😊", "😂", "🤣", "🥰", "😍", "🤩", "😘", "😜", "🤪", "🤫", "🤔", "🙄", "😏", "😑", "😴", "😷", "😈", "🤡", "🤠", "🥳", "😎", "🤓", "😭", "😡", "😱", "👻", "👽", "💩", "💀", "👾",
  "👍", "👎", "👏", "🙌", "🙏", "🤝", "👊", "✊", "🤛", "🤜", "🤞", "✌️", "🤘", "👌", "👈", "👉", "👆", "👇", "👋", "✍️", "💪", "🧠", "👀",
  "❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍", "💔", "❣️", "💕", "💞", "💓", "💗", "💖", "💘", "💝", "💟", "💬", "💭", "🌟", "✨", "⚡️", "🔥", "💥", "🌈", "☀️", "🌙", "☁️",
  "🐱", "🐶", "🦊", "🐻", "🐼", "🐨", "🐯", "🦁", "🐮", "🐷", "🐸", "🐵", "🐔", "🐧", "🦄", "🐝", "🐛", "🐙", "🐠", "🦋", "🌸", "🌹", "🌻", "🍀", "🍁", "🌲", "🌴", "🌵",
  "🍎", "🍊", "🍋", "🍌", "🍉", "🍇", "🍓", "🍒", "🍑", "🍍", "🥑", "🍟", "🍕", "🍔", "🍣", "🍦", "🍩", "🍪", "🎂", "🍫", "☕️", "🍺", "🥤",
  "🎉", "🎈", "🎁", "🏆", "🏅", "🎬", "🎤", "🎧", "🎨", "🎸", "🎮", "⚽️", "🏀", "🚗", "🚀", "✈️", "🗼", "🎡", "🎢", "🏖️", "🏕️",
  "💻", "📱", "⌚️", "🖥️", "📷", "📖", "📚", "📝", "✏️", "📎", "📁", "💼", "📅", "💡", "🔑", "🔒", "🛠️", "🛒", "💰", "✉️", "📦"
];

export interface ChatInputSuiteProps {
  sessionId: string;
  isPendingLocalSession: boolean;
  isGenerating: boolean;
  sessionMembers: Array<{
    id: string;
    name: string;
    avatar?: string;
    description?: string;
    displayName?: string;
    mentionText?: string;
    ownerUserId?: string;
    isMine?: boolean;
    type?: string;
  }>;
  onClearQuotedMessage: () => void;
  pendingFavorite?: FavoriteRef | null;
  onClearPendingFavorite: () => void;
  pendingShare?: ShareRef | null;
  onClearPendingShare: () => void;
  selectedFiles: File[];
  onSelectedFilesChange: (files: File[] | ((prev: File[]) => File[])) => void;
  onFileClick: () => void;
  onOpenFavoritePicker: () => void;
  onOpenSessionRecordPicker: () => void;
  onOpenSharePicker: (type: "article" | "miniProgram") => void;
  onOpenRedPacketComposer: () => void;
  onSend: (content: string) => void;
  onCancelGeneration: () => void;
}

export const ChatInputSuite = React.memo(function ChatInputSuiteComponent({
  sessionId,
  isPendingLocalSession,
  isGenerating,
  inputPlaceholder,
  sessionMembers,
  quotedMessage,
  onClearQuotedMessage,
  pendingFavorite,
  onClearPendingFavorite,
  pendingShare,
  onClearPendingShare,
  selectedFiles,
  onSelectedFilesChange,
  onFileClick,
  onOpenFavoritePicker,
  onOpenSessionRecordPicker,
  onOpenSharePicker,
  onOpenRedPacketComposer,
  onSend,
  onCancelGeneration,
}: ChatInputSuiteProps) {
  const [inputValue, setInputValue] = useState(() => getChatDraft(sessionId));
  const [cursorPosition, setCursorPosition] = useState(0);
  const [showMentionDropdown, setShowMentionDropdown] = useState(false);
  const [mentionFilter, setMentionFilter] = useState("");
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [showAttachMenu, setShowAttachMenu] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const emojiPickerRef = useRef<HTMLDivElement>(null);
  const attachMenuRef = useRef<HTMLDivElement>(null);
  const skipDraftPersistenceRef = useRef(false);

  // 切换会话时读取对应的草稿
  useEffect(() => {
    skipDraftPersistenceRef.current = true;
    setInputValue(getChatDraft(sessionId));
    setShowMentionDropdown(false);
    setShowEmojiPicker(false);
    setShowAttachMenu(false);
  }, [sessionId]);

  // 草稿自动防抖存储
  useEffect(() => {
    if (skipDraftPersistenceRef.current) {
      skipDraftPersistenceRef.current = false;
      return;
    }
    const timer = setTimeout(() => {
      storeChatDraft(sessionId, inputValue);
    }, 300);
    return () => clearTimeout(timer);
  }, [inputValue, sessionId]);

  // 自动调整高度
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
    }
  }, [inputValue]);

  // 点击外部关闭弹窗
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (emojiPickerRef.current && !emojiPickerRef.current.contains(event.target as Node)) {
        setShowEmojiPicker(false);
      }
      if (attachMenuRef.current && !attachMenuRef.current.contains(event.target as Node)) {
        setShowAttachMenu(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // 输入变化监听与 @ 提及触发
  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const newValue = e.target.value;
    const newCursor = e.target.selectionStart;
    setInputValue(newValue);
    setCursorPosition(newCursor);

    // 检测 @ 提及触发逻辑（仅当会话中有其他成员时）
    const textBeforeCursor = newValue.substring(0, newCursor);
    const lastAtIndex = textBeforeCursor.lastIndexOf("@");
    if (lastAtIndex !== -1 && sessionMembers.length > 0) {
      const charBeforeAt = lastAtIndex > 0 ? textBeforeCursor[lastAtIndex - 1] : "";
      // 只要 @ 前面不是英文字母/数字（如邮箱 user@ 场景），中文、标点、空格或句首均可触发
      if (!/[a-zA-Z0-9]/.test(charBeforeAt)) {
        const textAfterAt = textBeforeCursor.substring(lastAtIndex + 1);
        if (!/[\s\n]/.test(textAfterAt)) {
          setMentionFilter(textAfterAt);
          setShowMentionDropdown(true);
          return;
        }
      }
    }
    setShowMentionDropdown(false);
  };

  // 选择成员提及
  const handleSelectMention = (agentName: string) => {
    const textBeforeCursor = inputValue.substring(0, cursorPosition);
    const textAfterCursor = inputValue.substring(cursorPosition);
    const lastAtIndex = textBeforeCursor.lastIndexOf("@");
    if (lastAtIndex !== -1) {
      const newValue =
        inputValue.substring(0, lastAtIndex) + `@${agentName} ` + textAfterCursor;
      setInputValue(newValue);
      const newCursorPos = lastAtIndex + agentName.length + 2;
      setCursorPosition(newCursorPos);
      setShowMentionDropdown(false);

      setTimeout(() => {
        if (textareaRef.current) {
          textareaRef.current.setSelectionRange(newCursorPos, newCursorPos);
          textareaRef.current.focus();
        }
      }, 0);
    }
  };

  // 表情选择
  const handleEmojiSelect = (emoji: string) => {
    const start = textareaRef.current?.selectionStart || inputValue.length;
    const end = textareaRef.current?.selectionEnd || inputValue.length;
    const newValue = inputValue.substring(0, start) + emoji + inputValue.substring(end);
    setInputValue(newValue);
    setShowEmojiPicker(false);

    setTimeout(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        const nextPos = start + emoji.length;
        textareaRef.current.setSelectionRange(nextPos, nextPos);
      }
    }, 0);
  };

  // 发送动作
  const triggerSend = () => {
    if (isPendingLocalSession) return;
    const trimmed = inputValue.trim();
    if (!trimmed && selectedFiles.length === 0 && !pendingFavorite && !pendingShare) return;

    const contentToSend = inputValue;
    setInputValue("");
    clearChatDraft(sessionId);
    setShowMentionDropdown(false);
    onSend(contentToSend);

    setTimeout(() => {
      textareaRef.current?.focus();
    }, 0);
  };

  // 键盘快捷键监听
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // 输入法组字期间不触发发送
    if ((e.nativeEvent as any).isComposing || (e.nativeEvent as any).keyCode === 229) {
      return;
    }

    if (showMentionDropdown) {
      if (["ArrowUp", "ArrowDown", "Enter", "Tab", "Escape"].includes(e.key)) {
        return;
      }
    }

    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      triggerSend();
    }
  };

  // 粘贴图片/文件处理
  const handlePaste = (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;

    const pastedFiles: File[] = [];
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.kind === "file") {
        const file = item.getAsFile();
        if (file) pastedFiles.push(file);
      }
    }
    if (pastedFiles.length > 0) {
      e.preventDefault();
      onSelectedFilesChange((prev) => [...prev, ...pastedFiles]);
    }
  };

  const hasSendContent =
    inputValue.trim().length > 0 ||
    selectedFiles.length > 0 ||
    Boolean(pendingFavorite) ||
    Boolean(pendingShare);

  return (
    <div className="relative w-full">
      {/* 成员 @ 提及下拉建议框 */}
      {showMentionDropdown && (
        <div className="absolute bottom-full left-0 mb-2 z-50">
          <MentionDropdown
            agents={sessionMembers as any}
            filter={mentionFilter}
            onSelect={handleSelectMention}
            onClose={() => setShowMentionDropdown(false)}
          />
        </div>
      )}

      {/* 待发送引用卡片 */}
      {quotedMessage && (
        <div className="mb-2 flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-premium-bg-secondary/60 border border-premium-border/60 text-xs text-premium-text-secondary animate-in fade-in slide-in-from-bottom-1 duration-150">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="font-semibold text-primary/90 flex-shrink-0">
              回复 {quotedMessage.senderName || "AI"}:
            </span>
            <span className="truncate">{quotedMessage.content}</span>
          </div>
          <button
            type="button"
            onClick={onClearQuotedMessage}
            className="text-premium-text-tertiary hover:text-red-500 transition-colors flex-shrink-0"
            title="取消引用"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* 待发送文件药丸卡片列表 */}
      {selectedFiles.length > 0 && (
        <div className="flex flex-wrap gap-2 px-1 mb-2 max-h-[120px] max-w-full min-w-0 overflow-y-auto nice-scrollbar">
          {selectedFiles.map((file, idx) => (
            <div
              key={idx}
              className="flex min-w-0 max-w-full items-center gap-1.5 px-2.5 py-1 rounded-lg bg-premium-bg-main border border-premium-border/80 text-xs text-premium-text-secondary animate-in fade-in zoom-in-95 duration-150"
            >
              {file.type.startsWith("image/") ? (
                <img
                  src={URL.createObjectURL(file)}
                  alt={file.name}
                  className="w-6 h-6 rounded object-cover border border-premium-border/60"
                />
              ) : (
                <Paperclip size={12} className="text-premium-text-tertiary" />
              )}
              <span className="min-w-0 max-w-[140px] truncate font-medium">{file.name}</span>
              <span className="text-[10px] text-premium-text-tertiary">
                ({(file.size / 1024).toFixed(1)} KB)
              </span>
              <button
                type="button"
                onClick={() => {
                  onSelectedFilesChange((prev) => prev.filter((_, i) => i !== idx));
                }}
                className="ml-1 text-premium-text-tertiary hover:text-red-500 transition-colors focus:outline-none"
                title="移除"
              >
                ×
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => onSelectedFilesChange([])}
            className="text-[11px] text-premium-text-tertiary hover:text-premium-text-primary px-1.5 transition-colors self-center font-medium focus:outline-none"
          >
            清空文件
          </button>
        </div>
      )}

      {/* 待发送收藏卡片 */}
      {pendingFavorite && (
        <div className="px-1 mb-2 animate-in fade-in slide-in-from-bottom-1 duration-150">
          <FavoriteCard
            favorite={pendingFavorite}
            variant="pending"
            onRemove={onClearPendingFavorite}
          />
        </div>
      )}

      {/* 待发送公众号 / 小程序分享卡片 */}
      {pendingShare && (
        <div className="px-1 mb-2 animate-in fade-in slide-in-from-bottom-1 duration-150">
          <ShareCard
            share={pendingShare}
            variant="pending"
            onRemove={onClearPendingShare}
          />
        </div>
      )}

      <div className="flex min-w-0 items-end gap-2 sm:gap-3 w-full">
        {/* 输入框主容器 */}
        <div className="chat-mobile-composer flex-1 min-w-0 flex items-end relative bg-premium-bg-secondary/45 border border-premium-border/70 rounded-lg transition-[border-color,box-shadow] duration-150 focus-within:border-primary/40 focus-within:ring-2 focus-within:ring-primary/10">
          <textarea
            ref={textareaRef}
            value={inputValue}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            onMouseDown={(e) => {
              e.stopPropagation();
            }}
            onClick={(e) => {
              e.stopPropagation();
              setTimeout(() => {
                if (textareaRef.current) {
                  textareaRef.current.focus();
                }
              }, 0);
            }}
            placeholder={inputPlaceholder}
            disabled={isPendingLocalSession}
            className="chat-message-scrollbar relative flex-1 min-w-0 w-full min-h-11 max-h-[160px] py-3 pl-3.5 pr-1 text-sm leading-5 bg-transparent border-none outline-none text-premium-text-primary placeholder:text-premium-text-tertiary/70 resize-none overflow-x-hidden z-10"
            style={{ caretColor: "var(--color-primary, currentColor)", WebkitAppRegion: "no-drag" } as React.CSSProperties}
            rows={1}
          />

          {/* 右侧操作按钮组 */}
          <div className="flex items-center h-11 pr-1.5 gap-0.5 flex-shrink-0 z-20">
            {/* 表情按钮 */}
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowEmojiPicker(!showEmojiPicker)}
                className={`size-8 rounded-md flex items-center justify-center transition-colors focus:outline-none ${
                  showEmojiPicker
                    ? "text-primary bg-premium-bg-hover"
                    : "text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover"
                }`}
                title="选择表情"
              >
                <Smile size={18} />
              </button>

              {/* 表情悬浮面板 */}
              {showEmojiPicker && (
                <div
                  ref={emojiPickerRef}
                  className="absolute bottom-10 right-0 w-72 p-3 bg-popover border border-premium-border rounded-lg shadow-lg z-50 animate-in fade-in slide-in-from-bottom-1 duration-150"
                >
                  <div className="grid grid-cols-6 gap-1.5 max-h-[200px] overflow-y-auto pr-1.5 emoji-scroll-container">
                    {ALL_EMOJIS.map((emoji, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handleEmojiSelect(emoji)}
                        className="w-8 h-8 flex items-center justify-center text-xl hover:bg-premium-bg-hover rounded-lg transition-colors active:scale-90 focus:outline-none"
                      >
                        {emoji}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* 「+」附加菜单 */}
            <div className="relative" ref={attachMenuRef}>
              <button
                type="button"
                onClick={() => setShowAttachMenu((v) => !v)}
                className={`size-8 rounded-md flex items-center justify-center transition-colors focus:outline-none ${
                  showAttachMenu
                    ? "text-primary bg-premium-bg-hover"
                    : "text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover"
                }`}
                title="添加附件"
              >
                <Plus size={18} />
              </button>

              {showAttachMenu && (
                <div className="absolute bottom-10 right-0 w-44 p-1 bg-popover border border-premium-border rounded-lg shadow-lg z-50 animate-in fade-in slide-in-from-bottom-1 duration-150">
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onFileClick();
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Paperclip size={15} className="text-premium-text-tertiary" />
                    本地文件
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onOpenFavoritePicker();
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Star size={15} className="text-yellow-500" fill="currentColor" />
                    收藏
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onOpenSessionRecordPicker();
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <History size={15} className="text-sky-500" />
                    聊天记录
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onOpenSharePicker("article");
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Newspaper size={15} className="text-orange-500" />
                    公众号
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onOpenSharePicker("miniProgram");
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <PackageOpen size={15} className="text-emerald-500" />
                    小程序
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setShowAttachMenu(false);
                      onOpenRedPacketComposer();
                    }}
                    className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-left text-[13px] text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                  >
                    <Gift size={15} className="text-[#e23b2e]" />
                    红包
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* 发送 / 停止 按钮 */}
        <div className="flex items-center flex-shrink-0 h-11">
          <button
            type="button"
            onClick={isGenerating ? onCancelGeneration : triggerSend}
            disabled={isPendingLocalSession || (!isGenerating && !hasSendContent)}
            className={`size-10 rounded-lg transition-[background-color,color,opacity] duration-150 flex items-center justify-center ${
              isGenerating || hasSendContent
                ? "bg-primary text-primary-foreground hover:opacity-90"
                : "text-muted-foreground bg-muted/70 border border-border cursor-not-allowed opacity-55"
            }`}
            title={isGenerating ? "停止当前回复" : "发送"}
            aria-label={isGenerating ? "停止当前回复" : "发送"}
          >
            {isGenerating ? <Square size={15} fill="currentColor" /> : <Send size={17} />}
          </button>
        </div>
      </div>
    </div>
  );
});
