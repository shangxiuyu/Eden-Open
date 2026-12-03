import type { ReactNode } from "react";
import { createPortal } from "react-dom";

export const MODAL_LAYER_CLASS = "z-[200]";
export const NESTED_MODAL_LAYER_CLASS = "z-[210]";

/**
 * Keeps blocking dialogs outside page-level stacking and clipping contexts.
 * Application shells, panels, and webview frames must not host modal overlays.
 */
export function ModalPortal({ children }: { children: ReactNode }) {
  if (typeof document === "undefined") return null;
  return createPortal(children, document.body);
}
