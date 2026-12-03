"""
ProcessManager — Centralized process lifecycle management for AHub agents.

Provides:
 • Health check watchdog loop
 • Automatic restart on crash (with backoff)
 • Graceful shutdown of all managed processes
 • Status reporting for the frontend
"""

import asyncio
import time
from typing import Dict, Optional
from .agents import StdioAdapter


class ManagedProcess:
    """Metadata for a managed agent process."""
    __slots__ = ('agent', 'started_at', 'last_healthy', 'crash_count', 'restart_exhausted')

    def __init__(self, agent: StdioAdapter):
        self.agent = agent
        self.started_at: float = 0
        self.last_healthy: float = 0
        self.crash_count: int = 0
        self.restart_exhausted: bool = False


class ProcessManager:
    """
    Manages the lifecycle of all StdioAdapter processes.

    Usage:
        pm = ProcessManager()
        pm.register(agent)          # register agent for management
        await pm.start_watchdog()   # start health check loop
        await pm.shutdown_all()     # graceful shutdown
    """

    WATCHDOG_INTERVAL = 10  # seconds between health checks
    MAX_CRASH_COUNT = 5     # max restarts before giving up

    def __init__(self):
        self._managed: Dict[str, ManagedProcess] = {}  # agent_id -> ManagedProcess
        self._watchdog_task: Optional[asyncio.Task] = None
        self._running = False

    def register(self, agent: StdioAdapter):
        """Register an agent for lifecycle management."""
        mp = ManagedProcess(agent)
        self._managed[agent.id] = mp
        print(f"[ProcessManager] Registered: {agent.name} ({agent.id})")

    async def unregister(self, agent_id: str, stop: bool = True):
        """Unregister an agent from management."""
        if agent_id in self._managed:
            mp = self._managed[agent_id]
            if stop:
                print(f"[ProcessManager] Unregistering and stopping: {mp.agent.name}")
                await mp.agent.stop()
            else:
                print(f"[ProcessManager] Unregistering without stopping: {mp.agent.name}")
            del self._managed[agent_id]

    async def start_all(self):
        """Start all registered agent processes concurrently."""
        agent_ids = list(self._managed)
        if not agent_ids:
            return
        await asyncio.gather(
            *(self.start_agent(agent_id) for agent_id in agent_ids),
            return_exceptions=True,
        )

    async def start_agent(self, agent_id: str) -> bool:
        """Start a managed agent and make it visible to the watchdog."""
        mp = self._managed.get(agent_id)
        if not mp:
            return False
        try:
            await mp.agent.start()
            mp.started_at = time.monotonic()
            mp.last_healthy = time.monotonic()
            mp.crash_count = 0
            mp.restart_exhausted = False
            print(f"[ProcessManager] Started: {mp.agent.name}")
            return True
        except Exception as e:
            print(f"[ProcessManager] Failed to start {mp.agent.name}: {e}")
            return False

    async def start_watchdog(self):
        """Start the background health check loop."""
        if self._watchdog_task and not self._watchdog_task.done():
            return  # Already running
        self._running = True
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())
        print("[ProcessManager] Watchdog started")

    async def stop_watchdog(self):
        """Stop the watchdog loop."""
        self._running = False
        if self._watchdog_task:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except asyncio.CancelledError:
                pass
        print("[ProcessManager] Watchdog stopped")

    async def _watchdog_loop(self):
        """Periodically check all managed processes."""
        while self._running:
            try:
                await asyncio.sleep(self.WATCHDOG_INTERVAL)
                await self._check_all()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ProcessManager] Watchdog error: {e}")

    async def _check_all(self):
        """Check health of all managed processes."""
        for agent_id, mp in list(self._managed.items()):
            agent = mp.agent

            # A repeatedly crashing agent is intentionally paused until a
            # caller explicitly starts it again (for example after its local
            # runtime or configuration has been repaired).
            if mp.restart_exhausted:
                continue

            # Skip agents that haven't been started yet
            if agent.status == "stopped" and mp.started_at == 0:
                continue

            # Check if process is still alive
            # We access the internal runtime process for health checks
            runtime = getattr(agent, "runtime", None)
            proc = getattr(runtime, "_process", None)
            
            if proc is None or proc.returncode is not None:
                # Process died
                mp.crash_count += 1
                rc = proc.returncode if proc else "N/A"
                print(f"[ProcessManager] ⚠️ {agent.name} died "
                      f"(rc={rc}, crash #{mp.crash_count})")

                if mp.crash_count >= self.MAX_CRASH_COUNT:
                    mp.restart_exhausted = True
                    print(f"[ProcessManager] ❌ {agent.name} exceeded max crashes; "
                          "automatic restart is paused until manually restarted")
                    continue

                # Restart with backoff
                backoff = min(mp.crash_count * 2, 30)
                print(f"[ProcessManager] Restarting {agent.name} "
                      f"in {backoff}s...")
                await asyncio.sleep(backoff)

                try:
                    await agent.start()
                    mp.started_at = time.monotonic()
                    mp.last_healthy = time.monotonic()
                    print(f"[ProcessManager] ✅ {agent.name} restarted")
                except Exception as e:
                    print(f"[ProcessManager] ❌ {agent.name} restart failed: {e}")
            else:
                # Process is alive
                now = time.monotonic()
                if mp.started_at == 0:
                    # Dynamically-created agents may lazily start themselves on
                    # their first message instead of through start_agent().
                    mp.started_at = now
                mp.last_healthy = now
                # Reset the crash budget once the process has stayed healthy long enough,
                # so a genuinely recovered agent regains its restart allowance (a fast
                # flapping agent still trips MAX_CRASH_COUNT and is given up on).
                if mp.crash_count > 0 and mp.started_at and (now - mp.started_at) > 60:
                    mp.crash_count = 0

    async def shutdown_all(self):
        """Gracefully shutdown all managed processes."""
        print("[ProcessManager] Shutting down all agents...")
        await self.stop_watchdog()

        tasks = []
        for mp in self._managed.values():
            tasks.append(mp.agent.stop())

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for i, (mp, result) in enumerate(
                    zip(self._managed.values(), results)):
                if isinstance(result, Exception):
                    print(f"[ProcessManager] Error stopping "
                          f"{mp.agent.name}: {result}")

        print("[ProcessManager] All agents stopped")

    def get_status(self) -> Dict[str, dict]:
        """Get status of all managed processes."""
        statuses = {}
        for agent_id, mp in self._managed.items():
            agent = mp.agent
            runtime = getattr(agent, "runtime", None)
            proc = getattr(runtime, "_process", None)
            alive = proc is not None and proc.returncode is None

            statuses[agent_id] = {
                "name": agent.name,
                "state": agent.status,
                "alive": alive,
                "pid": proc.pid if proc and alive else None,
                "crash_count": mp.crash_count,
                "restart_exhausted": mp.restart_exhausted,
                "uptime": (time.monotonic() - mp.started_at)
                          if mp.started_at and alive else 0,
            }
        return statuses


# Module-level singleton
process_manager = ProcessManager()
