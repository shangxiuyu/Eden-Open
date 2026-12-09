import type { ComponentType } from "react";

/**
 * 插件权限声明 (基于最小权限原则)
 */
export type ExtensionPermission =
  | "chat:read"        // 监听或读取当前群聊/单聊消息
  | "chat:send"        // 以用户身份向当前会话发送消息
  | "agent:invoke"     // 调度/唤起特定 Agent
  | "context:sync"     // 读写群聊上下文与 TRA 蒸馏资产
  | "storage:kv";      // 插件私有 LocalStorage / KV 存储

/**
 * 插件入口类型定义：
 * - builtin: 官方原生 React 高性能组件
 * - iframe: 远程或本地沙箱 URL，用户/开发者自定义插件
 * - mini-program: Eden 本地轻量微应用 (Mini-Program 体系)
 */
export type ExtensionEntry =
  | { type: "builtin"; componentKey: string }
  | { type: "iframe"; url: string }
  | { type: "mini-program"; appId: string };

/**
 * 插件 Manifest 规范 (元数据定义契约)
 */
export interface EdenExtensionManifest {
  id: string;                         // 唯一插件 ID，如 "eden.builtin.blackboard"
  name: string;                       // 显示名称，如 "黑板"
  description?: string;               // 功能描述
  version: string;                    // 版本号，如 "1.0.0"
  icon: string;                       // 支持 Lucide 图标名、Emoji 或 SVG/图片 URL
  author?: string;                    // 作者或组织
  isBuiltin?: boolean;                // 是否为官方核心内置插件 (不可彻底删除，仅可隐藏)
  enabled: boolean;                   // 用户是否启用该插件
  order: number;                      // 排序权重 (数字越小越靠前)
  badge?: number | string | boolean;  // 小红点/光效/计数值
  defaultWidth?: number;              // 侧边栏默认宽度 (默认 380px)
  minWidth?: number;                  // 侧边栏最小宽度 (默认 280px)
  maxWidth?: number;                  // 侧边栏最大宽度 (默认 720px)
  permissions?: ExtensionPermission[];// 申请的安全权限
  entry: ExtensionEntry;              // 渲染入口
}

/**
 * 宿主向插件传递的标准 Props (原生组件)
 */
export interface SidecarExtensionProps {
  sessionId: string;
  isGroupChat: boolean;
  messages: Array<any>;
  activeAgents: Array<string>;
  sessionName?: string;
  onSendMessage: (content: string, mentions?: string[]) => void;
  onCloseSidecar: () => void;
  onMaximizeSidecar?: () => void;
}

/**
 * 原生内置插件组件的映射契约
 */
export type BuiltinComponentRegistry = Record<string, ComponentType<SidecarExtensionProps>>;

/**
 * 跨沙箱 (Iframe / SDK) RPC 通信消息协议
 */
export type BridgeMessageType =
  | "EDEN_EXT_INIT"           // 宿主 -> 插件: 初始化并发送初始上下文
  | "EDEN_EXT_CONTEXT_UPDATE" // 宿主 -> 插件: 群聊消息更新或会话切换
  | "EDEN_EXT_SEND_MESSAGE"   // 插件 -> 宿主: 请求发送群消息
  | "EDEN_EXT_INVOKE_AGENT"   // 插件 -> 宿主: 请求调用 Agent
  | "EDEN_EXT_STORAGE_GET"    // 插件 -> 宿主: 读取插件专属存储
  | "EDEN_EXT_STORAGE_SET"    // 插件 -> 宿主: 写入插件专属存储
  | "EDEN_EXT_RESIZE"         // 插件 -> 宿主: 建议调整侧栏宽度
  | "EDEN_EXT_NOTIFY"         // 插件 -> 宿主: 发出通知气泡/红点
  | "EDEN_MEMO_SAVE"          // 插件 -> 宿主: 保存插件数据
  | "EDEN_MEMO_UPDATED";      // 宿主 -> 插件: 插件数据已更新

export interface BridgeMessage<T = any> {
  source: "eden-host" | "eden-extension";
  pluginId: string;
  requestId?: string;
  type: BridgeMessageType;
  payload?: T;
}
