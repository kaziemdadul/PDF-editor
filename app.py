"""Flask server for FontLock PDF — Text-only PDF editor with exact font preservation."""

from __future__ import annotations

import io
import os
import socket
import threading
import traceback
import webbrowser

import pymupdf
from flask import Flask, Response, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from font_engine import SYSTEM_FONTS
from pdf_editor import DOC_STORE


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100 MB max PDF
app.config["TEMPLATES_AUTO_RELOAD"] = True


def _build_sample_pdf() -> bytes:
    """Create a realistic subsetted multi-font sample PDF for instant testing."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    # Background card & header bar (to prove vector graphics stay untouched!)
    page.draw_rect(pymupdf.Rect(40, 40, 555, 130), color=None, fill=(0.09, 0.14, 0.25))
    page.draw_rect(pymupdf.Rect(40, 150, 555, 340), color=(0.82, 0.86, 0.92), fill=(0.96, 0.98, 1.0), width=1)
    page.draw_line(pymupdf.Point(60, 235), pymupdf.Point(535, 235), color=(0.78, 0.83, 0.90), width=0.8)

    # Try Windows Georgia & Consolas if present, else fall back to Standard 14
    georgia_path = r"C:\Windows\Fonts\georgia.ttf"
    georgia_bold = r"C:\Windows\Fonts\georgiab.ttf"
    consolas_path = r"C:\Windows\Fonts\consola.ttf"

    if os.path.exists(georgia_bold):
        page.insert_font(fontname="FTitle", fontfile=georgia_bold)
        f_title = "FTitle"
    else:
        f_title = "tibo"

    if os.path.exists(georgia_path):
        page.insert_font(fontname="FBody", fontfile=georgia_path)
        f_body = "FBody"
    else:
        f_body = "tiro"

    if os.path.exists(consolas_path):
        page.insert_font(fontname="FMono", fontfile=consolas_path)
        f_mono = "FMono"
    else:
        f_mono = "cour"

    page.insert_text((60, 88), "Northwind Studio Invoice", fontname=f_title, fontsize=22, color=(1, 1, 1))
    page.insert_text((60, 112), "Statement #INV-2026-0412  |  Issued Dec 04, 2026", fontname=f_mono, fontsize=10, color=(0.75, 0.85, 0.98))

    page.insert_text((60, 185), "Billed To: Acme Research Labs", fontname=f_title, fontsize=14, color=(0.1, 0.15, 0.25))
    page.insert_text((60, 205), "420 Market Street, Suite 300", fontname=f_body, fontsize=11.5, color=(0.25, 0.30, 0.38))
    page.insert_text((60, 220), "San Francisco, CA 94105", fontname=f_body, fontsize=11.5, color=(0.25, 0.30, 0.38))

    page.insert_text((60, 265), "Design & Engineering Retainer", fontname=f_body, fontsize=12, color=(0.12, 0.16, 0.22))
    page.insert_text((455, 265), "$2,400.00", fontname=f_mono, fontsize=12, color=(0.12, 0.16, 0.22))

    page.insert_text((60, 288), "Cloud Hosting & Support", fontname=f_body, fontsize=12, color=(0.12, 0.16, 0.22))
    page.insert_text((455, 288), "$350.00", fontname=f_mono, fontsize=12, color=(0.12, 0.16, 0.22))

    page.insert_text((60, 320), "Total Due", fontname=f_title, fontsize=13, color=(0.08, 0.28, 0.55))
    page.insert_text((447, 320), "$2,750.00", fontname=f_mono, fontsize=13, color=(0.08, 0.28, 0.55))

    page.insert_text((60, 385), "Click any line above to edit text directly with zero font change.", fontname=f_body, fontsize=11, color=(0.35, 0.40, 0.48))

    doc.subset_fonts()
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


@app.errorhandler(Exception)
def handle_unexpected_error(err: Exception):
    if isinstance(err, HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": err.description or str(err)}), err.code
        return err
    traceback.print_exc()
    if request.path.startswith("/api/"):
        return jsonify({"error": f"Server error: {err}"}), 500
    return f"Internal Server Error: {err}", 500


@app.route("/")
def index():
    return render_template("index.html")


@app.post("/api/upload")
def upload_pdf():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded."}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename."}), 400
    pdf_bytes = f.read()
    try:
        session = DOC_STORE.create(f.filename, pdf_bytes)
        return jsonify(session.get_doc_info())
    except Exception as exc:
        return jsonify({"error": f"Could not open PDF: {exc}"}), 400


@app.post("/api/sample")
def load_sample_pdf():
    pdf_bytes = _build_sample_pdf()
    session = DOC_STORE.create("sample_invoice.pdf", pdf_bytes)
    return jsonify(session.get_doc_info())


@app.get("/api/doc/<doc_id>/info")
def doc_info(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    return jsonify(session.get_doc_info())


@app.get("/api/doc/<doc_id>/page/<int:page_num>/image")
def page_image(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    dpi = max(72, min(300, int(request.args.get("dpi", 150))))
    try:
        png = session.render_page_png(page_num, dpi=dpi)
        return Response(
            png,
            mimetype="image/png",
            headers={"Cache-Control": "no-store"},
        )
    except IndexError:
        return jsonify({"error": "Page out of range."}), 404


@app.get("/api/doc/<doc_id>/page/<int:page_num>/original-image")
def original_page_image(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    dpi = max(72, min(300, int(request.args.get("dpi", 150))))
    try:
        png = session.render_original_page_png(page_num, dpi=dpi)
        return Response(
            png,
            mimetype="image/png",
            headers={"Cache-Control": "no-store"},
        )
    except IndexError:
        return jsonify({"error": "Page out of range."}), 404


@app.get("/api/doc/<doc_id>/page/<int:page_num>/spans")
def page_spans(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    try:
        return jsonify(session.get_page_spans(page_num))
    except IndexError:
        return jsonify({"error": "Page out of range."}), 404
    except Exception as exc:
        traceback.print_exc()
        return jsonify({"error": f"Failed to read page spans: {exc}"}), 500


@app.get("/api/fonts")
def list_available_fonts():
    all_families = SYSTEM_FONTS.list_families()
    bengali_fonts = [
        fam for fam in ("Noto Sans Bengali", "Noto Serif Bengali", "Nirmala UI", "SolaimanLipi", "Rupali")
        if fam in all_families
    ]
    return jsonify({
        "standard_fonts": ["Helvetica", "Times New Roman", "Courier"],
        "bengali_fonts": bengali_fonts,
        "system_families": all_families,
    })


@app.post("/api/doc/<doc_id>/page/<int:page_num>/preflight")
def preflight_span(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    try:
        result = session.preflight_edit(
            page_num=page_num,
            span_id=payload.get("span_id"),
            new_text=payload.get("new_text"),
            anchor=payload.get("anchor", "left"),
            font_choice=payload.get("font_choice") or "__original__",
            size=float(payload["size"]) if payload.get("size") is not None else None,
            color_hex=payload.get("color_hex"),
            bold=payload.get("bold"),
            italic=payload.get("italic"),
            underline=payload.get("underline"),
            strike=payload.get("strike"),
            segments=payload.get("segments") if isinstance(payload.get("segments"), list) else None,
            box_width=float(payload["box_width"]) if payload.get("box_width") else None,
            auto_fit=bool(payload.get("auto_fit", False)),
            x=float(payload["x"]) if payload.get("x") is not None else None,
            y=float(payload["y"]) if payload.get("y") is not None else None,
            source_page_num=payload.get("source_page_num"),
            source_font_key=payload.get("source_font_key"),
        )
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/page/<int:page_num>/edit")
def edit_span(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    span_id = payload.get("span_id")
    new_text = payload.get("new_text")
    anchor = payload.get("anchor", "left")
    segments = payload.get("segments")
    if not span_id or (new_text is None and segments is None):
        return jsonify({"error": "Missing span_id or new_text."}), 400
    try:
        result = session.edit_span(
            page_num,
            span_id,
            "" if new_text is None else str(new_text),
            anchor=anchor,
            font_choice=payload.get("font_choice") or "__original__",
            size=float(payload["size"]) if payload.get("size") is not None else None,
            color_hex=payload.get("color_hex"),
            bold=payload.get("bold"),
            italic=payload.get("italic"),
            underline=payload.get("underline"),
            strike=payload.get("strike"),
            segments=segments if isinstance(segments, list) else None,
            box_width=float(payload["box_width"]) if payload.get("box_width") else None,
            auto_fit=bool(payload.get("auto_fit", False)),
        )
        result["page_data"] = session.get_page_spans(page_num)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/page/<int:page_num>/duplicate")
def duplicate_span(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    span_id = payload.get("span_id")
    if not span_id:
        return jsonify({"error": "Missing span_id."}), 400
    try:
        result = session.duplicate_span(
            page_num=page_num,
            span_id=span_id,
            override_text=payload.get("override_text"),
            font_choice=payload.get("font_choice") or "__original__",
            size=float(payload["size"]) if payload.get("size") is not None else None,
            color_hex=payload.get("color_hex"),
            bold=payload.get("bold"),
            italic=payload.get("italic"),
            underline=payload.get("underline"),
            strike=payload.get("strike"),
            segments=payload.get("segments") if isinstance(payload.get("segments"), list) else None,
        )
        result["page_data"] = session.get_page_spans(page_num)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/page/<int:page_num>/add")
def add_text_to_page(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    text = payload.get("text")
    x = payload.get("x")
    y = payload.get("y")
    segments = payload.get("segments")
    if (text is None or str(text).strip() == "") and not segments:
        return jsonify({"error": "Missing text, x, or y."}), 400
    if x is None or y is None:
        return jsonify({"error": "Missing x or y."}), 400
    try:
        result = session.add_text(
            page_num=page_num,
            text="" if text is None else str(text),
            x=float(x),
            y=float(y),
            font_choice=payload.get("font_choice") or "__default__",
            size=float(payload.get("size") or 12.0),
            color_hex=payload.get("color_hex") or "#18181b",
            bold=bool(payload.get("bold", False)),
            italic=bool(payload.get("italic", False)),
            underline=bool(payload.get("underline", False)),
            strike=bool(payload.get("strike", False)),
            source_page_num=payload.get("source_page_num"),
            source_font_key=payload.get("source_font_key"),
            segments=segments if isinstance(segments, list) else None,
            box_width=float(payload["box_width"]) if payload.get("box_width") else None,
            auto_fit=bool(payload.get("auto_fit", False)),
        )
        result["page_data"] = session.get_page_spans(page_num)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/find-replace")
def find_replace_doc(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query") or "")
    replace_text = str(payload.get("replace_text") or "")
    scope = payload.get("scope", "current")
    current_page = int(payload.get("page_num", 0))
    target_page = current_page if scope == "current" else None
    match_case = bool(payload.get("match_case", False))
    apply_changes = bool(payload.get("apply", False))
    try:
        res = session.find_and_replace(
            query=query,
            replace_text=replace_text,
            page_num=target_page,
            match_case=match_case,
            apply_changes=apply_changes,
        )
        if apply_changes and res.get("replaced_count", 0) > 0:
            res["page_data"] = session.get_page_spans(current_page)
            res["doc_info"] = session.get_doc_info()
        return jsonify(res)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/doc/<doc_id>/audit")
def audit_doc_before_download(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    try:
        return jsonify(session.pre_download_audit())
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/delete")
def delete_doc_session(doc_id: str):
    deleted = DOC_STORE.delete(doc_id)
    return jsonify({"ok": deleted})


@app.post("/api/doc/<doc_id>/page/<int:page_num>/move")
def move_span(doc_id: str, page_num: int):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    payload = request.get_json(silent=True) or {}
    span_id = payload.get("span_id")
    delta_x = payload.get("delta_x")
    delta_y = payload.get("delta_y")
    if not span_id or delta_x is None or delta_y is None:
        return jsonify({"error": "Missing span_id, delta_x, or delta_y."}), 400
    try:
        result = session.move_span(page_num, span_id, float(delta_x), float(delta_y))
        result["page_data"] = session.get_page_spans(page_num)
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/doc/<doc_id>/undo")
def undo_edit(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    res = session.undo()
    res["doc_info"] = session.get_doc_info()
    return jsonify(res)


@app.post("/api/doc/<doc_id>/redo")
def redo_edit(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    res = session.redo()
    res["doc_info"] = session.get_doc_info()
    return jsonify(res)


@app.get("/api/doc/<doc_id>/download")
def download_pdf(doc_id: str):
    session = DOC_STORE.get(doc_id)
    if not session:
        return jsonify({"error": "Document session not found."}), 404
    base = session.filename
    out_name = base if base.lower().startswith("edited_") else f"edited_{base}"
    return send_file(
        io.BytesIO(session.pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=out_name,
    )


def _warm_fonts_async() -> None:
    try:
        SYSTEM_FONTS.ensure_indexed()
    except Exception:
        pass


def _is_port_listening(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    if _is_port_listening("127.0.0.1", port):
        print(f"FontLock PDF is already running at http://127.0.0.1:{port}")
        if os.environ.get("NO_BROWSER") != "1":
            webbrowser.open(f"http://127.0.0.1:{port}")
    else:
        threading.Thread(target=_warm_fonts_async, daemon=True).start()
        if os.environ.get("NO_BROWSER") != "1":
            threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
        app.run(host="127.0.0.1", port=port, debug=False)
