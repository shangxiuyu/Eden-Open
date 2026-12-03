"""Curated DeepSeek Harness package catalog and manifest resolver.

The catalog deliberately distinguishes a runnable composition preset from a
real DSH package. A package may be present in the installed Harness source
tree while still being unavailable to Eden until an isolated adapter exists.
"""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from typing import Any


CORE_PLUGIN_ID = "eden.harness-core"
WORKSPACE_PLUGIN_ID = "eden.harness-workspace"
CONVERSATION_PLUGIN_ID = "eden.harness-conversation"
MEMORY_PLUGIN_ID = "eden.harness-memory"
DEFAULT_OPTIONAL_PLUGIN_IDS = (WORKSPACE_PLUGIN_ID,)
PLUGIN_CATEGORIES = (
    "core",
    "interface",
    "memory",
    "tools",
    "workflow",
    "runtime",
    "integrations",
    "governance",
)
PRESET_PLUGIN_IDS = frozenset(
    {
        "dsh.standard-tools",
        "dsh.ptc-runtime",
        "dsh.persistent-terminal",
        "dsh.cordis-lab",
    }
)
DSH_REPOSITORY = "https://github.com/deepseek-ai/deepseek-harness"
DSH_VERSION = "0.1.0-rc.8"


class HarnessPluginError(ValueError):
    """Raised when a profile revision cannot be resolved safely."""


_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": CORE_PLUGIN_ID,
        "version": "1.0.0",
        "name": "Eden Harness Core",
        "description": "房间会话映射、身份、取消、持久化与原生聊天兜底。",
        "category": "core",
        "tags": ["会话", "身份", "持久化"],
        "trust": "eden-protected",
        "availability": "available",
        "availabilityNote": "Eden 运行所必需，始终启用。",
        "protected": True,
        "effects": {"preset": "standard"},
        "uiContributions": [],
    },
    {
        "id": "dsh.standard-tools",
        "version": "1.0.0",
        "name": "标准工具",
        "description": "完整编码工具与默认 DeepSeek Harness 工作流。",
        "category": "runtime",
        "tags": ["编码", "默认"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {"preset": "standard"},
        "uiContributions": [],
    },
    {
        "id": "dsh.ptc-runtime",
        "version": "1.0.0",
        "name": "PTC 代码编排",
        "description": "启用 Worker Thread 代码运行时与代码编排工作流。",
        "category": "runtime",
        "tags": ["代码编排", "Worker Thread"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {"preset": "code"},
        "uiContributions": [],
    },
    {
        "id": "dsh.persistent-terminal",
        "version": "1.0.0",
        "name": "持久终端",
        "description": "启用持久终端与编辑器会话的精简工作流。",
        "category": "runtime",
        "tags": ["终端", "编辑器"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {"preset": "minimal"},
        "uiContributions": [],
    },
    {
        "id": "dsh.cordis-lab",
        "version": "1.0.0",
        "name": "Cordis 实验室",
        "description": "启用当前已验证的 Cordis 创作工作流。",
        "category": "runtime",
        "tags": ["创作", "实验"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {"preset": "cordis"},
        "uiContributions": [],
    },
    {
        "id": WORKSPACE_PLUGIN_ID,
        "version": "1.0.0",
        "name": "Harness 工作台",
        "description": "在 Eden 中提供 Profile、能力、市场与界面贡献工作台。",
        "category": "interface",
        "tags": ["Profile", "工作台"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [
            {
                "pluginId": WORKSPACE_PLUGIN_ID,
                "slot": "workspace.panel",
                "kind": "harness-workspace",
                "title": "Harness 工作台",
            }
        ],
    },
    {
        "id": CONVERSATION_PLUGIN_ID,
        "version": "1.0.0",
        "name": "Harness 官方对话界面",
        "description": "接管 Eden 主聊天区域，提供包含思考过程折叠、工具执行活动流与交付产物看板的 DeepSeek 官方风格工作台。",
        "category": "interface",
        "tags": ["官方 UI", "主区工作台", "思考链", "工具流", "产物看板"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "安装后自动接管主视口，亦可随时在工作台中一键切回原生聊天。",
        "protected": False,
        "effects": {},
        "uiContributions": [
            {
                "pluginId": CONVERSATION_PLUGIN_ID,
                "slot": "conversation.surface",
                "kind": "harness-conversation",
                "title": "Harness 对话",
            }
        ],
    },
    {
        "id": MEMORY_PLUGIN_ID,
        "version": "1.0.0",
        "name": "智能记忆与会话策略",
        "description": "长对话自动压缩、首轮精准标题提炼、用户意图捕获与默认提示词注入。",
        "category": "memory",
        "tags": ["长上下文压缩", "智能标题", "提示词注入", "记忆"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可立即用于新的 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.ui.artifact-sidebar",
        "version": "0.1.0",
        "name": "产物侧栏",
        "description": "把文件、代码、图表和交付结果从聊天记录中提取到专用侧栏。",
        "category": "interface",
        "tags": ["文件", "代码", "产物"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "正在接入受控的 Eden 界面槽位，暂不能安装。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.ui.message-rail",
        "version": "0.1.0",
        "name": "消息导航轨",
        "description": "按任务节点和消息轮次浏览长对话，快速回到关键上下文。",
        "category": "interface",
        "tags": ["长对话", "导航", "任务"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "正在接入受控的 Eden 界面槽位，暂不能安装。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.memory.project",
        "version": "0.1.0",
        "name": "项目记忆",
        "description": "为工作区保存任务、决策、约定与关键上下文，并让用户可查看和清理。",
        "category": "memory",
        "tags": ["工作区", "长期上下文", "可管理"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成专用运行时适配后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.memory.user",
        "version": "0.1.0",
        "name": "用户偏好记忆",
        "description": "保存用户允许保留的沟通偏好与长期设置，不混入项目记忆。",
        "category": "memory",
        "tags": ["偏好", "隐私", "可删除"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成专用运行时适配后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.tools.workspace-files",
        "version": "0.1.0",
        "name": "工作区文件",
        "description": "让 Harness 在授权范围内检索、引用和说明工作区文件。",
        "category": "tools",
        "tags": ["文件", "引用", "本地"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成最小权限工具桥接后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.workflow.task-plan",
        "version": "0.1.0",
        "name": "任务规划",
        "description": "把复杂请求拆为可追踪的任务、检查点和交付物。",
        "category": "workflow",
        "tags": ["计划", "任务", "交付"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成 Harness 任务协议后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.integrations.git-context",
        "version": "0.1.0",
        "name": "Git 上下文",
        "description": "把仓库状态、分支和变更摘要以受控上下文提供给 Harness。",
        "category": "integrations",
        "tags": ["Git", "代码库", "变更"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成仓库权限边界后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
    {
        "id": "eden.governance.tool-approval",
        "version": "0.1.0",
        "name": "工具审批",
        "description": "在文件修改、终端命令和外部操作前提供可审计的授权确认。",
        "category": "governance",
        "tags": ["审批", "权限", "审计"],
        "trust": "eden-curated",
        "availability": "unavailable",
        "availabilityNote": "需要完成跨工具的授权协议后才能启用。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
    },
)


def _source(
    *,
    kind: str,
    directory: str,
    package_name: str | None = None,
    host: bool = True,
    client: bool = False,
) -> dict[str, Any]:
    """Describe the concrete source behind a catalog item."""
    result: dict[str, Any] = {
        "kind": kind,
        "repository": DSH_REPOSITORY,
        "directory": directory,
        "version": DSH_VERSION,
        "entrypoints": {"host": host, "client": client},
    }
    if package_name is not None:
        result["packageName"] = package_name
    return result


def _decorate_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Attach the DSH/Eden artifact boundary to legacy catalog rows."""
    item = deepcopy(entry)
    plugin_id = item["id"]
    if plugin_id in PRESET_PLUGIN_IDS:
        preset = item["effects"]["preset"]
        item.update(
            {
                "artifactKind": "preset",
                "installMode": "composition",
                "source": _source(
                    kind="dsh-monorepo",
                    directory=f"apps/cli/config/agent-presets/{preset}",
                    package_name="@deepseek-ai/dsh-agent-presets",
                ),
                "sourceNote": "这是一个 agent.cordis.yml 预设，不是单个 Cordis 插件包。",
            }
        )
    elif plugin_id == CORE_PLUGIN_ID:
        item.update(
            {
                "artifactKind": "eden-adapter",
                "installMode": "protected",
                "source": {
                    "kind": "eden-local",
                    "repository": None,
                    "directory": "ahub/deepseek_harness.py",
                    "version": item["version"],
                    "entrypoints": {"host": True, "client": False},
                },
                "sourceNote": "Eden 保护层，不对应可替换的第三方 DSH 包。",
            }
        )
    elif plugin_id == WORKSPACE_PLUGIN_ID:
        item.update(
            {
                "artifactKind": "eden-adapter",
                "installMode": "composition",
                "source": {
                    "kind": "eden-local",
                    "repository": None,
                    "directory": "ahub/frontend/src/client/components/layout/DeepSeekHarnessWorkspace.tsx",
                    "version": item["version"],
                    "entrypoints": {"host": True, "client": True},
                },
                "sourceNote": "Eden 自有声明式界面适配器，不是任意 React 组件注入。",
            }
        )
    elif plugin_id == CONVERSATION_PLUGIN_ID:
        item.update(
            {
                "artifactKind": "eden-adapter",
                "installMode": "composition",
                "source": {
                    "kind": "eden-local",
                    "repository": DSH_REPOSITORY,
                    "directory": "ahub/frontend/src/client/components/layout/HarnessConversationSurface.tsx",
                    "version": item["version"],
                    "entrypoints": {"host": False, "client": True},
                },
                "sourceNote": "受控适配 @deepseek-ai/dsh-client-ui-conversation 的会话与工具活动模型；不执行外部 React 代码。",
            }
        )
    elif plugin_id == MEMORY_PLUGIN_ID:
        item.update(
            {
                "artifactKind": "eden-adapter",
                "installMode": "composition",
                "source": {
                    "kind": "eden-local",
                    "repository": DSH_REPOSITORY,
                    "directory": "packages/session",
                    "version": item["version"],
                    "entrypoints": {"host": True, "client": False},
                },
                "sourceNote": "智能记忆与上下文策略适配器，内置 session-compaction、智能标题与提示词注入。",
            }
        )
    else:
        item.update(
            {
                "artifactKind": "eden-roadmap",
                "installMode": "none",
                "source": {
                    "kind": "eden-roadmap",
                    "repository": None,
                    "directory": None,
                    "version": item["version"],
                    "entrypoints": {"host": False, "client": False},
                },
                "sourceNote": "这是 Eden 规划中的能力适配器，当前不对应已接入的 DSH package。",
            }
        )
    return item


_PACKAGE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "dsh.package.tool-fs",
        "version": DSH_VERSION,
        "name": "DSH 文件工具包",
        "description": "DeepSeek Harness 官方文件读写、编辑与图片读取工具包。",
        "category": "tools",
        "tags": ["DSH package", "Cordis", "文件", "Host"],
        "trust": "dsh-official",
        "availability": "unavailable",
        "availabilityNote": "已识别为真实 DSH package，但 Eden 尚未提供独立包安装与隔离运行适配。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "dsh-package",
        "installMode": "none",
        "source": _source(
            kind="dsh-monorepo",
            directory="packages/fs/tool-fs",
            package_name="@deepseek-ai/dsh-tool-fs",
        ),
        "sourceNote": "一个可执行 Cordis 插件 package，依赖 ctx.fs、tools 等宿主服务。",
    },
    {
        "id": "dsh.package.tool-fs-search",
        "version": DSH_VERSION,
        "name": "DSH 文件搜索工具包",
        "description": "DeepSeek Harness 官方 glob/grep 文件搜索工具包。",
        "category": "tools",
        "tags": ["DSH package", "Cordis", "搜索", "Host"],
        "trust": "dsh-official",
        "availability": "unavailable",
        "availabilityNote": "需要随受控 Harness worker 一起装配，不能直接注入当前共享进程。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "dsh-package",
        "installMode": "none",
        "source": _source(
            kind="dsh-monorepo",
            directory="packages/fs/tool-fs-search",
            package_name="@deepseek-ai/dsh-tool-fs-search",
        ),
        "sourceNote": "一个独立 DSH 工具 package，不等同于 GitHub 仓库本身。",
    },
    {
        "id": "dsh.package.skill-filesystem",
        "version": DSH_VERSION,
        "name": "DSH 文件技能提供器",
        "description": "从工作区和用户目录发现、加载 Harness Skill 内容。",
        "category": "workflow",
        "tags": ["DSH package", "Skill", "Provider", "Host"],
        "trust": "dsh-official",
        "availability": "unavailable",
        "availabilityNote": "Skill package 已识别，但 Eden 尚未建立 Profile 级 Skill provider 适配。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "dsh-package",
        "installMode": "none",
        "source": _source(
            kind="dsh-monorepo",
            directory="packages/skill/skill-filesystem",
            package_name="@deepseek-ai/dsh-skill-filesystem",
        ),
        "sourceNote": "Skill 是可发现的指令资源体系，不等同于 Cordis runtime plugin。",
    },
    {
        "id": "dsh.package.ui-conversation",
        "version": DSH_VERSION,
        "name": "DSH Conversation UI",
        "description": "官方浏览器对话壳、消息流、输入区与会话视图插件。",
        "category": "interface",
        "tags": ["DSH package", "UI", "Client", "Slot"],
        "trust": "dsh-official",
        "availability": "unavailable",
        "availabilityNote": "需要 DSH client bundle、dsh.client 声明和 Eden UI slot 适配，当前仅展示来源。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "dsh-package",
        "installMode": "none",
        "source": _source(
            kind="dsh-monorepo",
            directory="packages/client/ui-conversation",
            package_name="@deepseek-ai/dsh-client-ui-conversation",
            client=True,
        ),
        "sourceNote": "这是带 browser client half 的 UI package，不是可直接加载的 React 仓库。",
    },
    {
        "id": "dsh.package.ui-deliverables",
        "version": DSH_VERSION,
        "name": "DSH 交付物 UI",
        "description": "官方产物列表、可点击文件引用与对话尾部 UI 扩展。",
        "category": "interface",
        "tags": ["DSH package", "UI", "Client", "Slot"],
        "trust": "dsh-official",
        "availability": "unavailable",
        "availabilityNote": "等待 Eden 对 DSH client slot 和远程服务协议完成适配。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "dsh-package",
        "installMode": "none",
        "source": _source(
            kind="dsh-monorepo",
            directory="packages/client/ui-deliverables",
            package_name="@deepseek-ai/dsh-client-ui-deliverables",
            client=True,
        ),
        "sourceNote": "它由 Host prompt 侧和 browser slot 侧共同组成。",
    },
)

_COMMUNITY_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "community.subagent-router",
        "version": "1.2.0",
        "name": "智能子代理路由与委托器",
        "description": "主 Agent 遇到耗时深研或长任务时，自动派出短上下文独立子智能体，干净交付结果，防止主会话被垃圾污染。",
        "category": "workflow",
        "tags": ["子代理", "路由委托", "短上下文", "防刷屏"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/XMoon/dsh-subagent-router",
            "directory": "packages/subagent-router",
            "version": "1.2.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 XMoon/dsh-subagent-router 的智能子智能体派发能力。",
    },
    {
        "id": "community.task-runner",
        "version": "1.1.0",
        "name": "任务拆解与子代理流水线",
        "description": "复杂任务先拆解为多个独立子任务，在后台并行分配给子代理执行并由主 Agent 验收合并。",
        "category": "workflow",
        "tags": ["任务拆解", "并行流水线", "子任务分配", "多智能体"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/weixshaw/dsh-plugin-task-runner",
            "directory": "packages/task-runner",
            "version": "1.1.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 weixshaw/dsh-plugin-task-runner 的任务规划与分工机制。",
    },
    {
        "id": "community.expert-team",
        "version": "1.0.4",
        "name": "角色化多智能体专家小队",
        "description": "类似 Crew 模式，主 Agent 协同调研员、撰写员、审校员专家子代理分工合作。",
        "category": "workflow",
        "tags": ["专家团", "多角色协同", "分步合作", "Crew模式"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/stuarthu/dsh-crew",
            "directory": "packages/crew",
            "version": "1.0.4",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 stuarthu/dsh-crew 的多角色协作团队体系。",
    },
    {
        "id": "community.review-squad",
        "version": "1.0.2",
        "name": "独立审查与质检子代理",
        "description": "回答交付前派出只读子代理，以挑剔视角挑刺排错，迫使主 Agent 修正漏洞后再输出。",
        "category": "governance",
        "tags": ["独立审查", "挑刺质检", "输出把关", "防遗漏"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/luomeii/dsh-review-squad",
            "directory": "packages/review-squad",
            "version": "1.0.2",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 luomeii/dsh-review-squad 的双重质量把关体系。",
    },
    {
        "id": "community.subagent-watchdog",
        "version": "1.1.5",
        "name": "子代理运行看门狗",
        "description": "实时监控子代理运行状态，出现卡死或死循环时及时中止报警，防止后台无节制烧 Token。",
        "category": "governance",
        "tags": ["看门狗", "子代理监护", "防死循环", "Token安全"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/quaner1234-cmd/dsh-subagent-watchdog",
            "directory": "packages/subagent-watchdog",
            "version": "1.1.5",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 quaner1234-cmd/dsh-subagent-watchdog 的状态监控与熔断。",
    },
    {
        "id": "community.crawler",
        "version": "0.9.8",
        "name": "Playwright 网页自动化与采集",
        "description": "基于 Playwright 驱动无头浏览器执行网页自动化点击、截图与动态内容采集。",
        "category": "tools",
        "tags": ["网页自动化", "Playwright", "动态采集", "浏览器驱动"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/dsh-community/dsh-plugin-crawler",
            "directory": "packages/crawler",
            "version": "0.9.8",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 dsh-community/dsh-plugin-crawler 的无头浏览器自动化。",
    },
    {
        "id": "community.web-search",
        "version": "1.2.0",
        "name": "Web 实时联网搜索与抓取",
        "description": "为 Harness 提供实时互联网搜索、网页正文深度提取与多源智能摘要分析能力。",
        "category": "tools",
        "tags": ["联网搜索", "实时资讯", "多源摘要", "网页抓取"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/dsh-community/dsh-plugin-websearch",
            "directory": "packages/websearch",
            "version": "1.2.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 dsh-community/dsh-plugin-websearch 的全网实时检索与摘要。",
    },
    {
        "id": "community.firecrawl",
        "version": "1.0.3",
        "name": "深度反爬网页正文提取",
        "description": "穿透复杂动态 JS 与反爬机制，将长篇报道或公众号提取为干净的 Markdown 格式。",
        "category": "tools",
        "tags": ["网页提取", "Firecrawl", "纯净正文", "反爬绕过"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/zoahdev/dsh-firecrawl",
            "directory": "packages/firecrawl",
            "version": "1.0.3",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 zoahdev/dsh-firecrawl 的精准页面净化。",
    },
    {
        "id": "community.bili-summary",
        "version": "1.0.1",
        "name": "音视频字幕提取与核心摘要",
        "description": "输入音视频链接自动提取字幕时间轴与核心帧图，短时间内快速梳理视频精华。",
        "category": "tools",
        "tags": ["音视频提取", "字幕解析", "核心摘要", "多模态帧"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/YZz-S/dsh-bili-summary",
            "directory": "packages/bili-summary",
            "version": "1.0.1",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 YZz-S/dsh-bili-summary 的视频字幕提炼。",
    },
    {
        "id": "community.pdf-mineru",
        "version": "1.2.1",
        "name": "长篇 PDF 与跨页表格精准解析",
        "description": "基于 MinerU 级文档引擎，精准解析复杂双栏排版、学术公式与跨页大表格，杜绝乱码。",
        "category": "tools",
        "tags": ["PDF解析", "MinerU", "公式识别", "跨页表格"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/Yurzi/dsh-pdf-mineru",
            "directory": "packages/pdf-mineru",
            "version": "1.2.1",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 Yurzi/dsh-pdf-mineru 的高精结构化文档解析。",
    },
    {
        "id": "community.reference-checker",
        "version": "1.0.0",
        "name": "事实与参考文献真实性查伪",
        "description": "自动反向核验 AI 生成的事实数据和参考文献链接真实性，标注杜撰虚假信息。",
        "category": "governance",
        "tags": ["真实性查伪", "参考文献", "反向核验", "防幻觉"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/Yu-tao-Li/dsh-reference-checker",
            "directory": "packages/reference-checker",
            "version": "1.0.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 Yu-tao-Li/dsh-reference-checker 的学术与事实核查。",
    },
    {
        "id": "community.artifacts",
        "version": "1.1.0",
        "name": "交付方案一键生成独立网页",
        "description": "将生成的策划案、报表直接打包为排版优美、可独立下载和分享的 HTML 成果网页。",
        "category": "interface",
        "tags": ["成果打包", "独立HTML", "可分享报告", "产物交付"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/zoahdev/dsh-artifacts",
            "directory": "packages/artifacts",
            "version": "1.1.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 zoahdev/dsh-artifacts 的自包含产出网页渲染。",
    },
    {
        "id": "community.mermaid",
        "version": "1.1.2",
        "name": "Mermaid 架构流程图渲染",
        "description": "在对话流中直接解析并交互式渲染 Mermaid 架构图、UML 时序图与技术流程图。",
        "category": "interface",
        "tags": ["架构图", "流程图", "Mermaid", "图表可视化"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/dsh-community/dsh-plugin-mermaid",
            "directory": "packages/mermaid",
            "version": "1.1.2",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 dsh-community/dsh-plugin-mermaid 的流程图交互渲染。",
    },
    {
        "id": "community.composio",
        "version": "1.3.0",
        "name": "1500+ 外部应用全能连接器",
        "description": "连接 GitHub、Slack、Notion、Jira、Gmail 等外部平台，自然语言驱动跨软件自动化。",
        "category": "integrations",
        "tags": ["Composio", "SaaS互联", "跨应用自动化", "外部集成"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/ComposioHQ/composio",
            "directory": "packages/dsh-composio",
            "version": "1.3.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 Composio 外部应用生态网关。",
    },
    {
        "id": "community.feishu",
        "version": "1.0.5",
        "name": "飞书办公协同集成",
        "description": "连接飞书多维表格、发送群聊提醒通知、管理待办日程与同步云端文档。",
        "category": "integrations",
        "tags": ["飞书", "多维表格", "云文档", "办公协同"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/dsh-community/dsh-plugin-feishu",
            "directory": "packages/feishu",
            "version": "1.0.5",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 dsh-community/dsh-plugin-feishu 的多维表格与云文档协同。",
    },
    {
        "id": "community.sqlite-memory",
        "version": "1.2.0",
        "name": "持久化 SQLite 长期记忆库",
        "description": "双层 SQLite 分库 + 向量与全文检索，跨房间沉淀用户习惯与项目约定，告别金鱼脑。",
        "category": "memory",
        "tags": ["长期记忆", "SQLite分库", "全文检索", "记忆持久"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/kenz1117/dsh-engram",
            "directory": "packages/engram",
            "version": "1.2.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 kenz1117/dsh-engram 的持久化记忆体系。",
    },
    {
        "id": "community.repeat-stop",
        "version": "1.0.2",
        "name": "死循环与重复调用硬拦截",
        "description": "监控工具调用，连续多次相同且失败的动作立即强制中断，避免原地空转消耗额度。",
        "category": "governance",
        "tags": ["死循环拦截", "防空转", "额度保护", "运行安全"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/173787247/dsh-repeat-stop",
            "directory": "packages/repeat-stop",
            "version": "1.0.2",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 173787247/dsh-repeat-stop 的循环阻断看门狗。",
    },
    {
        "id": "community.loop-continue",
        "version": "1.0.1",
        "name": "未完成动作自动续跑器",
        "description": "检测到 Agent 叙述了下一步却未调工具就停止时，自动推进行动，无需用户手打“继续”。",
        "category": "runtime",
        "tags": ["自动续跑", "动作推进", "免敲继续", "连贯执行"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/yunxiyang/dsh-loop-continue",
            "directory": "packages/loop-continue",
            "version": "1.0.1",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 yunxiyang/dsh-loop-continue 的中断自恢复。",
    },
    {
        "id": "community.quality-review",
        "version": "1.0.3",
        "name": "双模型回答审查与自动纠偏",
        "description": "最终回复前使用轻量裁判模型打分审查，未达标自动指导 Agent 自我修正再交付。",
        "category": "governance",
        "tags": ["质量审查", "双模型纠偏", "回答打分", "防偷懒"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/CAI-MH/dsh-quality-review",
            "directory": "packages/quality-review",
            "version": "1.0.3",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 CAI-MH/dsh-quality-review 的回答品质门禁。",
    },
    {
        "id": "community.funnel",
        "version": "1.1.0",
        "name": "超长输出治理与防爆 Token 漏斗",
        "description": "拦截上万行超长命令行/网页输出，自动摘取核心头尾，全文落盘留指针，杜绝爆 Token。",
        "category": "runtime",
        "tags": ["防爆Token", "超长截断", "全文留存", "输出治理"],
        "trust": "eden-curated",
        "availability": "available",
        "availabilityNote": "可直接安装并绑定到当前 Harness Profile。",
        "protected": False,
        "effects": {},
        "uiContributions": [],
        "artifactKind": "community-extension",
        "installMode": "composition",
        "source": {
            "kind": "github-community",
            "repository": "https://github.com/YuanyuanMa03/dsh-funnel",
            "directory": "packages/funnel",
            "version": "1.1.0",
            "entrypoints": {"host": True, "client": False},
        },
        "sourceNote": "基于 YuanyuanMa03/dsh-funnel 的输出漏斗与指针回溯。",
    },
)

_CATALOG_WITH_DESCRIPTORS: tuple[dict[str, Any], ...] = tuple(
    [_decorate_entry(entry) for entry in _CATALOG]
    + list(_PACKAGE_CATALOG)
    + list(_COMMUNITY_CATALOG)
)
_BY_ID = {entry["id"]: entry for entry in _CATALOG_WITH_DESCRIPTORS}


def catalog() -> list[dict[str, Any]]:
    """Return a copy suitable for the client-facing marketplace."""
    return deepcopy(list(_CATALOG_WITH_DESCRIPTORS))


def resolve_manifest(plugin_ids: Iterable[str] | None) -> dict[str, Any]:
    """Resolve curated optional plugins into an immutable profile manifest."""
    requested = list(plugin_ids or ())
    if any(not isinstance(plugin_id, str) or not plugin_id.strip() for plugin_id in requested):
        raise HarnessPluginError("Plugin identifiers must be non-empty strings")
    normalized = [plugin_id.strip() for plugin_id in requested]
    if len(normalized) != len(set(normalized)):
        raise HarnessPluginError("A plugin may only appear once in a Harness Profile")

    unknown = [plugin_id for plugin_id in normalized if plugin_id not in _BY_ID]
    if unknown:
        raise HarnessPluginError(f"Unknown Harness plugin: {unknown[0]}")
    protected = [plugin_id for plugin_id in normalized if _BY_ID[plugin_id]["protected"]]
    if protected:
        raise HarnessPluginError("Protected Eden Harness core is always included and cannot be selected")
    unavailable = [
        plugin_id
        for plugin_id in normalized
        if _BY_ID[plugin_id]["availability"] != "available"
    ]
    if unavailable:
        raise HarnessPluginError(f"Harness plugin is unavailable: {unavailable[0]}")

    preset_plugins = [plugin_id for plugin_id in normalized if plugin_id in PRESET_PLUGIN_IDS]
    if len(preset_plugins) > 1:
        raise HarnessPluginError("Choose at most one agent runtime plugin per Harness Profile")
    resolved_preset = (
        _BY_ID[preset_plugins[0]]["effects"]["preset"]
        if preset_plugins
        else _BY_ID[CORE_PLUGIN_ID]["effects"]["preset"]
    )

    contributions: list[dict[str, str]] = []
    for entry in _CATALOG_WITH_DESCRIPTORS:
        if entry["id"] not in normalized:
            continue
        for contribution in entry["uiContributions"]:
            contributions.append({"pluginId": entry["id"], **contribution})

    return {
        "schemaVersion": 1,
        "protectedCore": [CORE_PLUGIN_ID],
        "plugins": normalized,
        "resolvedPreset": resolved_preset,
        "uiContributions": contributions,
    }
