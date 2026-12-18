"""Word (.docx) input adapter supporting monolingual and bilingual manuscripts with tables & embedded images."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import slugify
from ..schema import (
    BiText,
    FigureBlock,
    HeadingBlock,
    PaperDocument,
    ParagraphBlock,
    ReferenceListBlock,
    TableBlock,
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _detect_lang(text: str) -> str:
    cjk = len(_CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk > latin * 0.25 and cjk >= 12 else "en"


@dataclass
class _ParsedDocx:
    title: str = "Untitled Word Manuscript"
    highlights: list[str] = field(default_factory=list)
    abstract: str = ""
    keywords: str = ""
    elements: list[tuple[str, object]] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    ref_heading: str = "References"
    all_text: str = ""


def _extract_images_from_paragraph(para, doc_part) -> list[str]:
    """Extract inline embedded images inside a python-docx paragraph as Base64 data URIs."""
    uris: list[str] = []
    # Search for DrawingML blip elements (`r:embed`)
    blips = para._element.xpath(".//*[local-name()='blip']")
    for blip in blips:
        r_id = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        if not r_id or r_id not in doc_part.rels:
            continue
        rel = doc_part.rels[r_id]
        try:
            blob = rel.target_part.blob
            ctype = rel.target_part.content_type or "image/png"
            b64 = base64.b64encode(blob).decode("ascii")
            uris.append(f"data:{ctype};base64,{b64}")
        except Exception:
            continue
    return uris


def _parse_single_docx(docx_path: Path) -> _ParsedDocx:
    try:
        from docx import Document
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise ImportError(
            "Word (.docx) import requires `python-docx`. Install it via: pip install python-docx"
        ) from exc

    document = Document(str(docx_path))
    parsed = _ParsedDocx()
    all_chunks: list[str] = []
    section_mode = "body"  # body | highlights | abstract | references
    found_title = False
    pending_table_caption = ""
    pending_fig_uris: list[str] = []

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, document)
            txt = para.text.strip()
            style_name = (para.style.name if para.style else "").lower()
            img_uris = _extract_images_from_paragraph(para, document.part)

            if img_uris:
                if txt:
                    for u in img_uris:
                        parsed.elements.append(("figure", (u, txt)))
                else:
                    pending_fig_uris.extend(img_uris)
                continue

            if not txt:
                continue

            all_chunks.append(txt)

            # Attach caption to immediately preceding embedded image
            if pending_fig_uris:
                for idx_u, u in enumerate(pending_fig_uris):
                    parsed.elements.append(("figure", (u, txt if idx_u == len(pending_fig_uris) - 1 else "")))
                pending_fig_uris.clear()
                continue

            # Title detection
            if not found_title and ("title" in style_name or style_name == "heading 0"):
                parsed.title = txt
                found_title = True
                continue

            # Headings
            h_m = re.match(r"heading\s*(\d+)", style_name)
            if h_m:
                lvl = int(h_m.group(1))
                low = txt.lower()
                if lvl == 1 and not found_title:
                    parsed.title = txt
                    found_title = True
                    continue
                if any(k in low for k in ("highlights", "研究亮点")):
                    section_mode = "highlights"
                    continue
                if any(k in low for k in ("abstract", "摘要")):
                    section_mode = "abstract"
                    continue
                if any(k in low for k in ("references", "参考文献")):
                    section_mode = "references"
                    parsed.ref_heading = txt
                    continue
                section_mode = "body"
                html_lvl = min(max(lvl + 1 if lvl == 1 else lvl, 2), 4)
                parsed.elements.append(("heading", (html_lvl, txt)))
                continue

            if not found_title:
                parsed.title = txt
                found_title = True
                continue

            # Keywords detection
            kw_m = re.match(r"^(?:Keywords|关键词)\s*[:：]\s*(.+)$", txt, re.I)
            if kw_m:
                parsed.keywords = kw_m.group(1).strip()
                continue

            if section_mode == "highlights":
                parsed.highlights.append(re.sub(r"^[•\-*]\s*", "", txt))
                continue
            if section_mode == "abstract":
                parsed.abstract = (parsed.abstract + "\n\n" + txt).strip() if parsed.abstract else txt
                continue
            if section_mode == "references":
                parsed.references.append(txt)
                continue

            if re.match(r"^(?:Table|表)\s*[A-Za-z0-9.\-]+[.:：]?", txt, re.I):
                pending_table_caption = txt
                continue

            parsed.elements.append(("paragraph", txt))

        elif isinstance(child, CT_Tbl):
            # Flush any uncaptioned figures before table
            for u in pending_fig_uris:
                parsed.elements.append(("figure", (u, "")))
            pending_fig_uris.clear()

            tbl = Table(child, document)
            matrix = [[cell.text.strip().replace("\n", " ") for cell in row.cells] for row in tbl.rows]
            if not matrix:
                continue
            headers = matrix[0]
            rows = matrix[1:]
            parsed.elements.append(("table", (pending_table_caption, headers, rows)))
            pending_table_caption = ""

    for u in pending_fig_uris:
        parsed.elements.append(("figure", (u, "")))

    parsed.all_text = "\n".join(all_chunks)
    return parsed


def load_docx_document(
    primary_path: Path,
    zh_path: Path | None = None,
    storage_key: str | None = None,
) -> PaperDocument:
    """Load a monolingual or bilingual Word (.docx) manuscript into PaperDocument IR."""
    primary_path = Path(primary_path).resolve()
    p_main = _parse_single_docx(primary_path)

    if zh_path is not None:
        zh_path = Path(zh_path).resolve()
        p_zh = _parse_single_docx(zh_path)
        doc = _merge_bilingual_docx(p_main, p_zh, primary_path, zh_path, storage_key)
    else:
        lang = _detect_lang(p_main.all_text)
        doc = _build_monolingual_docx(p_main, lang, primary_path, storage_key)

    doc.detect_language_profile()
    return doc


def _bi(val: str, lang: str) -> BiText:
    return BiText(zh=val) if lang == "zh" else BiText(en=val)


def _build_monolingual_docx(
    parsed: _ParsedDocx,
    lang: str,
    src_path: Path,
    storage_key: str | None,
) -> PaperDocument:
    blocks = []
    sec_i = para_i = fig_i = tbl_i = 0
    cur_sec = "Body"

    for kind, val in parsed.elements:
        if kind == "heading":
            lvl, htxt = val  # type: ignore[misc]
            sec_i += 1
            cur_sec = htxt
            blocks.append(
                HeadingBlock(
                    bid=f"h-{sec_i}",
                    level=lvl,
                    text=_bi(htxt, lang),
                    anchor_id=f"sec-{sec_i}" if lvl == 2 else f"sub-{sec_i}",
                    sec_label=htxt,
                )
            )
        elif kind == "paragraph":
            para_i += 1
            blocks.append(ParagraphBlock(bid=f"p-{para_i}", text=_bi(str(val), lang), sec_label=f"{cur_sec} (¶{para_i})"))
        elif kind == "figure":
            uri, cap = val  # type: ignore[misc]
            fig_i += 1
            lbl = f"图 {fig_i}" if lang == "zh" else f"Fig. {fig_i}"
            blocks.append(
                FigureBlock(
                    bid=f"fig-{fig_i}",
                    image_path="",
                    label=_bi(lbl, lang),
                    caption=_bi(cap, lang),
                    sec_label=lbl,
                    embedded_data_uri=uri,
                )
            )
        elif kind == "table":
            cap, headers, rows = val  # type: ignore[misc]
            tbl_i += 1
            t_lbl = f"表 {tbl_i}" if lang == "zh" else f"Table {tbl_i}"
            blocks.append(
                TableBlock(
                    bid=f"table-{tbl_i}",
                    caption=_bi(cap, lang),
                    headers_en=headers if lang == "en" else [],
                    headers_zh=headers if lang == "zh" else [],
                    rows_en=rows if lang == "en" else [],
                    rows_zh=rows if lang == "zh" else None,
                    sec_label=t_lbl,
                )
            )

    if parsed.references:
        blocks.append(
            ReferenceListBlock(
                bid="references",
                heading=_bi(parsed.ref_heading, lang),
                anchor_id="references",
                items=parsed.references,
            )
        )

    slug = slugify(src_path.stem)
    return PaperDocument(
        title=_bi(parsed.title, lang),
        highlights=[_bi(h, lang) for h in parsed.highlights],
        abstract=_bi(parsed.abstract, lang),
        keywords=_bi(parsed.keywords, lang),
        blocks=blocks,
        is_bilingual=False,
        primary_lang=lang,
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=src_path.stem,
        source_info={"format": "docx", "source": str(src_path)},
    )


def _merge_bilingual_docx(
    en_p: _ParsedDocx,
    zh_p: _ParsedDocx,
    en_path: Path,
    zh_path: Path,
    storage_key: str | None,
) -> PaperDocument:
    zh_by_kind: dict[str, list[object]] = {}
    for k, v in zh_p.elements:
        zh_by_kind.setdefault(k, []).append(v)
    cursors: dict[str, int] = {}

    def _next(kind: str) -> object | None:
        arr = zh_by_kind.get(kind, [])
        i = cursors.get(kind, 0)
        if i < len(arr):
            cursors[kind] = i + 1
            return arr[i]
        return None

    blocks = []
    sec_i = para_i = fig_i = tbl_i = 0
    cur_sec = "Body"

    for kind, val in en_p.elements:
        if kind == "heading":
            lvl, h_en = val  # type: ignore[misc]
            zh_item = _next("heading")
            h_zh = zh_item[1] if isinstance(zh_item, tuple) else ""
            sec_i += 1
            cur_sec = f"{h_en} / {h_zh}" if h_zh else h_en
            blocks.append(
                HeadingBlock(
                    bid=f"h-{sec_i}",
                    level=lvl,
                    text=BiText(en=h_en, zh=h_zh),
                    anchor_id=f"sec-{sec_i}" if lvl == 2 else f"sub-{sec_i}",
                    sec_label=cur_sec,
                )
            )
        elif kind == "paragraph":
            para_i += 1
            p_zh = str(_next("paragraph") or "")
            blocks.append(ParagraphBlock(bid=f"p-{para_i}", text=BiText(en=str(val), zh=p_zh), sec_label=f"{cur_sec} (¶{para_i})"))
        elif kind == "figure":
            uri, cap_en = val  # type: ignore[misc]
            zh_fig = _next("figure")
            cap_zh = zh_fig[1] if isinstance(zh_fig, tuple) else ""
            fig_i += 1
            blocks.append(
                FigureBlock(
                    bid=f"fig-{fig_i}",
                    image_path="",
                    label=BiText(en=f"Fig. {fig_i}", zh=f"图 {fig_i}"),
                    caption=BiText(en=cap_en, zh=cap_zh),
                    sec_label=f"Fig. {fig_i}",
                    embedded_data_uri=uri,
                )
            )
        elif kind == "table":
            cap_en, hdr_en, rows_en = val  # type: ignore[misc]
            zh_tbl = _next("table")
            if isinstance(zh_tbl, tuple):
                cap_zh, hdr_zh, rows_zh = zh_tbl
            else:
                cap_zh, hdr_zh, rows_zh = "", [], None
            tbl_i += 1
            blocks.append(
                TableBlock(
                    bid=f"table-{tbl_i}",
                    caption=BiText(en=cap_en, zh=cap_zh),
                    headers_en=hdr_en,
                    headers_zh=hdr_zh,
                    rows_en=rows_en,
                    rows_zh=rows_zh,
                    sec_label=f"Table {tbl_i}",
                )
            )

    if en_p.references or zh_p.references:
        blocks.append(
            ReferenceListBlock(
                bid="references",
                heading=BiText(en=en_p.ref_heading or "References", zh=zh_p.ref_heading or "参考文献"),
                anchor_id="references",
                items=en_p.references or zh_p.references,
            )
        )

    n_hl = max(len(en_p.highlights), len(zh_p.highlights))
    highlights = [
        BiText(
            en=en_p.highlights[i] if i < len(en_p.highlights) else "",
            zh=zh_p.highlights[i] if i < len(zh_p.highlights) else "",
        )
        for i in range(n_hl)
    ]

    slug = slugify(en_path.stem)
    return PaperDocument(
        title=BiText(en=en_p.title, zh=zh_p.title),
        highlights=highlights,
        abstract=BiText(en=en_p.abstract, zh=zh_p.abstract),
        keywords=BiText(en=en_p.keywords, zh=zh_p.keywords),
        blocks=blocks,
        is_bilingual=True,
        primary_lang="en",
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=en_path.stem,
        source_info={"format": "docx_bilingual", "en": str(en_path), "zh": str(zh_path)},
    )
