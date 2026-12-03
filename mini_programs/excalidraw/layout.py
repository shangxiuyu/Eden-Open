"""Zero-dependency layout, collision-avoidance, and narrative diagram compiler.

Provides two layers of capability:
1. `auto_layout_elements(elements)`:
   - Estimates CJK + ASCII text dimensions accurately.
   - Expands container shapes when bound text would overflow.
   - Snaps bound arrow endpoints cleanly to container edges via `fixedPoint`.
2. `compile_diagram(diagram)`:
   - Compiles high-level declarative specs (`timeline` or `cards`) into rich
     Excalidraw elements with smooth S-curve spines, pill badges, layered
     borderless pastel cards, and embedded SVG illustrations.
"""
import math
import uuid


_PALETTES = {
    "yellow": {"bg": "#fff3bf", "stroke": "#f59f00", "badge": "#e8590c"},
    "orange": {"bg": "#ffd8a8", "stroke": "#f76707", "badge": "#d9480f"},
    "green": {"bg": "#d3f9d8", "stroke": "#40c057", "badge": "#2b8a3e"},
    "blue": {"bg": "#d0ebff", "stroke": "#339af0", "badge": "#1971c2"},
    "purple": {"bg": "#e5dbff", "stroke": "#845ef7", "badge": "#5f3dc4"},
    "pink": {"bg": "#ffdeeb", "stroke": "#f06595", "badge": "#c2255c"},
    "teal": {"bg": "#c3fae8", "stroke": "#20c997", "badge": "#087f5b"},
    "slate": {"bg": "#ffffff", "stroke": "#cbd5e1", "badge": "#475569"},
}
_PALETTE_CYCLE = ["yellow", "orange", "blue", "green", "purple", "teal"]


def _uid(prefix="el"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _char_width(ch: str, font_size: float) -> float:
    code = ord(ch)
    if (0x2E80 <= code <= 0x9FFF) or (0xAC00 <= code <= 0xD7AF) or (0xFF00 <= code <= 0xFFEF):
        return font_size * 1.02
    if ch == " ":
        return font_size * 0.34
    return font_size * 0.60


def estimate_text_size(text: str, font_size: float = 18.0, line_height: float = 1.25) -> tuple[float, float]:
    """Estimate rendered (width, height) for mixed CJK / Latin text."""
    if not text:
        return (0.0, float(font_size) * line_height)
    lines = str(text).split("\n")
    max_w = 0.0
    for line in lines:
        w = sum(_char_width(ch, font_size) for ch in line)
        max_w = max(max_w, w)
    total_h = len(lines) * font_size * line_height
    return (round(max_w, 1), round(total_h, 1))


def wrap_text_to_width(
    text: str,
    max_width: float,
    font_size: float = 16.0,
    line_height: float = 1.25,
) -> tuple[str, float, float]:
    """Wrap mixed CJK/ASCII text to fit within `max_width`, returning (wrapped, w, h)."""
    if not text or max_width <= font_size:
        w, h = estimate_text_size(text, font_size, line_height)
        return (str(text or ""), w, h)

    wrapped_lines = []
    for raw_line in str(text).split("\n"):
        if not raw_line:
            wrapped_lines.append("")
            continue
        cur = []
        cur_w = 0.0
        for ch in raw_line:
            cw = _char_width(ch, font_size)
            if cur and cur_w + cw > max_width:
                # Prefer breaking at last ASCII space if nearby
                line_str = "".join(cur)
                sp = line_str.rfind(" ")
                if sp > len(line_str) * 0.5 and ord(ch) < 128:
                    wrapped_lines.append(line_str[:sp].rstrip())
                    rem = line_str[sp + 1:] + ch
                    cur = list(rem)
                    cur_w = sum(_char_width(c, font_size) for c in cur)
                else:
                    wrapped_lines.append(line_str)
                    cur = [ch]
                    cur_w = cw
            else:
                cur.append(ch)
                cur_w += cw
        if cur:
            wrapped_lines.append("".join(cur))

    joined = "\n".join(wrapped_lines)
    w, h = estimate_text_size(joined, font_size, line_height)
    return (joined, w, h)


def auto_layout_elements(elements: list) -> list:
    """Adjust container sizes for bound text overflow and snap bound arrows."""
    if not isinstance(elements, list) or not elements:
        return elements

    result = [dict(el) if isinstance(el, dict) else el for el in elements]
    for el in result:
        if isinstance(el, dict) and el.get("type") == "rectangle" and el.get("roundness") == {"type": 3}:
            el["roundness"] = {"type": 3, "value": 10}
    by_id = {
        el["id"]: el
        for el in result
        if isinstance(el, dict) and el.get("id") and not el.get("isDeleted")
    }

    # 1. Expand containers if bound text overflows, and wrap standalone fixed-width text
    for el in result:
        if not isinstance(el, dict) or el.get("isDeleted"):
            continue
        if el.get("type") != "text":
            continue
        if not el.get("containerId"):
            raw_text = el.get("text") or el.get("originalText") or ""
            explicit_w = float(el.get("width") or 0)
            if raw_text and explicit_w > 40.0:
                font_size = float(el.get("fontSize") or 16)
                line_height = float(el.get("lineHeight") or 1.25)
                est_w, _ = estimate_text_size(raw_text, font_size, line_height)
                if est_w > explicit_w * 1.02:
                    wrapped, ww, wh = wrap_text_to_width(raw_text, explicit_w, font_size, line_height)
                    el["text"] = wrapped
                    el["originalText"] = wrapped
                    el["height"] = round(wh, 1)
            continue
        cid = el["containerId"]
        container = by_id.get(cid)
        if not container or container.get("type") not in ("rectangle", "ellipse", "diamond"):
            continue

        raw_text = el.get("text") or el.get("originalText") or ""
        font_size = float(el.get("fontSize") or 18)
        line_height = float(el.get("lineHeight") or 1.25)
        est_w, est_h = estimate_text_size(raw_text, font_size, line_height)

        pad_x = 28.0 if container.get("type") == "rectangle" else 44.0
        pad_y = 20.0 if container.get("type") == "rectangle" else 32.0
        req_w = est_w + pad_x
        req_h = est_h + pad_y

        cur_w = float(container.get("width") or 0)
        cur_h = float(container.get("height") or 0)

        # Only grow when missing or clearly too small, keeping center aligned
        if cur_w < req_w:
            cx = float(container.get("x") or 0) + cur_w / 2.0
            container["width"] = round(req_w, 1)
            if cur_w > 0:
                container["x"] = round(cx - req_w / 2.0, 1)
        if cur_h < req_h:
            cy = float(container.get("y") or 0) + cur_h / 2.0
            container["height"] = round(req_h, 1)
            if cur_h > 0:
                container["y"] = round(cy - req_h / 2.0, 1)

        # Keep bound text box centered inside container
        cw = float(container.get("width") or req_w)
        ch = float(container.get("height") or req_h)
        cx0 = float(container.get("x") or 0)
        cy0 = float(container.get("y") or 0)
        el["width"] = round(max(est_w, cw - 16.0), 1)
        el["height"] = round(est_h, 1)
        el["x"] = round(cx0 + (cw - el["width"]) / 2.0, 1)
        el["y"] = round(cy0 + (ch - est_h) / 2.0, 1)

    # 2. Snap arrow endpoints when startBinding / endBinding with fixedPoint are present
    for el in result:
        if not isinstance(el, dict) or el.get("isDeleted"):
            continue
        if el.get("type") not in ("arrow", "line"):
            continue
        sb = el.get("startBinding")
        eb = el.get("endBinding")
        if not isinstance(sb, dict) or not isinstance(eb, dict):
            continue
        s_target = by_id.get(sb.get("elementId"))
        e_target = by_id.get(eb.get("elementId"))
        if not s_target or not e_target:
            continue
        sfp = sb.get("fixedPoint")
        efp = eb.get("fixedPoint")
        if not (isinstance(sfp, (list, tuple)) and len(sfp) == 2):
            continue
        if not (isinstance(efp, (list, tuple)) and len(efp) == 2):
            continue

        sx = float(s_target.get("x") or 0) + float(s_target.get("width") or 0) * float(sfp[0])
        sy = float(s_target.get("y") or 0) + float(s_target.get("height") or 0) * float(sfp[1])
        ex = float(e_target.get("x") or 0) + float(e_target.get("width") or 0) * float(efp[0])
        ey = float(e_target.get("y") or 0) + float(e_target.get("height") or 0) * float(efp[1])

        dx = round(ex - sx, 1)
        dy = round(ey - sy, 1)
        el["x"] = round(sx, 1)
        el["y"] = round(sy, 1)
        pts = el.get("points")
        # Only rewrite simple 2-point arrows so intentional multi-point curves stay intact
        if not isinstance(pts, list) or len(pts) <= 2:
            el["points"] = [[0, 0], [dx, dy]]
            el["width"] = abs(dx)
            el["height"] = abs(dy)

    return result


def _palette(name_or_idx) -> dict:
    if isinstance(name_or_idx, str) and name_or_idx.lower() in _PALETTES:
        return _PALETTES[name_or_idx.lower()]
    if isinstance(name_or_idx, int):
        return _PALETTES[_PALETTE_CYCLE[name_or_idx % len(_PALETTE_CYCLE)]]
    return _PALETTES["yellow"]


def _spine_y(x: float, start_x: float, span_x: float, base_y: float, amp: float = 55.0) -> float:
    """Smooth gentle S-curve y(x) for narrative timelines."""
    t = max(0.0, min(1.0, (x - start_x) / max(span_x, 1.0)))
    # Gentle upward wave + slight rise toward the right (like Claude's timeline)
    return base_y - amp * math.sin(t * math.pi * 1.35 - 0.35) - 45.0 * t


def compile_timeline_diagram(spec: dict) -> list:
    """Compile a narrative S-curve timeline spec into Excalidraw elements."""
    title = spec.get("title") or "时间线总览"
    subtitle = spec.get("subtitle") or ""
    nodes = spec.get("nodes") or []
    elements = []

    # Title & subtitle
    elements.append({
        "type": "text",
        "id": _uid("title"),
        "x": 60,
        "y": 40,
        "text": title,
        "originalText": title,
        "fontSize": 32,
        "fontFamily": 2,
        "strokeColor": "#1e1e1e",
        "autoResize": True,
    })
    if subtitle:
        elements.append({
            "type": "text",
            "id": _uid("sub"),
            "x": 60,
            "y": 84,
            "text": subtitle,
            "originalText": subtitle,
            "fontSize": 16,
            "fontFamily": 2,
            "strokeColor": "#5f6368",
            "autoResize": True,
        })

    if not nodes:
        return elements

    count = len(nodes)
    step_x = 240.0
    start_x = 130.0
    end_x = start_x + max(count - 1, 1) * step_x + 80.0
    span_x = end_x - start_x
    base_y = 390.0

    # 1. Smooth S-curve spine line
    curve_samples = 24
    spine_pts = []
    y0 = _spine_y(start_x - 40, start_x, span_x, base_y)
    for i in range(curve_samples + 1):
        px = (start_x - 40) + (span_x + 80) * (i / curve_samples)
        py = _spine_y(px, start_x, span_x, base_y)
        spine_pts.append([round(px - (start_x - 40), 1), round(py - y0, 1)])

    elements.append({
        "type": "line",
        "id": _uid("spine"),
        "x": round(start_x - 40, 1),
        "y": round(y0, 1),
        "width": round(span_x + 80, 1),
        "height": 120,
        "points": spine_pts,
        "strokeColor": "#f76707",
        "strokeWidth": 6,
        "roughness": 0,
        "opacity": 85,
        "roundness": {"type": 2},
    })

    # 2. Nodes: alternating cards above & below the curve, pill badges on the curve
    for idx, node in enumerate(nodes):
        cx = start_x + idx * step_x
        cy_spine = _spine_y(cx, start_x, span_x, base_y)
        pal = _palette(node.get("color") or idx)

        is_above = (idx % 2 == 0)
        card_w = float(node.get("width") or 205)
        card_title = str(node.get("title") or "")
        card_sub = str(node.get("subtitle") or "")
        has_icon = bool(node.get("icon") or node.get("svg"))

        _, title_h = estimate_text_size(card_title, 17, 1.25)
        _, sub_h = estimate_text_size(card_sub, 14, 1.3) if card_sub else (0, 0)
        icon_h = 56.0 if has_icon else 0.0
        card_h = max(125.0, 22.0 + icon_h + title_h + (8.0 + sub_h if card_sub else 0.0) + 18.0)

        card_x = round(cx - card_w / 2.0, 1)
        gap_from_spine = 52.0
        card_y = round(cy_spine - gap_from_spine - card_h, 1) if is_above else round(cy_spine + gap_from_spine, 1)

        # Stem line from card edge to spine
        stem_y1 = card_y + card_h if is_above else cy_spine
        stem_y2 = cy_spine if is_above else card_y
        elements.append({
            "type": "line",
            "id": _uid("stem"),
            "x": round(cx, 1),
            "y": round(stem_y1, 1),
            "width": 1,
            "height": round(abs(stem_y2 - stem_y1), 1),
            "points": [[0, 0], [0, round(stem_y2 - stem_y1, 1)]],
            "strokeColor": pal["stroke"],
            "strokeWidth": 2,
            "roughness": 0,
        })

        # Card container (soft pastel, subtle/borderless look)
        card_id = _uid("card")
        elements.append({
            "type": "rectangle",
            "id": card_id,
            "x": card_x,
            "y": card_y,
            "width": card_w,
            "height": round(card_h, 1),
            "backgroundColor": pal["bg"],
            "strokeColor": pal["bg"],
            "fillStyle": "solid",
            "strokeWidth": 1,
            "roughness": 0,
            "roundness": {"type": 3, "value": 10},
        })

        cursor_y = card_y + 14.0
        if has_icon:
            img_el = {
                "type": "image",
                "id": _uid("img"),
                "x": round(cx - 26.0, 1),
                "y": round(cursor_y, 1),
                "width": 52,
                "height": 52,
            }
            if node.get("icon"):
                img_el["icon"] = node["icon"]
            if node.get("svg"):
                img_el["svg"] = node["svg"]
            elements.append(img_el)
            cursor_y += 58.0

        if card_title:
            tw, th = estimate_text_size(card_title, 17, 1.25)
            elements.append({
                "type": "text",
                "id": _uid("ct"),
                "x": round(card_x + (card_w - min(tw, card_w - 20)) / 2.0, 1),
                "y": round(cursor_y, 1),
                "width": round(card_w - 20, 1),
                "height": round(th, 1),
                "text": card_title,
                "originalText": card_title,
                "fontSize": 17,
                "fontFamily": 2,
                "strokeColor": "#1e1e1e",
                "textAlign": "center",
                "autoResize": True,
            })
            cursor_y += th + 6.0

        if card_sub:
            sw, sh = estimate_text_size(card_sub, 14, 1.3)
            elements.append({
                "type": "text",
                "id": _uid("cs"),
                "x": round(card_x + (card_w - min(sw, card_w - 20)) / 2.0, 1),
                "y": round(cursor_y, 1),
                "width": round(card_w - 20, 1),
                "height": round(sh, 1),
                "text": card_sub,
                "originalText": card_sub,
                "fontSize": 14,
                "fontFamily": 2,
                "strokeColor": "#495057",
                "textAlign": "center",
                "autoResize": True,
            })

        # Pill badge on the spine
        badge = str(node.get("badge") or f"Step {idx + 1}")
        bw, _ = estimate_text_size(badge, 14, 1.2)
        pill_w = max(72.0, bw + 26.0)
        pill_h = 30.0
        pill_id = _uid("pill")
        elements.append({
            "type": "rectangle",
            "id": pill_id,
            "x": round(cx - pill_w / 2.0, 1),
            "y": round(cy_spine - pill_h / 2.0, 1),
            "width": round(pill_w, 1),
            "height": pill_h,
            "backgroundColor": pal["badge"],
            "strokeColor": "#ffffff",
            "fillStyle": "solid",
            "strokeWidth": 2,
            "roughness": 0,
            "roundness": {"type": 3, "value": 10},
            "boundElements": [{"id": f"{pill_id}_t", "type": "text"}],
        })
        elements.append({
            "type": "text",
            "id": f"{pill_id}_t",
            "x": round(cx - (pill_w - 12) / 2.0, 1),
            "y": round(cy_spine - 9.0, 1),
            "width": round(pill_w - 12, 1),
            "height": 18,
            "text": badge,
            "originalText": badge,
            "fontSize": 14,
            "fontFamily": 2,
            "strokeColor": "#ffffff",
            "textAlign": "center",
            "verticalAlign": "middle",
            "containerId": pill_id,
            "autoResize": True,
        })

    return elements


def _make_title_block(title: str, subtitle: str = "", x: float = 60, y: float = 40) -> list:
    els = []
    if title:
        els.append({
            "type": "text",
            "id": _uid("title"),
            "x": x,
            "y": y,
            "text": title,
            "originalText": title,
            "fontSize": 32,
            "fontFamily": 2,
            "strokeColor": "#1e1e1e",
            "autoResize": True,
        })
    if subtitle:
        els.append({
            "type": "text",
            "id": _uid("sub"),
            "x": x,
            "y": y + 44,
            "text": subtitle,
            "originalText": subtitle,
            "fontSize": 16,
            "fontFamily": 2,
            "strokeColor": "#5f6368",
            "autoResize": True,
        })
    return els


def _make_image_el(node: dict, x: float, y: float, size: float = 52) -> dict:
    w = float(node.get("width") or (180 if node.get("illustration") else size))
    h = float(node.get("height") or (110 if node.get("illustration") else size))
    img_el = {
        "type": "image",
        "id": _uid("img"),
        "x": round(x, 1),
        "y": round(y, 1),
        "width": round(w, 1),
        "height": round(h, 1),
    }
    if node.get("icon"):
        img_el["icon"] = node["icon"]
    if node.get("illustration"):
        img_el["illustration"] = node["illustration"]
    if node.get("svg"):
        img_el["svg"] = node["svg"]
    return img_el


def _make_pill(text: str, cx: float, cy: float, bg: str, fg: str = "#ffffff", font_size: float = 14) -> list:
    bw, _ = estimate_text_size(text, font_size, 1.2)
    pill_w = max(72.0, bw + 26.0)
    pill_h = 28.0
    pill_id = _uid("pill")
    tid = f"{pill_id}_t"
    return [
        {
            "type": "rectangle",
            "id": pill_id,
            "x": round(cx - pill_w / 2.0, 1),
            "y": round(cy - pill_h / 2.0, 1),
            "width": round(pill_w, 1),
            "height": pill_h,
            "backgroundColor": bg,
            "strokeColor": "#ffffff",
            "fillStyle": "solid",
            "strokeWidth": 2,
            "roughness": 0,
            "roundness": {"type": 3, "value": 10},
            "boundElements": [{"id": tid, "type": "text"}],
        },
        {
            "type": "text",
            "id": tid,
            "x": round(cx - (pill_w - 12) / 2.0, 1),
            "y": round(cy - 9.0, 1),
            "width": round(pill_w - 12, 1),
            "height": 18,
            "text": text,
            "originalText": text,
            "fontSize": font_size,
            "fontFamily": 2,
            "strokeColor": fg,
            "textAlign": "center",
            "verticalAlign": "middle",
            "containerId": pill_id,
            "autoResize": True,
        },
    ]


def _el_box(el: dict, pad: float = 0.0) -> tuple[float, float, float, float] | None:
    if not isinstance(el, dict) or el.get("isDeleted"):
        return None
    if el.get("type") in ("arrow", "line"):
        return None
    x = float(el.get("x") or 0)
    y = float(el.get("y") or 0)
    w = float(el.get("width") or 0)
    h = float(el.get("height") or 0)
    if w <= 0 and h <= 0:
        return None
    return (x - pad, y - pad, x + w + pad, y + h + pad)


def _overlap_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return (ix2 - ix1) * (iy2 - iy1)


def _find_free_slot(
    box_w: float,
    box_h: float,
    occupied: list,
    target_box: tuple[float, float, float, float] | None,
    canvas_cx: float,
) -> tuple[float, float]:
    """Find a collision-free (x, y) near `target_box` using 2D AABB checks."""
    if not target_box:
        max_x = max((b[2] for b in occupied), default=800.0)
        y_cur = 120.0
        while True:
            cand = (max_x + 28.0, y_cur, max_x + 28.0 + box_w, y_cur + box_h)
            if sum(_overlap_area(cand, b) for b in occupied) == 0.0:
                return (cand[0], cand[1])
            y_cur += box_h + 24.0

    tx1, ty1, tx2, ty2 = target_box
    tcx = (tx1 + tx2) / 2.0
    tcy = (ty1 + ty2) / 2.0

    # Prefer outward side away from canvas center so notes don't crowd the middle
    if tcx < canvas_cx:
        dirs = [(-1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, 0)]
    else:
        dirs = [(1, 0), (0, -1), (0, 1), (1, -1), (1, 1), (-1, 0)]

    best_cand = None
    best_penalty = float("inf")
    for dist in (28.0, 64.0, 110.0, 170.0, 240.0):
        for dx_dir, dy_dir in dirs:
            if dx_dir == -1:
                cx = tx1 - dist - box_w
            elif dx_dir == 1:
                cx = tx2 + dist
            else:
                cx = tcx - box_w / 2.0

            if dy_dir == -1:
                cy = ty1 - dist - box_h
            elif dy_dir == 1:
                cy = ty2 + dist
            else:
                cy = tcy - box_h / 2.0

            # Avoid placing notes above the main title header zone (y < 110)
            if cy < 110.0 and dy_dir == -1:
                continue

            cand = (cx, cy, cx + box_w, cy + box_h)
            overlap = sum(_overlap_area(cand, b) for b in occupied)
            if overlap == 0.0:
                return (round(cx, 1), round(cy, 1))
            if overlap < best_penalty:
                best_penalty = overlap
                best_cand = cand

    return (round(best_cand[0], 1), round(best_cand[1], 1)) if best_cand else (tx2 + 28.0, ty1)


def _compile_annotations(annotations: list, elements: list) -> list:
    """Render collaborative multi-Agent sticky notes with collision-free placement."""
    if not annotations:
        return []
    by_id = {el.get("id"): el for el in elements if isinstance(el, dict) and el.get("id")}
    occupied = [b for el in elements if (b := _el_box(el, pad=14.0)) is not None]
    if occupied:
        canvas_cx = (min(b[0] for b in occupied) + max(b[2] for b in occupied)) / 2.0
    else:
        canvas_cx = 600.0

    out = []
    for idx, ann in enumerate(annotations):
        if not isinstance(ann, dict):
            continue
        author = str(ann.get("author") or f"Agent {idx + 1}")
        text = str(ann.get("text") or "")
        pal = _palette(ann.get("color") or (idx + 2))
        target = by_id.get(ann.get("target_id")) if ann.get("target_id") else None
        target_box = _el_box(target, pad=0.0) if target else None

        wrapped_text, tw, th = wrap_text_to_width(text, 220.0, 13.5, 1.3) if text else ("", 0.0, 0.0)
        note_w = max(170.0, min(252.0, tw + 28.0)) if text else 120.0
        note_h = max(52.0, th + 24.0) if text else 0.0
        total_h = 26.0 + note_h

        if ann.get("x") is not None and ann.get("y") is not None:
            ax = float(ann["x"])
            ay = float(ann["y"])
        else:
            ax, ay = _find_free_slot(note_w, total_h, occupied, target_box, canvas_cx)

        occupied.append((ax - 14.0, ay - 14.0, ax + note_w + 14.0, ay + total_h + 14.0))

        # Point cursor/connector toward target if target exists
        if target_box:
            tx1, ty1, tx2, ty2 = target_box
            tcx = (tx1 + tx2) / 2.0
            tcy = (ty1 + ty2) / 2.0
            ncx = ax + note_w / 2.0
            ncy = ay + 24.0 + note_h / 2.0
            if abs(ncx - tcx) >= abs(ncy - tcy):
                cur_x = ax if ncx > tcx else ax + note_w
                cur_y = ncy
                end_x = tx2 if ncx > tcx else tx1
                end_y = max(ty1 + 12.0, min(ty2 - 12.0, cur_y))
            else:
                cur_x = ncx
                cur_y = ay + 24.0 if ncy > tcy else ay + total_h
                end_x = max(tx1 + 16.0, min(tx2 - 16.0, cur_x))
                end_y = ty2 if ncy > tcy else ty1
            dx = end_x - cur_x
            dy = end_y - cur_y
            arrow_dashed = (abs(dx) + abs(dy)) > 36.0
        else:
            cur_x, cur_y, dx, dy = ax - 16.0, ay + 12.0, 14.0, -6.0
            arrow_dashed = False

        out.append({
            "type": "arrow",
            "id": _uid("cur"),
            "x": round(cur_x, 1),
            "y": round(cur_y, 1),
            "width": round(abs(dx) or 1.0, 1),
            "height": round(abs(dy) or 1.0, 1),
            "points": [[0, 0], [round(dx, 1), round(dy, 1)]],
            "strokeColor": pal["badge"],
            "strokeWidth": 1.8,
            "strokeStyle": "dashed" if arrow_dashed else "solid",
            "endArrowhead": "triangle",
            "roughness": 0,
        })
        out.extend(_make_pill(author, ax + 42.0, ay + 6.0, pal["badge"]))

        if wrapped_text:
            note_id = _uid("note")
            nt_id = f"{note_id}_t"
            out.append({
                "type": "rectangle",
                "id": note_id,
                "x": round(ax, 1),
                "y": round(ay + 24, 1),
                "width": round(note_w, 1),
                "height": round(note_h, 1),
                "backgroundColor": pal["bg"],
                "strokeColor": pal["stroke"],
                "fillStyle": "solid",
                "strokeWidth": 1.5,
                "strokeStyle": "dashed",
                "roughness": 0,
                "roundness": {"type": 3, "value": 10},
                "boundElements": [{"id": nt_id, "type": "text"}],
            })
            out.append({
                "type": "text",
                "id": nt_id,
                "x": round(ax + 12, 1),
                "y": round(ay + 32, 1),
                "width": round(note_w - 24, 1),
                "height": round(note_h - 16, 1),
                "text": wrapped_text,
                "originalText": wrapped_text,
                "fontSize": 13.5,
                "fontFamily": 2,
                "strokeColor": "#1e1e1e",
                "textAlign": "center",
                "verticalAlign": "middle",
                "containerId": note_id,
                "autoResize": True,
            })
    return out


def compile_architecture_diagram(spec: dict) -> list:
    """Compile a grouped layered architecture spec into clean Excalidraw elements."""
    title = spec.get("title") or "系统架构图"
    subtitle = spec.get("subtitle") or ""
    groups = spec.get("groups") or []
    connections = spec.get("connections") or []
    elements = _make_title_block(title, subtitle)

    if not groups:
        return elements

    group_boxes = {}  # id/title -> element dict
    item_boxes = {}   # id/title -> element dict

    col_x = 60.0
    top_y = 135.0
    group_gap = 36.0

    for g_idx, grp in enumerate(groups):
        pal = _palette(grp.get("color") or g_idx)
        g_id = grp.get("id") or _uid(f"grp{g_idx}")
        g_title = str(grp.get("title") or f"模块 {g_idx + 1}")
        g_sub = str(grp.get("subtitle") or "")
        items = grp.get("items") or []
        cols = int(grp.get("cols") or (2 if len(items) > 4 else 1))
        cols = max(1, min(cols, 3))

        card_w = float(grp.get("card_width") or 210.0)
        card_gap_x = 18.0
        card_gap_y = 16.0
        pad_x = 24.0
        header_h = 68.0 if g_sub else 46.0

        # Pre-compute item heights per row
        rows = math.ceil(len(items) / cols) if items else 0
        row_heights = []
        for r in range(rows):
            rh = 70.0
            for c in range(cols):
                i_idx = r * cols + c
                if i_idx >= len(items):
                    break
                it = items[i_idx]
                has_icon = bool(it.get("icon") or it.get("svg"))
                _, th = estimate_text_size(str(it.get("title") or ""), 15.5, 1.25)
                _, sh = estimate_text_size(str(it.get("subtitle") or ""), 13, 1.25) if it.get("subtitle") else (0, 0)
                h = 20.0 + th + (5.0 + sh if it.get("subtitle") else 0.0)
                if has_icon:
                    h = max(h, 64.0)
                rh = max(rh, h)
            row_heights.append(rh)

        g_w = pad_x * 2 + cols * card_w + max(0, cols - 1) * card_gap_x
        g_h = header_h + sum(row_heights) + max(0, rows - 1) * card_gap_y + 24.0
        g_h = max(g_h, 140.0)

        g_rect = {
            "type": "rectangle",
            "id": g_id,
            "x": round(col_x, 1),
            "y": top_y,
            "width": round(g_w, 1),
            "height": round(g_h, 1),
            "backgroundColor": pal["bg"],
            "strokeColor": pal["stroke"],
            "fillStyle": "solid",
            "strokeWidth": 2,
            "roughness": 0,
            "opacity": 45,
            "roundness": {"type": 3, "value": 10},
        }
        elements.append(g_rect)
        group_boxes[g_id] = g_rect
        group_boxes[g_title] = g_rect

        # Group header pill + subtitle
        elements.extend(_make_pill(g_title, col_x + g_w / 2.0, top_y + 22, pal["badge"], font_size=15))
        if g_sub:
            elements.append({
                "type": "text",
                "id": _uid("gsub"),
                "x": round(col_x + 16, 1),
                "y": round(top_y + 42, 1),
                "width": round(g_w - 32, 1),
                "height": 20,
                "text": g_sub,
                "originalText": g_sub,
                "fontSize": 13,
                "fontFamily": 2,
                "strokeColor": "#495057",
                "textAlign": "center",
                "autoResize": True,
            })

        # Cards inside group
        cur_y = top_y + header_h
        for r in range(rows):
            rh = row_heights[r]
            for c in range(cols):
                i_idx = r * cols + c
                if i_idx >= len(items):
                    break
                it = items[i_idx]
                ix = col_x + pad_x + c * (card_w + card_gap_x)
                it_id = it.get("id") or _uid("item")
                it_rect = {
                    "type": "rectangle",
                    "id": it_id,
                    "x": round(ix, 1),
                    "y": round(cur_y, 1),
                    "width": round(card_w, 1),
                    "height": round(rh, 1),
                    "backgroundColor": "#ffffff",
                    "strokeColor": pal["stroke"],
                    "fillStyle": "solid",
                    "strokeWidth": 1.5,
                    "roughness": 0,
                    "roundness": {"type": 3, "value": 10},
                }
                elements.append(it_rect)
                item_boxes[it_id] = it_rect
                if it.get("title"):
                    item_boxes[str(it["title"])] = it_rect

                has_icon = bool(it.get("icon") or it.get("svg"))
                text_x = ix + (56.0 if has_icon else 14.0)
                text_w = card_w - (68.0 if has_icon else 28.0)
                if has_icon:
                    elements.append(_make_image_el(it, ix + 10.0, cur_y + (rh - 38.0) / 2.0, size=38))

                it_title = str(it.get("title") or "")
                it_sub = str(it.get("subtitle") or "")
                _, th = estimate_text_size(it_title, 15, 1.25)
                elements.append({
                    "type": "text",
                    "id": _uid("itt"),
                    "x": round(text_x, 1),
                    "y": round(cur_y + (12.0 if it_sub else (rh - th) / 2.0), 1),
                    "width": round(text_w, 1),
                    "height": round(th, 1),
                    "text": it_title,
                    "originalText": it_title,
                    "fontSize": 15,
                    "fontFamily": 2,
                    "strokeColor": "#1e1e1e",
                    "textAlign": "left",
                    "autoResize": True,
                })
                if it_sub:
                    _, sh = estimate_text_size(it_sub, 12.5, 1.25)
                    elements.append({
                        "type": "text",
                        "id": _uid("its"),
                        "x": round(text_x, 1),
                        "y": round(cur_y + 12.0 + th + 4.0, 1),
                        "width": round(text_w, 1),
                        "height": round(sh, 1),
                        "text": it_sub,
                        "originalText": it_sub,
                        "fontSize": 12.5,
                        "fontFamily": 2,
                        "strokeColor": "#5f6368",
                        "textAlign": "left",
                        "autoResize": True,
                    })
            cur_y += rh + card_gap_y

        col_x += g_w + group_gap

    # Inter-group / inter-item connections
    all_targets = {**group_boxes, **item_boxes}
    for conn in connections:
        src = all_targets.get(conn.get("from"))
        dst = all_targets.get(conn.get("to"))
        if not src or not dst:
            continue
        sx_c = float(src["x"]) + float(src["width"]) / 2.0
        dx_c = float(dst["x"]) + float(dst["width"]) / 2.0
        # Connect left-to-right or right-to-left cleanly
        if sx_c <= dx_c:
            sfp, efp = [1, 0.5], [0, 0.5]
        else:
            sfp, efp = [0, 0.5], [1, 0.5]
        aid = _uid("conn")
        arrow = {
            "type": "arrow",
            "id": aid,
            "x": 0,
            "y": 0,
            "points": [[0, 0], [50, 0]],
            "strokeColor": conn.get("color") or "#495057",
            "strokeWidth": 2,
            "strokeStyle": conn.get("style") or "solid",
            "endArrowhead": "arrow",
            "roughness": 0,
            "startBinding": {"elementId": src["id"], "fixedPoint": sfp},
            "endBinding": {"elementId": dst["id"], "fixedPoint": efp},
        }
        if conn.get("label"):
            lt_id = f"{aid}_t"
            arrow["boundElements"] = [{"id": lt_id, "type": "text"}]
            elements.append(arrow)
            elements.append({
                "type": "text",
                "id": lt_id,
                "x": 0,
                "y": 0,
                "width": 100,
                "height": 20,
                "text": str(conn["label"]),
                "originalText": str(conn["label"]),
                "fontSize": 13,
                "fontFamily": 2,
                "strokeColor": "#495057",
                "textAlign": "center",
                "verticalAlign": "middle",
                "containerId": aid,
                "autoResize": True,
            })
        else:
            elements.append(arrow)

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def compile_mindmap_diagram(spec: dict) -> list:
    """Compile a central-hub radial mindmap with curved branches."""
    title = spec.get("title") or "思维导图"
    subtitle = spec.get("subtitle") or ""
    center = spec.get("center") or {}
    branches = spec.get("branches") or []
    elements = _make_title_block(title, subtitle)

    cx, cy = 540.0, 380.0
    c_w, c_h = 200.0, 120.0
    c_title = str(center.get("title") or title)
    c_has_icon = bool(center.get("icon") or center.get("svg"))
    if c_has_icon:
        c_h = 135.0
    c_id = _uid("center")
    elements.append({
        "type": "rectangle",
        "id": c_id,
        "x": round(cx - c_w / 2.0, 1),
        "y": round(cy - c_h / 2.0, 1),
        "width": c_w,
        "height": c_h,
        "backgroundColor": "#fff3bf",
        "strokeColor": "#f59f00",
        "fillStyle": "solid",
        "strokeWidth": 2.5,
        "roughness": 0,
        "roundness": {"type": 3, "value": 10},
    })
    if c_has_icon:
        elements.append(_make_image_el(center, cx - 26.0, cy - c_h / 2.0 + 16.0, size=52))
    tw, th = estimate_text_size(c_title, 18, 1.25)
    elements.append({
        "type": "text",
        "id": _uid("ct"),
        "x": round(cx - min(tw, c_w - 20) / 2.0, 1),
        "y": round(cy + (18.0 if c_has_icon else -th / 2.0), 1),
        "width": round(c_w - 20, 1),
        "height": round(th, 1),
        "text": c_title,
        "originalText": c_title,
        "fontSize": 18,
        "fontFamily": 2,
        "strokeColor": "#1e1e1e",
        "textAlign": "center",
        "autoResize": True,
    })

    # Split branches left and right
    right_b = [b for i, b in enumerate(branches) if i % 2 == 0]
    left_b = [b for i, b in enumerate(branches) if i % 2 == 1]

    for side, group_list in [(1, right_b), (-1, left_b)]:
        n = len(group_list)
        if n == 0:
            continue
        span_y = max(140.0, (n - 1) * 165.0)
        start_y = cy - span_y / 2.0
        for idx, br in enumerate(group_list):
            pal = _palette(br.get("color") or (idx + (0 if side == 1 else 3)))
            by = start_y + idx * (span_y / max(n - 1, 1)) if n > 1 else cy
            bx = cx + side * 260.0
            sx = cx + side * (c_w / 2.0)
            sy = cy
            mid_x = (sx + bx) / 2.0

            # Smooth curved branch connector
            elements.append({
                "type": "line",
                "id": _uid("br_line"),
                "x": round(sx, 1),
                "y": round(sy, 1),
                "width": round(abs(bx - sx), 1),
                "height": round(abs(by - sy), 1),
                "points": [[0, 0], [round(mid_x - sx, 1), round((by - sy) * 0.25, 1)], [round(bx - sx, 1), round(by - sy, 1)]],
                "strokeColor": pal["stroke"],
                "strokeWidth": 3,
                "roughness": 0,
                "roundness": {"type": 2},
            })

            b_title = str(br.get("title") or "")
            children = br.get("children") or []
            card_w = 210.0
            children_text = "\n".join(f"• {c}" for c in children)
            _, cth = estimate_text_size(children_text, 13.5, 1.35) if children_text else (0, 0)
            b_has_icon = bool(br.get("icon") or br.get("svg"))
            card_h = max(72.0, 48.0 + cth + (28.0 if b_has_icon else 0.0))
            card_x = bx if side == 1 else (bx - card_w)
            card_y = by - card_h / 2.0

            elements.append({
                "type": "rectangle",
                "id": _uid("brc"),
                "x": round(card_x, 1),
                "y": round(card_y, 1),
                "width": card_w,
                "height": round(card_h, 1),
                "backgroundColor": pal["bg"],
                "strokeColor": pal["stroke"],
                "fillStyle": "solid",
                "strokeWidth": 1.5,
                "roughness": 0,
                "roundness": {"type": 3, "value": 10},
            })
            elements.extend(_make_pill(b_title, card_x + card_w / 2.0, card_y + 18, pal["badge"], font_size=14))
            if b_has_icon:
                elements.append(_make_image_el(br, card_x + card_w - 46.0, card_y + 6.0, size=36))
            if children_text:
                elements.append({
                    "type": "text",
                    "id": _uid("brt"),
                    "x": round(card_x + 14.0, 1),
                    "y": round(card_y + 42.0, 1),
                    "width": round(card_w - 28.0, 1),
                    "height": round(cth, 1),
                    "text": children_text,
                    "originalText": children_text,
                    "fontSize": 13.5,
                    "fontFamily": 2,
                    "strokeColor": "#1e1e1e",
                    "textAlign": "left",
                    "autoResize": True,
                })

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def compile_comparison_diagram(spec: dict) -> list:
    """Compile a multi-column comparison / matrix card wall."""
    title = spec.get("title") or "方案对比"
    subtitle = spec.get("subtitle") or ""
    columns = spec.get("columns") or []
    elements = _make_title_block(title, subtitle)

    x_cur = 60.0
    y_top = 135.0
    col_w = 240.0
    gap = 28.0
    for idx, col in enumerate(columns):
        pal = _palette(col.get("color") or idx)
        points = col.get("points") or []
        body = "\n".join(f"• {p}" for p in points)
        _, bh = estimate_text_size(body, 14, 1.4) if body else (0, 0)
        has_icon = bool(col.get("icon") or col.get("svg"))
        col_h = max(180.0, (96.0 if has_icon else 60.0) + bh + 28.0)

        cid = col.get("id") or _uid("col")
        elements.append({
            "type": "rectangle",
            "id": cid,
            "x": round(x_cur, 1),
            "y": y_top,
            "width": col_w,
            "height": round(col_h, 1),
            "backgroundColor": pal["bg"],
            "strokeColor": pal["stroke"],
            "fillStyle": "solid",
            "strokeWidth": 1.5,
            "roughness": 0,
            "roundness": {"type": 3, "value": 10},
        })
        cursor_y = y_top + 16.0
        if has_icon:
            elements.append(_make_image_el(col, x_cur + (col_w - 48.0) / 2.0, cursor_y, size=48))
            cursor_y += 56.0
        elements.extend(_make_pill(str(col.get("title") or f"方案 {idx + 1}"), x_cur + col_w / 2.0, cursor_y + 10, pal["badge"], font_size=15))
        cursor_y += 34.0
        if body:
            elements.append({
                "type": "text",
                "id": _uid("colb"),
                "x": round(x_cur + 18.0, 1),
                "y": round(cursor_y, 1),
                "width": round(col_w - 36.0, 1),
                "height": round(bh, 1),
                "text": body,
                "originalText": body,
                "fontSize": 14,
                "fontFamily": 2,
                "strokeColor": "#1e1e1e",
                "textAlign": "left",
                "autoResize": True,
            })
        x_cur += col_w + gap

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def compile_hero_diagram(spec: dict) -> list:
    """Compile a C-position hero illustration diagram with surrounding callout cards."""
    title = spec.get("title") or "全景图"
    subtitle = spec.get("subtitle") or ""
    hero = spec.get("hero") or {}
    cards = spec.get("cards") or []
    elements = _make_title_block(title, subtitle)

    cx, cy = 620.0, 410.0
    hero_w = float(hero.get("width") or 360.0)
    hero_h = float(hero.get("height") or 270.0)

    # Soft halo behind hero illustration
    halo_id = _uid("halo")
    elements.append({
        "type": "ellipse",
        "id": halo_id,
        "x": round(cx - (hero_w + 50) / 2.0, 1),
        "y": round(cy - (hero_h + 40) / 2.0, 1),
        "width": round(hero_w + 50, 1),
        "height": round(hero_h + 40, 1),
        "backgroundColor": hero.get("haloColor") or "#fff9db",
        "strokeColor": "#ffd43b",
        "fillStyle": "solid",
        "strokeWidth": 1.5,
        "strokeStyle": "dashed",
        "roughness": 0,
        "opacity": 65,
    })

    hero_img = _make_image_el(hero, cx - hero_w / 2.0, cy - hero_h / 2.0, size=hero_w)
    hero_img["height"] = hero_h
    elements.append(hero_img)

    if hero.get("caption"):
        elements.extend(_make_pill(str(hero["caption"]), cx, cy + hero_h / 2.0 + 14.0, "#e8590c", font_size=14))

    # Place up to 6 cards cleanly around the hero (3 left, 3 right, or balanced)
    n = len(cards)
    left_cards = [c for i, c in enumerate(cards) if i % 2 == 0]
    right_cards = [c for i, c in enumerate(cards) if i % 2 == 1]

    for side, group in [(-1, left_cards), (1, right_cards)]:
        if not group:
            continue
        # Compute content-driven card widths & wrapped text per side so text never clips
        prepared = []
        for idx, card in enumerate(group):
            card_title = str(card.get("title") or "")
            card_sub = str(card.get("subtitle") or "")
            has_icon = bool(card.get("icon") or card.get("svg"))
            chrome_w = 78.0 if has_icon else 36.0
            tw1, _ = estimate_text_size(card_title, 16, 1.25)
            sw1, _ = estimate_text_size(card_sub, 13.5, 1.3) if card_sub else (0.0, 0.0)
            ideal_w = max(245.0, min(310.0, max(tw1, sw1) + chrome_w))
            text_max_w = ideal_w - chrome_w
            w_title, _, th = wrap_text_to_width(card_title, text_max_w, 16, 1.25)
            w_sub, _, sh = wrap_text_to_width(card_sub, text_max_w, 13.5, 1.3) if card_sub else ("", 0.0, 0.0)
            card_h = max(88.0, 28.0 + th + (8.0 + sh if card_sub else 0.0) + (8.0 if has_icon else 0.0))
            prepared.append((card, ideal_w, card_h, has_icon, w_title, th, w_sub, sh, text_max_w))

        span_y = max(160.0, (len(prepared) - 1) * 180.0)
        start_y = cy - span_y / 2.0
        for idx, (card, card_w, card_h, has_icon, card_title, th, card_sub, sh, text_w) in enumerate(prepared):
            pal = _palette(card.get("color") or (idx + (0 if side == -1 else 3)))
            cy_card = start_y + idx * (span_y / max(len(prepared) - 1, 1)) if len(prepared) > 1 else cy

            card_x = (cx - hero_w / 2.0 - 95.0 - card_w) if side == -1 else (cx + hero_w / 2.0 + 95.0)
            card_y = cy_card - card_h / 2.0

            # Curved connector from hero halo edge to card edge
            hx = cx + side * (hero_w / 2.0 + 18.0)
            hy = cy + (cy_card - cy) * 0.35
            tx = (card_x + card_w) if side == -1 else card_x
            ty = cy_card
            mid_x = (hx + tx) / 2.0
            elements.append({
                "type": "line",
                "id": _uid("hlink"),
                "x": round(hx, 1),
                "y": round(hy, 1),
                "width": round(abs(tx - hx), 1),
                "height": round(abs(ty - hy), 1),
                "points": [[0, 0], [round(mid_x - hx, 1), round((ty - hy) * 0.2, 1)], [round(tx - hx, 1), round(ty - hy, 1)]],
                "strokeColor": pal["stroke"],
                "strokeWidth": 2.5,
                "strokeStyle": "dashed",
                "roughness": 0,
                "roundness": {"type": 2},
            })

            card_id = card.get("id") or _uid("hcard")
            elements.append({
                "type": "rectangle",
                "id": card_id,
                "x": round(card_x, 1),
                "y": round(card_y, 1),
                "width": card_w,
                "height": round(card_h, 1),
                "backgroundColor": pal["bg"],
                "strokeColor": pal["stroke"],
                "fillStyle": "solid",
                "strokeWidth": 1.5,
                "roughness": 0,
                "roundness": {"type": 3, "value": 10},
            })

            text_x = card_x + (60.0 if has_icon else 16.0)
            text_w = card_w - (74.0 if has_icon else 32.0)
            if has_icon:
                elements.append(_make_image_el(card, card_x + 12.0, card_y + (card_h - 40.0) / 2.0, size=40))

            elements.append({
                "type": "text",
                "id": _uid("hct"),
                "x": round(text_x, 1),
                "y": round(card_y + (16.0 if card_sub else (card_h - th) / 2.0), 1),
                "width": round(text_w, 1),
                "height": round(th, 1),
                "text": card_title,
                "originalText": card_title,
                "fontSize": 16,
                "fontFamily": 2,
                "strokeColor": "#1e1e1e",
                "textAlign": "left",
                "autoResize": True,
            })
            if card_sub:
                elements.append({
                    "type": "text",
                    "id": _uid("hcs"),
                    "x": round(text_x, 1),
                    "y": round(card_y + 16.0 + th + 6.0, 1),
                    "width": round(text_w, 1),
                    "height": round(sh, 1),
                    "text": card_sub,
                    "originalText": card_sub,
                    "fontSize": 13.5,
                    "fontFamily": 2,
                    "strokeColor": "#495057",
                    "textAlign": "left",
                    "autoResize": True,
                })

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def _seg_hits_boxes(x1: float, y1: float, x2: float, y2: float, boxes: list, pad: float = 4.0) -> bool:
    """Return True if an axis-aligned segment crosses the interior of any box."""
    min_x, max_x = min(x1, x2), max(x1, x2)
    min_y, max_y = min(y1, y2), max(y1, y2)
    for bx, by, bw, bh in boxes:
        if max_x <= bx + pad or min_x >= bx + bw - pad:
            continue
        if max_y <= by + pad or min_y >= by + bh - pad:
            continue
        return True
    return False


def _route_connection(
    from_box: tuple,
    to_box: tuple,
    label: str = "",
    color: str = "#495057",
    dashed: bool = False,
    obstacles: list | None = None,
    route_bottom_y: float | None = None,
) -> list:
    """Create a clean orthogonal arrow between two (x, y, w, h) boxes while avoiding obstacle cards."""
    fx, fy, fw, fh = from_box
    tx, ty, tw, th = to_box
    fcx, fcy = fx + fw / 2.0, fy + fh / 2.0
    tcx, tcy = tx + tw / 2.0, ty + th / 2.0
    obs = obstacles or []

    # Prefer horizontal column-to-column routing whenever boxes are horizontally separated
    # (unless it's a wide right-to-left feedback loop that should route along the bottom channel).
    is_wide_feedback = (fcx - tcx > 140.0) and (abs(fcy - tcy) < 280.0)
    horiz_separated = (tx >= fx + fw - 4.0) or (fx >= tx + tw - 4.0)

    if horiz_separated and not is_wide_feedback:
        dx = tcx - fcx
        sx = fx + fw if dx >= 0 else fx
        sy = fcy
        ex = tx if dx >= 0 else tx + tw
        ey = tcy
        if abs(ey - sy) < 12.0:
            pts = [[0, 0], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = (sx + ex) / 2.0, (sy + ey) / 2.0
        else:
            mx = (sx + ex) / 2.0
            pts = [[0, 0], [round(mx - sx, 1), 0], [round(mx - sx, 1), round(ey - sy, 1)], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = mx, (sy + ey) / 2.0
    elif ty >= fy + fh - 4.0:
        sx = max(tx + 24.0, min(tx + tw - 24.0, fcx))
        sy = fy + fh
        ex = sx if tx + 16.0 <= fcx <= tx + tw - 16.0 else tcx
        ey = ty
        if abs(ex - sx) < 8.0:
            pts = [[0, 0], [0, round(ey - sy, 1)]]
            lx, ly = sx, (sy + ey) / 2.0
        else:
            my = (sy + ey) / 2.0
            pts = [[0, 0], [0, round(my - sy, 1)], [round(ex - sx, 1), round(my - sy, 1)], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = (sx + ex) / 2.0, my
    elif fy >= ty + th - 4.0:
        sx = max(tx + 24.0, min(tx + tw - 24.0, fcx))
        sy = fy
        ex = sx if tx + 16.0 <= fcx <= tx + tw - 16.0 else tcx
        ey = ty + th
        if abs(ex - sx) < 8.0:
            pts = [[0, 0], [0, round(ey - sy, 1)]]
            lx, ly = sx, (sy + ey) / 2.0
        else:
            my = (sy + ey) / 2.0
            pts = [[0, 0], [0, round(my - sy, 1)], [round(ex - sx, 1), round(my - sy, 1)], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = (sx + ex) / 2.0, my
    else:
        dx = tcx - fcx
        sx = fx + fw if dx >= 0 else fx
        sy = fcy
        ex = tx if dx >= 0 else tx + tw
        ey = tcy
        if abs(ey - sy) < 12.0:
            pts = [[0, 0], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = (sx + ex) / 2.0, (sy + ey) / 2.0
        else:
            mx = (sx + ex) / 2.0
            pts = [[0, 0], [round(mx - sx, 1), 0], [round(mx - sx, 1), round(ey - sy, 1)], [round(ex - sx, 1), round(ey - sy, 1)]]
            lx, ly = mx, (sy + ey) / 2.0

    # Check if any segment crosses an intermediate card obstacle (or long feedback loop)
    hits_obstacle = False
    for idx in range(len(pts) - 1):
        ax1, ay1 = sx + pts[idx][0], sy + pts[idx][1]
        ax2, ay2 = sx + pts[idx + 1][0], sy + pts[idx + 1][1]
        if _seg_hits_boxes(ax1, ay1, ax2, ay2, obs):
            hits_obstacle = True
            break

    if (hits_obstacle or is_wide_feedback) and route_bottom_y is not None:
        sx, sy = fcx, fy + fh
        ex, ey = tcx, ty + th
        by = max(route_bottom_y, max(sy, ey) + 28.0)
        pts = [
            [0, 0],
            [0, round(by - sy, 1)],
            [round(ex - sx, 1), round(by - sy, 1)],
            [round(ex - sx, 1), round(ey - sy, 1)],
        ]
        lx, ly = (sx + ex) / 2.0, by

    xs = [sx + p[0] for p in pts]
    ys = [sy + p[1] for p in pts]
    out = [{
        "type": "arrow",
        "id": _uid("fconn"),
        "x": round(sx, 1),
        "y": round(sy, 1),
        "width": round(max(xs) - min(xs) or 1, 1),
        "height": round(max(ys) - min(ys) or 1, 1),
        "points": pts,
        "strokeColor": color,
        "strokeWidth": 2.2,
        "strokeStyle": "dashed" if dashed else "solid",
        "roughness": 0,
        "roundness": None if len(pts) > 2 else {"type": 2},
        "endArrowhead": "arrow",
    }]
    if label:
        lw, lh = estimate_text_size(label, 12.0, 1.2)
        pw, ph = lw + 14.0, lh + 6.0
        # If label still touches an obstacle card, nudge along y into free space
        if obs:
            for dy_try in (0.0, -28.0, 28.0, -56.0, 56.0):
                cand = (lx - pw / 2.0, ly + dy_try - ph / 2.0, lx + pw / 2.0, ly + dy_try + ph / 2.0)
                if not any(
                    cand[0] < bx + bw + 4 and cand[2] > bx - 4 and cand[1] < by + bh + 4 and cand[3] > by - 4
                    for bx, by, bw, bh in obs
                ):
                    ly += dy_try
                    break
        out.append({
            "type": "rectangle",
            "id": _uid("fclbg"),
            "x": round(lx - pw / 2.0, 1),
            "y": round(ly - ph / 2.0, 1),
            "width": round(pw, 1),
            "height": round(ph, 1),
            "backgroundColor": "#fdfaf3",
            "strokeColor": color,
            "strokeWidth": 1,
            "fillStyle": "solid",
            "roughness": 0,
            "roundness": {"type": 3, "value": 10},
        })
        out.append({
            "type": "text",
            "id": _uid("fclbl"),
            "x": round(lx - lw / 2.0, 1),
            "y": round(ly - lh / 2.0, 1),
            "width": round(lw, 1),
            "height": round(lh, 1),
            "text": label,
            "originalText": label,
            "fontSize": 12.0,
            "fontFamily": 2,
            "strokeColor": color,
            "textAlign": "center",
            "autoResize": True,
        })
    return out


def compile_flex_layout(spec: dict) -> list:
    """Composable Flexbox-like layout (`row`, `column`, `grid`) with zero fixed page templates."""
    elements = []
    start_x, start_y = 60.0, 40.0
    title = spec.get("title") or ""
    subtitle = spec.get("subtitle") or ""
    cur_y = start_y
    if title:
        tw, th = estimate_text_size(title, 28, 1.25)
        elements.append({
            "type": "text", "id": _uid("ftitle"),
            "x": start_x, "y": cur_y, "width": round(tw, 1), "height": round(th, 1),
            "text": title, "originalText": title,
            "fontSize": 28, "fontFamily": 3, "strokeColor": "#1e293b", "autoResize": True,
        })
        cur_y += th + 8.0
    if subtitle:
        sw, sh = estimate_text_size(subtitle, 15, 1.3)
        elements.append({
            "type": "text", "id": _uid("fsub"),
            "x": start_x, "y": cur_y, "width": round(sw, 1), "height": round(sh, 1),
            "text": subtitle, "originalText": subtitle,
            "fontSize": 15, "fontFamily": 2, "strokeColor": "#64748b", "autoResize": True,
        })
        cur_y += sh + 24.0
    elif title:
        cur_y += 16.0

    root = spec.get("root") or {
        "type": spec.get("direction") or "row",
        "gap": spec.get("gap", 28),
        "children": spec.get("children") or [],
    }
    node_boxes = {}
    leaf_boxes = {}

    def measure(node: dict) -> dict:
        ntype = (node.get("type") or node.get("direction") or ("card" if not node.get("children") else "column")).lower()
        if ntype in ("row", "column", "grid"):
            children = [measure(c) for c in (node.get("children") or [])]
            gap = float(node.get("gap", 20.0))
            pad = float(node.get("padding", 18.0 if (node.get("title") or node.get("color")) else 0.0))
            header_h = 0.0
            if node.get("title"):
                _, th = estimate_text_size(str(node["title"]), 17, 1.25)
                header_h += th + 6.0
            if node.get("subtitle"):
                _, sh = estimate_text_size(str(node["subtitle"]), 13, 1.3)
                header_h += sh + 10.0
            elif node.get("title"):
                header_h += 8.0

            if not children:
                cw, ch = float(node.get("minWidth", 180.0)), float(node.get("minHeight", 80.0))
            elif ntype == "row":
                cw = sum(c["_w"] for c in children) + gap * max(0, len(children) - 1)
                ch = max(c["_h"] for c in children)
            elif ntype == "column":
                cw = max(c["_w"] for c in children)
                ch = sum(c["_h"] for c in children) + gap * max(0, len(children) - 1)
            else:
                cols = max(1, int(node.get("cols") or math.ceil(math.sqrt(len(children)))))
                rows = [children[i:i + cols] for i in range(0, len(children), cols)]
                col_ws = [max((r[c]["_w"] for r in rows if c < len(r)), default=0.0) for c in range(cols)]
                row_hs = [max((c["_h"] for c in r), default=0.0) for r in rows]
                cw = sum(col_ws) + gap * max(0, cols - 1)
                ch = sum(row_hs) + gap * max(0, len(rows) - 1)
                node["_col_ws"] = col_ws
                node["_row_hs"] = row_hs

            title_w = estimate_text_size(str(node.get("title") or ""), 17, 1.25)[0] if node.get("title") else 0.0
            total_w = max(cw, title_w, float(node.get("minWidth", 0.0))) + 2 * pad
            total_h = ch + header_h + 2 * pad
            node.update({"_type": ntype, "_children": children, "_gap": gap, "_pad": pad, "_hdr_h": header_h, "_w": total_w, "_h": total_h})
            return node

        if ntype in ("illustration", "image"):
            w = float(node.get("width") or (180.0 if node.get("illustration") else 56.0))
            h = float(node.get("height") or (110.0 if node.get("illustration") else 56.0))
            cap_h = 0.0
            if node.get("caption"):
                _, ch = estimate_text_size(str(node["caption"]), 13, 1.25)
                cap_h = ch + 8.0
            node.update({"_type": "image", "_w": w, "_h": h + cap_h, "_img_h": h})
            return node

        # Leaf card / pill
        ctitle = str(node.get("title") or node.get("label") or "")
        csub = str(node.get("subtitle") or node.get("desc") or "")
        has_illus = bool(node.get("illustration"))
        has_icon = bool(node.get("icon") or node.get("svg"))
        max_w = float(node.get("maxWidth") or (340.0 if not has_illus else 340.0))
        min_w = float(node.get("minWidth") or (252.0 if csub else 160.0))
        pad_x = 16.0
        chrome_w = (56.0 if has_icon and not has_illus else 0.0) + 2 * pad_x
        tw_raw, _ = estimate_text_size(ctitle, 15, 1.25)
        sw_raw, _ = estimate_text_size(csub, 12.5, 1.3) if csub else (0.0, 0.0)
        w = max(min_w, min(max_w, max(tw_raw, sw_raw) + chrome_w))
        text_w = w - chrome_w
        wt, _, th = wrap_text_to_width(ctitle, text_w, 15, 1.25) if ctitle else ("", 0.0, 0.0)
        ws, _, sh = wrap_text_to_width(csub, text_w, 12.5, 1.3) if csub else ("", 0.0, 0.0)
        top_illus_h = 116.0 if has_illus else 0.0
        body_h = th + (6.0 + sh if ws else 0.0)
        h = max(54.0 if not has_icon else 68.0, 26.0 + top_illus_h + body_h)
        node.update({"_type": "card", "_w": w, "_h": h, "_wt": wt, "_th": th, "_ws": ws, "_sh": sh, "_text_w": text_w})
        return node

    def place(node: dict, x: float, y: float, forced_w: float = None, forced_h: float = None):
        w = forced_w if forced_w is not None else node["_w"]
        h = forced_h if forced_h is not None else node["_h"]
        nid = node.get("id") or _uid("fnode")
        node_boxes[nid] = (x, y, w, h)
        ntype = node["_type"]

        if ntype in ("row", "column", "grid"):
            pad = node["_pad"]
            gap = node["_gap"]
            if node.get("color") or node.get("title"):
                pal = _palette(node.get("color") or "slate")
                elements.append({
                    "type": "rectangle", "id": nid,
                    "x": round(x, 1), "y": round(y, 1), "width": round(w, 1), "height": round(h, 1),
                    "backgroundColor": pal["bg"], "strokeColor": pal["stroke"],
                    "fillStyle": "solid", "strokeWidth": 1.8, "roughness": 0, "roundness": {"type": 3, "value": 10},
                })
            cy = y + pad
            if node.get("title"):
                t = str(node["title"])
                _, th = estimate_text_size(t, 17, 1.25)
                elements.append({
                    "type": "text", "id": _uid("fgt"),
                    "x": round(x + pad, 1), "y": round(cy, 1), "width": round(w - 2 * pad, 1), "height": round(th, 1),
                    "text": t, "originalText": t, "fontSize": 17, "fontFamily": 3, "strokeColor": "#1e293b", "autoResize": True,
                })
                cy += th + 6.0
            if node.get("subtitle"):
                s = str(node["subtitle"])
                _, sh = estimate_text_size(s, 13, 1.3)
                elements.append({
                    "type": "text", "id": _uid("fgs"),
                    "x": round(x + pad, 1), "y": round(cy, 1), "width": round(w - 2 * pad, 1), "height": round(sh, 1),
                    "text": s, "originalText": s, "fontSize": 13, "fontFamily": 2, "strokeColor": "#475569", "autoResize": True,
                })
                cy += sh + 10.0
            elif node.get("title"):
                cy += 8.0

            cx = x + pad
            if ntype == "row":
                row_inner_h = h - (cy - y) - pad
                for child in node["_children"]:
                    ch_h = row_inner_h if child["_type"] in ("column", "grid", "row") and (child.get("color") or child.get("title")) else None
                    place(child, cx, cy, forced_h=ch_h)
                    cx += child["_w"] + gap
            elif ntype == "column":
                stretch = node.get("align", "stretch") == "stretch"
                inner_w = w - 2 * pad
                children_list = node["_children"]
                used_h = sum(c["_h"] for c in children_list) + gap * max(0, len(children_list) - 1)
                avail_h = h - (cy - y) - pad
                extra_gap = 0.0
                if forced_h is not None and avail_h > used_h + 12.0 and len(children_list) > 0:
                    extra_gap = (avail_h - used_h) / (len(children_list) + 1)
                    cy += extra_gap
                for child in children_list:
                    cw = inner_w if (stretch and child["_type"] in ("card", "row", "column", "grid")) else child["_w"]
                    ox = cx if cw == inner_w else cx + (inner_w - cw) / 2.0
                    place(child, ox, cy, forced_w=cw if stretch else None)
                    cy += child["_h"] + gap + extra_gap
            else:
                col_ws = list(node["_col_ws"])
                row_hs = node["_row_hs"]
                cols = len(col_ws)
                inner_w = w - 2 * pad
                used_w = sum(col_ws) + gap * max(0, cols - 1)
                if cols > 0 and inner_w > used_w + 1.0:
                    extra = (inner_w - used_w) / cols
                    col_ws = [cw + extra for cw in col_ws]
                for idx, child in enumerate(node["_children"]):
                    r, c = divmod(idx, cols)
                    gx = x + pad + sum(col_ws[:c]) + c * gap
                    gy = cy + sum(row_hs[:r]) + r * gap
                    place(child, gx, gy, forced_w=col_ws[c])
            return

        if ntype == "image":
            elements.append(_make_image_el(node, x, y))
            if node.get("caption"):
                cap = str(node["caption"])
                _, ch = estimate_text_size(cap, 13, 1.25)
                elements.append({
                    "type": "text", "id": _uid("fic"),
                    "x": round(x, 1), "y": round(y + node["_img_h"] + 6.0, 1),
                    "width": round(w, 1), "height": round(ch, 1),
                    "text": cap, "originalText": cap, "fontSize": 13, "fontFamily": 2,
                    "strokeColor": "#475569", "textAlign": "center", "autoResize": True,
                })
            return

        # Leaf card
        leaf_boxes[nid] = (x, y, w, h)
        pal = _palette(node.get("color") or "slate")
        elements.append({
            "type": "rectangle", "id": nid,
            "x": round(x, 1), "y": round(y, 1), "width": round(w, 1), "height": round(h, 1),
            "backgroundColor": pal["bg"], "strokeColor": pal["stroke"],
            "fillStyle": "solid", "strokeWidth": 1.6, "roughness": 0, "roundness": {"type": 3, "value": 10},
        })
        cur_ty = y + 13.0
        if node.get("illustration"):
            iw = float(node.get("width") or 180.0)
            elements.append(_make_image_el(node, x + (w - iw) / 2.0, cur_ty))
            cur_ty += float(node.get("height") or 110.0) + 10.0
        has_icon = bool((node.get("icon") or node.get("svg")) and not node.get("illustration"))
        if has_icon:
            elements.append(_make_image_el(node, x + 16.0, y + (h - 42.0) / 2.0, size=42))
        tx = x + (70.0 if has_icon else 18.0)
        tw = w - (86.0 if has_icon else 36.0)
        t_align = "center" if node.get("illustration") else "left"
        if node["_wt"]:
            ty_top = cur_ty if (node["_ws"] or node.get("illustration")) else y + (h - node["_th"]) / 2.0
            elements.append({
                "type": "text", "id": _uid("fct"),
                "x": round(tx, 1), "y": round(ty_top, 1), "width": round(tw, 1), "height": round(node["_th"], 1),
                "text": node["_wt"], "originalText": node["_wt"],
                "fontSize": 15, "fontFamily": 3, "strokeColor": "#1e293b", "textAlign": t_align, "autoResize": True,
            })
            cur_ty = ty_top + node["_th"] + 6.0
        if node["_ws"]:
            elements.append({
                "type": "text", "id": _uid("fcs"),
                "x": round(tx, 1), "y": round(cur_ty, 1), "width": round(tw, 1), "height": round(node["_sh"], 1),
                "text": node["_ws"], "originalText": node["_ws"],
                "fontSize": 12.5, "fontFamily": 2, "strokeColor": "#475569", "textAlign": t_align, "autoResize": True,
            })

    measured = measure(root)
    place(measured, start_x, cur_y)

    route_bottom_y = max((b[1] + b[3] for b in node_boxes.values()), default=600.0) + 28.0
    for conn in (spec.get("connections") or []):
        fid = conn.get("from")
        tid = conn.get("to")
        fbox = node_boxes.get(fid)
        tbox = node_boxes.get(tid)
        if fbox and tbox:
            obs = [b for k, b in leaf_boxes.items() if k not in (fid, tid)]
            elements.extend(_route_connection(
                fbox, tbox,
                label=str(conn.get("label") or ""),
                color=str(conn.get("color") or "#495057"),
                dashed=bool(conn.get("dashed")),
                obstacles=obs,
                route_bottom_y=route_bottom_y,
            ))

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def compile_graph_diagram(spec: dict) -> list:
    """Sugiyama-style layered topological auto-layout for arbitrary directed graphs."""
    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or spec.get("connections") or []
    direction = (spec.get("direction") or "LR").upper()
    elements = []
    start_x, start_y = 60.0, 40.0
    cur_y = start_y

    if spec.get("title"):
        t = str(spec["title"])
        tw, th = estimate_text_size(t, 28, 1.25)
        elements.append({
            "type": "text", "id": _uid("gtitle"),
            "x": start_x, "y": cur_y, "width": round(tw, 1), "height": round(th, 1),
            "text": t, "originalText": t, "fontSize": 28, "fontFamily": 3, "strokeColor": "#1e293b", "autoResize": True,
        })
        cur_y += th + 24.0

    by_id = {}
    adj = {}
    indeg = {}
    for idx, n in enumerate(nodes):
        nid = str(n.get("id") or f"n{idx}")
        by_id[nid] = dict(n, id=nid)
        adj[nid] = []
        indeg[nid] = 0
    for e in edges:
        u, v = str(e.get("from") or ""), str(e.get("to") or "")
        if u in by_id and v in by_id and u != v:
            adj[u].append(v)
            indeg[v] += 1

    # Longest-path topological rank assignment (cycle-safe)
    rank = {nid: 0 for nid in by_id}
    queue = [nid for nid, d in indeg.items() if d == 0] or list(by_id.keys())[:1]
    seen_edges = 0
    while queue and seen_edges < len(edges) * 3 + 20:
        u = queue.pop(0)
        for v in adj.get(u, []):
            seen_edges += 1
            if rank[v] < rank[u] + 1 and rank[u] + 1 < len(by_id):
                rank[v] = rank[u] + 1
                queue.append(v)

    layers = {}
    for nid, r in rank.items():
        layers.setdefault(r, []).append(by_id[nid])

    # Measure nodes
    node_meta = {}
    for nid, n in by_id.items():
        nt = str(n.get("title") or n.get("label") or nid)
        ns = str(n.get("subtitle") or "")
        has_icon = bool(n.get("icon") or n.get("svg"))
        chrome_w = 72.0 if has_icon else 32.0
        w = max(175.0, min(255.0, max(estimate_text_size(nt, 15, 1.25)[0], estimate_text_size(ns, 12.5, 1.3)[0] if ns else 0.0) + chrome_w))
        wt, _, th = wrap_text_to_width(nt, w - chrome_w, 15, 1.25)
        ws, _, sh = wrap_text_to_width(ns, w - chrome_w, 12.5, 1.3) if ns else ("", 0.0, 0.0)
        h = max(64.0, 26.0 + th + (6.0 + sh if ws else 0.0))
        node_meta[nid] = (w, h, wt, th, ws, sh, has_icon)

    boxes = {}
    gap_main, gap_cross = 90.0, 34.0
    ordered_ranks = sorted(layers.keys())
    if direction == "LR":
        max_col_h = max(sum(node_meta[n["id"]][1] for n in layers[r]) + gap_cross * max(0, len(layers[r]) - 1) for r in ordered_ranks) if ordered_ranks else 0.0
        cx = start_x
        for r in ordered_ranks:
            col = layers[r]
            col_w = max(node_meta[n["id"]][0] for n in col)
            col_h = sum(node_meta[n["id"]][1] for n in col) + gap_cross * max(0, len(col) - 1)
            cy = cur_y + (max_col_h - col_h) / 2.0
            for n in col:
                w, h = node_meta[n["id"]][:2]
                boxes[n["id"]] = (cx + (col_w - w) / 2.0, cy, w, h)
                cy += h + gap_cross
            cx += col_w + gap_main
    else:
        max_row_w = max(sum(node_meta[n["id"]][0] for n in layers[r]) + gap_cross * max(0, len(layers[r]) - 1) for r in ordered_ranks) if ordered_ranks else 0.0
        cy = cur_y
        for r in ordered_ranks:
            row = layers[r]
            row_h = max(node_meta[n["id"]][1] for n in row)
            row_w = sum(node_meta[n["id"]][0] for n in row) + gap_cross * max(0, len(row) - 1)
            cx = start_x + (max_row_w - row_w) / 2.0
            for n in row:
                w, h = node_meta[n["id"]][:2]
                boxes[n["id"]] = (cx, cy + (row_h - h) / 2.0, w, h)
                cx += w + gap_cross
            cy += row_h + gap_main

    for idx, n in enumerate(nodes):
        nid = str(n.get("id") or f"n{idx}")
        x, y, w, h = boxes[nid]
        _, _, wt, th, ws, sh, has_icon = node_meta[nid]
        pal = _palette(n.get("color") or rank.get(nid, idx))
        shape = n.get("shape") or "rectangle"
        elements.append({
            "type": shape if shape in ("rectangle", "ellipse", "diamond") else "rectangle",
            "id": nid, "x": round(x, 1), "y": round(y, 1), "width": round(w, 1), "height": round(h, 1),
            "backgroundColor": pal["bg"], "strokeColor": pal["stroke"],
            "fillStyle": "solid", "strokeWidth": 1.6, "roughness": 0, "roundness": {"type": 3, "value": 10},
        })
        if has_icon:
            elements.append(_make_image_el(n, x + 12.0, y + (h - 40.0) / 2.0, size=40))
        tx = x + (60.0 if has_icon else 16.0)
        tw = w - (76.0 if has_icon else 32.0)
        ty = y + (13.0 if ws else (h - th) / 2.0)
        elements.append({
            "type": "text", "id": _uid("gnt"),
            "x": round(tx, 1), "y": round(ty, 1), "width": round(tw, 1), "height": round(th, 1),
            "text": wt, "originalText": wt, "fontSize": 15, "fontFamily": 3, "strokeColor": "#1e293b", "autoResize": True,
        })
        if ws:
            elements.append({
                "type": "text", "id": _uid("gns"),
                "x": round(tx, 1), "y": round(ty + th + 6.0, 1), "width": round(tw, 1), "height": round(sh, 1),
                "text": ws, "originalText": ws, "fontSize": 12.5, "fontFamily": 2, "strokeColor": "#475569", "autoResize": True,
            })

    for e in edges:
        fb = boxes.get(str(e.get("from") or ""))
        tb = boxes.get(str(e.get("to") or ""))
        if fb and tb:
            elements.extend(_route_connection(
                fb, tb,
                label=str(e.get("label") or ""),
                color=str(e.get("color") or "#495057"),
                dashed=bool(e.get("dashed")),
            ))

    if spec.get("annotations"):
        elements.extend(_compile_annotations(spec["annotations"], elements))
    return elements


def _design_metrics(elements: list) -> dict:
    """Computable visual-design signals so text-only AIs can self-critique without vision.

    These never flip `layoutReport.ok`; they are design advice ("designWarnings").
    """
    live = [el for el in elements if isinstance(el, dict) and not el.get("isDeleted")]
    texts = [el for el in live if el.get("type") == "text"]
    contained = [t for t in texts if t.get("containerId")]
    boxes = [
        el for el in live
        if el.get("type") in ("rectangle", "ellipse", "diamond")
        and float(el.get("width") or 0) * float(el.get("height") or 0) >= 900.0  # ignore small dot markers
        and not str(el.get("id", "")).startswith(("fclbg_", "pill_"))
    ]
    areas = sorted(float(b.get("width") or 0) * float(b.get("height") or 0) for b in boxes)

    def _covers(outer: dict, inner: dict) -> bool:
        ox, oy = float(outer.get("x") or 0), float(outer.get("y") or 0)
        ow, oh = float(outer.get("width") or 0), float(outer.get("height") or 0)
        ix, iy = float(inner.get("x") or 0), float(inner.get("y") or 0)
        iw, ih = float(inner.get("width") or 0), float(inner.get("height") or 0)
        return ow * oh > iw * ih and ox <= ix and oy <= iy and ox + ow >= ix + iw and oy + oh >= iy + ih

    nested = sum(1 for b in boxes if any(o is not b and _covers(o, b) for o in boxes))

    # Card-wall detection: many rectangles sharing (almost) the same size
    rects = [b for b in boxes if b.get("type") == "rectangle"]
    biggest_same = 0
    for r in rects:
        rw, rh = float(r.get("width") or 0), float(r.get("height") or 0)
        same = sum(
            1 for o in rects
            if abs(float(o.get("width") or 0) - rw) <= rw * 0.08 and abs(float(o.get("height") or 0) - rh) <= rh * 0.08
        )
        biggest_same = max(biggest_same, same)

    hero_ratio = round(areas[-1] / areas[len(areas) // 2], 2) if len(areas) >= 3 else None
    font_sizes = sorted({round(float(t.get("fontSize") or 20)) for t in texts}, reverse=True)
    labeled_arrows = sum(1 for t in contained if any(
        a.get("id") == t.get("containerId") and a.get("type") == "arrow" for a in live
    ))
    container_ratio = round(len(contained) / len(texts), 2) if texts else 0.0

    advice = []
    if len(texts) >= 8 and container_ratio > 0.5:
        advice.append(f"装框文字占比 {int(container_ratio * 100)}%（建议 <35%）：标题/说明/标签改为不带框的自由文字，只给焦点元素加框")
    if biggest_same >= 5:
        advice.append(f"检测到 {biggest_same} 个同尺寸矩形（卡片墙）：按重要性拉开尺寸，或改用线条/圆点/时间线等结构")
    if hero_ratio is not None and len(areas) >= 4 and hero_ratio < 2.0:
        advice.append(f"缺少视觉主角（最大形状仅为中位数的 {hero_ratio} 倍，建议 ≥2.5）：放大最关键的 1 个元素并给它更多留白")
    if nested >= 3:
        advice.append(f"{nested} 个形状被套在其它形状里（框套框）：去掉外层分组框，用留白或一条细分隔线代替")
    if font_sizes and len(font_sizes) < 3 and len(texts) >= 6:
        advice.append(f"字号层级只有 {len(font_sizes)} 级：至少区分 标题/小节/正文 三级（如 36/20/15）")
    if labeled_arrows >= 4:
        advice.append(f"{labeled_arrows} 条箭头带标签：方向已由布局表达时去掉标签，只保留 1-2 条关键标签")
    if len(live) > 70:
        advice.append(f"元素数 {len(live)} 偏多：考虑删减或拆成多张画布")

    return {
        "containerTextRatio": container_ratio,
        "heroRatio": hero_ratio,
        "sameSizeRects": biggest_same,
        "nestedShapes": nested,
        "fontSizeLevels": font_sizes,
        "labeledArrows": labeled_arrows,
        "designWarnings": advice,
    }


def lint_scene_layout(elements: list) -> dict:
    """Return spatial quality diagnostics (overlaps, unresolved images, aspect ratio) for AI self-inspection."""
    if not isinstance(elements, list) or not elements:
        return {"ok": True, "warnings": [], "stats": {"elementCount": 0, "overlapCount": 0}}

    shapes = []
    warnings = []
    min_x, min_y, max_x, max_y = float("inf"), float("inf"), float("-inf"), float("-inf")
    for el in elements:
        if not isinstance(el, dict) or el.get("isDeleted"):
            continue
        x, y = float(el.get("x", 0.0)), float(el.get("y", 0.0))
        w, h = float(el.get("width", 0.0)), float(el.get("height", 0.0))
        min_x, min_y = min(min_x, x), min(min_y, y)
        max_x, max_y = max(max_x, x + w), max(max_y, y + h)
        if el.get("type") == "image" and not el.get("fileId"):
            warnings.append(f"图片元素 {el.get('id')} 缺少 fileId（可能图标名未匹配）")
        if el.get("type") in ("rectangle", "ellipse", "diamond", "image") and w > 0 and h > 0:
            eid = el.get("id", "?")
            if eid.startswith("fclbg_"):
                continue
            shapes.append((eid, x, y, x + w, y + h, w * h))

    overlaps = []
    for i in range(len(shapes)):
        id1, x1a, y1a, x1b, y1b, area1 = shapes[i]
        for j in range(i + 1, len(shapes)):
            id2, x2a, y2a, x2b, y2b, area2 = shapes[j]
            ix = max(0.0, min(x1b, x2b) - max(x1a, x2a))
            iy = max(0.0, min(y1b, y2b) - max(y1a, y2a))
            inter = ix * iy
            if inter <= 4.0:
                continue
            # Ignore intentional annotation author pill overlapping its sticky note
            if (id1.startswith("pill_") and id2.startswith("note_")) or (id2.startswith("pill_") and id1.startswith("note_")):
                continue
            smaller = min(area1, area2)
            # Ignore intentional parent-child container nesting (>= 85% inside larger box)
            if inter / max(smaller, 1.0) >= 0.85:
                continue
            overlaps.append({"a": id1, "b": id2, "area": round(inter, 1)})

    if overlaps:
        warnings.append(f"检测到 {len(overlaps)} 处非容器元素重叠: {overlaps[:5]}")

    total_w = max(1.0, max_x - min_x) if min_x < float("inf") else 0.0
    total_h = max(1.0, max_y - min_y) if min_y < float("inf") else 0.0
    ratio = round(total_w / total_h, 2) if total_h else 1.0
    if total_w > 0 and (ratio > 7.5 or ratio < 0.25):
        warnings.append(f"画布宽高比失衡 ({ratio})，建议调整行列分布")

    design = _design_metrics(elements)

    return {
        "ok": len(warnings) == 0,
        "warnings": warnings,
        "design": design,
        "stats": {
            "elementCount": len(elements),
            "width": round(total_w, 1),
            "height": round(total_h, 1),
            "aspectRatio": ratio,
            "overlapCount": len(overlaps),
        },
    }


def compile_diagram(diagram: dict) -> list:
    """Dispatch high-level diagram specs (`flex`, `graph`, `timeline`, `architecture`, `mindmap`, `comparison`, `hero`)."""
    if not isinstance(diagram, dict):
        raise ValueError("diagram 必须是对象")
    kind = (diagram.get("type") or "timeline").strip().lower()
    if kind in ("flex", "layout"):
        return compile_flex_layout(diagram)
    if kind in ("graph", "flowchart"):
        return compile_graph_diagram(diagram)
    if kind == "timeline":
        els = compile_timeline_diagram(diagram)
        if diagram.get("annotations"):
            els.extend(_compile_annotations(diagram["annotations"], els))
        return els
    if kind == "architecture":
        return compile_architecture_diagram(diagram)
    if kind == "mindmap":
        return compile_mindmap_diagram(diagram)
    if kind == "comparison":
        return compile_comparison_diagram(diagram)
    if kind == "hero":
        return compile_hero_diagram(diagram)
    raise ValueError(f"不支持的 diagram 类型: {kind}")

