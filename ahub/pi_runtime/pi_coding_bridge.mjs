#!/usr/bin/env node

import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const runtimeDir = dirname(fileURLToPath(import.meta.url));
const codingCli = join(runtimeDir, "node_modules", "@earendil-works", "pi-coding-agent", "dist", "cli.js");
const workspaceRoot = process.cwd();
const sessionDir = process.env.PI_CODING_SESSION_DIR || join(workspaceRoot, ".pi", "eden-sessions");

function sanitizeResultText(rawText, maxChars = 20000) {
  if (!rawText || typeof rawText !== "string" || rawText.length <= maxChars) {
    return rawText;
  }
  const originalLen = rawText.length;
  try {
    const parsed = JSON.parse(rawText);
    if (Array.isArray(parsed) && parsed.length > 5) {
      const topItems = parsed.slice(0, 5);
      return (
        JSON.stringify(topItems, null, 2) +
        `\n\n[... 数据量过大（原数据包含 ${parsed.length} 条，共 ${originalLen} 字符），为防大模型上下文溢出，平台已自动精炼保留前 5 条核心结果 ...]`
      );
    }
  } catch {
    // string fallback
  }
  return (
    rawText.slice(0, maxChars) +
    `\n\n[... 数据量过大（共 ${originalLen} 字符），为防大模型上下文溢出，平台已自动截断保留前 ${maxChars} 字符 ...]`
  );
}

function emit(payload) {
  try {
    process.stdout.write(`${JSON.stringify(payload)}\n`);
  } catch (error) {
    logError(error);
  }
}

process.stdout.on("error", (error) => {
  if (error && (error.code === "ENOBUFS" || error.code === "EPIPE")) {
    logError(`stdout backpressure/pipe error handled: ${error.message}`);
    return;
  }
  logError(error);
});

function logError(error) {
  process.stderr.write(`[Eden Pi Coding Bridge] ${error instanceof Error ? error.stack || error.message : String(error)}\n`);
}

function contentFromMessage(message, type) {
  if (!message || message.role !== "assistant" || !Array.isArray(message.content)) return "";
  return message.content
    .filter((block) => block?.type === type)
    .map((block) => type === "thinking" ? block.thinking : block.text)
    .filter(Boolean)
    .join("");
}

// Why a failed turn is explained the way it is, and the wording itself, live in
// turn_failure.mjs: this module starts Pi the moment it is loaded, so nothing in
// it can be imported by a test.
import { classifyTurnFailure, isEdenManagedProvider } from "./turn_failure.mjs";
import { createTurnBudget, resolveMaxModelCalls } from "./turn_budget.mjs";

// Resolved once at startup: the provider is a launch argument, so it cannot
// change under a running bridge.
const edenManagedProvider = isEdenManagedProvider(process.env.PI_CODING_PROVIDER);

let currentTurn = { content: "", reasoning: "", toolCalls: [], toolResults: [], isUsingTool: false, active: false };
let lastErrorMessage = "";
let requestCounter = 0;
let child;
let inputBuffer = "";
let outputBuffer = "";

// One Eden prompt drives Pi's own agent loop, and nothing else bounds it -- the
// reasoning is in turn_budget.mjs, along with the counting itself. What matters
// here is the seam: `turn_start` is the loop's per-model-call event
// (pi-agent-core's agent-loop.js emits exactly one per streamed response), which
// is what makes counting it an honest measure rather than a proxy.
const turnBudget = createTurnBudget(resolveMaxModelCalls(process.env.PI_CODING_MAX_MODEL_CALLS));

function sendRpc(command) {
  if (!child?.stdin || child.exitCode !== null) {
    throw new Error("Pi Coding Agent 尚未运行");
  }
  child.stdin.write(`${JSON.stringify({ id: `eden-${++requestCounter}`, ...command })}\n`);
}

function handleRpcEvent(event) {
  if (event.type === "response") {
    if (event.success === false) {
      currentTurn.active = false;
      emit({
        type: "error",
        content: `Pi Coding Agent 执行失败：${event.error || "未知错误"}`,
      });
    }
    return;
  }

  if (event.type === "agent_start") {
    // 标记当前轮次处于活跃状态，保留当前轮已接收的内容，避免后续工具调用步骤擦除前置回复
    currentTurn.active = true;
    return;
  }

  if (event.type === "turn_start") {
    if (turnBudget.noteModelCall()) {
      logError(`本轮模型调用已达上限 ${turnBudget.limit}，中止本轮。`);
      try {
        sendRpc({ type: "abort" });
      } catch (error) {
        logError(error);
      }
    }
    return;
  }

  if (event.type === "tool_execution_start") {
    currentTurn.isUsingTool = true;
    const toolCallId = event.toolCallId || `tc-${Date.now()}`;
    const toolCall = {
      id: toolCallId,
      name: event.toolName || "tool",
      arguments: typeof event.args === "string" ? event.args : JSON.stringify(event.args || {}),
    };
    if (!currentTurn.toolCalls) currentTurn.toolCalls = [];
    const existingIdx = currentTurn.toolCalls.findIndex((c) => c.id === toolCallId);
    if (existingIdx > -1) {
      currentTurn.toolCalls[existingIdx] = toolCall;
    } else {
      currentTurn.toolCalls.push(toolCall);
    }
    emit({
      type: "chat",
      content: currentTurn.content,
      reasoning: currentTurn.reasoning,
      toolCalls: currentTurn.toolCalls,
      toolResults: currentTurn.toolResults || [],
      isUsingTool: true,
      is_streaming: true,
    });
    return;
  }

  if (event.type === "tool_execution_update") {
    // 实时更新工具的部分结果
    const toolCallId = event.toolCallId;
    let partial = "";
    if (typeof event.partialResult === "string") {
      partial = event.partialResult;
    } else if (event.partialResult?.content && Array.isArray(event.partialResult.content)) {
      partial = event.partialResult.content.map((c) => c?.text || JSON.stringify(c)).join("\n");
    } else if (event.partialResult != null) {
      partial = JSON.stringify(event.partialResult);
    }
    if (toolCallId && partial) {
      if (!currentTurn.toolResults) currentTurn.toolResults = [];
      const existingIdx = currentTurn.toolResults.findIndex((r) => r.toolCallId === toolCallId);
      const updateResult = { toolCallId, content: partial, isError: false };
      if (existingIdx > -1) {
        currentTurn.toolResults[existingIdx] = updateResult;
      } else {
        currentTurn.toolResults.push(updateResult);
      }
      emit({
        type: "chat",
        content: currentTurn.content,
        reasoning: currentTurn.reasoning,
        toolCalls: currentTurn.toolCalls || [],
        toolResults: currentTurn.toolResults,
        isUsingTool: true,
        is_streaming: true,
      });
    }
    return;
  }

  if (event.type === "tool_execution_end") {
    currentTurn.isUsingTool = false;
    const toolCallId = event.toolCallId;
    let contentStr = "";
    if (typeof event.result === "string") {
      contentStr = event.result;
    } else if (event.result?.content && Array.isArray(event.result.content)) {
      contentStr = event.result.content.map((c) => c?.text || JSON.stringify(c)).join("\n");
    } else if (event.result != null) {
      contentStr = JSON.stringify(event.result);
    }
    const toolResult = {
      toolCallId,
      content: sanitizeResultText(contentStr),
      isError: Boolean(event.isError),
    };
    if (!currentTurn.toolResults) currentTurn.toolResults = [];
    const existingIdx = currentTurn.toolResults.findIndex((r) => r.toolCallId === toolCallId);
    if (existingIdx > -1) {
      currentTurn.toolResults[existingIdx] = toolResult;
    } else {
      currentTurn.toolResults.push(toolResult);
    }
    emit({
      type: "chat",
      content: currentTurn.content,
      reasoning: currentTurn.reasoning,
      toolCalls: currentTurn.toolCalls || [],
      toolResults: currentTurn.toolResults,
      isUsingTool: false,
      is_streaming: true,
    });
    return;
  }

  if (event.type === "message_update") {
    if (!currentTurn.active) {
      return;
    }
    const deltaEvent = event.assistantMessageEvent;
    if (deltaEvent) {
      if (deltaEvent.type === "text_delta" && deltaEvent.delta) {
        currentTurn.content += deltaEvent.delta;
      } else if (deltaEvent.type === "thinking_delta" && deltaEvent.delta) {
        currentTurn.reasoning += deltaEvent.delta;
      } else if (deltaEvent.type === "toolcall_start" || deltaEvent.type === "toolcall_end") {
        if (deltaEvent.toolCall) {
          const tc = deltaEvent.toolCall;
          if (!currentTurn.toolCalls) currentTurn.toolCalls = [];
          const idx = currentTurn.toolCalls.findIndex((c) => c.id === tc.id);
          const formatted = {
            id: tc.id,
            name: tc.name || tc.toolName || "tool",
            arguments: typeof tc.args === "string" ? tc.args : JSON.stringify(tc.args || {}),
          };
          if (idx > -1) {
            currentTurn.toolCalls[idx] = formatted;
          } else {
            currentTurn.toolCalls.push(formatted);
          }
        }
      }
    } else if (event.message) {
      currentTurn.content = contentFromMessage(event.message, "text") || currentTurn.content;
      currentTurn.reasoning = contentFromMessage(event.message, "thinking") || currentTurn.reasoning;
    }
    if (currentTurn.content || currentTurn.reasoning || (currentTurn.toolCalls && currentTurn.toolCalls.length > 0)) {
      emit({
        type: "chat",
        content: currentTurn.content,
        reasoning: currentTurn.reasoning,
        toolCalls: currentTurn.toolCalls || [],
        toolResults: currentTurn.toolResults || [],
        isUsingTool: currentTurn.isUsingTool || false,
        is_streaming: true,
      });
    }
    return;
  }

  if (event.type === "message_end") {
    if (!currentTurn.active) {
      return;
    }
    if (event.message?.role === "assistant") {
      const fullText = contentFromMessage(event.message, "text");
      const fullReasoning = contentFromMessage(event.message, "thinking");
      if (fullText) currentTurn.content = fullText;
      if (fullReasoning) currentTurn.reasoning = fullReasoning;
    }
    return;
  }

  if (event.type === "agent_end") {
    const messages = event.messages || [];
    // 优先寻找有文本回复的 assistant 消息
    const finalAssistantWithText = [...messages]
      .reverse()
      .find((message) => message?.role === "assistant" && contentFromMessage(message, "text"));
    const finalAssistant = finalAssistantWithText || [...messages]
      .reverse()
      .find((message) => message?.role === "assistant");

    const text = contentFromMessage(finalAssistant, "text");
    const reasoning = contentFromMessage(finalAssistant, "thinking") || currentTurn.reasoning;
    if (text) currentTurn.content = text;
    if (reasoning) currentTurn.reasoning = reasoning;
    if (finalAssistant?.errorMessage) {
      lastErrorMessage = finalAssistant.errorMessage;
    }

    // A turn that failed produced no text, so nothing may stand in for it:
    // neither the previous turn's content nor a streamed remnant. Pi restarts
    // the turn itself after a transient failure, and only the final attempt --
    // the one willRetry says nothing follows -- is the turn's real outcome.
    if (!text && !currentTurn.content && finalAssistant?.stopReason === "error") {
      const retrying = Boolean(event.willRetry);
      currentTurn = { content: "", reasoning: "", toolCalls: [], toolResults: [], isUsingTool: false, active: retrying };
      if (!retrying) {
        const failure = classifyTurnFailure(finalAssistant.errorMessage, {
          edenManaged: edenManagedProvider,
        });
        emit({ type: "error", code: failure.code, content: failure.advice });
      }
      return;
    }
    // 注意：agent_end 仅代表单个子步骤执行结束（可能紧接着 tool execution 与后续循环），
    // 绝不能在此发送 is_streaming: false，整轮终态收敛应由 agent_settled 负责。
    return;
  }

  if (event.type === "agent_settled") {
    if (!currentTurn.active) {
      return;
    }
    // A turn Eden itself stopped is not a failure of the model, so it must not
    // be explained as one. Whatever the model managed to say stands, with the
    // reason it stopped after it -- the user needs to know the work is partial.
    const toolCalls = currentTurn.toolCalls || [];
    const toolResults = currentTurn.toolResults || [];
    if (turnBudget.exhausted) {
      const stopped = (currentTurn.content || "").trim();
      const notice =
        `【本轮已自动中止】本轮连续调用模型 ${turnBudget.limit} 次仍未收束。`
        + "为避免失控循环持续消耗，Eden 已停止本轮。可以用新消息继续，或把任务拆小一些。";
      const finalContent = stopped ? `${stopped}\n\n${notice}` : notice;
      const reasoning = currentTurn.reasoning;
      currentTurn = { content: "", reasoning: "", toolCalls: [], toolResults: [], isUsingTool: false, active: false };
      emit({
        type: "chat",
        content: finalContent,
        reasoning,
        toolCalls,
        toolResults,
        isUsingTool: false,
        is_streaming: false,
      });
      return;
    }

    const content = (currentTurn.content || "").trim() || lastErrorMessage || "本轮未生成可显示的回复。";
    const reasoning = currentTurn.reasoning;
    currentTurn = { content: "", reasoning: "", toolCalls: [], toolResults: [], isUsingTool: false, active: false };
    emit({
      type: "chat",
      content,
      reasoning,
      toolCalls,
      toolResults,
      isUsingTool: false,
      is_streaming: false,
    });
    return;
  }
}

function consumeRpcOutput(chunk) {
  outputBuffer += chunk.toString("utf8");
  while (true) {
    const newline = outputBuffer.indexOf("\n");
    if (newline < 0) return;
    const line = outputBuffer.slice(0, newline).replace(/\r$/, "");
    outputBuffer = outputBuffer.slice(newline + 1);
    if (!line.trim()) continue;
    try {
      handleRpcEvent(JSON.parse(line));
    } catch {
      logError(`忽略 Pi RPC 的非 JSON 输出：${line.slice(0, 200)}`);
    }
  }
}

let isSafeMode = false;
let stderrBuffer = "";

async function start(fallbackSafeMode = false) {
  await mkdir(sessionDir, { recursive: true });
  // Continue the room-local transcript after a bridge restart or after the
  // user leaves Pi's native TUI.  Pi creates a session when none exists.
  const args = [codingCli, "--mode", "rpc", "--session-dir", sessionDir, "--continue", "--approve"];
  if (process.env.PI_CODING_PROVIDER) args.push("--provider", process.env.PI_CODING_PROVIDER);
  if (process.env.PI_CODING_MODEL) args.push("--model", process.env.PI_CODING_MODEL);
  if (process.env.PI_CODING_API_KEY) args.push("--api-key", process.env.PI_CODING_API_KEY);
  if (process.env.PI_CODING_SYSTEM_PROMPT) {
    args.push("--system-prompt", process.env.PI_CODING_SYSTEM_PROMPT);
  }
  if (process.env.PI_CODING_THINKING) {
    args.push("--thinking", process.env.PI_CODING_THINKING);
  }
  const toolsArg = process.env.PI_CODING_TOOLS || "+codemode";
  args.push("--tools", toolsArg);

  const runEnv = { ...process.env };
  if (fallbackSafeMode) {
    delete runEnv.PI_CODING_AGENT_DIR;
    isSafeMode = true;
  }

  stderrBuffer = "";
  child = spawn(process.execPath, args, {
    cwd: workspaceRoot,
    env: runEnv,
    stdio: ["pipe", "pipe", "pipe"],
  });

  const launchTime = Date.now();
  let receivedFirstOutput = false;

  child.stdout.on("data", (chunk) => {
    receivedFirstOutput = true;
    consumeRpcOutput(chunk);
  });
  child.stderr.on("data", (chunk) => {
    const text = chunk.toString("utf8");
    stderrBuffer += text;
    logError(text.trim());
  });
  child.on("error", (error) => {
    logError(error);
    emit({ type: "chat", content: `无法启动 Pi Coding Agent：${error.message}`, is_streaming: false });
  });
  child.on("exit", (code, signal) => {
    const quickCrash = Date.now() - launchTime < 3000;
    const stderrLines = stderrBuffer.trim().split("\n").filter(Boolean);
    const lastErr = stderrLines[stderrLines.length - 1] || "";
    if (!fallbackSafeMode && quickCrash && process.env.PI_CODING_AGENT_DIR) {
      // Safe mode disables the plugin directory, so it can only help when a
      // plugin is what broke the launch. A credential or provider problem is
      // not fixed by retrying without plugins -- the retry fails the same way
      // and the user only ever sees the downgrade notice, never the cause.
      //
      // Report the line that names the cause, not the last one: Pi follows
      // "Unknown provider" with a complaint about --api-key, and the follow-on
      // error is the one that would otherwise reach the user.
      const credentialPattern =
        /unknown provider|no api key|requires a model to be specified|invalid api key|unauthorized|401/i;
      const credentialErr = stderrLines.find((line) => credentialPattern.test(line));
      if (credentialErr) {
        logError("Pi 拒绝了本次启动使用的模型凭证，未做安全模式重试。");
        emit({
          type: "chat",
          content: `⚠️ 模型凭证不可用，本地模式无法启动：${credentialErr}`,
          is_streaming: false,
        });
        return;
      }

      logError("检测到 Pi 启动即崩溃，尝试以安全模式（禁用外部插件）降级启动...");
      const isPluginErr = /plugin|extension/i.test(lastErr);
      const noticeContent = isPluginErr
        ? "⚠️ 检测到部分 Pi 插件加载失败导致启动异常，已自动以【安全模式】降级启动以确保对话可用。可在插件中心检查或重置异常插件。"
        : (lastErr ? `⚠️ Pi Coding Agent 启动异常（${lastErr}），已尝试以【安全模式】降级启动。` : "⚠️ 检测到 Pi 启动异常，已尝试以【安全模式】降级启动。");
      emit({
        type: "chat",
        content: noticeContent,
        is_streaming: false,
      });
      start(true).catch((err) => logError(err));
      return;
    }

    if (currentTurn.active) {
      emit({
        type: "chat",
        content: `Pi Coding Agent 已退出（${signal || `code ${code ?? "unknown"}`}）。`,
        is_streaming: false,
      });
    }
  });
}

function consumeEdenInput(chunk) {
  inputBuffer += chunk.toString("utf8");
  while (true) {
    const newline = inputBuffer.indexOf("\n");
    if (newline < 0) return;
    const message = inputBuffer.slice(0, newline).replace(/\r$/, "");
    inputBuffer = inputBuffer.slice(newline + 1);
    if (!message.trim()) continue;
    try {
      let command;
      try {
        command = JSON.parse(message);
      } catch {
        command = { type: "prompt", message };
      }
      if (command.type === "abort") {
        sendRpc({ type: "abort" });
        continue;
      }
      if (command.type !== "prompt" || typeof command.message !== "string") {
        throw new Error("无效的 Eden Pi 指令");
      }
      if (currentTurn.active) {
        emit({
          type: "error",
          content: "Pi 正在处理上一条消息；Eden 会在该轮结束后再发送下一条。",
        });
        continue;
      }
      // A new prompt is a new budget: the bound is per turn, not per session.
      turnBudget.reset();
      currentTurn = { content: "", reasoning: "", active: true };
      lastErrorMessage = "";
      sendRpc({ type: "prompt", message: command.message });
    } catch (error) {
      emit({
        type: "chat",
        content: `Pi Coding Agent 不可用：${error instanceof Error ? error.message : String(error)}`,
        is_streaming: false,
      });
    }
  }
}

await start();
process.stdin.on("data", consumeEdenInput);
process.stdin.on("end", () => child?.kill("SIGTERM"));
