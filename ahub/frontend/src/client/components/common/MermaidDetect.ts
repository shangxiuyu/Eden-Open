/**
 * 智能检测代码是否为 Mermaid 图表语法，并返回类型标签
 */
export function detectMermaidDiagramType(code: string): {
  isMermaid: boolean;
  typeLabel: string;
  typeKey: string;
} {
  const trimmed = (code || "").trim();
  const lines = trimmed
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("%%"));

  if (lines.length === 0) {
    return { isMermaid: false, typeLabel: "代码", typeKey: "code" };
  }

  const firstLine = lines[0];

  if (/^(flowchart|graph)\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "流程图", typeKey: "flowchart" };
  }
  if (/^mindmap\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "思维导图", typeKey: "mindmap" };
  }
  if (/^sequenceDiagram\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "时序图", typeKey: "sequence" };
  }
  if (/^classDiagram\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "类图", typeKey: "class" };
  }
  if (/^stateDiagram(?:-v2)?\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "状态图", typeKey: "state" };
  }
  if (/^erDiagram\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "ER实体关系图", typeKey: "er" };
  }
  if (/^gantt\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "甘特图", typeKey: "gantt" };
  }
  if (/^pie\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "饼图", typeKey: "pie" };
  }
  if (/^gitGraph\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "Git分支图", typeKey: "gitGraph" };
  }
  if (/^journey\b/i.test(firstLine)) {
    return { isMermaid: true, typeLabel: "用户旅程图", typeKey: "journey" };
  }
  if (
    /^(timeline|quadrantChart|sankey-beta|architecture-beta|kanban|zenuml|block-beta|packet-beta)\b/i.test(
      firstLine
    )
  ) {
    return { isMermaid: true, typeLabel: "结构架构图", typeKey: "chart" };
  }

  return { isMermaid: false, typeLabel: "Mermaid", typeKey: "mermaid" };
}

/**
 * 判断语言或者代码本身是否应作为 Mermaid 图表处理
 */
export function isMermaidCode(lang: string, code: string): boolean {
  const normalizedLang = (lang || "").toLowerCase().trim();
  if (normalizedLang === "mermaid") return true;
  if (
    !normalizedLang ||
    ["text", "txt", "plaintext", "diagram", "code"].includes(normalizedLang)
  ) {
    return detectMermaidDiagramType(code).isMermaid;
  }
  return false;
}
