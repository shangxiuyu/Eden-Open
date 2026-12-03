"""Bundled public Skill store catalog.

The catalog intentionally distinguishes verified repository URLs from search
leads so the UI does not present an unverified result as installable.
"""

from __future__ import annotations

import re
from typing import Any

import httpx


def _search_url(slug: str) -> str:
    return f"https://github.com/search?q={slug}&type=repositories"


FEATURED_SKILLS: list[dict[str, Any]] = [
    {
        "id": "guizang-ppt-skill",
        "name": "归藏双风格 HTML 幻灯片",
        "slug": "guizang-ppt-skill",
        "description": "生成归藏双风格 HTML 幻灯片。",
        "repositoryUrl": "https://github.com/op7418/guizang-ppt-skill",
        "urlStatus": "verified",
        "tags": ["slides", "html", "design"],
    },
    {
        "id": "taste-skill",
        "name": "Taste Skill 高审美前端设计",
        "slug": "taste-skill",
        "description": "面向高审美前端设计与界面品味判断。",
        "repositoryUrl": "https://github.com/Leonxlnx/taste-skill",
        "urlStatus": "verified",
        "tags": ["frontend", "design", "ui"],
    },
    {
        "id": "stop-slop",
        "name": "Stop Slop 去除 AI 写作味",
        "slug": "stop-slop",
        "description": "识别并减少 AI 写作中的模板感和空泛表达。",
        "repositoryUrl": "https://github.com/hardikpandya/stop-slop",
        "urlStatus": "verified",
        "tags": ["writing", "editing"],
    },
    {
        "id": "khazix-skills",
        "name": "完成日常调研、磁盘清理与写作",
        "slug": "khazix-skills",
        "description": "覆盖日常调研、磁盘清理和写作流程。",
        "repositoryUrl": "https://github.com/KKKKhazix/khazix-skills",
        "urlStatus": "verified",
        "tags": ["research", "productivity", "writing"],
    },
    {
        "id": "ian-xiaohei-illustrations",
        "name": "Ian 小黑插画系统",
        "slug": "ian-xiaohei-illustrations",
        "description": "生成 Ian 小黑风格插画系统素材。",
        "repositoryUrl": "https://github.com/helloianneo/ian-xiaohei-illustrations",
        "urlStatus": "verified",
        "tags": ["illustration", "assets"],
    },
    {
        "id": "baoyu-skills",
        "name": "制作小红书图卡和信息图",
        "slug": "baoyu-skills",
        "description": "制作小红书图卡、信息图和社交媒体视觉内容。",
        "repositoryUrl": "https://github.com/jimliu/baoyu-skills",
        "urlStatus": "verified",
        "tags": ["social", "cards", "infographic"],
    },
    {
        "id": "dontbesilent-dbskill",
        "name": "dontbesilent 商业诊断工具箱",
        "slug": "dontbesilent-dbskill",
        "description": "商业诊断与问题分析工具箱。",
        "repositoryUrl": "https://github.com/dontbesilent2025/dbskill",
        "urlStatus": "verified",
        "tags": ["business", "strategy"],
    },
    {
        "id": "frontend-slides",
        "name": "Frontend Slides 高质感 HTML 幻灯片",
        "slug": "frontend-slides",
        "description": "生成高质感前端 HTML 幻灯片。",
        "repositoryUrl": "https://github.com/zarazhangrui/frontend-slides",
        "urlStatus": "verified",
        "tags": ["slides", "frontend", "html"],
    },
    {
        "id": "vibe-resume-skill",
        "name": "AI 简历助手",
        "slug": "vibe-resume-skill",
        "description": "辅助简历撰写、优化和求职材料整理。",
        "repositoryUrl": "https://github.com/KevinYoung-Kw/vibe-resume-skill",
        "urlStatus": "verified",
        "tags": ["resume", "career"],
    },
    {
        "id": "marketingskills",
        "name": "用AI自动化CRO、SEO与邮件营销",
        "slug": "marketingskills",
        "description": "自动化 CRO、SEO 与邮件营销任务。",
        "repositoryUrl": "https://github.com/coreyhaines31/marketingskills",
        "urlStatus": "verified",
        "tags": ["marketing", "seo", "email"],
    },
    {
        "id": "pm-skills",
        "name": "完成产品决策与管理工作流",
        "slug": "pm-skills",
        "description": "支持产品决策、需求分析和管理工作流。",
        "repositoryUrl": "https://github.com/product-on-purpose/pm-skills",
        "urlStatus": "verified",
        "tags": ["product", "pm"],
    },
    {
        "id": "last30days",
        "name": "Last 30 Days 跨平台近期研究",
        "slug": "last30days",
        "description": "跨平台收集最近 30 天的研究与动态。",
        "repositoryUrl": "https://github.com/mvanhorn/last30days-skill",
        "urlStatus": "verified",
        "tags": ["research", "monitoring"],
    },
    {
        "id": "academic-research-skills",
        "name": "完成学术研究全流程",
        "slug": "academic-research-skills",
        "description": "覆盖学术研究、文献整理和论文写作流程。",
        "repositoryUrl": "https://github.com/Imbad0202/academic-research-skills",
        "urlStatus": "verified",
        "tags": ["academic", "research"],
    },
    {
        "id": "career-ops",
        "name": "CareerOps：AI 驱动的智能求职",
        "slug": "career-ops",
        "description": "面向求职流程、投递策略和职业运营。",
        "repositoryUrl": "https://github.com/santifer/career-ops",
        "urlStatus": "verified",
        "tags": ["career", "jobs"],
    },
    {
        "id": "obsidian-skills",
        "name": "用AI管理Obsidian笔记和画布",
        "slug": "obsidian-skills",
        "description": "管理 Obsidian 笔记、知识库和画布。",
        "repositoryUrl": "https://github.com/kepano/obsidian-skills",
        "urlStatus": "verified",
        "tags": ["obsidian", "notes"],
    },
    {
        "id": "guizang-social-card-skill",
        "name": "归藏社交媒体卡片",
        "slug": "guizang-social-card-skill",
        "description": "生成归藏风格社交媒体卡片。",
        "repositoryUrl": "https://github.com/op7418/guizang-social-card-skill",
        "urlStatus": "verified",
        "tags": ["social", "cards", "design"],
    },
    {
        "id": "follow-builders",
        "name": "Follow Builders AI 创作者动态",
        "slug": "follow-builders",
        "description": "跟踪 AI 创作者和 builders 的近期动态。",
        "repositoryUrl": "https://github.com/zarazhangrui/follow-builders",
        "urlStatus": "verified",
        "tags": ["research", "creators"],
    },
    {
        "id": "mattpocock-skills",
        "name": "用AI提升代码质量与架构设计",
        "slug": "mattpocock-skills",
        "description": "辅助代码质量、TypeScript 和架构设计工作。",
        "repositoryUrl": "https://github.com/mattpocock/skills",
        "urlStatus": "verified",
        "tags": ["code", "architecture"],
    },
    {
        "id": "enterprise-company-research-agent",
        "name": "企业调研与供应商尽调",
        "slug": "enterprise-company-research-agent",
        "description": "完成企业调研、供应商背景核查和尽调。",
        "repositoryUrl": "https://github.com/alirezarezvani/claude-skills",
        "urlStatus": "verified",
        "tags": ["enterprise", "due-diligence"],
    },
    {
        "id": "agent-skills",
        "name": "用Google工程实践构建生产级软件",
        "slug": "agent-skills",
        "description": "将工程实践转化为生产级软件开发流程。",
        "repositoryUrl": "https://github.com/addyosmani/agent-skills",
        "urlStatus": "verified",
        "tags": ["engineering", "software"],
    },
    {
        "id": "gingiris-skills",
        "name": "规划产品增长、SEO与用户调研",
        "slug": "gingiris-skills",
        "description": "支持增长规划、SEO 和用户研究。",
        "repositoryUrl": "https://github.com/Gingiris-1031/gingiris-skills",
        "urlStatus": "verified",
        "tags": ["growth", "seo", "research"],
    },
    {
        "id": "open-design",
        "name": "用开源设计引擎导出HTML/PDF/MP4",
        "slug": "open-design",
        "description": "基于开源设计引擎导出 HTML、PDF 和 MP4。",
        "repositoryUrl": "https://github.com/nexu-io/open-design",
        "urlStatus": "verified",
        "tags": ["design", "export"],
    },
    {
        "id": "qiaomu-website-develop",
        "name": "乔木网站开发自动化部署",
        "slug": "qiaomu-website-develop",
        "description": "自动化网站开发、构建和部署流程。",
        "repositoryUrl": "https://github.com/joeseesun/qiaomu-website-develop",
        "urlStatus": "verified",
        "tags": ["web", "deployment"],
    },
    {
        "id": "devils-advocate-skill",
        "name": "魔鬼代言人：AI 批判性思维辅助",
        "slug": "devils-advocate-skill",
        "description": "以反方视角辅助批判性思考和决策审视。",
        "repositoryUrl": "https://github.com/orange2ai/devils-advocate-skill",
        "urlStatus": "verified",
        "tags": ["thinking", "critique"],
    },
    {
        "id": "gbro-cover-design",
        "name": "GBro 封面设计助手",
        "slug": "gbro-cover-design",
        "description": "辅助生成封面设计方案和视觉稿。",
        "repositoryUrl": "https://github.com/pyang5166/gbro-cover-design",
        "urlStatus": "verified",
        "tags": ["cover", "design"],
    },
    {
        "id": "qiaomu-ai-prd",
        "name": "乔木 AI 产品需求文档生成器",
        "slug": "qiaomu-ai-prd",
        "description": "生成和完善产品需求文档。",
        "repositoryUrl": "https://github.com/joeseesun/qiaomu-ai-prd",
        "urlStatus": "verified",
        "tags": ["prd", "product"],
    },
    {
        "id": "bloom",
        "name": "获得一对一AI辅导",
        "slug": "bloom",
        "description": "提供一对一 AI 辅导和学习支持。",
        "repositoryUrl": "https://github.com/Li-Evan/Bloom",
        "urlStatus": "verified",
        "tags": ["coaching", "learning"],
    },
    {
        "id": "data-analytics-skills",
        "name": "完成数据分析全流程",
        "slug": "data-analytics-skills",
        "description": "覆盖数据分析、洞察提炼和报告生成。",
        "repositoryUrl": "https://github.com/nimrodfisher/data-analytics-skills",
        "urlStatus": "verified",
        "tags": ["data", "analytics"],
    },
    {
        "id": "n8n-io-skills",
        "name": "用AI构建和调试n8n工作流",
        "slug": "n8n-io-skills",
        "description": "构建、诊断和调试 n8n 自动化工作流。",
        "repositoryUrl": "https://github.com/czlonkowski/n8n-skills",
        "urlStatus": "verified",
        "tags": ["automation", "n8n"],
    },
    {
        "id": "qiaomu-design",
        "name": "乔木设计：偏执型 AI 设计顾问",
        "slug": "qiaomu-design",
        "description": "以严苛设计顾问视角审视并改进设计。",
        "repositoryUrl": "https://github.com/joeseesun/qiaomu-design",
        "urlStatus": "verified",
        "tags": ["design", "review"],
    },
    {
        "id": "esther-design-system",
        "name": "不二个人IP设计系统",
        "slug": "esther-design-system",
        "description": "面向个人 IP 的设计系统与视觉表达。",
        "repositoryUrl": "https://github.com/esthersjw/esther-design-system",
        "urlStatus": "verified",
        "tags": ["personal-brand", "design-system"],
    },
    {
        "id": "ecommerce-skills",
        "name": "用AI自动化电商产品与营销运营",
        "slug": "ecommerce-skills",
        "description": "自动化电商产品运营、营销和内容工作流。",
        "repositoryUrl": "https://github.com/nexscope-ai/eCommerce-Skills",
        "urlStatus": "verified",
        "tags": ["ecommerce", "marketing"],
    },
    {
        "id": "agent-reach",
        "name": "Agent Reach 全网内容检索",
        "slug": "agent-reach",
        "description": "让 AI Agent 搜索和读取社交媒体、视频与开源社区内容。",
        "repositoryUrl": "https://github.com/Panniantong/Agent-Reach",
        "urlStatus": "verified",
        "tags": ["research", "search", "social"],
    },
]


# GitHub detail fetching for store skill detail modal.
GITHUB_API_BASE = "https://api.github.com/repos"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"
GITHUB_HTML_BASE = "https://github.com"
OPENGRAPH_BASE = "https://opengraph.githubassets.com"

import asyncio
import json
import os
import time
from pathlib import Path

_CACHE_DIR = Path.home() / ".ahub" / "cache"
_CACHE_FILE = _CACHE_DIR / "skill_store_details.json"
_STORE_DETAIL_CACHE: dict[str, dict[str, Any]] = {}
_STORE_CACHE_TTL = 86400 * 7  # 7 days TTL


def _load_disk_cache():
    global _STORE_DETAIL_CACHE
    try:
        if _CACHE_FILE.is_file():
            with open(_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    _STORE_DETAIL_CACHE = data
    except Exception:
        pass


def _save_disk_cache():
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_STORE_DETAIL_CACHE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


_load_disk_cache()


def _parse_github_repo(repository_url: str) -> tuple[str, str] | None:
    """Extract owner/repo from a GitHub URL."""
    match = re.search(r"github\.com/([^/]+)/([^/]+)", repository_url or "")
    if not match:
        return None
    owner = match.group(1)
    repo = match.group(2).split("/")[0].split(".git")[0]
    return owner, repo


def _raw_url(owner: str, repo: str, branch: str, path: str) -> str:
    return f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{path}"


def _resolve_relative_urls(markdown: str, owner: str, repo: str, branch: str) -> str:
    """Turn relative image paths in GitHub markdown into absolute raw URLs."""
    def replace(match):
        alt = match.group(1)
        url = match.group(2).strip()
        if url.startswith("http://") or url.startswith("https://") or url.startswith("data:"):
            return match.group(0)
        clean_path = url.lstrip("./").lstrip("/")
        abs_url = f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{clean_path}"
        return f"![{alt}]({abs_url})"
    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", replace, markdown)


def _extract_markdown_images(markdown: str, owner: str, repo: str, branch: str) -> list[str]:
    """Return absolute image URLs referenced in markdown."""
    urls: list[str] = []
    for match in re.finditer(r"!\[([^\]]*)\]\(([^)]+)\)", markdown):
        url = match.group(2).strip()
        if url.startswith("http://") or url.startswith("https://"):
            urls.append(url)
        elif not url.startswith("data:"):
            clean_path = url.lstrip("./").lstrip("/")
            urls.append(f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{clean_path}")
    return urls


def _parse_meta(html: str, prop: str) -> str | None:
    """Read a <meta property=\"...\"> content value from HTML."""
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{re.escape(prop)}["\']',
    ]
    for pattern in patterns:
        m = re.search(pattern, html)
        if m:
            return m.group(1)
    return None


async def fetch_store_skill_detail(repository_url: str, force_refresh: bool = False) -> dict[str, Any]:
    """Fetch metadata and README/SKILL.md from a GitHub repository with caching and concurrent requests."""
    parsed = _parse_github_repo(repository_url)
    if not parsed:
        return {"error": "无法解析 GitHub 仓库地址", "repositoryUrl": repository_url}
    owner, repo = parsed
    cache_key = f"{owner}/{repo}".lower()

    cached_entry = _STORE_DETAIL_CACHE.get(cache_key)
    now = time.time()
    if not force_refresh and cached_entry:
        cached_at = cached_entry.get("_cached_at", 0)
        if (now - cached_at < _STORE_CACHE_TTL) and (cached_entry.get("readme") or cached_entry.get("skillMd") or cached_entry.get("description")):
            res = dict(cached_entry)
            res.pop("_cached_at", None)
            return res

    result: dict[str, Any] = {
        "repositoryUrl": repository_url,
        "owner": owner,
        "repo": repo,
        "stars": None,
        "language": None,
        "topics": [],
        "ownerAvatar": None,
        "heroImage": None,
        "readme": None,
        "skillMd": None,
        "images": [],
        "error": None,
    }

    async with httpx.AsyncClient(trust_env=True, timeout=12.0, follow_redirects=True) as client:
        tasks = [
            client.get(f"{GITHUB_API_BASE}/{owner}/{repo}"),
            client.get(f"{GITHUB_HTML_BASE}/{owner}/{repo}", headers={"Accept": "text/html"}),
            client.get(_raw_url(owner, repo, "main", "SKILL.md")),
            client.get(_raw_url(owner, repo, "main", "README.md")),
            client.get(_raw_url(owner, repo, "master", "SKILL.md")),
            client.get(_raw_url(owner, repo, "master", "README.md")),
        ]
        responses = await asyncio.gather(*tasks, return_exceptions=True)
        api_resp, html_resp, raw_main_skill, raw_main_readme, raw_master_skill, raw_master_readme = responses

        api_error = None
        if isinstance(api_resp, httpx.Response) and api_resp.status_code == 200:
            try:
                data = api_resp.json()
                result["stars"] = data.get("stargazers_count")
                result["language"] = data.get("language")
                result["topics"] = data.get("topics") or []
                result["description"] = data.get("description") or ""
                owner_data = data.get("owner") or {}
                result["ownerAvatar"] = owner_data.get("avatar_url")
                result["heroImage"] = f"{OPENGRAPH_BASE}/1/{owner}/{repo}"
            except Exception as e:
                result["error"] = f"解析 GitHub API 响应失败: {str(e)}"
        elif isinstance(api_resp, httpx.Response):
            if api_resp.status_code == 403:
                api_error = "GitHub API 受限（未认证时每小时 60 次），未获取到仓库元数据。"
            elif api_resp.status_code == 404:
                api_error = "仓库不存在或已删除。"
            else:
                api_error = f"GitHub API 返回 {api_resp.status_code}，未获取到仓库元数据。"

        if isinstance(html_resp, httpx.Response) and html_resp.status_code == 200:
            html = html_resp.text
            og_image = _parse_meta(html, "og:image")
            og_description = _parse_meta(html, "og:description")
            if og_image and not result.get("heroImage"):
                result["heroImage"] = og_image
            if og_description and not result.get("description"):
                result["description"] = og_description

        # Check raw skill / readme files
        for resp, branch, key in [
            (raw_main_skill, "main", "skillMd"),
            (raw_master_skill, "master", "skillMd"),
            (raw_main_readme, "main", "readme"),
            (raw_master_readme, "master", "readme"),
        ]:
            if isinstance(resp, httpx.Response) and resp.status_code == 200 and not result.get(key):
                text = resp.text
                result[key] = _resolve_relative_urls(text, owner, repo, branch)
                result["images"].extend(_extract_markdown_images(text, owner, repo, branch))

    if not result["heroImage"] and result["images"]:
        result["heroImage"] = result["images"][0]

    seen: set[str] = set()
    unique_images: list[str] = []
    for img in result["images"]:
        if img not in seen:
            seen.add(img)
            unique_images.append(img)
    result["images"] = unique_images

    # Fallback to cache if network request yielded no content but cache exists
    if not result["readme"] and not result["skillMd"] and not result["description"] and not result["heroImage"]:
        if cached_entry:
            res = dict(cached_entry)
            res.pop("_cached_at", None)
            return res
        result["error"] = api_error or "未能从 GitHub 获取到详细介绍，可能是网络受限或仓库不可访问。"
    else:
        # Cache successful details
        save_entry = dict(result)
        save_entry["_cached_at"] = now
        _STORE_DETAIL_CACHE[cache_key] = save_entry
        _save_disk_cache()

    return result


def build_skill_store_catalog() -> dict[str, Any]:
    verified = sum(1 for item in FEATURED_SKILLS if item.get("urlStatus") == "verified")
    inferred = sum(1 for item in FEATURED_SKILLS if item.get("urlStatus") == "inferred")
    pending = len(FEATURED_SKILLS) - verified - inferred
    return {
        "skills": FEATURED_SKILLS,
        "total": len(FEATURED_SKILLS),
        "verified": verified,
        "inferred": inferred,
        "pending": pending,
        "source": "colaskill-featured",
    }
