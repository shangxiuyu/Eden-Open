"""Tenant-aware social, article, and subscription WebSocket commands."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Optional

from ahub.security import CapabilityDenied, require_capability


class ContentCommandHandler:
    command_names = frozenset({
        "get_agent_moment_setting",
        "set_agent_moment_setting",
        "get_agent_moments",
        "get_articles",
        "generate_ai_daily",
        "approve_article",
        "reject_article",
        "upsert_account",
        "delete_account",
        "get_moments",
        "create_user_moment",
        "like_moment",
        "add_comment",
        "get_subscriptions",
        "subscribe",
        "unsubscribe",
    })

    def __init__(
        self,
        *,
        hub: Any,
        articles: Any,
        social: Any,
        send: Callable[[Any, dict[str, Any]], Awaitable[None]],
        scope_for_user: Callable[[Optional[str]], str],
        owns_agent: Callable[[Any, Optional[str]], bool],
        display_name: Callable[[str], Awaitable[str]],
        publish_tenant: Callable[[Optional[str], dict[str, Any]], Awaitable[int]],
        publish_owner: Callable[[Optional[str], dict[str, Any]], Awaitable[Any]],
        save_files: Optional[Callable[..., Awaitable[list[dict[str, Any]]]]] = None,
    ):
        self._hub = hub
        self._articles = articles
        self._social = social
        self._send = send
        self._scope = scope_for_user
        self._owns_agent = owns_agent
        self._display_name = display_name
        self._publish_tenant = publish_tenant
        self._publish_owner = publish_owner
        self._save_files = save_files

    async def handle(
        self, websocket: Any, user_id: Optional[str], name: str, raw: dict[str, Any]
    ) -> bool:
        if name not in self.command_names:
            return False
        payload = raw.get("data") or {}
        if name.startswith("get_agent_") or name == "set_agent_moment_setting":
            await self._agent_command(websocket, user_id, name, payload)
        elif name in {"get_articles", "generate_ai_daily", "approve_article", "reject_article", "upsert_account", "delete_account"}:
            await self._article_command(websocket, user_id, name, payload)
        elif name in {"get_moments", "create_user_moment", "like_moment", "add_comment"}:
            await self._moment_command(websocket, user_id, name, payload)
        else:
            await self._subscription_command(websocket, user_id, name, payload)
        return True

    def _agent_owned(self, agent_id: Any, user_id: Optional[str]) -> bool:
        agent = self._hub.get_agent(agent_id) if agent_id else None
        return bool(agent and self._owns_agent(agent, user_id))

    async def _agent_command(
        self, websocket: Any, user_id: Optional[str], name: str, payload: dict[str, Any]
    ) -> None:
        agent_id = payload.get("agentId")
        if not self._agent_owned(agent_id, user_id):
            if name == "get_agent_moment_setting":
                await self._send(websocket, {
                    "type": "agent_moment_setting",
                    "data": {"agentId": agent_id, "momentsEnabled": False},
                })
            elif name == "get_agent_moments":
                await self._send(websocket, {
                    "type": "agent_moments", "data": {"agentId": agent_id, "moments": []},
                })
            return
        if name == "get_agent_moment_setting":
            enabled = await self._social.get_moments_enabled(self._scope(user_id), agent_id)
            await self._send(websocket, {
                "type": "agent_moment_setting",
                "data": {"agentId": agent_id, "momentsEnabled": enabled},
            })
        elif name == "set_agent_moment_setting":
            enabled = bool(payload.get("momentsEnabled", True))
            await self._social.set_moments_enabled(self._scope(user_id), agent_id, enabled)
            await self._send(websocket, {
                "type": "agent_moment_setting",
                "data": {"agentId": agent_id, "momentsEnabled": enabled},
            })
        else:
            moments = await self._social.list_agent_moments(
                self._scope(user_id), agent_id, limit=payload.get("limit", 50)
            )
            await self._send(websocket, {
                "type": "agent_moments", "data": {"agentId": agent_id, "moments": moments},
            })

    async def _article_command(
        self, websocket: Any, user_id: Optional[str], name: str, payload: dict[str, Any]
    ) -> None:
        tenant_id = self._scope(user_id)
        if name == "get_articles":
            try:
                require_capability("local_filesystem")
                publisher = getattr(self._hub, "article_publisher", None)
                if publisher:
                    await publisher.scan_once()
            except CapabilityDenied:
                pass
            articles = await self._articles.list_articles(tenant_id, payload.get("limit", 50))
            accounts = await self._articles.list_accounts(tenant_id)
            await self._send(websocket, {
                "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
            })
            return
        if name == "generate_ai_daily":
            from ahub.services.aihot_digest_service import fetch_and_publish_aihot_daily
            force = bool(payload.get("force", False))
            art = await fetch_and_publish_aihot_daily(tenant_id, force=force)
            articles = await self._articles.list_articles(tenant_id, 50)
            accounts = await self._articles.list_accounts(tenant_id)
            articles_msg = {
                "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
            }
            await self._send(websocket, articles_msg)
            await self._publish_tenant(tenant_id, articles_msg)
            if art:
                art_msg = {"type": "ai_daily_generated", "data": art}
                await self._send(websocket, art_msg)
                await self._publish_tenant(tenant_id, art_msg)
            return
        if name == "approve_article":
            article_id = str(payload.get("id") or payload.get("articleId") or "").strip()
            if not article_id:
                return
            approved = await self._articles.approve(tenant_id, article_id)
            if approved:
                articles = await self._articles.list_articles(tenant_id, 50)
                accounts = await self._articles.list_accounts(tenant_id)
                await self._publish_tenant(tenant_id, {
                    "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
                })
                await self._publish_tenant(tenant_id, {
                    "type": "article_approved", "data": approved,
                })
                # 审核通过后，触发作者 Agent 在朋友圈生成一条带文章卡片的导读动态
                try:
                    from ahub.proactive_heartbeat import proactive_heartbeat_scheduler
                    if proactive_heartbeat_scheduler:
                        proactive_heartbeat_scheduler.schedule_article_moment_share(
                            article_id=article_id,
                            agent_id=approved.get("agentId"),
                            owner_user_id=tenant_id,
                        )
                except Exception as e:
                    print(f"[ws_content_commands] schedule_article_moment_share failed: {e}")
            return
        if name == "reject_article":
            article_id = str(payload.get("id") or payload.get("articleId") or "").strip()
            if not article_id:
                return
            await self._articles.reject(tenant_id, article_id)
            articles = await self._articles.list_articles(tenant_id, 50)
            accounts = await self._articles.list_accounts(tenant_id)
            await self._publish_tenant(tenant_id, {
                "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
            })
            await self._publish_tenant(tenant_id, {
                "type": "article_rejected", "data": {"id": article_id, "articleId": article_id},
            })
            return
        if name == "upsert_account":
            agent_id = payload.get("agentId")
            account_name = str(payload.get("name") or "").strip()
            if not agent_id or not account_name or not self._agent_owned(agent_id, user_id):
                await self._send(websocket, {
                    "type": "error", "data": {"message": "新建主题需要有效的 agentId 与 name。"},
                })
                return
            await self._articles.upsert_account(
                tenant_id,
                account_id=payload.get("id"),
                agent_id=agent_id,
                name=account_name,
                avatar=payload.get("avatar"),
                description=payload.get("description"),
            )
            accounts = await self._articles.list_accounts(tenant_id)
            await self._publish_tenant(tenant_id, {
                "type": "accounts_list", "data": {"accounts": accounts},
            })
            return
        account_id = payload.get("id")
        if not account_id:
            return
        await self._articles.delete_account(tenant_id, account_id)
        articles = await self._articles.list_articles(tenant_id, 50)
        accounts = await self._articles.list_accounts(tenant_id)
        await self._publish_tenant(tenant_id, {
            "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
        })

    async def _moment_command(
        self, websocket: Any, user_id: Optional[str], name: str, payload: dict[str, Any]
    ) -> None:
        tenant_id = self._scope(user_id)
        if name == "get_moments":
            moments = await self._social.list_moments(tenant_id, payload.get("limit", 50))
            await self._send(websocket, {"type": "moments_list", "data": {"moments": moments}})
            return
        actor_id = user_id or "WebUser"
        if name == "create_user_moment":
            content = str(payload.get("content") or "").strip()
            raw_files = payload.get("files")
            images = [
                str(u).strip()
                for u in (payload.get("images") or [])
                if str(u or "").strip()
            ]
            videos = [
                str(u).strip()
                for u in (payload.get("videos") or [])
                if str(u or "").strip()
            ]
            if not content and not raw_files and not images and not videos:
                return
            client_request_id = str(payload.get("clientRequestId") or "").strip() or None
            if raw_files:
                from ahub.services.uploads import UploadBatchError, save_uploaded_files

                saver = self._save_files or save_uploaded_files
                try:
                    saved = await saver(None, raw_files, tenant_id, strict=True)
                except UploadBatchError as exc:
                    await self._send(websocket, {
                        "type": "upload_error",
                        "data": {
                            "requestId": client_request_id,
                            "error": "媒体上传失败，动态未发表",
                            "files": [item.get("name") for item in exc.failures if item.get("name")],
                        },
                    })
                    return
                except Exception as exc:
                    print(f"[Moments] upload save failed: {exc}", flush=True)
                    await self._send(websocket, {
                        "type": "upload_error",
                        "data": {
                            "requestId": client_request_id,
                            "error": "媒体上传失败，动态未发表",
                        },
                    })
                    return
                for att in saved or []:
                    url = str(att.get("url") or "").strip()
                    if not url:
                        continue
                    kind = str(att.get("kind") or "").lower()
                    mime = str(att.get("mime") or "").lower()
                    if kind == "video" or mime.startswith("video/"):
                        if url not in videos:
                            videos.append(url)
                    elif kind == "image" or mime.startswith("image/"):
                        if url not in images:
                            images.append(url)
            extra_media: dict[str, Any] = {}
            if images:
                extra_media["images"] = images
            if videos:
                extra_media["videos"] = videos
            created = await self._social.create_user_moment(
                tenant_id,
                actor_id=actor_id,
                actor_name=await self._display_name(actor_id),
                content=content[:5000],
                avatar=payload.get("avatar"),
                **extra_media,
            )
            if client_request_id:
                created["clientRequestId"] = client_request_id
            await self._publish_owner(tenant_id, {"type": "new_moment", "data": created})
            from ahub.proactive_heartbeat import proactive_heartbeat_scheduler
            if proactive_heartbeat_scheduler:
                proactive_heartbeat_scheduler.schedule_interactions(
                    moment_id=created["id"],
                    author_agent_id=created["agentId"],
                    owner_user_id=tenant_id,
                )
            return
        moment_id = payload.get("momentId")
        if not moment_id:
            return
        if name == "like_moment":
            updated = await self._social.toggle_like(
                tenant_id,
                moment_id,
                actor_id=actor_id,
                actor_name=await self._display_name(actor_id),
            )
        else:
            content = str(payload.get("content") or "").strip()
            if not content:
                return
            updated = await self._social.add_comment(
                tenant_id,
                moment_id,
                actor_id=actor_id,
                actor_name=await self._display_name(actor_id),
                content=content[:1000],
                reply_to_id=payload.get("replyToId"),
                reply_to_name=payload.get("replyToName"),
            )
        if updated:
            await self._publish_owner(tenant_id, {"type": "moment_updated", "data": updated})
            if name == "add_comment":
                comment_list = updated.get("commentList") or []
                comment = comment_list[-1] if comment_list else None
                comment_id = comment.get("id") if isinstance(comment, dict) else None
                if comment_id:
                    from ahub.proactive_heartbeat import proactive_heartbeat_scheduler
                    if proactive_heartbeat_scheduler:
                        proactive_heartbeat_scheduler.schedule_comment_reply(
                            moment_id=moment_id,
                            comment_id=comment_id,
                            owner_user_id=tenant_id,
                        )

    async def _subscription_command(
        self, websocket: Any, user_id: Optional[str], name: str, payload: dict[str, Any]
    ) -> None:
        tenant_id = self._scope(user_id)
        if name == "get_subscriptions":
            subscriptions = await self._social.list_subscriptions(tenant_id)
            await self._send(websocket, {
                "type": "subscriptions_list", "data": {"subscriptions": subscriptions},
            })
            return
        agent_id = payload.get("agentId")
        if not agent_id:
            return
        if name == "subscribe":
            await self._social.subscribe(tenant_id, agent_id)
            if agent_id == "ai-digest-agent@eden.ai":
                from ahub.services.aihot_digest_service import fetch_and_publish_aihot_daily
                art = await fetch_and_publish_aihot_daily(tenant_id, force=False)
                articles = await self._articles.list_articles(tenant_id, 50)
                accounts = await self._articles.list_accounts(tenant_id)
                articles_msg = {
                    "type": "articles_list", "data": {"articles": articles, "accounts": accounts},
                }
                await self._send(websocket, articles_msg)
                await self._publish_tenant(tenant_id, articles_msg)
                if art:
                    art_msg = {"type": "ai_daily_generated", "data": art}
                    await self._send(websocket, art_msg)
                    await self._publish_tenant(tenant_id, art_msg)
        else:
            await self._social.unsubscribe(tenant_id, agent_id)
        subscriptions = await self._social.list_subscriptions(tenant_id)
        subs_msg = {
            "type": "subscriptions_list", "data": {"subscriptions": subscriptions},
        }
        await self._send(websocket, subs_msg)
        await self._publish_tenant(tenant_id, subs_msg)
