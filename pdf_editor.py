"""Surgical PDF text span extraction, editing, and document session store."""

from __future__ import annotations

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

        run_w = r["font"].text_length(r["text"], fontsize=size)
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
            p2 = pymupdf.Point(start_x + dx * total_w + nx * s_off, start_y + dy * total_w + ny * s_off)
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
    exact_all = True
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
        all_modes.update(rep.get("modes_used") or [])
        all_missing.update(rep.get("missing_from_subset") or [])
        if rep.get("matched_system_font"):
            matched_sys = rep["matched_system_font"]
        if rep.get("fallback_font"):
            fallback_lbl = rep["fallback_font"]
        if len(planned) == 1 and rep.get("primary_font"):
            primary_label = rep["primary_font"]

    report = {
        "exact_font_preserved": exact_all,
        "primary_font": primary_label,
        "modes_used": sorted(all_modes),
        "missing_from_subset": sorted(all_missing),
        "matched_system_font": matched_sys,
        "fallback_font": fallback_lbl,
    }
    return planned, report


def _render_planned_segments(
    page: pymupdf.Page,
    planned: List[dict],
    start_x: float,
    start_y: float,
    dx: float,
    dy: float,
    right_anchor_old_w: Optional[float] = None,
) -> None:
    """Render planned rich-text segments sequentially along (dx, dy)."""
    if not planned:
        return

    # Split planned segments into lines on '\n' so single-line and multi-line both align cleanly
    lines: List[List[dict]] = [[]]
    for seg in planned:
        parts = seg["text"].split("\n")
        for idx, part in enumerate(parts):
            if idx > 0:
                lines.append([])
            if part == "":
                continue
            # Slice runs proportionally or re-split run texts for this line part
            lines[-1].append({
                "text": part,
                "runs": seg["runs"] if len(parts) == 1 else _slice_runs_for_line(seg["runs"], parts, idx),
                "size": seg["size"],
                "rgb": seg["rgb"],
                "underline": seg["underline"],
                "strike": seg["strike"],
            })

    nx, ny = -dy, dx
    line_x, line_y = start_x, start_y

    for line_idx, line_segs in enumerate(lines):
        if line_idx > 0:
            line_h = max((s["size"] for s in line_segs), default=planned[0]["size"]) * 1.28
            line_x += nx * line_h
            line_y += ny * line_h

        total_line_w = sum(
            r["font"].text_length(r["text"], fontsize=seg["size"])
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


def _slice_runs_for_line(runs: List[dict], parts: List[str], target_idx: int) -> List[dict]:
    """Slice run list corresponding to line index target_idx when text contained newlines."""
    start_char = sum(len(parts[i]) + 1 for i in range(target_idx))
    end_char = start_char + len(parts[target_idx])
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
    undo_stack: List[bytes] = field(default_factory=list)
    redo_stack: List[bytes] = field(default_factory=list)
    edit_history: List[dict] = field(default_factory=list)
    redo_history: List[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def open_doc(self) -> pymupdf.Document:
        return pymupdf.open(stream=self.pdf_bytes, filetype="pdf")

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
                            cps = [cp for cp in range(32, 256) if rf.pymupdf_font.has_glyph(cp)]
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
                            "primary_font": strip_subset_prefix(target["font"]),
                            "modes_used": ["unchanged"],
                            "missing_from_subset": [],
                        },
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
                    "primary_font": primary_rf.pdf_name if primary_rf else strip_subset_prefix(target["font"]),
                    "modes_used": [],
                    "missing_from_subset": [],
                    "matched_system_font": None,
                    "fallback_font": None,
                }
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
                    "font": font_report["primary_font"],
                    "exact_font_preserved": font_report["exact_font_preserved"],
                    "moved": is_move,
                })
                DOC_STORE.persist(self)
                return {
                    "changed": True,
                    "font_report": font_report,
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
    ) -> dict:
        """Add brand-new text anywhere on a PDF page with chosen font and per-segment styling."""
        resolved_text = "".join(str(s.get("text") or "") for s in segments) if segments else text
        if not resolved_text or not resolved_text.strip():
            raise ValueError("Text cannot be empty.")

        with self.lock:
            doc = self.open_doc()
            try:
                page = doc[page_num]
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
                # Replace '__default__' inside segments if any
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

                _render_planned_segments(
                    page=page,
                    planned=planned,
                    start_x=ox,
                    start_y=oy,
                    dx=1.0,
                    dy=0.0,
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
                    "font": font_report["primary_font"],
                    "exact_font_preserved": font_report["exact_font_preserved"],
                    "moved": False,
                })
                DOC_STORE.persist(self)
                return {
                    "changed": True,
                    "new_origin": [round(ox, 3), round(oy, 3)],
                    "new_text": resolved_text,
                    "font_report": font_report,
                    "can_undo": len(self.undo_stack) > 0,
                    "can_redo": len(self.redo_stack) > 0,
                    "edit_count": len(self.edit_history),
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
            with open(os.path.join(sdir, "meta.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "doc_id": session.doc_id,
                    "filename": session.filename,
                    "edit_history": session.edit_history,
                }, f)
        except Exception:
            pass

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
        test_doc.close()

        session = PdfSession(doc_id=doc_id, filename=filename, pdf_bytes=pdf_bytes)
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
        meta_path = os.path.join(sdir, "meta.json")
        if os.path.isfile(pdf_path) and os.path.isfile(meta_path):
            try:
                with open(pdf_path, "rb") as f:
                    pdf_bytes = f.read()
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                session = PdfSession(
                    doc_id=meta["doc_id"],
                    filename=meta["filename"],
                    pdf_bytes=pdf_bytes,
                    edit_history=meta.get("edit_history", []),
                )
                with self._lock:
                    self._sessions[doc_id] = session
                return session
            except Exception:
                return None
        return None


DOC_STORE = DocumentStore()
