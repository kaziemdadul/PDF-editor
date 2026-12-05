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

            # Collect resolved font metadata per unique (font_name, flags) or xref
            fonts_meta: Dict[str, dict] = {}
            spans_out: List[dict] = []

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
                    is_bold = bool(sp["flags"] & 16)
                    is_italic = bool(sp["flags"] & 2)
                    is_serif = bool(sp["flags"] & 4)
                    is_mono = bool(sp["flags"] & 8)
                    try:
                        sys_match = SYSTEM_FONTS.find_match(
                            sp["font"],
                            is_bold=is_bold,
                            is_italic=is_italic,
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
                            # Standard 14 supports basic Latin/WinAnsi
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
                spans_out.append({
                    "id": sp["id"],
                    "text": sp["text"],
                    "font": strip_subset_prefix(sp["font"]),
                    "font_key": font_key,
                    "size": round(sp["size"], 2),
                    "color_hex": _color_int_to_hex(sp["color"]),
                    "color_int": sp["color"],
                    "flags": sp["flags"],
                    "origin": [round(sp["origin"][0], 3), round(sp["origin"][1], 3)],
                    "bbox": [round(v, 3) for v in sp["bbox"]],
                    "dir": [round(dx, 5), round(dy, 5)],
                    "angle": round(angle, 2),
                })

            return {
                "page_num": page_num,
                "width": float(page.rect.width),
                "height": float(page.rect.height),
                "spans": spans_out,
                "fonts": fonts_meta,
            }
        finally:
            doc.close()

    def edit_span(
        self,
        page_num: int,
        span_id: str,
        new_text: str,
        anchor: str = "left",
    ) -> dict:
        return self._replace_span_text(
            page_num=page_num,
            span_id=span_id,
            new_text=new_text,
            anchor=anchor,
            delta_x=0.0,
            delta_y=0.0,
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
                resolved_text = old_text if new_text is None else new_text
                is_move = new_text is None
                if resolved_text == old_text and abs(delta_x) < 0.05 and abs(delta_y) < 0.05:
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

                runs: List[dict] = []
                font_report: dict = {
                    "exact_font_preserved": True,
                    "primary_font": primary_rf.pdf_name if primary_rf else strip_subset_prefix(target["font"]),
                    "modes_used": [],
                    "missing_from_subset": [],
                    "matched_system_font": None,
                    "fallback_font": None,
                }
                if resolved_text != "":
                    runs, font_report = fm.plan_text_runs(
                        page=page,
                        primary_font=primary_rf,
                        font_name=target["font"],
                        span_flags=target["flags"],
                        text=resolved_text,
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

                # Insert text in exact font, size, color, origin + delta, and rotation
                if runs:
                    ox, oy = target["origin"]
                    ox += delta_x
                    oy += delta_y
                    dx, dy = target["dir"]
                    size = target["size"]
                    rgb = _color_int_to_rgb(target["color"])
                    angle = math.degrees(math.atan2(-dy, dx))
                    is_rotated = abs(dx - 1.0) > 1e-4 or abs(dy) > 1e-4

                    total_new_w = sum(
                        r["font"].text_length(r["text"], fontsize=size) for r in runs
                    )

                    if anchor == "right" and not is_move:
                        bx0, by0, bx1, by1 = target["bbox"]
                        corners = [(bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)]
                        projs = [cx * dx + cy * dy for cx, cy in corners]
                        old_w = max(projs) - min(projs)
                        shift = old_w - total_new_w
                        cur_x = ox + dx * shift
                        cur_y = oy + dy * shift
                    else:
                        cur_x, cur_y = ox, oy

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
                        morph = (pt, pymupdf.Matrix(angle)) if is_rotated else None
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
