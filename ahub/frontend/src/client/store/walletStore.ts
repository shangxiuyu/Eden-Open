import { create } from "zustand";
import { walletAPI } from "@/services/api";

export type BalanceUpdater = number | ((prev: number | null) => number);

export interface CloudWallet {
  hasCloudAccount: boolean;
  balance: number | null;
  totalSpent?: number;
  credentialRejected?: boolean;
  hub?: string;
}

export function honestBalance(state: {
  balance: number | null;
  cloudWallet: CloudWallet | null;
}): number | null {
  if (state.cloudWallet?.hasCloudAccount) {
    return typeof state.cloudWallet.balance === "number"
      ? state.cloudWallet.balance
      : null;
  }
  return state.balance;
}

export interface WalletState {
  balance: number | null;
  cloudWallet: CloudWallet | null;
  currency: string;
  hasCloudAccount?: boolean;
  totalSpent?: number;
  credentialRejected?: boolean;
  hub?: string;
  isLoading: boolean;
  error: string | null;
  lastFetchedAt: number | null;

  /** Fetch current wallet balance from backend. */
  fetchWallet: (force?: boolean) => Promise<number | null>;
  /** Update wallet balance directly with a number or functional updater. */
  setBalance: (updater: BalanceUpdater) => void;
  /** Write a fresh cloud balance straight into the cloud wallet. */
  applyCloudBalance: (balance: number) => void;
  /** Increment or decrement balance by delta. */
  mutateBalance: (delta: number) => void;
  /** Reset store state (e.g. upon user logout). */
  resetWallet: () => void;
}

/** Read the cloud wallet, never letting a hub outage fail the local fetch. */
async function readCloudWallet(): Promise<CloudWallet> {
  try {
    const res = await walletAPI.getCloudWallet();
    if (!res || typeof res.hasCloudAccount !== "boolean") {
      return { hasCloudAccount: true, balance: null };
    }
    const wallet: CloudWallet = {
      hasCloudAccount: res.hasCloudAccount,
      balance: typeof res.balance === "number" ? res.balance : null,
      totalSpent: typeof res.totalSpent === "number" ? res.totalSpent : undefined,
    };
    if (res.credentialRejected === true) wallet.credentialRejected = true;
    if (typeof res.hub === "string") wallet.hub = res.hub;
    return wallet;
  } catch (_) {
    return { hasCloudAccount: true, balance: null };
  }
}

export const useWalletStore = create<WalletState>((set, get) => ({
  balance: null,
  cloudWallet: null,
  currency: "Token",
  isLoading: false,
  error: null,
  lastFetchedAt: null,

  fetchWallet: async (force = false) => {
    const now = Date.now();
    const { lastFetchedAt, isLoading, balance } = get();

    // Prevent redundant fetches if already loading or recently fetched (within 1.5s) unless forced
    if (!force && isLoading) return balance;
    if (!force && lastFetchedAt && now - lastFetchedAt < 1500) return balance;

    set({ isLoading: true, error: null });
    try {
      const [res, cloudWallet] = await Promise.all([
        walletAPI.getWallet(),
        readCloudWallet(),
      ]);
      const bal = typeof res?.balance === "number" ? res.balance : 0;
      set({
        balance: bal,
        cloudWallet,
        currency: res?.currency || "Token",
        hasCloudAccount: cloudWallet.hasCloudAccount,
        totalSpent: cloudWallet.totalSpent,
        credentialRejected: cloudWallet.credentialRejected,
        hub: cloudWallet.hub,
        isLoading: false,
        lastFetchedAt: Date.now(),
      });
      return bal;
    } catch (e: any) {
      set({ error: e?.message || "获取钱包失败", isLoading: false });
      return get().balance;
    }
  },

  applyCloudBalance: (balance: number) => {
    set((state) => ({
      cloudWallet: {
        hasCloudAccount: true,
        balance,
        totalSpent: state.cloudWallet?.totalSpent,
        hub: state.cloudWallet?.hub,
      },
      lastFetchedAt: Date.now(),
    }));
  },

  setBalance: (updater: BalanceUpdater) => {
    set((state) => {
      const newBal = typeof updater === "function" ? updater(state.balance) : updater;
      return {
        balance: newBal,
        lastFetchedAt: Date.now(),
      };
    });
  },

  mutateBalance: (delta: number) => {
    set((state) => ({
      balance: state.balance !== null ? state.balance + delta : delta,
      lastFetchedAt: Date.now(),
    }));
  },

  resetWallet: () => {
    set({
      balance: null,
      cloudWallet: null,
      currency: "Token",
      isLoading: false,
      error: null,
      lastFetchedAt: null,
    });
  },
}));

if (typeof window !== "undefined") {
  window.addEventListener("ahub:wallet-update", (e: any) => {
    const bal = e.detail?.balance;
    if (typeof bal === "number") {
      useWalletStore.getState().setBalance(bal);
      useWalletStore.getState().applyCloudBalance(bal);
    }
  });
}
