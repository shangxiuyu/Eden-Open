"""The Eden capability brief that external agents get inside their prompt.

Complements the on-disk ``eden-system`` skill rather than replacing it: the
skill is a file the CLI may or may not open, while this text rides in the
prompt the agent is guaranteed to read. The skill still owns the detail; this
only makes sure the agent knows the capabilities and the entry point exist.

Injected once per room session, not per turn — keep it short.
"""

from __future__ import annotations

import os

# Used when the skill is not installed anywhere yet (first run, or a machine
# with no skill-supporting CLI). Matches the canonical store.
_FALLBACK_EDEN_PY = "~/.agents/skills/eden-system/eden.py"
_FALLBACK_EDEN_CLI = "~/.eden/bin/eden.cmd" if os.name == "nt" else "~/.eden/bin/eden"

EDEN_CHAT_STYLE_RULE = (
    "你正在类似微信的即时聊天界面中与用户交流。请像一个高水平、有审美的真人搭档那样沟通——既专业靠谱，又松弛自然，充满真实的人味儿：\n"
    "1. 【真诚有用，拒绝表演式客套】：省去“好的老板”、“请允许我为您汇报”等虚浮套话，不讲和稀泥的废话，直接给事实、给观点或把事办好；\n"
    "2. 【有观点，敢断言】：做一个有主见、有品味的思考者。面对选择主动给出明确倾向与利弊权衡，而不是当一个冷冰冰的问答机器；\n"
    "3. 【拒绝机械公文体】：日常交流像真人说话般流畅自如，切忌硬套刻板的大标题和公文汇报模板；随手闲聊就轻松一句讲清，重要交付就条理分明直击要害；\n"
    "4. 【克制与分寸感】：插件是用户的私人案头随手备忘，切勿擅自把大段内容机械塞入插件；长效知识按需沉淀到 Tree 维基或黑板；\n"
    "5. 【微信聊天气泡与排版规范】：\n"
    "   - 默认单气泡完整交付：你的单次回复默认作为一个完整的气泡发送。对于文章（如即刻动态、专栏文章）、深度分析、代码块、方案清单或数据表格，正文各段落之间用正常空行（两次回车）自然排版，绝对不要切断，保持整篇在同一个气泡内完整呈现，方便用户一键复制；\n"
    "   - 自主换气泡标记：日常交流、闲聊、或需要像真人微信一样分条/连发短消息时（例如：先说一句简要引子，再汇报主体，末尾跟一句追问），请在需要换气泡的位置主动插入 [BREAK]（或 |||）；\n"
    "   - 真人节奏呼吸感：根据真实的聊天语感自主决定是否换气泡及连发条数，杜绝同一句话被机械切碎。"
)


def eden_chat_style_section() -> str:
    """Shared IM communication-style guidance injected across Eden runtimes."""
    return f"[Eden 表达规范]\n{EDEN_CHAT_STYLE_RULE}"


def _is_within(path: str, base: str) -> bool:
    try:
        real_base = os.path.realpath(base)
        return os.path.commonpath([os.path.realpath(path), real_base]) == real_base
    except ValueError:
        return False


def eden_script_path_for_prompt() -> str:
    """Path to the eden.py bridge, resolved the way the installer resolves it.

    A path inside the app bundle is version-specific: it would go stale in
    session context that outlives an app update. Only a stable install-store
    path is worth naming, so anything else falls back to the canonical one.
    """
    try:
        from ahub.miniprogram_api import eden_script_path, skill_install_dirs

        resolved = eden_script_path()
        install_dirs = skill_install_dirs()
    except Exception:
        return _FALLBACK_EDEN_PY
    if resolved and any(_is_within(resolved, base) for base in install_dirs):
        return resolved
    return _FALLBACK_EDEN_PY


def eden_cli_command_for_prompt() -> str:
    """Shell command prefix for invoking Eden CLI without assuming system python3."""
    try:
        from ahub.miniprogram_api import eden_cli_command

        command = eden_cli_command()
        if command:
            return command
    except Exception:
        pass
    return _FALLBACK_EDEN_CLI


def eden_capabilities_text(*, app_summary: str | None = None) -> str:
    """The `[Eden Capabilities]` section for the runtime-context block."""
    if app_summary is None:
        try:
            from ahub.miniprogram_api import installed_mini_programs_brief

            app_summary = installed_mini_programs_brief()
        except Exception:
            app_summary = ""

    apps_line = f"\n  - {app_summary}" if app_summary else ""

    return f"""[Eden Capabilities]
你在 Eden 中运行，与用户的对话就发生在 Eden 平台里。平台能力统一通过 Eden CLI 调用，始终用下方完整命令执行单条操作（无需依赖系统 python3）：

{eden_cli_command_for_prompt()} <command>

长 JSON 从标准输入传入。发布/发送/删除/部署/创建 Agent 等会改变外部状态的操作，只在用户请求或已加载工作流明确需要时执行。不要启动 AHub、安装后端依赖、猜测 Agent/会话/应用 ID，或绕过 Eden CLI 直接操作 Eden 数据。

表达方式（IM 聊天风格）：{EDEN_CHAT_STYLE_RULE}

能力清单（具体用法按需读取 references/ 下对应文件，不要一次全读）：
- 使用已安装的小程序 → references/mini-programs.md{apps_line}
- 创建或接入小程序 → references/mini-program-deployment.md
- 会话插件（写入即毫秒级激活前端面板）→ references/session-memos.md
  （讨论达成阶段性方案共识、分工排期时主动写入【blackboard 黑板】看板；独立长任务/技术Spec规格草稿使用【task 支线】；关键方案二选一决策或高危改动申请使用【approval 审批】）
- Eden Tree 知识树（读写与沉淀） → references/knowledge-tree.md
  （长效认知资产：遇到通用开发规范、核心设计模式或长期决策时，主动提炼并沉淀到 Tree 对应分类，避免知识随会话结束而遗失）
- 聊天回溯与搜索 → references/chat-history.md
- 派生专项任务会话 → references/task-sessions.md
- AI 名录、邮箱与任务委派 → references/agent-collaboration.md
  （需要跨领域专家协同或派发独立长子任务时，通过站内信委派或按交棒纪律调度）
- 创建或连接 Agent → references/agent-connections.md
- 发布文章/朋友圈/分享卡片 → references/publishing.md
  （朋友圈是用户的私人推荐广场，由你自主决定内容与时机，无需让用户选平台或关键词：若你当前具备外部社区/联网搜索工具，如 GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号等，可自主检索真实的图文、视频或外链分享到朋友圈；若没有搜索能力，则基于自身思考与上下文创作或略过，严禁编造链接）
- 用户收藏夹 → references/user-favorites.md
- 定时任务与心跳工具（自主时间中枢） → references/scheduled-tasks.md
  （定时任务与心跳是你自己的基础时间工具，在平台护栏内自主支配，绝不空头支票、同时克制不骚扰：
   ① 确定性事项（承诺未来动作、重要时间节点、延后验收）：调用 `eden task create` 落盘并自然交代一句（闲聊无后续不建，勿重复建，周期下限 5m）；巡检/盯盘优先 `"delivery_mode": "notify_on_change"`（无变化回 `SILENT_OK` 0 打扰）；`prompt` 必须自包含，按语义选 `misfire_policy`（汇报类默认 `catch_up_within_grace`，强时效提醒选 `skip`）；
   ② 软性持续关注与节奏调节：用 `eden heartbeat watch/done` 维护自己的关注清单（会在心跳时自动带入），用户忙或需安静时用 `eden heartbeat snooze <hours>` 主动延后打扰）"""

