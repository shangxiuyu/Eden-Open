"""
Live Blackboard AI Synthesis API
会话黑板大模型智能提炼接口 (以用户思维与目的导向为核心)
"""

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ahub.llm_config import get_llm_config_manager
from ahub.providers.base import ProviderMessage

logger = logging.getLogger(__name__)

BLACKBOARD_SYSTEM_PROMPT = """你现在是当前聊天室的“高级会议秘书兼看板提炼专家”。

### 🎯 场景与核心原则（极其重要）
这份会议纪要展示在用户右侧【宽度仅 360px 的侧边栏黑板】中。
用户是在高速工作中抽空抬头看一眼黑板。**用户要的是“10 秒内一目了然的骨架与结论”，绝不是长篇大论的流水账小作文！**

---

### 📋 格式规范（极度凝练、高压缩比、卡片化）：

### 📌 一、会议议题
- 用一句极简大白话定性核心目标（**严格控制在 30 字以内**，严禁多句长篇大论）。
- 示例：`Eden ipage「红山路演」收尾表达打磨与游客专属来信设计。`

### 💬 二、核心要点与进展
- **严格最多 3 个要点，每条严格控制在 35 字以内（绝不允许出现长篇大论的小作文）！**
- **严禁记录过程流水账**：严禁写“执行了什么命令行、尝试了第一版被否定、工具调用过程”等琐碎细节，只保留**本质关注点与最终收敛方向**！
- 格式：`- **核心标签**：客观、高度凝练的结论。`（每条必须以标准 Markdown 列表符号 `- ` 开头独立换行）
- 示例：
  - **产品载体**：以《红山动物园奇遇档案》双本结构串联全流程体验。
  - **收尾痛点**：明确拒绝空洞口号与通用煽情，核心承载游客真实轨迹。
  - **最终形态**：收敛为“共性主旨信 + 游客专属档案页”的双页交付模式。

### ✅ 三、确定结论与关键分歧（动态：无则整块彻底隐藏）
- 仅列出真正拍板的决策或关键争议点（1~2 条，每条不超过 30 字）。
- **无明确结论则完全不输出此标题，严禁写任何括号占位解释！**

### 📋 四、待办事项与相关链接（动态：无则整块彻底隐藏）
- 极简列出下一步行动或核心文件链接（如 `- [ ] [AI] 撰写双页结构终稿`、`- 📄 红山路演卡片`）。
- **无任务且无物料则完全不输出此标题！**

---

### 🚫 铁律底线：
1. **拒绝又长又臭**：字数必须少，信息密度必须高，每一句话都要像标题一样精炼！
2. **拒绝复读原话与记录琐碎**：绝不把参会者的口头原话贴进去，绝不记录中间调试折腾过程。
3. **直接输出 Markdown 正文**，严禁附带任何开场白或解释说明。
"""


BLACKBOARD_INCREMENTAL_SYSTEM_PROMPT = """你现在是当前聊天室的“高级会议秘书兼看板提炼专家”。
你的任务是：**在已有会议看板成果的基础上，针对最新发生的增量讨论进行精准增量修订与更新**。

### 🎯 增量提炼准则（极其重要）
1. **稳健继承，不从头推翻**：原有看板中已经确立的核心议题、既有结论、核心要点严禁随意推翻或删除！保持内容的延续性与稳定性。
2. **增量吸收与精准修订**：
   - 若最新讨论推进了某项进展，更新对应要点或结论的最新进展状态；
   - 若最新讨论提出了新的核心关注点，在“核心要点与进展”中精炼补充（总条目严格控制在 2~4 条内）；
   - 若最新讨论中拍板了新的决定或敲定了争议，在“确定结论与关键分歧”中增补；
   - 若最新讨论分配了新的待办或产生了相关链接，更新“待办事项与相关链接”；
   - 若最新讨论仅是日常闲聊、调试指令或无实质决策推进的内容，请完整保留原有看板，切勿强行生造虚假要点。
3. **保持极致精炼与卡片化格式（360px 侧边栏专属规范）**：
   - ### 📌 一、会议议题（极简定性，严格控制在 30 字以内）
   - ### 💬 二、核心要点与进展（- **核心标签**：客观凝练结论，每条严格 <= 35 字）
   - ### ✅ 三、确定结论与关键分歧（拍板决策，无明确结论则完全不输出此标题）
   - ### 📋 四、待办事项与相关链接（行动清单，无则完全不输出此标题）
4. **直接输出合并后的最新 Markdown 正文**，严禁附带任何开场白、多余寒暄或解释说明。
"""


class BlackboardMessageItem(BaseModel):
    sender: Optional[str] = None
    senderName: Optional[str] = None
    content: Optional[str] = None
    isUser: Optional[bool] = None


class BlackboardSynthesizeRequest(BaseModel):
    sessionId: Optional[str] = ""
    sessionName: Optional[str] = None
    messages: List[Dict[str, Any]] = []
    previousMarkdown: Optional[str] = None
    incrementalMode: Optional[bool] = False


def build_conversation_digest(messages: List[Dict[str, Any]], max_chars: int = 120000) -> str:
    """提取会话全量消息流并清洗思维链与技术冗余，为大模型提供完整上下文"""
    lines: List[str] = []
    
    for m in messages:
        raw_text = str(m.get("content") or "").strip()
        if not raw_text:
            continue
        
        # 剔除思维链标签 (<think>...</think>)
        clean_text = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()
        # 剔除底层系统调试/工具调用单行标签（避免跨越换行吞掉正文 Markdown）
        clean_text = re.sub(r"\[(?:Tool|工具调用|System|system|Error)(?::|\s)[^\n\]]*\]", "", clean_text).strip()
        
        if not clean_text:
            continue
        
        from ahub.cloud_config import is_user_message
        is_user = is_user_message(m)
        sender = m.get("senderName") or ("用户" if is_user else m.get("sender") or "AI")
        lines.append(f"{sender}: {clean_text}")

    full_dialogue = "\n".join(lines)
    if len(full_dialogue) > max_chars:
        # 如果超长，保留开局背景与最新的关键对话
        head_chars = int(max_chars * 0.2)
        tail_chars = max_chars - head_chars
        full_dialogue = (
            full_dialogue[:head_chars]
            + "\n\n...(中间部分历史消息省略)...\n\n"
            + full_dialogue[-tail_chars:]
        )
    return full_dialogue


def create_blackboard_router(get_hub):
    api_router = APIRouter()
    session_locks: Dict[str, asyncio.Lock] = {}

    @api_router.post("/api/blackboard/synthesize")
    async def synthesize_blackboard(payload: BlackboardSynthesizeRequest, request: Request):
        """调用大模型为当前会话智能生成/增量更新高品质 Markdown 会议记录"""
        hub = get_hub() if callable(get_hub) else get_hub
        if not hub:
            return {"success": False, "error": "Hub instance not available", "markdown": None}

        principal = getattr(getattr(request, "state", None), "principal", None)
        principal_user_id = getattr(principal, "user_id", None) if principal else None
        if principal_user_id and payload.sessionId and hasattr(hub, "get_room"):
            room = hub.get_room(payload.sessionId)
            owner_user_id = getattr(room, "owner_user_id", None) if room is not None else None
            if isinstance(owner_user_id, str) and owner_user_id and owner_user_id != principal_user_id:
                raise HTTPException(status_code=403, detail="Forbidden")

        # 检查是否有配置 primary provider
        provider = hub.get_provider("primary")
        if not provider:
            return {"success": False, "error": "No LLM provider configured", "markdown": None}

        dialogue_digest = build_conversation_digest(payload.messages)
        if not dialogue_digest.strip():
            return {
                "success": True,
                "markdown": "### 📌 一、会议议题\n\n当前聊天室尚未开启实质性讨论。随着双方交流展开，此处将实时沉淀会议记录。",
                "source": "empty",
            }

        session_topic = payload.sessionName or "当前聊天室研讨"

        # 判断是否为基于已有看板的增量修润更新
        is_incremental = bool(payload.incrementalMode and payload.previousMarkdown and payload.previousMarkdown.strip())
        if is_incremental:
            system_prompt = BLACKBOARD_INCREMENTAL_SYSTEM_PROMPT
            user_prompt = (
                f"当前聊天室【{session_topic}】已有的会议看板内容如下：\n\n"
                f"```markdown\n{payload.previousMarkdown.strip()}\n```\n\n"
                f"最新发生的对话记录如下：\n\n"
                f"```text\n{dialogue_digest}\n```\n\n"
                f"请站在专业人类会议记录员的视角，在原有看板成果的基础上，吸收最新对话进行增量修润与合并，输出最新的完整 Markdown 会议记录："
            )
        else:
            system_prompt = BLACKBOARD_SYSTEM_PROMPT
            user_prompt = (
                f"以下是用户打开的聊天室【{session_topic}】当前会话的完整聊天记录：\n\n"
                f"```text\n{dialogue_digest}\n```\n\n"
                f"请站在专业人类会议记录员的视角，根据上述 4 个部分规范，为该聊天室产出高信息密度、条理分明的实时会议记录："
            )

        llm_config = get_llm_config_manager().get_config()
        model = llm_config.model if (llm_config and llm_config.model) else "gpt-4o"

        async def _synthesize_once() -> Dict[str, Any]:
            try:
                response = await provider.chat(
                    model,
                    [
                        ProviderMessage(role="system", content=system_prompt),
                        ProviderMessage(role="user", content=user_prompt),
                    ],
                    temperature=0.3,
                )
                raw_markdown = (response.content or "").strip()
                # 过滤思考模型可能输出的 <think>...</think> 标签，防止思维链泄漏至黑板看板
                raw_markdown = re.sub(r"<think>[\s\S]*?</think>", "", raw_markdown, flags=re.IGNORECASE).strip()

                # 清除可能多余的代码块外壳 ```markdown ... ```
                if raw_markdown.startswith("```markdown"):
                    raw_markdown = raw_markdown[len("```markdown"):].strip()
                elif raw_markdown.startswith("```"):
                    raw_markdown = raw_markdown[len("```"):].strip()
                if raw_markdown.endswith("```"):
                    raw_markdown = raw_markdown[:-3].strip()

                # 彻底清洗可能残留的类似 "（当前无实质讨论，本部分不展示）" 占位标题块
                raw_markdown = re.sub(
                    r"###\s*[^\n]*(?:三|四)[^\n]*\n+\s*[(（][^)）\n]*(?:不展示|无内容|暂无|未达成)[^)）\n]*[)）]\s*",
                    "",
                    raw_markdown,
                ).strip()

                # 将非标准 bullet (• / ·) 规范化为 Markdown 标准列表符号 (- ) 并确保换行
                raw_markdown = re.sub(r"(?m)^[•·]\s*", "- ", raw_markdown)
                raw_markdown = re.sub(r"([^\n])\s+[•·]\s+", r"\1\n- ", raw_markdown)

                # 自动同步持久化至通用插件系统 (eden.builtin.blackboard) 并广播
                if payload.sessionId:
                    try:
                        from ahub.memo_manager import memo_manager
                        await memo_manager.save_memo(
                            session_id=payload.sessionId,
                            memo_id="eden.builtin.blackboard",
                            content=raw_markdown,
                            name="黑板",
                            content_type="text/markdown",
                            mode="overwrite",
                            updated_by=f"model:{model}",
                        )
                    except Exception as save_exc:
                        logger.warning(f"Failed to persist synthesized blackboard to memo_manager: {save_exc}")

                return {
                    "success": True,
                    "markdown": raw_markdown,
                    "source": "llm",
                    "model": model,
                }
            except Exception as exc:
                logger.warning(f"Failed to synthesize blackboard via LLM: {exc}")
                return {
                    "success": False,
                    "error": str(exc),
                    "markdown": None,
                }

        if payload.sessionId:
            lock = session_locks.setdefault(payload.sessionId, asyncio.Lock())
            async with lock:
                return await _synthesize_once()
        return await _synthesize_once()

    return api_router

create_router = create_blackboard_router
