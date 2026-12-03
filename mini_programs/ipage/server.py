"""AHub mini-program backend for the iipage whiteboard.

Serves two things from one stdlib-only HTTP server:
  1. The built React app (../dist) at "/" — AHub opens it via serveUi=true,
     so the iframe points at this server's root and absolute asset paths work.
     index.html is served with an injected `window.__AHUB__ = true` flag which
     activates the app's sync layer (src/hooks/useAhubSync.ts).
  2. A JSON API under /api:
     - Agent-facing apiActions (declared in app.json): multi-board CRUD,
       card/connection operations. Agents pass plain text; the server builds
       the Slate rich-text structure (paragraphs + inline #tag nodes) that the
       React editor expects, and extracts plain text back when reading.
     - UI sync endpoints (/api/ui/*): the React app polls for versions and
       pushes whole-board snapshots; agent mutations bump the version so the
       open UI picks them up within ~1.5s, and vice versa.

Storage: ahub-miniapp/data/store.json (atomic rewrite on each mutation).
Listens on $PORT (injected by AHub's MiniProgramRuntime), binds 127.0.0.1.
"""
import json
import mimetypes
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(BASE_DIR)
DIST_DIR = os.path.join(BASE_DIR, "dist") if os.path.exists(os.path.join(BASE_DIR, "dist")) else (BASE_DIR if os.path.exists(os.path.join(BASE_DIR, "index.html")) else os.path.join(REPO_DIR, "dist"))
DATA_DIR = os.path.abspath(os.environ.get("AHUB_MP_DATA_DIR") or os.path.join(BASE_DIR, "data"))
STORE_PATH = os.path.join(DATA_DIR, "store.json")

_LOCK = threading.Lock()

DEFAULT_BOARD_ID = "current"
DEFAULT_BOARD_TITLE = "我的白板"

# Friendly color name -> (light id, dark id). Index-aligned with the app's
# LIGHT_CARD_COLORS / DARK_CARD_COLORS palettes (theme switching maps by index).
CARD_COLORS = {
    "default": ("default", "dark-default"),
    "yellow": ("yellow", "dark-blue"),
    "blue": ("blue", "dark-purple"),
    "green": ("green", "dark-green"),
    "pink": ("pink", "dark-pink"),
    "purple": ("purple", "dark-violet"),
    "orange": ("orange", "dark-orange"),
    "slate": ("slate", "dark-slate"),
}

# Frame border/background presets, mirroring FrameStylePicker.tsx's FRAME_BORDER_COLORS /
# FRAME_BACKGROUND_COLORS so agent-created frames look identical to hand-drawn ones.
FRAME_DEFAULT_BORDER = "#007acc"
FRAME_DEFAULT_BACKGROUND = "rgba(0, 122, 204, 0.05)"

FRAME_BORDER_COLOR_MAP = {
    "none": "none",
    "blue": "#3B82F6",
    "gray": "#6B7280",
    "green": "#10B981",
    "red": "#EF4444",
    "purple": "#8B5CF6",
    "orange": "#F59E0B",
    "pink": "#EC4899",
}

FRAME_BG_COLOR_MAP = {
    "transparent": "transparent",
    "blue": "rgba(59, 130, 246, 0.4)",
    "gray": "rgba(107, 114, 128, 0.4)",
    "green": "rgba(16, 185, 129, 0.4)",
    "red": "rgba(239, 68, 68, 0.4)",
    "purple": "rgba(139, 92, 246, 0.4)",
    "orange": "rgba(245, 159, 11, 0.4)",
    "pink": "rgba(236, 72, 153, 0.4)",
}

# Base RGB (no alpha) for each fill preset, used to re-derive a frame's
# backgroundColor when an agent sets `opacity` independent of (or together
# with) `background_color` — mirrors the opacity slider in FrameStylePicker.tsx,
# which just rewrites the alpha channel of whatever color is already picked.
FRAME_BG_BASE_RGB = {
    "blue": (59, 130, 246),
    "gray": (107, 114, 128),
    "green": (16, 185, 129),
    "red": (239, 68, 68),
    "purple": (139, 92, 246),
    "orange": (245, 159, 11),
    "pink": (236, 72, 153),
}
FRAME_DEFAULT_BG_RGB = (0, 122, 204)  # matches FRAME_DEFAULT_BACKGROUND

# Card border presets, mirroring CardColorPicker.tsx's `borderColors`.
CARD_BORDER_COLOR_MAP = {
    "gray-light": "#D1D5DB",
    "gray-dark": "#6B7280",
    "blue": "#3B82F6",
    "green": "#10B981",
    "red": "#EF4444",
    "purple": "#8B5CF6",
    "orange": "#F59E0B",
    "pink": "#EC4899",
}

# Connection line color presets, mirroring SimpleConnectionLayer.tsx's `commonColors`.
# "default" maps to '' (empty string), which the frontend renders as its
# theme-aware var(--connection-default) instead of a fixed color.
CONNECTION_COLOR_MAP = {
    "default": "",
    "warm-gray": "#78716c",
    "olive": "#65a30d",
    "steel-blue": "#0369a1",
    "lavender": "#7c3aed",
    "brick-red": "#b91c1c",
    "amber": "#d97706",
    "pine-green": "#166534",
}


# ---------------------------------------------------------------- store

def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _load_store():
    if os.path.exists(STORE_PATH):
        try:
            with open(STORE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"boards": {}, "activeBoardId": None, "directiveSeq": 0}


def _save_store():
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_STORE, f, ensure_ascii=False)
    os.replace(tmp, STORE_PATH)


_STORE = _load_store()


def _new_board(board_id, title):
    return {
        "id": board_id,
        "title": title or DEFAULT_BOARD_TITLE,
        "nodes": [],
        "connections": [],
        "backgroundFrames": [],
        "version": 0,
        "createdAt": _now_iso(),
        "updatedAt": _now_iso(),
    }


def _get_board(board_id=None, create=True):
    """Resolve a board: explicit id > active board > default board.
    Creates the default board on first touch so read-only smoke tests pass."""
    bid = board_id or _STORE.get("activeBoardId")
    if bid and bid in _STORE["boards"]:
        return _STORE["boards"][bid]
    if board_id:  # explicit id that doesn't exist
        return None
    if not _STORE["boards"]:
        board = _new_board(DEFAULT_BOARD_ID, DEFAULT_BOARD_TITLE)
        _STORE["boards"][DEFAULT_BOARD_ID] = board
        _STORE["activeBoardId"] = DEFAULT_BOARD_ID
        _save_store()
        return board
    # boards exist but active pointer is stale: repair it
    first = next(iter(_STORE["boards"].values()))
    _STORE["activeBoardId"] = first["id"]
    return first


def _bump(board):
    board["version"] = int(board.get("version", 0)) + 1
    board["updatedAt"] = _now_iso()
    _save_store()


# ------------------------------------------------- slate content helpers

def _tag_node(tag):
    return {"type": "tag", "value": tag, "children": [{"text": ""}]}


_TODO_RE = re.compile(r"^[-*] \[( |x|X)\]\s*(.*)$")
_ORDERED_RE = re.compile(r"^\d+[.、]\s+(.*)$")

# 行内文字颜色与背景高亮预设映射（视觉精调高对比度色值）
INLINE_TEXT_COLORS = {
    "red": "#e11d48",     # 玫红
    "blue": "#2563eb",    # 宝石蓝
    "green": "#059669",   # 翡翠绿
    "orange": "#ea580c",  # 暖橙
    "yellow": "#d97706",  # 琥珀深黄（确保在浅色背景下清晰可见）
    "purple": "#7c3aed",  # 亮紫
    "pink": "#db2777",    # 艳粉
    "gray": "#4b5563",    # 碳灰
    "grey": "#4b5563",
    "dark": "#111827",    # 近黑
    "black": "#111827",
    "white": "#ffffff",
    "cyan": "#0891b2",
}

INLINE_BG_COLORS = {
    "yellow": "#fef3c7",  # 经典便签淡黄高亮
    "red": "#fee2e2",     # 浅粉红底
    "green": "#d1fae5",   # 薄荷淡绿底
    "blue": "#dbeafe",    # 冰川浅蓝底
    "purple": "#ede9fe",  # 浅紫底
    "pink": "#fce7f3",    # 樱花浅粉底
    "orange": "#ffedd5",  # 浅橙底
    "gray": "#f3f4f6",    # 冷灰底
    "grey": "#f3f4f6",
}

def _resolve_inline_color(val, is_bg=False):
    if not val:
        return None
    v = val.strip().strip("'\"").strip()
    key = v.lower()
    if is_bg:
        return INLINE_BG_COLORS.get(key, v)
    return INLINE_TEXT_COLORS.get(key, v)

# 行内标记扫描正则
_RE_FONT = re.compile(r"<font\b(?P<attrs>[^>]*)>(?P<inner>.*?)</font>", re.IGNORECASE | re.DOTALL)
_RE_MARK = re.compile(r"<mark\b(?P<attrs>[^>]*)>(?P<inner>.*?)</mark>", re.IGNORECASE | re.DOTALL)
_RE_SPAN = re.compile(r"<span\b(?P<attrs>[^>]*)>(?P<inner>.*?)</span>", re.IGNORECASE | re.DOTALL)
_RE_HIGHLIGHT = re.compile(r"==(?P<inner>[^=\n]+)==")
_RE_BOLD = re.compile(r"\*\*(?P<inner>[^\*\n]+)\*\*")

def _parse_tag_attrs(tag, attr_str):
    attrs = {}
    if not attr_str:
        return attrs
    # color
    m_col = re.search(r'\bcolor\s*=\s*["\']?([^"\'\s>]+)', attr_str, re.IGNORECASE)
    if m_col:
        c = _resolve_inline_color(m_col.group(1), is_bg=False)
        if c:
            attrs["color"] = c
    # bg / bgColor / background
    m_bg = re.search(r'\b(?:bg|bgColor|background)\s*=\s*["\']?([^"\'\s>]+)', attr_str, re.IGNORECASE)
    if m_bg:
        bg = _resolve_inline_color(m_bg.group(1), is_bg=True)
        if bg:
            attrs["bgColor"] = bg
    # style="color: ...; background: ...;"
    m_style = re.search(r'\bstyle\s*=\s*["\']([^"\']+)["\']', attr_str, re.IGNORECASE)
    if m_style:
        style_val = m_style.group(1)
        s_col = re.search(r'\bcolor\s*:\s*([^;]+)', style_val, re.IGNORECASE)
        if s_col:
            c = _resolve_inline_color(s_col.group(1), is_bg=False)
            if c:
                attrs["color"] = c
        s_bg = re.search(r'\bbackground(?:-color)?\s*:\s*([^;]+)', style_val, re.IGNORECASE)
        if s_bg:
            bg = _resolve_inline_color(s_bg.group(1), is_bg=True)
            if bg:
                attrs["bgColor"] = bg
    return attrs

def _line_children(text, current_marks=None):
    """递归词法扫描：支持 <font color="..." bg="...">, <mark>, <span style="...">, ==高亮== 与 **粗体** 任意叠加嵌套"""
    if current_marks is None:
        current_marks = {}
    if not text:
        return []

    patterns = [
        ("font", _RE_FONT),
        ("mark", _RE_MARK),
        ("span", _RE_SPAN),
        ("highlight", _RE_HIGHLIGHT),
        ("bold", _RE_BOLD),
    ]

    best_match = None
    best_type = None
    best_start = len(text)

    for ptype, pat in patterns:
        m = pat.search(text)
        if m and m.start() < best_start:
            best_match = m
            best_type = ptype
            best_start = m.start()

    if not best_match:
        leaf = {"text": text}
        leaf.update(current_marks)
        return [leaf]

    res = []
    if best_match.start() > 0:
        res.extend(_line_children(text[:best_match.start()], current_marks))

    inner_text = best_match.group("inner")
    new_marks = dict(current_marks)

    if best_type == "font":
        attrs = _parse_tag_attrs("font", best_match.group("attrs"))
        new_marks.update(attrs)
    elif best_type == "mark":
        new_marks["bgColor"] = INLINE_BG_COLORS["yellow"]
        attrs = _parse_tag_attrs("mark", best_match.group("attrs"))
        new_marks.update(attrs)
    elif best_type == "span":
        attrs = _parse_tag_attrs("span", best_match.group("attrs"))
        new_marks.update(attrs)
    elif best_type == "highlight":
        new_marks["bgColor"] = INLINE_BG_COLORS["yellow"]
    elif best_type == "bold":
        new_marks["bold"] = True

    res.extend(_line_children(inner_text, new_marks))

    if best_match.end() < len(text):
        res.extend(_line_children(text[best_match.end():], current_marks))

    # 合并相邻具有相同属性的叶子节点
    merged = []
    for leaf in res:
        if not leaf.get("text"):
            continue
        if merged:
            prev = merged[-1]
            marks_prev = {k: v for k, v in prev.items() if k != "text"}
            marks_curr = {k: v for k, v in leaf.items() if k != "text"}
            if marks_prev == marks_curr:
                prev["text"] += leaf["text"]
                continue
        merged.append(leaf)

    return merged or [{"text": ""}]


def build_content(text, tags=None):
    """Markdown-ish text (+ optional tags) -> Slate Descendant[].

    Agents naturally write Markdown; map the common line-level syntax onto the
    block types the iipage editor natively renders (headings incl. ###,
    bullet/numbered lists, todo checkboxes, dividers, blockquotes, **bold**).
    Everything else stays a plain paragraph. Pipe tables (| a | b |) have no
    Slate block equivalent in this editor and are intentionally left as plain
    text rather than silently dropped."""
    lines = (text or "").split("\n")
    # If the caller also passed `tags`, drop a trailing line that's just those
    # same tags spelled out as "#tag #tag" text — otherwise the tag pills we
    # append below would duplicate hashtags already visible in the body.
    if tags:
        tag_needles = ["#" + str(t) for t in tags]
        while lines:
            last = lines[-1]
            if not last.strip():
                break
            remainder = last
            for needle in tag_needles:
                remainder = remainder.replace(needle, "")
            if remainder.strip() == "":
                lines.pop()
            else:
                break
    content = []
    for raw in lines:
        s = raw.strip()
        if s in ("---", "***"):
            content.append({"type": "divider", "children": [{"text": ""}]})
            continue
        m = _TODO_RE.match(s)
        if m:
            content.append({"type": "todo-list",
                            "checked": m.group(1).lower() == "x",
                            "children": _line_children(m.group(2))})
            continue
        if s.startswith("> "):
            content.append({"type": "blockquote", "blockquoteLevel": 1,
                            "children": _line_children(s[2:])})
            continue
        if s.startswith("### "):
            content.append({"type": "heading-three", "children": _line_children(s[4:])})
            continue
        if s.startswith("## "):
            content.append({"type": "heading-two", "children": _line_children(s[3:])})
            continue
        if s.startswith("# "):
            content.append({"type": "heading-one", "children": _line_children(s[2:])})
            continue
        if s.startswith("- ") or s.startswith("* "):
            content.append({"type": "bulleted-list", "children": _line_children(s[2:])})
            continue
        m = _ORDERED_RE.match(s)
        if m:
            content.append({"type": "numbered-list", "children": _line_children(m.group(1))})
            continue
        content.append({"type": "paragraph", "children": _line_children(raw)})
    if not content:
        content = [{"type": "paragraph", "children": [{"text": ""}]}]
    if tags:
        children = [{"text": ""}]
        for t in tags:
            children.append(_tag_node(str(t)))
            children.append({"text": " "})
        content.append({"type": "paragraph", "children": children})
    return content


# get_board 时把块类型还原成 Markdown 前缀，Agent 读回的文本与写入格式一致
_BLOCK_PREFIX = {
    "heading-one": "# ",
    "heading-two": "## ",
    "heading-three": "### ",
    "bulleted-list": "- ",
    "numbered-list": "1. ",
    "blockquote": "> ",
}


def extract_text(content):
    """Slate Descendant[] -> markdown-ish text (tags rendered as #tag),
    mirroring the app's extractTextFromSlateContent plus block prefixes."""
    if not isinstance(content, list):
        return ""

    def walk(node):
        if isinstance(node, str):
            return node
        if not isinstance(node, dict):
            return ""
        if "text" in node:
            txt = node.get("text") or ""
            if not txt:
                return ""
            if node.get("bold"):
                txt = "**%s**" % txt
            color = node.get("color")
            bg = node.get("bgColor")
            if color and bg:
                return '<font color="%s" bg="%s">%s</font>' % (color, bg, txt)
            elif color:
                return '<font color="%s">%s</font>' % (color, txt)
            elif bg:
                if bg == "#fef3c7" or bg == INLINE_BG_COLORS.get("yellow"):
                    return '==%s==' % txt
                return '<mark bg="%s">%s</mark>' % (bg, txt)
            return txt
        if node.get("type") == "tag" and node.get("value"):
            return "#" + str(node["value"])
        kids = node.get("children")
        if isinstance(kids, list):
            return "".join(walk(k) for k in kids)
        return ""

    lines = []
    for block in content:
        btype = block.get("type") if isinstance(block, dict) else None
        inner = walk(block)
        if btype == "divider" or btype == "dashed-divider":
            lines.append("---")
        elif btype == "todo-list":
            box = "[x]" if isinstance(block, dict) and block.get("checked") else "[ ]"
            lines.append(f"- {box} {inner}")
        else:
            lines.append(_BLOCK_PREFIX.get(btype, "") + inner)
    return "\n".join(lines).strip()


def extract_tags(content):
    tags = []

    def walk(node):
        if not isinstance(node, dict):
            return
        if node.get("type") == "tag" and node.get("value"):
            if node["value"] not in tags:
                tags.append(node["value"])
        for k in node.get("children") or []:
            walk(k)

    for block in content or []:
        walk(block)
    return tags


def _card_style_fields(background_style=None, show_border=None, border_color=None):
    """Maps the mutually-exclusive fill concept from CardColorPicker.tsx
    (normal/transparent/frosted) plus the border toggle/color onto NodeData's
    underlying transparent/frosted/showBorder/borderColor fields. Only
    includes keys that were actually specified, so partial updates don't
    clobber a card's existing style."""
    fields = {}
    if background_style is not None:
        fields["transparent"] = background_style == "transparent"
        fields["frosted"] = background_style == "frosted"
    if show_border is not None:
        fields["showBorder"] = bool(show_border)
    if border_color is not None:
        fields["borderColor"] = CARD_BORDER_COLOR_MAP.get(border_color, border_color)
    return fields


def _make_card(text, x=None, y=None, width=None, height=None, color=None,
               tags=None, existing_count=0, background_style=None,
               show_border=None, border_color=None, text_align=None,
               text_vertical_align=None, back_text=None, is_flipped=None,
               pinned=None, pinned_x=None, pinned_y=None):
    idx = existing_count
    if x is None:
        x = 80 + (idx % 4) * 360
    if y is None:
        y = 80 + (idx // 4) * 260
    light, dark = CARD_COLORS.get(color or "default", CARD_COLORS["default"])
    tags = [str(t) for t in (tags or [])]
    front_content = build_content(text, tags)
    card = {
        "id": "agent-" + uuid.uuid4().hex[:10],
        "x": float(x),
        "y": float(y),
        "width": float(width) if width else 324,
        "height": float(height) if height else 200,
        "content": front_content,
        "frontContent": front_content,
        "editing": False,
        "selected": False,
        "lightBackgroundColor": light,
        "darkBackgroundColor": dark,
        "shape": "rectangle",
        "frosted": False,
        "tags": tags,
        "isAICreated": True,
        # 前端用 (id + contentRev) 作为编辑器 key：服务端每次改写 content 都要
        # 换一个 rev，已挂载的 Slate 编辑器才会重挂载并显示新内容
        "contentRev": uuid.uuid4().hex[:8],
    }
    # 文本对齐
    if text_align in ("left", "center", "right"):
        card["textAlign"] = text_align
    if text_vertical_align in ("top", "center", "bottom"):
        card["textVerticalAlign"] = text_vertical_align

    # 卡片双面翻转
    if back_text is not None:
        card["backContent"] = build_content(back_text)
    if is_flipped is not None:
        card["isFlipped"] = bool(is_flipped)

    # 卡片视口固定
    if pinned:
        card["pinned"] = True
        card["pinnedX"] = float(pinned_x if pinned_x is not None else x)
        card["pinnedY"] = float(pinned_y if pinned_y is not None else y)
    elif pinned is not None:
        card["pinned"] = False

    card.update(_card_style_fields(background_style, show_border, border_color))
    return card


def _card_summary(node):
    background_style = "transparent" if node.get("transparent") else (
        "frosted" if node.get("frosted") else "normal")
    summary = {
        "card_id": node.get("id"),
        "text": extract_text(node.get("content") or []),
        "x": node.get("x"),
        "y": node.get("y"),
        "width": node.get("width"),
        "height": node.get("height"),
        "tags": node.get("tags") or extract_tags(node.get("content") or []),
        "background_style": background_style,
        "show_border": bool(node.get("showBorder")),
        "border_color": node.get("borderColor"),
        "text_align": node.get("textAlign", "left"),
        "text_vertical_align": node.get("textVerticalAlign", "top"),
    }
    if node.get("backContent"):
        summary["back_text"] = extract_text(node.get("backContent") or [])
    if node.get("isFlipped") is not None:
        summary["is_flipped"] = bool(node.get("isFlipped"))
    if node.get("pinned"):
        summary["pinned"] = True
        summary["pinned_x"] = node.get("pinnedX")
        summary["pinned_y"] = node.get("pinnedY")
    return summary


def _board_summary(board):
    return {
        "board_id": board["id"],
        "title": board.get("title"),
        "cardCount": len(board.get("nodes") or []),
        "connectionCount": len(board.get("connections") or []),
        "version": board.get("version", 0),
        "createdAt": board.get("createdAt"),
        "updatedAt": board.get("updatedAt"),
        "active": _STORE.get("activeBoardId") == board["id"],
    }


# ------------------------------------------------------------- handlers

def api_list_boards(_q, _body):
    return {"boards": [_board_summary(b) for b in _STORE["boards"].values()]}


def api_create_board(_q, body):
    title = (body.get("title") or "").strip() or DEFAULT_BOARD_TITLE
    bid = "b" + uuid.uuid4().hex[:10]
    board = _new_board(bid, title)
    _STORE["boards"][bid] = board
    if body.get("activate", True):
        _STORE["activeBoardId"] = bid
        _STORE["directiveSeq"] = int(_STORE.get("directiveSeq", 0)) + 1
    _bump(board)
    return {"board_id": bid, "title": title,
            "activated": bool(body.get("activate", True))}


def api_delete_board(_q, body):
    bid = body.get("board_id")
    if not bid or bid not in _STORE["boards"]:
        return {"error": f"board '{bid}' 不存在"}, 404
    del _STORE["boards"][bid]
    if _STORE.get("activeBoardId") == bid:
        _STORE["activeBoardId"] = next(iter(_STORE["boards"]), None)
        _STORE["directiveSeq"] = int(_STORE.get("directiveSeq", 0)) + 1
    _save_store()
    return {"ok": True, "deleted": bid}


def api_activate_board(_q, body):
    bid = body.get("board_id")
    if not bid or bid not in _STORE["boards"]:
        return {"error": f"board '{bid}' 不存在"}, 404
    _STORE["activeBoardId"] = bid
    _STORE["directiveSeq"] = int(_STORE.get("directiveSeq", 0)) + 1
    _save_store()
    return {"ok": True, "active_board_id": bid}


def api_rename_board(_q, body):
    bid = body.get("board_id")
    if not bid or bid not in _STORE["boards"]:
        return {"error": f"board '{bid}' 不存在"}, 404
    title = (body.get("title") or "").strip()
    if not title:
        return {"error": "title 不能为空"}, 400
    board = _STORE["boards"][bid]
    board["title"] = title
    _bump(board)
    return {"ok": True, "board_id": bid, "title": title}


def api_get_board(q, _body):
    bid = (q.get("board_id") or [None])[0]
    board = _get_board(bid)
    if board is None:
        return {"error": f"board '{bid}' 不存在"}, 404
    return {
        "board_id": board["id"],
        "title": board.get("title"),
        "version": board.get("version", 0),
        "active": _STORE.get("activeBoardId") == board["id"],
        "cards": [_card_summary(n) for n in board.get("nodes") or []],
        "connections": [
            {"from_card_id": c.get("from"), "to_card_id": c.get("to"),
             "label": c.get("label"), "style": c.get("style") or "solid",
             "color": c.get("color")}
            for c in board.get("connections") or []
        ],
        "frames": [_frame_summary(f) for f in board.get("backgroundFrames") or []],
    }


def api_add_card(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    if not (body.get("text") or "").strip():
        return {"error": "text 不能为空"}, 400
    card = _make_card(body.get("text"), body.get("x"), body.get("y"),
                      body.get("width"), body.get("height"), body.get("color"),
                      body.get("tags"), len(board["nodes"]),
                      body.get("background_style"), body.get("show_border"),
                      body.get("border_color"), body.get("text_align"),
                      body.get("text_vertical_align"), body.get("back_text"),
                      body.get("is_flipped"), body.get("pinned"),
                      body.get("pinned_x"), body.get("pinned_y"))
    board["nodes"].append(card)
    _bump(board)
    return {"ok": True, "board_id": board["id"], "card": _card_summary(card)}


def api_add_cards(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    cards = body.get("cards")
    if not isinstance(cards, list) or not cards:
        return {"error": "cards 必须是非空数组"}, 400
    added = []
    for spec in cards:
        if not isinstance(spec, dict) or not (spec.get("text") or "").strip():
            continue
        card = _make_card(spec.get("text"), spec.get("x"), spec.get("y"),
                          spec.get("width"), spec.get("height"),
                          spec.get("color"), spec.get("tags"),
                          len(board["nodes"]), spec.get("background_style"),
                          spec.get("show_border"), spec.get("border_color"),
                          spec.get("text_align"), spec.get("text_vertical_align"),
                          spec.get("back_text"), spec.get("is_flipped"),
                          spec.get("pinned"), spec.get("pinned_x"),
                          spec.get("pinned_y"))
        board["nodes"].append(card)
        added.append(_card_summary(card))
    if not added:
        return {"error": "没有可添加的有效卡片（每张需要非空 text）"}, 400
    _bump(board)
    return {"ok": True, "board_id": board["id"], "cards": added}


def _find_card(board, card_id):
    for n in board.get("nodes") or []:
        if n.get("id") == card_id:
            return n
    return None


def api_update_card(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    card = _find_card(board, body.get("card_id"))
    if card is None:
        return {"error": f"card '{body.get('card_id')}' 不存在"}, 404
    if body.get("text") is not None or body.get("tags") is not None:
        text = body.get("text")
        if text is None:
            text = extract_text(card.get("content") or [])
            # strip trailing #tag line the server itself appended
            tags_old = card.get("tags") or []
            for t in tags_old:
                text = text.replace("#" + t, "").strip()
        tags = body.get("tags") if body.get("tags") is not None else (card.get("tags") or [])
        card["content"] = build_content(text, tags)
        card["tags"] = [str(t) for t in tags]
        card["contentRev"] = uuid.uuid4().hex[:8]
        # markdown 模式的卡片改回富文本渲染，让改动可见
        card.pop("markdownContent", None)
        card.pop("editMode", None)
    for key in ("x", "y", "width", "height"):
        if body.get(key) is not None:
            card[key] = float(body[key])
    if body.get("color"):
        light, dark = CARD_COLORS.get(body["color"], CARD_COLORS["default"])
        card["lightBackgroundColor"] = light
        card["darkBackgroundColor"] = dark
    if body.get("text_align") in ("left", "center", "right"):
        card["textAlign"] = body["text_align"]
    if body.get("text_vertical_align") in ("top", "center", "bottom"):
        card["textVerticalAlign"] = body["text_vertical_align"]
    if body.get("back_text") is not None:
        card["backContent"] = build_content(body["back_text"])
        card["contentRev"] = uuid.uuid4().hex[:8]
    if body.get("is_flipped") is not None:
        card["isFlipped"] = bool(body["is_flipped"])
    if body.get("pinned") is not None:
        card["pinned"] = bool(body["pinned"])
        if card["pinned"]:
            px = body.get("pinned_x") if body.get("pinned_x") is not None else card.get("x", 100)
            py = body.get("pinned_y") if body.get("pinned_y") is not None else card.get("y", 100)
            card["pinnedX"] = float(px)
            card["pinnedY"] = float(py)
        else:
            card.pop("pinnedX", None)
            card.pop("pinnedY", None)
    card.update(_card_style_fields(body.get("background_style"), body.get("show_border"),
                                    body.get("border_color")))
    _bump(board)
    return {"ok": True, "card": _card_summary(card)}


def api_delete_card(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    card = _find_card(board, body.get("card_id"))
    if card is None:
        return {"error": f"card '{body.get('card_id')}' 不存在"}, 404
    board["nodes"] = [n for n in board["nodes"] if n.get("id") != card["id"]]
    board["connections"] = [
        c for c in board.get("connections") or []
        if c.get("from") != card["id"] and c.get("to") != card["id"]
    ]
    for f in board.get("backgroundFrames") or []:
        if card["id"] in (f.get("nodeIds") or []):
            f["nodeIds"] = [i for i in f["nodeIds"] if i != card["id"]]
    _bump(board)
    return {"ok": True, "deleted": card["id"]}


# --------------------------------------------------------- frames (分组框)

def _find_frame(board, frame_id):
    for f in board.get("backgroundFrames") or []:
        if f.get("id") == frame_id:
            return f
    return None


def _frame_children(board, frame_id):
    return [n for n in board.get("nodes") or [] if n.get("containerId") == frame_id]


def _children_bbox(nodes, padding=20):
    """Bounding box of a set of cards, padded — mirrors the frontend's
    autoResizeFrame/updateBackgroundFrame padding convention. None if empty."""
    if not nodes:
        return None
    min_x = min(n.get("x", 0) for n in nodes)
    min_y = min(n.get("y", 0) for n in nodes)
    max_x = max(n.get("x", 0) + (n.get("width") or 200) for n in nodes)
    max_y = max(n.get("y", 0) + (n.get("height") or 80) for n in nodes)
    return (min_x - padding, min_y - padding,
            (max_x - min_x) + padding * 2, (max_y - min_y) + padding * 2)


def _clamp_frame_rect(board, frame_id, x, y, width, height):
    """Grow (never shrink) the requested rect so the frame always fully
    contains its child cards — the invariant the frontend's resize handles
    enforce, just computed directly instead of the UI's incremental clamp."""
    bbox = _children_bbox(_frame_children(board, frame_id))
    if bbox is None:
        return x, y, max(width, 80), max(height, 80)
    bx, by, bw, bh = bbox
    new_x = min(x, bx)
    new_y = min(y, by)
    right = max(x + width, bx + bw)
    bottom = max(y + height, by + bh)
    return new_x, new_y, max(right - new_x, 80), max(bottom - new_y, 80)


_RGB_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")
_ALPHA_RE = re.compile(r",\s*([\d.]+)\s*\)\s*$")


def _apply_frame_opacity(css, opacity, color_name=None):
    """Rewrite the alpha channel of a frame's fill color, preserving whichever
    RGB base it already had (or the one just picked via color_name) — mirrors
    FrameStylePicker.tsx's opacity slider, which does the same rgba() rewrite
    client-side. `color_name == "transparent"` always wins (nothing to tint)."""
    if opacity is None:
        return css
    if color_name == "transparent":
        return "transparent"
    if color_name and color_name in FRAME_BG_BASE_RGB:
        rgb = FRAME_BG_BASE_RGB[color_name]
    else:
        m = _RGB_RE.match((css or "").strip())
        rgb = tuple(int(g) for g in m.groups()) if m else FRAME_DEFAULT_BG_RGB
    alpha = max(0.0, min(1.0, float(opacity)))
    return f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {alpha})"


def _make_frame(title, x, y, width, height, border_color, background_color, collapsed, opacity=None):
    background_css = FRAME_BG_COLOR_MAP.get(background_color, FRAME_DEFAULT_BACKGROUND)
    background_css = _apply_frame_opacity(background_css, opacity, background_color)
    return {
        "id": "frame-" + uuid.uuid4().hex[:10],
        "x": float(x), "y": float(y),
        "width": float(width), "height": float(height),
        "title": title or "",
        "nodeIds": [],
        "style": {
            "borderColor": FRAME_BORDER_COLOR_MAP.get(border_color, FRAME_DEFAULT_BORDER),
            "backgroundColor": background_css,
            "borderWidth": 2,
            "borderRadius": 8,
        },
        "collapsed": bool(collapsed) if collapsed is not None else False,
    }


def _frame_summary(f):
    style = f.get("style") or {}
    bg = style.get("backgroundColor")
    m = _ALPHA_RE.search(bg or "")
    return {
        "frame_id": f.get("id"),
        "title": f.get("title"),
        "x": f.get("x"), "y": f.get("y"),
        "width": f.get("width"), "height": f.get("height"),
        "collapsed": bool(f.get("collapsed")),
        "border_color": style.get("borderColor"),
        "background_color": bg,
        "opacity": float(m.group(1)) if m else (0.0 if bg == "transparent" else 1.0),
        "card_ids": f.get("nodeIds") or [],
    }


def api_add_frame(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    card_ids = body.get("card_ids")
    node_ids = []
    if isinstance(card_ids, list) and card_ids:
        cards = [(cid, _find_card(board, cid)) for cid in card_ids]
        node_ids = [cid for cid, c in cards if c is not None]
        if not node_ids:
            return {"error": "card_ids 里没有一个是有效卡片 ID"}, 400
        x, y, width, height = _children_bbox([c for _, c in cards if c is not None])
    else:
        x = body.get("x", 80)
        y = body.get("y", 80)
        width = body.get("width", 400)
        height = body.get("height", 300)
    frame = _make_frame(body.get("title"), x, y, width, height,
                        body.get("border_color"), body.get("background_color"),
                        body.get("collapsed"), body.get("opacity"))
    frame["nodeIds"] = node_ids
    for cid in node_ids:
        _find_card(board, cid)["containerId"] = frame["id"]
    board.setdefault("backgroundFrames", []).append(frame)
    _bump(board)
    return {"ok": True, "board_id": board["id"], "frame": _frame_summary(frame)}


def api_update_frame(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    frame = _find_frame(board, body.get("frame_id"))
    if frame is None:
        return {"error": f"frame '{body.get('frame_id')}' 不存在"}, 404
    x = body.get("x") if body.get("x") is not None else frame["x"]
    y = body.get("y") if body.get("y") is not None else frame["y"]
    width = body.get("width") if body.get("width") is not None else frame["width"]
    height = body.get("height") if body.get("height") is not None else frame["height"]
    x, y, width, height = _clamp_frame_rect(board, frame["id"], x, y, width, height)
    frame["x"], frame["y"], frame["width"], frame["height"] = x, y, width, height
    if body.get("title") is not None:
        frame["title"] = body["title"]
    if body.get("collapsed") is not None:
        frame["collapsed"] = bool(body["collapsed"])
    style = frame.setdefault("style", {})
    if body.get("border_color"):
        style["borderColor"] = FRAME_BORDER_COLOR_MAP.get(body["border_color"], style.get("borderColor"))
    if body.get("background_color") is not None or body.get("opacity") is not None:
        if body.get("background_color"):
            style["backgroundColor"] = FRAME_BG_COLOR_MAP.get(body["background_color"], style.get("backgroundColor"))
        style["backgroundColor"] = _apply_frame_opacity(
            style.get("backgroundColor"), body.get("opacity"), body.get("background_color"))
    _bump(board)
    return {"ok": True, "frame": _frame_summary(frame)}


def api_delete_frame(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    frame = _find_frame(board, body.get("frame_id"))
    if frame is None:
        return {"error": f"frame '{body.get('frame_id')}' 不存在"}, 404
    for n in board.get("nodes") or []:
        if n.get("containerId") == frame["id"]:
            n.pop("containerId", None)
    board["backgroundFrames"] = [f for f in board.get("backgroundFrames") or [] if f["id"] != frame["id"]]
    _bump(board)
    return {"ok": True, "deleted": frame["id"]}


def api_add_card_to_frame(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    frame = _find_frame(board, body.get("frame_id"))
    if frame is None:
        return {"error": f"frame '{body.get('frame_id')}' 不存在"}, 404
    card = _find_card(board, body.get("card_id"))
    if card is None:
        return {"error": f"card '{body.get('card_id')}' 不存在"}, 404
    old_frame_id = card.get("containerId")
    if old_frame_id and old_frame_id != frame["id"]:
        old = _find_frame(board, old_frame_id)
        if old:
            old["nodeIds"] = [i for i in old.get("nodeIds") or [] if i != card["id"]]
    card["containerId"] = frame["id"]
    if card["id"] not in (frame.get("nodeIds") or []):
        frame.setdefault("nodeIds", []).append(card["id"])
    x, y, width, height = _clamp_frame_rect(board, frame["id"], frame["x"], frame["y"],
                                             frame["width"], frame["height"])
    frame["x"], frame["y"], frame["width"], frame["height"] = x, y, width, height
    _bump(board)
    return {"ok": True, "frame": _frame_summary(frame)}


def api_remove_card_from_frame(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    card = _find_card(board, body.get("card_id"))
    if card is None:
        return {"error": f"card '{body.get('card_id')}' 不存在"}, 404
    frame_id = card.get("containerId")
    if not frame_id:
        return {"error": "该卡片不属于任何分组框"}, 400
    frame = _find_frame(board, frame_id)
    card.pop("containerId", None)
    if frame:
        frame["nodeIds"] = [i for i in frame.get("nodeIds") or [] if i != card["id"]]
    _bump(board)
    return {"ok": True, "card_id": card["id"], "removed_from": frame_id}


def api_connect(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    src, dst = body.get("from_card_id"), body.get("to_card_id")
    if not _find_card(board, src):
        return {"error": f"card '{src}' 不存在"}, 404
    if not _find_card(board, dst):
        return {"error": f"card '{dst}' 不存在"}, 404
    conns = board.setdefault("connections", [])
    changed_existing = False
    for c in conns:
        if c.get("from") == src and c.get("to") == dst:
            if body.get("label") is not None:
                c["label"] = str(body["label"])
                changed_existing = True
            if body.get("style"):
                c["style"] = body["style"] if body["style"] in ("solid", "dashed") else c.get("style")
                changed_existing = True
            if body.get("color") is not None:
                c["color"] = CONNECTION_COLOR_MAP.get(body["color"], body["color"])
                changed_existing = True
            if changed_existing:
                _bump(board)
            return {"ok": True, "existed": True}
    conn = {"from": src, "to": dst}
    if body.get("label"):
        conn["label"] = str(body["label"])
    if body.get("style") in ("solid", "dashed"):
        conn["style"] = body["style"]
    if body.get("color") is not None:
        conn["color"] = CONNECTION_COLOR_MAP.get(body["color"], body["color"])
    conns.append(conn)
    _bump(board)
    return {"ok": True, "existed": False}


def api_disconnect(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    src, dst = body.get("from_card_id"), body.get("to_card_id")
    before = len(board.get("connections") or [])
    board["connections"] = [
        c for c in board.get("connections") or []
        if not (c.get("from") == src and c.get("to") == dst)
    ]
    if len(board["connections"]) == before:
        return {"error": "这两张卡片之间没有连线"}, 404
    _bump(board)
    return {"ok": True}


def api_clear_board(_q, body):
    board = _get_board(body.get("board_id"))
    if board is None:
        return {"error": f"board '{body.get('board_id')}' 不存在"}, 404
    board["nodes"] = []
    board["connections"] = []
    board["backgroundFrames"] = []
    _bump(board)
    return {"ok": True, "board_id": board["id"]}


# ------------------------------------------------------------- UI sync

def api_ui_state(q, _body):
    bid = (q.get("board_id") or [None])[0]
    since = int((q.get("since") or ["0"])[0] or 0)
    board = _get_board(bid)
    resp = {
        "activeBoardId": _STORE.get("activeBoardId"),
        "directiveSeq": int(_STORE.get("directiveSeq", 0)),
    }
    if board is not None:
        resp["board_id"] = board["id"]
        resp["version"] = board.get("version", 0)
        if board.get("version", 0) > since:
            resp["board"] = {
                "title": board.get("title"),
                "nodes": board.get("nodes") or [],
                "connections": board.get("connections") or [],
                "backgroundFrames": board.get("backgroundFrames") or [],
            }
    return resp


def api_ui_push(_q, body):
    bid = body.get("board_id")
    if not bid:
        return {"error": "board_id 必填"}, 400
    board = _STORE["boards"].get(bid)
    if board is None:
        board = _new_board(bid, body.get("title") or DEFAULT_BOARD_TITLE)
        _STORE["boards"][bid] = board
        if not _STORE.get("activeBoardId"):
            _STORE["activeBoardId"] = bid
    base = int(body.get("baseVersion") or 0)
    if base < board.get("version", 0):
        # someone (an agent) wrote since the UI last saw this board: make the
        # UI re-pull instead of silently overwriting the agent's change
        return {"conflict": True, "version": board.get("version", 0)}, 409
    if body.get("title"):
        board["title"] = body["title"]
    board["nodes"] = body.get("nodes") or []
    board["connections"] = body.get("connections") or []
    board["backgroundFrames"] = body.get("backgroundFrames") or []
    _bump(board)
    return {"ok": True, "version": board["version"]}


ROUTES = {
    ("GET", "/api/boards"): api_list_boards,
    ("POST", "/api/boards"): api_create_board,
    ("POST", "/api/boards/delete"): api_delete_board,
    ("POST", "/api/boards/activate"): api_activate_board,
    ("POST", "/api/boards/rename"): api_rename_board,
    ("GET", "/api/board"): api_get_board,
    ("POST", "/api/cards"): api_add_card,
    ("POST", "/api/cards/batch"): api_add_cards,
    ("POST", "/api/cards/update"): api_update_card,
    ("POST", "/api/cards/delete"): api_delete_card,
    ("POST", "/api/frames"): api_add_frame,
    ("POST", "/api/frames/update"): api_update_frame,
    ("POST", "/api/frames/delete"): api_delete_frame,
    ("POST", "/api/frames/add_card"): api_add_card_to_frame,
    ("POST", "/api/frames/remove_card"): api_remove_card_from_frame,
    ("POST", "/api/connections"): api_connect,
    ("POST", "/api/connections/delete"): api_disconnect,
    ("POST", "/api/board/clear"): api_clear_board,
    ("GET", "/api/ui/state"): api_ui_state,
    ("PUT", "/api/ui/board"): api_ui_push,
}

_INDEX_CACHE = None
_INDEX_MTIME = None


def _index_html():
    """Serve dist/index.html with the AHub flag injected. Cached, but keyed on
    the file's mtime so a rebuild (`npm run build:web`) is picked up without
    restarting the backend."""
    global _INDEX_CACHE, _INDEX_MTIME
    path = os.path.join(DIST_DIR, "index.html")
    mtime = os.path.getmtime(path)
    if _INDEX_CACHE is None or mtime != _INDEX_MTIME:
        with open(path, "r", encoding="utf-8") as f:
            html = f.read()
        html = html.replace(
            "<head>",
            "<head><script>window.__AHUB__ = true;</script>", 1)
        _INDEX_CACHE = html.encode("utf-8")
        _INDEX_MTIME = mtime
    return _INDEX_CACHE


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        body = payload if isinstance(payload, bytes) else json.dumps(
            payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle_api(self, method):
        parsed = urlparse(self.path)
        route = ROUTES.get((method, parsed.path))
        if route is None:
            self._send(404, {"error": f"unknown endpoint {method} {parsed.path}"})
            return
        body = {}
        if method in ("POST", "PUT"):
            try:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw or b"{}")
            except Exception:
                self._send(400, {"error": "请求体不是合法 JSON"})
                return
        with _LOCK:
            result = route(parse_qs(parsed.query), body)
        if isinstance(result, tuple):
            payload, code = result
        else:
            payload, code = result, 200
        self._send(code, payload)

    def _serve_static(self):
        parsed = urlparse(self.path)
        rel = parsed.path.lstrip("/")
        if not rel or rel == "index.html":
            self._send(200, _index_html(), "text/html; charset=utf-8")
            return
        target = os.path.abspath(os.path.join(DIST_DIR, rel))
        if os.path.commonpath([DIST_DIR, target]) != DIST_DIR:
            self._send(403, {"error": "forbidden"})
            return
        if os.path.isfile(target):
            ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
            with open(target, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if rel.startswith("assets/"):
                self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return
        # SPA fallback: any unknown non-API path gets the app shell
        self._send(200, _index_html(), "text/html; charset=utf-8")

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send(200, {"ok": True, "app": "iipage"})
        elif parsed.path.startswith("/api/"):
            self._handle_api("GET")
        else:
            self._serve_static()

    def do_POST(self):
        self._handle_api("POST")

    def do_PUT(self):
        self._handle_api("PUT")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    port = int(os.environ.get("PORT", "8787"))
    server = ReusableThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"[iipage-ahub] serving dist={DIST_DIR} on 0.0.0.0:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
