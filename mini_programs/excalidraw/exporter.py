"""Excalidraw scene to SVG renderer and exporter.

Zero-dependency standard library implementation to export entire boards
or selected element subsets into clean, high-fidelity SVG images.
"""
import html
import math
import os
import uuid

FONT_FAMILY_MAP = {
    1: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, "Virgil", sans-serif',
    2: '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", Helvetica, Arial, sans-serif',
    3: '"Cascadia Code", "Fira Code", Consolas, Monaco, monospace',
}

DEFAULT_FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, sans-serif'


def _get_bounding_box(elements):
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    has_valid = False
    for el in elements:
        if el.get("isDeleted"):
            continue
        x = float(el.get("x", 0))
        y = float(el.get("y", 0))
        w = float(el.get("width", 0))
        h = float(el.get("height", 0))

        if el.get("type") in ("arrow", "line"):
            points = el.get("points") or [[0, 0], [w, h]]
            for px, py in points:
                pt_x = x + px
                pt_y = y + py
                min_x = min(min_x, pt_x)
                min_y = min(min_y, pt_y)
                max_x = max(max_x, pt_x)
                max_y = max(max_y, pt_y)
            has_valid = True
            continue

        min_x = min(min_x, x)
        min_y = min(min_y, y)
        max_x = max(max_x, x + max(w, 10))
        max_y = max(max_y, y + max(h, 10))
        has_valid = True

    if not has_valid:
        return 0, 0, 400, 200

    return min_x, min_y, max_x, max_y


def _dash_style(style, stroke_width):
    sw = max(stroke_width, 1)
    if style == "dashed":
        return f'{sw * 4} {sw * 3}'
    elif style == "dotted":
        return f'{sw} {sw * 2}'
    return ""


def _render_arrowhead(x, y, angle_rad, size=10, color="#1e1e1e"):
    # Render crisp filled arrowhead polygon
    # angle_rad is direction pointing forward
    p1_x = x
    p1_y = y
    angle_offset = math.pi / 6  # 30 deg
    p2_x = x - size * math.cos(angle_rad - angle_offset)
    p2_y = y - size * math.sin(angle_rad - angle_offset)
    p3_x = x - size * math.cos(angle_rad + angle_offset)
    p3_y = y - size * math.sin(angle_rad + angle_offset)
    return f'<polygon points="{p1_x:.1f},{p1_y:.1f} {p2_x:.1f},{p2_y:.1f} {p3_x:.1f},{p3_y:.1f}" fill="{color}" stroke="none"/>'


def elements_to_svg(elements, app_state=None, element_ids=None, padding=32, theme="light", files=None) -> str:
    """Render Excalidraw elements to an SVG string."""
    app_state = app_state or {}
    files = files or {}
    all_elements = [el for el in elements if not el.get("isDeleted")]
    by_id = {el.get("id"): el for el in all_elements if el.get("id")}

    # Filter if element_ids specified
    if element_ids:
        selected_set = set(element_ids)
        # Also include bound text elements or container shapes
        expanded_set = set(selected_set)
        for eid in selected_set:
            el = by_id.get(eid)
            if not el:
                continue
            for bound in el.get("boundElements") or []:
                if bound.get("id"):
                    expanded_set.add(bound["id"])
            if el.get("containerId"):
                expanded_set.add(el["containerId"])
        target_elements = [el for el in all_elements if el.get("id") in expanded_set]
    else:
        target_elements = all_elements

    if not target_elements:
        target_elements = []

    min_x, min_y, max_x, max_y = _get_bounding_box(target_elements)

    svg_width = int(math.ceil(max_x - min_x + padding * 2))
    svg_height = int(math.ceil(max_y - min_y + padding * 2))
    offset_x = min_x - padding
    offset_y = min_y - padding

    bg_color = app_state.get("viewBackgroundColor")
    if not bg_color or bg_color == "transparent":
        bg_color = "#ffffff" if theme == "light" else "#121212"

    svg_parts = []
    svg_parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{svg_width}" height="{svg_height}" '
        f'viewBox="0 0 {svg_width} {svg_height}">'
    )
    svg_parts.append('<defs>')
    svg_parts.append('</defs>')

    # Background rect
    svg_parts.append(f'<rect width="100%" height="100%" fill="{bg_color}"/>')

    # Global styles
    svg_parts.append(
        '<style>'
        f'text {{ font-family: {DEFAULT_FONT}; user-select: none; }}'
        '</style>'
    )

    # Separate containers vs text to ensure text is on top if needed,
    # but respecting document order (z-index)
    for el in target_elements:
        el_type = el.get("type")
        x = float(el.get("x", 0)) - offset_x
        y = float(el.get("y", 0)) - offset_y
        w = float(el.get("width", 0))
        h = float(el.get("height", 0))
        stroke = el.get("strokeColor") or "#1e1e1e"
        stroke_w = float(el.get("strokeWidth", 2))
        stroke_style = el.get("strokeStyle", "solid")
        fill = el.get("backgroundColor") or "transparent"
        opacity = float(el.get("opacity", 100)) / 100.0

        dash = _dash_style(stroke_style, stroke_w)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ''
        opacity_attr = f' opacity="{opacity:.2f}"' if opacity < 1.0 else ''

        if el_type == "rectangle":
            rx = 0
            r = el.get("roundness")
            if r:
                rx = r.get("value", 10) if isinstance(r, dict) else 10
            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="{rx}" ry="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{stroke_w}"'
                f'{dash_attr}{opacity_attr}/>'
            )

        elif el_type == "ellipse":
            cx = x + w / 2.0
            cy = y + h / 2.0
            rx = w / 2.0
            ry = h / 2.0
            svg_parts.append(
                f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{stroke_w}"'
                f'{dash_attr}{opacity_attr}/>'
            )

        elif el_type == "diamond":
            p1 = f"{x + w/2:.1f},{y:.1f}"
            p2 = f"{x + w:.1f},{y + h/2:.1f}"
            p3 = f"{x + w/2:.1f},{y + h:.1f}"
            p4 = f"{x:.1f},{y + h/2:.1f}"
            svg_parts.append(
                f'<polygon points="{p1} {p2} {p3} {p4}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{stroke_w}"'
                f'{dash_attr}{opacity_attr}/>'
            )

        elif el_type in ("embeddable", "iframe"):
            link_label = html.escape(str(el.get("link") or "Embedded HTML Widget"))
            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="12" ry="12" fill="#f8f9fa" stroke="#adb5bd" stroke-width="1.5" stroke-dasharray="6 4"{opacity_attr}/>'
            )
            svg_parts.append(
                f'<text x="{x + w / 2:.1f}" y="{y + h / 2 - 4:.1f}" font-size="14" font-weight="600" '
                f'fill="#495057" text-anchor="middle">交互网页微件 (请在白板内查看)</text>'
            )
            svg_parts.append(
                f'<text x="{x + w / 2:.1f}" y="{y + h / 2 + 18:.1f}" font-size="11" '
                f'fill="#868e96" text-anchor="middle">{link_label[:48]}</text>'
            )

        elif el_type == "image":
            file_id = el.get("fileId")
            file_info = files.get(file_id) if isinstance(files, dict) and file_id else None
            data_url = file_info.get("dataURL") if isinstance(file_info, dict) else None
            if data_url:
                safe_href = html.escape(data_url, quote=True)
                svg_parts.append(
                    f'<image href="{safe_href}" x="{x:.1f}" y="{y:.1f}" '
                    f'width="{w:.1f}" height="{h:.1f}" preserveAspectRatio="xMidYMid meet"{opacity_attr}/>'
                )

        elif el_type in ("arrow", "line"):
            points = el.get("points") or [[0, 0], [w, h]]
            abs_points = [(x + px, y + py) for px, py in points]
            if el.get("roundness") and len(abs_points) >= 3:
                # Smooth quadratic Bezier curve through midpoints
                d_parts = [f"M {abs_points[0][0]:.1f} {abs_points[0][1]:.1f}"]
                for i in range(1, len(abs_points) - 1):
                    mid_x = (abs_points[i][0] + abs_points[i + 1][0]) / 2.0
                    mid_y = (abs_points[i][1] + abs_points[i + 1][1]) / 2.0
                    d_parts.append(f"Q {abs_points[i][0]:.1f} {abs_points[i][1]:.1f} {mid_x:.1f} {mid_y:.1f}")
                d_parts.append(f"L {abs_points[-1][0]:.1f} {abs_points[-1][1]:.1f}")
                path_d = " ".join(d_parts)
                svg_parts.append(
                    f'<path d="{path_d}" fill="none" stroke="{stroke}" '
                    f'stroke-width="{stroke_w}" stroke-linecap="round" stroke-linejoin="round"'
                    f'{dash_attr}{opacity_attr}/>'
                )
            else:
                pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in abs_points)
                svg_parts.append(
                    f'<polyline points="{pts_str}" fill="none" stroke="{stroke}" '
                    f'stroke-width="{stroke_w}" stroke-linecap="round" stroke-linejoin="round"'
                    f'{dash_attr}{opacity_attr}/>'
                )

            # Arrowheads
            if el_type == "arrow" and len(abs_points) >= 2:
                end_arrow = el.get("endArrowhead")
                if end_arrow in ("arrow", "triangle") or end_arrow is None:
                    p_last = abs_points[-1]
                    p_prev = abs_points[-2]
                    dx = p_last[0] - p_prev[0]
                    dy = p_last[1] - p_prev[1]
                    angle = math.atan2(dy, dx)
                    svg_parts.append(_render_arrowhead(p_last[0], p_last[1], angle, size=12, color=stroke))

                start_arrow = el.get("startArrowhead")
                if start_arrow in ("arrow", "triangle"):
                    p_first = abs_points[0]
                    p_next = abs_points[1]
                    dx = p_first[0] - p_next[0]
                    dy = p_first[1] - p_next[1]
                    angle = math.atan2(dy, dx)
                    svg_parts.append(_render_arrowhead(p_first[0], p_first[1], angle, size=12, color=stroke))

        elif el_type == "text":
            raw_text = el.get("text", "") or el.get("originalText", "")
            if not raw_text:
                continue

            font_size = float(el.get("fontSize", 20))
            font_fam_code = el.get("fontFamily", 1)
            font_family = FONT_FAMILY_MAP.get(font_fam_code, DEFAULT_FONT)
            line_height = float(el.get("lineHeight", 1.25))
            text_align = el.get("textAlign", "left")
            vert_align = el.get("verticalAlign", "top")
            container_id = el.get("containerId")

            lines = raw_text.split("\n")
            line_step = font_size * line_height
            total_text_h = len(lines) * line_step

            # If inside container, adjust anchor
            target_container = by_id.get(container_id) if container_id else None
            if target_container:
                cx = float(target_container.get("x", 0)) - offset_x
                cy = float(target_container.get("y", 0)) - offset_y
                cw = float(target_container.get("width", 0))
                ch = float(target_container.get("height", 0))
                anchor_x = cx + cw / 2.0
                anchor = "middle"
                # Center vertically
                start_y = cy + (ch - total_text_h) / 2.0 + font_size * 0.85
            else:
                if text_align == "center":
                    anchor_x = x + w / 2.0
                    anchor = "middle"
                elif text_align == "right":
                    anchor_x = x + w
                    anchor = "end"
                else:
                    anchor_x = x
                    anchor = "start"

                if vert_align == "middle":
                    start_y = y + (h - total_text_h) / 2.0 + font_size * 0.85
                elif vert_align == "bottom":
                    start_y = y + h - total_text_h + font_size * 0.85
                else:
                    start_y = y + font_size * 0.85

            for i, line_content in enumerate(lines):
                cur_y = start_y + i * line_step
                escaped = html.escape(line_content)
                svg_parts.append(
                    f'<text x="{anchor_x:.1f}" y="{cur_y:.1f}" font-size="{font_size:.1f}" '
                    f'font-family=\'{font_family}\' fill="{stroke}" '
                    f'text-anchor="{anchor}"{opacity_attr}>{escaped}</text>'
                )

    svg_parts.append('</svg>')
    return "\n".join(svg_parts)


def export_board_to_svg_file(board_data: dict, output_dir: str, element_ids=None, theme="light") -> tuple[str, str, int, int]:
    """Export a board dict to an SVG file on disk.

    Returns:
        (file_path, filename, width, height)
    """
    os.makedirs(output_dir, exist_ok=True)
    elements = board_data.get("elements", [])
    app_state = board_data.get("appState", {})
    files = board_data.get("files", {})

    svg_content = elements_to_svg(
        elements=elements,
        app_state=app_state,
        element_ids=element_ids,
        theme=theme,
        files=files,
    )

    fname = f"export_{uuid.uuid4().hex[:12]}.svg"
    out_path = os.path.join(output_dir, fname)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg_content)

    # Extract width and height from svg tag
    import re
    m_w = re.search(r'width="(\d+)"', svg_content)
    m_h = re.search(r'height="(\d+)"', svg_content)
    width = int(m_w.group(1)) if m_w else 800
    height = int(m_h.group(1)) if m_h else 600

    return out_path, fname, width, height

