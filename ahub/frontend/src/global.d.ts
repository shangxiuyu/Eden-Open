// Ambient declarations for static asset imports so TS can resolve them.
// Vite handles the actual bundling; these just satisfy the type checker.
declare module "*.png" {
  const src: string;
  export default src;
}
declare module "*.jpg" {
  const src: string;
  export default src;
}
declare module "*.jpeg" {
  const src: string;
  export default src;
}
declare module "*.gif" {
  const src: string;
  export default src;
}
declare module "*.svg" {
  const src: string;
  export default src;
}
declare module "*.webp" {
  const src: string;
  export default src;
}

// JS/JSX modules without their own types — let consumers treat them as `any`
// rather than erroring on the missing declaration (these files aren't TS-checked).
declare module "@/lib/utils";
declare module "~/lib/utils";
declare module "@/lib/motion";
declare module "@/components/ui/badge";
declare module "@/components/ui/button";
declare module "@/components/ui/card";
declare module "@/components/ui/dialog";
declare module "@/components/ui/input";
declare module "@/components/ui/label";
declare module "@/components/ui/separator";
declare module "@/store/authStore";

interface Window {
  ahubNativeView?: {
    attach?: (
      url: string,
      bounds: { x: number; y: number; width: number; height: number },
      meta?: { agentId?: string; agentName?: string; avatar?: string }
    ) => Promise<NativeWebTabsState | void>;
    setBounds?: (bounds: { x: number; y: number; width: number; height: number }) => void;
    activateTab?: (tabId: string) => Promise<NativeWebTabsState | void>;
    closeTab?: (tabId: string) => Promise<NativeWebTabsState | void>;
    reload?: (ignoreCache?: boolean) => void;
    onTabsChanged?: (cb: (payload: NativeWebTabsState) => void) => () => void;
    detach?: () => void;
  };
  ahubLinkPreview?: {
    attach?: (url: string, bounds: { x: number; y: number; width: number; height: number }) => Promise<void>;
    setBounds?: (bounds: { x: number; y: number; width: number; height: number }) => void;
    detach?: () => void;
    goBack?: () => void;
    goForward?: () => void;
    reload?: () => void;
    onEvent?: (cb: (payload: any) => void) => () => void;
  };
  ahubDesktop?: {
    selectDirectory?: (current?: string) => Promise<{
      path?: string | null;
      canceled?: boolean;
      error?: string;
    }>;
    openExternal?: (url: string) => Promise<{
      ok?: boolean;
      error?: string;
    }>;
    onGlobalSelectionFavorite?: (
      cb: (payload: { text: string; sourceApp?: string }) => void
    ) => () => void;
    notifyGlobalSelection?: (ok: boolean, message?: string) => void;
    getGlobalSelectionMode?: () => Promise<"in-app" | "global" | "disabled">;
    setGlobalSelectionMode?: (
      mode: "in-app" | "global" | "disabled"
    ) => Promise<{ ok: boolean; mode: "in-app" | "global" | "disabled" }>;
    openAccessibilitySettings?: () => Promise<{ ok: boolean; error?: string }>;
  };
}

interface NativeWebTab {
  id: string;
  title: string;
  url: string;
  closable: boolean;
}

interface NativeWebTabsState {
  tabs: NativeWebTab[];
  activeTabId: string;
}

// Electron <webview> tag — not part of React's built-in JSX elements.
// Declare it so TSX usages with string attributes type-check.
declare namespace JSX {
  interface IntrinsicElements {
    webview: React.DetailedHTMLProps<
      React.HTMLAttributes<HTMLElement> & {
        src?: string;
        preload?: string;
        partition?: string;
        useragent?: string;
        allowpopups?: string;
        disablewebsecurity?: string;
        ref?: React.Ref<HTMLElement>;
      },
      HTMLElement
    >;
  }
}
