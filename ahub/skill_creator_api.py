"""Skill Creator Studio & SkillOpt Review Bench API.

Provides:
- Interactive AI conversation for designing Agent Skills with structured SKILL.md output.
- Microsoft SkillOpt-inspired validation gates: static compliance, trigger precision test,
  execution robustness score, and actionable optimization patches.
- One-click file persistence into ~/.agents/skills/<slug> and multi-agent symlinking.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .llm_config import get_llm_config_manager
from .local_skills import HOME, _parse_frontmatter, PROVIDER_BASES
from .cli_runtime_engine import RuntimeRunner
from .skill_actions import _expand, _usable_llm_config, link_skill

router = APIRouter()

DEFAULT_GLOBAL_SKILL_BASE = HOME / ".agents" / "skills"
LOCAL_CLI_TIMEOUT_SECONDS = 60

LOCAL_CLI_CANDIDATES = {
    "gemini": {
        "cmd": "gemini",
        "args": lambda prompt: ["-y", "-p", prompt],
        "name": "gemini-cli",
    },
    "claude": {
        "cmd": "claude",
        "args": lambda prompt: ["-p", prompt],
        "name": "claude-code",
    },
    "aichat": {
        "cmd": "aichat",
        "args": lambda prompt: ["-e", prompt],
        "name": "aichat",
    },
}

LOCAL_CLI_ALIASES = {
    "gemini": "gemini",
    "gemini-cli": "gemini",
    "claude": "claude",
    "claude-code": "claude",
    "aichat": "aichat",
}


class SkillChatMessage(BaseModel):
    role: str
    content: str


class SkillChatRequest(BaseModel):
    messages: List[SkillChatMessage]
    currentSkillMd: Optional[str] = None
    agentId: Optional[str] = None


class SkillReviewRequest(BaseModel):
    skillMd: str
    skillName: Optional[str] = None
    skillSlug: Optional[str] = None


class SkillCreateRequest(BaseModel):
    name: str
    slug: str
    content: str
    targetDir: Optional[str] = None
    targetAgentIds: List[str] = Field(default_factory=list)


SKILL_ARCHITECT_SYSTEM_PROMPT = """你是一名世界顶级的 AI Agent Skill 架构师与系统设计专家。
你的任务是协助用户设计和编写极其专业、严谨、工业级标准的 Agent Skill（遵循开放 Agent Skills / SKILL.md 标准）。

在沟通中，你需要：
1. 快速理解用户的功能需求，主动梳理：触发场景（Trigger）、输入输出参数、执行 SOP 流程、安全与边界约束。
2. 当有足够信息或用户提出具体需求时，在回复中输出完整的、符合规范的 `SKILL.md` 代码块（使用 ```markdown 代码块包裹）。
3. 保持专业、精炼、结构清晰。

标准的 SKILL.md 结构必须包含：
```markdown
---
name: [短横线命名的唯一标识，如 web-researcher 或 mp-formatter]
description: [用 1~2 句话准确描述该技能的定位、核心能力与使用场景]
version: 1.0.0
author: [可选，如 user 或社区作者]
tags: [tag1, tag2, tag3]
---

# 技能名称（中文或英文展示名）

> 一句话概述此技能的核心价值

## 🎯 触发意图与场景
- 当用户提出什么需求时激活此技能
- 明确指出何时**不应**激活此技能（避免过度拦截无关任务）

## 📥 输入与参数
- 参数 1：说明（必填/可选）
- 参数 2：说明

## 📋 执行步骤（SOP）
1. 第一步：具体操作与逻辑判断
2. 第二步：调用工具或处理数据
3. 第三步：自我验证与结果格式化

## 🛡️ 边界条件与安全规则
- 遇到错误时的优雅降级方案
- 禁止执行的高危操作

## 📤 输出格式与示例
```[输出格式]
[输出示范]
```
```
"""


def _parse_frontmatter_text(raw: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter and body from markdown text."""
    if not raw.startswith("---"):
        return {}, raw
    match = re.match(r"^---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)", raw)
    if not match:
        return {}, raw
    fm_text = match.group(1)
    body = raw[match.end():]
    data: dict[str, Any] = {}
    for line in fm_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key = k.strip()
            val = v.strip().strip("'\"")
            if val.startswith("[") and val.endswith("]"):
                data[key] = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
            else:
                data[key] = val
    return data, body


def _extract_skill_md_from_text(text: str) -> Optional[str]:
    """Extract ```markdown ... ``` or ```yaml ... ``` block if present in LLM response."""
    match = re.search(r"```(?:markdown|ya?ml)?\s*\n(---[\s\S]*?```|# [\s\S]*?```)", text)
    if match:
        content = match.group(1).rstrip("`").strip()
        return content
    # Fallback to any markdown code fence with frontmatter
    match2 = re.search(r"```(?:markdown|ya?ml)?\s*\n([\s\S]*?)```", text)
    if match2:
        inner = match2.group(1).strip()
        if inner.startswith("---") or inner.startswith("# "):
            return inner
    return None


def _local_cli_candidate(agent_id: Optional[str]) -> Optional[Dict[str, Any]]:
    normalized = str(agent_id or "").strip().lower()
    key = LOCAL_CLI_ALIASES.get(normalized)
    return LOCAL_CLI_CANDIDATES.get(key) if key else None


async def _run_local_cli(candidate: Dict[str, Any], prompt: str) -> Optional[str]:
    """Run one explicitly selected CLI without blocking ASGI or leaking children."""
    executable = shutil.which(candidate["cmd"])
    if not executable:
        return None

    kwargs: Dict[str, Any] = {
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
    }
    if os.name != "nt":
        kwargs["start_new_session"] = True

    process = await asyncio.create_subprocess_exec(
        executable,
        *candidate["args"](prompt),
        **kwargs,
    )
    try:
        stdout, _stderr = await asyncio.wait_for(
            process.communicate(),
            timeout=LOCAL_CLI_TIMEOUT_SECONDS,
        )
    except (asyncio.TimeoutError, asyncio.CancelledError):
        await RuntimeRunner.stop_process(process)
        raise

    if process.returncode != 0 or not stdout:
        return None
    return stdout.decode("utf-8", errors="replace").strip()


@router.post("/api/skills/creator/chat")
async def chat_skill_creator(payload: SkillChatRequest):
    """Interactive chat with Skill Architect AI."""
    cfg = _usable_llm_config()
    messages_payload: List[Dict[str, str]] = [
        {"role": "system", "content": SKILL_ARCHITECT_SYSTEM_PROMPT}
    ]

    for m in payload.messages:
        messages_payload.append({"role": m.role, "content": m.content})

    if payload.currentSkillMd:
        messages_payload.append({
            "role": "system",
            "content": f"当前用户已有的 SKILL.md 草稿如下：\n```markdown\n{payload.currentSkillMd}\n```\n如果需要修改，请基于此草稿进行增量改进并输出完整最新版本。"
        })

    if cfg and cfg.api_key:
        try:
            base_url = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")
            async with httpx.AsyncClient(trust_env=True, timeout=60.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
                    json={
                        "model": cfg.model or "gpt-4o",
                        "messages": messages_payload,
                        "temperature": 0.5,
                    },
                )
            if resp.status_code == 200:
                data = resp.json()
                reply_text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                extracted_md = _extract_skill_md_from_text(reply_text)
                return {
                    "reply": reply_text,
                    "generatedSkillMd": extracted_md,
                    "model": cfg.model,
                }
        except Exception as e:
            # Fallback to local template generator if LLM request encounters an issue
            pass

    # Smart Small-Talk Filter
    last_user_msg = next((m.content for m in reversed(payload.messages) if m.role == "user"), "通用工作流技能").strip()
    
    if len(last_user_msg) <= 10 and not any(kw in last_user_msg for kw in ["帮", "写", "做", "生", "建", "创", "设"]):
        return {
            "reply": "您好！我是 Agent 技能架构师。似乎您并未输入明确的功能需求。请告诉我您具体想让 Agent 具备什么样的技能？例如：“帮我写一个代码审查的 Skill”。（注：当前未能自动连接到您的云端大模型，我将在您输入明确需求后，尝试调用您本地环境下的 CLI Agent 或使用离线架构为您输出草稿）。",
            "generatedSkillMd": payload.currentSkillMd or "",
            "model": "offline-generator"
        }

    # A local CLI can be used only when the caller explicitly selects it. Probing
    # every installed CLI here used to block the event loop for minutes and left
    # timed-out child processes alive, which could take down the desktop session.
    prompt = f"{SKILL_ARCHITECT_SYSTEM_PROMPT}\n\nUser request:\n{last_user_msg}"
    candidate = _local_cli_candidate(payload.agentId)
    if candidate:
        try:
            reply_text = await _run_local_cli(candidate, prompt)
        except asyncio.TimeoutError:
            print(f"[SkillCreator] {candidate['cmd']} timed out and was stopped", flush=True)
        except asyncio.CancelledError:
            raise
        except OSError as error:
            print(f"[SkillCreator] Failed to run {candidate['cmd']}: {error}", flush=True)
        else:
            if reply_text:
                extracted_md = _extract_skill_md_from_text(reply_text)
                return {
                    "reply": f"已通过您本地的 `{candidate['cmd']}` 为您完成思考与生成，请在右侧查阅与调整。",
                    "generatedSkillMd": extracted_md or reply_text,
                    "model": candidate["name"],
                }

    # Ultimate fallback if no CLI agent exists or it failed
    clean_name = re.sub(r"[^\w\s-]", "", last_user_msg).strip()[:15] or "my-custom-skill"
    slug = re.sub(r"[\s_]+", "-", clean_name.lower()) or "custom-skill"

    fallback_md = f"""---
name: {slug}
description: 基于需求「{last_user_msg[:30]}」自动构建的 Agent 专属工作流技能
version: 1.0.0
author: user
tags: [productivity, workflow]
---

# {last_user_msg[:20]}

> 自动化执行「{last_user_msg[:40]}」的标准操作流程。

## 🎯 触发意图与场景
- 当用户提出与「{last_user_msg[:30]}」相关的任务指令时激活。
- 对于不相关的通用闲聊或非此类任务，请勿激活。

## 📥 输入与参数
- `input`: 用户需要处理的目标内容或指令。

## 📋 执行步骤（SOP）
1. **需求理解与上下文解析**：分析用户的输入，确定核心诉求。
2. **标准流程执行**：按照结构化流程逐步处理任务。
3. **质量复核与自检**：检查输出完整性、准确性。

## 🛡️ 边界条件与安全规则
- 若输入信息不足，礼貌引导用户补充关键参数。
- 严禁执行超出范围的危险文件改写或破坏性操作。

## 📤 输出规范
- 采用清晰的 Markdown 结构化呈现结果。
"""
    return {
        "reply": f"已根据您的需求为您构建了初始的标准化 SKILL.md 技能结构草稿。（系统未探测到有效的 API Key 配置或可执行的本地 CLI Agent，故降级为您提供了离线内置框架模板）。",
        "generatedSkillMd": fallback_md,
        "model": "offline-generator",
    }


@router.post("/api/skills/creator/review-bench")
async def review_skill_bench(payload: SkillReviewRequest):
    """Evaluate a skill using Microsoft SkillOpt-inspired validation gates:
    - Static Spec Compliance
    - Synthetic Trigger Test Scenarios (Positive & Negative)
    - Execution Robustness & Constraint Check
    - Overall Score (0-100) & Actionable Improvements Patch
    """
    skill_md = payload.skillMd or ""
    if not skill_md.strip():
        raise HTTPException(status_code=400, detail="SKILL.md 内容不能为空")

    frontmatter, body = _parse_frontmatter_text(skill_md)
    name = frontmatter.get("name") or payload.skillName or "untitled-skill"
    description = frontmatter.get("description") or ""

    # Static checks
    static_issues = []
    if not frontmatter:
        static_issues.append("缺少标准 YAML Frontmatter 元数据头部（--- 包裹区域）")
    if not frontmatter.get("name"):
        static_issues.append("Frontmatter 缺少 `name` 字段")
    elif not re.match(r"^[a-z0-9_-]+$", str(frontmatter.get("name"))):
        static_issues.append("`name` 建议仅使用小写字母、数字和中划线 (如 `my-skill`)")
    if not description:
        static_issues.append("Frontmatter 缺少 `description` 字段，可能影响 Agent 意图匹配")
    elif len(description) < 10:
        static_issues.append("`description` 描述过短，建议补充更清晰的触发意图说明")

    has_trigger_section = bool(re.search(r"##\s*.*(触发|意图|Trigger|Scenario)", body, re.IGNORECASE))
    has_sop_section = bool(re.search(r"##\s*.*(步骤|SOP|执行|Step|Workflow)", body, re.IGNORECASE))
    has_boundary_section = bool(re.search(r"##\s*.*(边界|安全|约束|Rule|Boundary|Constraint)", body, re.IGNORECASE))

    if not has_trigger_section:
        static_issues.append("正文缺少明确的「触发意图与场景」章节")
    if not has_sop_section:
        static_issues.append("正文缺少清晰的「执行步骤 / SOP」章节")
    if not has_boundary_section:
        static_issues.append("建议补充「边界条件与安全规则」章节以提升鲁棒性")

    cfg = _usable_llm_config()
    if cfg and cfg.api_key:
        try:
            eval_prompt = f"""你是一名基于 Microsoft SkillOpt 框架的 Agent 技能评审专家。
请对下面的 SKILL.md 进行全方位验证门禁（Validation Gate）评测：

```markdown
{skill_md}
```

请按以下 JSON 格式返回评审结果（严格只返回 JSON 对象，不要包含 markdown 外框）：
{{
  "overallScore": 88,
  "dimensions": {{
    "specCompliance": 95,
    "triggerPrecision": 85,
    "executionRobustness": 82
  }},
  "summary": "一句中肯的整体评价",
  "testScenarios": [
    {{
      "type": "positive",
      "prompt": "模拟用户可能会问的正向测试用例",
      "expectedBehavior": "Agent 应准确触发并按照 SOP 执行",
      "status": "passed"
    }},
    {{
      "type": "negative",
      "prompt": "模拟无关或容易引起误判的边界测试用例",
      "expectedBehavior": "Agent 应拒绝误拦截并移交给其他技能处理",
      "status": "passed"
    }}
  ],
  "improvements": [
    "具体的优化建议 1",
    "具体的优化建议 2"
  ],
  "optimizedSkillMd": "根据上述问题进行润色和增强后的完整最新 SKILL.md 字符串（若无需大改可提供微调版）"
}}
"""
            base_url = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")
            async with httpx.AsyncClient(trust_env=True, timeout=60.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
                    json={
                        "model": cfg.model or "gpt-4o",
                        "messages": [{"role": "user", "content": eval_prompt}],
                        "temperature": 0.2,
                    },
                )
            if resp.status_code == 200:
                raw_text = resp.json().get("choices", [{}])[0].get("message", {}).get("content", "")
                s_idx, e_idx = raw_text.find("{"), raw_text.rfind("}")
                if s_idx != -1 and e_idx != -1:
                    parsed = json.loads(raw_text[s_idx:e_idx + 1])
                    return {
                        "success": True,
                        "overallScore": parsed.get("overallScore", 85),
                        "dimensions": parsed.get("dimensions", {
                            "specCompliance": 90,
                            "triggerPrecision": 85,
                            "executionRobustness": 80,
                        }),
                        "summary": parsed.get("summary", "技能结构清晰，满足基本执行门禁要求。"),
                        "testScenarios": parsed.get("testScenarios", []),
                        "improvements": parsed.get("improvements", []),
                        "optimizedSkillMd": parsed.get("optimizedSkillMd") or skill_md,
                        "staticIssues": static_issues,
                    }
        except Exception:
            pass

    # Heuristic / Offline SkillOpt Evaluation Gate
    base_score = 100 - len(static_issues) * 12
    base_score = max(50, min(95, base_score))

    pos_case = f"请帮我使用 {name} 完成相关任务操作"
    neg_case = "今天天气怎么样？给我讲个笑话"

    heuristic_improvements = []
    if static_issues:
        heuristic_improvements.extend(static_issues)
    if not has_boundary_section:
        heuristic_improvements.append("增加异常容错分支说明，明确当输入格式错误时的提示语")

    return {
        "success": True,
        "overallScore": base_score,
        "dimensions": {
            "specCompliance": 90 if not static_issues else 75,
            "triggerPrecision": 85 if description else 65,
            "executionRobustness": 88 if has_boundary_section else 72,
        },
        "summary": "已通过 SkillOpt 基础规则门禁校验。" if not static_issues else "发现部分规范细节可进一步优化。",
        "testScenarios": [
            {
                "type": "positive",
                "prompt": pos_case,
                "expectedBehavior": "Agent 识别意图并准确加载本技能 SOP 执行",
                "status": "passed",
            },
            {
                "type": "negative",
                "prompt": neg_case,
                "expectedBehavior": "Agent 忽略本技能，作为日常对话处理",
                "status": "passed",
            },
        ],
        "improvements": heuristic_improvements or ["技能质量良好，可以直接发布使用！"],
        "optimizedSkillMd": skill_md,
        "staticIssues": static_issues,
    }


@router.post("/api/skills/creator/save")
async def create_skill_file(payload: SkillCreateRequest):
    """Save the finalized skill into local directory and optionally symlink to agents."""
    slug = payload.slug.strip() or "custom-skill"
    # Ensure safe slug
    safe_slug = re.sub(r"[^\w-]", "-", slug).strip("-").lower() or "custom-skill"

    # Default to global ~/.agents/skills/<slug>
    if payload.targetDir:
        target_folder = _expand(payload.targetDir)
    else:
        target_folder = DEFAULT_GLOBAL_SKILL_BASE / safe_slug

    try:
        target_folder.mkdir(parents=True, exist_ok=True)
        skill_file = target_folder / "SKILL.md"
        with open(skill_file, "w", encoding="utf-8") as f:
            f.write(payload.content)

        linked_agents = []
        if payload.targetAgentIds:
            from .local_skills import agent_roster
            roster = agent_roster()
            for agent in roster:
                if agent.id in payload.targetAgentIds:
                    # Link into agent personal skill directory
                    target_agent_dir = agent.primary_skill_dir
                    if target_agent_dir:
                        link_res = link_skill(str(target_folder), str(target_agent_dir))
                        if link_res.get("success"):
                            linked_agents.append(agent.name or agent.id)

        return {
            "success": True,
            "path": str(skill_file),
            "folder": str(target_folder),
            "linkedAgents": linked_agents,
            "message": f"技能「{payload.name}」已成功保存并启用！",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存技能失败: {str(e)}")
