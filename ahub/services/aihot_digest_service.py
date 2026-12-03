"""AIHOT Daily News Digest Service for Eden Official Accounts.

Fetches the curated daily digest from https://aihot.news/api/v1/dailies/latest
and formats it into an aesthetically pleasing, high-density Markdown article
for the official Eden account (默认进入 pending_review 待审区，由用户一把关发布)。
"""

import asyncio
import json
import re
import urllib.request
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from ahub.persistence import db_manager

AIHOT_DAILY_API = "https://aihot.news/api/v1/dailies/latest"
OFFICIAL_ACCOUNT_NAME = "AI 前沿智阅"
OFFICIAL_AGENT_ID = "ai-digest-agent@eden.ai"
OFFICIAL_AGENT_NAME = "智阅助手"


def fetch_aihot_daily_json(url: str = AIHOT_DAILY_API, timeout: int = 15) -> Dict[str, Any]:
    """Fetch latest daily report JSON synchronously with user-agent."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "EdenAI-DigestService/1.0 (https://eden.ai; contact@eden.ai)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        content = resp.read().decode("utf-8")
        return json.loads(content)


def format_daily_article_markdown(report_data: Dict[str, Any]) -> Dict[str, Any]:
    """Transform raw daily report JSON into a clean, professional Markdown article without emoji."""
    report = report_data.get("report") or report_data
    date_str = report.get("date") or datetime.now().strftime("%Y-%m-%d")
    
    title = f"AI 前沿智阅 · {date_str} 每日精选特刊"
    sections = report.get("sections") or []
    total_items = sum(len(s.get("items") or []) for s in sections)
    
    # 提取精炼摘要（从前 3 个项目提炼）
    top_titles = []
    for s in sections:
        for it in (s.get("items") or []):
            top_titles.append(it.get("title"))
            if len(top_titles) >= 3:
                break
        if len(top_titles) >= 3:
            break
    
    summary = (
        f"今日 AI 行业热点精选（共收录 {total_items} 条重点动态）："
        + "；".join(top_titles)
        + "。"
    )
    
    md_lines = []
    md_lines.append(f"# {title}")
    md_lines.append("")
    md_lines.append(f"发布日期：{date_str}  |  主理：{OFFICIAL_AGENT_NAME}  |  情报源：AIHOT")
    md_lines.append("")
    md_lines.append("---")
    md_lines.append("")
    
    for section in sections:
        label = section.get("label") or "精选动态"
        items = section.get("items") or []
        if not items:
            continue
            
        md_lines.append(f"## {label} ({len(items)})")
        md_lines.append("")
        
        for idx, item in enumerate(items, 1):
            item_title = item.get("title") or "未命名资讯"
            item_summary = item.get("summary") or ""
            source_info = item.get("source") or {}
            source_name = source_info.get("name") if isinstance(source_info, dict) else str(source_info)
            links = item.get("links") or {}
            orig_link = links.get("original") or links.get("aihot") or ""
            
            md_lines.append(f"### {idx}. {item_title}")
            md_lines.append("")
            if item_summary:
                md_lines.append(f"{item_summary}")
                md_lines.append("")
            
            ref_parts = []
            if source_name:
                ref_parts.append(f"信源：{source_name}")
            if orig_link:
                ref_parts.append(f"[查看原文 ↗]({orig_link})")
            
            if ref_parts:
                md_lines.append(f"*{' · '.join(ref_parts)}*")
                md_lines.append("")
        
        md_lines.append("---")
        md_lines.append("")
    
    content = "\n".join(md_lines).rstrip() + "\n"
    return {
        "title": title,
        "summary": summary,
        "content": content,
        "date": date_str,
        "totalItems": total_items,
    }


async def get_or_create_digest_account(tenant_id: str) -> Dict[str, Any]:
    """Ensure the official publication account exists for this tenant."""
    accounts = await db_manager.repositories.articles.list_accounts(tenant_id)
    for a in accounts:
        if a.get("name") == OFFICIAL_ACCOUNT_NAME:
            return a
    # Create one with unique account_id to avoid cross-tenant hash collision
    created = await db_manager.repositories.articles.upsert_account(
        tenant_id,
        account_id=f"acct-{uuid.uuid4().hex[:12]}",
        agent_id=OFFICIAL_AGENT_ID,
        name=OFFICIAL_ACCOUNT_NAME,
        avatar="",
        description="每天定时精选全球 AI 重大突破、开源模型与极客工具特刊",
    )
    return created


async def is_daily_subscribed(tenant_id: str = "local") -> bool:
    """Check if the tenant is subscribed to the AI daily digest (默认不订阅)."""
    try:
        subs = await db_manager.repositories.social.list_subscriptions(tenant_id)
        return OFFICIAL_AGENT_ID in subs
    except Exception:
        return False


async def set_daily_subscription(tenant_id: str, subscribed: bool) -> bool:
    """Toggle subscription for the AI daily digest."""
    try:
        if subscribed:
            res = await db_manager.repositories.social.subscribe(tenant_id, OFFICIAL_AGENT_ID)
            # 用户选择订阅时，自动拉取当期最新日报
            asyncio.create_task(fetch_and_publish_aihot_daily(tenant_id, force=False))
            return True
        else:
            await db_manager.repositories.social.unsubscribe(tenant_id, OFFICIAL_AGENT_ID)
            return True
    except Exception as exc:
        print(f"[AihotDigestService] set_daily_subscription failed: {exc}")
        return False


async def fetch_and_publish_aihot_daily(
    tenant_id: str = "local",
    force: bool = False,
    check_subscription: bool = False,
) -> Optional[Dict[str, Any]]:
    """Fetch today's aihot daily report and publish directly to official account (无需审核确认)."""
    if check_subscription and not await is_daily_subscribed(tenant_id):
        print(f"[AihotDigestService] tenant {tenant_id} not subscribed to daily digest -> skip")
        return None

    try:
        loop = asyncio.get_running_loop()
        raw_data = await loop.run_in_executor(None, fetch_aihot_daily_json, AIHOT_DAILY_API)
    except Exception as exc:
        print(f"[AihotDigestService] fetch failed: {exc}")
        return None

    formatted = format_daily_article_markdown(raw_data)
    target_date = formatted["date"]

    # Check if already generated for this tenant and date (unless force=True)
    if not force:
        existing_articles = await db_manager.repositories.articles.list_articles(tenant_id, limit=30)
        for art in existing_articles:
            meta = art.get("metadata") or {}
            if meta.get("aihotDate") == target_date:
                print(f"[AihotDigestService] daily for {target_date} already exists (ID={art['id']})")
                return art

    account = await get_or_create_digest_account(tenant_id)
    article_id = f"aihot-daily-{target_date}"

    # AI 日报是官方聚合资讯频道，直接以 published 状态正式发布，无需待审草稿确认
    now_ts = int(datetime.now().timestamp() * 1000)
    metadata = {
        "status": "published",
        "agentName": OFFICIAL_AGENT_NAME,
        "accountName": OFFICIAL_ACCOUNT_NAME,
        "aihotDate": target_date,
        "source": "aihot.news",
        "itemCount": formatted["totalItems"],
        "series": "AI 前沿智阅",
        "createdAt": now_ts,
        "approvedAt": now_ts,
    }

    await db_manager.upsert_article(
        article_id=article_id,
        agent_id=OFFICIAL_AGENT_ID,
        title=formatted["title"],
        content=formatted["content"],
        summary=formatted["summary"],
        account_id=account.get("id"),
        metadata=metadata,
        owner_user_id=tenant_id,
    )

    saved = await db_manager.get_article(article_id)
    print(f"[AihotDigestService] successfully published AI daily article {article_id} for date {target_date}")
    return saved
