/**
 * workerTimer.ts
 *
 * 专门解决现代浏览器与 Electron 桌面端在窗口最小化、失去焦点或处于后台时，
 * Chromium 内核对主线程 setInterval/setTimeout 实施强制降频节流至 60 秒（1-minute alignment）的问题。
 *
 * 核心原理：
 * Web Worker 运行在宿主独立线程中，不受 Chromium 页面可见性（Page Visibility / Background Throttling）的限制。
 * Worker 发出的 postMessage 事件以高优先级宏任务形式唤醒主线程，保障群聊消息轮询与 AI 自动响应达到秒级时效。
 */

type TimerCallback = () => void;

class WorkerTimerManager {
  private worker: Worker | null = null;
  private callbacks = new Map<number, TimerCallback>();
  private oneShotIds = new Set<number>();
  private nextId = 1;
  private fallbackTimers = new Map<number, any>();

  constructor() {
    this.initWorker();
  }

  private initWorker() {
    if (typeof window === "undefined" || typeof Worker === "undefined" || typeof Blob === "undefined") {
      return;
    }

    try {
      const workerCode = `
        var activeIntervals = new Map();
        var activeTimeouts = new Map();
        self.onmessage = function(e) {
          var data = e.data || {};
          var action = data.action;
          var id = data.id;
          var interval = data.interval;

          if (action === "setInterval") {
            if (activeIntervals.has(id)) {
              clearInterval(activeIntervals.get(id));
            }
            var t = setInterval(function() {
              self.postMessage({ id: id, kind: "interval" });
            }, interval);
            activeIntervals.set(id, t);
          } else if (action === "clearInterval") {
            if (activeIntervals.has(id)) {
              clearInterval(activeIntervals.get(id));
              activeIntervals.delete(id);
            }
          } else if (action === "setTimeout") {
            if (activeTimeouts.has(id)) {
              clearTimeout(activeTimeouts.get(id));
            }
            var st = setTimeout(function() {
              activeTimeouts.delete(id);
              self.postMessage({ id: id, kind: "timeout" });
            }, interval);
            activeTimeouts.set(id, st);
          } else if (action === "clearTimeout") {
            if (activeTimeouts.has(id)) {
              clearTimeout(activeTimeouts.get(id));
              activeTimeouts.delete(id);
            }
          }
        };
      `;
      const blob = new Blob([workerCode], { type: "application/javascript" });
      const objectUrl = URL.createObjectURL(blob);
      this.worker = new Worker(objectUrl);
      this.worker.onmessage = (e) => {
        const id = e.data?.id;
        if (typeof id === "number") {
          const cb = this.callbacks.get(id);
          if (this.oneShotIds.has(id)) {
            this.oneShotIds.delete(id);
            this.callbacks.delete(id);
          }
          if (cb) {
            try {
              cb();
            } catch (err) {
              console.error("[WorkerTimer] callback error:", err);
            }
          }
        }
      };
    } catch (err) {
      console.warn("[WorkerTimer] Failed to initialize Blob Worker, falling back to window.setInterval:", err);
      this.worker = null;
    }
  }

  setInterval(callback: TimerCallback, intervalMs: number): number {
    const id = this.nextId++;
    this.callbacks.set(id, callback);

    if (this.worker) {
      this.worker.postMessage({
        action: "setInterval",
        id,
        interval: intervalMs,
      });
    } else if (typeof window !== "undefined") {
      const timer = window.setInterval(callback, intervalMs);
      this.fallbackTimers.set(id, timer);
    }
    return id;
  }

  clearInterval(id: number): void {
    this.callbacks.delete(id);
    this.oneShotIds.delete(id);
    if (this.worker) {
      this.worker.postMessage({
        action: "clearInterval",
        id,
      });
    }
    if (this.fallbackTimers.has(id)) {
      if (typeof window !== "undefined") {
        window.clearInterval(this.fallbackTimers.get(id));
      }
      this.fallbackTimers.delete(id);
    }
  }

  setTimeout(callback: TimerCallback, delayMs: number): number {
    const id = this.nextId++;
    this.callbacks.set(id, callback);
    this.oneShotIds.add(id);

    if (this.worker) {
      this.worker.postMessage({
        action: "setTimeout",
        id,
        interval: delayMs,
      });
    } else if (typeof window !== "undefined") {
      const timer = window.setTimeout(() => {
        this.fallbackTimers.delete(id);
        this.oneShotIds.delete(id);
        const cb = this.callbacks.get(id);
        this.callbacks.delete(id);
        if (cb) {
          cb();
        }
      }, delayMs);
      this.fallbackTimers.set(id, timer);
    }
    return id;
  }

  clearTimeout(id: number): void {
    this.callbacks.delete(id);
    this.oneShotIds.delete(id);
    if (this.worker) {
      this.worker.postMessage({
        action: "clearTimeout",
        id,
      });
    }
    if (this.fallbackTimers.has(id)) {
      if (typeof window !== "undefined") {
        window.clearTimeout(this.fallbackTimers.get(id));
      }
      this.fallbackTimers.delete(id);
    }
  }
}

export const workerTimer = new WorkerTimerManager();
