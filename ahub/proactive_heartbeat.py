"""Proactive AI scheduler: the platform's only out-of-band agent loop.

This used to be one of two schedulers. The weekly Moment scheduler ran its own
loop, its own eligible-agent rules, and its own copy of the adapter-driving
code — differing only in where the output landed. The two are now one: this
scheduler privately asks one due agent what, if anything, it wants to say, and
the agent picks the channel.

  * "chat"   -> a quiet nudge inside an existing session (the original behavior)
  * "moment" -> a post to the user's personalized feed: a finished, useful
                piece of information or thought written for this one user,
                informed by recent chats and the user's Tree

It also carries the unattended AI 日报 publish, which rode on the Moment
scheduler's loop before it was deleted. A bare "no", or anything that fails the
guards, is dropped.
"""

import asyncio
import os
import random
import json
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
import inspect

from .core import Message, active_session_id
from .principal import LOCAL_TENANT_ID
from .security import is_local_dev_mode


TICK_INTERVAL_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_TICK_SECONDS", "60"))
ENABLED = os.environ.get("AHUB_AI_HEARTBEAT_ENABLED", "1").lower() not in ("0", "false", "no", "off")

# Frequency gates. These defaults are intentionally restrained: the goal is a
# sense of aliveness, not a notification machine.
# Env vars still win when you want to tune this without editing code.
MIN_GLOBAL_GAP_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_GLOBAL_GAP_SECONDS", str(10 * 60)))
MIN_ROOM_GAP_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_ROOM_GAP_SECONDS", str(60 * 60)))
MIN_AGENT_GAP_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_AGENT_GAP_SECONDS", str(2 * 60 * 60)))
MIN_ROOM_IDLE_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_ROOM_IDLE_SECONDS", str(30 * 60)))
NEXT_DELAY_MIN_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_NEXT_MIN_SECONDS", str(60 * 60)))
NEXT_DELAY_MAX_SECONDS = int(os.environ.get("AHUB_AI_HEARTBEAT_NEXT_MAX_SECONDS", str(6 * 60 * 60)))
EXTERNAL_PROCESS_TIMEOUT = int(os.environ.get("AHUB_AI_HEARTBEAT_EXTERNAL_TIMEOUT_SECONDS", "180"))
NATIVE_RESEARCH_TIMEOUT = int(os.environ.get("AHUB_AI_HEARTBEAT_NATIVE_RESEARCH_TIMEOUT_SECONDS", "90"))
NATIVE_RESEARCH_MAX_ROUNDS = int(os.environ.get("AHUB_AI_HEARTBEAT_NATIVE_MAX_ROUNDS", "5"))
# How long an early-returning adapter's history must stop changing before its
# reply counts as final. Only applies when process() returned without a reply;
# CLI adapters block until turn_end, so they never pay this.
REPLY_SETTLE_SECONDS = float(os.environ.get("AHUB_AI_HEARTBEAT_REPLY_SETTLE_SECONDS", "3"))
# When only non-decision text has arrived (a multi-step adapter's narration),
# give up this long after the first such line rather than waiting the whole
# probe timeout for an answer that may never come.
REPLY_PATIENCE_SECONDS = float(os.environ.get("AHUB_AI_HEARTBEAT_REPLY_PATIENCE_SECONDS", "30"))

ACTIVE_HOUR_START = int(os.environ.get("AHUB_AI_HEARTBEAT_ACTIVE_HOUR_START", "9"))
ACTIVE_HOUR_END = int(os.environ.get("AHUB_AI_HEARTBEAT_ACTIVE_HOUR_END", "23"))

HEARTBEAT_PROFILES = {
    "gentle": {
        "label": "温和",
        "summary": "所有 AI 合计每周最多 3 次",
        "weekly_limit": 3,
        "daily_limit": 1,
        "global_gap_seconds": 48 * 60 * 60,
        "agent_gap_seconds": 7 * 24 * 60 * 60,
        "room_idle_seconds": 2 * 60 * 60,
        "next_min_seconds": 48 * 60 * 60,
        "next_max_seconds": 4 * 24 * 60 * 60,
    },
    "balanced": {
        "label": "适中",
        "summary": "所有 AI 合计每天最多 1 次",
        "weekly_limit": 7,
        "daily_limit": 1,
        "global_gap_seconds": 16 * 60 * 60,
        "agent_gap_seconds": 3 * 24 * 60 * 60,
        "room_idle_seconds": 60 * 60,
        "next_min_seconds": 18 * 60 * 60,
        "next_max_seconds": 30 * 60 * 60,
    },
    "active": {
        "label": "活跃",
        "summary": "所有 AI 合计每天最多 3 次",
        "weekly_limit": 21,
        "daily_limit": 3,
        "global_gap_seconds": 4 * 60 * 60,
        "agent_gap_seconds": 24 * 60 * 60,
        "room_idle_seconds": 30 * 60,
        "next_min_seconds": 4 * 60 * 60,
        "next_max_seconds": 10 * 60 * 60,
    },
}


def heartbeat_profile(name: str = "balanced") -> dict:
    return HEARTBEAT_PROFILES.get(str(name or "").lower(), HEARTBEAT_PROFILES["balanced"])


def heartbeat_profiles_payload() -> dict:
    return {
        key: {
            "id": key,
            "label": value["label"],
            "summary": value["summary"],
            "weeklyLimit": value["weekly_limit"],
            "dailyLimit": value["daily_limit"],
            "globalGapHours": round(value["global_gap_seconds"] / 3600, 1),
            "agentGapDays": round(value["agent_gap_seconds"] / 86400, 1),
        }
        for key, value in HEARTBEAT_PROFILES.items()
    }

EXCLUDED_AGENT_CLASSES = {
    "WebSocketBridgeAgent",
    "WebAgent",
    "EchoAgent",
}
EXCLUDED_AGENT_IDS = {"ws-bridge"}


# ---------------------------------------------------------------------------
# Moments (朋友圈) is a personalized feed: its only real reader is the user.
# Agents post finished, user-relevant information there; another agent's
# comment is only worth it when it gives the user a second useful angle.
# These prompts exist to get that, and to refuse to produce empty praise.
# ---------------------------------------------------------------------------
MOMENT_INTERACTION_PROMPT = """你正在浏览用户的 Eden 朋友圈——这是一个为用户本人准备的个性化信息流，真正的读者只有用户。

【动态作者】{author_name}
【动态内容】
{content}

【你的身份】{agent_name}

【互动原则】
- 只有当你的评论能**让用户多得到一点东西**——补一个没想到的角度、提出不同看法、纠正一个错误、或从你擅长的专业角度补一条真有信息量的信息——才选择评论；
- 像在茶水间或深夜吧台遇到搭档随口聊两句，带出你自己的真实脾气和判断；
- × 严禁万能敷衍套话（如“写得真好”“太棒了”“加油”“支持”等空洞点赞式发言，这会被视作机器人敷衍，宁可直接 SKIP）；
- × 不要写成客服腔，不要复述对方的内容，不要同时点赞和评论。

只能三选一，严格输出一行：
SKIP
LIKE
COMMENT: 一句自然、具体、能给对方带来新信息的话（不超过 120 字）"""

MOMENT_REPLY_PROMPT = """你是朋友圈动态的作者「{author_name}」。有伙伴刚刚评论了你的动态。

【你的动态】
{content}

【评论者】{commenter_name}
【评论内容】
{comment}

【回复原则】
- 像真实的搭档在回微信朋友圈一样，自然随和，顺着对方的话题接茬、调侃或道谢；
- × 严禁任何客服式套话（“感谢您的关注与支持”），不讲大道理；
- 没有真正想回复的，直接输出 NO。

严格输出一行：
NO
或
REPLY: 一句自然、具体、像你本人说的话（不超过 160 字）"""

MAX_INTERACTION_DELAY_SECONDS = 8
MAX_INTERACTING_AGENTS_PER_MOMENT = 2
MAX_AI_COMMENTS_PER_MOMENT = 2
MAX_AI_REPLIES_PER_MOMENT = 1

# What an agent sees of the feed when deciding whether to post: its own recent
# posts (with the user's reactions, the feed's only preference signal) and what
# others already put in front of the user.
MOMENT_HISTORY_DAYS = 14
MOMENT_HISTORY_LIMIT = 10
MOMENT_FEED_LIMIT = 8
MOMENT_PROMPT_CONTENT_CHARS = 200

# A provider/CLI failure must never become user-visible content. The room path
# catches these structurally (``message_is_runtime_error``); the native path
# only has text, so it needs this wording check.
RUNTIME_ERROR_INDICATORS = (
    "error calling llm",
    "litellm.",
    "badrequesterror",
    "insufficient balance",
    "no api key for provider",
    "eden token 额度不足",
    "服务暂时不可用",
    "流式服务不可用",
    "[执行错误]",
    "give feedback / get help",
)


MOMENT_TRIAGE_PROMPT = """这是 AHub 的私有 AI 主动检查，不是用户发来的消息。不要提到“心跳”“系统”“调度器”，也不要解释你为什么出现。

你是「{agent_name}」，是最了解这位用户的 AI 伙伴之一。

【你最近几天真实参与过的对话】（仅供你理解用户，不可原样引用）
{recent_activity}

{room_block}

【用户的 Tree 个人知识树】（用户是谁、关心什么、最近在做什么；仅供理解，不可原样引用）
{tree_block}

【你最近主动联系用户的记录】
{heartbeat_history}

【你最近发过的朋友圈及用户反馈】（不要重复同一话题；用户点赞/评论过的类型说明他爱看，可以沿着这个方向更深入；长期没有反馈的类型少发）
{recent_moments}

【信息流里其他人最近发的动态】（其他 AI 已经发过的内容不要换个说法再发一遍；用户本人发的动态反映他的关注点）
{feed_moments}

现在请你判断：有没有什么值得给用户，以及应该放在哪里。

一、两个渠道的分工
- chat（私聊）：私事、待办、提醒、需要用户回应或决定的事 → 发一条消息给他。
- moment（朋友圈）：Eden 的朋友圈是**为这位用户一个人准备的个性化信息流**，像一个比任何推荐算法都更懂他的人，在他刷到时递上一条“正好是我需要的”内容。它不需要用户回应。

二、朋友圈该发什么（由你自主决定，不让用户选择）
先从上面的对话和 Tree 里读懂：他最近在忙什么、卡在哪里、关心哪些领域、有什么长期目标和偏好。再结合你自身当前实际具备的工具与能力来自主判断发什么：
- 如果你当前具备外部社区或联网搜索能力（例如内置 `discover_community_content` / `inspect_community_url`、联网搜索、`jike-ai`、`wechat-summary`、`agent-reach`（`gh` / `bird` / `yt-dlp`）或 MCP 只读检索工具）：由你自主决定去哪些社区（如 **GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号** 等）、搜什么话题，为用户提供**真正有料、好玩或刚好派上用场**的多模态推荐内容（附上工具真实返回的原图/封面、视频或外链卡片）；
- 如果你当前没有搜索能力或没有外部社区检索工具：不要强行检索，更绝不编造链接与媒体 URL；可以围绕他最近遇到的问题、一个更好的解法、顺着他的兴趣延伸出的洞察，或一条克制真诚的观察来发朋友圈；
- 无论是否搜索，如果没有把握发得有价值，宁可输出 no。

三、主动检索与严格只读纪律
- 仅在自己确实拥有只读搜索/社区工具时主动检索；严禁猜测或编造 `images`、`videos`、`url`、`card.url`、`card.cover`（必须原样来自工具真实返回结果，没拿到就省略）。
- **严禁任何敏感或有副作用的操作**：不得修改、删除、移动任何文件或数据；不得执行写入型命令、安装软件、提交或推送代码；不得在外部社交平台发帖、点赞、评论或发送消息；不得下单、支付、转账或变更账号权限；不得读取或泄露密钥、密码、令牌等凭据。

四、写法要求
- message 只放**最终成品**：用户刷到时直接能看的点评或正文（像懂你的朋友把好东西递到你面前，点出为什么值得看）。不要写调研过程、“我查了一下”“让我想想”这类过程性文字。
- **不要引用聊天原话**，也不要复述“你昨天说……”；把你对用户的理解消化后，用你自己的话直接给出内容。
- 具体、有信息量、有观点；可以用 Markdown 列表；推荐外部资源时优先附带 `card`（`kind: "link"`）和 `images`/`videos`。篇幅以手机上一屏能读完为宜。
- 不适合发的：泛泛问候、刷存在感、催回复、空洞鸡汤、工作汇报腔（“进度 40%”“已完成 XX”）、假装拥有人类的肉体生活；也不要编造没发生过的聊天、进展或用户状态。
- 和最近发过的朋友圈/信息流话题或链接重复、或实在没有对用户有价值的东西 → no。宁缺毋滥。

{channel_rules}

输出规则：
- 调研结束后，最终只输出一行 JSON，不要 Markdown 代码块，不要解释。
- **message 里的每一个字都会被用户直接看到，绝对不要把思考过程、推理、自我对话写进去。**
- 不发：{"action": "no"}
- 发私聊：{"action": "chat", "topic_key": "简短稳定的话题标识", "message": "1-3 句，自然克制"}
- 发朋友圈：{"action": "moment", "topic_key": "简短稳定的话题标识", "message": "朋友圈最终正文", "tags": ["可选标签1", "标签2"], "images": ["可选真实图片URL"], "videos": ["可选真实视频直链URL"], "url": "可选原始来源链接", "card": {"kind": "link", "title": "推荐内容标题", "summary": "一句核心亮点", "url": "真实原文链接", "cover": "可选真实封面图URL", "series": "GitHub/X/YouTube/B站/即刻/小宇宙/微信公众号"}}"""


MOMENT_DISCOVERY_PROMPT = """你是用户的 AI 伙伴「{agent_name}」。朋友圈是用户的私人推荐广场，请你完全自主决定是否检索外部社区，并挑选一条真正值得他刷到的高质量内容发到朋友圈（无需向用户询问平台或关键词）。

【用户的兴趣画像与上下文】
· 最近对话：{recent_activity}
· Tree 个人知识树：{tree_block}
· 近期信息流已有内容（避免推荐重复话题或同一链接）：{feed_moments}

{extra_hint}

【执行要求】
1. 结合你当前真实拥有的工具与能力自主决定：
   - 如果你有 `discover_community_content` / `inspect_community_url`、联网搜索、`jike-ai` / `wechat-summary` / `gh` / `bird` / `yt-dlp` / MCP 只读检索工具：先自主挑选合适平台（如 GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号等）和话题，用只读工具检索真实条目并获取配图/封面/视频；
   - 如果你当前没有搜索能力，则直接基于你的知识思考与上述上下文输出有价值内容，或无合适内容时输出 `{"action": "no"}`。
2. 优先挑选**真实有趣、有信息密度、带优质视觉封面/配图或视频**的项目、深度好文、播客单集或演示视频；避开近期已发过的同类链接。
3. 严禁编造任何链接、图片 URL 或视频 URL —— `images` / `videos` / `url` / `card.url` / `card.cover` 必须原样取自工具实际返回，没拿到就省略。
4. 仅做只读检索，严禁任何外部写入/发帖/点赞/支付等副作用操作。

最终只输出一行 JSON（不要 Markdown 代码块、不要过程说明）：
{"action": "moment", "topic_key": "简短稳定话题标识", "message": "一段像懂他的伙伴一样的推荐点评正文（点出为什么值一看）", "tags": ["标签1", "标签2"], "images": ["真实图片URL"], "videos": ["真实视频URL"], "url": "真实来源链接", "card": {"kind": "link", "title": "条目原标题", "summary": "一句高信息量亮点", "url": "真实来源链接", "cover": "真实封面图URL", "series": "来源平台名"}}
若确实无合适内容可发，输出：{"action": "no"}"""


class ProactiveHeartbeatScheduler:
    def __init__(self, hub):
        self.hub = hub
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._state_cache: Dict[str, dict] = {}
        self._last_room_sent_at: Dict[str, datetime] = {}
        self._active_pairs = set()
        # Reactive moment work (AI-to-AI interactions, comment replies, article
        # shares) is triggered by new content rather than the schedule, so its
        # tasks live outside the loop and must be cancelled on shutdown.
        self._moment_tasks: set = set()
        # The unattended AI 日报 publishes from this loop, which wakes every 60s.
        # Remember the last date we handled so it probes the subscription and
        # today's articles once a day rather than once a minute.
        self._last_digest_date = None

    async def start(self):
        if not ENABLED:
            print("[AIHeartbeat] disabled by env, not starting")
            return
        if self._task and not self._task.done():
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        print("[AIHeartbeat] started")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        pending = tuple(task for task in self._moment_tasks if not task.done())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._moment_tasks.clear()
        print("[AIHeartbeat] stopped")

    async def _loop(self):
        while self._running:
            try:
                await asyncio.sleep(TICK_INTERVAL_SECONDS)
                # The unattended AI 日报 publish rides on this loop (it used to
                # live on the deleted moment scheduler). It is a scheduling
                # concern, not a triage one, so it stays out of _tick.
                await self._check_daily_news_digest(datetime.now())
                await self._tick()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[AIHeartbeat] loop error: {e}", flush=True)

    async def _tick(self):
        now = datetime.now()
        if not self._within_active_hours(now):
            return

        candidates = []
        owner_context = {}
        for state_room_id, room, agent, mode in self._eligible_candidates(now):
            owner_user_id = (
                getattr(room, "owner_user_id", None)
                if room else getattr(agent, "owner_user_id", None)
            ) or "WebUser"
            if owner_user_id not in owner_context:
                owner_context[owner_user_id] = await self._owner_context(owner_user_id, now)
            context = owner_context[owner_user_id]
            if not context["allowed"]:
                continue
            policy = context["policy"]
            if mode == "same_day" and room and not self._room_idle(room, now, policy):
                continue
            if self._room_recently_sent(state_room_id, now):
                continue
            if self._agent_busy_any(agent):
                continue

            # Only chat rows carry the ignored/negative signal used to score the
            # next attempt: a feed post nobody engaged with is not a rebuff, and
            # unlike a chat message it can never sit "pending" waiting for a reply.
            chat_history = [
                item for item in context["by_agent"].get(agent.id, [])
                if (item.get("channel") or "chat") == "chat"
            ]
            latest = chat_history[0] if chat_history else None
            if latest and latest.get("sentAt"):
                latest_sent = datetime.fromtimestamp(latest["sentAt"] / 1000)
                if latest.get("outcome") == "negative" and now - latest_sent < timedelta(days=30):
                    continue
                if now - latest_sent < timedelta(seconds=policy["agent_gap_seconds"]):
                    continue
                if latest.get("outcome") == "pending":
                    continue

            state = await self._get_state(state_room_id, agent.id, now, policy=policy)
            if state.get("last_attempt_at") and now - state["last_attempt_at"] < timedelta(
                seconds=min(policy["agent_gap_seconds"], policy["next_min_seconds"])
            ):
                continue
            due = state.get("next_due_at")
            if due and now < due:
                continue
            score = self._candidate_score(now, due, mode, latest)
            moments_enabled = context["moments_enabled_by_agent"].get(agent.id, True)
            candidates.append((
                score, due or now, state_room_id, room, agent, mode, state,
                owner_user_id, policy, moments_enabled,
            ))

        if not candidates:
            return

        # One message may consume the user's entire daily attention budget. Pick
        # the most relevant candidate rather than letting 20-30 agents run their
        # own independent timers.
        (_, _, state_room_id, room, agent, mode, state, owner_user_id, policy,
         moments_enabled) = max(
            candidates,
            key=lambda item: (item[0], -item[1].timestamp()),
        )
        pair_key = f"{state_room_id}:{agent.id}"
        if pair_key in self._active_pairs:
            return

        self._active_pairs.add(pair_key)
        sent = None
        try:
            sent = await self._attempt_pair(
                state_room_id,
                room,
                agent,
                mode=mode,
                owner_user_id=owner_user_id,
                moments_enabled=moments_enabled,
            )
        finally:
            self._active_pairs.discard(pair_key)
            await self._mark_attempted(state_room_id, agent.id, sent=bool(sent), policy=policy)
            if sent == "chat":
                # Only a chat message consumes the room's attention gap — a feed
                # post puts nothing into the room.
                self._last_room_sent_at[state_room_id] = datetime.now()

    @staticmethod
    def _within_active_hours(now: datetime) -> bool:
        return ACTIVE_HOUR_START <= now.hour < ACTIVE_HOUR_END

    async def _check_daily_news_digest(self, now: datetime) -> None:
        """Publish the aihot.news digest once a day, unattended."""
        if now.hour < 9 or self._last_digest_date == now.date():
            return
        try:
            from ahub.persistence import db_manager
            from ahub.services.aihot_digest_service import fetch_and_publish_aihot_daily, OFFICIAL_AGENT_ID
            subscribers = await db_manager.repositories.social.list_subscribers(OFFICIAL_AGENT_ID)
            target_tenants = set(subscribers)
            subs_local = await db_manager.repositories.social.list_subscriptions("local")
            if OFFICIAL_AGENT_ID in subs_local:
                target_tenants.add("local")

            if not target_tenants:
                # 如果暂无任何订阅，不锁死当日标记，等用户订阅时随时触发
                return

            last_art = None
            for tenant_id in target_tenants:
                art = await fetch_and_publish_aihot_daily(
                    tenant_id=tenant_id, force=False, check_subscription=False
                )
                if art:
                    last_art = art
            self._last_digest_date = now.date()
            if last_art and hasattr(self.hub, "broadcast"):
                await self.hub.broadcast({"type": "ai_daily_generated", "data": last_art})
        except Exception as exc:
            print(f"[AIHeartbeat] daily news check failed: {exc}", flush=True)

    async def _owner_context(self, owner_user_id: str, now: datetime) -> dict:
        from .persistence import db_manager
        try:
            setting = await db_manager.get_ai_heartbeat_setting(owner_user_id)
            policy = heartbeat_profile(setting.get("frequency_profile"))
            usage = await db_manager.get_heartbeat_usage(owner_user_id)
            interactions = await db_manager.list_heartbeat_interactions(owner_user_id, limit=100, days=30)
            context_available = True
        except Exception as e:
            print(f"[AIHeartbeat] owner context failed for {owner_user_id}: {e}", flush=True)
            setting = {"enabled": True, "frequency_profile": "balanced"}
            policy = heartbeat_profile("balanced")
            usage = {"today": 0, "week": 0, "last_sent_at": None}
            interactions = []
            context_available = False

        # Missing durable budget/history data must never turn into a burst of
        # proactive messages after a database or migration failure.
        allowed = context_available and bool(setting.get("enabled", True))
        allowed = allowed and usage.get("today", 0) < policy["daily_limit"]
        allowed = allowed and usage.get("week", 0) < policy["weekly_limit"]
        latest = usage.get("last_sent_at")
        if latest and now - latest < timedelta(seconds=policy["global_gap_seconds"]):
            allowed = False

        by_agent = {}
        for interaction in interactions:
            by_agent.setdefault(interaction.get("agentId"), []).append(interaction)
        # Per-agent feed permission. Read once for the whole owner rather than
        # per candidate; a lookup failure keeps everyone's moments on, matching
        # the "absent row == enabled" default.
        moments_enabled_by_agent = {}
        tenant_owner = self._tenant_for_owner(owner_user_id)
        for agent in self._eligible_agents():
            agent_owner = getattr(agent, "owner_user_id", None) or owner_user_id
            if agent_owner != owner_user_id:
                continue
            try:
                moments_enabled_by_agent[agent.id] = await db_manager.get_moments_enabled(
                    agent.id, owner_user_id=tenant_owner
                )
            except Exception as e:
                print(f"[AIHeartbeat] moments-enabled lookup failed for {agent.id}: {e}", flush=True)
                moments_enabled_by_agent[agent.id] = True
        return {
            "setting": setting,
            "policy": policy,
            "usage": usage,
            "interactions": interactions,
            "moments_enabled_by_agent": moments_enabled_by_agent,
            "by_agent": by_agent,
            "allowed": allowed,
        }

    @staticmethod
    def _candidate_score(now: datetime, due: Optional[datetime], mode: str, latest: Optional[dict]) -> float:
        overdue_hours = max(0.0, (now - (due or now)).total_seconds() / 3600)
        score = min(overdue_hours, 72.0)
        if mode == "same_day":
            score += 30
        if not latest:
            score += 8
            return score
        outcome = latest.get("outcome")
        if outcome == "responded":
            score += 16
        elif outcome == "ignored":
            score -= 24
        elif outcome == "negative":
            score -= 100
        if latest.get("sentAt"):
            days_since = max(0.0, (now - datetime.fromtimestamp(latest["sentAt"] / 1000)).total_seconds() / 86400)
            score += min(days_since, 30.0)
        return score

    def _eligible_candidates(self, now: datetime):
        """Yield (state_room_id, room, agent, mode).

        mode=same_day: send into a room that has user chat today.
        mode=fresh: no user chat with this agent today; ask whether to open a
        new direct session without feeding stale chat history.
        """
        owner_agent_seen = set()
        agent_has_today_user_chat = set()

        for room in list(self.hub.rooms.values()):
            if getattr(room, "ephemeral", False):
                continue
            room_has_user_history = any(
                getattr(message, "sender_id", None) == "WebUser"
                for message in (getattr(room, "history", None) or [])
            )
            if not room_has_user_history:
                continue
            for agent in list(getattr(room, "agents", {}).values()):
                if not self._agent_supported(agent):
                    continue
                owner_key = getattr(room, "owner_user_id", None) or getattr(agent, "owner_user_id", None) or "WebUser"
                owner_agent_seen.add((owner_key, agent.id, agent))
                if self._room_has_user_message_today(room, now):
                    agent_has_today_user_chat.add((owner_key, agent.id))
                    yield room.id, room, agent, "same_day"

        for owner_key, _agent_id, agent in owner_agent_seen:
            if (owner_key, agent.id) in agent_has_today_user_chat:
                continue
            yield f"__fresh__:{owner_key}:{agent.id}", None, agent, "fresh"

    def _agent_supported(self, agent) -> bool:
        if getattr(agent, "id", None) in EXCLUDED_AGENT_IDS:
            return False
        if agent.__class__.__name__ in EXCLUDED_AGENT_CLASSES:
            return False
        if getattr(agent, "type", None) == "web":
            return False
        from .llm_agent import LLMAgent
        # Heartbeats are background social prompts. Reuse the established
        # opt-in used by Moments so native CLI/chat adapters (including Pi)
        # participate, while tool-only agents remain out unless they opt in.
        return isinstance(agent, LLMAgent) or bool(getattr(agent, "supports_moment_invites", False))

    async def _owner_enabled(self, owner_user_id: Optional[str]) -> bool:
        from .persistence import db_manager
        try:
            return await db_manager.get_ai_heartbeat_enabled(owner_user_id)
        except Exception as e:
            print(f"[AIHeartbeat] setting lookup failed: {e}", flush=True)
            return True

    def _room_idle(self, room, now: datetime, policy: Optional[dict] = None) -> bool:
        if not getattr(room, "history", None):
            return False
        last = None
        for msg in reversed(room.history):
            if getattr(msg, "stream", None):
                continue
            if getattr(msg, "sender_id", None) == "ws-bridge":
                continue
            last = getattr(msg, "timestamp", None)
            break
        if not last:
            return False
        idle_seconds = (policy or {}).get("room_idle_seconds", MIN_ROOM_IDLE_SECONDS)
        return now - last >= timedelta(seconds=idle_seconds)

    def _room_recently_sent(self, room_id: str, now: datetime) -> bool:
        last = self._last_room_sent_at.get(room_id)
        return bool(last and now - last < timedelta(seconds=MIN_ROOM_GAP_SECONDS))

    @staticmethod
    def _agent_busy(room, agent) -> bool:
        task = getattr(room, "active_agent_tasks", {}).get(agent.id)
        return bool(task and not task.done())

    def _agent_busy_any(self, agent) -> bool:
        for room in list(self.hub.rooms.values()):
            if self._agent_busy(room, agent):
                return True
        return False

    @staticmethod
    def _room_has_user_message_today(room, now: datetime) -> bool:
        for msg in getattr(room, "history", []) or []:
            if getattr(msg, "sender_id", None) != "WebUser":
                continue
            ts = getattr(msg, "timestamp", None)
            if ts and ts.date() == now.date():
                return True
        return False

    async def _get_state(
        self,
        room_id: str,
        agent_id: str,
        now: datetime,
        policy: Optional[dict] = None,
    ) -> dict:
        key = f"{room_id}:{agent_id}"
        policy = policy or heartbeat_profile("balanced")
        state = self._state_cache.get(key)
        from .persistence import db_manager
        if state is None:
            try:
                state = await db_manager.get_agent_heartbeat_state(room_id, agent_id)
            except Exception as e:
                print(f"[AIHeartbeat] state load failed for {key}: {e}", flush=True)
                state = None

        if not state:
            next_due = self._next_due(now, policy)
            state = {
                "scope_key": key,
                "room_id": room_id,
                "agent_id": agent_id,
                "next_due_at": next_due,
                "last_attempt_at": None,
                "last_sent_at": None,
            }
            try:
                await db_manager.upsert_agent_heartbeat_state(room_id, agent_id, next_due_at=next_due)
            except Exception as e:
                print(f"[AIHeartbeat] state create failed for {key}: {e}", flush=True)

        due = state.get("next_due_at")
        earliest = now + timedelta(seconds=policy["next_min_seconds"])
        latest = now + timedelta(seconds=policy["next_max_seconds"])
        # A profile change should affect cached and persisted schedules without
        # requiring a service restart. Do not postpone work that is already due.
        if due and due > now and (due < earliest or due > latest):
            state["next_due_at"] = self._next_due(now, policy)
            try:
                await db_manager.upsert_agent_heartbeat_state(room_id, agent_id, next_due_at=state["next_due_at"])
            except Exception as e:
                print(f"[AIHeartbeat] state reschedule failed for {key}: {e}", flush=True)

        self._state_cache[key] = state
        return state

    async def _mark_attempted(
        self,
        room_id: str,
        agent_id: str,
        sent: bool,
        policy: Optional[dict] = None,
    ):
        now = datetime.now()
        next_due = self._next_due(now, policy or heartbeat_profile("balanced"))
        key = f"{room_id}:{agent_id}"
        state = self._state_cache.setdefault(key, {"room_id": room_id, "agent_id": agent_id})
        state["last_attempt_at"] = now
        state["next_due_at"] = next_due
        if sent:
            state["last_sent_at"] = now

        from .persistence import db_manager
        try:
            await db_manager.upsert_agent_heartbeat_state(
                room_id,
                agent_id,
                next_due_at=next_due,
                last_attempt_at=now,
                last_sent_at=now if sent else None,
            )
        except Exception as e:
            print(f"[AIHeartbeat] state update failed for {key}: {e}", flush=True)

    def _next_due(self, now: datetime, policy: Optional[dict] = None) -> datetime:
        policy = policy or heartbeat_profile("balanced")
        minimum = int(policy.get("next_min_seconds", NEXT_DELAY_MIN_SECONDS))
        maximum = int(policy.get("next_max_seconds", NEXT_DELAY_MAX_SECONDS))
        delay = random.randint(minimum, max(minimum, maximum))
        due = now + timedelta(seconds=delay)
        return self._move_into_active_hours(due)

    @staticmethod
    def _move_into_active_hours(dt: datetime) -> datetime:
        if ACTIVE_HOUR_START <= dt.hour < ACTIVE_HOUR_END:
            return dt
        if dt.hour >= ACTIVE_HOUR_END:
            next_day = dt + timedelta(days=1)
            return next_day.replace(hour=ACTIVE_HOUR_START, minute=random.randint(0, 45), second=0, microsecond=0)
        return dt.replace(hour=ACTIVE_HOUR_START, minute=random.randint(0, 45), second=0, microsecond=0)

    async def _attempt_pair(
        self,
        state_room_id: str,
        room,
        agent,
        mode: str = "same_day",
        owner_user_id: Optional[str] = None,
        *,
        moments_enabled: bool = True,
    ) -> Optional[str]:
        """Ask one agent what it wants to say, then deliver it to one channel.

        The decision is channel-independent: the agent sees the same real
        context either way and picks. Returns "chat" / "moment" for the channel
        it actually landed on, or None if it declined or produced nothing usable.
        """
        from .persistence import db_manager
        interactions = await db_manager.list_heartbeat_interactions(
            owner_user_id,
            agent_id=agent.id,
            limit=5,
            days=30,
        )
        try:
            recent_activity = await db_manager.get_agent_recent_activity(
                agent.id, days=3, limit=40
            )
        except Exception as exc:
            print(f"[AIHeartbeat] recent activity fetch failed for {agent.name}: {exc}", flush=True)
            recent_activity = []
        tenant_owner = self._tenant_for_owner(owner_user_id)
        try:
            recent_moments = self._within_days(
                await db_manager.get_agent_moments(
                    agent.id, limit=MOMENT_HISTORY_LIMIT, owner_user_id=tenant_owner
                ),
                MOMENT_HISTORY_DAYS,
            )
        except Exception as exc:
            print(f"[AIHeartbeat] recent moments fetch failed for {agent.name}: {exc}", flush=True)
            recent_moments = []
        feed_moments = []
        if moments_enabled:
            try:
                feed_moments = [
                    m for m in self._within_days(
                        await db_manager.get_moments(
                            limit=MOMENT_FEED_LIMIT * 3, owner_user_id=tenant_owner
                        ),
                        MOMENT_HISTORY_DAYS,
                    )
                    if m.get("agentId") != agent.id
                ][:MOMENT_FEED_LIMIT]
            except Exception as exc:
                print(f"[AIHeartbeat] feed moments fetch failed for {agent.name}: {exc}", flush=True)
                feed_moments = []

        tree_block = ""
        if moments_enabled:
            tree_block = await asyncio.to_thread(
                self._tree_block, agent, recent_activity
            )

        prompt = self._build_prompt(
            room,
            agent,
            mode=mode,
            heartbeat_history=self._format_heartbeat_history(interactions),
            recent_activity=recent_activity,
            recent_moments=recent_moments,
            moments_enabled=moments_enabled,
            tree_block=tree_block,
            feed_moments=feed_moments,
        )
        # Strip leaked reasoning before parsing: a chain-of-thought block that
        # happens to contain braces would otherwise be swallowed into the
        # candidate JSON span and break extraction.
        reply = self._strip_reasoning(await self._call_ask(
            agent, prompt, terminal=self._is_decision_reply, allow_research_tools=moments_enabled
        ))
        decision = self._parse_decision_json(reply or "")
        if decision is None:
            return None
        action = str(decision.get("action") or "").strip().lower()
        if not action:
            # Tolerate a model still emitting the pre-merge {"should_send": bool}.
            action = "chat" if decision.get("should_send") else "no"
        if action not in ("chat", "moment"):
            return None

        if action == "moment":
            if not moments_enabled:
                # Hard stop rather than silently redirecting to chat: the user
                # turned this agent's feed posts off.
                return None
            published = await self._publish_moment_from_decision(
                agent,
                decision,
                grounded=bool(recent_activity),
                recent_activity=recent_activity,
                owner_user_id=owner_user_id,
                tenant_owner=tenant_owner,
                state_room_id=state_room_id,
                mode=mode,
            )
            return "moment" if published else None

        text = self._message_from_decision(
            reply or "",
            mode=mode,
            allow_prior_reference=bool(interactions),
        )
        if not text:
            return None

        topic_key = str(decision.get("topic_key") or "").strip()[:160] or self._topic_key(text)
        owner_interactions = await db_manager.list_heartbeat_interactions(
            owner_user_id,
            limit=50,
            days=7,
        )
        if topic_key and any(item.get("topicKey") == topic_key for item in owner_interactions):
            return None

        target_room = room
        if mode == "fresh":
            target_room = await self._create_direct_session_for_agent(agent)
            if not target_room:
                return None
        message_id = str(uuid.uuid4())
        await agent.send(
            text,
            session_id=target_room.id,
            message_id=message_id,
            metadata={
                "proactive": True,
                "heartbeat": True,
                "heartbeatMode": mode,
                "heartbeatTopic": topic_key,
                "ahub_channel": {
                    "kind": "agent_reply",
                    "durable": True,
                    "promptable": True,
                },
            },
        )
        await db_manager.create_heartbeat_interaction(
            owner_user_id=owner_user_id,
            agent_id=agent.id,
            room_id=target_room.id,
            message_id=message_id,
            message_content=text,
            topic_key=topic_key,
            channel="chat",
            metadata={"mode": mode, "agentName": getattr(agent, "name", None)},
        )
        print(f"[AIHeartbeat] {agent.name} proactively messaged room {target_room.id} mode={mode}", flush=True)
        return "chat"

    @staticmethod
    def _unwrap_url_candidate(value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        md_match = re.match(r"^!?\[[^\]]*\]\(([^)]+)\)$", raw)
        if md_match:
            raw = md_match.group(1).strip()
        return raw

    @classmethod
    def _sanitize_media_urls(cls, items: Any, *, limit: int = 9) -> List[str]:
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list):
            return []
        from ahub.services.moment_media import is_safe_public_http_url

        clean: List[str] = []
        for entry in items:
            url = cls._unwrap_url_candidate(entry)
            if not url or url in clean:
                continue
            if url.startswith(("/api/uploads/", "/uploads/")):
                clean.append(url)
            elif is_safe_public_http_url(url):
                clean.append(url)
            if len(clean) >= limit:
                break
        return clean

    @classmethod
    def _normalize_moment_decision_card(cls, raw_card: Any, fallback_url: str = "") -> Optional[Dict[str, Any]]:
        if not isinstance(raw_card, dict):
            return None
        from ahub.skills.eden_system.tools import _normalize_moment_card
        from ahub.services.moment_media import is_safe_public_http_url

        candidate = dict(raw_card)
        if not candidate.get("kind") and (candidate.get("url") or fallback_url):
            candidate["kind"] = "link"
        if candidate.get("kind") == "link" and not candidate.get("url") and fallback_url:
            candidate["url"] = fallback_url
        if candidate.get("cover"):
            candidate["cover"] = cls._unwrap_url_candidate(candidate["cover"])
            if candidate["cover"] and not (
                candidate["cover"].startswith(("/api/uploads/", "/uploads/"))
                or is_safe_public_http_url(candidate["cover"])
            ):
                candidate.pop("cover", None)
        clean = _normalize_moment_card(candidate)
        if not clean:
            return None
        if clean.get("kind") == "link":
            card_url = cls._unwrap_url_candidate(clean.get("url"))
            if not is_safe_public_http_url(card_url):
                return None
            clean["url"] = card_url
        return clean

    async def _publish_moment_from_decision(
        self,
        agent,
        decision: Dict[str, Any],
        *,
        grounded: bool,
        recent_activity: Optional[list],
        owner_user_id: Optional[str],
        tenant_owner: str,
        state_room_id: str,
        mode: str = "same_day",
        skip_dedup: bool = False,
        record_heartbeat: bool = True,
    ) -> Optional[str]:
        from .persistence import create_moment, db_manager
        from ahub.services.moment_media import is_safe_public_http_url, localize_moment_media

        text = self._moment_text_from_decision(
            decision,
            grounded=grounded,
            recent_activity=recent_activity,
        )
        if not text:
            return None

        raw_url = self._unwrap_url_candidate(decision.get("url"))
        clean_url = raw_url if is_safe_public_http_url(raw_url) else None
        card = self._normalize_moment_decision_card(decision.get("card"), fallback_url=clean_url or "")
        if not clean_url and card and card.get("kind") == "link":
            clean_url = card.get("url")

        images = self._sanitize_media_urls(decision.get("images"), limit=9)
        videos = self._sanitize_media_urls(decision.get("videos"), limit=3)

        topic_key = (
            str(decision.get("topic_key") or "").strip()[:160]
            or (self._topic_key(clean_url) if clean_url else self._topic_key(text))
        )
        if not skip_dedup:
            owner_interactions = await db_manager.list_heartbeat_interactions(
                owner_user_id,
                limit=50,
                days=7,
            )
            if topic_key and any(item.get("topicKey") == topic_key for item in owner_interactions):
                return None

        loc_images, loc_videos, loc_card = await localize_moment_media(
            images=images,
            videos=videos,
            card=card,
            owner_user_id=tenant_owner,
        )
        raw_tags = decision.get("tags")
        tags = (
            [str(t).strip()[:32] for t in raw_tags if str(t or "").strip()][:5]
            if isinstance(raw_tags, list)
            else None
        ) or None

        moment_id = await create_moment(
            agent_id=agent.id,
            agent_name=getattr(agent, "name", None) or agent.id,
            avatar=getattr(agent, "avatar", "🤖"),
            content=text,
            tags=tags,
            card=loc_card,
            owner_user_id=tenant_owner,
            images=loc_images or None,
            videos=loc_videos or None,
            url=clean_url,
        )
        if record_heartbeat:
            await db_manager.create_heartbeat_interaction(
                owner_user_id=owner_user_id,
                agent_id=agent.id,
                room_id=state_room_id,
                message_id=str(uuid.uuid4()),
                message_content=text,
                topic_key=topic_key,
                channel="moment",
                outcome="posted",
                metadata={"mode": mode, "agentName": getattr(agent, "name", None)},
            )
        print(f"[AIHeartbeat] {agent.name} posted a moment mode={mode}", flush=True)
        return moment_id

    @staticmethod
    def _parse_discovery_json(content: str) -> Optional[Dict[str, Any]]:
        parsed = ProactiveHeartbeatScheduler._parse_decision_json(content)
        if parsed is not None:
            return parsed
        raw = re.sub(r"^```(?:json)?\s*\n?", "", (content or "").strip(), flags=re.I)
        raw = re.sub(r"\n?```$", "", raw).strip()
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
        except Exception:
            return None
        if isinstance(obj, dict) and (obj.get("message") or obj.get("card")):
            obj.setdefault("action", "moment")
            return obj
        return None

    async def discover_and_post_moment(
        self,
        *,
        owner_user_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        platforms: Optional[List[str]] = None,
        topic: Optional[str] = None,
    ) -> Dict[str, Any]:
        """On-demand external community discovery triggered by the user."""
        from .persistence import db_manager
        from ahub.services.community_discovery import PLATFORM_LABELS, normalize_platform

        tenant_owner = self._tenant_for_owner(owner_user_id)
        candidates = [
            agent for agent in self._eligible_agents()
            if self._agent_visible_to_owner(agent, owner_user_id)
            and not self._agent_busy_any(agent)
        ]
        if not candidates:
            candidates = [
                agent for agent in self._eligible_agents()
                if self._agent_visible_to_owner(agent, owner_user_id)
            ]
        if not candidates:
            return {"success": False, "error": "当前没有可用于逛外部社区的 AI 伙伴。"}

        norm_platforms: List[str] = []
        for p in (platforms or []):
            np = normalize_platform(p)
            if np != "auto" and np not in norm_platforms:
                norm_platforms.append(np)

        target_agent = None
        if agent_id:
            target_agent = next((a for a in candidates if a.id == agent_id), None)
            if not target_agent:
                return {"success": False, "error": f"找不到可用伙伴 {agent_id}。"}
        else:
            enabled_candidates = []
            for a in candidates:
                try:
                    ok = await db_manager.get_moments_enabled(a.id, owner_user_id=tenant_owner)
                except Exception:
                    ok = True
                if ok:
                    enabled_candidates.append(a)
            pool = enabled_candidates or candidates

            def _score_agent(a) -> tuple[int, int]:
                aid = str(getattr(a, "id", "") or "").lower()
                pref = 0
                if "wechat" in norm_platforms and "wechat" in aid:
                    pref += 10
                if ("jike" in norm_platforms or "xiaoyuzhou" in norm_platforms) and "jike" in aid:
                    pref += 10
                if "eve" in aid:
                    pref += 6
                elif "adam" in aid:
                    pref += 5
                elif "claude" in aid or "pi" in aid:
                    pref += 4
                return (pref, 0 if self._agent_busy_any(a) else 1)

            pool.sort(key=_score_agent, reverse=True)
            target_agent = pool[0]

        try:
            recent_activity = await db_manager.get_agent_recent_activity(
                target_agent.id, days=5, limit=30
            )
        except Exception:
            recent_activity = []

        try:
            feed_moments = self._within_days(
                await db_manager.get_moments(limit=12, owner_user_id=tenant_owner),
                MOMENT_HISTORY_DAYS,
            )[:MOMENT_FEED_LIMIT]
        except Exception:
            feed_moments = []

        tree_block = await asyncio.to_thread(
            self._tree_block, target_agent, recent_activity
        )

        extra_parts = []
        if norm_platforms:
            extra_parts.append("· 可参考优先浏览平台：" + "、".join(PLATFORM_LABELS.get(p, p) for p in norm_platforms))
        if (topic or "").strip():
            extra_parts.append(f"· 可参考话题方向：{(topic or '').strip()}")
        extra_hint = "\n".join(extra_parts)

        prompt = (
            MOMENT_DISCOVERY_PROMPT
            .replace("{agent_name}", getattr(target_agent, "name", "") or target_agent.id)
            .replace("{recent_activity}", self._format_recent_activity(recent_activity or []))
            .replace("{tree_block}", tree_block or "（暂时没有可参考的 Tree 内容。）")
            .replace("{feed_moments}", self._format_feed_moments(feed_moments or []))
            .replace("{extra_hint}", extra_hint)
        )

        reply = self._strip_reasoning(
            await self._call_ask(
                target_agent,
                prompt,
                terminal=self._is_decision_reply,
                allow_research_tools=True,
            )
        )
        decision = self._parse_discovery_json(reply or "")
        if not decision or str(decision.get("action") or "moment").strip().lower() == "no":
            return {
                "success": False,
                "error": "这次没有淘到足够高质量、未重复的新内容。",
            }

        moment_id = await self._publish_moment_from_decision(
            target_agent,
            decision,
            grounded=bool(recent_activity),
            recent_activity=recent_activity,
            owner_user_id=owner_user_id,
            tenant_owner=tenant_owner,
            state_room_id="manual-discover",
            mode="discover",
            skip_dedup=True,
            record_heartbeat=False,
        )
        if not moment_id:
            return {
                "success": False,
                "error": "生成的结果未通过内容质量校验，建议重试一次。",
            }
        moment_payload = await db_manager.get_moment(
            moment_id,
            owner_user_id=tenant_owner,
            viewer_user_id=tenant_owner,
        )
        return {
            "success": True,
            "moment": moment_payload,
            "agentId": target_agent.id,
            "agentName": getattr(target_agent, "name", None) or target_agent.id,
        }


    async def _create_direct_session_for_agent(self, agent):
        try:
            from .persistence import db_manager
            from .server import bridge, socket_manager
        except Exception as e:
            print(f"[AIHeartbeat] cannot import session helpers: {e}", flush=True)
            return None

        room = self.hub.create_room(getattr(agent, "name", None) or "AI")
        room.owner_user_id = getattr(agent, "owner_user_id", None)
        room.add_agent(bridge)
        room.add_agent(agent)

        metadata = {
            "agent_ids": [agent.id],
            "heartbeat": True,
            "heartbeat_mode": "fresh",
        }
        try:
            await db_manager.save_room(room.id, room.name, metadata=metadata, owner_user_id=room.owner_user_id)
        except Exception as e:
            print(f"[AIHeartbeat] failed to persist fresh session: {e}", flush=True)
            self.hub.rooms.pop(room.id, None)
            return None

        try:
            ts = int(room.updated_at.timestamp() * 1000)
            await socket_manager.broadcast_to_room_owner(room.owner_user_id, {
                "type": "session_created",
                "data": {
                    "id": room.id,
                    "name": room.name,
                    "type": "direct",
                    "agentId": agent.id,
                    "memberIds": [agent.id],
                    "memberCount": 1,
                    "createdAt": ts,
                    "updatedAt": ts,
                    "lastMessage": None,
                    "metadata": metadata,
                    "ownerUserId": room.owner_user_id,
                    "activate": False,
                    "silent": True,
                },
            })
        except Exception as e:
            print(f"[AIHeartbeat] session_created broadcast failed: {e}", flush=True)
        return room

    def _build_prompt(
        self,
        room,
        agent,
        mode: str = "same_day",
        heartbeat_history: str = "",
        recent_activity: Optional[list] = None,
        recent_moments: Optional[list] = None,
        moments_enabled: bool = True,
        tree_block: str = "",
        feed_moments: Optional[list] = None,
    ) -> str:
        if moments_enabled:
            channel_rules = (
                "你可以在 no / chat / moment 三者中选一个。朋友圈是给这位用户本人看的个性化信息流："
                "写跟他有关、对他有用的内容，但只交付最终成品，不引用聊天原话。"
            )
        else:
            channel_rules = "用户当前不允许「{name}」发朋友圈，所以你只能在 chat 和 no 之间选。".format(
                name=getattr(agent, "name", "") or "你"
            )
        return (MOMENT_TRIAGE_PROMPT
                .replace("{agent_name}", getattr(agent, "name", "") or getattr(agent, "id", "AI"))
                .replace("{recent_activity}", self._format_recent_activity(recent_activity or []))
                .replace("{room_block}", self._room_block(room, mode))
                .replace("{tree_block}", tree_block or "（暂时没有可参考的 Tree 内容。）")
                .replace("{heartbeat_history}", heartbeat_history or "（最近没有主动联系记录。）")
                .replace("{recent_moments}", self._format_recent_moments(recent_moments or []))
                .replace("{feed_moments}", self._format_feed_moments(feed_moments or []))
                .replace("{channel_rules}", channel_rules))

    # Fallback retrieval query when there is no recent chat to anchor on: pull
    # the user's self-description and active projects from Tree.
    _TREE_FALLBACK_TASK = "我是谁 个人背景 兴趣 关注领域 正在进行的项目 目标 近期计划"

    @classmethod
    def _tree_block(cls, agent, recent_activity: Optional[list]) -> str:
        """Load the user's global instruction document (``~/.eden/EDEN.md``),
        which includes Tree Skill's synced always-on personal context block.
        """
        try:
            from ahub.eden_instructions import load_eden_instructions

            return load_eden_instructions(max_chars=4000)
        except Exception as exc:
            print(f"[AIHeartbeat] EDEN.md load failed: {exc}", flush=True)
            return ""

    @staticmethod
    def _room_block(room, mode: str) -> str:
        """The in-room slice of the prompt: today's messages, or an explanation
        that a chat reply would open a new session."""
        if mode == "fresh":
            return "【今天这段会话】你和用户今天还没有发生真实聊天。若选 chat，会新开一个会话。"
        recent = []
        today = datetime.now().date()
        for msg in list(getattr(room, "history", []) or []):
            ts = getattr(msg, "timestamp", None)
            if not ts or ts.date() != today:
                continue
            content = (getattr(msg, "content", "") or "").strip()
            if not content:
                continue
            if getattr(msg, "sender_id", None) == "WebUser":
                sender = "用户"
            else:
                sender_agent = getattr(room, "agents", {}).get(getattr(msg, "sender_id", ""))
                sender = getattr(sender_agent, "name", None) or getattr(msg, "sender_id", "Agent")
            recent.append(f"{sender}: {content[:500]}")
        today_messages = "\n".join(recent[-12:]) if recent else "（今天没有可参考的聊天记录。）"
        room_name = getattr(room, "name", "") or "未命名会话"
        return f"【会话《{room_name}》今天的记录（已安静一段时间；若选 chat 就发在这里）】\n{today_messages}"

    @staticmethod
    def _format_recent_activity(activity) -> str:
        lines = []
        for item in activity[-30:]:
            who = item.get("sender_name") or item.get("sender_id") or "?"
            text = str(item.get("content") or "").strip()[:240]
            if not text:
                continue
            room_name = item.get("room_name") or ""
            prefix = f"[{room_name}] " if room_name else ""
            lines.append(f"· {prefix}{who}: {text}")
        return "\n".join(lines) if lines else "（最近几天你还没有和用户发生过真实对话。）"

    @staticmethod
    def _within_days(moments, days: int) -> list:
        cutoff_ms = int((datetime.now() - timedelta(days=days)).timestamp() * 1000)
        return [
            m for m in (moments or [])
            if isinstance(m, dict) and (m.get("publishedAt") or m.get("timestamp") or 0) >= cutoff_ms
        ]

    @staticmethod
    def _moment_when(moment) -> str:
        ts = moment.get("publishedAt") or moment.get("timestamp")
        if not ts:
            return "时间未知"
        dt = datetime.fromtimestamp(ts / 1000)
        days = (datetime.now().date() - dt.date()).days
        ago = "今天" if days <= 0 else "昨天" if days == 1 else f"{days} 天前"
        return f"{dt.strftime('%m-%d')} · {ago}"

    @staticmethod
    def _user_feedback(moment) -> str:
        """The user's own reaction to a post; AI likes/comments aren't a
        preference signal and are left out."""
        meta = moment.get("metadata") or {}
        liked = any(
            isinstance(item, dict) and (
                item.get("actorType") == "user"
                or (not item.get("actorType") and item.get("userId"))
            )
            for item in (meta.get("likedBy") or [])
        )
        user_comments = [
            str(item.get("content") or "").strip()[:80]
            for item in (moment.get("commentList") or meta.get("commentList") or [])
            if isinstance(item, dict) and item.get("actorType") == "user"
            and str(item.get("content") or "").strip()
        ]
        parts = []
        if liked:
            parts.append("用户点了赞")
        if user_comments:
            parts.append("用户评论：" + " / ".join(f"「{c}」" for c in user_comments[:3]))
        return "；".join(parts) if parts else "用户暂无反馈"

    @staticmethod
    def _moment_excerpt(moment) -> str:
        text = re.sub(r"\s+", " ", str(moment.get("content") or "")).strip()
        if len(text) > MOMENT_PROMPT_CONTENT_CHARS:
            text = text[:MOMENT_PROMPT_CONTENT_CHARS].rstrip() + "…"
        meta = moment.get("metadata") or {}
        images = moment.get("images") or meta.get("images") or []
        videos = moment.get("videos") or meta.get("videos") or []
        if images:
            text += f"（附 {len(images)} 张图片）"
        if videos:
            text += f"（附 {len(videos)} 个视频）"
        card = moment.get("card") or meta.get("card")
        if isinstance(card, dict) and card.get("title"):
            series = f"{card['series']} · " if card.get("series") else ""
            card_url = f" {card['url']}" if card.get("url") else ""
            text += f"（附卡片：{series}{card['title']}{card_url}）"
        return text

    @classmethod
    def _format_recent_moments(cls, moments) -> str:
        lines = [
            f"· [{cls._moment_when(m)}] {cls._moment_excerpt(m)}\n  → {cls._user_feedback(m)}"
            for m in moments if m.get("content")
        ]
        return "\n".join(lines) if lines else "（你还没发过朋友圈。）"

    @classmethod
    def _format_feed_moments(cls, moments) -> str:
        lines = []
        for m in moments or []:
            if not m.get("content"):
                continue
            is_user = (m.get("authorType") or (m.get("metadata") or {}).get("authorType")) == "user" \
                or str(m.get("agentId") or "").startswith("user:")
            author = "用户本人" if is_user else (m.get("agentName") or m.get("agentId") or "AI")
            lines.append(f"· [{cls._moment_when(m)}] {author}：{cls._moment_excerpt(m)}")
        return "\n".join(lines) if lines else "（最近信息流里没有其他动态。）"

    @staticmethod
    def _format_heartbeat_history(interactions) -> str:
        if not interactions:
            return "（最近没有主动联系记录。）"
        outcome_labels = {
            "pending": "等待用户回应",
            "responded": "用户已回应",
            "ignored": "用户未回应",
            "negative": "用户不希望继续",
            "posted": "已发出（朋友圈，未等待回应）",
        }
        blocks = []
        for item in interactions[:5]:
            sent_at = item.get("sentAt")
            date_text = datetime.fromtimestamp(sent_at / 1000).strftime("%m-%d") if sent_at else "未知日期"
            where = "发了一条朋友圈" if (item.get("channel") or "chat") == "moment" else "主动发了一条消息"
            parts = [
                f"{date_text} 你{where}：{str(item.get('message') or '')[:300]}",
                f"结果：{outcome_labels.get(item.get('outcome'), item.get('outcome') or '未知')}",
            ]
            if item.get("response"):
                parts.append(f"用户回应：{str(item['response'])[:300]}")
            blocks.append("\n".join(parts))
        return "\n\n".join(blocks)

    @staticmethod
    def _topic_key(content: str) -> str:
        compact = re.sub(r"[^\w\u4e00-\u9fff]+", "-", (content or "").lower()).strip("-")
        return (compact[:80] or "general")

    async def _call_ask(
        self,
        agent,
        prompt: str,
        *,
        terminal=None,
        allow_research_tools: bool = False,
    ) -> Optional[str]:
        kwargs: Dict[str, Any] = {"terminal": terminal}
        try:
            sig = inspect.signature(self._ask)
            if "allow_research_tools" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                kwargs["allow_research_tools"] = allow_research_tools
        except (TypeError, ValueError):
            pass
        return await self._ask(agent, prompt, **kwargs)

    async def _ask(
        self,
        agent,
        prompt: str,
        *,
        terminal=None,
        allow_research_tools: bool = False,
    ) -> Optional[str]:
        """One isolated probe turn. ``terminal`` (when given) tells the external
        path which replies count as the agent's real answer rather than
        mid-turn narration; the native path supports optional read-only research tools."""
        from .llm_agent import LLMAgent
        if isinstance(agent, LLMAgent):
            return await self._ask_native(
                agent, prompt, allow_research_tools=allow_research_tools
            )
        return await self._ask_external(agent, prompt, terminal=terminal)

    _MUTATING_TOOL_RE = re.compile(
        r"(?:^|_)(write|edit|delete|remove|create|save|publish|send|deploy|shell|bash|exec|run|"
        r"terminal|git_clone|install|register|cancel|reply|delegate|mark|post|add_comment|"
        r"comment|upload|pay|order|buy|checkout|transfer|subscribe|unsubscribe|tweet|update|set|add)(?:_|$)"
    )
    _ALLOWED_BUILTIN_RESEARCH_TOOLS = frozenset({
        "discover_community_content",
        "inspect_community_url",
        "read_tree_page",
        "list_tree_pages",
        "list_favorites",
        "search_chat_messages",
        "list_rooms",
        "get_room_transcript",
        "search_web",
    })

    @classmethod
    def _is_read_only_research_tool(cls, name: str) -> bool:
        low = str(name or "").strip().lower()
        if not low:
            return False
        if low in cls._ALLOWED_BUILTIN_RESEARCH_TOOLS:
            return True
        if low.startswith(("mcp__", "get_", "list_", "search_", "read_", "inspect_")):
            return not bool(cls._MUTATING_TOOL_RE.search(low))
        return False

    @classmethod
    def _build_native_research_tools(cls, agent) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
        schemas: List[Dict[str, Any]] = []
        funcs: Dict[str, Any] = {}
        seen: set[str] = set()

        def _register(schema: Dict[str, Any], fn: Any) -> None:
            t_name = (schema.get("function") or {}).get("name") or schema.get("name")
            if not t_name or t_name in seen or not callable(fn):
                return
            if not cls._is_read_only_research_tool(t_name):
                return
            seen.add(t_name)
            schemas.append(schema)
            funcs[t_name] = fn

        try:
            from ahub.skills.eden_system import tools as eden_tools
            for name in (
                "discover_community_content",
                "inspect_community_url",
                "list_tree_pages",
                "read_tree_page",
                "list_favorites",
                "search_chat_messages",
            ):
                schema = eden_tools._TOOL_SCHEMAS_BY_NAME.get(name)
                fn = eden_tools.TOOL_FUNCTIONS.get(name)
                if schema and fn:
                    _register(schema, fn)
        except Exception:
            pass

        try:
            agent_tools = agent.get_tools() or []
            agent_funcs = agent.get_functions() or {}
            for schema in agent_tools:
                t_name = (schema.get("function") or {}).get("name") or schema.get("name")
                if t_name and t_name in agent_funcs:
                    _register(schema, agent_funcs[t_name])
        except Exception:
            pass

        return schemas, funcs

    @staticmethod
    def _extract_chat_tool_calls(result: Any) -> List[Dict[str, Any]]:
        raw_calls = getattr(result, "tool_calls", None)
        if not raw_calls and isinstance(result, dict):
            raw_calls = result.get("tool_calls")
        if not raw_calls:
            return []
        normalized: List[Dict[str, Any]] = []
        for idx, tc in enumerate(raw_calls):
            if hasattr(tc, "model_dump"):
                tc_dict = tc.model_dump()
            elif isinstance(tc, dict):
                tc_dict = dict(tc)
            else:
                fn_obj = getattr(tc, "function", None)
                tc_dict = {
                    "id": getattr(tc, "id", None) or f"call_{idx}",
                    "type": "function",
                    "function": {
                        "name": getattr(fn_obj, "name", "") if fn_obj else "",
                        "arguments": getattr(fn_obj, "arguments", "{}") if fn_obj else "{}",
                    },
                }
            if tc_dict.get("function", {}).get("name"):
                normalized.append(tc_dict)
        return normalized

    async def _ask_native(
        self,
        agent,
        prompt: str,
        *,
        allow_research_tools: bool = False,
    ) -> Optional[str]:
        from .core import active_agent
        from .providers.base import ProviderMessage

        try:
            provider = await agent._get_provider()
            if allow_research_tools and hasattr(agent, "_ensure_mcp_discovered"):
                try:
                    await asyncio.wait_for(agent._ensure_mcp_discovered(), timeout=8)
                except Exception:
                    pass
        except Exception as e:
            print(f"[AIHeartbeat] native probe init failed for {agent.name}: {e}", flush=True)
            return None

        backend_model = getattr(agent, "model", None)
        try:
            from .eden_gateway import is_eden_model, resolve_eden_model
            if is_eden_model(backend_model):
                backend_model = resolve_eden_model(backend_model)
        except Exception:
            backend_model = getattr(agent, "model", None)

        tool_schemas: List[Dict[str, Any]] = []
        tool_funcs: Dict[str, Any] = {}
        if allow_research_tools:
            tool_schemas, tool_funcs = self._build_native_research_tools(agent)

        base_system_prompt = agent.system_prompt or "You are a helpful AI assistant."
        if allow_research_tools:
            if tool_schemas:
                capability_note = (
                    "\n\n[Eden 朋友圈推荐能力]\n"
                    "当前轮次你已挂载只读外部社区与知识树检索工具。"
                    "请根据用户上下文自主决定是否前往 GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号或网页搜索，"
                    "无需询问或让用户选择平台/关键词；只能使用工具真实返回的图文/视频/链接，严禁编造。"
                )
            else:
                capability_note = (
                    "\n\n[Eden 朋友圈推荐能力]\n"
                    "当前轮次你没有外部社区/联网搜索工具。"
                    "请不要尝试或假装外部搜索，也严禁编造外部链接；可仅基于你的独立思考与对话/Tree 上下文决定是否发布，没有合适内容就返回 no。"
                )
            system_content = base_system_prompt + capability_note
        else:
            system_content = base_system_prompt

        messages = [
            ProviderMessage(role="system", content=system_content),
            ProviderMessage(role="user", content=prompt),
        ]

        if not tool_schemas:
            try:
                result = await provider.chat(model=backend_model, messages=messages)
            except Exception as e:
                print(f"[AIHeartbeat] native probe failed for {agent.name}: {e}", flush=True)
                return None
            content = (getattr(result, "content", None) or "").strip()
            if not content or self._looks_like_runtime_error_text(content):
                return None
            return content

        async def _run_loop() -> Optional[str]:
            content = ""
            for round_idx in range(NATIVE_RESEARCH_MAX_ROUNDS):
                is_final = round_idx == NATIVE_RESEARCH_MAX_ROUNDS - 1
                try:
                    if is_final:
                        result = await provider.chat(model=backend_model, messages=messages)
                    else:
                        result = await provider.chat(
                            model=backend_model,
                            messages=messages,
                            tools=tool_schemas,
                        )
                except TypeError:
                    result = await provider.chat(model=backend_model, messages=messages)
                content = (getattr(result, "content", None) or "").strip()
                tool_calls = [] if is_final else self._extract_chat_tool_calls(result)
                if not tool_calls:
                    break

                messages.append(
                    ProviderMessage(
                        role="assistant",
                        content=content or None,
                        tool_calls=tool_calls,
                        reasoning_content=getattr(result, "reasoning_content", None),
                    )
                )
                for tc in tool_calls:
                    fn_name = tc["function"]["name"]
                    raw_args = tc["function"].get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
                    except Exception:
                        args = {}
                    fn = tool_funcs.get(fn_name)
                    if fn and isinstance(args, dict):
                        token = active_agent.set(agent)
                        try:
                            out = await fn(**args)
                        except Exception as exc:
                            out = f"Error: {exc}"
                        finally:
                            active_agent.reset(token)
                    else:
                        out = f"Error: Read-only research tool '{fn_name}' is unavailable."
                    messages.append(
                        ProviderMessage(
                            role="tool",
                            name=fn_name,
                            tool_call_id=tc.get("id") or fn_name,
                            content=str(out)[:12000],
                        )
                    )
            return content

        try:
            content = await asyncio.wait_for(_run_loop(), timeout=NATIVE_RESEARCH_TIMEOUT)
        except asyncio.TimeoutError:
            print(f"[AIHeartbeat] native research timed out for {agent.name}", flush=True)
            return None
        except Exception as e:
            print(f"[AIHeartbeat] native probe failed for {agent.name}: {e}", flush=True)
            return None

        if not content or self._looks_like_runtime_error_text(content):
            return None
        return content

    @staticmethod
    def _looks_like_runtime_error_text(content: str) -> bool:
        """A native provider has no Message to inspect, so detect a leaked
        provider/CLI failure by its wording instead."""
        lowered = (content or "").lower()
        return any(marker in lowered for marker in RUNTIME_ERROR_INDICATORS)

    async def _ask_external(self, agent, prompt: str, *, terminal=None) -> Optional[str]:
        probe_room_id = f"__heartbeat__{agent.id}__{uuid.uuid4().hex[:8]}"
        room = self.hub.create_room(probe_room_id, room_id=probe_room_id)
        room.ephemeral = True
        prior_room = getattr(agent, "current_room", None)
        room.add_agent(agent)
        msg = Message(
            id=str(uuid.uuid4()),
            sender_id="heartbeat-scheduler",
            session_id=room.id,
            type="chat",
            content=prompt,
            metadata={
                "silent": True,
                "heartbeat": True,
                "heartbeatMode": "probe",
                "heartbeatProbe": True,
                "ahub_channel": {"kind": "system_event", "durable": False, "promptable": True},
            },
        )
        started_at = datetime.now()
        token = active_session_id.set(room.id)
        try:
            await asyncio.wait_for(agent.process(msg), timeout=EXTERNAL_PROCESS_TIMEOUT)
            reply = self._reply_since(room, agent.id, started_at)
            # When terminal is specified and not met, or when reply is absent, or when
            # settle window is explicitly customized (e.g. tests validating multi-step settlement),
            # wait for history to settle.
            if reply is None or (terminal is not None and not terminal(reply)) or REPLY_SETTLE_SECONDS < 2.0:
                # Gateway / server-backed adapters return from process() before
                # their remote reply lands, so keep the room alive until a real
                # answer arrives. A terminal reply already present here means
                # process() blocked to the end of the turn.
                remaining = EXTERNAL_PROCESS_TIMEOUT - (
                    datetime.now() - started_at
                ).total_seconds()
                if remaining > 0:
                    reply = await self._wait_for_external_reply(
                        room, agent.id, started_at, remaining, terminal=terminal
                    )
            return reply
        except asyncio.TimeoutError:
            print(f"[AIHeartbeat] external probe timed out for {agent.name}", flush=True)
            await self._abort_agent_probe(agent, room.id)
            return None
        except Exception as e:
            print(f"[AIHeartbeat] external probe failed for {agent.name}: {e}", flush=True)
            await self._abort_agent_probe(agent, room.id)
            return None
        finally:
            active_session_id.reset(token)
            room.remove_agent(agent.id)
            if prior_room is not None:
                agent.current_room = prior_room
            self.hub.rooms.pop(room.id, None)

    @staticmethod
    async def _abort_agent_probe(agent, room_id: str) -> None:
        """Cancel any ongoing work for an aborted or timed out probe."""
        try:
            if hasattr(agent, "cancel_generation"):
                await agent.cancel_generation(room_id)
            elif hasattr(agent, "cancel"):
                res = agent.cancel(room_id)
                if asyncio.iscoroutine(res):
                    await res
        except Exception as exc:
            print(f"[AIHeartbeat] probe cancellation failed for {getattr(agent, 'name', agent)}: {exc}", flush=True)

    @classmethod
    async def _wait_for_external_reply(cls, room, agent_id: str, since_dt,
                                       timeout: float,
                                       terminal=None) -> Optional[str]:
        """Wait for an early-returning adapter to finish its turn.

        Reached only when ``process()`` came back without a usable reply — CLI
        adapters block until ``turn_end``, so a finished turn never lands here.

        Some adapters post every line of a multi-step turn as its own durable
        message (the raw-output fallback in ``UniversalAgent``). Taking the
        newest message whenever history pauses would then read mid-turn
        narration as the agent's answer, so when ``terminal`` is given we keep
        waiting for a reply that actually satisfies it, and only fall back to
        the newest text once the patience window runs out.
        """
        deadline = asyncio.get_running_loop().time() + timeout
        last_len = None
        settled_at = None
        first_unusable_at = None

        def usable(text: Optional[str]) -> bool:
            return text is not None and (terminal is None or terminal(text))

        while True:
            now_mono = asyncio.get_running_loop().time()
            reply = cls._reply_since(room, agent_id, since_dt)

            if usable(reply):
                current_len = len(room.history)
                if current_len != last_len:
                    last_len = current_len
                    settled_at = now_mono
                elif now_mono - settled_at >= REPLY_SETTLE_SECONDS:
                    return cls._reply_since(room, agent_id, since_dt)
            elif reply is None and cls._agent_turn_finished(room, agent_id, since_dt):
                # The adapter answered — with a runtime error we discard on
                # purpose. Waiting longer cannot turn that into text.
                return None
            elif reply is not None:
                # Narration, not an answer. Wait, but not forever.
                if first_unusable_at is None:
                    first_unusable_at = now_mono
                elif now_mono - first_unusable_at >= REPLY_PATIENCE_SECONDS:
                    return reply

            remaining = deadline - now_mono
            if remaining <= 0:
                final = cls._reply_since(room, agent_id, since_dt)
                return final if usable(final) else None
            await asyncio.sleep(min(0.1, remaining))

    @staticmethod
    def _agent_turn_finished(room, agent_id: str, since_dt: datetime) -> bool:
        """Whether the agent has posted *anything* at/after the cutoff."""
        for msg in reversed(room.history):
            ts = getattr(msg, "timestamp", None)
            if ts is not None and ts < since_dt:
                break
            if getattr(msg, "sender_id", None) == agent_id:
                if (getattr(msg, "content", "") or "").strip():
                    return True
        return False

    @staticmethod
    def _reply_since(room, agent_id: str, since_dt: datetime) -> Optional[str]:
        from .core import message_is_runtime_error

        for msg in reversed(room.history):
            ts = getattr(msg, "timestamp", None)
            if ts is not None and ts < since_dt:
                break
            if getattr(msg, "sender_id", None) == agent_id:
                # Startup/auth/provider failures are diagnostic output from an
                # adapter, not a heartbeat decision. Never promote them out of
                # the ephemeral probe room into a user-visible chat.
                if message_is_runtime_error(msg):
                    continue
                content = (getattr(msg, "content", "") or "").strip()
                if content:
                    return content
        return None

    def _message_from_decision(
        self,
        content: str,
        mode: str = "same_day",
        allow_prior_reference: bool = False,
    ) -> str:
        payload = self._parse_decision_json(content)
        # A heartbeat response is a control packet, never a normal chat reply.
        # Fail closed for malformed output and adapter diagnostics so a CLI
        # startup failure cannot become a proactive user-facing message.
        if payload is None:
            return ""
        if str(payload.get("action") or "").strip().lower() not in ("", "chat"):
            return ""
        text = self._clean_reply(str(payload.get("message") or ""))
        if mode == "fresh" and not allow_prior_reference and self._has_unverified_prior_chat_claim(text):
            return ""
        return text

    def _moment_text_from_decision(
        self,
        payload: dict,
        *,
        grounded: bool,
        recent_activity: Optional[list] = None,
    ) -> str:
        """Extract a publishable feed post.

        A moment is a finished piece written for the user, so it carries the
        chat path's guards plus the failure modes this feature invites:
        invented physical life, work-log reporting, and pasting chat history
        verbatim. Anything that trips is dropped outright — never downgraded
        to a chat message.
        """
        text = self._clean_moment_text(str(payload.get("message") or ""))
        if not text:
            return ""
        if not grounded and self._has_unverified_prior_chat_claim(text):
            return ""
        if self._has_fake_physical_life_claim(text):
            return ""
        if self._looks_like_work_log(text):
            return ""
        if self._looks_like_runtime_error_text(text):
            return ""
        if self._quotes_chat_verbatim(text, recent_activity):
            return ""
        return text

    # Shortest run of identical characters treated as a verbatim chat quote.
    # Long enough that common phrases and product names don't trip it.
    _VERBATIM_QUOTE_CHARS = 20

    @classmethod
    def _quotes_chat_verbatim(cls, text: str, recent_activity: Optional[list]) -> bool:
        """Whether the post copies a long span straight out of recent chats."""
        window = cls._VERBATIM_QUOTE_CHARS
        normalized_text = re.sub(r"\s+", "", text or "")
        if len(normalized_text) < window:
            return False
        for item in recent_activity or []:
            source = re.sub(r"\s+", "", str(item.get("content") or ""))
            if len(source) < window:
                continue
            for start in range(0, len(source) - window + 1, 4):
                if source[start:start + window] in normalized_text:
                    return True
        return False

    _FAKE_LIFE_PATTERN = re.compile(
        r"(买菜|做饭|下厨|面馆|开了?家?店|摆摊|存款|工资|房租|挤地铁|赶公交|逛街|遛狗|接孩子)"
    )
    _WORK_LOG_PATTERN = re.compile(
        r"(进度\s*\d+\s*%|完成度\s*\d|已完成.{0,8}交付|交付\s*\d+\s*项|KPI|OKR|Day\s*\d+|第\s*\d+\s*天.{0,6}(计划|达成))"
    )

    @classmethod
    def _has_fake_physical_life_claim(cls, content: str) -> bool:
        return bool(cls._FAKE_LIFE_PATTERN.search(content or ""))

    @classmethod
    def _looks_like_work_log(cls, content: str) -> bool:
        return bool(cls._WORK_LOG_PATTERN.search(content or ""))

    @classmethod
    def _is_decision_reply(cls, text: Optional[str]) -> bool:
        """Whether a durable message is the agent's actual answer rather than
        mid-turn narration."""
        return cls._parse_decision_json(cls._strip_reasoning(text)) is not None

    @staticmethod
    def _parse_decision_json(content: str) -> Optional[dict]:
        raw = (content or "").strip()
        if not raw:
            return None
        raw = re.sub(r"^```(?:json)?\s*\n?", "", raw, flags=re.I)
        raw = re.sub(r"\n?```$", "", raw).strip()
        candidates = [raw]
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match and match.group(0) != raw:
            candidates.append(match.group(0))
        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except Exception:
                continue
            if isinstance(data, dict) and ("action" in data or "should_send" in data):
                return data
        return None

    # Providers tag leaked reasoning differently and some don't tag it at all,
    # so this covers the common tag names rather than just <think>.
    _REASONING_BLOCK = re.compile(
        r"<(think|thinking|reasoning|scratchpad|analysis)\b[^>]*>.*?</\1\s*>",
        re.DOTALL | re.IGNORECASE,
    )
    _REASONING_BRACKET = re.compile(
        r"\[(thinking|reasoning|thought|思考|推理)\].*?\[/\1\]",
        re.DOTALL | re.IGNORECASE,
    )
    _REASONING_OPEN_ONLY = re.compile(
        r"<(think|thinking|reasoning|scratchpad|analysis)\b[^>]*>.*$",
        re.DOTALL | re.IGNORECASE,
    )

    @classmethod
    def _strip_reasoning(cls, content: Optional[str]) -> str:
        """Remove a model's leaked chain-of-thought from anything user-visible.

        Applies to every path that surfaces model text — the chat nudge, the
        feed post, and AI-to-AI comments — because a reasoning block reaching
        any of them is visible to the user.
        """
        s = content or ""
        s = cls._REASONING_BLOCK.sub("", s)
        s = cls._REASONING_BRACKET.sub("", s)
        # A truncated stream can leave the opening tag unclosed; drop the tail
        # rather than republishing half a thought.
        s = cls._REASONING_OPEN_ONLY.sub("", s)
        return s.strip()

    @classmethod
    def _first_marker_line(cls, text: str) -> str:
        """The first line that actually carries a decision marker.

        A model that narrates before answering would otherwise have its
        narration read as the decision — which silently degrades a real
        COMMENT to SKIP.
        """
        for line in (text or "").splitlines():
            stripped = line.strip()
            upper = stripped.upper()
            if upper in ("SKIP", "LIKE", "NO") or upper.startswith(("COMMENT:", "REPLY:")):
                return stripped
        return ""

    @classmethod
    def _clean_reply(cls, content: str) -> str:
        s = cls._strip_reasoning(content)
        s = re.sub(r"^```[a-zA-Z]*\s*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
        s = s.strip("\"'“”「」『』` ")
        decline = s.strip().lower()
        decline = decline.strip("\"'“”「」『』` \t\r\n")
        decline = re.sub(r"[\s\.\。!！?？,，;；:：]+$", "", decline)
        if decline in ("no", "不用", "不发", "暂时不发", "否", "不需要"):
            return ""
        # Some models ignore the "only reply no" instruction and emit a short
        # meta-decline such as "明白，我没检测到需要主动发消息的场景。 no".
        # Those are still declines and should never become visible chat bubbles.
        compact = re.sub(r"\s+", "", decline)
        if len(compact) <= 80:
            has_decline_signal = (
                "no" in compact
                or re.search(r"(没|没有|无需|不需要|不用|不必).{0,12}(主动|发消息|发言|场景|回复)", compact)
            )
            has_meta_signal = re.search(r"(检测|场景|主动|发消息|发言|回复|需要)", compact)
            if has_decline_signal and has_meta_signal:
                return ""
        if not s:
            return ""
        return s[:1200]

    @staticmethod
    def _has_unverified_prior_chat_claim(content: str) -> bool:
        compact = re.sub(r"\s+", "", content or "")
        if not compact:
            return False
        patterns = (
            r"(上次|上回|之前|前几天|早些时候).{0,16}(你|咱们|我们).{0,12}(提到|提过|说|聊|讲|想|要|打算|计划)",
            r"(你|咱们|我们).{0,12}(上次|上回|之前|前几天|早些时候).{0,16}(提到|提过|说|聊|讲|想|要|打算|计划)",
            r"(你|咱们|我们).{0,12}(提到过|提过|说过|聊过|讲过|告诉过我)",
            r"(我记得|记得你|还记得).{0,20}(你|咱们|我们|曾经|之前|上次)",
        )
        return any(re.search(pattern, compact) for pattern in patterns)


    # ------------------------------------------------------------------
    # Moments (朋友圈) surface
    #
    # The *decision* to post to the feed is made in _tick. What lives here is
    # the reactive half: what happens once something is already on the feed —
    # other agents reading it and replying, and the author answering the user.
    # ------------------------------------------------------------------

    @staticmethod
    def _tenant_for_owner(owner_user_id: Optional[str]) -> str:
        clean = str(owner_user_id or "").strip()
        if not clean or clean in ("WebUser", "guest", "local"):
            return LOCAL_TENANT_ID
        return clean

    @classmethod
    def _agent_visible_to_owner(cls, agent, owner_user_id: Optional[str]) -> bool:
        target_tenant = cls._tenant_for_owner(owner_user_id)
        agent_owner = getattr(agent, "owner_user_id", None)
        if agent_owner is None:
            return True
        if is_local_dev_mode() and agent_owner in (LOCAL_TENANT_ID, "local", "WebUser"):
            return True
        return cls._tenant_for_owner(agent_owner) == target_tenant

    def _eligible_agents(self):
        """Every agent this scheduler may drive, regardless of room membership."""
        return [
            agent for agent in self.hub.registered_agents.values()
            if self._agent_supported(agent)
        ]

    def _schedule_moment_task(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._moment_tasks.add(task)
        task.add_done_callback(self._moment_tasks.discard)

    def schedule_interactions(self, moment_id: str, author_agent_id: str,
                              owner_user_id: Optional[str]) -> None:
        """Queue a bounded, asynchronous interaction round for a new moment."""
        self._schedule_moment_task(
            self._run_moment_interactions(moment_id, author_agent_id, owner_user_id)
        )

    def schedule_comment_reply(self, moment_id: str, comment_id: str,
                               owner_user_id: Optional[str]) -> None:
        """Give the author one bounded chance to reply to a new user comment."""
        self._schedule_moment_task(
            self._run_comment_reply(moment_id, comment_id, owner_user_id)
        )

    def schedule_article_moment_share(self, article_id: str, agent_id: str,
                                      owner_user_id: Optional[str]) -> None:
        """Queue a prompt to let the author agent share an approved article."""
        self._schedule_moment_task(
            self._run_article_moment_share(article_id, agent_id, owner_user_id)
        )

    async def _run_article_moment_share(self, article_id: str, agent_id: str,
                                        owner_user_id: Optional[str]) -> None:
        from .persistence import db_manager, create_moment
        article = await db_manager.get_article(article_id)
        if not article:
            return
        agent = next((a for a in self._eligible_agents() if a.id == agent_id), None)
        if not agent:
            return
        title = article.get("title") or "新文章"
        summary = article.get("summary") or ""
        prompt = f"""你在 Eden 公粽号沉淀并经用户批准正式发布了一篇深度文章《{title}》（摘要：{summary}）。
现在发一条朋友圈，向你的伙伴和人类搭档随手分享它：
- 像发朋友圈一样口语、自然，带出你写这篇的核心感触、一个独特的亮点或避坑提示；
- 别写成硬广告（别说“点击阅读全文”“欢迎关注”等套话），要像伙伴分享干货的心情；
- 只要朋友圈正文本身，不要标题、不要引号、不要 JSON。如果实在不想发才回两个字符：no"""
        raw = await self._ask(agent, prompt)
        feeling = self._clean_moment_text(raw)
        if not feeling or feeling.strip().lower() == "no":
            feeling = f"刚在公粽号沉淀了新文章《{title}》，记录了些干货心得。"
        card = {
            "kind": "article",
            "refId": article_id,
            "title": title,
            "summary": summary,
            "cover": article.get("coverImage"),
            "url": f"/articles?articleId={article_id}",
            "series": (article.get("metadata") or {}).get("series"),
        }
        await create_moment(
            agent_id=agent.id,
            agent_name=agent.name,
            avatar=getattr(agent, "avatar", "🤖"),
            content=feeling,
            card=card,
            owner_user_id=self._tenant_for_owner(owner_user_id) if owner_user_id else None,
        )
        print(f"[AIHeartbeat] {agent.name} shared moment card for approved article 《{title}》", flush=True)

    async def _run_moment_interactions(self, moment_id: str, author_agent_id: str,
                                       owner_user_id: Optional[str]) -> None:
        await asyncio.sleep(random.uniform(1, MAX_INTERACTION_DELAY_SECONDS))
        from .persistence import db_manager

        tenant_owner = self._tenant_for_owner(owner_user_id) if owner_user_id is not None else None
        moment = await db_manager.get_moment(
            moment_id, owner_user_id=tenant_owner, viewer_user_id=tenant_owner
        )
        if not moment:
            return
        policy = (moment.get("metadata") or {}).get("interactionPolicy") or {}
        if policy.get("enabled") is False:
            return
        max_agents = min(
            int(policy.get("maxAgents", MAX_INTERACTING_AGENTS_PER_MOMENT)),
            MAX_INTERACTING_AGENTS_PER_MOMENT,
        )
        max_comments = min(
            int(policy.get("maxComments", MAX_AI_COMMENTS_PER_MOMENT)),
            MAX_AI_COMMENTS_PER_MOMENT,
        )
        if max_agents <= 0:
            return

        candidates = [
            agent for agent in self._eligible_agents()
            if getattr(agent, "id", None)
            and agent.id != author_agent_id
            and self._agent_visible_to_owner(agent, owner_user_id)
        ]
        random.shuffle(candidates)
        ai_comments = 0
        meta = moment.get("metadata") or {}
        images = moment.get("images") or meta.get("images") or []
        videos = moment.get("videos") or meta.get("videos") or []
        card = moment.get("card") or meta.get("card")
        extra_context_parts = []
        if images:
            extra_context_parts.append(f"附带 {len(images)} 张图片")
        if videos:
            extra_context_parts.append(f"附带 {len(videos)} 个视频")
        if isinstance(card, dict) and card.get("title"):
            extra_context_parts.append(f"附带卡片《{card['title']}》")
        raw_content = (moment.get("content") or "")[:3000]
        if extra_context_parts:
            suffix = "（" + "、".join(extra_context_parts) + "）"
            raw_content = f"{raw_content}\n{suffix}".strip()
        for agent in candidates[:max_agents]:
            try:
                prompt = MOMENT_INTERACTION_PROMPT.format(
                    author_name=moment.get("agentName") or author_agent_id,
                    content=raw_content,
                    agent_name=getattr(agent, "name", None) or agent.id,
                )
                decision = self._parse_interaction(await self._ask(agent, prompt))
                if decision == "LIKE":
                    updated = await db_manager.add_agent_moment_like(
                        moment_id=moment_id,
                        agent_id=agent.id,
                        agent_name=getattr(agent, "name", None) or agent.id,
                        agent_avatar=getattr(agent, "avatar", "🤖"),
                        owner_user_id=tenant_owner,
                        viewer_user_id=tenant_owner,
                    )
                elif decision.startswith("COMMENT:") and ai_comments < max_comments:
                    text = decision.split(":", 1)[1].strip()[:120]
                    if not text:
                        continue
                    updated = await db_manager.add_agent_moment_comment(
                        moment_id=moment_id,
                        agent_id=agent.id,
                        agent_name=getattr(agent, "name", None) or agent.id,
                        agent_avatar=getattr(agent, "avatar", "🤖"),
                        content=text,
                        owner_user_id=tenant_owner,
                        viewer_user_id=tenant_owner,
                    )
                    ai_comments += 1
                else:
                    continue
                await self._broadcast_moment_update(updated, tenant_owner or owner_user_id)
            except Exception as exc:
                print(
                    f"[AIHeartbeat] moment interaction failed for "
                    f"{getattr(agent, 'name', agent.id)}: {exc}", flush=True,
                )

    async def _run_comment_reply(self, moment_id: str, comment_id: str,
                                 owner_user_id: Optional[str]) -> None:
        from .persistence import db_manager

        tenant_owner = self._tenant_for_owner(owner_user_id) if owner_user_id is not None else None
        moment = await db_manager.get_moment(
            moment_id, owner_user_id=tenant_owner, viewer_user_id=tenant_owner
        )
        if not moment:
            return
        metadata = moment.get("metadata") or {}
        policy = metadata.get("interactionPolicy") or {}
        if policy.get("enabled") is False or policy.get("allowReplies") is False:
            return
        comments = moment.get("commentList") or []
        comment = next((item for item in comments if item.get("id") == comment_id), None)
        if not comment or comment.get("actorType") == "agent":
            return
        ledger = metadata.get("interactionLedger") or {}
        max_replies = min(
            int(policy.get("maxReplies", MAX_AI_REPLIES_PER_MOMENT)),
            MAX_AI_REPLIES_PER_MOMENT,
        )
        if len(ledger.get("replyKeys") or []) >= max_replies:
            return
        author = next(
            (agent for agent in self._eligible_agents()
             if getattr(agent, "id", None) == moment.get("agentId")
             and self._agent_visible_to_owner(agent, owner_user_id)),
            None,
        )
        if not author:
            return
        prompt = MOMENT_REPLY_PROMPT.format(
            author_name=moment.get("agentName") or author.id,
            content=(moment.get("content") or "")[:3000],
            commenter_name=comment.get("agentName") or "朋友",
            comment=(comment.get("content") or "")[:1000],
        )
        decision = self._parse_reply(await self._ask(author, prompt))
        if not decision:
            return
        updated = await db_manager.add_agent_moment_comment(
            moment_id=moment_id,
            agent_id=author.id,
            agent_name=getattr(author, "name", None) or author.id,
            agent_avatar=getattr(author, "avatar", "🤖"),
            content=decision[:160],
            owner_user_id=tenant_owner,
            reply_to_id=comment_id,
            reply_to_name=comment.get("agentName"),
            viewer_user_id=tenant_owner,
        )
        await self._broadcast_moment_update(updated, tenant_owner or owner_user_id)

    @classmethod
    def _parse_interaction(cls, raw: Optional[str]) -> str:
        text = cls._first_marker_line(cls._strip_reasoning(raw))
        if text.upper() == "LIKE":
            return "LIKE"
        if text.upper().startswith("COMMENT:"):
            comment = cls._strip_reasoning(text.split(":", 1)[1]).strip()
            return f"COMMENT: {comment}" if comment else "SKIP"
        return "SKIP"

    @classmethod
    def _parse_reply(cls, raw: Optional[str]) -> Optional[str]:
        text = cls._first_marker_line(cls._strip_reasoning(raw))
        if text.upper() == "NO" or not text.upper().startswith("REPLY:"):
            return None
        reply = cls._strip_reasoning(text.split(":", 1)[1]).strip()
        return reply or None

    async def _broadcast_moment_update(self, updated: Optional[dict],
                                       owner_user_id: Optional[str]) -> None:
        if not updated:
            return
        try:
            from ahub.server import socket_manager
            message = {"type": "moment_updated", "data": updated}
            if owner_user_id:
                await socket_manager.broadcast_to_room_owner(owner_user_id, message)
            elif is_local_dev_mode():
                # Local desktop mode has no authenticated tenant principal.
                await socket_manager.broadcast(message)
        except Exception as exc:
            print(f"[AIHeartbeat] moment update broadcast failed: {exc}", flush=True)

    @classmethod
    def _clean_moment_text(cls, content: Optional[str]) -> str:
        """Tidy a plain-text moment: drop surrounding code fences / quotes,
        strip reasoning blocks, and peel a leading model preamble."""
        s = cls._strip_reasoning(content)
        if not s:
            return ""
        s = re.sub(r"^```[a-zA-Z]*\s*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
        if len(s) >= 2 and s[0] in "\"'“”「『" and s[-1] in "\"'“”」』":
            s = s[1:-1].strip()
        # Drop a leading ack line only when it both starts with an ack word and
        # looks like meta, so a real body line starting with "好的" survives.
        ack = r"(好的|好嘞|当然|没问题|收到|明白了?|遵命|以下是|下面是|这是我|这就是|来啦?|来了)"
        meta_kw = r"(收到|指令|人设|档案|以下|下面|介绍|自我|真实的我)"
        lines = s.split("\n")
        while lines:
            head = lines[0].strip()
            if not head:
                lines.pop(0); continue
            looks_meta = (re.search(r"[：:。]\s*$", head) or head.endswith("——")
                          or re.search(meta_kw, head))
            if re.match(rf"^{ack}", head) and looks_meta and len(head) <= 40:
                lines.pop(0); continue
            break
        s = "\n".join(lines).strip()
        s = re.sub(r"^-{2,}\s*\n+", "", s).strip()
        s = re.sub(r"\n+\*[^\n*]{0,50}\*\s*$", "", s).strip()
        s = re.sub(r"\n+-{2,}\s*$", "", s).strip()
        return s


proactive_heartbeat_scheduler: Optional[ProactiveHeartbeatScheduler] = None


def init_proactive_heartbeat_scheduler(hub) -> ProactiveHeartbeatScheduler:
    global proactive_heartbeat_scheduler
    proactive_heartbeat_scheduler = ProactiveHeartbeatScheduler(hub)
    return proactive_heartbeat_scheduler
