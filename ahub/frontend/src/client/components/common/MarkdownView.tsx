import React, { Suspense, useState } from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkBreaks from "remark-breaks";
import { Copy, Check, Minimize2, ChevronDown, ChevronUp, Layers } from "lucide-react";
import { cn } from "~/lib/utils";
import { useThemeStore } from "~/store/themeStore";
import { useUiSettingsStore } from "~/store/uiSettingsStore";
import { useEdenStore } from "~/store/useEdenStore";
import { useExtensionStore } from "~/store/extensionStore";
import { SyntaxHighlighter } from "~/components/common/SyntaxHighlighter";
import { isMermaidCode } from "~/components/common/MermaidDetect";
import { isProtectedUploadUrl } from "~/utils/chatAttachments";
import { parseFileReference } from "~/utils/fileReferences";

const LazyMermaidDiagram = React.lazy(() =>
  import("~/components/common/MermaidDiagram").then((m) => ({ default: m.MermaidDiagram }))
);

/**
 * MarkdownView — the single source of truth for rendering Markdown across the
 * app (chat bubbles AND the official-account article page). Keeping one renderer
 * guarantees a consistent look (links, code blocks, blockquotes, line breaks)
 * and prevents the two surfaces from drifting apart again.
 *
 * Variants only change the *wrapper* typography (compact bubble vs. spacious
 * article) and a few accent colors; the element renderers below are shared.
 */
export type MarkdownVariant = "user" | "agent" | "article";

export interface InlineTextEntity {
  id: string;
  label: string;
  title?: string;
  kind: "miniProgram";
}

interface MarkdownViewProps {
  content: string;
  variant?: MarkdownVariant;
  /** Extra classes merged onto the prose wrapper. */
  className?: string;
  /**
   * Working dir of the session this content belongs to. When set, bare filenames
   * (no path separator, e.g. `app.json`) are rendered as clickable file links and
   * resolved against it. When absent we can't locate a bare name reliably, so such
   * mentions stay plain text — avoids dead "not a file" links for filenames the
   * agent merely names in prose (e.g. its own `MEMORY.md`).
   */
  resolveBaseDir?: string;
  /** Allow chat surfaces to intercept web links and open them in the right sidebar. */
  enableLinkPreview?: boolean;
  /** Known entities that should behave like inline links in chat text. */
  inlineTextEntities?: InlineTextEntity[];
  /** Current chat members whose full display names can be rendered as @ mentions. */
  mentionLabels?: string[];
}

export const CopyButton = ({ content, className }: { content: string; className?: string }) => {
  const [copied, setCopied] = useState(false);
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error("Failed to copy!", err);
    }
  };
  return (
    <button
      onClick={handleCopy}
      className={cn(
        "flex h-7 w-7 items-center justify-center rounded-md border border-white/10 bg-white/5 text-white/40 transition-all hover:bg-white/10 hover:text-white/80 active:scale-90",
        className
      )}
      title="Copy to clipboard"
    >
      {copied ? <Check size={14} className="text-green-400" /> : <Copy size={14} />}
    </button>
  );
};

export interface ResilientMarkdownLinkProps extends React.AnchorHTMLAttributes<HTMLAnchorElement> {
  onLinkClick?: (e: React.MouseEvent<HTMLAnchorElement> | any, href: string, children: React.ReactNode) => void;
  children: React.ReactNode;
}

/**
 * 具备意图保全机制的超链接组件。
 * 彻底解决在流式输出与高频重绘期间，React 重新挂载 DOM 导致浏览器抑制原生 click 的问题。
 */
export function ResilientMarkdownLink({
  href,
  children,
  className,
  onLinkClick,
  target,
  rel,
  ...props
}: ResilientMarkdownLinkProps) {
  const downPosRef = React.useRef<{ x: number; y: number; time: number } | null>(null);
  const handledTimestampRef = React.useRef(0);

  const isExternal = typeof href === "string" && (href.startsWith("http://") || href.startsWith("https://"));
  const effectiveTarget = target !== undefined ? target : (isExternal ? "_blank" : undefined);
  const effectiveRel = rel !== undefined ? rel : (isExternal ? "noopener noreferrer" : undefined);

  const performNavigation = (e?: React.SyntheticEvent | MouseEvent) => {
    const now = Date.now();
    if (now - handledTimestampRef.current < 250) return;
    handledTimestampRef.current = now;

    if (typeof href === "string") {
      let isHandled = false;
      const syntheticEvt = {
        preventDefault: () => {
          isHandled = true;
          e?.preventDefault?.();
        },
        stopPropagation: () => {
          e?.stopPropagation?.();
        },
        defaultPrevented: false,
      };
      onLinkClick?.(syntheticEvt as any, href, children);
      if (isHandled) {
        e?.preventDefault?.();
        return;
      }
      if (!isHandled && typeof window !== "undefined" && isExternal) {
        e?.preventDefault?.();
        window.open(href, "_blank", "noopener,noreferrer");
      }
    }
  };

  return (
    <a
      {...props}
      href={href}
      className={className}
      target={effectiveTarget}
      rel={effectiveRel}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        downPosRef.current = { x: e.clientX, y: e.clientY, time: Date.now() };
      }}
      onPointerUp={(e) => {
        if (!downPosRef.current || e.button !== 0) return;
        const { x, y, time } = downPosRef.current;
        downPosRef.current = null;
        const dt = Date.now() - time;
        const dist = Math.hypot(e.clientX - x, e.clientY - y);
        const hasSelection = typeof window !== "undefined" && !!window.getSelection()?.toString().trim();
        // 判定为纯点击手势（非拖选选区、非长按）
        if (dt < 450 && dist < 10 && !hasSelection) {
          performNavigation(e);
        }
      }}
      onClick={(e) => {
        props.onClick?.(e);
        if (e.defaultPrevented) return;
        if (!isExternal || onLinkClick) {
          e.preventDefault();
        }
        performNavigation(e);
      }}
    >
      {children}
    </a>
  );
}

// Detect inline-code that looks like a file path (e.g. `ahub/server.py`, `./src/App.jsx`,
// `/Users/x/a.md`). Requires a file extension and no whitespace to avoid false positives
// like shell commands. Used to render clickable file links.
function looksLikeFilePath(s: string): boolean {
  const t = parseFileReference(s).path;
  if (!t || t.includes("\n") || t.length > 300) return false;
  // Slash-commands like `/model`, `/help`, `/clear` are not files: a leading
  // slash, a single segment, no extension. Without this they get misdetected
  // as the absolute path `/model` and clicking them hits the fs reader.
  if (/^\/[A-Za-z][\w-]*$/.test(t)) return false;
  if (/^(\/|~\/|\.{1,2}\/|[A-Za-z]:[\\/])/.test(t) && /[\\/]/.test(t)) {
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(t)) return false; // skip URLs (http://, file://)
    return true;
  }
  if (/\s/.test(t)) return false;
  return /^([\p{L}\p{N}._\-@()]+[/\\])*[\p{L}\p{N}._\-@()]+\.[\p{L}\p{N}]{1,8}$/u.test(t);
}

function isAsciiWordChar(char: string | undefined): boolean {
  return !!char && /^[A-Za-z0-9_-]$/.test(char);
}

function canMatchEntityAt(text: string, index: number, label: string): boolean {
  if (!label || !text.startsWith(label, index)) return false;
  const first = label[0];
  const last = label[label.length - 1];
  const before = text[index - 1];
  const after = text[index + label.length];
  if (isAsciiWordChar(first) && isAsciiWordChar(before)) return false;
  if (isAsciiWordChar(last) && isAsciiWordChar(after)) return false;
  return true;
}

function canMatchMentionAt(text: string, index: number, label: string): boolean {
  const mention = `@${label}`;
  if (!label || !text.startsWith(mention, index)) return false;

  const next = text[index + mention.length];
  return !next || !/[a-zA-Z0-9_\-\u4e00-\u9fa5]/.test(next);
}

function hrefForInlineTextEntity(entity: InlineTextEntity): string {
  if (entity.kind === "miniProgram") {
    return `eden://mini-program/${encodeURIComponent(entity.id)}`;
  }
  return "#";
}

type MarkdownLinkClickHandler = (
  event: React.MouseEvent<HTMLAnchorElement>,
  href: string,
  children: React.ReactNode
) => void;

function parseInteractiveText(
  text: string,
  variant: MarkdownVariant,
  inlineTextEntities: InlineTextEntity[] = [],
  mentionLabels: string[] = [],
  linkClass?: string,
  onLinkClick?: MarkdownLinkClickHandler
): React.ReactNode[] {
  const sortedEntities = inlineTextEntities
    .filter((entity) => entity.label.trim())
    .sort((a, b) => b.label.length - a.label.length);
  const sortedMentionLabels = Array.from(
    new Map(
      mentionLabels
        .map((label) => label.trim())
        .filter(Boolean)
        .map((label) => [label.toLocaleLowerCase(), label])
    ).values()
  ).sort((a, b) => b.length - a.length);
  const parts: React.ReactNode[] = [];
  let plainStart = 0;
  let index = 0;

  const pushPlainText = (endIndex: number) => {
    if (endIndex > plainStart) {
      parts.push(text.substring(plainStart, endIndex));
    }
  };

  const mentionPattern = /^@([a-zA-Z0-9_-]+)/;

  while (index < text.length) {
    const knownMention = sortedMentionLabels.find((label) => canMatchMentionAt(text, index, label));
    const mentionMatch = knownMention ? null : text.substring(index).match(mentionPattern);
    if (knownMention || mentionMatch) {
      const name = knownMention || mentionMatch![1];
      const fullMatch = `@${name}`;
      pushPlainText(index);
      const badgeClass = variant === "user"
        ? "inline-block px-2.5 py-0.5 border-none rounded-full font-semibold mx-1 text-xs shadow-sm transition-all cursor-pointer hover:scale-105 active:scale-95 mention-badge-user"
        : "inline-block px-2.5 py-0.5 border-none rounded-full font-semibold mx-1 text-xs shadow-sm transition-all cursor-pointer hover:scale-105 active:scale-95 mention-badge-agent";
      parts.push(
        <span
          key={`mention-${index}-${name}`}
          className={badgeClass}
          onClick={(e) => {
            e.stopPropagation();
            window.dispatchEvent(new CustomEvent("open-agent-detail", { detail: { name } }));
          }}
        >
          {fullMatch}
        </span>
      );
      index += fullMatch.length;
      plainStart = index;
      continue;
    }

    const entity = sortedEntities.find((candidate) => canMatchEntityAt(text, index, candidate.label));
    if (entity) {
      pushPlainText(index);
      const href = hrefForInlineTextEntity(entity);
      parts.push(
        <ResilientMarkdownLink
          key={`entity-${index}-${entity.id}`}
          href={href}
          title={entity.title || entity.label}
          className={linkClass}
          onLinkClick={(e, targetHref) => onLinkClick?.(e, targetHref, entity.label)}
        >
          {entity.label}
        </ResilientMarkdownLink>
      );
      index += entity.label.length;
      plainStart = index;
      continue;
    }

    index += 1;
  }

  pushPlainText(text.length);
  return parts.length > 0 ? parts : [text];
}

const mapText = (
  children: React.ReactNode,
  variant: MarkdownVariant,
  inlineTextEntities?: InlineTextEntity[],
  mentionLabels?: string[],
  linkClass?: string,
  onLinkClick?: MarkdownLinkClickHandler
) =>
  React.Children.map(children, (child) =>
    typeof child === "string"
      ? parseInteractiveText(child, variant, inlineTextEntities, mentionLabels, linkClass, onLinkClick)
      : child
  );

// Normalize loose Markdown the model sometimes emits: ensure headings start on
// their own line and have a space after the `#`.
function joinSoftWrappedUrls(text: string): string {
  return text.replace(
    /(https?:\/\/[^\s<>()\[\]{}"']+)([ \t]*(?:\r?\n|[ \t])[ \t]*)([A-Za-z0-9%._~!$&'()*+,;=:@/?#-]+)/g,
    (match, urlPrefix: string, separator: string, continuation: string, offset: number, fullText: string) => {
      const lineStart = fullText.lastIndexOf("\n", offset) + 1;
      const beforeUrl = fullText.slice(lineStart, offset);
      const beforeContinuation = separator.slice(separator.lastIndexOf("\n") + 1);
      const hasNewline = /\n/.test(separator);

      if (/^\s*(```|~~~)/.test(beforeUrl) || beforeContinuation.length >= 4) return match;
      if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(continuation)) return match;
      if (!/[=/?#&%]/.test(continuation)) return match;
      if (!/^(?:[#?&]?[A-Za-z0-9._~-]+=|[#?&/])/.test(continuation)) return match;
      if (!hasNewline && !urlPrefix.endsWith("/") && !/^[#?&]/.test(continuation)) return match;

      const markdownSuffixMatch = continuation.match(/(\*\*|__|\*|_)+$/);
      const markdownSuffix = markdownSuffixMatch?.[0] || "";
      const cleanContinuation = markdownSuffix
        ? continuation.slice(0, -markdownSuffix.length)
        : continuation;
      if (!cleanContinuation) return match;

      const joinedUrl = `${urlPrefix}${cleanContinuation}`;
      return `[${joinedUrl}](${joinedUrl})${markdownSuffix}`;
    }
  );
}

function isOnlyPipesOrWhitespace(line: string): boolean {
  return /^[\s|]+$/.test(line.trim());
}

function splitMarkdownTableRow(line: string): string[] | null {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || isOnlyPipesOrWhitespace(trimmed)) return null;
  let core = trimmed;
  if (core.startsWith("|")) core = core.slice(1);
  if (core.endsWith("|")) core = core.slice(0, -1);
  const cells = core.split("|").map((cell) => cell.trim());
  return cells.length > 0 ? cells : null;
}

function isMarkdownTableDelimiter(line: string): boolean {
  const cells = splitMarkdownTableRow(line);
  return !!cells?.length && cells.every((cell) => /^:?-{2,}:?$/.test(cell.trim()));
}

function formatMarkdownTableRow(cells: string[]): string {
  return `| ${cells.join(" | ")} |`;
}

function normalizeLooseMarkdownTables(text: string): string {
  if (!text || !text.includes("|")) return text;

  // 1. Protect code fences so their contents are never altered
  const codeBlockTokens: string[] = [];
  const textWithoutCode = text.replace(/(```[\s\S]*?```|~~~[\s\S]*?~~~)/g, (match) => {
    const placeholder = `__AHUB_CODE_BLOCK_${codeBlockTokens.length}__`;
    codeBlockTokens.push(match);
    return placeholder;
  });

  const rawLines = textWithoutCode.split(/\r?\n/);

  // 2. Pre-pass: join multiline cells where a newline inside cell broke a row
  const joinedLines: string[] = [];
  for (let i = 0; i < rawLines.length; i++) {
    let line = rawLines[i];
    const trimmed = line.trim();

    if (
      trimmed.startsWith("|") &&
      !trimmed.endsWith("|") &&
      !isOnlyPipesOrWhitespace(trimmed) &&
      i + 1 < rawLines.length
    ) {
      const nextTrimmed = rawLines[i + 1].trim();
      if (nextTrimmed && !nextTrimmed.startsWith("|") && nextTrimmed.includes("|")) {
        line = `${trimmed} ${nextTrimmed}`;
        i += 1;
      }
    }
    joinedLines.push(line);
  }

  // 3. Scan and normalize table blocks
  const normalized: string[] = [];
  let i = 0;

  while (i < joinedLines.length) {
    const current = joinedLines[i];
    const currentTrimmed = current.trim();

    // Drop standalone pipe lines (e.g. `|` or `|  |`) which are LLM prefix noise
    if (isOnlyPipesOrWhitespace(currentTrimmed)) {
      i += 1;
      continue;
    }

    if (isMarkdownTableDelimiter(currentTrimmed)) {
      // Look backward in `normalized` for the header row, ignoring blank or pipe-only lines
      let headerIdx = -1;
      const droppedIndices: number[] = [];

      for (let b = normalized.length - 1; b >= 0; b -= 1) {
        const prevTrimmed = normalized[b].trim();
        if (prevTrimmed === "" || isOnlyPipesOrWhitespace(prevTrimmed)) {
          droppedIndices.push(b);
          continue;
        }
        if (prevTrimmed.includes("|") && !isMarkdownTableDelimiter(prevTrimmed)) {
          headerIdx = b;
        }
        break;
      }

      if (headerIdx !== -1) {
        // Remove blank or pipe-only lines between header and delimiter
        for (const dropIdx of droppedIndices) {
          normalized.splice(dropIdx, 1);
        }

        const actualHeaderIdx = normalized.length - 1;
        const rawHeaderLine = normalized[actualHeaderIdx];
        const headerCells = splitMarkdownTableRow(rawHeaderLine) || [];
        const delimiterCells = splitMarkdownTableRow(currentTrimmed) || [];

        // Look forward for following data rows (skipping stray blank/pipe lines)
        const dataRows: string[] = [];
        let j = i + 1;
        while (j < joinedLines.length) {
          const nextTrimmed = joinedLines[j].trim();
          if (isOnlyPipesOrWhitespace(nextTrimmed)) {
            j += 1;
            continue;
          }
          if (nextTrimmed === "") {
            let hasMore = false;
            for (let k = j + 1; k < Math.min(j + 3, joinedLines.length); k += 1) {
              const kTrimmed = joinedLines[k].trim();
              if (
                kTrimmed &&
                kTrimmed.includes("|") &&
                !isMarkdownTableDelimiter(kTrimmed) &&
                !isOnlyPipesOrWhitespace(kTrimmed)
              ) {
                hasMore = true;
                break;
              }
            }
            if (!hasMore) break;
            j += 1;
            continue;
          }
          if (nextTrimmed.includes("|") && !isMarkdownTableDelimiter(nextTrimmed)) {
            dataRows.push(nextTrimmed);
            j += 1;
          } else {
            break;
          }
        }

        // Determine maximum column count across header, delimiter, and data rows
        let maxCols = Math.max(headerCells.length, delimiterCells.length);
        for (const row of dataRows) {
          const cells = splitMarkdownTableRow(row);
          if (cells && cells.length > maxCols) {
            maxCols = cells.length;
          }
        }

        // Align header column count with target
        const fixedHeaderCells = [...headerCells];
        if (fixedHeaderCells.length < maxCols) {
          const diff = maxCols - fixedHeaderCells.length;
          const firstColIsNumeric = dataRows.some((row) => {
            const cells = splitMarkdownTableRow(row);
            return cells && cells.length > 0 && /^\d+$/.test(cells[0]);
          });

          const nameIndex = fixedHeaderCells.indexOf("名称");
          const introIndex = fixedHeaderCells.indexOf("一句话简介");
          if (nameIndex !== -1 && introIndex === nameIndex + 1 && diff === 1) {
            fixedHeaderCells.splice(introIndex, 0, "ID");
          } else if (firstColIsNumeric && diff === 1) {
            fixedHeaderCells.unshift("序号");
          } else {
            while (fixedHeaderCells.length < maxCols) {
              fixedHeaderCells.push("");
            }
          }
        }

        // Ensure blank line before header so markdown parser recognizes table block
        if (actualHeaderIdx > 0 && normalized[actualHeaderIdx - 1].trim() !== "") {
          normalized.splice(actualHeaderIdx, 0, "");
        }
        const updatedHeaderIdx = normalized.length - 1;
        normalized[updatedHeaderIdx] = formatMarkdownTableRow(fixedHeaderCells);

        // Normalize delimiter row
        const fixedDelimiterCells: string[] = [];
        for (let col = 0; col < fixedHeaderCells.length; col += 1) {
          const orig = delimiterCells[col];
          if (orig && /^:?-{2,}:?$/.test(orig)) {
            fixedDelimiterCells.push(orig);
          } else {
            fixedDelimiterCells.push("---");
          }
        }
        normalized.push(formatMarkdownTableRow(fixedDelimiterCells));

        // Smart merge for broken/wrapped data rows (e.g. title truncated across lines with blank filler cols)
        const mergedDataRows: string[][] = [];
        for (let r = 0; r < dataRows.length; r += 1) {
          const cells = splitMarkdownTableRow(dataRows[r]) || [];
          const isFirstColIndex = cells.length > 0 && /^\d+$/.test(cells[0]);
          const trailingColsAllEmpty = cells.length > 2 && cells.slice(2).every((c) => !c);

          if (isFirstColIndex && trailingColsAllEmpty && r + 1 < dataRows.length) {
            const nextCells = splitMarkdownTableRow(dataRows[r + 1]) || [];
            const nextFirstNotIndex = nextCells.length > 0 && !/^\d+$/.test(nextCells[0]);
            if (nextFirstNotIndex) {
              const mergedTitle = `${cells[1]} ${nextCells[0]}`.trim();
              const combined = [cells[0], mergedTitle, ...nextCells.slice(1)];
              mergedDataRows.push(combined);
              r += 1;
              continue;
            }
          }
          mergedDataRows.push(cells);
        }

        // Normalize data rows
        for (const cells of mergedDataRows) {
          const paddedCells = [...cells];
          while (paddedCells.length < fixedHeaderCells.length) {
            paddedCells.push("");
          }
          if (paddedCells.length > fixedHeaderCells.length) {
            paddedCells.length = fixedHeaderCells.length;
          }
          normalized.push(formatMarkdownTableRow(paddedCells));
        }

        // Ensure separation after table
        if (j < joinedLines.length && joinedLines[j].trim() !== "") {
          normalized.push("");
        }

        i = j;
        continue;
      }
    }

    normalized.push(current);
    i += 1;
  }

  // 4. Restore code blocks
  let finalText = normalized.join("\n");
  for (let idx = 0; idx < codeBlockTokens.length; idx += 1) {
    finalText = finalText.replace(`__AHUB_CODE_BLOCK_${idx}__`, () => codeBlockTokens[idx]);
  }

  return finalText;
}

function preprocessContent(text: string): string {
  if (!text) return text;
  let processed = text;
  processed = joinSoftWrappedUrls(processed);
  processed = normalizeLooseMarkdownTables(processed);

  // Protect code blocks and inline code from regex modifications
  const codeTokens: string[] = [];
  processed = processed.replace(/(```[\s\S]*?```|`[^`\n]+`)/g, (match) => {
    const placeholder = `__AHUB_MD_CODE_${codeTokens.length}__`;
    codeTokens.push(match);
    return placeholder;
  });

  // Normalize standalone bold section titles (e.g. `**三、一条硬纪律**`, `**【核心观点】**`, or `**它到底在做什么**`) to Markdown headings
  processed = processed.replace(
    /(^|\n)[ \t]*\*\*([一二三四五六七八九十\d]+[、.．\s][^\n*]{2,80}|[【\[][^\n*]{2,80}[】\]])\*\*[ \t]*(?=\n|$)/g,
    "$1\n### $2\n"
  );
  processed = processed.replace(
    /(^|\n)[ \t]*\*\*([^\n*]{2,48})\*\*[ \t]*(?=\n|$)/g,
    (match, prefix: string, inner: string) => {
      const trimmed = inner.trim();
      // Skip sentences or speaker labels ending with punctuation (e.g. `**注意。**`, `**Adam：**`)
      if (/[。！？；：.!?;:]$/.test(trimmed)) {
        return match;
      }
      return `${prefix}\n### ${trimmed}\n`;
    }
  );

  // Normalize standalone Chinese numbered section titles (e.g. `一、现状诊断`) to Markdown headings
  processed = processed.replace(/(^|\n)[ \t]*([一二三四五六七八九十]+[、.．][^\n]{2,60})[ \t]*(?=\n|$)/g, "$1\n### $2\n");

  // Safely fix headings missing space at the start of a line (e.g. `^###Title` -> `^### Title`)
  processed = processed.replace(/(^|\n)(#{1,6})([^\s#\n])/g, "$1$2 $3");

  // Safely insert break if heading immediately follows sentence ending punctuation
  processed = processed.replace(/([。！？!?])\s*(#{1,6}\s+[^\n]+)/g, "$1\n\n$2");

  // Fix unordered lists missing space after bullet (e.g. `-AI 怎么介入` -> `- AI 怎么介入`)
  // Avoid modifying `--flag`, `---`, `->`, negative numbers `-123`, or HTML comments `<!--`
  processed = processed.replace(/(^|\n)([ \t]*)([-+])(?=[^\s\-+>0-9!|#])/g, "$1$2$3 ");

  // Fix ordered lists missing space after dot (e.g. `1.需求分析` -> `1. 需求分析`)
  // Avoid modifying decimals like `3.14` or version numbers like `1.0.0`
  processed = processed.replace(/(^|\n)([ \t]*)(\d{1,3}\.)(?=[^\s\d.])/g, "$1$2$3 ");

  // Fix checkbox task lists missing spaces (e.g. `-[ ]` -> `- [ ]`, `-[x]` -> `- [x]`)
  processed = processed.replace(/(^|\n)([ \t]*)-\s*\[([ xX])\]/g, "$1$2- [$3]");

  // Auto-fix broken markdown image syntax missing parentheses, e.g. `![]https://...` -> `![](https://...)`
  processed = processed.replace(/!\[(.*?)\][ \t]*(https?:\/\/[^\s\)\"\'<>]+)/g, "![$1]($2)");

  // Auto-fix broken markdown image syntax missing exclamation and parentheses for image URLs, e.g. `[]https://...jpg` -> `![](https://...jpg)`
  processed = processed.replace(/(?<!\!)\[(.*?)\][ \t]*(https?:\/\/[^\s\)\"\'<>]+\.(?:jpg|jpeg|png|gif|webp|svg|bmp)(?:\?[^\s\)\"\'<>]*)?)/gi, "![$1]($2)");

  // Auto-fix broken markdown link syntax missing parentheses, e.g. `[点击预订]https://...` -> `[点击预订](https://...)`
  processed = processed.replace(/(?<![!\\a-zA-Z0-9])\[([^\n\]]+)\][ \t]*(https?:\/\/[^\s\)\"\'<>]+)/g, "[$1]($2)");

  // Escape bare [text] that are NOT real Markdown links ([text](url)) or
  // reference links ([text][ref]). Without this remark-gfm treats them as
  // collapsed reference links and drops the leading `[` when the reference
  // is undefined — e.g. typing "[这里是一段话]" shows as "这里是一段话]".
  // Note: preserve task list checkboxes `[ ]` and `[x]`
  processed = processed.replace(/\[(?!\s*\]|[ xX]\])([^\]\n]*)\](?!\s*[\(\[])/g, "\\[$1\\]");

  // Restore protected code blocks
  for (let i = 0; i < codeTokens.length; i++) {
    processed = processed.replace(`__AHUB_MD_CODE_${i}__`, () => codeTokens[i]);
  }

  return processed;
}

function isPreviewableWebUrl(href: unknown): href is string {
  return typeof href === "string" && /^https?:\/\//i.test(href);
}

function decodeUrlComponent(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export function resolveLocalImageSrc(src: string, resolveBaseDir?: string): string {
  if (!src) return src;
  const trimmed = src.trim();
  const decoded = decodeUrlComponent(trimmed);

  // 1. Keep web urls, data URIs, blob URIs, server routes (/api, /mp-api, /mp), and already resolved /api/fs/raw intact
  if (/^(https?:\/\/|data:|blob:|\/api\/|\/mp-api\/|\/mp\/)/i.test(decoded)) {
    return decoded;
  }

  // 2. Extract file:// protocol
  let targetPath = decoded;
  if (/^file:\/\//i.test(targetPath)) {
    targetPath = targetPath.replace(/^file:\/\/(localhost)?/i, "");
    // On Windows file:///C:/path -> C:/path
    if (/^\/[a-zA-Z]:/.test(targetPath)) {
      targetPath = targetPath.slice(1);
    }
  }

  // 3. Handle relative paths (e.g. ./assets/photo.png or images/photo.png)
  const isWindowsAbsolute = /^[a-zA-Z]:[\\/]/.test(targetPath);
  const isUnixAbsolute = targetPath.startsWith("/");
  const isHomePath = targetPath.startsWith("~");

  if (!isWindowsAbsolute && !isUnixAbsolute && !isHomePath && resolveBaseDir) {
    const base = resolveBaseDir.replace(/[/\\]+$/, "");
    const rel = targetPath.replace(/^\.[/\\]/, "");
    const fullPath = `${base}/${rel}`;
    return `/api/fs/raw?path=${encodeURIComponent(fullPath)}&root=${encodeURIComponent(resolveBaseDir)}`;
  }

  // 4. Local absolute or home path
  return `/api/fs/raw?path=${encodeURIComponent(targetPath)}`;
}

function isLocalFileHref(href: unknown): href is string {
  if (typeof href !== "string") return false;
  const decodedHref = decodeUrlComponent(href);
  if (!decodedHref || decodedHref.startsWith("#") || /^[a-z][a-z0-9+.-]*:/i.test(decodedHref)) return false;
  return looksLikeFilePath(decodedHref);
}

function transformMarkdownUrl(url: string, key: string, resolveBaseDir?: string): string {
  // react-markdown treats `report.md:218` or `session://...` as a custom URL scheme and strips it.
  // Keep known local file references and session links intact so the chat click handler can open
  // the file or switch room while the default transform keeps all other links sanitized.
  if (key === "href" && (isLocalFileHref(url) || url.startsWith("session://"))) return url;
  if (key === "src") {
    const resolved = resolveLocalImageSrc(url, resolveBaseDir);
    return defaultUrlTransform(resolved);
  }
  return defaultUrlTransform(url);
}

const MINI_PROGRAM_HREF_PREFIX = "eden://mini-program/";

function miniProgramIdFromHref(href: unknown): string | null {
  if (typeof href !== "string" || !href.startsWith(MINI_PROGRAM_HREF_PREFIX)) return null;
  const encodedId = href.slice(MINI_PROGRAM_HREF_PREFIX.length);
  if (!encodedId) return null;
  try {
    return decodeURIComponent(encodedId);
  } catch {
    return encodedId;
  }
}

function linkTitleFromChildren(children: React.ReactNode): string | undefined {
  const text = React.Children.toArray(children)
    .map((child) => (typeof child === "string" || typeof child === "number" ? String(child) : ""))
    .join("")
    .trim();
  return text || undefined;
}

function markdownLinkClasses(
  variant: MarkdownVariant,
  darkUserBubble: boolean,
  isDarkTheme: boolean,
  isDefaultTheme: boolean
): string {
  const defaultThemeAgentColor = isDarkTheme
    ? "!text-[#58a6ff] hover:!text-[#79c0ff]"
    : "!text-[#0969da] hover:!text-[#0550ae]";

  const linkColor = variant === "user"
    ? (darkUserBubble
      ? "!text-[#2f2a25] hover:!text-[#2f2a25]/80"
      : "!text-inherit hover:!text-inherit/80")
    : (isDefaultTheme
      ? defaultThemeAgentColor
      : "!text-premium-primary hover:!text-premium-primary/80");

  return cn(
    "chat-message-link font-medium underline decoration-current/30 underline-offset-4 hover:decoration-current/90 transition-colors break-words [overflow-wrap:anywhere]",
    linkColor
  );
}

// Wrapper typography per variant. The element renderers (links, code, etc.) are
// shared; only spacing / heading scale / base color differ.
function wrapperClasses(variant: MarkdownVariant, needsInvert: boolean, darkUserBubble = false): string {
  if (variant === "article") {
    return cn(
      "prose max-w-none [overflow-wrap:anywhere]",
      "leading-[1.8] prose-p:leading-[1.8] prose-li:leading-[1.75]",
      "prose-p:my-4 prose-ul:my-4 prose-ol:my-4 prose-li:my-1.5",
      "prose-headings:font-bold prose-headings:tracking-tight prose-headings:text-foreground",
      "prose-headings:mt-8 prose-headings:mb-4 [&_:is(h1,h2,h3,h4,h5,h6):first-child]:!mt-0 prose-headings:leading-snug",
      "prose-h1:text-2xl prose-h2:text-xl prose-h2:border-b prose-h2:border-border/40 prose-h2:pb-2",
      "prose-h3:text-lg prose-h4:text-base",
      "prose-p:text-foreground/85 prose-li:text-foreground/85",
      "prose-strong:text-foreground prose-strong:font-semibold",
      "prose-hr:my-8 prose-hr:border-border/40",
      "prose-img:rounded-xl prose-img:my-6",
      "prose-ul:list-disc prose-ul:pl-6 prose-ol:list-decimal prose-ol:pl-6"
    );
  }
  // chat bubble (user / agent) — matches the previous MessageContent styling.
  return cn(
    "prose prose-sm max-w-none !text-inherit [overflow-wrap:anywhere]",
    (needsInvert || variant === "user") && "prose-invert",
    "leading-[1.6] prose-p:leading-[1.6] prose-li:leading-[1.55]",
    "prose-p:!mt-0 prose-pre:my-2 prose-ul:my-2 prose-ol:my-2 prose-li:my-1",
    "prose-p:!text-inherit prose-li:!text-inherit prose-ul:!text-inherit prose-ol:!text-inherit",
    "prose-li:marker:text-inherit",
    "prose-headings:mb-2 prose-headings:mt-4 [&_:is(h1,h2,h3,h4,h5,h6):first-child]:!mt-0",
    "prose-headings:!text-inherit prose-headings:font-semibold prose-headings:tracking-tight prose-headings:leading-snug",
    "prose-h1:text-[1.38em] prose-h2:text-[1.28em] prose-h3:text-[1.18em] prose-h4:text-[1.08em] prose-h5:text-[1em] prose-h6:text-[1em]",
    "prose-strong:!text-inherit prose-strong:font-semibold",
    "prose-hr:my-4 prose-hr:border-current/20",
    variant === "agent" && (needsInvert ? "prose-strong:text-white" : "prose-strong:text-premium-primary/90"),
    "prose-ol:list-decimal prose-ol:pl-5 prose-ul:list-disc prose-ul:pl-5",
    variant === "user"
      ? (darkUserBubble ? "!text-[#2f2a25]" : "!text-inherit")
      : (needsInvert ? "!text-white/95" : "!text-premium-text-primary")
  );
}

export function useProtectedMediaUrl(url?: string | null): {
  src: string | undefined;
  loading: boolean;
} {
  const [blobUrl, setBlobUrl] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState<boolean>(false);
  const cleanUrl = typeof url === "string" ? url : "";
  const isProtected = Boolean(cleanUrl && isProtectedUploadUrl(cleanUrl));

  React.useEffect(() => {
    if (!isProtected || !cleanUrl) {
      setBlobUrl(null);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    let nextBlobUrl = "";
    setLoading(true);
    fetch(cleanUrl, { signal: controller.signal })
      .then((response) =>
        response.ok ? response.blob() : Promise.reject(new Error("media unavailable"))
      )
      .then((blob) => {
        nextBlobUrl = URL.createObjectURL(blob);
        setBlobUrl(nextBlobUrl);
      })
      .catch(() => {
        setBlobUrl(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => {
      controller.abort();
      if (nextBlobUrl) URL.revokeObjectURL(nextBlobUrl);
    };
  }, [cleanUrl, isProtected]);

  if (!cleanUrl) return { src: undefined, loading: false };
  if (isProtected) return { src: blobUrl || undefined, loading };
  return { src: cleanUrl, loading: false };
}

export function isVideoMediaUrl(url?: unknown): boolean {
  if (!url || typeof url !== "string") return false;
  return /\.(mp4|webm|ogg|mov|m4v)($|[?&#])/i.test(url) || /[?&]path=[^&]*\.(mp4|webm|ogg|mov|m4v)($|[&#])/i.test(url);
}

interface ParsedImageDimensions {
  width?: string;
  height?: string;
  aspectRatio?: string;
  isCustomSized: boolean;
  cleanAlt: string;
}

function parseImageDimensions(
  rawAlt?: unknown,
  rawSrc?: unknown,
  props?: Record<string, any>
): ParsedImageDimensions {
  let cleanAlt = typeof rawAlt === "string" ? rawAlt : "";
  let customWidth: string | undefined = undefined;
  let customHeight: string | undefined = undefined;
  let aspectRatio: string | undefined = undefined;
  let isCustomSized = false;

  const tryComputeAspectRatio = (wStr?: string, hStr?: string) => {
    if (!wStr || !hStr) return undefined;
    const wNum = parseFloat(wStr);
    const hNum = parseFloat(hStr);
    if (wNum > 0 && hNum > 0) {
      return `${wNum} / ${hNum}`;
    }
    return undefined;
  };

  // 1. Direct HTML props e.g. <img width="300" height="200" />
  if (props?.width) {
    customWidth = String(props.width);
    isCustomSized = true;
  }
  if (props?.height) {
    customHeight = String(props.height);
    isCustomSized = true;
  }
  if (customWidth && customHeight) {
    aspectRatio = tryComputeAspectRatio(customWidth, customHeight);
  }

  // 2. Title attribute (e.g. ![alt](url "=300x200") or ![alt](url "=300x") or ![alt](url "w=300"))
  if (!isCustomSized && props?.title && typeof props.title === "string") {
    const titleMatch = props.title.match(/=(\d+%?)(?:x(\d+%?))?/);
    if (titleMatch) {
      if (titleMatch[1]) customWidth = titleMatch[1];
      if (titleMatch[2]) customHeight = titleMatch[2];
      isCustomSized = true;
    } else {
      const kvMatch = props.title.match(/(?:w|width)=(\d+%?)(?:[;, ]+(?:h|height)=(\d+%?))?/i);
      if (kvMatch) {
        if (kvMatch[1]) customWidth = kvMatch[1];
        if (kvMatch[2]) customHeight = kvMatch[2];
        isCustomSized = true;
      }
    }
    if (customWidth && customHeight) {
      aspectRatio = tryComputeAspectRatio(customWidth, customHeight);
    }
  }

  // 3. Alt text with pipe: ![描述|300](url), ![描述|300x200](url), ![描述|w=300](url), ![描述|50%](url)
  if (cleanAlt && cleanAlt.includes("|")) {
    const pipeIndex = cleanAlt.lastIndexOf("|");
    const prefix = cleanAlt.slice(0, pipeIndex).trim();
    const sizePart = cleanAlt.slice(pipeIndex + 1).trim().toLowerCase();

    // Preset sizing
    if (sizePart === "sm" || sizePart === "small") {
      customWidth = "220px";
      cleanAlt = prefix;
      isCustomSized = true;
    } else if (sizePart === "md" || sizePart === "medium") {
      customWidth = "360px";
      cleanAlt = prefix;
      isCustomSized = true;
    } else if (sizePart === "lg" || sizePart === "large") {
      customWidth = "520px";
      cleanAlt = prefix;
      isCustomSized = true;
    } else if (sizePart === "full" || sizePart === "max") {
      customWidth = "100%";
      cleanAlt = prefix;
      isCustomSized = true;
    } else {
      // Dimensions e.g. 300, 300x200, 50%, w=300, w=300;h=200
      const dimMatch = sizePart.match(/^(?:(?:w|width)=)?(\d+(?:px|%)?)(?:[x*](?:(?:h|height)=)?(\d+(?:px|%)?))?$/i);
      if (dimMatch) {
        customWidth = dimMatch[1];
        if (dimMatch[2]) customHeight = dimMatch[2];
        cleanAlt = prefix;
        isCustomSized = true;
      } else {
        const kvMatch = sizePart.match(/(?:w|width)=(\d+(?:px|%)?)(?:[;, ]+(?:h|height)=(\d+(?:px|%)?))?/i);
        if (kvMatch) {
          customWidth = kvMatch[1];
          if (kvMatch[2]) customHeight = kvMatch[2];
          cleanAlt = prefix;
          isCustomSized = true;
        }
      }
    }
    if (customWidth && customHeight) {
      aspectRatio = tryComputeAspectRatio(customWidth, customHeight);
    }
  }

  // 4. URL query parameters
  // 注意：电商平台（如叮咚买菜、天猫）及各类云存储 CDN 经常在图片 URL 中携带原始分辨率元数据，
  // 如 `?width=800&height=800` 或 `?w=1920&h=1080`。
  // 这些是素材原图尺寸，绝不能作为 CSS 强制写死的高度（否则在手机端或聊天气泡中会导致 800px 巨幅上下空白）。
  // - 若存在 size=small|medium 等显式 UI 语义，则作为 customWidth；
  // - 若仅存在原图宽高，仅用于计算 aspectRatio 防止布局抖动（CLS），不强制写死 CSS height，
  //   且不判定为 isCustomSized，保持聊天气泡优雅紧凑的缩略图展示。
  if (!isCustomSized && typeof rawSrc === "string") {
    try {
      const qIndex = rawSrc.indexOf("?");
      if (qIndex !== -1) {
        const queryStr = rawSrc.slice(qIndex + 1);
        const params = new URLSearchParams(queryStr);
        const size = params.get("size");

        if (size) {
          const sLower = size.toLowerCase();
          if (sLower === "small" || sLower === "sm") {
            customWidth = "220px";
            isCustomSized = true;
          } else if (sLower === "medium" || sLower === "md") {
            customWidth = "360px";
            isCustomSized = true;
          } else if (sLower === "large" || sLower === "lg") {
            customWidth = "520px";
            isCustomSized = true;
          } else if (sLower === "full") {
            customWidth = "100%";
            isCustomSized = true;
          }
        }

        const w = params.get("w") || params.get("width");
        const h = params.get("h") || params.get("height");
        if (w && h) {
          const computedRatio = tryComputeAspectRatio(w, h);
          if (computedRatio) {
            aspectRatio = computedRatio;
          }
        }
      }
    } catch (_) { }
  }

  // Format unit to px if bare number
  if (customWidth && /^\d+$/.test(customWidth)) {
    customWidth = `${customWidth}px`;
  }
  if (customHeight && /^\d+$/.test(customHeight)) {
    customHeight = `${customHeight}px`;
  }

  return { width: customWidth, height: customHeight, aspectRatio, isCustomSized, cleanAlt };
}

export const ResilientVideoPlayer = React.memo(function ResilientVideoPlayer({
  src,
  alt,
  variant,
}: {
  src: string;
  alt?: string;
  variant?: string;
}) {
  const { src: resolvedPlayableSrc } = useProtectedMediaUrl(src);
  const playableSrc = resolvedPlayableSrc || "";
  const [hasError, setHasError] = React.useState(false);
  const [reloadKey, setReloadKey] = React.useState(0);
  const [isFullscreen, setIsFullscreen] = React.useState(false);
  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const containerRef = React.useRef<HTMLDivElement | null>(null);

  // 监听全屏变更状态，无论由原生控制条、双击手势还是系统快捷键触发，保持状态同步
  React.useEffect(() => {
    const handleFullscreenChange = () => {
      const v = videoRef.current;
      const c = containerRef.current;
      const activeEl = document.fullscreenElement || (document as any).webkitFullscreenElement;
      const isFs = Boolean(activeEl && (activeEl === v || activeEl === c || c?.contains(activeEl)));
      setIsFullscreen(isFs);
    };

    document.addEventListener("fullscreenchange", handleFullscreenChange);
    document.addEventListener("webkitfullscreenchange", handleFullscreenChange);
    return () => {
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
      document.removeEventListener("webkitfullscreenchange", handleFullscreenChange);
    };
  }, []);

  // 退出全屏安全兜底
  const handleExitFullscreen = React.useCallback(async (e?: React.SyntheticEvent) => {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    try {
      if (document.fullscreenElement || (document as any).webkitFullscreenElement) {
        if (document.exitFullscreen) {
          await document.exitFullscreen();
        } else if ((document as any).webkitExitFullscreen) {
          await (document as any).webkitExitFullscreen();
        }
      }
    } catch (err) {
      console.warn("[Video] Exit fullscreen error:", err);
    }
  }, []);

  // 切换全屏状态（支持双击视频画面自由切换）
  const handleToggleFullscreen = React.useCallback(async (e?: React.SyntheticEvent) => {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    try {
      const isFs = Boolean(document.fullscreenElement || (document as any).webkitFullscreenElement);
      if (isFs) {
        await handleExitFullscreen();
      } else {
        const target = videoRef.current;
        if (target) {
          if (target.requestFullscreen) {
            await target.requestFullscreen();
          } else if ((target as any).webkitRequestFullscreen) {
            await (target as any).webkitRequestFullscreen();
          }
        }
      }
    } catch (err) {
      console.warn("[Video] Toggle fullscreen error:", err);
    }
  }, [handleExitFullscreen]);

  // 全屏状态下按 ESC 安全退出的兜底监听
  React.useEffect(() => {
    if (!isFullscreen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.keyCode === 27) {
        handleExitFullscreen();
      }
    };
    window.addEventListener("keydown", handleKeyDown, { capture: true });
    return () => {
      window.removeEventListener("keydown", handleKeyDown, { capture: true });
    };
  }, [isFullscreen, handleExitFullscreen]);

  return (
    <div
      ref={containerRef}
      className={cn(
        "not-prose my-3 w-full max-w-2xl overflow-hidden rounded-xl border border-border/40 bg-black/95 shadow-md relative group select-none",
        variant === "article" ? "my-6" : "my-3",
        isFullscreen && "fixed inset-0 z-[9999] m-0 max-w-none w-screen h-screen rounded-none border-0 bg-black flex items-center justify-center"
      )}
    >
      {hasError ? (
        <div className="p-4 text-center text-sm text-amber-300/90 bg-amber-950/20 border border-amber-500/20 rounded-lg m-2">
          <p className="font-medium text-xs">无法直接在聊天窗口播放此视频</p>
          <p className="text-[11px] text-white/50 mt-1">文件可能尚在后台渲染中，或格式需要外部播放器解码</p>
          <div className="mt-2.5 flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => {
                setHasError(false);
                setReloadKey((k) => k + 1);
              }}
              className="text-xs px-2.5 py-1 rounded bg-white/10 hover:bg-white/20 text-white transition-colors"
            >
              重试加载
            </button>
            <a
              href={playableSrc || src}
              target="_blank"
              rel="noreferrer"
              className="text-xs px-2.5 py-1 rounded bg-primary text-primary-foreground hover:bg-primary/90 transition-colors"
              onClick={(e) => e.stopPropagation()}
            >
              在新标签页打开
            </a>
          </div>
        </div>
      ) : (
        <>
          <video
            ref={videoRef}
            key={reloadKey}
            controls
            playsInline
            preload="metadata"
            className={cn(
              "!my-0 w-full object-contain bg-black block cursor-pointer transition-all",
              isFullscreen ? "w-full h-full max-h-screen" : "max-h-[72vh]"
            )}
            src={playableSrc || undefined}
            title={alt || undefined}
            onDoubleClick={handleToggleFullscreen}
            onError={() => {
              setHasError(true);
            }}
          >
            您的设备暂不支持直接播放该视频，请在新标签页打开或下载后查看。
          </video>
          {isFullscreen && (
            <button
              type="button"
              onClick={handleExitFullscreen}
              className="absolute top-4 right-4 z-50 flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-black/60 hover:bg-black/90 text-white/90 hover:text-white border border-white/20 text-xs backdrop-blur-md shadow-lg transition-all"
              title="退出全屏 (ESC)"
            >
              <Minimize2 size={14} />
              <span>退出全屏</span>
            </button>
          )}
        </>
      )}
    </div>
  );
});

const SourceFooterBlockquote = ({ children, variant, ...props }: any) => {
  const [expanded, setExpanded] = useState(false);

  // 1. 递归提取纯文本，判断是否是来源块
  const rawText = React.useMemo(() => {
    let text = "";
    function extract(n: any) {
      if (!n) return;
      if (typeof n === "string" || typeof n === "number") {
        text += n;
      } else if (Array.isArray(n)) {
        n.forEach(extract);
      } else if (n.props?.children) {
        extract(n.props.children);
      }
    }
    extract(children);
    return text;
  }, [children]);

  const isSourceBlock = rawText.includes("📌") && (rawText.includes("来源") || rawText.includes("来源会话"));

  if (!isSourceBlock) {
    return (
      <blockquote
        {...props}
        className={cn(
          "border-l-4 py-1 pl-3.5 not-italic rounded-r-lg my-3 text-inherit",
          variant === "user"
            ? "border-current/40 bg-black/10 dark:bg-white/10"
            : "border-primary/30 bg-primary/5"
        )}
      >
        {children}
      </blockquote>
    );
  }

  // 2. 将 children 精准拆分为结构化的来源项，支持单行换行与列表两种形式
  const { header, entries } = React.useMemo(() => {
    const rawList: any[][] = [];
    let cur: any[] = [];

    function splitNode(node: any) {
      if (!node) return;
      if (Array.isArray(node)) {
        node.forEach(splitNode);
        return;
      }
      if (typeof node === "string") {
        if (node.includes("\n")) {
          const parts = node.split(/\n+/);
          for (let i = 0; i < parts.length; i += 1) {
            const part = parts[i];
            if (i > 0 && cur.length > 0) {
              rawList.push([...cur]);
              cur.length = 0;
            }
            if (part) cur.push(part);
          }
          return;
        }
      }
      if (node.type === "p" || node.type === "li") {
        splitNode(node.props?.children);
        if (cur.length > 0) {
          rawList.push([...cur]);
          cur.length = 0;
        }
        return;
      }
      if (node.type === "ul" || node.type === "ol") {
        splitNode(node.props?.children);
        return;
      }
      if (node.type === "br") {
        if (cur.length > 0) {
          rawList.push([...cur]);
          cur.length = 0;
        }
        return;
      }
      cur.push(node);
    }

    splitNode(children);
    if (cur.length > 0) rawList.push([...cur]);

    const filtered = rawList.filter((it) =>
      it.some((x) => (typeof x === "string" ? x.trim() : Boolean(x)))
    );

    function hasLink(item: any[]) {
      let found = false;
      function check(n: any) {
        if (!n || found) return;
        if (Array.isArray(n)) {
          n.forEach(check);
          return;
        }
        if (n.type === "a" || n.props?.href) {
          found = true;
          return;
        }
        if (n.props?.children) check(n.props.children);
      }
      check(item);
      return found;
    }

    function getLinkHref(item: any[]) {
      let href = "";
      function check(n: any) {
        if (!n || href) return;
        if (Array.isArray(n)) {
          n.forEach(check);
          return;
        }
        if (n.props?.href) {
          href = n.props.href;
          return;
        }
        if (n.props?.children) check(n.props.children);
      }
      check(item);
      return href;
    }

    let detectedHeader: any[] | null = null;
    let detectedEntries = filtered;

    if (
      filtered.length > 1 &&
      !hasLink(filtered[0]) &&
      filtered.slice(1).some(hasLink)
    ) {
      detectedHeader = filtered[0];
      detectedEntries = filtered.slice(1);
    }

    // Deduplicate entries by href target
    const seenHrefs = new Set<string>();
    const deduped: any[][] = [];
    for (const ent of detectedEntries) {
      const href = getLinkHref(ent);
      if (href) {
        if (seenHrefs.has(href)) continue;
        seenHrefs.add(href);
      }
      deduped.push(ent);
    }

    return {
      header: detectedHeader,
      entries: deduped.length > 0 ? deduped : filtered,
    };
  }, [children]);

  // 如果解析出的来源项只有 1 条，严格单行展示
  if (entries.length <= 1) {
    return (
      <div
        {...props}
        className="not-prose my-3 flex items-center gap-1.5 rounded-lg border border-border/40 bg-muted/30 px-3 py-1.5 text-[12px] text-muted-foreground/90 transition-colors"
      >
        {header && <span className="shrink-0 font-medium">{header}</span>}
        <div className="min-w-0 flex-1 truncate">{entries[0] || children}</div>
      </div>
    );
  }

  // 如果有多条来源（>= 2 个）：默认单行紧凑展示，用户点击展开才展示剩余所有来源！
  return (
    <div className="not-prose my-3 rounded-lg border border-border/40 bg-muted/20 text-[12px] text-muted-foreground/90 overflow-hidden transition-all">
      <div className="flex items-center justify-between gap-2 px-3 py-1.5">
        <div className="min-w-0 flex-1 truncate flex items-center gap-1.5">
          {header && <span className="shrink-0 font-medium">{header}</span>}
          <span className="truncate">{entries[0]}</span>
        </div>
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setExpanded(!expanded);
          }}
          className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border/50 bg-background/80 px-2 py-0.5 text-[11px] font-medium text-foreground/80 hover:bg-accent hover:text-accent-foreground transition-colors cursor-pointer select-none"
        >
          {expanded ? (
            <>
              收起 <ChevronUp className="h-3 w-3" />
            </>
          ) : (
            <>
              +{entries.length - 1} 场会话 <ChevronDown className="h-3 w-3" />
            </>
          )}
        </button>
      </div>

      {expanded && (
        <div className="space-y-1.5 border-t border-border/30 bg-muted/40 px-3 py-2 animate-in fade-in-50 duration-150">
          {entries.slice(1).map((item, idx) => (
            <div key={idx} className="flex items-center gap-1 py-0.5 border-b border-border/20 last:border-b-0">
              <span className="text-muted-foreground/50 shrink-0">•</span>
              <div className="min-w-0 flex-1 truncate">{item}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

function MarkdownViewComponent({
  content,
  variant = "agent",
  className,
  resolveBaseDir,
  enableLinkPreview = false,
  inlineTextEntities,
  mentionLabels,
}: MarkdownViewProps) {
  const theme = useThemeStore((s) => s.theme);
  const openLinksInSidebar = useUiSettingsStore((s) => s.openLinksInSidebar);
  const isDarkTheme = theme === "dark" || theme.startsWith("dark-");
  const isDefaultTheme = theme === "light" || theme === "dark";
  const darkUserBubble = variant === "user" && theme === "dark";
  // Bubbles sit on colored backgrounds and need light text; the article sits on
  // the page background and uses normal foreground tokens.
  const needsInvert = variant === "user" ? true : variant === "agent" ? isDarkTheme : false;

  const linkClass = markdownLinkClasses(variant, darkUserBubble, isDarkTheme, isDefaultTheme);
  const handleMarkdownLinkClick = React.useCallback<MarkdownLinkClickHandler>((e, href, children) => {
    const miniProgramId = miniProgramIdFromHref(href);
    if (miniProgramId) {
      e.preventDefault();
      e.stopPropagation();
      window.dispatchEvent(
        new CustomEvent("open-mini-program-detail", {
          detail: { appId: miniProgramId, title: linkTitleFromChildren(children) },
        })
      );
      return;
    }

    if (typeof href === "string" && href.startsWith("session://")) {
      e.preventDefault();
      e.stopPropagation();
      const targetSessionId = href.replace(/^session:\/\//, "").trim();
      if (targetSessionId) {
        useExtensionStore.getState().setActiveExtension("eden.builtin.task");
        window.dispatchEvent(
          new CustomEvent("eden:focus-task-session", {
            detail: { sessionId: targetSessionId },
          })
        );
      }
      return;
    }

    if (isLocalFileHref(href)) {
      e.preventDefault();
      e.stopPropagation();
      const fileReference = parseFileReference(decodeUrlComponent(href));
      window.dispatchEvent(
        new CustomEvent("open-file-detail", {
          detail: {
            path: fileReference.path,
            baseDir: resolveBaseDir,
            line: fileReference.line,
            column: fileReference.column,
          },
        })
      );
      return;
    }

    if (enableLinkPreview && openLinksInSidebar && isPreviewableWebUrl(href)) {
      e.preventDefault();
      e.stopPropagation();
      window.dispatchEvent(
        new CustomEvent("open-link-detail", {
          detail: { url: href, title: linkTitleFromChildren(children) },
        })
      );
    }
  }, [enableLinkPreview, openLinksInSidebar, resolveBaseDir]);

  const processed = preprocessContent(content);

  const customUrlTransform = React.useCallback(
    (url: string, key: string) => transformMarkdownUrl(url, key, resolveBaseDir),
    [resolveBaseDir]
  );

  const components = React.useMemo(() => ({
    img: ({ node, src, alt, ...props }: any) => {
      const resolvedSrc = typeof src === "string" ? resolveLocalImageSrc(src, resolveBaseDir) : src;
      const isVideo = isVideoMediaUrl(src) || isVideoMediaUrl(resolvedSrc);

      if (isVideo && typeof resolvedSrc === "string") {
        return <ResilientVideoPlayer src={resolvedSrc} alt={alt} variant={variant} />;
      }

      const { width, height, aspectRatio, isCustomSized, cleanAlt } = parseImageDimensions(alt, src, props);

      // 聊天气泡内优雅自适应：
      // 默认紧凑缩略图（max 380px wide, max 360px high），避免超大图片打破对话流；
      // 自定义尺寸时保持 max-w-full，高度永远遵循 auto 配合 aspectRatio 响应式伸缩，彻底杜绝上下大面积空白。
      const sizeClass = variant === "article"
        ? "max-w-full h-auto my-6"
        : isCustomSized
          ? "my-2.5 max-w-full h-auto"
          : "max-w-[380px] max-h-[360px] w-auto h-auto my-2.5";

      const customStyle: React.CSSProperties = {
        ...(props.style || {}),
        ...(width ? { width, maxWidth: "100%" } : {}),
        ...(aspectRatio ? { aspectRatio } : {}),
        // 关键：高度保持自适应并以 height（若有）作为 maxHeight 限制，杜绝定高导致的 letterbox 巨幅上下空白
        height: "auto",
        ...(height ? { maxHeight: height } : {}),
      };

      return (
        <img
          {...props}
          src={resolvedSrc}
          alt={cleanAlt}
          title={cleanAlt || props.title}
          loading="lazy"
          referrerPolicy="no-referrer"
          style={customStyle}
          className={cn(
            "rounded-xl border border-border/40 object-contain shadow-sm cursor-zoom-in transition-all hover:opacity-95 block",
            sizeClass
          )}
          onClick={(e) => {
            props.onClick?.(e);
            if (e.defaultPrevented) return;
            if (resolvedSrc) {
              window.dispatchEvent(
                new CustomEvent("open-image-preview", {
                  detail: { src: resolvedSrc, alt: cleanAlt },
                })
              );
            }
          }}
        />
      );
    },
    h1: ({ children, node, ...props }: any) => (
      <h1
        {...props}
        className={
          variant === "article"
            ? undefined
            : "text-[1.38em] font-bold tracking-tight !mt-7 !mb-3 first:!mt-0 text-inherit leading-snug"
        }
      >
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </h1>
    ),
    h2: ({ children, node, ...props }: any) => (
      <h2
        {...props}
        className={
          variant === "article"
            ? undefined
            : "text-[1.28em] font-bold tracking-tight !mt-6.5 !mb-2.5 first:!mt-0 text-inherit leading-snug"
        }
      >
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </h2>
    ),
    h3: ({ children, node, ...props }: any) => (
      <h3
        {...props}
        className={
          variant === "article"
            ? undefined
            : "text-[1.18em] font-bold tracking-tight !mt-6 !mb-2.5 first:!mt-0 text-inherit leading-snug"
        }
      >
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </h3>
    ),
    h4: ({ children, node, ...props }: any) => (
      <h4
        {...props}
        className={
          variant === "article"
            ? undefined
            : "text-[1.08em] font-semibold tracking-tight !mt-4.5 !mb-1.5 first:!mt-0 text-inherit leading-snug"
        }
      >
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </h4>
    ),
    p: ({ children, node, ...props }: any) => {
      // 避免 react-markdown 将图片/视频等渲染为块级容器时直接包裹在 <p> 内，
      // 引发 HTML 规范冲突与 React hydration 警告 (<div> cannot be a descendant of <p>)
      const hasBlockChild = Boolean(
        node?.children?.some(
          (child: any) =>
            child.type === "element" &&
            (child.tagName === "img" || child.tagName === "pre" || child.tagName === "div")
        )
      );
      const className =
        variant === "article"
          ? undefined
          : "!mt-0 !mb-3.5 last:!mb-0 leading-[1.75] text-inherit";
      const content = mapText(
        children,
        variant,
        inlineTextEntities,
        mentionLabels,
        linkClass,
        handleMarkdownLinkClick
      );

      if (hasBlockChild) {
        return (
          <div {...props} className={className}>
            {content}
          </div>
        );
      }

      return (
        <p {...props} className={className}>
          {content}
        </p>
      );
    },
    li: ({ children, node, ...props }: any) => (
      <li {...props} className={variant === "agent" ? "my-1.5 leading-[1.7]" : undefined}>
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </li>
    ),
    strong: ({ children, node, ...props }: any) => <strong {...props}>{mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}</strong>,
    em: ({ children, node, ...props }: any) => <em {...props}>{mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}</em>,
    a: ({ node: _node, children, ...props }: any) => {
      const href = props.href;
      if (typeof href === "string" && href.startsWith("session://")) {
        return (
          <button
            type="button"
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              const targetSessionId = href.replace(/^session:\/\//, "").trim();
              if (targetSessionId) {
                useExtensionStore.getState().setActiveExtension("eden.builtin.task");
                window.dispatchEvent(
                  new CustomEvent("eden:focus-task-session", {
                    detail: { sessionId: targetSessionId },
                  })
                );
              }
            }}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 my-1 rounded-lg text-[12px] font-medium bg-primary/10 text-primary hover:bg-primary/20 hover:text-primary transition-all duration-150 border border-primary/25 shadow-xs cursor-pointer select-none active:scale-[0.98]"
          >
            <Layers size={13} className="shrink-0 text-primary" />
            <span>{children}</span>
          </button>
        );
      }
      return (
        <ResilientMarkdownLink
          {...props}
          href={href}
          className={linkClass}
          onLinkClick={(e, targetHref, linkChildren) => {
            if (typeof targetHref === "string") handleMarkdownLinkClick(e, targetHref, linkChildren);
          }}
        >
          {children}
        </ResilientMarkdownLink>
      );
    },
    pre: ({ node, children }: any) => {
      const codeText = (node?.children?.[0]?.children?.[0]?.value ?? "")
        .replace(/\n$/, "").trim().replace(/^[`'"\s]+|[`'"\s]+$/g, "");
      if (codeText && !codeText.includes("\n") && looksLikeFilePath(codeText)) {
        return <p className="!mt-0 !mb-1.5">{children}</p>;
      }
      return <>{children}</>;
    },
    code: ({ node, inline, className: codeClassName, children, ...props }: any) => {
      const codeContent = String(children).replace(/\n$/, "");
      const isMultiline = codeContent.includes("\n");
      const isFenced = /\blanguage-/.test(codeClassName || "");
      const treatAsInline = inline ?? (!isMultiline && !isFenced);

      const rawPath = codeContent.trim().replace(/^[`'"\s]+|[`'"\s]+$/g, "");
      const fileReference = parseFileReference(rawPath);
      // A bare filename (no path separator) can only be located if we know the
      // session's working dir; otherwise leave it as plain code so we don't
      // render a link that resolves to nothing.
      const isBareName = !/[/\\]/.test(fileReference.path);
      const isClickablePath =
        looksLikeFilePath(rawPath) && (!isBareName || !!resolveBaseDir);
      if (!isMultiline && isClickablePath) {
        const fileName = fileReference.path.replace(/[/\\]+$/, "").split(/[/\\]/).pop() || fileReference.path;
        return (
          <span
            role="button"
            title={rawPath}
            onClick={(e) => {
              e.stopPropagation();
              window.dispatchEvent(new CustomEvent("open-file-detail", {
                detail: {
                  path: fileReference.path,
                  baseDir: resolveBaseDir,
                  line: fileReference.line,
                  column: fileReference.column,
                },
              }));
            }}
            className={cn(
              "cursor-pointer font-medium transition-colors hover:underline underline-offset-2 break-all",
              variant === "user" ? (darkUserBubble ? "!text-[#5a4638]" : "!text-white")
                : variant === "article" ? "!text-primary"
                  : (isDefaultTheme
                    ? (isDarkTheme ? "!text-[#58a6ff] hover:!text-[#79c0ff]" : "!text-[#0969da] hover:!text-[#0550ae]")
                    : "!text-premium-primary hover:!text-premium-primary/80")
            )}
          >
            {fileName}
          </span>
        );
      }

      if (treatAsInline) {
        return (
          <code
            className={cn(
              "px-1 py-0.5 rounded font-mono text-[0.85em]",
              variant === "user"
                ? "bg-black/10 dark:bg-white/15 text-inherit"
                : variant === "article"
                  ? "bg-muted text-primary"
                  : (needsInvert ? "bg-white/10 text-white/90" : "bg-black/[0.05] text-premium-text-primary")
            )}
            {...props}
          >
            {children}
          </code>
        );
      }

      const lang = (codeClassName || "").replace(/language-/, "").trim();

      if (isMermaidCode(lang, codeContent)) {
        return (
          <Suspense
            fallback={
              <div className="my-4 p-4 rounded-xl border border-border bg-card/60 flex items-center justify-center gap-2 text-xs text-muted-foreground animate-pulse">
                <span className="inline-block size-3 rounded-full border-2 border-primary border-t-transparent animate-spin" />
                <span>图表加载中...</span>
              </div>
            }
          >
            <LazyMermaidDiagram
              code={codeContent}
              isDarkTheme={isDarkTheme}
            />
          </Suspense>
        );
      }

      return (
        <div className="not-prose relative group my-4 max-w-full min-w-0 rounded-xl overflow-hidden border border-border">
          <div className="flex items-center justify-between pl-3 pr-1.5 py-1.5 bg-muted border-b border-border">
            <span className="text-[11px] font-mono text-muted-foreground tracking-wide">
              {lang || "text"}
            </span>
            <CopyButton content={codeContent} className="opacity-0 group-hover:opacity-100 transition-opacity duration-200" />
          </div>
          {/* 超长行（如长 URL）强制折行，从根上消除横向溢出，不再依赖 flex链逐级约束 */}
          <div className="max-w-full overflow-x-auto">
            <Suspense fallback={<pre className="m-0 p-3 text-[13px] whitespace-pre-wrap break-words">{codeContent}</pre>}>
              <SyntaxHighlighter
                language={lang || "text"}
                isDarkTheme={isDarkTheme}
                PreTag="div"
                wrapLongLines
                customStyle={{
                  margin: 0,
                  padding: "14px 16px",
                  fontSize: 13,
                  lineHeight: 1.6,
                  maxWidth: "100%",
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-word",
                  overflowWrap: "anywhere",
                }}
                codeTagProps={{
                  style: {
                    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                    overflowWrap: "anywhere",
                  },
                }}
              >
                {codeContent}
              </SyntaxHighlighter>
            </Suspense>
          </div>
        </div>
      );
    },
    blockquote: ({ node, children, ...props }: any) => (
      <SourceFooterBlockquote {...props} variant={variant}>
        {children}
      </SourceFooterBlockquote>
    ),
    // 宽表格兜底：包一层横向滚动，超宽列在表格内滚动，绝不撑宽外层布局
    table: ({ node, children, ...props }: any) => (
      <div className="markdown-table-shell not-prose my-4 max-w-full min-w-0 overflow-x-auto rounded-xl">
        <table {...props} className="markdown-table w-full border-collapse text-[0.9em] text-inherit">
          {children}
        </table>
      </div>
    ),
    th: ({ node, children, ...props }: any) => (
      <th {...props} className="markdown-table-cell markdown-table-header px-3 py-2 text-left font-semibold whitespace-nowrap">
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </th>
    ),
    td: ({ node, children, ...props }: any) => (
      <td {...props} className="markdown-table-cell px-3 py-2 align-top">
        {mapText(children, variant, inlineTextEntities, mentionLabels, linkClass, handleMarkdownLinkClick)}
      </td>
    ),
  }), [
    resolveBaseDir,
    variant,
    inlineTextEntities,
    mentionLabels,
    linkClass,
    handleMarkdownLinkClick,
    isDefaultTheme,
    isDarkTheme,
    needsInvert,
    darkUserBubble,
  ]);

  return (
    <div className={cn(wrapperClasses(variant, needsInvert, darkUserBubble), "min-w-0 max-w-full", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkBreaks]}
        urlTransform={customUrlTransform}
        components={components}
      >
        {processed}
      </ReactMarkdown>
    </div>
  );
}

export const MarkdownView = React.memo(MarkdownViewComponent);
