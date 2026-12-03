"""Server-independent startup and shutdown orchestration."""

from __future__ import annotations

import asyncio
import logging
import os
import traceback

logger = logging.getLogger("ahub.startup")
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Iterable

from ahub.agents import StdioAdapter
from ahub.config import ConfigLoader
from ahub.core import Message
from ahub import deepseek_harness
from ahub.principal import LOCAL_TENANT_ID
from ahub.security import RuntimeMode
from ahub.startup_status import StartupStatus


class StartupOrchestrator:
    """Own the ordered lifecycle policy while the server supplies runtime ports."""

    def __init__(
        self,
        *,
        hub: Any,
        agent_manager: Any,
        database: Any,
        process_manager: Any,
        terminal_manager: Any,
        agent_creation_service: Any,
        make_bridge: Callable[[Any], Any],
        bind_bridge: Callable[[Any], None],
        startup_requirements: Callable[[Any], dict[str, bool]],
        load_runtime: Callable[[], Any],
        remove_legacy_guide: Callable[[str], None],
        system_agent_ids: Iterable[str],
        config_path: str = "ahub.yaml",
    ):
        self._hub = hub
        self._agent_manager = agent_manager
        self._database = database
        self._process_manager = process_manager
        self._terminal_manager = terminal_manager
        self._agent_creation_service = agent_creation_service
        self._make_bridge = make_bridge
        self._bind_bridge = bind_bridge
        self._startup_requirements = startup_requirements
        self._load_runtime = load_runtime
        self._remove_legacy_guide = remove_legacy_guide
        self._system_agent_ids = frozenset(system_agent_ids)
        self._config_path = config_path
        self._bridge: Any = None
        self._process_start_task: asyncio.Task[None] | None = None
        self._autoscan_task: asyncio.Task[None] | None = None

    async def start(self, app: Any) -> None:
        runtime = self._load_runtime()
        app.state.runtime_config = runtime
        status: StartupStatus = app.state.startup_status
        status.activate(self._startup_requirements(runtime))
        status.mark_ready("runtime_config")
        for warning in runtime.warnings:
            print(f"[Runtime] Warning: {warning}", flush=True)
        print(
            f"[Lifespan] Starting up (runtime={runtime.mode.value}, "
            f"bind={runtime.bind_host}, auth_required={runtime.auth_required})...",
            flush=True,
        )

        await self._init_mini_programs(status)
        await self._load_configuration(status)
        self._bind_core_bridge(status)
        await self._recover_database(app, runtime, status)
        self._configure_provider()
        await self._start_processes(status)
        await self._restore_ownership(runtime, status)
        await self._start_background_services(status)
        # Last: a scan can add provider configs, and nothing in this boot should
        # retroactively pick a different provider because of them. Run it in the
        # background after yielding so HTTP opens immediately (~3.8s saved).
        self._autoscan_task = asyncio.create_task(self._run_autoscan_background())
        print(f"Ahub server started. Registered agents: {list(self._hub.registered_agents.keys())}")

    async def stop(self, app: Any) -> None:
        print("[Lifespan] Shutting down...", flush=True)
        await self._stop_module_service(
            "ahub.proactive_heartbeat", "proactive_heartbeat_scheduler", "AIHeartbeat"
        )
        await self._stop_module_service(
            "ahub.agent_mail_dispatcher", "agent_mail_dispatcher", "AgentMail dispatcher"
        )
        await self._stop_module_service(
            "ahub.article_publisher", "article_publisher", "ArticlePublisher"
        )
        await self._stop_module_service(
            "ahub.scheduled_tasks", "scheduled_task_runner", "Scheduled Task Runner"
        )
        try:
            from ahub.task_supervisor import task_supervisor
            await task_supervisor.stop_watchdog()
        except Exception:
            pass
        await self._stop("hub", self._hub.shutdown)
        runtime = getattr(self._hub, "mini_program_runtime", None)
        if runtime:
            await self._stop("mini-program runtimes", runtime.shutdown_all)
        await self._stop("terminal sessions", self._terminal_manager.shutdown)
        if self._autoscan_task and not self._autoscan_task.done():
            self._autoscan_task.cancel()
            try:
                await self._autoscan_task
            except asyncio.CancelledError:
                pass
        self._autoscan_task = None
        if self._process_start_task and not self._process_start_task.done():
            self._process_start_task.cancel()
            try:
                await self._process_start_task
            except asyncio.CancelledError:
                pass
        self._process_start_task = None
        await self._stop("agent processes", self._process_manager.shutdown_all)
        await self._stop("database", self._database.close)
        app.state.db_ready = False
        app.state.startup_status.deactivate()
        print("[Lifespan] Shutdown complete.", flush=True)

    async def _init_mini_programs(self, status: StartupStatus) -> None:
        self._hub.mini_program_manager = None
        try:
            from ahub.builtin_mini_programs import resource_root
            from ahub.mini_program_manager import MiniProgramManager

            builtin_root = resource_root()
            self._hub.mini_program_manager = MiniProgramManager(
                os.getcwd(),
                builtin_dir=str(builtin_root) if builtin_root else None,
            )
            status.mark_ready("mini_program_manager")
        except Exception as exc:
            status.mark_failure("mini_program_manager", "initialization_failed")
            print(f"[Startup] Error initializing MiniProgramManager: {exc}")

        self._hub.mini_program_runtime = None
        try:
            from ahub.mini_program_runtime import MiniProgramRuntime
            from ahub.mini_program_data_migrator import MiniProgramDataMigrator

            mp_data_root = os.environ.get("EDEN_MP_DATA_ROOT") or os.environ.get("AHUB_MP_DATA_DIR")
            if not mp_data_root:
                mp_data_root = os.path.join(os.getcwd(), ".ahub", "mini_program_data")

            try:
                MiniProgramDataMigrator.auto_merge_all(mp_data_root)
            except Exception as mig_err:
                print(f"[Startup] Warning during mini program auto-merge: {mig_err}")

            self._hub.mini_program_runtime = MiniProgramRuntime(
                data_root=mp_data_root
            )
            status.mark_ready("mini_program_runtime")
        except Exception as exc:
            status.mark_failure("mini_program_runtime", "initialization_failed")
            print(f"[Startup] Error initializing MiniProgramRuntime: {exc}")

        try:
            from ahub.miniprogram_api import ensure_external_skill_link

            ensure_external_skill_link()
            status.mark_ready("external_skill_link")
        except Exception as exc:
            status.mark_failure("external_skill_link", "link_failed")
            print(f"[Startup] Error linking external agent-skill: {exc}")

        try:
            from ahub.lifestyle_runtime import ensure_lifestyle_skills_installed

            ensure_lifestyle_skills_installed()
            status.mark_ready("lifestyle_skills")
        except Exception as exc:
            status.mark_failure("lifestyle_skills", "install_failed")
            print(f"[Startup] Error installing bundled lifestyle skills: {exc}")

        try:
            from ahub.eden_instructions import ensure_eden_instructions_file

            ensure_eden_instructions_file()
        except Exception as exc:
            print(f"[Startup] Error ensuring ~/.eden/EDEN.md: {exc}")

        try:
            from ahub.tree_skill import ensure_tree_skill_installed

            ensure_tree_skill_installed()
            status.mark_ready("tree_skill")
        except Exception as exc:
            status.mark_failure("tree_skill", "install_failed")
            print(f"[Startup] Error installing bundled Tree skill: {exc}")

    async def _load_configuration(self, status: StartupStatus) -> None:
        try:
            ConfigLoader.load_from_file(self._hub, self._config_path)
            status.mark_ready("configuration")
        except Exception as exc:
            status.mark_failure("configuration", "load_failed")
            print(f"[Startup] Error loading config: {exc}")

        try:
            from ahub.billing import billing, load_billing_config

            billing.configure(load_billing_config(self._config_path))
            status.mark_ready("billing")
        except Exception as exc:
            status.mark_failure("billing", "configuration_failed")
            print(f"[Startup] Error configuring billing: {exc}")

        try:
            self._agent_manager.discover_and_register()
            status.mark_ready("agent_discovery")
        except Exception as exc:
            status.mark_failure("agent_discovery", "discovery_failed")
            print(f"[Startup] Error discovering external agents: {exc}")

        try:
            # A reserved port changes every launch, so an Eden-written Codex
            # provider block from last session points at nothing. Best-effort:
            # a config we do not own is never touched.
            from ahub.cli_model_apply import (
                refresh_claude_gateway_base_url,
                refresh_codex_gateway_base_url,
                refresh_grok_gateway_base_url,
                refresh_opencode_gateway_base_url,
            )

            refresh_codex_gateway_base_url()
            # Same port, different file: Claude Code keeps its endpoint in
            # ~/.claude/settings.json rather than a provider block.
            refresh_claude_gateway_base_url()
            # And opencode keeps it in its provider map, in opencode.json.
            refresh_opencode_gateway_base_url()
            # Grok keeps one copy per model, in ~/.grok/config.toml.
            refresh_grok_gateway_base_url()
        except Exception as exc:
            print(f"[Startup] Gateway addresses not refreshed: {exc}")

    def _bind_core_bridge(self, status: StartupStatus) -> None:
        self._bridge = self._make_bridge()
        self._hub.register(self._bridge)
        self._bind_bridge(self._bridge)
        status.mark_ready("core_bridge")

    async def _recover_database(self, app: Any, runtime: Any, status: StartupStatus) -> None:
        print("[Startup] Starting room recovery...", flush=True)
        try:
            revision = await self._database.check_schema_revision()
            if runtime.mode is RuntimeMode.HOSTED:
                await self._database.require_assigned_tenant_data()
                restored = await self._agent_creation_service.restore_hosted_agents()
                print(f"[Startup] Restored {restored} hosted remote agents", flush=True)
            print(f"[Startup] Database revision: {revision}", flush=True)
            index_loader = getattr(self._database, "get_room_record_index", None)
            if callable(index_loader):
                saved_rooms = list((await index_loader()).values())
            else:
                saved_rooms = await self._database.get_all_rooms()
            print(f"[Startup] Found {len(saved_rooms)} rooms in DB.", flush=True)
            room_ids = [r["id"] for r in saved_rooms]
            bulk_loader = getattr(self._database, "get_recent_room_histories_bulk", None)
            histories_by_room = (
                await bulk_loader(room_ids, limit=50)
                if callable(bulk_loader)
                else None
            )
            total_messages = 0
            for record in saved_rooms:
                preloaded = (
                    histories_by_room.get(record["id"], [])
                    if histories_by_room is not None
                    else None
                )
                total_messages += await self._recover_room(record, preloaded_history=preloaded)
            print(
                f"[Startup] Successfully recovered {len(saved_rooms)} rooms "
                f"({total_messages} history messages) from database.",
                flush=True,
            )
            app.state.db_ready = True
            status.mark_ready("database")
        except Exception as exc:
            app.state.db_ready = False
            status.mark_failure("database", "recovery_failed")
            print(f"[Startup] CRITICAL ERROR recovering rooms: {exc}", flush=True)
            traceback.print_exc()

    async def _recover_room(
        self,
        record: dict[str, Any],
        *,
        preloaded_history: list[dict[str, Any]] | None = None,
    ) -> int:
        recovered_count = 0
        room = self._hub.get_room(record["id"])
        if room is None:
            room = self._hub.create_room(record["name"], room_id=record["id"])
            created_ts = record.get("createdAt")
            if created_ts:
                room.created_at = datetime.fromtimestamp(created_ts / 1000)
            timestamp = record.get("updatedAt") or (record.get("lastMessage") or {}).get("timestamp") or record.get("createdAt")
            room.updated_at = datetime.fromtimestamp(timestamp / 1000) if timestamp else datetime.now()
            room.last_message = record.get("lastMessage")
            room.owner_user_id = record.get("ownerUserId")
            room.add_agent(self._bridge)
            metadata = record.get("metadata", {}) or {}
            room.metadata_json = dict(metadata)
            room.metadata = room.metadata_json
            room.description = metadata.get("description", "")
            raw_working_dir = metadata.get("working_dir", "")
            room.working_dir = os.path.expanduser(str(raw_working_dir).strip()) if raw_working_dir else ""
            if metadata.get("execution_mode") == "cloud" or metadata.get("executionMode") == "cloud":
                from pathlib import Path
                raw_cloud_dir = (
                    metadata.get("cloud_workspace_dir")
                    or metadata.get("cloudWorkspaceDir")
                    or str(Path.home() / ".eden" / "cloud-sandboxes" / "Adam的云端工作空间" / room.id)
                )
                cloud_dir = os.path.expanduser(str(raw_cloud_dir).strip())
                metadata["cloud_workspace_dir"] = cloud_dir
                metadata["cloudWorkspaceDir"] = cloud_dir
                try:
                    os.makedirs(cloud_dir, exist_ok=True)
                except Exception:
                    pass
                room.metadata_json = dict(metadata)
                room.metadata = room.metadata_json
            if deepseek_harness.has_agent(metadata.get("agent_ids") or []):
                room.deepseek_harness = deepseek_harness.configured(
                    metadata.get(deepseek_harness.METADATA_KEY)
                )
            history = (
                preloaded_history
                if preloaded_history is not None
                else await self._database.get_room_history(room.id, limit=50)
            )
            recovered_count = len(history)
            for saved_message in history:
                room.history.append(Message(
                    id=saved_message["id"],
                    sender_id=saved_message["sender_id"],
                    session_id=room.id,
                    type=saved_message["type"],
                    stream=saved_message["stream"],
                    content=saved_message["content"],
                    reasoning=saved_message["reasoning"],
                    timestamp=saved_message["timestamp"],
                    metadata=saved_message["metadata"] or {},
                ))
            if not room.last_message and history:
                latest_msg = history[-1]
                latest_ts = latest_msg.get("timestamp")
                ts_ms = (
                    int(latest_ts.timestamp() * 1000)
                    if isinstance(latest_ts, datetime)
                    else (int(latest_ts) if latest_ts else int(room.updated_at.timestamp() * 1000))
                )
                room.last_message = {
                    "content": latest_msg.get("content") or "",
                    "senderName": latest_msg.get("sender_name") or latest_msg.get("sender_id") or "",
                    "timestamp": ts_ms,
                }
                if ts_ms:
                    msg_dt = datetime.fromtimestamp(ts_ms / 1000)
                    if not room.updated_at or msg_dt > room.updated_at:
                        room.updated_at = msg_dt
        self._remove_legacy_guide(getattr(room, "working_dir", ""))
        room_meta = record.get("metadata", {}) or {}
        agent_ids = list(room_meta.get("agent_ids") or [])
        target_aid = room_meta.get("target_agent_id")
        if target_aid and target_aid not in agent_ids:
            agent_ids.append(target_aid)

        for agent_id in agent_ids:
            agent = self._hub.get_agent(agent_id)
            if not agent and hasattr(self._hub, "agents"):
                for ag in self._hub.agents.values():
                    if ag.name.lower() == str(agent_id).lower() or ag.id.lower() == str(agent_id).lower():
                        agent = ag
                        break
            if agent and agent.id not in room.agents:
                room.add_agent(agent)
        return recovered_count

    async def _run_autoscan_background(self) -> None:
        try:
            await asyncio.sleep(0.25)
            await self._autoscan_local_providers()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[Startup] Background local model scan failed: {exc}", flush=True)

    async def _autoscan_local_providers(self) -> None:
        """Surface the model providers this machine already has configured.

        Best-effort: a scan failure must never fail startup, and the scan does
        file I/O plus per-provider config parsing, so it stays off the loop.
        """
        try:
            from ahub.llm_config import autoscan_local_providers

            summary = await asyncio.to_thread(autoscan_local_providers)
        except Exception as exc:
            print(f"[Startup] Local model scan skipped: {exc}", flush=True)
            return
        imported = summary.get("imported") or []
        if imported:
            names = ", ".join(str(item.get("name")) for item in imported)
            print(f"[Startup] Imported {len(imported)} local model config(s): {names}", flush=True)

    def _configure_provider(self) -> None:
        from ahub.llm_config import get_llm_config_manager

        default = get_llm_config_manager().get_config()
        if default and default.api_key:
            from ahub.providers.openai_provider import OpenAIProvider

            self._hub.add_provider("primary", OpenAIProvider(
                api_key=default.api_key,
                base_url=default.base_url or "https://api.openai.com/v1",
            ))
            print(f"[Hub] Primary provider configured with {default.name} ({default.model})")
            return
        api_key = os.environ.get("OPENAI_API_KEY")
        if api_key:
            from ahub.providers.openai_provider import OpenAIProvider

            self._hub.add_provider("primary", OpenAIProvider(
                api_key=api_key,
                base_url=os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            ))
            print("[Hub] Primary provider fallback to environment variables")

    async def _start_managed_processes_background(self) -> None:
        # Yield briefly so Uvicorn opens HTTP/WS and answers initial desktop
        # identity/UI probes before child MCP/ACP subprocesses consume CPU.
        await asyncio.sleep(0.25)
        try:
            await self._process_manager.start_all()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[ProcessManager] Background start_all failed: {exc}", flush=True)

    async def _start_processes(self, status: StartupStatus) -> None:
        for agent in self._hub.registered_agents.values():
            if isinstance(agent, StdioAdapter):
                self._process_manager.register(agent)
        try:
            await self._process_manager.start_watchdog()
            self._process_start_task = asyncio.create_task(
                self._start_managed_processes_background()
            )
            status.mark_ready("process_manager")
        except Exception:
            status.mark_failure("process_manager", "startup_failed")
            raise

    async def _restore_ownership(self, runtime: Any, status: StartupStatus) -> None:
        try:
            owners = await self._database.get_all_agent_owners()
            owner_id = await self._platform_owner_id()
            healed = 0
            for agent in self._hub.registered_agents.values():
                if agent.id in self._system_agent_ids:
                    continue
                owner = owners.get(agent.id)
                if owner is None and owner_id:
                    owner = owner_id
                    await self._database.set_agent_owner(agent.id, owner_id)
                    healed += 1
                agent.owner_user_id = owner
            print(f"[Startup] Agent ownership: {len(owners)} loaded, {healed} auto-assigned to owner", flush=True)

            mini_program_owner = owner_id or (
                LOCAL_TENANT_ID if runtime.mode is RuntimeMode.LOCAL else None
            )
            manager = getattr(self._hub, "mini_program_manager", None)
            if mini_program_owner and manager:
                owners_by_app = await self._database.get_all_mp_owners()
                for app in manager.get_all_apps():
                    if owners_by_app.get(app.id) is None:
                        await self._database.set_mp_owner(app.id, mini_program_owner)
                # Dynamic LLM tool schemas are built synchronously. Keep a
                # refreshed snapshot in the manager after ownership recovery;
                # request/runtime paths continue to consult tenant repositories.
                manager.set_ownership_map(await self._database.get_all_mp_owners())
            status.mark_ready("ownership")
        except Exception as exc:
            status.mark_failure("ownership", "restore_failed")
            print(f"[Startup] Error loading agent ownership: {exc}", flush=True)

    async def _platform_owner_id(self) -> Any:
        try:
            from ahub.persistence import UserRecord
            from sqlalchemy.future import select

            async with self._database.async_session() as session:
                result = await session.execute(select(UserRecord.id).where(UserRecord.is_owner == True))
                return result.scalars().first()
        except Exception:
            return None

    async def _start_background_services(self, status: StartupStatus) -> None:
        # The heartbeat scheduler is the platform's only proactive loop, and it
        # also carries the unattended AI 日报 publish. That used to live on the
        # moment scheduler, which was a mandatory component — so this stays
        # mandatory rather than optional, to keep the same liveness guarantee.
        try:
            from ahub.proactive_heartbeat import init_proactive_heartbeat_scheduler

            scheduler = init_proactive_heartbeat_scheduler(self._hub)
            self._hub.proactive_heartbeat_scheduler = scheduler
            await scheduler.start()
            status.mark_ready("proactive_heartbeat")
        except Exception:
            status.mark_failure("proactive_heartbeat", "startup_failed")
            raise

        await self._start_optional_service(
            status,
            "agent_mail",
            "ahub.agent_mail_dispatcher",
            "init_agent_mail_dispatcher",
            "agent_mail_dispatcher",
            "AgentMail dispatcher",
        )
        await self._start_optional_service(
            status,
            "article_publisher",
            "ahub.article_publisher",
            "init_article_publisher",
            "article_publisher",
            "ArticlePublisher",
            pass_cwd=True,
        )
        await self._start_optional_service(
            status,
            "scheduled_tasks",
            "ahub.scheduled_tasks",
            "init_scheduled_task_runner",
            "scheduled_task_runner",
            "Scheduled Task Runner",
        )

        # Super Agent Task Watchdog & Supervisor: 监控所有派生支线会话、透传进度与超时熔断自愈
        try:
            from ahub.task_supervisor import task_supervisor
            await task_supervisor.start_watchdog(self._hub)
            self._hub.task_supervisor = task_supervisor
            status.mark_ready("task_supervisor")
        except Exception as e:
            logger.warning("Failed to start task_supervisor watchdog: %s", e)

    async def _start_optional_service(
        self,
        status: StartupStatus,
        component: str,
        module_name: str,
        initializer_name: str,
        hub_attribute: str,
        label: str,
        *,
        pass_cwd: bool = False,
    ) -> None:
        setattr(self._hub, hub_attribute, None)
        try:
            module = __import__(module_name, fromlist=[initializer_name])
            initializer = getattr(module, initializer_name)
            service = initializer(self._hub, os.getcwd()) if pass_cwd else initializer(self._hub)
            setattr(self._hub, hub_attribute, service)
            await service.start()
            status.mark_ready(component)
        except Exception as exc:
            setattr(self._hub, hub_attribute, None)
            status.mark_failure(component, "startup_failed")
            print(f"[Startup] Error starting {label}: {exc}", flush=True)

    async def _stop_module_service(self, module_name: str, attribute: str, label: str) -> None:
        try:
            module = __import__(module_name, fromlist=[attribute])
            service = getattr(module, attribute, None)
            if service:
                await service.stop()
        except Exception as exc:
            print(f"[Lifespan] Error stopping {label}: {exc}")

    @staticmethod
    async def _stop(label: str, action: Callable[[], Awaitable[None]]) -> None:
        try:
            await action()
        except Exception as exc:
            print(f"[Lifespan] Error stopping {label}: {exc}")
