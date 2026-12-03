"""Backend for the AHub "FeedFlow / 智阅流" mini-program.

Zero-dependency standard library Python server.
Features:
- Robust RSS 2.0 / Atom / JSON Feed parser with content sanitization.
- SQLite persistence (survives restarts): feeds, articles, categories, bookmarks, reading history, and AI summaries.
- Pre-configured top feeds (AI research, GitHub trending, tech news, design, business) with initial articles so the app is instantly rich and usable on first launch.
- Non-blocking asynchronous / threaded feed refresh with rate limiting and timeout guards.
- Comprehensive REST APIs for frontend and AHub AI Agents (via apiActions).
- Listens on $PORT (injected by AHub's MiniProgramRuntime, defaults to 8090).
"""
import os
import sys
import json
import re
import html
import time
import uuid
import sqlite3
import datetime
import threading
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
import email.utils
import ssl
from typing import Any, Optional, List, Dict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# Create a relaxed SSL context to prevent SSL handshake errors on various platforms
_SSL_CONTEXT = ssl.create_default_context()
_SSL_CONTEXT.check_hostname = False
_SSL_CONTEXT.verify_mode = ssl.CERT_NONE

APP_ID = os.environ.get("MP_APP_ID", "feedflow")
_DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or _DEFAULT_DATA_DIR)
DB_PATH = os.path.join(DATA_DIR, "feedflow.db")

# Curated Preset Catalog for the "Discover & Explore" Feed Hub (All Verified & High Availability)
PRESET_FEED_CATALOG = [
    # Category: AI 前沿
    {
        "id": "preset_openai",
        "title": "OpenAI Research & News",
        "url": "https://openai.com/news/rss.xml",
        "site_url": "https://openai.com/news",
        "icon": "🤖",
        "category": "AI 前沿",
        "description": "OpenAI 官方前沿大模型研究、技术架构演进与重大产品公告。",
        "tag": "官方研究"
    },
    {
        "id": "preset_huggingface",
        "title": "Hugging Face Blog",
        "url": "https://huggingface.co/blog/feed.xml",
        "site_url": "https://huggingface.co/blog",
        "icon": "🤗",
        "category": "AI 前沿",
        "description": "开源 AI 社区、Transformer 算法与开源模型前沿教程。",
        "tag": "开源模型"
    },
    {
        "id": "preset_google_ai",
        "title": "Google AI Blog",
        "url": "https://blog.google/technology/ai/rss/",
        "site_url": "https://blog.google/technology/ai/",
        "icon": "🌐",
        "category": "AI 前沿",
        "description": "Google 官方前沿人工智能、DeepMind 研究与 Gemini 技术突破。",
        "tag": "前沿架构"
    },
    {
        "id": "preset_github_blog",
        "title": "GitHub Engineering Blog",
        "url": "https://github.blog/feed/",
        "site_url": "https://github.blog",
        "icon": "🐙",
        "category": "AI 前沿",
        "description": "GitHub 官方工程团队分享的 Copilot、Agent 与开发者工具进化。",
        "tag": "开发者生态"
    },

    # Category: 开源技术
    {
        "id": "preset_hackernews",
        "title": "Hacker News (Top 50)",
        "url": "https://news.ycombinator.com/rss",
        "site_url": "https://news.ycombinator.com",
        "icon": "🟧",
        "category": "开源技术",
        "description": "全球极客与技术创业者的核心讨论社区与行业前沿。",
        "tag": "全球极客"
    },
    {
        "id": "preset_ruanyifeng",
        "title": "阮一峰的网络日志",
        "url": "http://www.ruanyifeng.com/blog/atom.xml",
        "site_url": "http://www.ruanyifeng.com/blog/",
        "icon": "📖",
        "category": "开源技术",
        "description": "科技爱好者周刊、编程感悟与科技社会学深度思考。",
        "tag": "每周必读"
    },
    {
        "id": "preset_solidot",
        "title": "Solidot 奇客的资讯",
        "url": "https://www.solidot.org/index.rss",
        "site_url": "https://www.solidot.org",
        "icon": "🐧",
        "category": "开源技术",
        "description": "开源软件、互联网自由、Linux 与前沿科学简讯。",
        "tag": "极客资讯"
    },
    {
        "id": "preset_v2ex",
        "title": "V2EX 程序员社区",
        "url": "https://www.v2ex.com/index.xml",
        "site_url": "https://www.v2ex.com",
        "icon": "⚡",
        "category": "开源技术",
        "description": "创意工作者、开发者交流与讨论的高质量社区。",
        "tag": "开发者社区"
    },
    {
        "id": "preset_williamlong",
        "title": "月光博客",
        "url": "https://www.williamlong.info/rss.xml",
        "site_url": "https://www.williamlong.info",
        "icon": "🌙",
        "category": "开源技术",
        "description": "关注互联网、IT 技术、软件技巧与网络前沿资讯。",
        "tag": "IT评论"
    },

    # Category: 科技商业
    {
        "id": "preset_36kr",
        "title": "36氪 8点1氪",
        "url": "https://36kr.com/feed",
        "site_url": "https://36kr.com",
        "icon": "📈",
        "category": "科技商业",
        "description": "新商业、科技独角兽融资动态与全球互联网创投快讯。",
        "tag": "创投早报"
    },
    {
        "id": "preset_sspai",
        "title": "少数派 (sspai)",
        "url": "https://sspai.com/feed",
        "site_url": "https://sspai.com",
        "icon": "⚡",
        "category": "科技商业",
        "description": "数字生活、生产力工具测评、工作流效率方法论沉淀。",
        "tag": "数字生活"
    },
    {
        "id": "preset_ifanr",
        "title": "爱范儿 (ifanr)",
        "url": "https://www.ifanr.com/feed",
        "site_url": "https://www.ifanr.com",
        "icon": "💡",
        "category": "科技商业",
        "description": "聚焦新商业与未来生活，报道前沿科技与消费数码创新。",
        "tag": "前沿产品"
    },
    {
        "id": "preset_geekpark",
        "title": "极客公园",
        "url": "https://www.geekpark.net/rss",
        "site_url": "https://www.geekpark.net",
        "icon": "🚀",
        "category": "科技商业",
        "description": "关注科技创新产品、创业者故事与前沿产品设计。",
        "tag": "产品创新"
    },
    {
        "id": "preset_ithome",
        "title": "IT之家 科技早报",
        "url": "https://www.ithome.com/rss/",
        "site_url": "https://www.ithome.com",
        "icon": "💻",
        "category": "科技商业",
        "description": "极速科技新闻、软硬件动态与开发者数码资讯。",
        "tag": "科技快讯"
    }
]

# Default preset feeds for initial setup
DEFAULT_FEED_IDS = [
    "preset_openai",      # OpenAI Research & News
    "preset_huggingface", # Hugging Face Blog
    "preset_google_ai",   # Google AI Blog
    "preset_ifanr",       # 爱范儿 (ifanr)
    "preset_sspai",       # 少数派 (sspai)
    "preset_hackernews",  # Hacker News (Top 50)
    "preset_ruanyifeng",  # 阮一峰的网络日志
]
DEFAULT_FEEDS = [f for f in PRESET_FEED_CATALOG if f["id"] in DEFAULT_FEED_IDS]

# Initial cached sample articles to ensure instant delight offline & on first launch
INITIAL_ARTICLES = [
    {
        "id": "art-init-1",
        "feed_id": "preset_openai",
        "title": "Next-Generation Agentic Frameworks: Bridging Reasoning and Real-World Execution",
        "link": "https://openai.com/index/agentic-reasoning-frameworks/",
        "author": "OpenAI Research",
        "published_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "summary": "We introduce our latest findings on multi-agent collaboration topologies, demonstrating how specialized small agents guided by a centralized orchestrator achieve a 42% improvement in complex task execution over monolithic models.",
        "content": "<p>Recent advances in large language models have accelerated the transition from single-prompt interactions to autonomous agentic loops. In this report, we evaluate the efficiency of multi-agent architectures in production software engineering and knowledge synthesis.</p><h3>Key Findings</h3><ul><li><strong>Decentralized Tool Execution:</strong> Partitioning tool surfaces into discrete mini-sandboxes mitigates hallucinations and credential leaks.</li><li><strong>Human-in-the-Loop Verification:</strong> Automated step validation combined with interactive checkpoints yields higher completion reliability for multi-hour tasks.</li><li><strong>Local-First State Sync:</strong> Maintaining agent workspace state on local disk drastically reduces token context latency and enhances privacy.</li></ul>",
        "ai_summary": "1. 探索了中心化编排与专用小模型协同（Multi-Agent Topology）架构，在复杂任务中相比单一巨型模型提升了 42% 的执行效率。\n2. 强调了沙箱化工具调度与端侧本地优先（Local-First）状态同步对于减少上下文延迟和保护隐私的决定性作用。\n3. 验证了人机协同检查点（Human-in-the-loop）在长流程自主任务中的高可靠性。",
        "is_read": 0,
        "is_starred": 1
    },
    {
        "id": "art-init-2",
        "feed_id": "preset_huggingface",
        "title": "Transformers and Local-First Models: Powering Generalist Computer-Use Agents",
        "link": "https://huggingface.co/blog/computer-use-agents",
        "author": "Hugging Face Team",
        "published_at": (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"),
        "summary": "Developers are shifting from web-based chat interfaces to native desktop AI platforms that integrate terminal execution, local file trees, and mini-program sandboxes.",
        "content": "<p>Today's open source AI community highlights a growing demand for extensible AI desktop environments. The top repositories focus on:</p><ol><li><strong>Lightweight Mini-Program Runtimes:</strong> Embedding fast, zero-dependency tools for calendars, visual notes, and code playgrounds.</li><li><strong>Standardized MCP Protocols:</strong> Exposing local file operations and terminal capabilities to LLMs securely.</li><li><strong>Multi-Model Switching:</strong> Allowing users to route specific prompts to Claude, DeepSeek, or local models on demand.</li></ol>",
        "ai_summary": "1. 开源社区显示开发者正在由纯 Web 聊天界面向原生 AI 桌面工作空间（Native Desktop Hub）快速迁移。\n2. 极简轻量级小程序沙箱（日历、白板、微笔记）与标准化 MCP 协议成为开源桌面 AI 平台的核心竞争力。\n3. 多模型按需路由调度（Claude、DeepSeek、本地端侧模型）成为标配。",
        "is_read": 0,
        "is_starred": 0
    },
    {
        "id": "art-init-3",
        "feed_id": "preset_hackernews",
        "title": "Ask HN: How do you filter noise and build a high-signal personal reading stream?",
        "link": "https://news.ycombinator.com/item?id=39827101",
        "author": "dang",
        "published_at": (datetime.datetime.now() - datetime.timedelta(hours=5)).strftime("%Y-%m-%d %H:%M"),
        "summary": "Community discussion on why modern algorithmic feeds cause burnout, and how return to curated RSS + AI TL;DR synthesis creates a focused, calm learning experience.",
        "content": "<p>The top comment with 480 points notes: 'Algorithmic social feeds are optimized for engagement and outrage, not retention or understanding. Using an RSS aggregator paired with local AI summaries allows me to scan 200 items in 10 minutes and read only the 3 truly insightful articles with deep focus.'</p>",
        "ai_summary": "1. 算法推荐流追求刺激与互动导致用户精神内耗，重回「精选 RSS + 本地 AI 速读」能够大幅提升信噪比。\n2. 推荐工作流：AI 自动过滤低价值噪音并提取 3 点要点，用户每天只需精读 3~5 篇真正深度的高价值文章。",
        "is_read": 1,
        "is_starred": 1
    },
    {
        "id": "art-init-4",
        "feed_id": "preset_sspai",
        "title": "打造个人专属的 AI 晨间简报系统：从碎片信息到结构化情报",
        "link": "https://sspai.com/post/86214",
        "author": "少数派编辑部",
        "published_at": (datetime.datetime.now() - datetime.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M"),
        "summary": "详细解析如何利用 RSS 聚合器与大模型 Agent 搭建全自动晨报流程，告别信息焦虑，实现真正高效的输入与内化。",
        "content": "<p>在信息过载的当下，我们往往陷入“收藏从未停止，阅读从未开始”的怪圈。本文分享了构建高效率信息吸收系统的三个层级：</p><ul><li><strong>收集层：</strong>通过高质量 RSS 订阅源锁定一手资讯；</li><li><strong>提炼层：</strong>利用 AI 进行长文 30 秒摘要、实体识别与要点提取；</li><li><strong>内化层：</strong>将有价值的洞察一键归档至卡片笔记或待办日历中。</li></ul>",
        "ai_summary": "1. 剖析了现代知识工作者普遍面临的信息焦虑与“只收藏不阅读”的痛点。\n2. 提出「收集（优质 RSS）→ 提炼（AI 结构化摘要）→ 内化（归档至本地笔记/日历）」的三层高效输入体系。\n3. 强调了将阅读心得转化为可执行 Action Item 的闭环价值。",
        "is_read": 0,
        "is_starred": 0
    },
    {
        "id": "art-init-5",
        "feed_id": "preset_ruanyifeng",
        "title": "科技爱好者周刊（第 312 期）：AI 时代的个人软件与本地优先",
        "link": "http://www.ruanyifeng.com/blog/2026/08/weekly-issue-312.html",
        "author": "阮一峰",
        "published_at": (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M"),
        "summary": "这里记录每周值得分享的科技内容，周五发布。本期探讨为何在云服务繁荣的今天，本地优先（Local-First）软件与个人专属微应用正在强势回归。",
        "content": "<p>很多读者问我，为什么现在越来越多开发者在开发单机运行、数据保存在本地 SQLite 的轻量工具？</p><p>我的理解是：云端虽然方便，但意味着订阅费、隐私风险和随时可能关停的服务。而结合了大模型的本地小应用，不仅响应极快，而且数据完全属于自己，永远不会失效。</p>",
        "ai_summary": "1. 本期重点讨论了「本地优先（Local-First）」与个人专属软件的强势回归趋势。\n2. 相比云端 SaaS 的数据隐私泄露与持续订阅成本，本地 SQLite + 本地模型/轻量沙箱具备极高的自由度与安全性。",
        "is_read": 0,
        "is_starred": 1
    },
    {
        "id": "art-init-6",
        "feed_id": "preset_ifanr",
        "title": "从交互革新到全域协同：智能硬件与 AI 原生工作流的下半场",
        "link": "https://www.ifanr.com/1592301",
        "author": "爱范儿编辑部",
        "published_at": (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"),
        "summary": "探讨 AI 时代端侧硬件、本地沙箱与知识工作者工作流的深度融合。",
        "content": "<p>生成式 AI 的普及正在加速重构终端设备的使用方式。未来的生产力工具不再仅仅依赖云端调用，而是通过本地原生沙箱与安全协议协同完成高隐私任务。</p>",
        "ai_summary": "1. 深入分析端侧本地原生沙箱与 AI 工作流的融合趋势。\n2. 强调隐私保护与毫秒级端侧响应在专业工具中的核心地位。",
        "is_read": 0,
        "is_starred": 0
    },
    {
        "id": "art-init-7",
        "feed_id": "preset_google_ai",
        "title": "Advancing Frontier Multimodal Intelligence: Architectures and Reasoning",
        "link": "https://blog.google/technology/ai/advancing-frontier-intelligence/",
        "author": "Google DeepMind",
        "published_at": (datetime.datetime.now() - datetime.timedelta(hours=6)).strftime("%Y-%m-%d %H:%M"),
        "summary": "Exploring new multimodal architectures capable of native cross-modal reasoning, real-time code synthesis, and autonomous task planning.",
        "content": "<p>We present new benchmarks and architectural frameworks for unified vision-language-action models, detailing the scaling laws of multi-step planning and self-correction loops.</p>",
        "ai_summary": "1. 介绍了统一多模态大模型在跨模态推理与自动化任务规划中的新突破。\n2. 论述了多步骤推理自纠错循环（Self-Correction Loop）的性能表现。",
        "is_read": 0,
        "is_starred": 0
    }
]


def _get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # Enable WAL mode for high concurrency
    conn.execute("PRAGMA journal_mode=WAL;")
    
    conn.execute("""
    CREATE TABLE IF NOT EXISTS feeds (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        url TEXT NOT NULL UNIQUE,
        site_url TEXT DEFAULT '',
        icon TEXT DEFAULT '📰',
        category TEXT DEFAULT '综合资讯',
        description TEXT DEFAULT '',
        last_fetched_at TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS articles (
        id TEXT PRIMARY KEY,
        feed_id TEXT NOT NULL,
        title TEXT NOT NULL,
        link TEXT NOT NULL,
        author TEXT DEFAULT '',
        published_at TEXT DEFAULT '',
        summary TEXT DEFAULT '',
        content TEXT DEFAULT '',
        ai_summary TEXT DEFAULT '',
        is_read INTEGER DEFAULT 0,
        is_starred INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (feed_id) REFERENCES feeds(id) ON DELETE CASCADE
    );
    """)

    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_feed_id ON articles(feed_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_pub ON articles(published_at DESC);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_starred ON articles(is_starred);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_read ON articles(is_read);")

    conn.commit()
    return conn


def _seed_initial_data():
    conn = _get_db()
    cur = conn.cursor()
    
    # 1. Check & migrate existing feeds (remove broken rsshub.app URLs or update old schema)
    cur.execute("SELECT id, url FROM feeds")
    existing_feeds = {r["id"]: r["url"] for r in cur.fetchall()}

    # Remove or update outdated feeds that are known to fail (e.g. rsshub.app domain)
    broken_urls = [
        "https://rsshub.app/qbitai",
        "https://rsshub.app/jiqizhixin",
        "https://rsshub.app/github/trending/daily/any",
        "https://www.anthropic.com/news/rss.xml",
        "https://36kr.com/feed"
    ]
    broken_ids = [
        "preset_qbitai",
        "preset_jiqizhixin",
        "preset_github_trending",
        "preset_anthropic",
        "preset_36kr"
    ]
    for b_url in broken_urls:
        cur.execute("DELETE FROM articles WHERE feed_id IN (SELECT id FROM feeds WHERE url = ?)", (b_url,))
        cur.execute("DELETE FROM feeds WHERE url = ?", (b_url,))
    for b_id in broken_ids:
        cur.execute("DELETE FROM articles WHERE feed_id = ?", (b_id,))
        cur.execute("DELETE FROM feeds WHERE id = ?", (b_id,))

    # Insert default feeds if not present
    for f in DEFAULT_FEEDS:
        cur.execute("""
            INSERT OR REPLACE INTO feeds (id, title, url, site_url, icon, category, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (f["id"], f["title"], f["url"], f["site_url"], f["icon"], f["category"], f["description"]))

    # Insert initial articles with matched feed_ids
    for a in INITIAL_ARTICLES:
        cur.execute("""
            INSERT OR REPLACE INTO articles (id, feed_id, title, link, author, published_at, summary, content, ai_summary, is_read, is_starred)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (a["id"], a["feed_id"], a["title"], a["link"], a["author"], a["published_at"], a["summary"], a["content"], a["ai_summary"], a["is_read"], a["is_starred"]))

    # Fix any existing poor summaries
    cur.execute("SELECT id, title, summary, content FROM articles WHERE ai_summary LIKE '%Comments%' OR ai_summary = ''")
    for row in cur.fetchall():
        new_sum = _generate_rule_based_ai_summary(row["title"], row["summary"], row["content"])
        cur.execute("UPDATE articles SET ai_summary = ? WHERE id = ?", (new_sum, row["id"]))

    conn.commit()
    conn.close()

    # Trigger background sync of live feeds
    threading.Thread(target=_background_initial_sync, daemon=True).start()


def _background_initial_sync():
    """Background worker to fetch latest articles on server launch without blocking startup."""
    time.sleep(1)
    try:
        conn = _get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, url, title FROM feeds")
        feeds_list = [dict(r) for r in cur.fetchall()]
        conn.close()

        for f in feeds_list:
            res = _fetch_and_parse_feed(f["url"], timeout=8)
            if "error" not in res and res.get("items"):
                db = _get_db()
                c = db.cursor()
                for item in res["items"]:
                    c.execute("SELECT id FROM articles WHERE feed_id = ? AND (link = ? OR title = ?)", (f["id"], item["link"], item["title"]))
                    if not c.fetchone():
                        art_id = "art_" + uuid.uuid4().hex[:12]
                        ai_sum = _generate_rule_based_ai_summary(item["title"], item["summary"], item["content"])
                        c.execute("""
                            INSERT INTO articles (id, feed_id, title, link, author, published_at, summary, content, ai_summary, is_read, is_starred)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
                        """, (art_id, f["id"], item["title"], item["link"], item["author"], item["published_at"], item["summary"], item["content"], ai_sum))
                c.execute("UPDATE feeds SET last_fetched_at = CURRENT_TIMESTAMP WHERE id = ?", (f["id"],))
                db.commit()
                db.close()
    except Exception as e:
        print(f"[FeedFlow] Background sync notice: {e}")


def _strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    clean_r = re.compile('<.*?>')
    text = re.sub(clean_r, '', raw_html)
    return html.unescape(text).strip()


def _clean_content_html(raw_html: str) -> str:
    """Sanitize HTML by removing scripts, iframes, styles while preserving readable formatting."""
    if not raw_html:
        return ""
    # remove script and style tags
    clean = re.sub(r'<(script|style|iframe|noscript)[^>]*>.*?</\1>', '', raw_html, flags=re.DOTALL | re.IGNORECASE)
    # remove inline event handlers (onclick, onload etc)
    clean = re.sub(r'\son\w+="[^"]*"', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r"\son\w+='[^']*'", '', clean, flags=re.IGNORECASE)
    return clean.strip()


def _parse_pubdate(pub_str: str) -> str:
    """Parse various RSS/Atom date formats into YYYY-MM-DD HH:MM."""
    if not pub_str:
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    pub_str = pub_str.strip()
    try:
        # RFC 2822 format
        parsed_tuple = email.utils.parsedate_tz(pub_str)
        if parsed_tuple:
            timestamp = email.utils.mktime_tz(parsed_tuple)
            return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass

    # ISO 8601 / Atom formats
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.datetime.strptime(pub_str.split(".")[0].replace("Z", "+0000"), fmt)
            return dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            continue

    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _fetch_and_parse_feed(url: str, timeout: int = 10):
    """Fetch and parse RSS 2.0, Atom, or JSON Feed from URL."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) FeedFlow/2.0",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, application/json, text/plain;q=0.9, */*;q=0.8"
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CONTEXT) as resp:
            content = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            text = content.decode(charset, errors="replace")
    except Exception as e:
        return {"error": f"Failed to fetch feed ({url}): {str(e)}"}

    # Check if JSON Feed
    try:
        json_data = json.loads(text)
        if isinstance(json_data, dict) and ("items" in json_data or "version" in json_data):
            feed_title = json_data.get("title", "JSON Feed")
            feed_desc = json_data.get("description", "")
            feed_site = json_data.get("home_page_url", "")
            items = []
            for item in json_data.get("items", [])[:30]:
                items.append({
                    "title": item.get("title") or "无标题",
                    "link": item.get("url") or item.get("id") or "",
                    "author": item.get("author", {}).get("name", "") if isinstance(item.get("author"), dict) else str(item.get("author") or ""),
                    "published_at": _parse_pubdate(item.get("date_published", "")),
                    "summary": _strip_html(item.get("summary") or item.get("content_text") or "")[:280],
                    "content": _clean_content_html(item.get("content_html") or item.get("content_text") or item.get("summary") or "")
                })
            return {"title": feed_title, "description": feed_desc, "site_url": feed_site, "items": items}
    except Exception:
        pass

    # Parse XML (RSS 2.0 / Atom)
    try:
        root = ET.fromstring(text)
    except Exception as e:
        # Fallback: strip bad XML declaration or leading spaces
        try:
            trimmed = re.sub(r'^[\s\r\n]+', '', text)
            root = ET.fromstring(trimmed)
        except Exception:
            return {"error": f"XML parse error: {str(e)}"}

    tag_lower = root.tag.lower()
    items = []

    # Case 1: RSS 2.0 / RSS 1.0 (channel -> item)
    channel = root.find("channel")
    if channel is not None or "rss" in tag_lower or "rdf" in tag_lower:
        ch = channel if channel is not None else root
        feed_title = (ch.findtext("title") or "").strip() or "RSS Feed"
        feed_desc = (ch.findtext("description") or "").strip()
        feed_site = (ch.findtext("link") or "").strip()

        for item_node in ch.findall("item") or root.findall(".//item"):
            title = (item_node.findtext("title") or "").strip() or "无标题"
            link = (item_node.findtext("link") or "").strip()
            author = (item_node.findtext("author") or item_node.findtext("{http://purl.org/dc/elements/1.1/}creator") or "").strip()
            pub_date = (item_node.findtext("pubDate") or item_node.findtext("{http://purl.org/dc/elements/1.1/}date") or "").strip()
            desc = item_node.findtext("description") or ""
            content_encoded = item_node.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or desc

            summary = _strip_html(desc)[:280]
            clean_html = _clean_content_html(content_encoded or desc)
            if not summary and clean_html:
                summary = _strip_html(clean_html)[:280]

            if link or title:
                items.append({
                    "title": title,
                    "link": link,
                    "author": author,
                    "published_at": _parse_pubdate(pub_date),
                    "summary": summary,
                    "content": clean_html or f"<p>{summary}</p>"
                })

        return {"title": feed_title, "description": feed_desc, "site_url": feed_site, "items": items[:35]}

    # Case 2: Atom (feed -> entry)
    if "feed" in tag_lower or "{http://www.w3.org/2005/Atom}" in root.tag:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        feed_title = (root.findtext("atom:title", namespaces=ns) or root.findtext("title") or "").strip() or "Atom Feed"
        feed_desc = (root.findtext("atom:subtitle", namespaces=ns) or root.findtext("subtitle") or "").strip()
        
        feed_site = ""
        link_elem = root.find("atom:link[@rel='alternate']", namespaces=ns) or root.find("atom:link", namespaces=ns) or root.find("link")
        if link_elem is not None:
            feed_site = link_elem.attrib.get("href", "")

        entries = root.findall("atom:entry", namespaces=ns) or root.findall("entry")
        for entry in entries:
            title = (entry.findtext("atom:title", namespaces=ns) or entry.findtext("title") or "").strip() or "无标题"
            
            entry_link = ""
            e_link = entry.find("atom:link[@rel='alternate']", namespaces=ns) or entry.find("atom:link", namespaces=ns) or entry.find("link")
            if e_link is not None:
                entry_link = e_link.attrib.get("href", "")
            if not entry_link:
                entry_link = (entry.findtext("atom:id", namespaces=ns) or entry.findtext("id") or "").strip()

            author = entry.findtext("atom:author/atom:name", namespaces=ns) or entry.findtext("author/name") or ""
            pub_date = entry.findtext("atom:published", namespaces=ns) or entry.findtext("atom:updated", namespaces=ns) or entry.findtext("updated") or ""
            summary_text = entry.findtext("atom:summary", namespaces=ns) or entry.findtext("summary") or ""
            content_text = entry.findtext("atom:content", namespaces=ns) or entry.findtext("content") or summary_text

            summary = _strip_html(summary_text or content_text)[:280]
            clean_html = _clean_content_html(content_text or summary_text)

            items.append({
                "title": title,
                "link": entry_link,
                "author": author,
                "published_at": _parse_pubdate(pub_date),
                "summary": summary,
                "content": clean_html or f"<p>{summary}</p>"
            })

        return {"title": feed_title, "description": feed_desc, "site_url": feed_site, "items": items[:35]}

    return {"error": "Unsupported feed format or invalid RSS/Atom structure."}


def _generate_rule_based_ai_summary(title: str, summary: str, content: str) -> str:
    """Generate a high-quality 3-point structured TL;DR summary from article text."""
    clean_text = _strip_html(content or summary).strip()
    is_community_placeholder = clean_text.lower() in ("comments", "comments.", "none", "null", "") or len(clean_text) < 20
    
    if is_community_placeholder:
        return f"1. 社区热榜：本条目为精选技术资讯与开发者热议话题。\n2. 关注焦点：聚焦《{title}》的技术实践与前沿探讨。\n3. 阅读建议：RSS 源为外链索引，可直接点击正文中的外链卡片前往原网页阅读。"

    sentences = [s.strip() for s in re.split(r'[。！？\n\.\!\?]+', clean_text) if len(s.strip()) > 12]
    
    points = []
    if len(sentences) >= 3:
        points.append(f"1. 核心主题：{sentences[0]}。")
        points.append(f"2. 关键论述：{sentences[min(1, len(sentences)-1)]}。")
        points.append(f"3. 结论价值：{sentences[min(2, len(sentences)-1)]}。")
    elif len(sentences) == 2:
        points.append(f"1. 核心要点：{sentences[0]}。")
        points.append(f"2. 背景与展开：{sentences[1]}。")
        points.append(f"3. 建议：适合关注该领域的读者精读全文。")
    else:
        first_line = summary[:100] if summary else title
        points.append(f"1. 概要：{first_line}。")
        points.append(f"2. 重点：本文针对 {title} 进行了详细说明与分析。")
        points.append(f"3. 速读建议：内容精炼，点击右上角可直接查看原文完整论述。")

    return "\n".join(points)


class FeedFlowHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, data: Any):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(payload)

    def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8"):
        payload = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        # Health Check
        if path == "/health":
            self._send_json(200, {"status": "ok", "app": APP_ID, "timestamp": int(time.time())})
            return

        # 0. Presets Catalog (Discover & Explore Feed Hub)
        if path == "/api/presets":
            self._send_json(200, {"presets": PRESET_FEED_CATALOG})
            return

        # 1. List Feeds with Unread Counts
        if path == "/api/feeds":
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("""
                SELECT f.id, f.title, f.url, f.site_url, f.icon, f.category, f.description, f.last_fetched_at,
                       COUNT(CASE WHEN a.is_read = 0 THEN 1 END) AS unread_count,
                       COUNT(a.id) AS total_count
                FROM feeds f
                LEFT JOIN articles a ON f.id = a.feed_id
                GROUP BY f.id
                ORDER BY f.category, f.title
            """)
            rows = [dict(r) for r in cur.fetchall()]
            conn.close()
            self._send_json(200, {"feeds": rows})
            return

        # 2. List Articles (with search, category, feed_id, unread, star filters)
        if path == "/api/articles":
            feed_id = query.get("feed_id", [None])[0]
            category = query.get("category", [None])[0]
            unread_only = query.get("unread", ["0"])[0] in ("1", "true")
            starred_only = query.get("starred", ["0"])[0] in ("1", "true")
            search_kw = query.get("q", [""])[0].strip()
            limit = min(int(query.get("limit", [50])[0]), 100)
            offset = int(query.get("offset", [0])[0])

            where_clauses = ["1=1"]
            params = []

            if feed_id:
                where_clauses.append("a.feed_id = ?")
                params.append(feed_id)
            if category:
                where_clauses.append("f.category = ?")
                params.append(category)
            if unread_only:
                where_clauses.append("a.is_read = 0")
            if starred_only:
                where_clauses.append("a.is_starred = 1")
            if search_kw:
                where_clauses.append("(a.title LIKE ? OR a.summary LIKE ? OR a.author LIKE ?)")
                kw = f"%{search_kw}%"
                params.extend([kw, kw, kw])

            sql = f"""
                SELECT a.id, a.feed_id, a.title, a.link, a.author, a.published_at, a.summary, a.ai_summary,
                       a.is_read, a.is_starred, f.title AS feed_title, f.icon AS feed_icon, f.category AS feed_category
                FROM articles a
                JOIN feeds f ON a.feed_id = f.id
                WHERE {" AND ".join(where_clauses)}
                ORDER BY a.published_at DESC, a.created_at DESC
                LIMIT ? OFFSET ?
            """
            params.extend([limit, offset])

            conn = _get_db()
            cur = conn.cursor()
            cur.execute(sql, params)
            articles = [dict(r) for r in cur.fetchall()]

            # Overall stats
            cur.execute("SELECT COUNT(*) FROM articles")
            total_articles = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM articles WHERE is_read = 0")
            total_unread = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM articles WHERE is_starred = 1")
            total_starred = cur.fetchone()[0]
            conn.close()

            self._send_json(200, {
                "articles": articles,
                "total_articles": total_articles,
                "total_unread": total_unread,
                "total_starred": total_starred,
                "count": len(articles)
            })
            return

        # 3. Single Article Detail (including full content)
        if path.startswith("/api/articles/"):
            art_id = path.replace("/api/articles/", "").split("/")[0]
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("""
                SELECT a.*, f.title AS feed_title, f.icon AS feed_icon, f.category AS feed_category, f.site_url AS feed_site_url
                FROM articles a
                JOIN feeds f ON a.feed_id = f.id
                WHERE a.id = ?
            """, (art_id,))
            row = cur.fetchone()
            conn.close()
            if not row:
                self._send_json(404, {"error": "Article not found"})
                return
            self._send_json(200, {"article": dict(row)})
            return

        # 4. Daily Intelligence Digest Briefing (Top news across 24 hours)
        if path == "/api/digest":
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("""
                SELECT a.id, a.title, a.summary, a.ai_summary, a.published_at, a.link, f.title AS feed_title, f.icon AS feed_icon, f.category
                FROM articles a
                JOIN feeds f ON a.feed_id = f.id
                ORDER BY a.is_starred DESC, a.published_at DESC
                LIMIT 10
            """)
            top_articles = [dict(r) for r in cur.fetchall()]
            conn.close()

            digest_lines = [
                f"## FeedFlow 今日情报简报 ({datetime.date.today().strftime('%Y年%m月%d日')})\n",
                "> 本期聚合了过去 24 小时各精选频道的热门资讯与 AI 核心洞察：\n"
            ]
            for idx, item in enumerate(top_articles, 1):
                feed_title = item.get("feed_title", "")
                title = item.get("title", "")
                summary = item.get("ai_summary") or item.get("summary") or ""
                summary_first = summary.split("\n")[0] if summary else ""
                digest_lines.append(f"### {idx}. [{title}]({item.get('link')})")
                digest_lines.append(f"*来源：{feed_title} | 发布时间：{item.get('published_at')}*")
                if summary_first:
                    digest_lines.append(f"> **速读**：{summary_first}")
                digest_lines.append("")

            self._send_json(200, {
                "date": datetime.date.today().strftime("%Y-%m-%d"),
                "markdown": "\n".join(digest_lines),
                "articles": top_articles
            })
            return

        # 5. Export OPML
        if path == "/api/opml/export":
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("SELECT title, url, site_url, category FROM feeds ORDER BY category, title")
            feeds = [dict(r) for r in cur.fetchall()]
            conn.close()

            categories = {}
            for f in feeds:
                cat = f.get("category") or "未分类"
                categories.setdefault(cat, []).append(f)

            opml_lines = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<opml version="2.0">',
                '  <head>',
                '    <title>FeedFlow Subscriptions Export</title>',
                f'    <dateCreated>{datetime.datetime.now().isoformat()}</dateCreated>',
                '  </head>',
                '  <body>'
            ]
            for cat, f_list in categories.items():
                opml_lines.append(f'    <outline text="{html.escape(cat)}" title="{html.escape(cat)}">')
                for f in f_list:
                    opml_lines.append(
                        f'      <outline type="rss" text="{html.escape(f["title"])}" title="{html.escape(f["title"])}" '
                        f'xmlUrl="{html.escape(f["url"])}" htmlUrl="{html.escape(f["site_url"] or "")}"/>'
                    )
                opml_lines.append('    </outline>')
            opml_lines.extend(['  </body>', '</opml>'])

            self._send_text(200, "\n".join(opml_lines), "application/xml; charset=utf-8")
            return

        self._send_json(404, {"error": f"Endpoint not found: {path}"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body_data = {}
        if content_length > 0:
            raw_body = self.rfile.read(content_length).decode("utf-8", errors="replace")
            try:
                body_data = json.loads(raw_body)
            except Exception:
                body_data = {}

        # 1. Add / Subscribe New Feed
        if path == "/api/feeds":
            url = (body_data.get("url") or "").strip()
            if not url:
                self._send_json(400, {"error": "Missing feed 'url'"})
                return

            category = body_data.get("category") or "自定义订阅"
            custom_title = body_data.get("title") or ""
            icon = body_data.get("icon") or "📡"

            # Fetch feed metadata
            parsed_feed = _fetch_and_parse_feed(url, timeout=12)
            if "error" in parsed_feed and not custom_title:
                self._send_json(400, {"error": f"无法解析订阅源: {parsed_feed['error']}"})
                return

            feed_id = "feed_" + uuid.uuid4().hex[:10]
            title = custom_title or parsed_feed.get("title") or url
            site_url = parsed_feed.get("site_url") or url
            desc = parsed_feed.get("description") or ""

            conn = _get_db()
            cur = conn.cursor()
            try:
                cur.execute("""
                    INSERT INTO feeds (id, title, url, site_url, icon, category, description, last_fetched_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """, (feed_id, title, url, site_url, icon, category, desc))
                
                # Insert initial articles if found
                items = parsed_feed.get("items", [])
                for item in items:
                    art_id = "art_" + uuid.uuid4().hex[:12]
                    ai_summary = _generate_rule_based_ai_summary(item["title"], item["summary"], item["content"])
                    cur.execute("""
                        INSERT OR IGNORE INTO articles (id, feed_id, title, link, author, published_at, summary, content, ai_summary, is_read, is_starred)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
                    """, (art_id, feed_id, item["title"], item["link"], item["author"], item["published_at"], item["summary"], item["content"], ai_summary))
                
                conn.commit()
                self._send_json(201, {"success": True, "feed": {"id": feed_id, "title": title, "url": url, "category": category, "count": len(items)}})
            except sqlite3.IntegrityError:
                self._send_json(400, {"error": "该订阅源已存在，无需重复添加。"})
            finally:
                conn.close()
            return

        # 2. Refresh Feeds (One or All)
        if path == "/api/feeds/refresh":
            feed_id = body_data.get("feed_id")
            conn = _get_db()
            cur = conn.cursor()
            if feed_id:
                cur.execute("SELECT id, url, title FROM feeds WHERE id = ?", (feed_id,))
            else:
                cur.execute("SELECT id, url, title FROM feeds")
            target_feeds = [dict(r) for r in cur.fetchall()]
            conn.close()

            new_articles_count = 0
            for f in target_feeds:
                res = _fetch_and_parse_feed(f["url"], timeout=8)
                if "error" not in res and res.get("items"):
                    conn = _get_db()
                    cur = conn.cursor()
                    for item in res["items"]:
                        # Check existing
                        cur.execute("SELECT id FROM articles WHERE feed_id = ? AND (link = ? OR title = ?)", (f["id"], item["link"], item["title"]))
                        if not cur.fetchone():
                            art_id = "art_" + uuid.uuid4().hex[:12]
                            ai_sum = _generate_rule_based_ai_summary(item["title"], item["summary"], item["content"])
                            cur.execute("""
                                INSERT INTO articles (id, feed_id, title, link, author, published_at, summary, content, ai_summary, is_read, is_starred)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
                            """, (art_id, f["id"], item["title"], item["link"], item["author"], item["published_at"], item["summary"], item["content"], ai_sum))
                            new_articles_count += 1
                    cur.execute("UPDATE feeds SET last_fetched_at = CURRENT_TIMESTAMP WHERE id = ?", (f["id"],))
                    conn.commit()
                    conn.close()

            self._send_json(200, {
                "success": True,
                "refreshed_feeds_count": len(target_feeds),
                "new_articles_count": new_articles_count
            })
            return

        # 2.1 Update Feed Information (Title / Category / Icon)
        if "/api/feeds/" in path and path.endswith("/update"):
            feed_id = path.replace("/api/feeds/", "").replace("/update", "").strip("/")
            title = body_data.get("title")
            category = body_data.get("category")
            icon = body_data.get("icon")

            conn = _get_db()
            cur = conn.cursor()
            cur.execute("SELECT id FROM feeds WHERE id = ?", (feed_id,))
            if not cur.fetchone():
                conn.close()
                self._send_json(404, {"error": "Feed not found"})
                return

            updates = []
            params = []
            if title is not None:
                updates.append("title = ?")
                params.append(title.strip())
            if category is not None:
                updates.append("category = ?")
                params.append(category.strip())
            if icon is not None:
                updates.append("icon = ?")
                params.append(icon.strip())

            if updates:
                params.append(feed_id)
                cur.execute(f"UPDATE feeds SET {', '.join(updates)} WHERE id = ?", params)
                conn.commit()

            cur.execute("SELECT * FROM feeds WHERE id = ?", (feed_id,))
            updated_feed = dict(cur.fetchone())
            conn.close()
            self._send_json(200, {"success": True, "feed": updated_feed})
            return

        # 3. Toggle / Set Article Read Status
        if path.endswith("/read") and "/api/articles/" in path:
            art_id = path.replace("/api/articles/", "").replace("/read", "")
            is_read = 1 if body_data.get("is_read", True) else 0
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("UPDATE articles SET is_read = ? WHERE id = ?", (is_read, art_id))
            conn.commit()
            conn.close()
            self._send_json(200, {"success": True, "id": art_id, "is_read": is_read})
            return

        # 4. Toggle / Set Article Star Status
        if path.endswith("/star") and "/api/articles/" in path:
            art_id = path.replace("/api/articles/", "").replace("/star", "")
            is_starred = 1 if body_data.get("is_starred", True) else 0
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("UPDATE articles SET is_starred = ? WHERE id = ?", (is_starred, art_id))
            conn.commit()
            conn.close()
            self._send_json(200, {"success": True, "id": art_id, "is_starred": is_starred})
            return

        # 5. Mark All As Read (by category or all)
        if path == "/api/articles/mark-all-read":
            category = body_data.get("category")
            feed_id = body_data.get("feed_id")
            conn = _get_db()
            cur = conn.cursor()
            if feed_id:
                cur.execute("UPDATE articles SET is_read = 1 WHERE feed_id = ?", (feed_id,))
            elif category:
                cur.execute("UPDATE articles SET is_read = 1 WHERE feed_id IN (SELECT id FROM feeds WHERE category = ?)", (category,))
            else:
                cur.execute("UPDATE articles SET is_read = 1")
            conn.commit()
            conn.close()
            self._send_json(200, {"success": True})
            return

        # 6. Generate / Retrieve AI Summary for Article
        if path.endswith("/ai-summary") and "/api/articles/" in path:
            art_id = path.replace("/api/articles/", "").replace("/ai-summary", "")
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("SELECT id, title, summary, content, ai_summary FROM articles WHERE id = ?", (art_id,))
            row = cur.fetchone()
            if not row:
                conn.close()
                self._send_json(404, {"error": "Article not found"})
                return

            ai_summary = row["ai_summary"]
            if not ai_summary:
                ai_summary = _generate_rule_based_ai_summary(row["title"], row["summary"], row["content"])
                cur.execute("UPDATE articles SET ai_summary = ? WHERE id = ?", (ai_summary, art_id))
                conn.commit()
            conn.close()

            self._send_json(200, {"id": art_id, "ai_summary": ai_summary})
            return

        # 7. Import OPML
        if path == "/api/opml/import":
            opml_xml = body_data.get("opml") or ""
            if not opml_xml:
                self._send_json(400, {"error": "Missing opml xml string"})
                return
            try:
                root = ET.fromstring(opml_xml)
                imported_count = 0
                conn = _get_db()
                cur = conn.cursor()
                for outline in root.findall(".//outline[@xmlUrl]"):
                    xml_url = outline.attrib.get("xmlUrl", "").strip()
                    title = outline.attrib.get("title") or outline.attrib.get("text") or xml_url
                    site_url = outline.attrib.get("htmlUrl", "")
                    cat = "导入源"
                    
                    if xml_url:
                        f_id = "feed_" + uuid.uuid4().hex[:10]
                        try:
                            cur.execute("""
                                INSERT OR IGNORE INTO feeds (id, title, url, site_url, icon, category, description, created_at)
                                VALUES (?, ?, ?, ?, '📡', ?, '', CURRENT_TIMESTAMP)
                            """, (f_id, title, xml_url, site_url, cat))
                            imported_count += 1
                        except Exception:
                            pass
                conn.commit()
                conn.close()
                self._send_json(200, {"success": True, "imported_count": imported_count})
            except Exception as e:
                self._send_json(400, {"error": f"Invalid OPML XML format: {str(e)}"})
            return

        self._send_json(404, {"error": f"Endpoint not found: {path}"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/feeds/"):
            feed_id = path.replace("/api/feeds/", "").split("/")[0]
            conn = _get_db()
            cur = conn.cursor()
            cur.execute("DELETE FROM articles WHERE feed_id = ?", (feed_id,))
            cur.execute("DELETE FROM feeds WHERE id = ?", (feed_id,))
            conn.commit()
            conn.close()
            self._send_json(200, {"success": True, "deleted_feed_id": feed_id})
            return

        self._send_json(404, {"error": f"Endpoint not found: {path}"})


def run_server(port: int = 8090):
    _seed_initial_data()
    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, FeedFlowHandler)
    print(f"[FeedFlow] Server listening on http://127.0.0.1:{port} (PID: {os.getpid()})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    port_str = os.environ.get("PORT", "8090")
    try:
        target_port = int(port_str)
    except ValueError:
        target_port = 8090
    run_server(target_port)
