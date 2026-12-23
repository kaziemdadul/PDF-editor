"""Font extraction, CMap/cmap repair, and system font matching for PDF text editing.

Ensures edited text uses the exact embedded PDF font whenever glyphs exist,
reconstructing missing TTF/OTF cmap tables from PDF /ToUnicode, /CIDToGIDMap,
and /Encoding streams, and falling back to an exact-name system font only for
characters missing from a subsetted font.
"""

from __future__ import annotations

import io
import os
import re
import struct
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import pymupdf
from fontTools.ttLib import TTCollection, TTFont
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable, table__c_m_a_p


STANDARD_14_MAP: Dict[str, str] = {
    "helvetica": "helv",
    "helvetica-bold": "hebo",
    "helvetica-oblique": "heit",
    "helvetica-boldoblique": "hebi",
    "helvetica-italic": "heit",
    "helvetica-bolditalic": "hebi",
    "times-roman": "tiro",
    "times": "tiro",
    "times-bold": "tibo",
    "times-italic": "tiit",
    "times-bolditalic": "tibi",
    "courier": "cour",
    "courier-bold": "cobo",
    "courier-oblique": "coit",
    "courier-boldoblique": "cobi",
    "courier-italic": "coit",
    "courier-bolditalic": "cobi",
    "symbol": "symb",
    "zapfdingbats": "zadb",
}

# Standard PDF WinAnsiEncoding / MacRomanEncoding single-byte differences fallback
WIN_ANSI_HIGH = {
    0x80: 0x20AC, 0x82: 0x201A, 0x83: 0x0192, 0x84: 0x201E, 0x85: 0x2026,
    0x86: 0x2020, 0x87: 0x2021, 0x88: 0x02C6, 0x89: 0x2030, 0x8A: 0x0160,
    0x8B: 0x2039, 0x8C: 0x0152, 0x8E: 0x017D, 0x91: 0x2018, 0x92: 0x2019,
    0x93: 0x201C, 0x94: 0x201D, 0x95: 0x2022, 0x96: 0x2013, 0x97: 0x2014,
    0x98: 0x02DC, 0x99: 0x2122, 0x9A: 0x0161, 0x9B: 0x203A, 0x9C: 0x0153,
    0x9E: 0x017E, 0x9F: 0x0178,
}


BUNDLED_FONTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def is_bengali_char(ch: str) -> bool:
    cp = ord(ch)
    return 0x0980 <= cp <= 0x09FF


def needs_complex_shaping(text: str) -> bool:
    """Return True if text contains Indic/Bengali characters requiring HarfBuzz OpenType shaping."""
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x0DFF:
            return True
    return False


_BENGALI_GSUB_CACHE: Dict[str, List[Tuple[int, str]]] = {}


def get_bengali_tounicode_extras(font_path: str) -> List[Tuple[int, str]]:
    """Compute (gid, unicode_str) mappings for GSUB-substituted Bengali glyphs via fontTools."""
    if not font_path or not os.path.isfile(font_path):
        return []
    if font_path in _BENGALI_GSUB_CACHE:
        return _BENGALI_GSUB_CACHE[font_path]
    extras: List[Tuple[int, str]] = []
    try:
        tt = TTFont(font_path)
        cmap = tt.getBestCmap() or {}
        g_to_u: Dict[str, str] = {gn: chr(cp) for cp, gn in cmap.items()}
        cmap_gnames = set(g_to_u.keys())
        gorder = tt.getGlyphOrder()
        if "GSUB" in tt:
            gsub = tt["GSUB"].table
            bn_lookup_idxs: Set[int] = set()
            if gsub.ScriptList:
                for sr in gsub.ScriptList.ScriptRecord:
                    if sr.ScriptTag in ("beng", "bng2"):
                        langs = ([sr.Script.DefaultLangSys] if sr.Script.DefaultLangSys else []) + [
                            r.LangSys for r in sr.Script.LangSysRecord if r.LangSys
                        ]
                        for lr in langs:
                            if lr.ReqFeatureIndex != 0xFFFF:
                                bn_lookup_idxs.update(
                                    gsub.FeatureList.FeatureRecord[lr.ReqFeatureIndex].Feature.LookupListIndex
                                )
                            for fi in lr.FeatureIndex:
                                bn_lookup_idxs.update(
                                    gsub.FeatureList.FeatureRecord[fi].Feature.LookupListIndex
                                )
            for _pass in range(6):
                changed = False
                for li in sorted(bn_lookup_idxs):
                    lookup = gsub.LookupList.Lookup[li]
                    for sub in lookup.SubTable:
                        st = sub.ExtSubTable if lookup.LookupType == 7 else sub
                        lt = sub.ExtensionLookupType if lookup.LookupType == 7 else lookup.LookupType
                        if lt == 1 and hasattr(st, "mapping"):
                            for inp, out in st.mapping.items():
                                if out not in g_to_u and inp in g_to_u:
                                    g_to_u[out] = g_to_u[inp]
                                    changed = True
                        elif lt == 4 and hasattr(st, "ligatures"):
                            for first, ligs in st.ligatures.items():
                                if first not in g_to_u:
                                    continue
                                for lig in ligs:
                                    if lig.LigGlyph not in g_to_u and all(c in g_to_u for c in lig.Component):
                                        g_to_u[lig.LigGlyph] = g_to_u[first] + "".join(
                                            g_to_u[c] for c in lig.Component
                                        )
                                        changed = True
                if not changed:
                    break
        for gid, gn in enumerate(gorder):
            if gn in g_to_u and (gn not in cmap_gnames or len(g_to_u[gn]) > 1):
                uni = g_to_u[gn]
                if any(0x0980 <= ord(c) <= 0x09FF for c in uni):
                    extras.append((gid, uni))
        tt.close()
    except Exception:
        extras = []
    _BENGALI_GSUB_CACHE[font_path] = extras
    return extras


def patch_doc_tounicode_from_font(doc: pymupdf.Document, font_path: str) -> None:
    """Append GSUB Bengali ligature/substitution mappings to newly created ToUnicode CMaps in doc."""
    extras = get_bengali_tounicode_extras(font_path)
    if not extras:
        return
    blocks = []
    for i in range(0, len(extras), 100):
        chunk = extras[i : i + 100]
        lines = [f"<{gid:04X}> <{uni.encode('utf-16-be').hex().upper()}>" for gid, uni in chunk]
        blocks.append(f"{len(chunk)} beginbfchar\n" + "\n".join(lines) + "\nendbfchar")
    patch_str = "\n".join(blocks) + "\nendcmap"
    for x in range(1, doc.xref_length()):
        try:
            raw = doc.xref_stream(x)
            if not raw or b"beginbfchar" not in raw or b"FontLockPatchedBN" in raw:
                continue
            s = raw.decode("latin1", errors="ignore")
            if "endcmap" in s:
                s2 = s.replace("endcmap", "% FontLockPatchedBN\n" + patch_str, 1)
                doc.update_stream(x, s2.encode("latin1"))
        except Exception:
            pass


def strip_subset_prefix(font_name: str) -> str:
    """Strip 6-uppercase-letter PDF subset prefix like 'ABCDEF+Georgia' -> 'Georgia'."""
    if not font_name:
        return ""
    m = re.match(r"^[A-Z]{6}\+(.+)$", font_name)
    return m.group(1) if m else font_name


def strip_style_suffixes(font_name: str) -> str:
    """Extract base family name by stripping subset prefix and common PostScript style suffixes."""
    clean = strip_subset_prefix(font_name).replace("#20", " ").strip()
    clean = re.sub(r"(PS)?MT$", "", clean, flags=re.I).strip()
    prev = None
    while prev != clean:
        prev = clean
        clean = re.sub(
            r"[-_,\s]+(Bold\s*Italic|Bold\s*Oblique|Semi\s*Bold|Demi\s*Bold|Extra\s*Bold|Regular|Roman|Normal|Medium|Light|Thin|Black|Heavy|Book|Italic|Oblique|Bold|Slant)$",
            "",
            clean,
            flags=re.I,
        ).strip()
    clean = re.sub(
        r"(BoldItalic|BoldOblique|Bold|Italic|Oblique|Regular)$",
        "",
        clean,
        flags=re.I,
    ).strip()
    return clean or strip_subset_prefix(font_name).replace("#20", " ").strip()


def infer_font_styles(font_name: str, flags: int = 0) -> Tuple[bool, bool]:
    """Infer (is_bold, is_italic) from MuPDF span flags and font name."""
    name_l = strip_subset_prefix(font_name).lower()
    is_bold = bool(flags & 16) or any(
        tok in name_l for tok in ("bold", "black", "heavy", "semibold", "demibold", "extrabold")
    )
    is_italic = bool(flags & 2) or any(
        tok in name_l for tok in ("italic", "oblique", "slant")
    )
    return is_bold, is_italic


def std14_code_for_family(family: str, is_bold: bool, is_italic: bool) -> Optional[str]:
    """Return Standard 14 PyMuPDF font code for Helvetica/Times/Courier + style, or None."""
    k = normalize_font_key(family)
    if k in ("helvetica", "helv", "arial", "sans", "sansserif"):
        return ("hebi" if is_italic else "hebo") if is_bold else ("heit" if is_italic else "helv")
    if k in ("times", "timesroman", "timesnewroman", "tiro", "serif"):
        return ("tibi" if is_italic else "tibo") if is_bold else ("tiit" if is_italic else "tiro")
    if k in ("courier", "couriernew", "cour", "mono", "monospace"):
        return ("cobi" if is_italic else "cobo") if is_bold else ("coit" if is_italic else "cour")
    return None


def normalize_font_key(name: str) -> str:
    """Normalize a font name for fuzzy matching across PDF/PostScript/Windows names."""
    clean = strip_subset_prefix(name)
    clean = clean.replace("#20", " ")
    return re.sub(r"[^a-z0-9]", "", clean.lower())


def parse_tounicode_cmap(cmap_bytes: bytes) -> Dict[int, str]:
    """Parse a PDF /ToUnicode CMap stream into {cid_int: unicode_str}."""
    if not cmap_bytes:
        return {}
    text = cmap_bytes.decode("latin1", errors="ignore")
    mapping: Dict[int, str] = {}

    def decode_hex_unicode(hex_str: str) -> str:
        clean_hex = re.sub(r"\s+", "", hex_str)
        if not clean_hex:
            return ""
        if len(clean_hex) % 2 == 1:
            clean_hex = "0" + clean_hex
        try:
            raw = bytes.fromhex(clean_hex)
        except ValueError:
            return ""
        if len(raw) == 0:
            return ""
        if len(raw) == 1:
            return chr(raw[0])
        if len(raw) % 2 == 0:
            return raw.decode("utf-16-be", errors="ignore")
        return chr(int(clean_hex, 16))

    for block in re.finditer(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src_hex, dst_hex in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block.group(1)):
            cid = int(src_hex, 16)
            uni = decode_hex_unicode(dst_hex)
            if uni:
                mapping[cid] = uni

    for block in re.finditer(r"beginbfrange(.*?)endbfrange", text, re.S):
        body = block.group(1)
        # Case 1: <start> <end> <targetStart>
        for s_hex, e_hex, t_hex in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", body
        ):
            s_i, e_i = int(s_hex, 16), int(e_hex, 16)
            t_clean = "0" + t_hex if len(t_hex) % 2 == 1 else t_hex
            try:
                t_raw = bytes.fromhex(t_clean)
            except ValueError:
                continue
            t_i = int.from_bytes(t_raw, "big")
            if e_i - s_i > 65536:
                continue
            for cid in range(s_i, e_i + 1):
                code = t_i + (cid - s_i)
                if 0 <= code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF):
                    mapping[cid] = chr(code)
        # Case 2: <start> <end> [<u1> <u2> ...]
        for s_hex, e_hex, arr in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", body, re.S
        ):
            s_i, e_i = int(s_hex, 16), int(e_hex, 16)
            targets = re.findall(r"<([0-9A-Fa-f]+)>", arr)
            for idx, t_hex in enumerate(targets):
                if s_i + idx <= e_i:
                    uni = decode_hex_unicode(t_hex)
                    if uni:
                        mapping[s_i + idx] = uni

    return mapping


def _get_non_empty_glyph_names(tt: TTFont) -> Set[str]:
    """Return glyph names in TTFont that have actual outlines (or non-zero advance for whitespace)."""
    non_empty: Set[str] = set()
    hmtx = tt["hmtx"] if "hmtx" in tt else None
    gorder = tt.getGlyphOrder()

    if "glyf" in tt:
        glyf = tt["glyf"]
        for gname in gorder:
            try:
                if glyf[gname].numberOfContours != 0:
                    non_empty.add(gname)
            except Exception:
                pass
    elif "CFF " in tt:
        try:
            cs = tt["CFF "].cff.topDictIndex[0].CharStrings
            for gname in gorder:
                if gname in cs:
                    g = cs[gname]
                    g.decompile()
                    # Check if charstring has drawing operators beyond endchar
                    if len(g.program) > 1:
                        non_empty.add(gname)
        except Exception:
            non_empty.update(gorder)
    else:
        non_empty.update(gorder)

    if hmtx:
        # Whitespace glyphs have 0 contours but positive advance width
        for gname in gorder:
            if gname != ".notdef" and gname in hmtx.metrics and hmtx[gname][0] > 0:
                # Only treat as potential space if already mapped to whitespace later
                pass
    return non_empty


def _build_cmap_table(code_to_gname: Dict[int, str]) -> table__c_m_a_p:
    """Build an OpenType cmap table containing BMP (format 4) and full Unicode (format 12 if needed)."""
    cmap_table = table__c_m_a_p()
    cmap_table.tableVersion = 0
    tables = []

    bmp_map = {cp: gn for cp, gn in code_to_gname.items() if 0 <= cp <= 0xFFFF}
    if bmp_map:
        sub4 = CmapSubtable.newSubtable(4)
        sub4.platformID = 3
        sub4.platEncID = 1
        sub4.language = 0
        sub4.cmap = bmp_map
        tables.append(sub4)

    if any(cp > 0xFFFF for cp in code_to_gname):
        sub12 = CmapSubtable.newSubtable(12)
        sub12.platformID = 3
        sub12.platEncID = 10
        sub12.language = 0
        sub12.cmap = dict(code_to_gname)
        tables.append(sub12)

    cmap_table.tables = tables
    return cmap_table


@dataclass
class SystemFontEntry:
    path: str
    font_number: int
    family: str
    subfamily: str
    full_name: str
    ps_name: str
    is_bold: bool
    is_italic: bool
    is_mono: bool


class SystemFontIndex:
    """Lazy index of installed Windows/system TrueType & OpenType fonts."""

    def __init__(self) -> None:
        self._entries: List[SystemFontEntry] = []
        self._by_key: Dict[str, List[SystemFontEntry]] = {}
        self._buffer_cache: Dict[Tuple[str, int], bytes] = {}
        self._font_cache: Dict[Tuple[str, int], pymupdf.Font] = {}
        self._indexed = False
        self._lock = threading.Lock()

    def ensure_indexed(self) -> None:
        if self._indexed:
            return
        with self._lock:
            if self._indexed:
                return
            font_dirs = [
                BUNDLED_FONTS_DIR,
                os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
                "/usr/share/fonts",
                "/usr/local/share/fonts",
                os.path.expanduser("~/.local/share/fonts"),
                os.path.expanduser("~/.fonts"),
            ]
            paths: List[str] = []
            for d in font_dirs:
                if d and os.path.isdir(d):
                    for root, _dirs, files in os.walk(d):
                        for fn in files:
                            if fn.lower().endswith((".ttf", ".otf", ".ttc")):
                                paths.append(os.path.join(root, fn))

            for path in paths:
                ext = os.path.splitext(path)[1].lower()
                if ext == ".ttc":
                    try:
                        ttc = TTCollection(path, lazy=True)
                        for idx, tt in enumerate(ttc.fonts):
                            self._index_tt(path, idx, tt)
                        ttc.close()
                    except Exception:
                        pass
                else:
                    try:
                        tt = TTFont(path, fontNumber=0, lazy=True)
                        self._index_tt(path, 0, tt)
                        tt.close()
                    except Exception:
                        pass
            self._indexed = True

    def _index_tt(self, path: str, font_number: int, tt: TTFont) -> None:
        if "name" not in tt:
            return
        name_tbl = tt["name"]
        family = name_tbl.getDebugName(16) or name_tbl.getDebugName(1) or ""
        subfamily = name_tbl.getDebugName(17) or name_tbl.getDebugName(2) or ""
        full_name = name_tbl.getDebugName(4) or family
        ps_name = name_tbl.getDebugName(6) or full_name
        if not family and not ps_name:
            return

        sub_l = f"{subfamily} {full_name} {ps_name}".lower()
        is_bold = "bold" in sub_l or "black" in sub_l or "heavy" in sub_l or "semibold" in sub_l
        is_italic = "italic" in sub_l or "oblique" in sub_l
        is_mono = False
        if "post" in tt:
            try:
                is_mono = bool(tt["post"].isFixedPitch)
            except Exception:
                pass

        entry = SystemFontEntry(
            path=path,
            font_number=font_number,
            family=family,
            subfamily=subfamily,
            full_name=full_name,
            ps_name=ps_name,
            is_bold=is_bold,
            is_italic=is_italic,
            is_mono=is_mono,
        )
        self._entries.append(entry)
        for key_src in (ps_name, full_name, family, f"{family} {subfamily}".strip()):
            k = normalize_font_key(key_src)
            if k:
                self._by_key.setdefault(k, []).append(entry)

    def get_font_buffer(self, entry: SystemFontEntry) -> bytes:
        key = (entry.path, entry.font_number)
        if key in self._buffer_cache:
            return self._buffer_cache[key]
        if os.path.splitext(entry.path)[1].lower() == ".ttc":
            tt = TTFont(entry.path, fontNumber=entry.font_number)
            buf = io.BytesIO()
            tt.save(buf)
            tt.close()
            data = buf.getvalue()
        else:
            with open(entry.path, "rb") as f:
                data = f.read()
        self._buffer_cache[key] = data
        return data

    def get_pymupdf_font(self, entry: SystemFontEntry) -> pymupdf.Font:
        key = (entry.path, entry.font_number)
        if key not in self._font_cache:
            self._font_cache[key] = pymupdf.Font(fontbuffer=self.get_font_buffer(entry))
        return self._font_cache[key]

    def find_match(
        self,
        font_name: str,
        is_bold: bool = False,
        is_italic: bool = False,
        is_serif: bool = False,
        is_mono: bool = False,
        required_chars: Optional[str] = None,
    ) -> Optional[SystemFontEntry]:
        """Find best matching installed system font for a PDF font name + style."""
        self.ensure_indexed()
        clean = strip_subset_prefix(font_name).replace("#20", " ")
        # Common PostScript aliases
        ps_clean = re.sub(r"(PS)?MT$", "", clean, flags=re.I).strip()
        base_family = re.split(r"[-,]", ps_clean)[0].strip()

        candidates: List[SystemFontEntry] = []
        for probe in (clean, ps_clean, base_family):
            k = normalize_font_key(probe)
            if k in self._by_key:
                candidates.extend(self._by_key[k])

        # Try partial prefix/substring match if direct lookup missed
        if not candidates:
            base_k = normalize_font_key(base_family)
            if len(base_k) >= 3:
                for k, entries in self._by_key.items():
                    if base_k in k or k in base_k:
                        candidates.extend(entries)

        if candidates:
            # Score by exact bold/italic match and whether required chars exist
            seen = set()
            unique: List[SystemFontEntry] = []
            for c in candidates:
                uid = (c.path, c.font_number)
                if uid not in seen:
                    seen.add(uid)
                    unique.append(c)

            def score(e: SystemFontEntry) -> Tuple[int, int, int]:
                style_score = 0
                if e.is_bold == is_bold:
                    style_score += 2
                if e.is_italic == is_italic:
                    style_score += 2
                ps_exact = 1 if normalize_font_key(e.ps_name) == normalize_font_key(clean) else 0
                glyph_ok = 1
                if required_chars:
                    try:
                        f = self.get_pymupdf_font(e)
                        if not all(f.has_glyph(ord(ch)) or ch in (" ", "\xa0") for ch in required_chars):
                            glyph_ok = 0
                    except Exception:
                        glyph_ok = 0
                return (glyph_ok, style_score, ps_exact)

            unique.sort(key=score, reverse=True)
            best = unique[0]
            if required_chars:
                try:
                    f = self.get_pymupdf_font(best)
                    if all(f.has_glyph(ord(ch)) or ch in (" ", "\xa0") for ch in required_chars):
                        return best
                except Exception:
                    pass
            else:
                return best

        return None

    def list_families(self) -> List[str]:
        """Return sorted unique display family names for installed system fonts."""
        self.ensure_indexed()
        families: Set[str] = set()
        for entry in self._entries:
            fam = (entry.family or "").strip()
            if not fam or fam.startswith("@"):
                continue
            families.add(fam)
        return sorted(families, key=lambda s: s.lower())

    def find_bengali_font(
        self, is_serif: bool = False, is_bold: bool = False, required_chars: str = ""
    ) -> Optional[SystemFontEntry]:
        """Pick best Bengali font (Noto Sans/Serif Bengali bundled first, then Nirmala/SolaimanLipi)."""
        self.ensure_indexed()
        preferred = (
            ("Noto Serif Bengali", "Noto Sans Bengali", "Nirmala UI", "SolaimanLipi", "Rupali", "Mukti Narrow")
            if is_serif
            else ("Noto Sans Bengali", "Noto Serif Bengali", "Nirmala UI", "SolaimanLipi", "Rupali", "Mukti Narrow")
        )
        for fam in preferred:
            m = self.find_match(fam, is_bold=is_bold, is_italic=False, required_chars=required_chars)
            if m:
                return m
        return None


SYSTEM_FONTS = SystemFontIndex()


@dataclass
class ResolvedFont:
    """Represents a usable font for PDF text insertion."""

    xref: int
    pdf_name: str               # Clean name without subset prefix (e.g., 'Georgia Regular')
    raw_basefont: str           # Original BaseFont (e.g., 'GITZJR+Georgia Regular')
    is_standard14: bool = False
    builtin_name: Optional[str] = None
    font_buffer: Optional[bytes] = None
    pymupdf_font: Optional[pymupdf.Font] = None
    available_codepoints: Set[int] = field(default_factory=set)
    space_char: str = " "       # Either ' ' or '\xa0' depending on subset cmap
    flags: int = 0              # MuPDF span flags (serif, mono, bold, italic)

    def has_char(self, ch: str) -> bool:
        cp = ord(ch)
        if self.is_standard14 and self.pymupdf_font is not None:
            return bool(self.pymupdf_font.has_glyph(cp))
        if cp == 32:
            return (32 in self.available_codepoints) or (160 in self.available_codepoints)
        if cp in self.available_codepoints:
            return True
        if self.pymupdf_font is not None and not self.available_codepoints:
            return bool(self.pymupdf_font.has_glyph(cp))
        return False

    def map_char_for_insert(self, ch: str) -> str:
        if ch == " " and 32 not in self.available_codepoints and 160 in self.available_codepoints:
            return "\xa0"
        return ch


class PdfFontManager:
    """Extracts and repairs embedded fonts for a PyMuPDF Document."""

    def __init__(self, doc: pymupdf.Document) -> None:
        self.doc = doc
        self._resolved_by_xref: Dict[int, ResolvedFont] = {}

    def get_resolved_font(self, xref: int, raw_basefont: str = "", span_flags: int = 0) -> Optional[ResolvedFont]:
        if xref in self._resolved_by_xref:
            return self._resolved_by_xref[xref]

        clean_name = strip_subset_prefix(raw_basefont).replace("#20", " ")
        std_key = clean_name.lower().replace(" ", "-")
        if std_key in STANDARD_14_MAP:
            builtin = STANDARD_14_MAP[std_key]
            f = pymupdf.Font(builtin)
            rf = ResolvedFont(
                xref=xref,
                pdf_name=clean_name,
                raw_basefont=raw_basefont,
                is_standard14=True,
                builtin_name=builtin,
                pymupdf_font=f,
                flags=span_flags,
            )
            self._resolved_by_xref[xref] = rf
            return rf

        try:
            basename, ext, subtype, buf = self.doc.extract_font(xref)
        except Exception:
            return None

        if not buf or ext == "n/a":
            # Check standard 14 again using basename
            b_clean = strip_subset_prefix(basename or raw_basefont).replace("#20", " ")
            b_key = b_clean.lower().replace(" ", "-")
            if b_key in STANDARD_14_MAP:
                builtin = STANDARD_14_MAP[b_key]
                f = pymupdf.Font(builtin)
                rf = ResolvedFont(
                    xref=xref,
                    pdf_name=b_clean,
                    raw_basefont=basename or raw_basefont,
                    is_standard14=True,
                    builtin_name=builtin,
                    pymupdf_font=f,
                    flags=span_flags,
                )
                self._resolved_by_xref[xref] = rf
                return rf
            return None

        clean_base = strip_subset_prefix(basename or raw_basefont).replace("#20", " ")

        if ext in ("ttf", "otf"):
            repaired_buf, codepoints = self._repair_sfnt_font(xref, buf)
            try:
                pf = pymupdf.Font(fontbuffer=repaired_buf)
            except Exception:
                return None
            rf = ResolvedFont(
                xref=xref,
                pdf_name=clean_base,
                raw_basefont=basename or raw_basefont,
                font_buffer=repaired_buf,
                pymupdf_font=pf,
                available_codepoints=codepoints,
                space_char="\xa0" if (32 not in codepoints and 160 in codepoints) else " ",
                flags=span_flags,
            )
            self._resolved_by_xref[xref] = rf
            return rf

        # For raw CFF / PFB / Type1, check if PyMuPDF Font can load buffer directly
        try:
            pf = pymupdf.Font(fontbuffer=buf)
            # Determine available codepoints from ToUnicode if present
            tu_map = self._extract_tounicode_map(xref)
            cps = {ord(v) for v in tu_map.values() if len(v) == 1}
            if not cps:
                cps = {cp for cp in range(32, 127) if pf.has_glyph(cp)}
            rf = ResolvedFont(
                xref=xref,
                pdf_name=clean_base,
                raw_basefont=basename or raw_basefont,
                font_buffer=buf,
                pymupdf_font=pf,
                available_codepoints=cps,
                flags=span_flags,
            )
            self._resolved_by_xref[xref] = rf
            return rf
        except Exception:
            return None

    def _extract_tounicode_map(self, xref: int) -> Dict[int, str]:
        try:
            tu_key = self.doc.xref_get_key(xref, "ToUnicode")
            if tu_key[0] == "xref":
                tu_xref = int(tu_key[1].split()[0])
                stream = self.doc.xref_stream(tu_xref)
                return parse_tounicode_cmap(stream)
        except Exception:
            pass
        return {}

    def _extract_cid_to_gid_map(self, xref: int) -> Optional[Dict[int, int]]:
        try:
            desc_key = self.doc.xref_get_key(xref, "DescendantFonts")
            if desc_key[0] != "array":
                return None
            m = re.search(r"(\d+)\s+0\s+R", desc_key[1])
            if not m:
                return None
            desc_xref = int(m.group(1))
            ctg_key = self.doc.xref_get_key(desc_xref, "CIDToGIDMap")
            if ctg_key[0] == "xref":
                ctg_xref = int(ctg_key[1].split()[0])
                raw = self.doc.xref_stream(ctg_xref)
                cid_to_gid: Dict[int, int] = {}
                for cid in range(len(raw) // 2):
                    gid = struct.unpack(">H", raw[cid * 2 : cid * 2 + 2])[0]
                    if gid != 0:
                        cid_to_gid[cid] = gid
                return cid_to_gid
        except Exception:
            pass
        return None

    def _repair_sfnt_font(self, xref: int, buf: bytes) -> Tuple[bytes, Set[int]]:
        """Inspect SFNT font, filter stripped glyphs, and rebuild cmap from ToUnicode/Encoding if missing."""
        try:
            tt = TTFont(io.BytesIO(buf))
            gorder = tt.getGlyphOrder()
            non_empty = _get_non_empty_glyph_names(tt)
            hmtx = tt["hmtx"] if "hmtx" in tt else None

            existing_cmap = tt.getBestCmap()
            if not existing_cmap and "cmap" in tt:
                for tbl in tt["cmap"].tables:
                    if tbl.cmap:
                        existing_cmap = tbl.cmap
                        break
            existing_cmap = existing_cmap or {}
            code_to_gname: Dict[int, str] = {}

            # 1. Keep existing cmap entries whose glyph outlines actually exist (or space with width > 0)
            for cp, gname in existing_cmap.items():
                if gname in non_empty:
                    code_to_gname[cp] = gname
                elif cp in (32, 160) and hmtx and gname in hmtx.metrics and hmtx[gname][0] > 0:
                    code_to_gname[cp] = gname

            # 2. Supplement or rebuild from PDF /ToUnicode + /CIDToGIDMap
            tu_map = self._extract_tounicode_map(xref)
            if tu_map:
                cid_to_gid = self._extract_cid_to_gid_map(xref)
                for cid, uni in tu_map.items():
                    if len(uni) != 1:
                        continue
                    cp = ord(uni)
                    gid = cid_to_gid.get(cid, cid) if cid_to_gid is not None else cid
                    if 0 <= gid < len(gorder):
                        gname = gorder[gid]
                        has_outline = gname in non_empty
                        is_space = cp in (32, 160) and hmtx and gname in hmtx.metrics and hmtx[gname][0] > 0
                        if has_outline or is_space:
                            code_to_gname.setdefault(cp, gname)

            # Ensure standard ASCII space (32) works if NBSP (160) was mapped or vice versa
            if 160 in code_to_gname and 32 not in code_to_gname:
                code_to_gname[32] = code_to_gname[160]
            elif 32 in code_to_gname and 160 not in code_to_gname:
                code_to_gname[160] = code_to_gname[32]

            if code_to_gname and (not existing_cmap or len(code_to_gname) > len(existing_cmap)):
                tt["cmap"] = _build_cmap_table(code_to_gname)
                out = io.BytesIO()
                tt.save(out)
                tt.close()
                return out.getvalue(), set(code_to_gname.keys())

            tt.close()
            return buf, set(code_to_gname.keys())
        except Exception:
            return buf, set()

    def resolve_span_font(
        self, page: pymupdf.Page, span_font_name: str, span_text: str, span_flags: int = 0
    ) -> Optional[ResolvedFont]:
        """Find the exact font xref on the page (or document) matching a text span."""
        page_fonts = page.get_fonts(full=True)
        norm_target = normalize_font_key(span_font_name)

        matching_xrefs: List[Tuple[int, str]] = []
        for f_info in page_fonts:
            xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
            if normalize_font_key(basefont) == norm_target:
                matching_xrefs.append((xref, basefont))

        if not matching_xrefs:
            # Partial match (e.g. 'Georgia' vs 'Georgia Regular')
            for f_info in page_fonts:
                xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
                nk = normalize_font_key(basefont)
                if norm_target and (norm_target in nk or nk in norm_target):
                    matching_xrefs.append((xref, basefont))

        best_rf: Optional[ResolvedFont] = None
        best_hits = -1
        for xref, basefont in matching_xrefs:
            rf = self.get_resolved_font(xref, basefont, span_flags)
            if not rf:
                continue
            hits = sum(1 for ch in span_text if rf.has_char(ch))
            if hits > best_hits:
                best_hits = hits
                best_rf = rf
            if hits == len(span_text):
                return rf

        return best_rf

    def find_peer_font_with_char(self, base_font_name: str, ch: str, span_flags: int) -> Optional[ResolvedFont]:
        """Check if another xref in the SAME PDF (same font family) contains a missing subset character."""
        target_k = normalize_font_key(base_font_name)
        for p_idx in range(len(self.doc)):
            for f_info in self.doc[p_idx].get_fonts(full=True):
                xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
                if normalize_font_key(basefont) == target_k:
                    rf = self.get_resolved_font(xref, basefont, span_flags)
                    if rf and rf.has_char(ch):
                        return rf
        return None

    def resolve_font_by_key(self, page: pymupdf.Page, font_key: str) -> Optional[ResolvedFont]:
        """Resolve a document font identified by 'xref_<n>'."""
        if font_key.startswith("xref_"):
            try:
                target_xref = int(font_key.split("_", 1)[1])
            except ValueError:
                return None
            for f_info in page.get_fonts(full=True):
                xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
                if xref == target_xref:
                    return self.get_resolved_font(xref, basefont, 0)
            for p_idx in range(len(self.doc)):
                for f_info in self.doc[p_idx].get_fonts(full=True):
                    xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
                    if xref == target_xref:
                        return self.get_resolved_font(xref, basefont, 0)
        return None

    def find_family_variant_in_doc(
        self, base_family: str, is_bold: bool, is_italic: bool, required_chars: str = ""
    ) -> Optional[ResolvedFont]:
        """Find an embedded/std14 font in the PDF matching base_family + exact bold/italic."""
        target_fam_k = normalize_font_key(strip_style_suffixes(base_family))
        if not target_fam_k:
            return None

        best_rf: Optional[ResolvedFont] = None
        best_hits = -1
        for p_idx in range(len(self.doc)):
            for f_info in self.doc[p_idx].get_fonts(full=True):
                xref, _ext, _ftype, basefont, _refname, _enc, _ = f_info
                fam_k = normalize_font_key(strip_style_suffixes(basefont))
                if fam_k != target_fam_k:
                    continue
                fb, fi = infer_font_styles(basefont, 0)
                if fb != is_bold or fi != is_italic:
                    continue
                rf = self.get_resolved_font(xref, basefont, (16 if fb else 0) | (2 if fi else 0))
                if not rf:
                    continue
                hits = sum(1 for ch in required_chars if rf.has_char(ch)) if required_chars else 0
                if hits > best_hits:
                    best_hits = hits
                    best_rf = rf
                if required_chars and hits == len(required_chars):
                    return rf
        return best_rf

    def plan_styled_runs(
        self,
        page: pymupdf.Page,
        primary_font: Optional[ResolvedFont],
        orig_font_name: str,
        orig_flags: int,
        text: str,
        font_choice: str = "__original__",
        target_bold: Optional[bool] = None,
        target_italic: Optional[bool] = None,
    ) -> Tuple[List[dict], dict]:
        """Plan text runs respecting optional font_choice and bold/italic overrides.

        When font_choice == '__original__' and bold/italic match the original span,
        delegates directly to plan_text_runs so zero font change occurs.
        """
        orig_bold, orig_italic = infer_font_styles(orig_font_name, orig_flags)
        want_bold = orig_bold if target_bold is None else bool(target_bold)
        want_italic = orig_italic if target_italic is None else bool(target_italic)

        if font_choice == "__original__" and want_bold == orig_bold and want_italic == orig_italic:
            runs, report = self.plan_text_runs(page, primary_font, orig_font_name, orig_flags, text)
            for r in runs:
                r.setdefault("synth_bold", False)
                r.setdefault("synth_italic", False)
            return runs, report

        chosen_rf: Optional[ResolvedFont] = None
        chosen_std_code: Optional[str] = None
        chosen_sys: Optional[SystemFontEntry] = None
        family_label = strip_subset_prefix(orig_font_name)

        if font_choice == "__original__":
            base_fam = strip_style_suffixes(primary_font.pdf_name if primary_font else orig_font_name)
            family_label = base_fam
            doc_var = self.find_family_variant_in_doc(base_fam, want_bold, want_italic, text)
            if doc_var and (
                all(doc_var.has_char(ch) or ch in (" ", "\xa0") for ch in text)
                or SYSTEM_FONTS.find_match(base_fam, is_bold=want_bold, is_italic=want_italic) is not None
            ):
                chosen_rf = doc_var
            else:
                if primary_font and primary_font.is_standard14:
                    chosen_std_code = std14_code_for_family(base_fam, want_bold, want_italic)
                if not chosen_std_code:
                    sm = SYSTEM_FONTS.find_match(
                        base_fam,
                        is_bold=want_bold,
                        is_italic=want_italic,
                        is_serif=bool(orig_flags & 4),
                        is_mono=bool(orig_flags & 8),
                    )
                    if sm and sm.is_bold == want_bold and sm.is_italic == want_italic:
                        chosen_sys = sm
                    elif primary_font and (
                        (want_bold and not orig_bold) or (want_italic and not orig_italic)
                    ):
                        chosen_rf = primary_font
                    elif sm:
                        chosen_sys = sm
                    else:
                        chosen_rf = primary_font

        elif font_choice.startswith("doc:"):
            doc_key = font_choice[4:]
            doc_rf = self.resolve_font_by_key(page, doc_key)
            if doc_rf:
                family_label = doc_rf.pdf_name
                fb, fi = infer_font_styles(doc_rf.pdf_name, doc_rf.flags)
                if fb == want_bold and fi == want_italic:
                    chosen_rf = doc_rf
                else:
                    base_fam = strip_style_suffixes(doc_rf.pdf_name)
                    doc_var = self.find_family_variant_in_doc(base_fam, want_bold, want_italic, text)
                    if doc_var:
                        chosen_rf = doc_var
                    elif doc_rf.is_standard14:
                        chosen_std_code = std14_code_for_family(base_fam, want_bold, want_italic)
                    else:
                        sm = SYSTEM_FONTS.find_match(base_fam, is_bold=want_bold, is_italic=want_italic)
                        if sm and sm.is_bold == want_bold and sm.is_italic == want_italic:
                            chosen_sys = sm
                        else:
                            chosen_rf = doc_rf

        elif font_choice.startswith("std:"):
            fam = font_choice[4:]
            family_label = fam
            chosen_std_code = std14_code_for_family(fam, want_bold, want_italic) or "helv"

        else:
            fam = font_choice[4:] if font_choice.startswith("sys:") else font_choice
            family_label = fam
            sm = SYSTEM_FONTS.find_match(fam, is_bold=want_bold, is_italic=want_italic)
            if sm:
                chosen_sys = sm
            else:
                chosen_std_code = std14_code_for_family(fam, want_bold, want_italic) or "helv"

        if chosen_rf is not None:
            rf_bold, rf_italic = infer_font_styles(chosen_rf.pdf_name, chosen_rf.flags)
            synth_b = want_bold and not rf_bold
            synth_i = want_italic and not rf_italic
            eff_flags = (chosen_rf.flags & ~18) | (16 if want_bold else 0) | (2 if want_italic else 0)
            runs, report = self.plan_text_runs(page, chosen_rf, chosen_rf.pdf_name, eff_flags, text)
            for r in runs:
                r["synth_bold"] = synth_b
                r["synth_italic"] = synth_i
            if font_choice != "__original__":
                report["exact_font_preserved"] = False
                if not report.get("unsupported_chars"):
                    report["font_status"] = "fallback"
                    if not report.get("fallback_font"):
                        report["fallback_font"] = chosen_rf.pdf_name
            return runs, report

        if chosen_std_code is not None:
            std_font = pymupdf.Font(chosen_std_code)
            std_rf = ResolvedFont(
                xref=0,
                pdf_name=std_font.name,
                raw_basefont=std_font.name,
                is_standard14=True,
                builtin_name=chosen_std_code,
                pymupdf_font=std_font,
                flags=(16 if want_bold else 0) | (2 if want_italic else 0),
            )
            runs, report = self.plan_text_runs(page, std_rf, std_font.name, std_rf.flags, text)
            for r in runs:
                r["synth_bold"] = False
                r["synth_italic"] = False
            if font_choice != "__original__":
                report["exact_font_preserved"] = False
                if not report.get("unsupported_chars"):
                    report["font_status"] = "fallback"
                    if not report.get("fallback_font"):
                        report["fallback_font"] = std_font.name
            return runs, report

        if chosen_sys is not None:
            sf = SYSTEM_FONTS.get_pymupdf_font(chosen_sys)
            sf_buf = SYSTEM_FONTS.get_font_buffer(chosen_sys)
            synth_b = want_bold and not chosen_sys.is_bold
            synth_i = want_italic and not chosen_sys.is_italic
            runs: List[dict] = []
            used_modes: Set[str] = set()
            missing_chars: List[str] = []
            unsupported_chars: List[str] = []
            fb_label: Optional[str] = None
            is_serif_sys = bool(orig_flags & 4) or ("serif" in chosen_sys.family.lower())

            for ch in text:
                if ch in ("\n", "\r", "\t"):
                    info = {
                        "mode": "system_match",
                        "font": sf,
                        "builtin_name": None,
                        "font_buffer": sf_buf,
                        "font_path": chosen_sys.path,
                        "label": chosen_sys.full_name,
                        "synth_bold": synth_b,
                        "synth_italic": synth_i,
                    }
                    used_modes.add("system_match")
                elif ch in (" ", "\xa0") or sf.has_glyph(ord(ch)):
                    info = {
                        "mode": "system_match",
                        "font": sf,
                        "builtin_name": None,
                        "font_buffer": sf_buf,
                        "font_path": chosen_sys.path,
                        "label": chosen_sys.full_name,
                        "synth_bold": synth_b,
                        "synth_italic": synth_i,
                    }
                    used_modes.add("system_match")
                else:
                    missing_chars.append(ch)
                    used_modes.add("fallback")
                    um = None
                    if is_bengali_char(ch):
                        um = SYSTEM_FONTS.find_bengali_font(
                            is_serif=is_serif_sys, is_bold=want_bold, required_chars=ch
                        )
                    if not um:
                        for uni_probe in ("Noto Sans Bengali", "Segoe UI", "Arial", "Cambria", "Nirmala UI"):
                            um = SYSTEM_FONTS.find_match(
                                uni_probe, is_bold=want_bold, is_italic=want_italic, required_chars=ch
                            )
                            if um:
                                break
                    if um:
                        uf = SYSTEM_FONTS.get_pymupdf_font(um)
                        fb_label = um.family if "noto" in um.family.lower() else um.full_name
                        info = {
                            "mode": "fallback",
                            "font": uf,
                            "builtin_name": None,
                            "font_buffer": SYSTEM_FONTS.get_font_buffer(um),
                            "font_path": um.path,
                            "label": um.full_name,
                            "synth_bold": want_bold and not um.is_bold,
                            "synth_italic": want_italic and not um.is_italic,
                        }
                    else:
                        fb_code = ("hebi" if want_italic else "hebo") if want_bold else ("heit" if want_italic else "helv")
                        fb_f = pymupdf.Font(fb_code)
                        if fb_f.has_glyph(ord(ch)):
                            fb_label = fb_f.name
                        else:
                            unsupported_chars.append(ch)
                        info = {
                            "mode": "fallback",
                            "font": fb_f,
                            "builtin_name": fb_code,
                            "font_buffer": None,
                            "font_path": None,
                            "label": fb_f.name,
                            "synth_bold": False,
                            "synth_italic": False,
                        }
                if (
                    runs
                    and runs[-1]["mode"] == info["mode"]
                    and runs[-1]["label"] == info["label"]
                    and runs[-1]["builtin_name"] == info["builtin_name"]
                ):
                    runs[-1]["text"] += ch
                else:
                    runs.append({**info, "text": ch})

            for r in runs:
                r["needs_shaping"] = needs_complex_shaping(r["text"])

            font_status = "unsupported" if unsupported_chars else "fallback"
            report = {
                "exact_font_preserved": False,
                "font_status": font_status,
                "primary_font": chosen_sys.family if "noto" in chosen_sys.family.lower() else chosen_sys.full_name,
                "modes_used": sorted(used_modes),
                "missing_from_subset": sorted(set(missing_chars)),
                "unsupported_chars": sorted(set(unsupported_chars)),
                "matched_system_font": chosen_sys.full_name,
                "fallback_font": fb_label or (chosen_sys.family if "noto" in chosen_sys.family.lower() else chosen_sys.full_name),
                "bengali_used": any(is_bengali_char(c) for c in text),
            }
            return runs, report

        eff_flags = (orig_flags & ~18) | (16 if want_bold else 0) | (2 if want_italic else 0)
        runs, report = self.plan_text_runs(page, primary_font, family_label, eff_flags, text)
        for r in runs:
            r["synth_bold"] = want_bold and not orig_bold
            r["synth_italic"] = want_italic and not orig_italic
        return runs, report

    def plan_text_runs(
        self,
        page: pymupdf.Page,
        primary_font: Optional[ResolvedFont],
        font_name: str,
        span_flags: int,
        text: str,
    ) -> Tuple[List[dict], dict]:
        """Split edited text into contiguous font runs, locking to exact PDF font wherever possible.

        Returns (runs, font_report) where each run is:
          {'text': str, 'mode': 'embedded'|'std14'|'peer_subset'|'system_match'|'fallback',
           'font': pymupdf.Font, 'builtin_name': str|None, 'font_buffer': bytes|None,
           'font_path': str|None, 'needs_shaping': bool, 'label': str}
        """
        is_serif = bool(span_flags & 4)
        is_mono = bool(span_flags & 8)
        is_bold = bool(span_flags & 16)
        is_italic = bool(span_flags & 2)

        sys_match: Optional[SystemFontEntry] = None
        sys_match_checked = False
        bn_match: Optional[SystemFontEntry] = None
        bn_match_checked = False
        missing_chars: List[str] = []
        unsupported_chars: List[str] = []
        used_modes: Set[str] = set()
        fallback_font_label: Optional[str] = None
        matched_sys_label: Optional[str] = None

        def get_sys_match() -> Optional[SystemFontEntry]:
            nonlocal sys_match, sys_match_checked
            if not sys_match_checked:
                sys_match_checked = True
                sys_match = SYSTEM_FONTS.find_match(
                    font_name, is_bold=is_bold, is_italic=is_italic, is_serif=is_serif, is_mono=is_mono
                )
            return sys_match

        def get_bn_match(ch: str) -> Optional[SystemFontEntry]:
            nonlocal bn_match, bn_match_checked
            if not bn_match_checked:
                bn_match_checked = True
                bn_match = SYSTEM_FONTS.find_bengali_font(is_serif=is_serif, is_bold=is_bold, required_chars=ch)
            return bn_match

        has_any_bn = any(is_bengali_char(c) for c in text)
        prefer_bn_entry = get_bn_match("ব") if has_any_bn else None

        def pick_char_font(ch: str) -> Tuple[str, dict]:
            nonlocal fallback_font_label, matched_sys_label
            if ch in ("\n", "\r", "\t"):
                if primary_font:
                    mode = "std14" if primary_font.is_standard14 else "embedded"
                    used_modes.add(mode)
                    return ch, {
                        "mode": mode,
                        "font": primary_font.pymupdf_font,
                        "builtin_name": primary_font.builtin_name,
                        "font_buffer": primary_font.font_buffer,
                        "font_path": None,
                        "label": primary_font.pdf_name,
                    }

            # Keep shared spaces/punctuation in the Bengali shaped run when primary lacks Bengali
            if (
                has_any_bn
                and prefer_bn_entry is not None
                and (not primary_font or not primary_font.has_char("ব"))
                and ch in (" ", "\xa0", "-", "—", "–", ",", ".", ":", ";", "(", ")", "/", "!")
            ):
                bf = SYSTEM_FONTS.get_pymupdf_font(prefer_bn_entry)
                if ch in (" ", "\xa0") or bf.has_glyph(ord(ch)):
                    if not (primary_font and primary_font.has_char(ch)):
                        missing_chars.append(ch)
                    used_modes.add("fallback")
                    fallback_font_label = prefer_bn_entry.family
                    return ch, {
                        "mode": "fallback",
                        "font": bf,
                        "builtin_name": None,
                        "font_buffer": SYSTEM_FONTS.get_font_buffer(prefer_bn_entry),
                        "font_path": prefer_bn_entry.path,
                        "label": prefer_bn_entry.full_name,
                    }

            # 1. Exact primary embedded / std14 font from this span
            if primary_font and primary_font.has_char(ch):
                mapped = primary_font.map_char_for_insert(ch)
                mode = "std14" if primary_font.is_standard14 else "embedded"
                used_modes.add(mode)
                return mapped, {
                    "mode": mode,
                    "font": primary_font.pymupdf_font,
                    "builtin_name": primary_font.builtin_name,
                    "font_buffer": primary_font.font_buffer,
                    "font_path": None,
                    "label": primary_font.pdf_name,
                }

            # 2. Another subset xref of the exact same font inside this PDF
            peer = self.find_peer_font_with_char(font_name, ch, span_flags)
            if peer:
                mapped = peer.map_char_for_insert(ch)
                used_modes.add("peer_subset")
                return mapped, {
                    "mode": "peer_subset",
                    "font": peer.pymupdf_font,
                    "builtin_name": peer.builtin_name,
                    "font_buffer": peer.font_buffer,
                    "font_path": None,
                    "label": peer.pdf_name,
                }

            # 3. Exact matching installed system font (e.g., Georgia.ttf for subsetted Georgia)
            sm = get_sys_match()
            if sm:
                sf = SYSTEM_FONTS.get_pymupdf_font(sm)
                if sf.has_glyph(ord(ch)):
                    missing_chars.append(ch)
                    used_modes.add("system_match")
                    matched_sys_label = sm.full_name
                    return ch, {
                        "mode": "system_match",
                        "font": sf,
                        "builtin_name": None,
                        "font_buffer": SYSTEM_FONTS.get_font_buffer(sm),
                        "font_path": sm.path,
                        "label": sm.full_name,
                    }

            # 4. Bengali / Indic font fallback (bundled Noto Sans/Serif Bengali first)
            missing_chars.append(ch)
            used_modes.add("fallback")
            if is_bengali_char(ch):
                bm = get_bn_match(ch)
                if bm:
                    bf = SYSTEM_FONTS.get_pymupdf_font(bm)
                    if bf.has_glyph(ord(ch)):
                        fallback_font_label = bm.family
                        return ch, {
                            "mode": "fallback",
                            "font": bf,
                            "builtin_name": None,
                            "font_buffer": SYSTEM_FONTS.get_font_buffer(bm),
                            "font_path": bm.path,
                            "label": bm.full_name,
                        }

            # 5. Style-matched Standard 14 fallback (keeping serif/mono + bold/italic)
            if is_mono:
                fb_code = ("cobi" if is_italic else "cobo") if is_bold else ("coit" if is_italic else "cour")
            elif is_serif:
                fb_code = ("tibi" if is_italic else "tibo") if is_bold else ("tiit" if is_italic else "tiro")
            else:
                fb_code = ("hebi" if is_italic else "hebo") if is_bold else ("heit" if is_italic else "helv")
            fb_font = pymupdf.Font(fb_code)
            if fb_font.has_glyph(ord(ch)):
                fallback_font_label = fb_font.name
                return ch, {
                    "mode": "fallback",
                    "font": fb_font,
                    "builtin_name": fb_code,
                    "font_buffer": None,
                    "font_path": None,
                    "label": fb_font.name,
                }

            # 6. Unicode fallback (Noto Bengali, Segoe UI, Arial, Cambria, Nirmala UI)
            for uni_probe in ("Noto Sans Bengali", "Segoe UI", "Arial", "Cambria", "Nirmala UI"):
                um = SYSTEM_FONTS.find_match(uni_probe, is_bold=is_bold, is_italic=is_italic, required_chars=ch)
                if um:
                    uf = SYSTEM_FONTS.get_pymupdf_font(um)
                    fallback_font_label = um.family if "noto" in um.family.lower() else um.full_name
                    return ch, {
                        "mode": "fallback",
                        "font": uf,
                        "builtin_name": None,
                        "font_buffer": SYSTEM_FONTS.get_font_buffer(um),
                        "font_path": um.path,
                        "label": um.full_name,
                    }

            unsupported_chars.append(ch)
            fallback_font_label = fb_font.name
            return ch, {
                "mode": "fallback",
                "font": fb_font,
                "builtin_name": fb_code,
                "font_buffer": None,
                "font_path": None,
                "label": fb_font.name,
            }

        runs: List[dict] = []
        for ch in text:
            mapped_ch, info = pick_char_font(ch)
            if (
                runs
                and runs[-1]["mode"] == info["mode"]
                and runs[-1]["label"] == info["label"]
                and runs[-1]["builtin_name"] == info["builtin_name"]
            ):
                runs[-1]["text"] += mapped_ch
            else:
                runs.append({**info, "text": mapped_ch})

        for r in runs:
            r["needs_shaping"] = needs_complex_shaping(r["text"])

        exact_only = (used_modes <= {"embedded", "std14", "peer_subset"}) and not unsupported_chars
        if unsupported_chars:
            font_status = "unsupported"
        elif exact_only:
            font_status = "exact"
        else:
            font_status = "fallback"

        report = {
            "exact_font_preserved": exact_only,
            "font_status": font_status,
            "primary_font": primary_font.pdf_name if primary_font else strip_subset_prefix(font_name),
            "modes_used": sorted(used_modes),
            "missing_from_subset": sorted(set(missing_chars)),
            "unsupported_chars": sorted(set(unsupported_chars)),
            "matched_system_font": matched_sys_label if "system_match" in used_modes else None,
            "fallback_font": fallback_font_label if "fallback" in used_modes else None,
            "bengali_used": has_any_bn,
        }
        return runs, report
