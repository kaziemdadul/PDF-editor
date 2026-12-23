"""Surgical PDF text span extraction, editing, and document session store."""

from __future__ import annotations

import html as html_lib
import hashlib
import json
import math
import os
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pymupdf

from font_engine import (
    SYSTEM_FONTS,
    PdfFontManager,
    ResolvedFont,
    infer_font_styles,
    normalize_font_key,
    patch_doc_tounicode_from_font,
    strip_subset_prefix,
)


def _color_int_to_rgb(color_int: int) -> Tuple[float, float, float]:
    r = ((color_int >> 16) & 255) / 255.0
    g = ((color_int >> 8) & 255) / 255.0
    b = (color_int & 255) / 255.0
    return (r, g, b)


def _color_int_to_hex(color_int: int) -> str:
    return f"#{color_int & 0xFFFFFF:06x}"


def _hex_to_color_int(hex_str: str) -> int:
    clean = (hex_str or "").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return 0
    try:
        return int(clean, 16)
    except ValueError:
        return 0


def _hex_to_rgb(hex_str: str) -> Tuple[float, float, float]:
    return _color_int_to_rgb(_hex_to_color_int(hex_str))


def _detect_span_decorations(
    page: pymupdf.Page,
    span: dict,
    drawings: Optional[List[dict]] = None,
) -> Tuple[bool, bool, List[pymupdf.Rect]]:
    """Detect underline / strikethrough single-segment lines belonging to a span."""
    if drawings is None:
        try:
            drawings = page.get_drawings()
        except Exception:
            drawings = []

    ox, oy = span["origin"]
    dx, dy = span["dir"]
    # Normal pointing 'down' relative to reading direction (y-down coords)
    nx, ny = -dy, dx
    size = max(4.0, float(span["size"]))

    bx0, by0, bx1, by1 = span["bbox"]
    corners = [(bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)]
    span_projs = [(cx - ox) * dx + (cy - oy) * dy for cx, cy in corners]
    sp_min_t = min(span_projs)
    sp_max_t = max(span_projs)
    sp_len = max(2.0, sp_max_t - sp_min_t)

    has_underline = False
    has_strike = False
    matched_rects: List[pymupdf.Rect] = []

    for d in drawings:
        items = d.get("items") or []
        if len(items) != 1 or items[0][0] != "l":
            continue
        width = float(d.get("width") or 0.0)
        if width <= 0.0 or width > max(2.5, size * 0.25):
            continue
        p1 = items[0][1]
        p2 = items[0][2]
        t1 = (p1.x - ox) * dx + (p1.y - oy) * dy
        t2 = (p2.x - ox) * dx + (p2.y - oy) * dy
        n1 = (p1.x - ox) * nx + (p1.y - oy) * ny
        n2 = (p2.x - ox) * nx + (p2.y - oy) * ny

        # Must be parallel to text baseline
        if abs(n1 - n2) > max(1.5, size * 0.12):
            continue
        l_min_t = min(t1, t2)
        l_max_t = max(t1, t2)
        l_len = l_max_t - l_min_t
        if l_len < sp_len * 0.45 or l_len > sp_len * 1.3 + 6.0:
            continue
        if l_min_t < sp_min_t - 5.0 or l_max_t > sp_max_t + 5.0:
            continue

        avg_n = (n1 + n2) / 2.0
        is_u = (size * 0.04) <= avg_n <= (size * 0.32)
        is_s = (-size * 0.45) <= avg_n <= (-size * 0.14)
        if is_u or is_s:
            if is_u:
                has_underline = True
            if is_s:
                has_strike = True
            pad = max(1.0, width)
            r = pymupdf.Rect(
                min(p1.x, p2.x) - pad,
                min(p1.y, p2.y) - pad,
                max(p1.x, p2.x) + pad,
                max(p1.y, p2.y) + pad,
            )
            matched_rects.append(r)

    return has_underline, has_strike, matched_rects


_SHAPED_WIDTH_CACHE: Dict[Tuple[str, str, float, bool, bool], float] = {}
_TEMP_FONT_DIR = os.path.join(tempfile.gettempdir(), "fontlock_shaped_fonts")
os.makedirs(_TEMP_FONT_DIR, exist_ok=True)


def _ensure_font_file_for_archive(r: dict) -> Optional[str]:
    """Return a disk path to a TTF/OTF font file usable by pymupdf.Archive."""
    fp = r.get("font_path")
    if fp and os.path.isfile(fp):
        return fp
    buf = r.get("font_buffer")
    if buf:
        fhash = hashlib.sha1(buf).hexdigest()[:12]
        out_path = os.path.join(_TEMP_FONT_DIR, f"f_{fhash}.ttf")
        if not os.path.isfile(out_path):
            with open(out_path, "wb") as f:
                f.write(buf)
        return out_path
    return None


def _measure_shaped_width(
    text: str,
    font_path: str,
    size: float,
    synth_bold: bool = False,
    synth_italic: bool = False,
) -> float:
    """Measure exact HarfBuzz-shaped horizontal width in PDF points via PyMuPDF Story."""
    if not text:
        return 0.0
    key = (font_path, text, round(size, 2), synth_bold, synth_italic)
    if key in _SHAPED_WIDTH_CACHE:
        return _SHAPED_WIDTH_CACHE[key]

    try:
        doc = pymupdf.open()
        p = doc.new_page(width=2000, height=400)
        arch = pymupdf.Archive(os.path.dirname(font_path))
        fname = os.path.basename(font_path)
        weight = "700" if synth_bold else "400"
        fstyle = "italic" if synth_italic else "normal"
        css = (
            f"@font-face {{ font-family: 'FLShape'; src: url('{fname}'); font-weight: {weight}; font-style: {fstyle}; }} "
            f"body {{ font-family: 'FLShape', sans-serif; font-size: {size:.2f}pt; font-weight: {weight}; font-style: {fstyle}; line-height: 1.2; margin: 0; white-space: pre; }}"
        )
        esc = html_lib.escape(text)
        p.insert_htmlbox(pymupdf.Rect(10, 20, 1950, 200), f"<span>{esc}</span>", css=css, archive=arch)
        rd = p.get_text("rawdict")
        max_x = 10.0
        for b in rd.get("blocks", []):
            for l in b.get("lines", []):
                for s in l.get("spans", []):
                    sb = s.get("bbox")
                    if sb:
                        max_x = max(max_x, float(sb[2]))
        doc.close()
        w = max(0.0, max_x - 10.0)
        if w <= 0.0:
            pf = pymupdf.Font(fontfile=font_path)
            w = pf.text_length(text, fontsize=size)
    except Exception:
        try:
            pf = pymupdf.Font(fontfile=font_path)
            w = pf.text_length(text, fontsize=size)
        except Exception:
            w = len(text) * size * 0.55

    if len(_SHAPED_WIDTH_CACHE) > 2000:
        _SHAPED_WIDTH_CACHE.clear()
    _SHAPED_WIDTH_CACHE[key] = w
    return w


def _measure_run_width(r: dict, size: float) -> float:
    """Return accurate advance width of a single run (using HarfBuzz when shaped)."""
    if r.get("needs_shaping"):
        fp = _ensure_font_file_for_archive(r)
        if fp:
            return _measure_shaped_width(
                r["text"],
                fp,
                size,
                bool(r.get("synth_bold")),
                bool(r.get("synth_italic")),
            )
    return float(r["font"].text_length(r["text"], fontsize=size))


def _insert_shaped_run(
    page: pymupdf.Page,
    r: dict,
    start_x: float,
    start_y: float,
    size: float,
    rgb: Tuple[float, float, float],
) -> float:
    """Insert complex-script (e.g., Bengali) text using HarfBuzz shaping via insert_htmlbox + GSUB ToUnicode."""
    fp = _ensure_font_file_for_archive(r)
    if not fp:
        return 0.0

    synth_bold = bool(r.get("synth_bold"))
    synth_italic = bool(r.get("synth_italic"))
    run_w = _measure_shaped_width(r["text"], fp, size, synth_bold, synth_italic)

    r_i = max(0, min(255, round(rgb[0] * 255)))
    g_i = max(0, min(255, round(rgb[1] * 255)))
    b_i = max(0, min(255, round(rgb[2] * 255)))
    hex_c = f"#{r_i:02x}{g_i:02x}{b_i:02x}"

    arch = pymupdf.Archive(os.path.dirname(fp))
    fname = os.path.basename(fp)
    weight = "700" if synth_bold else "400"
    fstyle = "italic" if synth_italic else "normal"
    css = (
        f"@font-face {{ font-family: 'FLShape'; src: url('{fname}'); font-weight: {weight}; font-style: {fstyle}; }} "
        f"body {{ font-family: 'FLShape', sans-serif; font-size: {size:.2f}pt; color: {hex_c}; "
        f"font-weight: {weight}; font-style: {fstyle}; line-height: 1.2; margin: 0; white-space: pre; }}"
    )
    esc = html_lib.escape(r["text"])
    box_w = max(80.0, run_w + size * 2.0)
    rect = pymupdf.Rect(
        start_x,
        start_y - 0.9 * size,
        start_x + box_w,
        start_y + size * 1.6,
    )
    page.insert_htmlbox(rect, f"<span>{esc}</span>", css=css, archive=arch, overlay=True)
    patch_doc_tounicode_from_font(page.parent, fp)
    return run_w


def _insert_runs_and_decorations(
    page: pymupdf.Page,
    runs: List[dict],
    start_x: float,
    start_y: float,
    dx: float,
    dy: float,
    size: float,
    rgb: Tuple[float, float, float],
    underline: bool = False,
    strike: bool = False,
) -> float:
    """Insert planned font runs and optional underline/strikethrough lines. Returns total width."""
    angle = math.degrees(math.atan2(-dy, dx))
    is_rotated = abs(dx - 1.0) > 1e-4 or abs(dy) > 1e-4
    cur_x, cur_y = start_x, start_y
    total_w = 0.0
    registered_fonts: Dict[str, str] = {}

    for r in runs:
        if r.get("needs_shaping") and not is_rotated and _ensure_font_file_for_archive(r):
            run_w = _insert_shaped_run(page, r, cur_x, cur_y, size, rgb)
            cur_x += dx * run_w
            cur_y += dy * run_w
            total_w += run_w
            continue

        if r["builtin_name"]:
            fname = r["builtin_name"]
        else:
            buf = r["font_buffer"]
            fhash = hashlib.sha1(buf).hexdigest()[:10]
            if fhash not in registered_fonts:
                fname = f"EdF_{fhash}"
                page.insert_font(fontname=fname, fontbuffer=buf)
                registered_fonts[fhash] = fname
            fname = registered_fonts[fhash]

        pt = pymupdf.Point(cur_x, cur_y)
        synth_bold = bool(r.get("synth_bold"))
        synth_italic = bool(r.get("synth_italic"))

        morph = None
        if synth_italic and is_rotated:
            morph = (pt, pymupdf.Matrix(1, 0, -0.21, 1, 0, 0) * pymupdf.Matrix(angle))
        elif synth_italic:
            morph = (pt, pymupdf.Matrix(1, 0, -0.21, 1, 0, 0))
        elif is_rotated:
            morph = (pt, pymupdf.Matrix(angle))

        if synth_bold:
            page.insert_text(
                pt,
                r["text"],
                fontname=fname,
                fontsize=size,
                color=rgb,
                fill=rgb,
                render_mode=2,
                border_width=0.035,
                morph=morph,
            )
        else:
            page.insert_text(
                pt,
                r["text"],
                fontname=fname,
                fontsize=size,
                color=rgb,
                morph=morph,
            )

        run_w = _measure_run_width(r, size)
        cur_x += dx * run_w
        cur_y += dy * run_w
        total_w += run_w

    if total_w > 0.2 and (underline or strike):
        nx, ny = -dy, dx
        line_w = max(0.6, size * 0.065)
        if underline:
            u_off = size * 0.14
            p1 = pymupdf.Point(start_x + nx * u_off, start_y + ny * u_off)
            p2 = pymupdf.Point(start_x + dx * total_w + nx * u_off, start_y + dy * total_w + ny * u_off)
            page.draw_line(p1, p2, color=rgb, width=line_w)
        if strike:
            s_off = -size * 0.28
            p1 = pymupdf.Point(start_x + nx * s_off, start_y + ny * s_off)
            p2 = pymupdf.Point(start_x + dx * total_w + nx * s_off, start_y + dy * s_off)
            page.draw_line(p1, p2, color=rgb, width=line_w)

    return total_w


def _plan_segments(
    fm: PdfFontManager,
    page: pymupdf.Page,
    primary_rf: Optional[ResolvedFont],
    orig_font_name: str,
    orig_flags: int,
    segments_in: List[dict],
    default_size: float,
    default_hex: str,
    default_bold: bool,
    default_italic: bool,
    default_underline: bool,
    default_strike: bool,
) -> Tuple[List[dict], dict]:
    """Plan font runs for a list of styled text segments and return a merged font_report."""
    planned: List[dict] = []
    all_modes: set = set()
    all_missing: set = set()
    all_unsupported: set = set()
    exact_all = True
    bengali_used = False
    primary_label = primary_rf.pdf_name if primary_rf else strip_subset_prefix(orig_font_name)
    matched_sys: Optional[str] = None
    fallback_lbl: Optional[str] = None

    for seg in segments_in:
        seg_text = seg.get("text") or ""
        if seg_text == "":
            continue
        seg_choice = seg.get("font_choice") or "__original__"
        seg_size = max(4.0, min(144.0, float(seg["size"]))) if seg.get("size") is not None else default_size
        seg_hex = (seg.get("color_hex") or default_hex).lower()
        seg_bold = default_bold if seg.get("bold") is None else bool(seg["bold"])
        seg_italic = default_italic if seg.get("italic") is None else bool(seg["italic"])
        seg_u = default_underline if seg.get("underline") is None else bool(seg["underline"])
        seg_s = default_strike if seg.get("strike") is None else bool(seg["strike"])

        runs, rep = fm.plan_styled_runs(
            page=page,
            primary_font=primary_rf,
            orig_font_name=orig_font_name,
            orig_flags=orig_flags,
            text=seg_text,
            font_choice=seg_choice,
            target_bold=seg_bold,
            target_italic=seg_italic,
        )
        planned.append({
            "text": seg_text,
            "runs": runs,
            "size": seg_size,
            "rgb": _hex_to_rgb(seg_hex),
            "underline": seg_u,
            "strike": seg_s,
        })
        exact_all = exact_all and bool(rep.get("exact_font_preserved"))
        bengali_used = bengali_used or bool(rep.get("bengali_used"))
        all_modes.update(rep.get("modes_used") or [])
        all_missing.update(rep.get("missing_from_subset") or [])
        all_unsupported.update(rep.get("unsupported_chars") or [])
        if rep.get("matched_system_font"):
            matched_sys = rep["matched_system_font"]
        if rep.get("fallback_font"):
            fallback_lbl = rep["fallback_font"]
        if len(planned) == 1 and rep.get("primary_font"):
            primary_label = rep["primary_font"]

    if all_unsupported:
        font_status = "unsupported"
        exact_all = False
    elif exact_all:
        font_status = "exact"
    else:
        font_status = "fallback"

    report = {
        "exact_font_preserved": exact_all,
        "font_status": font_status,
        "primary_font": primary_label,
        "modes_used": sorted(all_modes),
        "missing_from_subset": sorted(all_missing),
        "unsupported_chars": sorted(all_unsupported),
        "matched_system_font": matched_sys,
        "fallback_font": fallback_lbl,
        "bengali_used": bengali_used,
    }
    return planned, report


def _slice_runs_range(runs: List[dict], start_char: int, end_char: int) -> List[dict]:
    """Slice a list of runs to character range [start_char, end_char)."""
    out: List[dict] = []
    pos = 0
    for r in runs:
        r_len = len(r["text"])
        r_end = pos + r_len
        ov_start = max(start_char, pos)
        ov_end = min(end_char, r_end)
        if ov_start < ov_end:
            out.append({**r, "text": r["text"][ov_start - pos : ov_end - pos]})
        pos = r_end
    return out


def _planned_to_lines(planned: List[dict], wrap_width: Optional[float] = None) -> List[List[dict]]:
    """Split planned segments on newlines and optionally word-wrap within wrap_width."""
    raw_lines: List[List[dict]] = [[]]
    for seg in planned:
        parts = seg["text"].split("\n")
        for idx, part in enumerate(parts):
            if idx > 0:
                raw_lines.append([])
            if part == "":
                continue
            start_char = sum(len(parts[i]) + 1 for i in range(idx))
            end_char = start_char + len(part)
            raw_lines[-1].append({
                "text": part,
                "runs": seg["runs"] if len(parts) == 1 else _slice_runs_range(seg["runs"], start_char, end_char),
                "size": seg["size"],
                "rgb": seg["rgb"],
                "underline": seg["underline"],
                "strike": seg["strike"],
            })

    if not wrap_width or wrap_width <= 12.0:
        return raw_lines

    wrapped_lines: List[List[dict]] = []
    for line_segs in raw_lines:
        if not line_segs:
            wrapped_lines.append([])
            continue
        cur_line: List[dict] = []
        cur_w = 0.0

        for seg in line_segs:
            text = seg["text"]
            size = seg["size"]
            # Tokenize preserving spaces so words stay intact
            tokens: List[Tuple[str, int, int]] = []
            i = 0
            n = len(text)
            while i < n:
                j = i
                if text[j] == " ":
                    while j < n and text[j] == " ":
                        j += 1
                else:
                    while j < n and text[j] != " ":
                        j += 1
                tokens.append((text[i:j], i, j))
                i = j

            for tok, t_start, t_end in tokens:
                tok_runs = _slice_runs_range(seg["runs"], t_start, t_end)
                tok_w = sum(_measure_run_width(r, size) for r in tok_runs)

                # Drop leading space at start of wrapped line
                if not cur_line and tok.strip() == "":
                    continue

                if cur_line and cur_w + tok_w > wrap_width:
                    wrapped_lines.append(cur_line)
                    cur_line = []
                    cur_w = 0.0
                    if tok.strip() == "":
                        continue

                # If a single token is wider than wrap_width, split by char
                if not cur_line and tok_w > wrap_width and len(tok) > 1:
                    c_idx = 0
                    while c_idx < len(tok):
                        sub_end = c_idx + 1
                        while sub_end <= len(tok):
                            sub_runs = _slice_runs_range(seg["runs"], t_start + c_idx, t_start + sub_end)
                            sub_w = sum(_measure_run_width(r, size) for r in sub_runs)
                            if sub_w > wrap_width and sub_end > c_idx + 1:
                                sub_end -= 1
                                break
                            sub_end += 1
                        sub_end = min(len(tok), max(c_idx + 1, sub_end))
                        sub_runs = _slice_runs_range(seg["runs"], t_start + c_idx, t_start + sub_end)
                        sub_w = sum(_measure_run_width(r, size) for r in sub_runs)
                        cur_line.append({
                            "text": tok[c_idx:sub_end],
                            "runs": sub_runs,
                            "size": size,
                            "rgb": seg["rgb"],
                            "underline": seg["underline"],
                            "strike": seg["strike"],
                        })
                        cur_w += sub_w
                        c_idx = sub_end
                        if c_idx < len(tok):
                            wrapped_lines.append(cur_line)
                            cur_line = []
                            cur_w = 0.0
                else:
                    cur_line.append({
                        "text": tok,
                        "runs": tok_runs,
                        "size": size,
                        "rgb": seg["rgb"],
                        "underline": seg["underline"],
                        "strike": seg["strike"],
                    })
                    cur_w += tok_w

        if cur_line:
            wrapped_lines.append(cur_line)

    return wrapped_lines or [[]]


def _render_planned_segments(
    page: pymupdf.Page,
    planned: List[dict],
    start_x: float,
    start_y: float,
    dx: float,
    dy: float,
    right_anchor_old_w: Optional[float] = None,
    wrap_width: Optional[float] = None,
) -> None:
    """Render planned rich-text segments sequentially along (dx, dy), optionally wrapped."""
    if not planned:
        return

    lines = _planned_to_lines(planned, wrap_width=wrap_width)
    nx, ny = -dy, dx
    line_x, line_y = start_x, start_y

    for line_idx, line_segs in enumerate(lines):
        if line_idx > 0:
            line_h = max((s["size"] for s in line_segs), default=planned[0]["size"]) * 1.28
            line_x += nx * line_h
            line_y += ny * line_h

        total_line_w = sum(
            _measure_run_width(r, seg["size"])
            for seg in line_segs
            for r in seg["runs"]
        )
        cur_x, cur_y = line_x, line_y
        if right_anchor_old_w is not None and line_idx == 0:
            shift = right_anchor_old_w - total_line_w
            cur_x += dx * shift
            cur_y += dy * shift

        for seg in line_segs:
            seg_w = _insert_runs_and_decorations(
                page=page,
                runs=seg["runs"],
                start_x=cur_x,
                start_y=cur_y,
                dx=dx,
                dy=dy,
                size=seg["size"],
                rgb=seg["rgb"],
                underline=seg["underline"],
                strike=seg["strike"],
            )
            cur_x += dx * seg_w
            cur_y += dy * seg_w


def _analyze_layout(
    page: pymupdf.Page,
    raw_spans: List[dict],
    target_span: Optional[dict],
    ox: float,
    oy: float,
    dx: float,
    dy: float,
    planned: List[dict],
    anchor: str = "left",
    box_width: Optional[float] = None,
    auto_fit: bool = False,
) -> Tuple[List[dict], dict]:
    """Measure width/height, check neighbor/table/page collisions, and optionally auto-fit size."""
    page_w = float(page.rect.width)
    page_h = float(page.rect.height)
    base_size = max(4.0, max((s["size"] for s in planned), default=12.0))
    target_id = target_span["id"] if target_span else None

    if target_span:
        t_x0, t_y0, t_x1, t_y1 = target_span["bbox"]
    else:
        t_x0, t_y0, t_x1, t_y1 = ox, oy - base_size * 0.85, ox + 40.0, oy + base_size * 0.25

    others = [s for s in raw_spans if s["id"] != target_id]

    # Find nearest neighbor on the same horizontal line band
    nearest_right_x: Optional[float] = None
    nearest_left_x: Optional[float] = None
    for o in others:
        ox0, oy0, ox1, oy1 = o["bbox"]
        v_overlap = min(t_y1, oy1) - max(t_y0, oy0)
        if v_overlap > 1.5 or abs(o["origin"][1] - oy) < max(4.0, base_size * 0.45):
            if ox0 >= ox + 4.0 and (nearest_right_x is None or ox0 < nearest_right_x):
                nearest_right_x = ox0
            if ox1 <= ox - 4.0 and (nearest_left_x is None or ox1 > nearest_left_x):
                nearest_left_x = ox1

    # Check page drawings (cards, table borders, vertical dividers)
    container_right_x: Optional[float] = None
    try:
        for d in page.get_drawings():
            dr = d.get("rect")
            if not dr:
                continue
            for item in d.get("items") or []:
                if item[0] == "re":
                    rr = item[1]
                    if rr.x0 <= ox + 2 and rr.x1 >= ox + 20 and rr.y0 <= oy <= rr.y1:
                        if rr.x1 < page_w - 2:
                            if container_right_x is None or rr.x1 < container_right_x:
                                container_right_x = float(rr.x1)
                elif item[0] == "l":
                    p1, p2 = item[1], item[2]
                    if abs(p1.x - p2.x) < 1.5:
                        vx = float(p1.x)
                        vy0, vy1 = min(p1.y, p2.y), max(p1.y, p2.y)
                        if vx > ox + 8 and vy0 <= oy <= vy1:
                            if container_right_x is None or vx < container_right_x:
                                container_right_x = vx
    except Exception:
        pass

    right_limits = [page_w - 14.0]
    if container_right_x is not None:
        right_limits.append(container_right_x - 8.0)
    if anchor != "right" and nearest_right_x is not None:
        right_limits.append(nearest_right_x - 10.0)

    safe_right_x = min(right_limits)
    if anchor == "right" and target_span:
        right_edge = t_x1
        left_limit = max(14.0, (nearest_left_x + 10.0) if nearest_left_x is not None else 14.0)
        available_w = max(24.0, right_edge - left_limit)
    else:
        available_w = max(24.0, safe_right_x - ox)

    eff_wrap_w = float(box_width) if (box_width is not None and box_width > 12.0) else None

    def measure_lines(cand_planned: List[dict], wrap_w: Optional[float]) -> Tuple[float, float, int, float]:
        lines = _planned_to_lines(cand_planned, wrap_width=wrap_w)
        max_w = 0.0
        total_h = 0.0
        for idx, l_segs in enumerate(lines):
            lw = sum(_measure_run_width(r, seg["size"]) for seg in l_segs for r in seg["runs"])
            max_w = max(max_w, lw)
            lh = max((s["size"] for s in l_segs), default=base_size)
            total_h += lh if idx == 0 else lh * 1.28
        return max_w, total_h, len(lines), lines[0] and sum(_measure_run_width(r, seg["size"]) for seg in lines[0] for r in seg["runs"]) or max_w

    meas_w, meas_h, line_cnt, _ = measure_lines(planned, eff_wrap_w)

    # Compute suggested Auto-Fit font size to fit within available_w on a single line (or box_width)
    fit_target_w = eff_wrap_w if eff_wrap_w else available_w
    suggested_fit_size: Optional[float] = None
    if meas_w > available_w + 0.5 and not eff_wrap_w:
        # Iteratively binary/ratio-scale to exact fitting size
        ratio = available_w / max(1.0, meas_w)
        cand_size = max(5.0, math.floor((base_size * ratio) * 2.0) / 2.0)
        while cand_size > 5.0:
            scale = cand_size / base_size
            scaled = [{**s, "size": max(4.5, round(s["size"] * scale, 2))} for s in planned]
            sw, _, _, _ = measure_lines(scaled, None)
            if sw <= available_w:
                break
            cand_size = round(cand_size - 0.5, 1)
        suggested_fit_size = cand_size

    applied_size = base_size
    if auto_fit and suggested_fit_size is not None and suggested_fit_size < base_size:
        scale = suggested_fit_size / base_size
        planned = [{**s, "size": max(4.5, round(s["size"] * scale, 2))} for s in planned]
        applied_size = suggested_fit_size
        meas_w, meas_h, line_cnt, _ = measure_lines(planned, eff_wrap_w)

    # Projected bounding box
    if anchor == "right" and target_span and line_cnt == 1:
        proj_x1 = t_x1
        proj_x0 = proj_x1 - meas_w
    else:
        proj_x0 = ox
        proj_x1 = ox + meas_w

    proj_y0 = oy - applied_size * 0.85
    proj_y1 = proj_y0 + max(applied_size * 1.15, meas_h)
    proj_bbox = [round(proj_x0, 2), round(proj_y0, 2), round(proj_x1, 2), round(proj_y1, 2)]

    overflows_page = proj_x1 > page_w - 4.0 or proj_x0 < 4.0 or proj_y1 > page_h - 4.0
    overflows_container = container_right_x is not None and proj_x1 > container_right_x - 2.0

    overlaps_spans: List[dict] = []
    vertical_overlaps: List[dict] = []
    for o in others:
        ox0, oy0, ox1, oy1 = o["bbox"]
        # Shrink comparison slightly (1pt tolerance) so touching whitespace doesn't false-trigger
        ix = min(proj_x1, ox1) - max(proj_x0, ox0)
        iy = min(proj_y1, oy1) - max(proj_y0, oy0)
        if ix > 1.5 and iy > 1.5:
            item = {
                "id": o["id"],
                "text": o["text"],
                "bbox": [round(v, 2) for v in o["bbox"]],
            }
            if line_cnt > 1 and oy0 > t_y1 - 2.0:
                vertical_overlaps.append(item)
            else:
                overlaps_spans.append(item)

    has_collision = bool(overflows_page or overflows_container or overlaps_spans or vertical_overlaps)

    report = {
        "measured_width": round(meas_w, 2),
        "measured_height": round(meas_h, 2),
        "available_width": round(available_w, 2),
        "recommended_box_width": round(available_w, 1),
        "container_right_x": round(container_right_x, 2) if container_right_x is not None else None,
        "line_count": line_cnt,
        "projected_bbox": proj_bbox,
        "overflows_page": overflows_page,
        "overflows_container": overflows_container,
        "overlaps_spans": overlaps_spans,
        "vertical_overlaps": vertical_overlaps,
        "has_collision": has_collision,
        "suggested_fit_size": suggested_fit_size,
        "applied_size": round(applied_size, 2),
        "wrapped": bool(eff_wrap_w is not None and line_cnt > 1),
    }
    return planned, report


def _rects_intersect(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _find_safe_redact_rect(
    char_bbox: Tuple[float, float, float, float],
    other_bboxes: List[Tuple[float, float, float, float]],
) -> Optional[pymupdf.Rect]:
    """Return a tiny 0.3pt-radius rect inside char_bbox that avoids neighboring non-target chars."""
    x0, y0, x1, y1 = char_bbox
    w = x1 - x0
    h = y1 - y0
    if w <= 0.05 and h <= 0.05:
        return None

    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    rx = min(0.35, max(0.08, w * 0.15))
    ry = min(0.35, max(0.08, h * 0.15))

    # Candidate sample points inside the character bbox (center first, then quadrants)
    candidates = [
        (cx, cy),
        (x0 + w * 0.5, y0 + h * 0.35),
        (x0 + w * 0.5, y0 + h * 0.65),
        (x0 + w * 0.35, cy),
        (x0 + w * 0.65, cy),
    ]
    nearby = [ob for ob in other_bboxes if _rects_intersect(char_bbox, ob)]
    for px, py in candidates:
        cand = (px - rx, py - ry, px + rx, py + ry)
        if not any(_rects_intersect(cand, ob) for ob in nearby):
            return pymupdf.Rect(cand)

    # Fallback: ultra-tiny center point
    tiny_r = 0.08
    return pymupdf.Rect(cx - tiny_r, cy - tiny_r, cx + tiny_r, cy + tiny_r)


def _extract_raw_spans(page: pymupdf.Page) -> List[dict]:
    """Extract merged editable spans from a page using PyMuPDF rawdict."""
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
    raw = page.get_text("rawdict", flags=flags)
    merged_spans: List[dict] = []

    for block in raw.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            dx, dy = line.get("dir", (1.0, 0.0))
            line_spans = line.get("spans", [])
            if not line_spans:
                continue

            current_group: Optional[dict] = None

            for sp in line_spans:
                chars = sp.get("chars", [])
                if not chars:
                    continue
                sp_text = "".join(c["c"] for c in chars).replace("\xa0", " ")
                if not sp_text:
                    continue

                sp_bbox = tuple(sp["bbox"])
                sp_origin = tuple(sp["origin"])
                sp_font = sp.get("font", "")
                sp_size = float(sp.get("size", 12.0))
                sp_color = int(sp.get("color", 0))
                sp_flags = int(sp.get("flags", 0))
                char_bboxes = [tuple(c["bbox"]) for c in chars]

                can_merge = False
                if current_group is not None:
                    same_style = (
                        normalize_font_key(current_group["font"]) == normalize_font_key(sp_font)
                        and abs(current_group["size"] - sp_size) < 0.15
                        and current_group["color"] == sp_color
                        and (current_group["flags"] & 18) == (sp_flags & 18)
                    )
                    if same_style:
                        # Measure gap along line direction between previous end and current start
                        prev_end = current_group["end_proj"]
                        curr_start = sp_bbox[0] * dx + sp_bbox[1] * dy
                        curr_start2 = sp_bbox[2] * dx + sp_bbox[3] * dy
                        start_proj = min(curr_start, curr_start2)
                        gap = start_proj - prev_end
                        # Merge contiguous words/kerning fragments, keep distant table columns separate
                        if -sp_size * 0.25 <= gap <= sp_size * 0.75:
                            can_merge = True

                end_proj = max(
                    sp_bbox[0] * dx + sp_bbox[1] * dy,
                    sp_bbox[2] * dx + sp_bbox[3] * dy,
                )

                if can_merge and current_group is not None:
                    prev_text = current_group["text"]
                    prev_end = current_group["end_proj"]
                    start_proj = min(
                        sp_bbox[0] * dx + sp_bbox[1] * dy,
                        sp_bbox[2] * dx + sp_bbox[3] * dy,
                    )
                    gap = start_proj - prev_end
                    if (
                        gap > sp_size * 0.16
                        and not prev_text.endswith(" ")
                        and not sp_text.startswith(" ")
                    ):
                        current_group["text"] += " "
                    current_group["text"] += sp_text
                    current_group["char_bboxes"].extend(char_bboxes)
                    pb = current_group["bbox"]
                    current_group["bbox"] = (
                        min(pb[0], sp_bbox[0]),
                        min(pb[1], sp_bbox[1]),
                        max(pb[2], sp_bbox[2]),
                        max(pb[3], sp_bbox[3]),
                    )
                    current_group["end_proj"] = max(prev_end, end_proj)
                else:
                    if current_group is not None:
                        merged_spans.append(current_group)
                    current_group = {
                        "text": sp_text,
                        "font": sp_font,
                        "size": sp_size,
                        "color": sp_color,
                        "flags": sp_flags,
                        "origin": sp_origin,
                        "bbox": sp_bbox,
                        "dir": (float(dx), float(dy)),
                        "char_bboxes": char_bboxes,
                        "end_proj": end_proj,
                    }

            if current_group is not None:
                merged_spans.append(current_group)

    # Filter out whitespace-only spans that have nothing visible to edit
    visible_spans = []
    for idx, s in enumerate(merged_spans):
        if s["text"].strip() == "":
            continue
        s["id"] = f"sp_{idx}"
        visible_spans.append(s)
    return visible_spans


@dataclass
class PdfSession:
    doc_id: str
    filename: str
    pdf_bytes: bytes
    original_pdf_bytes: bytes = b""
    undo_stack: List[bytes] = field(default_factory=list)
    redo_stack: List[bytes] = field(default_factory=list)
    edit_history: List[dict] = field(default_factory=list)
    redo_history: List[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if not self.original_pdf_bytes:
            self.original_pdf_bytes = self.pdf_bytes

    def open_doc(self) -> pymupdf.Document:
        return pymupdf.open(stream=self.pdf_bytes, filetype="pdf")

    def open_original_doc(self) -> pymupdf.Document:
        return pymupdf.open(stream=self.original_pdf_bytes or self.pdf_bytes, filetype="pdf")

    def get_doc_info(self) -> dict:
        doc = self.open_doc()
        try:
            pages = []
            font_names = set()
            for i in range(len(doc)):
                p = doc[i]
                pages.append({
                    "page_num": i,
                    "width": float(p.rect.width),
                    "height": float(p.rect.height),
                })
                for f in p.get_fonts(full=True):
                    font_names.add(strip_subset_prefix(f[3]).replace("#20", " "))
            return {
                "doc_id": self.doc_id,
                "filename": self.filename,
                "page_count": len(doc),
                "pages": pages,
                "fonts": sorted(n for n in font_names if n),
                "can_undo": len(self.undo_stack) > 0,
                "can_redo": len(self.redo_stack) > 0,
                "edit_count": len(self.edit_history),
            }
        finally:
            doc.close()

    def render_page_png(self, page_num: int, dpi: int = 150) -> bytes:
        doc = self.open_doc()
        try:
            page = doc[page_num]
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            return pix.tobytes("png")
        finally:
            doc.close()

    def render_original_page_png(self, page_num: int, dpi: int = 150) -> bytes:
        doc = self.open_original_doc()
        try:
            page = doc[page_num]
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            return pix.tobytes("png")
        finally:
            doc.close()

    def get_page_spans(self, page_num: int) -> dict:
        doc = self.open_doc()
        try:
            page = doc[page_num]
            fm = PdfFontManager(doc)
            raw_spans = _extract_raw_spans(page)
            try:
                drawings = page.get_drawings()
            except Exception:
                drawings = []

            # Collect resolved font metadata per unique (font_name, flags) or xref
            fonts_meta: Dict[str, dict] = {}
            spans_out: List[dict] = []

            # Also gather all fonts across the document so font picker can offer them
            doc_fonts_map: Dict[str, dict] = {}
            for p_idx in range(len(doc)):
                for f_info in doc[p_idx].get_fonts(full=True):
                    f_xref, _ext, _ftype, f_base, _ref, _enc, _ = f_info
                    fk = f"xref_{f_xref}"
                    if fk in doc_fonts_map:
                        continue
                    rf_doc = fm.get_resolved_font(f_xref, f_base, 0)
                    clean_fn = rf_doc.pdf_name if rf_doc else strip_subset_prefix(f_base).replace("#20", " ")
                    if not clean_fn:
                        continue
                    doc_fonts_map[fk] = {
                        "font_key": fk,
                        "name": clean_fn,
                        "is_standard14": bool(rf_doc.is_standard14) if rf_doc else False,
                    }

            for sp in raw_spans:
                rf: Optional[ResolvedFont] = None
                try:
                    rf = fm.resolve_span_font(
                        page, sp["font"], sp["text"], sp["flags"]
                    )
                except Exception:
                    rf = None
                font_key = f"xref_{rf.xref}" if rf else f"name_{sp['font']}_{sp['flags']}"

                if font_key not in fonts_meta:
                    is_bold_f, is_italic_f = infer_font_styles(sp["font"], sp["flags"])
                    is_serif = bool(sp["flags"] & 4)
                    is_mono = bool(sp["flags"] & 8)
                    try:
                        sys_match = SYSTEM_FONTS.find_match(
                            sp["font"],
                            is_bold=is_bold_f,
                            is_italic=is_italic_f,
                            is_serif=is_serif,
                            is_mono=is_mono,
                        )
                    except Exception:
                        sys_match = None
                    if rf:
                        is_subset = bool(
                            rf.raw_basefont
                            and len(rf.raw_basefont) > 7
                            and rf.raw_basefont[6] == "+"
                        )
                        cps = sorted(rf.available_codepoints)
                        if rf.is_standard14 and rf.pymupdf_font is not None:
                            probe_cps = list(range(32, 256)) + [
                                0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026, 0x20AC, 0x2122
                            ]
                            cps = sorted({cp for cp in probe_cps if rf.pymupdf_font.has_glyph(cp)})
                        fonts_meta[font_key] = {
                            "font_key": font_key,
                            "name": rf.pdf_name or strip_subset_prefix(sp["font"]),
                            "raw_name": rf.raw_basefont,
                            "is_standard14": rf.is_standard14,
                            "is_subset": is_subset,
                            "embedded_resolved": True,
                            "available_codepoints": cps,
                            "system_match": sys_match.full_name if sys_match else None,
                        }
                    else:
                        fonts_meta[font_key] = {
                            "font_key": font_key,
                            "name": strip_subset_prefix(sp["font"]),
                            "raw_name": sp["font"],
                            "is_standard14": False,
                            "is_subset": True,
                            "embedded_resolved": False,
                            "available_codepoints": [],
                            "system_match": sys_match.full_name if sys_match else None,
                        }

                dx, dy = sp["dir"]
                angle = math.degrees(math.atan2(-dy, dx))
                sp_bold, sp_italic = infer_font_styles(sp["font"], sp["flags"])
                has_u, has_s, _ = _detect_span_decorations(page, sp, drawings)
                spans_out.append({
                    "id": sp["id"],
                    "text": sp["text"],
                    "font": strip_subset_prefix(sp["font"]),
                    "font_key": font_key,
                    "size": round(sp["size"], 2),
                    "color_hex": _color_int_to_hex(sp["color"]),
                    "color_int": sp["color"],
                    "flags": sp["flags"],
                    "is_bold": sp_bold,
                    "is_italic": sp_italic,
                    "underline": has_u,
                    "strike": has_s,
                    "origin": [round(sp["origin"][0], 3), round(sp["origin"][1], 3)],
                    "bbox": [round(v, 3) for v in sp["bbox"]],
                    "dir": [round(dx, 5), round(dy, 5)],
                    "angle": round(angle, 2),
                })

            # Deduplicate doc_fonts by display name while keeping first valid font_key
            seen_doc_names: set = set()
            doc_fonts_list: List[dict] = []
            for df in doc_fonts_map.values():
                nk = normalize_font_key(df["name"])
                if nk and nk not in seen_doc_names:
                    seen_doc_names.add(nk)
                    doc_fonts_list.append(df)
            doc_fonts_list.sort(key=lambda item: item["name"].lower())

            return {
                "page_num": page_num,
                "width": float(page.rect.width),
                "height": float(page.rect.height),
                "spans": spans_out,
                "fonts": fonts_meta,
                "doc_fonts": doc_fonts_list,
            }
        finally:
            doc.close()

    def preflight_edit(
        self,
        page_num: int,
        span_id: Optional[str] = None,
        new_text: Optional[str] = None,
        anchor: str = "left",
        font_choice: str = "__original__",
        size: Optional[float] = None,
        color_hex: Optional[str] = None,
        bold: Optional[bool] = None,
        italic: Optional[bool] = None,
        underline: Optional[bool] = None,
        strike: Optional[bool] = None,
        segments: Optional[List[dict]] = None,
        box_width: Optional[float] = None,
        auto_fit: bool = False,
        x: Optional[float] = None,
        y: Optional[float] = None,
        source_page_num: Optional[int] = None,
        source_font_key: Optional[str] = None,
    ) -> dict:
        """Analyze font status, missing/unsupported chars, and layout overlaps without altering PDF."""
        with self.lock:
            doc = self.open_doc()
            try:
                page = doc[page_num]
                raw_spans = _extract_raw_spans(page)
                fm = PdfFontManager(doc)

                if span_id:
                    target = next((s for s in raw_spans if s["id"] == span_id), None)
                    if target is None:
                        raise ValueError(f"Span '{span_id}' not found on page {page_num + 1}.")
                    resolved_text = "".join(str(seg.get("text") or "") for seg in segments) if segments else (
                        target["text"] if new_text is None else new_text
                    )
                    orig_bold, orig_italic = infer_font_styles(target["font"], target["flags"])
                    orig_u, orig_s, _ = _detect_span_decorations(page, target)
                    eff_size = float(target["size"]) if size is None else max(4.0, min(144.0, float(size)))
                    eff_hex = _color_int_to_hex(target["color"]) if not color_hex else color_hex.lower()
                    eff_bold = orig_bold if bold is None else bool(bold)
                    eff_italic = orig_italic if italic is None else bool(italic)
                    eff_u = orig_u if underline is None else bool(underline)
                    eff_s = orig_s if strike is None else bool(strike)
                    primary_rf = fm.resolve_span_font(page, target["font"], target["text"], target["flags"])
                    orig_font_name = target["font"]
                    orig_flags = target["flags"]
                    ox, oy = target["origin"]
                    dx, dy = target["dir"]
                    segs_in = segments if segments else [{
                        "text": resolved_text,
                        "font_choice": font_choice or "__original__",
                        "size": eff_size,
                        "color_hex": eff_hex,
                        "bold": eff_bold,
                        "italic": eff_italic,
                        "underline": eff_u,
                        "strike": eff_s,
                    }]
                else:
                    target = None
                    resolved_text = "".join(str(seg.get("text") or "") for seg in segments) if segments else (new_text or "")
                    eff_size = max(4.0, min(144.0, float(size or 12.0)))
                    eff_hex = (color_hex or "#18181b").lower()
                    eff_bold = bool(bold)
                    eff_italic = bool(italic)
                    eff_u = bool(underline)
                    eff_s = bool(strike)
                    primary_rf = None
                    orig_font_name = "Helvetica"
                    orig_flags = 0
                    eff_choice = font_choice or "__default__"
                    if source_font_key and eff_choice == "__original__":
                        src_p = doc[source_page_num] if (source_page_num is not None and 0 <= source_page_num < len(doc)) else page
                        primary_rf = fm.resolve_font_by_key(src_p, source_font_key)
                        if primary_rf:
                            orig_font_name = primary_rf.pdf_name
                            orig_flags = primary_rf.flags
                    elif eff_choice == "__default__":
                        page_fonts = page.get_fonts(full=True)
                        if page_fonts:
                            f0 = page_fonts[0]
                            primary_rf = fm.get_resolved_font(f0[0], f0[3], 0)
                            if primary_rf:
                                eff_choice = "__original__"
                                orig_font_name = primary_rf.pdf_name
                                orig_flags = primary_rf.flags
                        if eff_choice == "__default__":
                            eff_choice = "std:Helvetica"
                    ox = float(x if x is not None else 60.0)
                    oy = float(y if y is not None else 80.0)
                    dx, dy = 1.0, 0.0
                    segs_in = segments if segments else [{
                        "text": resolved_text,
                        "font_choice": eff_choice,
                        "size": eff_size,
                        "color_hex": eff_hex,
                        "bold": eff_bold,
                        "italic": eff_italic,
                        "underline": eff_u,
                        "strike": eff_s,
                    }]
                    for s in segs_in:
                        if s.get("font_choice") == "__default__":
                            s["font_choice"] = eff_choice

                if resolved_text == "":
                    return {
                        "font_report": {
                            "exact_font_preserved": True,
                            "font_status": "exact",
                            "primary_font": primary_rf.pdf_name if primary_rf else strip_subset_prefix(orig_font_name),
                            "modes_used": [],
                            "missing_from_subset": [],
                            "unsupported_chars": [],
                            "matched_system_font": None,
                            "fallback_font": None,
                            "bengali_used": False,
                        },
                        "layout_report": {
                            "measured_width": 0.0,
                            "measured_height": 0.0,
                            "available_width": float(page.rect.width),
                            "recommended_box_width": float(page.rect.width),
                            "line_count": 0,
                            "projected_bbox": [0, 0, 0, 0],
                            "overflows_page": False,
                            "overflows_container": False,
                            "overlaps_spans": [],
                            "vertical_overlaps": [],
                            "has_collision": False,
                            "suggested_fit_size": None,
                            "applied_size": eff_size,
                            "wrapped": False,
                        },
                    }

                planned, font_report = _plan_segments(
                    fm=fm,
                    page=page,
                    primary_rf=primary_rf,
                    orig_font_name=orig_font_name,
                    orig_flags=orig_flags,
                    segments_in=segs_in,
                    default_size=eff_size,
                    default_hex=eff_hex,
                    default_bold=eff_bold,
                    default_italic=eff_italic,
                    default_underline=eff_u,
                    default_strike=eff_s,
                )
                _planned_out, layout_report = _analyze_layout(
                    page=page,
                    raw_spans=raw_spans,
                    target_span=target,
                    ox=ox,
                    oy=oy,
                    dx=dx,
                    dy=dy,
                    planned=planned,
                    anchor=anchor,
                    box_width=box_width,
                    auto_fit=auto_fit,
                )
                return {
                    "font_report": font_report,
                    "layout_report": layout_report,
                }
            finally:
                doc.close()

    def edit_span(
        self,
        page_num: int,
        span_id: str,
        new_text: str,
        anchor: str = "left",
        font_choice: str = "__original__",
        size: Optional[float] = None,
        color_hex: Optional[str] = None,
        bold: Optional[bool] = None,
        italic: Optional[bool] = None,
        underline: Optional[bool] = None,
        strike: Optional[bool] = None,
        segments: Optional[List[dict]] = None,
        box_width: Optional[float] = None,
        auto_fit: bool = False,
    ) -> dict:
        return self._replace_span_text(
            page_num=page_num,
            span_id=span_id,
            new_text=new_text,
            anchor=anchor,
            delta_x=0.0,
            delta_y=0.0,
            font_choice=font_choice,
            size=size,
            color_hex=color_hex,
            bold=bold,
            italic=italic,
            underline=underline,
            strike=strike,
            segments=segments,
            box_width=box_width,
            auto_fit=auto_fit,
        )

    def move_span(
        self,
        page_num: int,
        span_id: str,
        delta_x: float,
        delta_y: float,
    ) -> dict:
        return self._replace_span_text(
            page_num=page_num,
            span_id=span_id,
            new_text=None,
            anchor="left",
            delta_x=float(delta_x),
            delta_y=float(delta_y),
        )

    def _replace_span_text(
        self,
        page_num: int,
        span_id: str,
        new_text: Optional[str],
        anchor: str,
        delta_x: float,
        delta_y: float,
        font_choice: str = "__original__",
        size: Optional[float] = None,
        color_hex: Optional[str] = None,
        bold: Optional[bool] = None,
        italic: Optional[bool] = None,
        underline: Optional[bool] = None,
        strike: Optional[bool] = None,
        segments: Optional[List[dict]] = None,
        box_width: Optional[float] = None,
        auto_fit: bool = False,
    ) -> dict:
        with self.lock:
            doc = self.open_doc()
            try:
                page = doc[page_num]
                raw_spans = _extract_raw_spans(page)
                target = next((s for s in raw_spans if s["id"] == span_id), None)
                if target is None:
                    raise ValueError(f"Span '{span_id}' not found on page {page_num + 1}.")

                old_text = target["text"]
                is_move = new_text is None and not segments
                if segments:
                    resolved_text = "".join(str(seg.get("text") or "") for seg in segments)
                else:
                    resolved_text = old_text if new_text is None else new_text

                orig_bold, orig_italic = infer_font_styles(target["font"], target["flags"])
                orig_u, orig_s, dec_rects = _detect_span_decorations(page, target)

                eff_size = float(target["size"]) if size is None else max(4.0, min(144.0, float(size)))
                orig_hex = _color_int_to_hex(target["color"])
                eff_hex = orig_hex if not color_hex else color_hex.lower()
                eff_bold = orig_bold if bold is None else bool(bold)
                eff_italic = orig_italic if italic is None else bool(italic)
                eff_u = orig_u if underline is None else bool(underline)
                eff_s = orig_s if strike is None else bool(strike)

                if segments:
                    segs_in = segments
                    style_changed = True
                else:
                    segs_in = [{
                        "text": resolved_text,
                        "font_choice": font_choice or "__original__",
                        "size": eff_size,
                        "color_hex": eff_hex,
                        "bold": eff_bold,
                        "italic": eff_italic,
                        "underline": eff_u,
                        "strike": eff_s,
                    }]
                    style_changed = (
                        (font_choice and font_choice != "__original__")
                        or abs(eff_size - float(target["size"])) >= 0.05
                        or eff_hex != orig_hex.lower()
                        or eff_bold != orig_bold
                        or eff_italic != orig_italic
                        or eff_u != orig_u
                        or eff_s != orig_s
                        or box_width is not None
                        or auto_fit
                    )

                if (
                    resolved_text == old_text
                    and not style_changed
                    and abs(delta_x) < 0.05
                    and abs(delta_y) < 0.05
                ):
                    return {
                        "changed": False,
                        "font_report": {
                            "exact_font_preserved": True,
                            "font_status": "exact",
                            "primary_font": strip_subset_prefix(target["font"]),
                            "modes_used": ["unchanged"],
                            "missing_from_subset": [],
                            "unsupported_chars": [],
                        },
                        "layout_report": None,
                    }

                # Collect all non-target character bboxes so redaction never clips neighbors
                other_char_bboxes: List[Tuple[float, float, float, float]] = []
                for s in raw_spans:
                    if s["id"] != span_id:
                        other_char_bboxes.extend(s["char_bboxes"])

                # Resolve primary font BEFORE redaction (in case redaction removes unreferenced font resources)
                fm = PdfFontManager(doc)
                primary_rf = fm.resolve_span_font(
                    page, target["font"], target["text"], target["flags"]
                )

                planned: List[dict] = []
                font_report: dict = {
                    "exact_font_preserved": True,
                    "font_status": "exact",
                    "primary_font": primary_rf.pdf_name if primary_rf else strip_subset_prefix(target["font"]),
                    "modes_used": [],
                    "missing_from_subset": [],
                    "unsupported_chars": [],
                    "matched_system_font": None,
                    "fallback_font": None,
                    "bengali_used": False,
                }
                layout_report: Optional[dict] = None
                if resolved_text != "":
                    planned, font_report = _plan_segments(
                        fm=fm,
                        page=page,
                        primary_rf=primary_rf,
                        orig_font_name=target["font"],
                        orig_flags=target["flags"],
                        segments_in=segs_in,
                        default_size=eff_size,
                        default_hex=eff_hex,
                        default_bold=eff_bold,
                        default_italic=eff_italic,
                        default_underline=eff_u,
                        default_strike=eff_s,
                    )
                    ox_chk, oy_chk = target["origin"]
                    dx_chk, dy_chk = target["dir"]
                    planned, layout_report = _analyze_layout(
                        page=page,
                        raw_spans=raw_spans,
                        target_span=target,
                        ox=ox_chk + delta_x,
                        oy=oy_chk + delta_y,
                        dx=dx_chk,
                        dy=dy_chk,
                        planned=planned,
                        anchor=anchor if not is_move else "left",
                        box_width=box_width,
                        auto_fit=auto_fit,
                    )

                # Surgical per-character redaction removing ONLY the target span's glyphs
                redacts_added = 0
                for cb in target["char_bboxes"]:
                    safe_rect = _find_safe_redact_rect(cb, other_char_bboxes)
                    if safe_rect is not None:
                        page.add_redact_annot(safe_rect, fill=False)
                        redacts_added += 1

                if redacts_added > 0:
                    page.apply_redactions(
                        images=pymupdf.PDF_REDACT_IMAGE_NONE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    )

                # Surgically remove previous underline/strikethrough strokes belonging to this span
                if dec_rects:
                    for dr in dec_rects:
                        page.add_redact_annot(dr, fill=False)
                    page.apply_redactions(
                        text=pymupdf.PDF_REDACT_TEXT_NONE,
                        images=pymupdf.PDF_REDACT_IMAGE_NONE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                    )

                # Insert segments sequentially in resolved font, size, color, origin + delta, and rotation
                if planned:
                    ox, oy = target["origin"]
                    ox += delta_x
                    oy += delta_y
                    dx, dy = target["dir"]
                    right_old_w: Optional[float] = None
                    if anchor == "right" and not is_move:
                        bx0, by0, bx1, by1 = target["bbox"]
                        corners = [(bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)]
                        projs = [cx * dx + cy * dy for cx, cy in corners]
                        right_old_w = max(projs) - min(projs)

                    _render_planned_segments(
                        page=page,
                        planned=planned,
                        start_x=ox,
                        start_y=oy,
                        dx=dx,
                        dy=dy,
                        right_anchor_old_w=right_old_w,
                        wrap_width=box_width,
                    )

                new_bytes = doc.tobytes(garbage=2, deflate=True)
                self.undo_stack.append(self.pdf_bytes)
                self.redo_stack.clear()
                self.redo_history.clear()
                self.pdf_bytes = new_bytes
                self.edit_history.append({
                    "page_num": page_num,
                    "old_text": old_text,
                    "new_text": resolved_text,
                    "font": font_report.get("fallback_font") or font_report["primary_font"],
                    "exact_font_preserved": font_report["exact_font_preserved"],
                    "font_status": font_report.get("font_status", "exact"),
                    "unsupported_chars": font_report.get("unsupported_chars", []),
                    "has_collision": bool(layout_report and layout_report.get("has_collision")),
                    "moved": is_move,
                })
                DOC_STORE.persist(self)
                return {
                    "changed": True,
                    "font_report": font_report,
                    "layout_report": layout_report,
                    "can_undo": len(self.undo_stack) > 0,
                    "can_redo": len(self.redo_stack) > 0,
                    "edit_count": len(self.edit_history),
                }
            finally:
                doc.close()

    def duplicate_span(
        self,
        page_num: int,
        span_id: str,
        override_text: Optional[str] = None,
        font_choice: str = "__original__",
        size: Optional[float] = None,
        color_hex: Optional[str] = None,
        bold: Optional[bool] = None,
        italic: Optional[bool] = None,
        underline: Optional[bool] = None,
        strike: Optional[bool] = None,
        segments: Optional[List[dict]] = None,
    ) -> dict:
        """Duplicate an existing span onto the same page preserving exact font and format."""
        with self.lock:
            doc = self.open_doc()
            try:
                page = doc[page_num]
                raw_spans = _extract_raw_spans(page)
                target = next((s for s in raw_spans if s["id"] == span_id), None)
                if target is None:
                    raise ValueError(f"Span '{span_id}' not found on page {page_num + 1}.")

                orig_bold, orig_italic = infer_font_styles(target["font"], target["flags"])
                orig_u, orig_s, _ = _detect_span_decorations(page, target)

                eff_size = float(target["size"]) if size is None else max(4.0, min(144.0, float(size)))
                eff_hex = _color_int_to_hex(target["color"]) if not color_hex else color_hex
                eff_bold = orig_bold if bold is None else bool(bold)
                eff_italic = orig_italic if italic is None else bool(italic)
                eff_u = orig_u if underline is None else bool(underline)
                eff_s = orig_s if strike is None else bool(strike)

                if segments:
                    dup_text = "".join(str(seg.get("text") or "") for seg in segments)
                    if not dup_text:
                        dup_text = target["text"]
                        segs_in = [{"text": dup_text, "font_choice": font_choice or "__original__"}]
                    else:
                        segs_in = segments
                else:
                    dup_text = target["text"] if (override_text is None or override_text == "") else override_text
                    segs_in = [{
                        "text": dup_text,
                        "font_choice": font_choice or "__original__",
                        "size": eff_size,
                        "color_hex": eff_hex,
                        "bold": eff_bold,
                        "italic": eff_italic,
                        "underline": eff_u,
                        "strike": eff_s,
                    }]

                fm = PdfFontManager(doc)
                primary_rf = fm.resolve_span_font(
                    page, target["font"], target["text"], target["flags"]
                )
                planned, font_report = _plan_segments(
                    fm=fm,
                    page=page,
                    primary_rf=primary_rf,
                    orig_font_name=target["font"],
                    orig_flags=target["flags"],
                    segments_in=segs_in,
                    default_size=eff_size,
                    default_hex=eff_hex,
                    default_bold=eff_bold,
                    default_italic=eff_italic,
                    default_underline=eff_u,
                    default_strike=eff_s,
                )

                ox, oy = target["origin"]
                dx, dy = target["dir"]
                nx, ny = -dy, dx
                step = max(12.0, eff_size * 1.35)
                new_ox = ox + nx * step
                new_oy = oy + ny * step
                page_w = float(page.rect.width)
                page_h = float(page.rect.height)
                if new_oy > page_h - 12 or new_oy < 12 or new_ox > page_w - 12 or new_ox < 12:
                    new_ox = max(12.0, min(page_w - 24.0, ox - nx * step))
                    new_oy = max(12.0, min(page_h - 12.0, oy - ny * step))

                _render_planned_segments(
                    page=page,
                    planned=planned,
                    start_x=new_ox,
                    start_y=new_oy,
                    dx=dx,
                    dy=dy,
                )

                new_bytes = doc.tobytes(garbage=2, deflate=True)
                self.undo_stack.append(self.pdf_bytes)
                self.redo_stack.clear()
                self.redo_history.clear()
                self.pdf_bytes = new_bytes
                self.edit_history.append({
                    "page_num": page_num,
                    "old_text": f'Copied "{target["text"]}"',
                    "new_text": dup_text,
                    "font": font_report["primary_font"],
                    "exact_font_preserved": font_report["exact_font_preserved"],
                    "moved": False,
                })
                DOC_STORE.persist(self)
                return {
                    "changed": True,
                    "new_origin": [round(new_ox, 3), round(new_oy, 3)],
                    "new_text": dup_text,
                    "font_report": font_report,
                    "can_undo": len(self.undo_stack) > 0,
                    "can_redo": len(self.redo_stack) > 0,
                    "edit_count": len(self.edit_history),
                }
            finally:
                doc.close()

    def add_text(
        self,
        page_num: int,
        text: str,
        x: float,
        y: float,
        font_choice: str = "__default__",
        size: float = 12.0,
        color_hex: str = "#18181b",
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strike: bool = False,
        source_page_num: Optional[int] = None,
        source_font_key: Optional[str] = None,
        segments: Optional[List[dict]] = None,
        box_width: Optional[float] = None,
        auto_fit: bool = False,
    ) -> dict:
        """Add brand-new text anywhere on a PDF page with chosen font and per-segment styling."""
        resolved_text = "".join(str(s.get("text") or "") for s in segments) if segments else text
        if not resolved_text or not resolved_text.strip():
            raise ValueError("Text cannot be empty.")

        with self.lock:
            doc = self.open_doc()
            try:
                page = doc[page_num]
                raw_spans = _extract_raw_spans(page)
                fm = PdfFontManager(doc)
                eff_size = max(4.0, min(144.0, float(size)))
                eff_hex = color_hex or "#18181b"

                primary_rf: Optional[ResolvedFont] = None
                orig_font_name = "Helvetica"
                orig_flags = 0
                eff_choice = font_choice or "__default__"

                if source_font_key and eff_choice == "__original__":
                    src_p = doc[source_page_num] if (source_page_num is not None and 0 <= source_page_num < len(doc)) else page
                    primary_rf = fm.resolve_font_by_key(src_p, source_font_key)
                    if primary_rf:
                        orig_font_name = primary_rf.pdf_name
                        orig_flags = primary_rf.flags
                elif eff_choice == "__default__":
                    page_fonts = page.get_fonts(full=True)
                    if page_fonts:
                        f0 = page_fonts[0]
                        primary_rf = fm.get_resolved_font(f0[0], f0[3], 0)
                        if primary_rf:
                            eff_choice = "__original__"
                            orig_font_name = primary_rf.pdf_name
                            orig_flags = primary_rf.flags
                    if eff_choice == "__default__":
                        eff_choice = "std:Helvetica"

                segs_in = segments if segments else [{
                    "text": resolved_text,
                    "font_choice": eff_choice,
                    "size": eff_size,
                    "color_hex": eff_hex,
                    "bold": bool(bold),
                    "italic": bool(italic),
                    "underline": bool(underline),
                    "strike": bool(strike),
                }]
                for s in segs_in:
                    if s.get("font_choice") == "__default__":
                        s["font_choice"] = eff_choice

                planned, font_report = _plan_segments(
                    fm=fm,
                    page=page,
                    primary_rf=primary_rf,
                    orig_font_name=orig_font_name,
                    orig_flags=orig_flags,
                    segments_in=segs_in,
                    default_size=eff_size,
                    default_hex=eff_hex,
                    default_bold=bool(bold),
                    default_italic=bool(italic),
                    default_underline=bool(underline),
                    default_strike=bool(strike),
                )

                page_w = float(page.rect.width)
                page_h = float(page.rect.height)
                ox = max(6.0, min(page_w - 12.0, float(x)))
                oy = max(eff_size, min(page_h - 6.0, float(y)))

                planned, layout_report = _analyze_layout(
                    page=page,
                    raw_spans=raw_spans,
                    target_span=None,
                    ox=ox,
                    oy=oy,
                    dx=1.0,
                    dy=0.0,
                    planned=planned,
                    anchor="left",
                    box_width=box_width,
                    auto_fit=auto_fit,
                )

                _render_planned_segments(
                    page=page,
                    planned=planned,
                    start_x=ox,
                    start_y=oy,
                    dx=1.0,
                    dy=0.0,
                    wrap_width=box_width,
                )

                new_bytes = doc.tobytes(garbage=2, deflate=True)
                self.undo_stack.append(self.pdf_bytes)
                self.redo_stack.clear()
                self.redo_history.clear()
                self.pdf_bytes = new_bytes
                self.edit_history.append({
                    "page_num": page_num,
                    "old_text": "(Added text)",
                    "new_text": resolved_text,
                    "font": font_report.get("fallback_font") or font_report["primary_font"],
                    "exact_font_preserved": font_report["exact_font_preserved"],
                    "font_status": font_report.get("font_status", "exact"),
                    "unsupported_chars": font_report.get("unsupported_chars", []),
                    "has_collision": bool(layout_report and layout_report.get("has_collision")),
                    "moved": False,
                })
                DOC_STORE.persist(self)
                return {
                    "changed": True,
                    "new_origin": [round(ox, 3), round(oy, 3)],
                    "new_text": resolved_text,
                    "font_report": font_report,
                    "layout_report": layout_report,
                    "can_undo": len(self.undo_stack) > 0,
                    "can_redo": len(self.redo_stack) > 0,
                    "edit_count": len(self.edit_history),
                }
            finally:
                doc.close()

    def find_and_replace(
        self,
        query: str,
        replace_text: str = "",
        page_num: Optional[int] = None,
        match_case: bool = False,
        apply_changes: bool = False,
    ) -> dict:
        """Preview or apply Find & Replace across one page or all pages."""
        if not query:
            return {"matches": [], "replaced_count": 0}

        with self.lock:
            doc = self.open_doc()
            try:
                pages_to_scan = [page_num] if (page_num is not None and 0 <= page_num < len(doc)) else list(range(len(doc)))
                matches: List[dict] = []
                replaced_count = 0
                q_cmp = query if match_case else query.lower()

                for p_idx in pages_to_scan:
                    page = doc[p_idx]
                    raw_spans = _extract_raw_spans(page)
                    fm = PdfFontManager(doc)
                    # Collect replacement targets on this page
                    targets: List[Tuple[dict, str]] = []
                    for sp in raw_spans:
                        txt = sp["text"]
                        hay = txt if match_case else txt.lower()
                        if q_cmp not in hay:
                            continue
                        if match_case:
                            new_txt = txt.replace(query, replace_text)
                        else:
                            import re as _re
                            new_txt = _re.sub(_re.escape(query), lambda _m: replace_text, txt, flags=_re.IGNORECASE)
                        matches.append({
                            "page_num": p_idx,
                            "span_id": sp["id"],
                            "text": txt,
                            "preview_text": new_txt,
                            "font": strip_subset_prefix(sp["font"]),
                            "bbox": [round(v, 2) for v in sp["bbox"]],
                        })
                        if apply_changes and new_txt != txt:
                            targets.append((sp, new_txt))

                    if apply_changes and targets:
                        # Process from bottom/right safely by re-extracting or redacting all matched targets cleanly
                        other_char_bboxes: List[Tuple[float, float, float, float]] = []
                        target_ids = {sp["id"] for sp, _ in targets}
                        for s in raw_spans:
                            if s["id"] not in target_ids:
                                other_char_bboxes.extend(s["char_bboxes"])

                        planned_list = []
                        dec_all: List[pymupdf.Rect] = []
                        for sp, new_txt in targets:
                            primary_rf = fm.resolve_span_font(page, sp["font"], sp["text"], sp["flags"])
                            orig_b, orig_i = infer_font_styles(sp["font"], sp["flags"])
                            orig_u, orig_s, dec_rects = _detect_span_decorations(page, sp)
                            dec_all.extend(dec_rects)
                            for cb in sp["char_bboxes"]:
                                sr = _find_safe_redact_rect(cb, other_char_bboxes)
                                if sr is not None:
                                    page.add_redact_annot(sr, fill=False)
                            if new_txt != "":
                                pl, rep = _plan_segments(
                                    fm=fm,
                                    page=page,
                                    primary_rf=primary_rf,
                                    orig_font_name=sp["font"],
                                    orig_flags=sp["flags"],
                                    segments_in=[{
                                        "text": new_txt,
                                        "font_choice": "__original__",
                                        "size": sp["size"],
                                        "color_hex": _color_int_to_hex(sp["color"]),
                                        "bold": orig_b,
                                        "italic": orig_i,
                                        "underline": orig_u,
                                        "strike": orig_s,
                                    }],
                                    default_size=sp["size"],
                                    default_hex=_color_int_to_hex(sp["color"]),
                                    default_bold=orig_b,
                                    default_italic=orig_i,
                                    default_underline=orig_u,
                                    default_strike=orig_s,
                                )
                                planned_list.append((sp, pl, rep, new_txt))
                            else:
                                planned_list.append((sp, [], {"primary_font": strip_subset_prefix(sp["font"]), "exact_font_preserved": True, "font_status": "exact"}, ""))

                        page.apply_redactions(
                            images=pymupdf.PDF_REDACT_IMAGE_NONE,
                            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                        )
                        if dec_all:
                            for dr in dec_all:
                                page.add_redact_annot(dr, fill=False)
                            page.apply_redactions(
                                text=pymupdf.PDF_REDACT_TEXT_NONE,
                                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                            )
                        for sp, pl, rep, new_txt in planned_list:
                            if pl:
                                _render_planned_segments(
                                    page=page,
                                    planned=pl,
                                    start_x=sp["origin"][0],
                                    start_y=sp["origin"][1],
                                    dx=sp["dir"][0],
                                    dy=sp["dir"][1],
                                )
                            replaced_count += 1
                            self.edit_history.append({
                                "page_num": p_idx,
                                "old_text": sp["text"],
                                "new_text": new_txt,
                                "font": rep.get("fallback_font") or rep["primary_font"],
                                "exact_font_preserved": rep.get("exact_font_preserved", True),
                                "font_status": rep.get("font_status", "exact"),
                                "unsupported_chars": rep.get("unsupported_chars", []),
                                "has_collision": False,
                                "moved": False,
                            })

                if apply_changes and replaced_count > 0:
                    new_bytes = doc.tobytes(garbage=2, deflate=True)
                    self.undo_stack.append(self.pdf_bytes)
                    self.redo_stack.clear()
                    self.redo_history.clear()
                    self.pdf_bytes = new_bytes
                    DOC_STORE.persist(self)

                return {
                    "matches": matches,
                    "replaced_count": replaced_count,
                    "can_undo": len(self.undo_stack) > 0,
                    "can_redo": len(self.redo_stack) > 0,
                    "edit_count": len(self.edit_history),
                }
            finally:
                doc.close()

    def pre_download_audit(self) -> dict:
        """Scan document pages and edit history for overlaps, page overflows, fallback fonts, or unsupported chars."""
        with self.lock:
            doc = self.open_doc()
            try:
                issues: List[dict] = []
                overlap_count = 0
                overflow_count = 0
                fallback_count = 0
                unsupported_count = 0

                # Check edit history for fallback / unsupported edits
                for idx, ed in enumerate(self.edit_history):
                    if ed.get("unsupported_chars"):
                        unsupported_count += 1
                        issues.append({
                            "kind": "unsupported",
                            "page_num": ed.get("page_num", 0),
                            "text": ed.get("new_text", ""),
                            "detail": f"Unsupported characters: {', '.join(ed['unsupported_chars'])}",
                        })
                    elif ed.get("font_status") == "fallback" or ed.get("exact_font_preserved") is False:
                        fallback_count += 1
                        issues.append({
                            "kind": "fallback",
                            "page_num": ed.get("page_num", 0),
                            "text": ed.get("new_text", ""),
                            "detail": f"Used fallback font \"{ed.get('font', 'Fallback')}\" instead of original PDF font.",
                        })

                # Scan current geometry across pages for out-of-bounds or overlapping edited spans
                for p_idx in range(len(doc)):
                    page = doc[p_idx]
                    pw, ph = float(page.rect.width), float(page.rect.height)
                    raw_spans = _extract_raw_spans(page)
                    for i, a in enumerate(raw_spans):
                        ax0, ay0, ax1, ay1 = a["bbox"]
                        if ax1 > pw - 2.0 or ax0 < 0.0 or ay1 > ph - 2.0:
                            overflow_count += 1
                            issues.append({
                                "kind": "overflow",
                                "page_num": p_idx,
                                "text": a["text"],
                                "detail": f"Text extends beyond page bounds (x={round(ax1,1)}pt / {round(pw,1)}pt).",
                            })
                        for b in raw_spans[i + 1 :]:
                            bx0, by0, bx1, by1 = b["bbox"]
                            ix = min(ax1, bx1) - max(ax0, bx0)
                            iy = min(ay1, by1) - max(ay0, by0)
                            if ix > 3.0 and iy > 3.0:
                                overlap_count += 1
                                issues.append({
                                    "kind": "overlap",
                                    "page_num": p_idx,
                                    "text": f"{a['text']}  ↔  {b['text']}",
                                    "detail": "Two text regions overlap each other on the page.",
                                })

                return {
                    "clean": len(issues) == 0,
                    "total_issues": len(issues),
                    "unsupported_count": unsupported_count,
                    "fallback_count": fallback_count,
                    "overlap_count": overlap_count,
                    "overflow_count": overflow_count,
                    "issues": issues[:25],
                }
            finally:
                doc.close()

    def undo(self) -> dict:
        with self.lock:
            if not self.undo_stack:
                return {"ok": False, "can_undo": False, "can_redo": len(self.redo_stack) > 0}
            self.redo_stack.append(self.pdf_bytes)
            self.pdf_bytes = self.undo_stack.pop()
            if self.edit_history:
                self.redo_history.append(self.edit_history.pop())
            DOC_STORE.persist(self)
            return {
                "ok": True,
                "can_undo": len(self.undo_stack) > 0,
                "can_redo": len(self.redo_stack) > 0,
                "edit_count": len(self.edit_history),
            }

    def redo(self) -> dict:
        with self.lock:
            if not self.redo_stack:
                return {"ok": False, "can_undo": len(self.undo_stack) > 0, "can_redo": False}
            self.undo_stack.append(self.pdf_bytes)
            self.pdf_bytes = self.redo_stack.pop()
            if self.redo_history:
                self.edit_history.append(self.redo_history.pop())
            DOC_STORE.persist(self)
            return {
                "ok": True,
                "can_undo": len(self.undo_stack) > 0,
                "can_redo": len(self.redo_stack) > 0,
                "edit_count": len(self.edit_history),
            }


class DocumentStore:
    """Thread-safe store of active PDF editing sessions with temp-disk persistence."""

    def __init__(self) -> None:
        self._sessions: Dict[str, PdfSession] = {}
        self._lock = threading.Lock()
        self._base_dir = os.path.join(tempfile.gettempdir(), "fontlock_pdf_sessions")
        os.makedirs(self._base_dir, exist_ok=True)

    def _session_dir(self, doc_id: str) -> str:
        safe_id = "".join(c for c in doc_id if c.isalnum())
        return os.path.join(self._base_dir, safe_id)

    def persist(self, session: PdfSession) -> None:
        try:
            sdir = self._session_dir(session.doc_id)
            os.makedirs(sdir, exist_ok=True)
            with open(os.path.join(sdir, "current.pdf"), "wb") as f:
                f.write(session.pdf_bytes)
            orig_path = os.path.join(sdir, "original.pdf")
            if not os.path.isfile(orig_path) and session.original_pdf_bytes:
                with open(orig_path, "wb") as f:
                    f.write(session.original_pdf_bytes)
            with open(os.path.join(sdir, "meta.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "doc_id": session.doc_id,
                    "filename": session.filename,
                    "edit_history": session.edit_history,
                }, f)
        except Exception:
            pass

    def delete(self, doc_id: str) -> bool:
        with self._lock:
            existed = doc_id in self._sessions
            self._sessions.pop(doc_id, None)
        sdir = self._session_dir(doc_id)
        if os.path.isdir(sdir):
            shutil.rmtree(sdir, ignore_errors=True)
            existed = True
        return existed

    def _cleanup_old_sessions(self, max_age_seconds: int = 12 * 3600) -> None:
        cutoff = time.time() - max_age_seconds
        try:
            for entry in os.scandir(self._base_dir):
                if entry.is_dir() and entry.stat().st_mtime < cutoff:
                    shutil.rmtree(entry.path, ignore_errors=True)
        except Exception:
            pass

    def create(self, filename: str, pdf_bytes: bytes) -> PdfSession:
        self._cleanup_old_sessions()
        doc_id = uuid.uuid4().hex[:12]
        test_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(test_doc) == 0:
            test_doc.close()
            raise ValueError("PDF has no pages.")
        if getattr(test_doc, "needs_pass", False):
            test_doc.close()
            raise ValueError("Password-protected PDFs are not supported yet.")
        test_doc.close()

        session = PdfSession(
            doc_id=doc_id,
            filename=filename,
            pdf_bytes=pdf_bytes,
            original_pdf_bytes=pdf_bytes,
        )
        with self._lock:
            self._sessions[doc_id] = session
        self.persist(session)
        return session

    def get(self, doc_id: str) -> Optional[PdfSession]:
        with self._lock:
            session = self._sessions.get(doc_id)
        if session is not None:
            return session

        # Attempt restore from temp-disk persistence if server restarted
        sdir = self._session_dir(doc_id)
        pdf_path = os.path.join(sdir, "current.pdf")
        orig_path = os.path.join(sdir, "original.pdf")
        meta_path = os.path.join(sdir, "meta.json")
        if os.path.isfile(pdf_path) and os.path.isfile(meta_path):
            try:
                with open(pdf_path, "rb") as f:
                    pdf_bytes = f.read()
                orig_bytes = pdf_bytes
                if os.path.isfile(orig_path):
                    with open(orig_path, "rb") as f:
                        orig_bytes = f.read()
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                session = PdfSession(
                    doc_id=meta["doc_id"],
                    filename=meta["filename"],
                    pdf_bytes=pdf_bytes,
                    original_pdf_bytes=orig_bytes,
                    edit_history=meta.get("edit_history", []),
                )
                with self._lock:
                    self._sessions[doc_id] = session
                return session
            except Exception:
                return None
        return None


DOC_STORE = DocumentStore()
