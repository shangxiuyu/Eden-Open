type SessionCleanup = () => Promise<void> | void;

let cleanupSession: SessionCleanup = () => undefined;

/**
 * Lets the composition root own session teardown without making auth import
 * the WebSocket service or tenant store. This keeps the dependency graph
 * one-way while logout still awaits cleanup before another account can start.
 */
export function registerAuthSessionCleanup(cleanup: SessionCleanup): () => void {
  cleanupSession = cleanup;
  return () => {
    if (cleanupSession === cleanup) cleanupSession = () => undefined;
  };
}

export async function runAuthSessionCleanup(): Promise<void> {
  await cleanupSession();
}
