#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为「工具小技巧」文章生成品牌化 SVG 卡片（纯标准库，无外部字体依赖，中文由客户端字体渲染）。"""

from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path
from typing import Any

FONT = "'LXGW WenKai TC','PingFang SC','Hiragino Sans GB','Microsoft YaHei','Noto Sans CJK SC',sans-serif"
MONO = "'JetBrains Mono','SFMono-Regular','Menlo','DejaVu Sans Mono',monospace"

CATEGORY_COLORS = {
    "电脑": ("#FF9FB5", "#FFE8EF", "#8A3F55"),
    "手机": ("#7FB5E8", "#EAF4FF", "#31557F"),
    "浏览器": ("#6BBFA8", "#E8F8F2", "#2D6B5B"),
    "AI": ("#A789E6", "#F1EBFF", "#5A408F"),
    "办公": ("#E0A45A", "#FFF4E2", "#7D511C"),
    "开发": ("#5E8DC4", "#EAF2FC", "#2E5580"),
    "隐私": ("#7C8A9C", "#EFF2F6", "#374454"),
    "生活": ("#E58FA5", "#FFF0F4", "#7C3D50"),
    "安全": ("#D9826E", "#FFF1EC", "#7A3E30"),
    "出行": ("#5FA8D3", "#ECF7FD", "#2E5E7A"),
    "健康": ("#5DAE8B", "#ECF9F2", "#2F6650"),
}


def esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def char_units(ch: str) -> float:
    if ord(ch) > 127:
        return 1.0
    if ch in "ilI1.,:;!|' ":
        return 0.36
    return 0.58


def wrap_text(text: str, max_units: float, max_lines: int) -> list[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return [""]
    lines: list[str] = []
    cur = ""
    width = 0.0
    i = 0
    while i < len(text):
        ch = text[i]
        cw = char_units(ch)
        if cur and width + cw > max_units:
            lines.append(cur)
            cur = ""
            width = 0.0
            if len(lines) >= max_lines:
                break
        cur += ch
        width += cw
        i += 1
    if i >= len(text) and cur:
        lines.append(cur)
    elif i < len(text) and lines:
        lines[-1] = lines[-1].rstrip("，。；、.,; ") + "…"
    if not lines:
        lines = [text[: max(1, int(max_units))]]
    return lines[:max_lines]


def text_lines(
    lines: list[str],
    x: float,
    y: float,
    *,
    size: float,
    line_height: float,
    fill: str,
    weight: int = 500,
    family: str = FONT,
    anchor: str = "start",
    letter_spacing: float = 0,
) -> str:
    attrs = (
        f'x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"'
    )
    if letter_spacing:
        attrs += f' letter-spacing="{letter_spacing}"'
    if len(lines) == 1:
        return f"<text {attrs}>{esc(lines[0])}</text>"
    tspans = "".join(
        f'<tspan x="{x:.1f}" dy="{0 if idx == 0 else line_height}">{esc(line)}</tspan>'
        for idx, line in enumerate(lines)
    )
    return f"<text {attrs}>{tspans}</text>"


def pill(
    x: float,
    y: float,
    label: str,
    *,
    fill: str,
    color: str,
    size: float = 16,
    height: float = 34,
    padding: float = 14,
    weight: int = 700,
    border: str | None = None,
) -> tuple[str, float]:
    units = sum(char_units(c) for c in label)
    width = max(46, units * size + padding * 2)
    stroke = f' stroke="{border}" stroke-width="1.4"' if border else ""
    svg = (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height}" rx="{height / 2:.1f}" '
        f'fill="{fill}"{stroke}/>'
        + f'<text x="{x + width / 2:.1f}" y="{y + height / 2 + size * 0.36:.1f}" text-anchor="middle" '
        f'font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{color}">{esc(label)}</text>'
    )
    return svg, width


def render_keycaps(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    keys = [str(k) for k in (visual.get("keys") or ["Ctrl", "C"])][:4]
    caption = str(visual.get("caption") or "")
    gap = 12
    sizes = [max(58, sum(char_units(c) for c in k) * 30 + 34) for k in keys]
    total = sum(sizes) + gap * (len(keys) - 1)
    max_w = w - 80
    scale = min(1.0, max_w / total) if total > 0 else 1.0
    kw = [s * scale for s in sizes]
    gap_s = gap * scale
    total_w = sum(kw) + gap_s * (len(keys) - 1)
    start_x = x0 + (w - total_w) / 2
    key_h = 86 * scale
    base_y = y0 + h * 0.44
    parts: list[str] = []
    # keyboard base
    parts.append(
        f'<rect x="{x0 + 38:.1f}" y="{base_y + key_h * 0.15:.1f}" width="{w - 76:.1f}" height="16" rx="8" fill="{accent}" opacity="0.18"/>'
    )
    cx = start_x
    for i, (key, kwid) in enumerate(zip(keys, kw)):
        if i > 0:
            parts.append(
                f'<text x="{cx - gap_s / 2:.1f}" y="{base_y + key_h * 0.62:.1f}" text-anchor="middle" '
                f'font-family="{FONT}" font-size="24" font-weight="700" fill="{dark}" opacity="0.55">+</text>'
            )
        # shadow
        parts.append(
            f'<rect x="{cx:.1f}" y="{base_y + 8:.1f}" width="{kwid:.1f}" height="{key_h:.1f}" rx="16" fill="{dark}" opacity="0.14"/>'
        )
        # key
        parts.append(
            f'<rect x="{cx:.1f}" y="{base_y:.1f}" width="{kwid:.1f}" height="{key_h:.1f}" rx="16" '
            f'fill="#FFFFFF" stroke="{accent}" stroke-width="2.4"/>'
        )
        parts.append(
            f'<text x="{cx + kwid / 2:.1f}" y="{base_y + key_h / 2 + 10:.1f}" text-anchor="middle" '
            f'font-family="{FONT}" font-size="{28 * scale:.1f}" font-weight="800" fill="{dark}">{esc(key)}</text>'
        )
        cx += kwid + gap_s
    if caption:
        parts.append(
            f'<text x="{x0 + w / 2:.1f}" y="{y0 + h - 54:.1f}" text-anchor="middle" '
            f'font-family="{FONT}" font-size="17" font-weight="600" fill="{dark}" opacity="0.7">{esc(caption)}</text>'
        )
    # decorative dots
    for i in range(3):
        parts.append(
            f'<circle cx="{x0 + 52 + i * 16:.1f}" cy="{y0 + 38:.1f}" r="4" fill="{accent}" opacity="{0.55 - i * 0.12:.2f}"/>'
        )
    return "".join(parts)


def render_window(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    layout = str(visual.get("layout") or "generic")
    labels = [str(x) for x in (visual.get("labels") or [])][:4]
    fx, fy, fw, fh = x0 + 28, y0 + 34, w - 56, h - 68
    parts: list[str] = [
        f'<rect x="{fx:.1f}" y="{fy:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="18" fill="#FFFFFF" stroke="{accent}" stroke-opacity="0.45" stroke-width="1.8"/>',
        f'<path d="M{fx:.1f} {fy + 38:.1f} H{fx + fw:.1f}" stroke="{accent}" stroke-opacity="0.25" stroke-width="1.5"/>',
        f'<circle cx="{fx + 22:.1f}" cy="{fy + 19:.1f}" r="5" fill="{accent}" opacity="0.8"/>',
        f'<circle cx="{fx + 40:.1f}" cy="{fy + 19:.1f}" r="5" fill="{accent}" opacity="0.5"/>',
        f'<circle cx="{fx + 58:.1f}" cy="{fy + 19:.1f}" r="5" fill="{accent}" opacity="0.3"/>',
    ]
    top = fy + 48
    if layout == "split":
        gap = 12
        pw = (fw - 36 - gap) / 2
        for i in range(2):
            px = fx + 18 + i * (pw + gap)
            parts.append(f'<rect x="{px:.1f}" y="{top:.1f}" width="{pw:.1f}" height="{fh - 68:.1f}" rx="12" fill="{tint}"/>')
            label = labels[i] if i < len(labels) else ("窗口 A" if i == 0 else "窗口 B")
            parts.append(f'<text x="{px + pw / 2:.1f}" y="{top + 34:.1f}" text-anchor="middle" font-family="{FONT}" font-size="17" font-weight="700" fill="{dark}">{esc(label)}</text>')
            for line in range(4):
                lw = pw * (0.68 if line % 2 == 0 else 0.5)
                parts.append(f'<rect x="{px + 14:.1f}" y="{top + 58 + line * 16:.1f}" width="{lw:.1f}" height="7" rx="3.5" fill="{accent}" opacity="{0.32 - line * 0.05:.2f}"/>')
    elif layout == "tabs":
        colors = [accent, "#6BBFA8", "#A789E6", "#E0A45A"]
        tx = fx + 20
        for i, label in enumerate(labels[:3]):
            pw = min(108, max(58, sum(char_units(c) for c in label) * 16 + 24))
            color = colors[i % len(colors)]
            parts.append(f'<rect x="{tx:.1f}" y="{top:.1f}" width="{pw:.1f}" height="28" rx="14" fill="{color}" opacity="{0.85 if i == 0 else 0.28}"/>')
            parts.append(f'<text x="{tx + pw / 2:.1f}" y="{top + 19:.1f}" text-anchor="middle" font-family="{FONT}" font-size="13" font-weight="700" fill="{("#FFFFFF" if i == 0 else dark)}">{esc(label)}</text>')
            tx += pw + 8
        parts.append(f'<rect x="{fx + 18:.1f}" y="{top + 40:.1f}" width="{fw - 36:.1f}" height="{fh - 88:.1f}" rx="12" fill="{tint}"/>')
        for line in range(5):
            parts.append(f'<rect x="{fx + 34:.1f}" y="{top + 58 + line * 20:.1f}" width="{fw * (0.72 if line % 2 == 0 else 0.54):.1f}" height="8" rx="4" fill="{accent}" opacity="{0.34 - line * 0.04:.2f}"/>')
    elif layout == "reader":
        parts.append(f'<circle cx="{fx + 62:.1f}" cy="{top + 46:.1f}" r="26" fill="{accent}" opacity="0.9"/>')
        parts.append(f'<path d="M{fx + 56:.1f} {top + 32:.1f} L{fx + 74:.1f} {top + 46:.1f} L{fx + 56:.1f} {top + 60:.1f} Z" fill="#FFFFFF"/>')
        for line in range(5):
            parts.append(f'<rect x="{fx + 110:.1f}" y="{top + 22 + line * 16:.1f}" width="{fw * (0.7 if line % 2 == 0 else 0.48):.1f}" height="7" rx="3.5" fill="{accent}" opacity="{0.32 - line * 0.045:.2f}"/>')
        if labels:
            parts.append(f'<rect x="{fx + 32:.1f}" y="{top + 102:.1f}" width="{fw - 64:.1f}" height="38" rx="19" fill="{tint}"/>')
            parts.append(f'<text x="{fx + fw / 2:.1f}" y="{top + 127:.1f}" text-anchor="middle" font-family="{FONT}" font-size="15" font-weight="700" fill="{dark}">{esc(" · ".join(labels[:2]))}</text>')
    elif layout == "security":
        rows = labels[:3] or ["强密码", "重复使用", "已泄露"]
        row_colors = ["#5DAE8B", "#E0A45A", "#D66B7F"]
        for i, row in enumerate(rows):
            ry = top + 10 + i * 52
            parts.append(f'<rect x="{fx + 22:.1f}" y="{ry:.1f}" width="{fw - 44:.1f}" height="38" rx="12" fill="{tint}"/>')
            parts.append(f'<circle cx="{fx + 46:.1f}" cy="{ry + 19:.1f}" r="9" fill="{row_colors[i % 3]}"/>')
            parts.append(f'<text x="{fx + 68:.1f}" y="{ry + 25:.1f}" font-family="{FONT}" font-size="15" font-weight="600" fill="{dark}">{esc(row)}</text>')
    elif layout == "print":
        px, py, pw, ph = fx + 90, top + 4, fw - 180, fh - 68
        parts.append(f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="10" fill="#FFFFFF" stroke="{accent}" stroke-opacity="0.45" stroke-width="1.5"/>')
        for line in range(6):
            parts.append(f'<rect x="{px + 18:.1f}" y="{py + 20 + line * 17:.1f}" width="{pw * (0.72 if line % 3 else 0.5):.1f}" height="6" rx="3" fill="{dark}" opacity="0.22"/>')
        if labels:
            parts.append(f'<text x="{fx + 28:.1f}" y="{top + 32:.1f}" font-family="{FONT}" font-size="14" font-weight="700" fill="{dark}">{esc(labels[0])}</text>')
            parts.append(f'<rect x="{fx + fw - 92:.1f}" y="{top + 10:.1f}" width="66" height="28" rx="14" fill="{accent}"/>')
            parts.append(f'<text x="{fx + fw - 59:.1f}" y="{top + 29:.1f}" text-anchor="middle" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">PDF</text>')
    else:
        for line in range(5):
            parts.append(f'<rect x="{fx + 24:.1f}" y="{top + 14 + line * 20:.1f}" width="{fw * (0.74 if line % 2 == 0 else 0.52):.1f}" height="8" rx="4" fill="{accent}" opacity="{0.34 - line * 0.04:.2f}"/>')
        if labels:
            parts.append(f'<text x="{fx + 24:.1f}" y="{fy + fh - 22:.1f}" font-family="{FONT}" font-size="15" font-weight="700" fill="{dark}">{esc(" · ".join(labels[:2]))}</text>')
    return "".join(parts)


def render_flow(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    labels = [str(x) for x in (visual.get("labels") or ["步骤一", "步骤二", "步骤三"])][:4]
    count = max(1, len(labels))
    spacing = min(104, (h - 72) / count)
    start_y = y0 + (h - spacing * count) / 2 + 12
    parts: list[str] = []
    for i, label in enumerate(labels):
        cy = start_y + i * spacing
        cx = x0 + 74
        if i < count - 1:
            parts.append(f'<path d="M{cx:.1f} {cy + 24:.1f} L{cx:.1f} {cy + spacing - 20:.1f}" stroke="{accent}" stroke-width="2" stroke-dasharray="4 5" opacity="0.55"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="23" fill="{accent}"/>')
        parts.append(f'<text x="{cx:.1f}" y="{cy + 7:.1f}" text-anchor="middle" font-family="{FONT}" font-size="20" font-weight="800" fill="#FFFFFF">{i + 1}</text>')
        box_x = cx + 42
        box_w = w - 148
        parts.append(f'<rect x="{box_x:.1f}" y="{cy - 25:.1f}" width="{box_w:.1f}" height="50" rx="14" fill="{tint}" stroke="{accent}" stroke-opacity="0.25"/>')
        lines = wrap_text(label, 13, 1)
        parts.append(f'<text x="{box_x + box_w / 2:.1f}" y="{cy + 6:.1f}" text-anchor="middle" font-family="{FONT}" font-size="17" font-weight="700" fill="{dark}">{esc(lines[0])}</text>')
    return "".join(parts)


def render_terminal(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    lines = [str(x) for x in (visual.get("lines") or ["command --help"])][:4]
    fx, fy, fw, fh = x0 + 26, y0 + 40, w - 52, h - 80
    parts: list[str] = [
        f'<rect x="{fx:.1f}" y="{fy:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="18" fill="#222A36"/>',
        f'<circle cx="{fx + 22:.1f}" cy="{fy + 20:.1f}" r="5" fill="#FF8FA3"/>',
        f'<circle cx="{fx + 40:.1f}" cy="{fy + 20:.1f}" r="5" fill="#F4C56A"/>',
        f'<circle cx="{fx + 58:.1f}" cy="{fy + 20:.1f}" r="5" fill="#7FD1A8"/>',
    ]
    line_y = fy + 66
    for i, line in enumerate(lines):
        max_chars = max(12, int((fw - 60) / 12))
        shown = line if len(line) <= max_chars else line[: max_chars - 1] + "…"
        parts.append(f'<text x="{fx + 24:.1f}" y="{line_y:.1f}" font-family="{MONO}" font-size="17" font-weight="600" fill="#D9E3F0"><tspan fill="{accent}">$ </tspan>{esc(shown)}</text>')
        line_y += 40
        if line_y > fy + fh - 18:
            break
    return "".join(parts)


def render_phone(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    labels = [str(x) for x in (visual.get("labels") or ["长按", "提取"])][:3]
    pw, ph = 196, min(330, h - 30)
    px = x0 + (w - pw) / 2
    py = y0 + (h - ph) / 2 + 4
    parts: list[str] = [
        f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="30" fill="#2B3442"/>',
        f'<rect x="{px + 9:.1f}" y="{py + 16:.1f}" width="{pw - 18:.1f}" height="{ph - 32:.1f}" rx="23" fill="#FFFFFF"/>',
        f'<rect x="{px + pw / 2 - 26:.1f}" y="{py + 22:.1f}" width="52" height="7" rx="3.5" fill="#2B3442"/>',
        f'<circle cx="{px + pw / 2:.1f}" cy="{py + ph * 0.4:.1f}" r="34" fill="{tint}" stroke="{accent}" stroke-width="2"/>',
        f'<circle cx="{px + pw / 2:.1f}" cy="{py + ph * 0.38:.1f}" r="12" fill="{accent}" opacity="0.75"/>',
        f'<path d="M{px + pw / 2 - 23:.1f} {py + ph * 0.4 + 24:.1f} Q{px + pw / 2:.1f} {py + ph * 0.4 - 2:.1f} {px + pw / 2 + 23:.1f} {py + ph * 0.4 + 24:.1f}" fill="none" stroke="{accent}" stroke-width="3" opacity="0.65"/>',
    ]
    ly = py + ph * 0.4 + 64
    for i, label in enumerate(labels):
        bw = pw - 42
        bx = px + 21
        parts.append(f'<rect x="{bx:.1f}" y="{ly:.1f}" width="{bw:.1f}" height="34" rx="12" fill="{tint}" stroke="{accent}" stroke-opacity="0.3"/>')
        parts.append(f'<text x="{px + pw / 2:.1f}" y="{ly + 22:.1f}" text-anchor="middle" font-family="{FONT}" font-size="14" font-weight="700" fill="{dark}">{esc(label)}</text>')
        ly += 44
    return "".join(parts)


def render_grid(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    labels = [str(x) for x in (visual.get("labels") or [])][:3]
    col_w, row_h = 44, 30
    cols, rows = 8, 6
    gx = x0 + (w - cols * col_w) / 2
    gy = y0 + 44
    parts: list[str] = []
    for r in range(rows + 1):
        parts.append(f'<path d="M{gx:.1f} {gy + r * row_h:.1f} H{gx + cols * col_w:.1f}" stroke="{accent}" stroke-opacity="0.25" stroke-width="1"/>')
    for c in range(cols + 1):
        parts.append(f'<path d="M{gx + c * col_w:.1f} {gy:.1f} V{gy + rows * row_h:.1f}" stroke="{accent}" stroke-opacity="0.25" stroke-width="1"/>')
    parts.append(f'<rect x="{gx:.1f}" y="{gy:.1f}" width="{cols * col_w:.1f}" height="{row_h:.1f}" fill="{accent}" opacity="0.2"/>')
    # highlight some cells
    for idx, (c, r) in enumerate([(2, 2), (2, 3), (2, 4), (4, 2), (4, 3)]):
        parts.append(f'<rect x="{gx + c * col_w + 1:.1f}" y="{gy + r * row_h + 1:.1f}" width="{col_w - 2:.1f}" height="{row_h - 2:.1f}" fill="{accent}" opacity="{0.55 if idx < 3 else 0.3}"/>')
    if labels:
        text = " → ".join(labels)
        parts.append(f'<text x="{x0 + w / 2:.1f}" y="{y0 + h - 32:.1f}" text-anchor="middle" font-family="{FONT}" font-size="16" font-weight="700" fill="{dark}">{esc(text)}</text>')
    return "".join(parts)


def render_visual(x0: float, y0: float, w: float, h: float, visual: dict[str, Any], accent: str, dark: str, tint: str) -> str:
    vtype = str(visual.get("type") or "window")
    if vtype == "keycaps":
        return render_keycaps(x0, y0, w, h, visual, accent, dark, tint)
    if vtype == "flow":
        return render_flow(x0, y0, w, h, visual, accent, dark, tint)
    if vtype == "terminal":
        return render_terminal(x0, y0, w, h, visual, accent, dark, tint)
    if vtype == "phone":
        return render_phone(x0, y0, w, h, visual, accent, dark, tint)
    if vtype == "grid":
        return render_grid(x0, y0, w, h, visual, accent, dark, tint)
    return render_window(x0, y0, w, h, visual, accent, dark, tint)


def render_tip_card(tip: dict[str, Any], index: int, total: int, out_path: Path) -> None:
    accent, tint, dark = CATEGORY_COLORS.get(str(tip.get("category") or ""), CATEGORY_COLORS["电脑"])

    title_lines = wrap_text(str(tip.get("title") or ""), 15, 2)
    title_size = 40 if max(len(line) for line in title_lines) <= 14 else 36
    title_line_height = title_size + 12
    title_y = 220

    tool_line = wrap_text(f"工具：{tip.get('tool') or ''} · 适用：{tip.get('platforms') or ''}", 30, 1)[0]
    scene_lines = wrap_text(f"适合场景：{tip.get('scene') or ''}", 25, 2)
    tip_lines = wrap_text(f"小提示：{tip.get('tip') or ''}", 50, 2)

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675" role="img">',
        '<defs>',
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">',
        '<stop offset="0" stop-color="#FFFDF9"/><stop offset="0.55" stop-color="#FFF8FA"/><stop offset="1" stop-color="#FFF1F4"/>',
        '</linearGradient>',
        f'<radialGradient id="glow" cx="0.84" cy="0.12" r="0.65"><stop offset="0" stop-color="{accent}" stop-opacity="0.28"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>',
        '</defs>',
        '<rect width="1200" height="675" rx="30" fill="url(#bg)"/>',
        '<rect width="1200" height="675" rx="30" fill="url(#glow)"/>',
        f'<circle cx="1110" cy="80" r="150" fill="{accent}" opacity="0.08"/>',
        f'<circle cx="60" cy="660" r="180" fill="{accent}" opacity="0.06"/>',
        f'<rect x="0.75" y="0.75" width="1198.5" height="673.5" rx="29" fill="none" stroke="{accent}" stroke-opacity="0.22" stroke-width="1.5"/>',
    ]

    # Header pills
    badge_label = f"工具小技巧 0{index} / 0{total}"
    badge_svg, bw = pill(56, 46, badge_label, fill=accent, color="#FFFFFF", size=16, height=36, padding=16)
    parts.append(badge_svg)
    cat_svg, cw = pill(56 + bw + 12, 46, str(tip.get("category") or "工具"), fill=tint, color=dark, size=16, height=36, padding=16, border=accent)
    parts.append(cat_svg)
    parts.append(
        f'<text x="1144" y="70" text-anchor="end" font-family="{FONT}" font-size="15" font-weight="600" fill="{dark}" opacity="0.5">DAILY TOOL TIPS</text>'
    )

    # Giant index and title
    parts.append(
        f'<text x="56" y="182" font-family="{FONT}" font-size="92" font-weight="800" fill="{accent}" opacity="0.28">0{index}</text>'
    )
    parts.append(
        text_lines(title_lines, 56, title_y, size=title_size, line_height=title_line_height, fill="#243342", weight=800)
    )
    y_after_title = title_y + title_line_height * (len(title_lines) - 1)
    tool_y = y_after_title + 48
    parts.append(text_lines([tool_line], 56, tool_y, size=17, line_height=24, fill=dark, weight=600))
    # scene card
    scene_y = tool_y + 22
    scene_h = 28 + 30 * len(scene_lines)
    parts.append(
        f'<rect x="56" y="{scene_y:.1f}" width="620" height="{scene_h:.1f}" rx="18" fill="#FFFFFF" fill-opacity="0.68" stroke="{accent}" stroke-opacity="0.28" stroke-width="1.4"/>'
    )
    parts.append(
        text_lines(scene_lines, 78, scene_y + 32, size=19, line_height=30, fill="#3D4A5A", weight=500)
    )

    # Visual panel
    vx, vy, vw, vh = 720, 142, 424, 406
    parts.append(
        f'<rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" rx="30" fill="#FFFFFF" fill-opacity="0.82" stroke="{accent}" stroke-opacity="0.32" stroke-width="1.6"/>'
    )
    visual = tip.get("visual") if isinstance(tip.get("visual"), dict) else {}
    parts.append(render_visual(vx, vy, vw, vh, visual, accent, dark, tint))

    # Footer tip bar
    parts.append(f'<path d="M56 572 H1144" stroke="{accent}" stroke-opacity="0.3" stroke-width="1.4"/>')
    parts.append(f'<rect x="56" y="592" width="4" height="{24 if len(tip_lines) == 1 else 50}" rx="2" fill="{accent}"/>')
    parts.append(
        text_lines(tip_lines, 74, 612, size=18, line_height=27, fill="#374454", weight=600)
    )

    parts.append('</svg>')
    out_path.write_text("".join(parts), encoding="utf-8")


def tip_fingerprint(tip: dict[str, Any]) -> str:
    raw = "|".join(
        str(tip.get(key) or "")
        for key in ("id", "title", "tool", "scene", "tip")
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def generate_tip_cards(date_compact: str, tips: list[dict[str, Any]], out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    urls: list[str] = []
    total = len(tips)
    for idx, tip in enumerate(tips, start=1):
        filename = f"{date_compact}-tips-{idx}-{tip_fingerprint(tip)}.svg"
        out_path = out_dir / filename
        render_tip_card(tip, idx, total, out_path)
        urls.append(f"/uploads/daily/{filename}")
    return urls
