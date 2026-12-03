import type { Session } from "@shared/types";
import type { UnifiedTaskItem } from "./TaskItemCard";

export interface TaskStepItem {
  id: string;
  text: string;
  checked: boolean;
  rawIndex?: number;
}

export interface TaskCardModel {
  id: string;
  sessionId?: string;
  taskId?: string;
  title: string;
  agentId?: string;
  agentName: string;
  agentAvatar?: string;
  agentType?: string;
  agentUrl?: string;
  capability?: string;
  status: "pending" | "running" | "completed" | "failed";
  statusText?: string;
  intent?: string;
  summary?: string;
  createdAt?: number;
  updatedAt?: number;
  steps: TaskStepItem[];
  rawIndex?: number;
}

export interface ParsedMemoTask {
  id: string;
  checked: boolean;
  title: string;
  taskId?: string;
  sessionId?: string;
  agentName?: string;
  statusText?: string;
  intent?: string;
  capability?: string;
  summary?: string;
  rawText: string;
  rawIndex: number;
}

/**
 * 从 Markdown 文本中智能提取待办任务条目与属性（意图、负责专家、工单ID、成果摘要）
 */
export function parseTasksFromMarkdown(markdown?: string): ParsedMemoTask[] {
  if (!markdown || typeof markdown !== "string") return [];
  const lines = markdown.split("\n");
  const tasks: ParsedMemoTask[] = [];

  let currentTask: ParsedMemoTask | null = null;
  let checkboxCount = 0;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const match = line.match(/^[\s]*[-*+]\s+\[([ xX])\]\s*(.*)$/);
    if (match) {
      if (currentTask) {
        tasks.push(currentTask);
      }
      const checked = match[1].toLowerCase() === "x";
      const rest = match[2];
      const curIndex = checkboxCount++;

      // 提取标题：优先匹配 session:// 超链接 或 加粗文本
      let title = rest;
      let sessionTargetId: string | undefined;
      const sessionLinkMatch = rest.match(/\[([^\]]+)\]\(session:\/\/([^\)]+)\)/);
      if (sessionLinkMatch) {
        title = sessionLinkMatch[1];
        sessionTargetId = sessionLinkMatch[2];
      } else {
        const boldTitleMatch = rest.match(/\*\*([^*]+)\*\*/);
        if (boldTitleMatch) {
          title = boldTitleMatch[1];
        }
      }

      // 提取工单号 (task_...)
      let extractedTaskId: string | undefined;
      const taskKeyMatch = rest.match(/task_[0-9a-fA-F]+/);
      if (taskKeyMatch) {
        extractedTaskId = taskKeyMatch[0];
      }

      // 提取专家名称 (@微信AI, @Adam 等)
      let extractedAgent: string | undefined;
      const agentMatch = rest.match(/@([\w\u4e00-\u9fa5\-]+)/);
      if (agentMatch) {
        extractedAgent = agentMatch[1];
      }

      // 提取状态标签
      let statusText: string | undefined;
      if (rest.includes("✅") || rest.includes("已完成") || checked) statusText = "已完成";
      else if (rest.includes("⚡") || rest.includes("进行中") || rest.includes("执行中")) statusText = "执行中";
      else if (rest.includes("❌") || rest.includes("异常") || rest.includes("失败")) statusText = "异常";
      else if (rest.includes("⏳") || rest.includes("等待") || rest.includes("排队")) statusText = "排队中";

      currentTask = {
        id: extractedTaskId || sessionTargetId || `task-item-${curIndex}`,
        checked,
        title: title.replace(/\*\*/g, "").trim(),
        taskId: extractedTaskId,
        sessionId: sessionTargetId,
        agentName: extractedAgent,
        statusText,
        rawText: line,
        rawIndex: curIndex,
      };
    } else if (currentTask) {
      // 解析子行属性（- 任务意图: ... / - 成果摘要: ...）
      const sub = line.trim();
      if (sub.startsWith("-") || sub.startsWith("*")) {
        const subContent = sub.replace(/^[-*]\s*/, "");
        if (/^(任务意图|意图)[:：]/.test(subContent)) {
          currentTask.intent = subContent.replace(/^(任务意图|意图)[:：]\s*/, "").trim();
        } else if (/^(专长领域|技能)[:：]/.test(subContent)) {
          currentTask.capability = subContent.replace(/^(专长领域|技能)[:：]\s*/, "").trim();
        } else if (/^(成果摘要|结论|摘要)[:：]/.test(subContent)) {
          currentTask.summary = subContent.replace(/^(成果摘要|结论|摘要)[:：]\s*/, "").trim();
        } else if (!currentTask.intent) {
          currentTask.intent = subContent;
        }
      }
    }
  }

  if (currentTask) {
    tasks.push(currentTask);
  }

  return tasks;
}

/**
 * 聚合具体的任务卡片 (1 个卡片 = 1 个详细具体的 AI 任务)
 * 每个卡片内部包含：任务属性 + 任务清单待办列表 (steps)
 */
export function aggregateTaskCards(params: {
  messages?: any[];
  childTaskSessions?: Session[];
  memoMarkdown?: string;
  agentsById?: Map<string, any>;
  sessionRunningStates?: Map<string, any>;
}): TaskCardModel[] {
  const {
    messages = [],
    childTaskSessions = [],
    memoMarkdown = "",
    agentsById = new Map(),
    sessionRunningStates = new Map(),
  } = params;

  const cardsMap = new Map<string, TaskCardModel>();
  const parsedMemoTasks = parseTasksFromMarkdown(memoMarkdown);

  // 1. 从 messages 提取派发的 agentMailTask
  messages.forEach((msg) => {
    const mailTask = msg?.metadata?.agentMailTask;
    if (mailTask && mailTask.taskId) {
      const recipient = agentsById.get(mailTask.recipientAgentId);
      const st = mailTask.status;
      const normalizedStatus: TaskCardModel["status"] =
        st === "completed"
          ? "completed"
          : st === "running"
          ? "running"
          : st === "failed"
          ? "failed"
          : "pending";

      cardsMap.set(mailTask.taskId, {
        id: mailTask.taskId,
        taskId: mailTask.taskId,
        title: mailTask.subject || "专项任务",
        agentId: mailTask.recipientAgentId,
        agentName: mailTask.recipientName || recipient?.name || mailTask.recipientAgentId || "专家AI",
        agentAvatar: mailTask.recipientAvatar || recipient?.avatar,
        agentType: recipient?.type,
        agentUrl: recipient?.metadata?.url,
        capability: mailTask.capability || recipient?.metadata?.capabilities?.[0],
        status: normalizedStatus,
        statusText:
          normalizedStatus === "completed"
            ? "已完成"
            : normalizedStatus === "running"
            ? "正在执行中..."
            : normalizedStatus === "failed"
            ? "执行异常"
            : "排队等待",
        summary: mailTask.resultSummary,
        createdAt: mailTask.createdAt,
        updatedAt: mailTask.updatedAt,
        steps: [],
      });
    }
  });

  // 2. 从派生子会话合并 childTaskSessions
  childTaskSessions.forEach((s) => {
    const meta = (s as any)?.metadata || {};
    const agentId =
      meta.target_agent_id ||
      (s.type === "group" ? (s as any).memberIds?.[0] : (s as any).agentId);
    const agent = agentId ? agentsById.get(agentId) : undefined;
    const isRunning = Boolean(sessionRunningStates.get(s.id));

    const existing = cardsMap.get(s.id);
    const rawSteps = Array.isArray(meta.steps) ? meta.steps : [];
    const structuredSteps: TaskStepItem[] = rawSteps.map((st: any, idx: number) => ({
      id: st.id || `${s.id}-step-${idx}`,
      text: st.title || st.text || `步骤 ${idx + 1}`,
      checked: Boolean(st.checked || st.status === "done" || meta.task_status === "completed"),
    }));

    const taskStatus = meta.task_status;
    let cardStatus: TaskCardModel["status"] = isRunning ? "running" : "completed";
    let cardStatusText = isRunning ? "执行中..." : "已交付";

    if (taskStatus === "completed") {
      cardStatus = "completed";
      cardStatusText = "已完成";
    } else if (taskStatus === "reviewing") {
      cardStatus = "running";
      cardStatusText = "待验收";
    } else if (taskStatus === "running") {
      cardStatus = "running";
      cardStatusText = "执行中...";
    } else if (taskStatus === "failed") {
      cardStatus = "failed";
      cardStatusText = "执行异常";
    }

    if (!existing) {
      cardsMap.set(s.id, {
        id: s.id,
        sessionId: s.id,
        title: s.name ? s.name.replace(/^Task:\s*/i, "") : "专项任务",
        agentId: agent?.id || agentId,
        agentName: meta.target_agent_name || agent?.name || "专家AI",
        agentAvatar: agent?.avatar || s.avatar,
        agentType: agent?.type,
        agentUrl: agent?.metadata?.url,
        capability: agent?.metadata?.capabilities?.[0] || "专项任务",
        status: cardStatus,
        statusText: cardStatusText,
        createdAt: s.createdAt,
        updatedAt: s.updatedAt,
        steps: structuredSteps,
      });
    } else {
      existing.sessionId = s.id;
      existing.status = cardStatus;
      existing.statusText = cardStatusText;
      if (structuredSteps.length > 0) {
        existing.steps = structuredSteps;
      }
    }
  });

  // 3. 将 memo 中的待办项智能分配为步骤 (steps) 或补充主卡片信息
  const stepItemsPool: TaskStepItem[] = [];

  parsedMemoTasks.forEach((mTask) => {
    // 检查是否精确匹配了某个已存在的卡片
    let matchedCard = mTask.taskId ? cardsMap.get(mTask.taskId) : undefined;
    if (!matchedCard && mTask.sessionId) {
      matchedCard = cardsMap.get(mTask.sessionId);
    }

    if (matchedCard) {
      // 匹配到了主任务卡片自身：补充 intent、summary
      if (mTask.intent && !matchedCard.intent) matchedCard.intent = mTask.intent;
      if (mTask.summary && !matchedCard.summary) matchedCard.summary = mTask.summary;
      if (mTask.capability && !matchedCard.capability) matchedCard.capability = mTask.capability;
      if (mTask.checked) {
        matchedCard.status = "completed";
        matchedCard.statusText = "已完成";
      }
    } else {
      // 是一个待办步骤条目（如“第一步：派生专项任务会话并派工”、“第二步：专家输出...”等）
      stepItemsPool.push({
        id: mTask.id,
        text: mTask.title,
        checked: mTask.checked,
        rawIndex: mTask.rawIndex,
      });
    }
  });

  // 4. 将步骤分配到卡片中
  const cardsList = Array.from(cardsMap.values());

  if (cardsList.length > 0) {
    if (stepItemsPool.length > 0) {
      if (cardsList.length === 1) {
        // 只有一个任务且尚未由元数据设置步骤时，归属该任务
        if (cardsList[0].steps.length === 0) {
          cardsList[0].steps = [...stepItemsPool];
        }
      } else {
        // 多个任务：优先按专家名/关键词匹配归属
        stepItemsPool.forEach((step) => {
          let target = cardsList.find((c) =>
            step.text.includes(c.agentName) || step.text.includes(c.title)
          );
          if (target && target.steps.length === 0) {
            target.steps.push(step);
          }
        });
      }
    }

    // 为没有步骤的卡片智能生成标准执行轨迹
    cardsList.forEach((card) => {
      if (card.steps.length === 0) {
        const isDone = card.status === "completed";
        card.steps = [
          {
            id: `${card.id}-step-1`,
            text: "派生专项任务会话并向专家精准派工",
            checked: true,
          },
          {
            id: `${card.id}-step-2`,
            text: "专家接入专项房间，执行深度调研与工具计算",
            checked: isDone,
          },
          {
            id: `${card.id}-step-3`,
            text: "提炼核心成果与结构化交付报告",
            checked: isDone,
          },
        ];
      } else {
        // 如果卡片已经包含步骤清单，动态同步状态
        if (card.status === "completed") {
          // 系统状态机已完成，全量确保步骤打勾，避免进度条显示 0%
          card.steps.forEach((s) => {
            s.checked = true;
          });
        } else if (card.status !== "running") {
          const allDone = card.steps.every((s) => s.checked);
          if (allDone) {
            card.status = "completed";
            card.statusText = "已完成";
          } else if (card.steps.some((s) => s.checked)) {
            card.status = "running";
            card.statusText = "执行中...";
          } else {
            card.status = "running";
            card.statusText = "待验收";
          }
        }
      }
    });
  } else if (stepItemsPool.length > 0) {
    // 若尚未创建子会话，但便签里已有待办项，则将这些步骤合并为初始的规划任务卡片
    cardsList.push({
      id: "pending-spec-task",
      title: "待派发支线规划",
      agentName: "专家AI",
      status: "pending",
      statusText: "规划中",
      steps: [...stepItemsPool],
    });
  }

  return cardsList.sort((a, b) => {
    if (a.status === "running" && b.status !== "running") return -1;
    if (b.status === "running" && a.status !== "running") return 1;
    return (b.createdAt || b.updatedAt || 0) - (a.createdAt || a.updatedAt || 0);
  });
}

/**
 * 保持向前兼容旧组件/测试
 */
export function aggregateUnifiedTasks(params: {
  messages?: any[];
  childTaskSessions?: Session[];
  memoMarkdown?: string;
  agentsById?: Map<string, any>;
  sessionRunningStates?: Map<string, any>;
}): UnifiedTaskItem[] {
  const cards = aggregateTaskCards(params);
  return cards.map((c) => ({
    id: c.id,
    title: c.title,
    agentId: c.agentId,
    agentName: c.agentName,
    agentAvatar: c.agentAvatar,
    agentType: c.agentType,
    agentUrl: c.agentUrl,
    capability: c.capability,
    status: c.status,
    statusText: c.statusText,
    intent: c.intent,
    summary: c.summary,
    sessionId: c.sessionId,
    createdAt: c.createdAt,
    updatedAt: c.updatedAt,
    source: c.sessionId ? "task_session" : "mail_task",
    rawIndex: c.rawIndex,
  }));
}
