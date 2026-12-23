"""Word (.docx) input adapter supporting monolingual and bilingual manuscripts with
tables, embedded images, OMML equations, Word Track Changes, and Word Comments."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import slugify
from ..schema import (
    BiText,
    EquationBlock,
    FigureBlock,
    HeadingBlock,
    PaperDocument,
    ParagraphBlock,
    ReferenceListBlock,
    TableBlock,
)
from .docx_xml_utils import (
    DocxCommentMeta,
    ParagraphCommentAnchor,
    extract_paragraph_rich,
    extract_table_cell_rich,
    load_docx_comments_meta,
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _detect_lang(text: str) -> str:
    cjk = len(_CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk > latin * 0.25 and cjk >= 12 else "en"


@dataclass
class _RichItem:
    text: str
    orig_text: str | None = None
    comments: list[ParagraphCommentAnchor] = field(default_factory=list)


@dataclass
class _ParsedDocx:
    title: _RichItem = field(default_factory=lambda: _RichItem("Untitled Word Manuscript"))
    highlights: list[_RichItem] = field(default_factory=list)
    abstract: list[_RichItem] = field(default_factory=list)
    keywords: _RichItem = field(default_factory=lambda: _RichItem(""))
    elements: list[tuple[str, Any]] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    ref_heading: str = "References"
    all_text: str = ""
    comments_meta: dict[str, DocxCommentMeta] = field(default_factory=dict)


def _extract_images_from_paragraph(para, doc_part) -> list[str]:
    """Extract inline embedded images inside a python-docx paragraph as Base64 data URIs."""
    uris: list[str] = []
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


def _parse_single_docx(docx_path: Path, revision_mode: str = "track") -> _ParsedDocx:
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
    parsed = _ParsedDocx(comments_meta=load_docx_comments_meta(docx_path))
    all_chunks: list[str] = []
    section_mode = "body"  # body | highlights | abstract | references
    found_title = False
    pending_table_caption: _RichItem | None = None
    pending_fig_uris: list[str] = []
    active_comment_ranges: dict[str, list[str]] = {}

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, document)
            rp = extract_paragraph_rich(
                child,
                revision_mode=revision_mode,
                active_comment_ranges=active_comment_ranges,
            )
            txt = rp.text
            style_name = (para.style.name if para.style else "").lower()
            img_uris = _extract_images_from_paragraph(para, document.part)

            if img_uris:
                if txt:
                    cap_item = _RichItem(txt, rp.orig_text, rp.comments)
                    for u in img_uris:
                        parsed.elements.append(("figure", (u, cap_item)))
                else:
                    pending_fig_uris.extend(img_uris)
                continue

            # Pure display equation paragraph (`<m:oMathPara>` with optional equation number like `(1)`)
            if rp.display_equations and (not txt or re.fullmatch(r"[\(\[（]?\d+[a-z]?[\)\]）]?", txt)):
                eq_num = re.sub(r"^[\(\[（]|[\)\]）]$", "", txt).strip() if txt else ""
                for eq_ltx in rp.display_equations:
                    parsed.elements.append(("equation", (eq_ltx, eq_num)))
                continue

            # Mixed paragraph containing both prose and `<m:oMathPara>`
            if rp.display_equations and txt:
                item = _RichItem(txt, rp.orig_text, rp.comments)
                all_chunks.append(txt)
                parsed.elements.append(("paragraph", item))
                for eq_ltx in rp.display_equations:
                    parsed.elements.append(("equation", (eq_ltx, "")))
                continue

            if not txt:
                continue

            all_chunks.append(txt)
            rich_item = _RichItem(txt, rp.orig_text, rp.comments)

            # Attach caption to immediately preceding embedded image
            if pending_fig_uris:
                for idx_u, u in enumerate(pending_fig_uris):
                    parsed.elements.append(
                        ("figure", (u, rich_item if idx_u == len(pending_fig_uris) - 1 else _RichItem("")))
                    )
                pending_fig_uris.clear()
                continue

            # Title detection
            if not found_title and ("title" in style_name or style_name == "heading 0"):
                parsed.title = rich_item
                found_title = True
                continue

            # Headings
            h_m = re.match(r"heading\s*(\d+)", style_name)
            if h_m:
                lvl = int(h_m.group(1))
                low = txt.lower()
                if lvl == 1 and not found_title:
                    parsed.title = rich_item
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
                parsed.elements.append(("heading", (html_lvl, rich_item)))
                continue

            if not found_title:
                parsed.title = rich_item
                found_title = True
                continue

            # Keywords detection
            kw_m = re.match(r"^(?:Keywords|关键词)\s*[:：]\s*(.+)$", txt, re.I)
            if kw_m:
                orig_kw = None
                if rp.orig_text is not None:
                    okm = re.match(r"^(?:Keywords|关键词)\s*[:：]\s*(.+)$", rp.orig_text, re.I)
                    orig_kw = okm.group(1).strip() if okm else rp.orig_text
                parsed.keywords = _RichItem(kw_m.group(1).strip(), orig_kw, rp.comments)
                continue

            if section_mode == "highlights":
                cleaned_hl = re.sub(r"^[•\-*]\s*", "", txt)
                orig_hl = re.sub(r"^[•\-*]\s*", "", rp.orig_text) if rp.orig_text is not None else None
                parsed.highlights.append(_RichItem(cleaned_hl, orig_hl, rp.comments))
                continue
            if section_mode == "abstract":
                parsed.abstract.append(rich_item)
                continue
            if section_mode == "references":
                parsed.references.append(txt)
                continue

            # Require explicit punctuation after table label so prose like "表 1 中的…" or "Table 1 shows…" is never swallowed
            if re.match(r"^(?:Table|表)\s*[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*\s*[.:：](?!\d)", txt, re.I):
                pending_table_caption = rich_item
                continue

            parsed.elements.append(("paragraph", rich_item))

        elif isinstance(child, CT_Tbl):
            for u in pending_fig_uris:
                parsed.elements.append(("figure", (u, _RichItem(""))))
            pending_fig_uris.clear()

            tbl = Table(child, document)
            matrix: list[list[str]] = []
            table_comments: list[ParagraphCommentAnchor] = []
            for row in tbl.rows:
                row_vals: list[str] = []
                for cell in row.cells:
                    c_txt, c_cmts = extract_table_cell_rich(
                        cell._tc,
                        revision_mode=revision_mode,
                        active_comment_ranges=active_comment_ranges,
                    )
                    row_vals.append(c_txt)
                    table_comments.extend(c_cmts)
                matrix.append(row_vals)
            if not matrix:
                continue
            headers = matrix[0]
            rows = matrix[1:]
            cap_item = pending_table_caption or _RichItem("")
            if table_comments:
                cap_item = _RichItem(cap_item.text, cap_item.orig_text, list(cap_item.comments) + table_comments)
            parsed.elements.append(("table", (cap_item, headers, rows)))
            pending_table_caption = None

    for u in pending_fig_uris:
        parsed.elements.append(("figure", (u, _RichItem(""))))

    parsed.all_text = "\n".join(all_chunks)
    return parsed


def _collect_item_review_data(
    item: _RichItem | None,
    bid: str,
    lang: str,
    sec_label: str,
    comments_meta: dict[str, DocxCommentMeta],
    out_baseline: dict[str, str],
    out_comments: list[dict[str, Any]],
    emitted_cids: set[str],
) -> None:
    if item is None:
        return
    if item.orig_text is not None and item.orig_text != item.text:
        out_baseline[f"{bid}::{lang}"] = item.orig_text

    for anchor in item.comments:
        cid = anchor.comment_id
        if cid in emitted_cids or cid not in comments_meta:
            continue
        emitted_cids.add(cid)
        meta = comments_meta[cid]
        if not meta.text.strip():
            continue
        body_txt = f"(回复) {meta.text}" if meta.parent_id else meta.text
        out_comments.append(
            {
                "id": f"word_c_{lang}_{cid}",
                "key": f"{bid}::{lang}",
                "bid": bid,
                "lang": lang,
                "sec": sec_label,
                "tag": "other",
                "author": f"Word · {meta.author}",
                "quote": anchor.quote,
                "text": body_txt,
                "status": meta.status,
                "ts": meta.date or "Word 导入",
            }
        )


def _join_abstract(items: list[_RichItem]) -> tuple[str, str | None, list[ParagraphCommentAnchor]]:
    if not items:
        return "", None, []
    cur = "\n\n".join(it.text for it in items)
    has_orig = any(it.orig_text is not None for it in items)
    orig = "\n\n".join(it.orig_text if it.orig_text is not None else it.text for it in items) if has_orig else None
    cmts = [a for it in items for a in it.comments]
    return cur, orig, cmts


def load_docx_document(
    primary_path: Path,
    zh_path: Path | None = None,
    storage_key: str | None = None,
    revision_mode: str = "track",
) -> PaperDocument:
    """Load a monolingual or bilingual Word (.docx) manuscript into PaperDocument IR."""
    primary_path = Path(primary_path).resolve()
    p_main = _parse_single_docx(primary_path, revision_mode=revision_mode)

    if zh_path is not None:
        zh_path = Path(zh_path).resolve()
        p_zh = _parse_single_docx(zh_path, revision_mode=revision_mode)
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
    sec_i = para_i = eq_i = fig_i = tbl_i = 0
    cur_sec = "Body"
    init_baseline: dict[str, str] = {}
    init_comments: list[dict[str, Any]] = []
    emitted_cids: set[str] = set()

    _collect_item_review_data(
        parsed.title, "title", lang, "Title / 题目",
        parsed.comments_meta, init_baseline, init_comments, emitted_cids,
    )
    for hi, h_item in enumerate(parsed.highlights, 1):
        _collect_item_review_data(
            h_item, f"hl-{hi}", lang, f"Highlight {hi}",
            parsed.comments_meta, init_baseline, init_comments, emitted_cids,
        )
    abs_txt, abs_orig, abs_cmts = _join_abstract(parsed.abstract)
    if abs_txt:
        _collect_item_review_data(
            _RichItem(abs_txt, abs_orig, abs_cmts), "abstract-body", lang, "Abstract / 摘要",
            parsed.comments_meta, init_baseline, init_comments, emitted_cids,
        )
    if parsed.keywords.text:
        _collect_item_review_data(
            parsed.keywords, "keywords", lang, "Keywords / 关键词",
            parsed.comments_meta, init_baseline, init_comments, emitted_cids,
        )

    for kind, val in parsed.elements:
        if kind == "heading":
            lvl, h_item = val
            sec_i += 1
            cur_sec = h_item.text
            bid = f"h-{sec_i}"
            blocks.append(
                HeadingBlock(
                    bid=bid,
                    level=lvl,
                    text=_bi(h_item.text, lang),
                    anchor_id=f"sec-{sec_i}" if lvl == 2 else f"sub-{sec_i}",
                    sec_label=cur_sec,
                )
            )
            _collect_item_review_data(
                h_item, bid, lang, cur_sec,
                parsed.comments_meta, init_baseline, init_comments, emitted_cids,
            )
        elif kind == "paragraph":
            p_item: _RichItem = val
            para_i += 1
            bid = f"p-{para_i}"
            sec_lbl = f"{cur_sec} (¶{para_i})"
            blocks.append(ParagraphBlock(bid=bid, text=_bi(p_item.text, lang), sec_label=sec_lbl))
            _collect_item_review_data(
                p_item, bid, lang, sec_lbl,
                parsed.comments_meta, init_baseline, init_comments, emitted_cids,
            )
        elif kind == "equation":
            eq_ltx, eq_num = val
            eq_i += 1
            blocks.append(
                EquationBlock(
                    bid=f"eq-{eq_i}",
                    latex=eq_ltx,
                    number=eq_num or str(eq_i),
                    sec_label=cur_sec,
                )
            )
        elif kind == "figure":
            uri, cap_item = val
            fig_i += 1
            lbl = f"图 {fig_i}" if lang == "zh" else f"Fig. {fig_i}"
            bid = f"fig-{fig_i}"
            blocks.append(
                FigureBlock(
                    bid=bid,
                    image_path="",
                    label=_bi(lbl, lang),
                    caption=_bi(cap_item.text, lang),
                    sec_label=lbl,
                    embedded_data_uri=uri,
                )
            )
            _collect_item_review_data(
                cap_item, f"{bid}-cap", lang, f"{lbl} Caption",
                parsed.comments_meta, init_baseline, init_comments, emitted_cids,
            )
        elif kind == "table":
            cap_item, headers, rows = val
            tbl_i += 1
            t_lbl = f"表 {tbl_i}" if lang == "zh" else f"Table {tbl_i}"
            bid = f"table-{tbl_i}"
            cap_text = cap_item.text or (t_lbl if cap_item.comments else "")
            blocks.append(
                TableBlock(
                    bid=bid,
                    caption=_bi(cap_text, lang),
                    headers_en=headers if lang == "en" else [],
                    headers_zh=headers if lang == "zh" else [],
                    rows_en=rows if lang == "en" else [],
                    rows_zh=rows if lang == "zh" else None,
                    sec_label=t_lbl,
                )
            )
            _collect_item_review_data(
                cap_item, f"{bid}-cap", lang, f"{t_lbl} Caption",
                parsed.comments_meta, init_baseline, init_comments, emitted_cids,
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
        title=_bi(parsed.title.text, lang),
        highlights=[_bi(h.text, lang) for h in parsed.highlights],
        abstract=_bi(abs_txt, lang),
        keywords=_bi(parsed.keywords.text, lang),
        blocks=blocks,
        is_bilingual=False,
        primary_lang=lang,
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=src_path.stem,
        source_info={"format": "docx", "source": str(src_path)},
        initial_comments=init_comments,
        initial_baseline=init_baseline,
    )


def _merge_bilingual_docx(
    en_p: _ParsedDocx,
    zh_p: _ParsedDocx,
    en_path: Path,
    zh_path: Path,
    storage_key: str | None,
) -> PaperDocument:
    zh_by_kind: dict[str, list[Any]] = {}
    for k, v in zh_p.elements:
        zh_by_kind.setdefault(k, []).append(v)
    cursors: dict[str, int] = {}

    def _next(kind: str) -> Any | None:
        arr = zh_by_kind.get(kind, [])
        i = cursors.get(kind, 0)
        if i < len(arr):
            cursors[kind] = i + 1
            return arr[i]
        return None

    blocks = []
    sec_i = para_i = eq_i = fig_i = tbl_i = 0
    cur_sec = "Body"
    init_baseline: dict[str, str] = {}
    init_comments: list[dict[str, Any]] = []
    emitted_en: set[str] = set()
    emitted_zh: set[str] = set()

    _collect_item_review_data(en_p.title, "title", "en", "Title / 题目", en_p.comments_meta, init_baseline, init_comments, emitted_en)
    _collect_item_review_data(zh_p.title, "title", "zh", "Title / 题目", zh_p.comments_meta, init_baseline, init_comments, emitted_zh)

    en_abs_txt, en_abs_orig, en_abs_cmts = _join_abstract(en_p.abstract)
    zh_abs_txt, zh_abs_orig, zh_abs_cmts = _join_abstract(zh_p.abstract)
    if en_abs_txt:
        _collect_item_review_data(
            _RichItem(en_abs_txt, en_abs_orig, en_abs_cmts), "abstract-body", "en", "Abstract / 摘要",
            en_p.comments_meta, init_baseline, init_comments, emitted_en,
        )
    if zh_abs_txt:
        _collect_item_review_data(
            _RichItem(zh_abs_txt, zh_abs_orig, zh_abs_cmts), "abstract-body", "zh", "Abstract / 摘要",
            zh_p.comments_meta, init_baseline, init_comments, emitted_zh,
        )
    if en_p.keywords.text:
        _collect_item_review_data(en_p.keywords, "keywords", "en", "Keywords / 关键词", en_p.comments_meta, init_baseline, init_comments, emitted_en)
    if zh_p.keywords.text:
        _collect_item_review_data(zh_p.keywords, "keywords", "zh", "Keywords / 关键词", zh_p.comments_meta, init_baseline, init_comments, emitted_zh)

    for kind, val in en_p.elements:
        if kind == "heading":
            lvl, h_en_item = val
            zh_item = _next("heading")
            h_zh_item = zh_item[1] if isinstance(zh_item, tuple) else None
            h_zh_txt = h_zh_item.text if isinstance(h_zh_item, _RichItem) else ""
            sec_i += 1
            cur_sec = f"{h_en_item.text} / {h_zh_txt}" if h_zh_txt else h_en_item.text
            bid = f"h-{sec_i}"
            blocks.append(
                HeadingBlock(
                    bid=bid,
                    level=lvl,
                    text=BiText(en=h_en_item.text, zh=h_zh_txt),
                    anchor_id=f"sec-{sec_i}" if lvl == 2 else f"sub-{sec_i}",
                    sec_label=cur_sec,
                )
            )
            _collect_item_review_data(h_en_item, bid, "en", cur_sec, en_p.comments_meta, init_baseline, init_comments, emitted_en)
            _collect_item_review_data(h_zh_item, bid, "zh", cur_sec, zh_p.comments_meta, init_baseline, init_comments, emitted_zh)
        elif kind == "paragraph":
            p_en_item: _RichItem = val
            p_zh_item = _next("paragraph")
            p_zh_txt = p_zh_item.text if isinstance(p_zh_item, _RichItem) else ""
            para_i += 1
            bid = f"p-{para_i}"
            sec_lbl = f"{cur_sec} (¶{para_i})"
            blocks.append(ParagraphBlock(bid=bid, text=BiText(en=p_en_item.text, zh=p_zh_txt), sec_label=sec_lbl))
            _collect_item_review_data(p_en_item, bid, "en", sec_lbl, en_p.comments_meta, init_baseline, init_comments, emitted_en)
            _collect_item_review_data(p_zh_item, bid, "zh", sec_lbl, zh_p.comments_meta, init_baseline, init_comments, emitted_zh)
        elif kind == "equation":
            eq_ltx, eq_num = val
            _next("equation")
            eq_i += 1
            blocks.append(EquationBlock(bid=f"eq-{eq_i}", latex=eq_ltx, number=eq_num or str(eq_i), sec_label=cur_sec))
        elif kind == "figure":
            uri, cap_en_item = val
            zh_fig = _next("figure")
            cap_zh_item = zh_fig[1] if isinstance(zh_fig, tuple) else None
            cap_zh_txt = cap_zh_item.text if isinstance(cap_zh_item, _RichItem) else ""
            fig_i += 1
            bid = f"fig-{fig_i}"
            blocks.append(
                FigureBlock(
                    bid=bid,
                    image_path="",
                    label=BiText(en=f"Fig. {fig_i}", zh=f"图 {fig_i}"),
                    caption=BiText(en=cap_en_item.text, zh=cap_zh_txt),
                    sec_label=f"Fig. {fig_i}",
                    embedded_data_uri=uri,
                )
            )
            _collect_item_review_data(cap_en_item, f"{bid}-cap", "en", f"Fig. {fig_i} Caption", en_p.comments_meta, init_baseline, init_comments, emitted_en)
            _collect_item_review_data(cap_zh_item, f"{bid}-cap", "zh", f"Fig. {fig_i} Caption", zh_p.comments_meta, init_baseline, init_comments, emitted_zh)
        elif kind == "table":
            cap_en_item, hdr_en, rows_en = val
            zh_tbl = _next("table")
            if isinstance(zh_tbl, tuple):
                cap_zh_item, hdr_zh, rows_zh = zh_tbl
            else:
                cap_zh_item, hdr_zh, rows_zh = None, [], None
            cap_zh_txt = cap_zh_item.text if isinstance(cap_zh_item, _RichItem) else ""
            tbl_i += 1
            bid = f"table-{tbl_i}"
            cap_en_txt = cap_en_item.text or (f"Table {tbl_i}" if cap_en_item.comments else "")
            if not cap_zh_txt and isinstance(cap_zh_item, _RichItem) and cap_zh_item.comments:
                cap_zh_txt = f"表 {tbl_i}"
            blocks.append(
                TableBlock(
                    bid=bid,
                    caption=BiText(en=cap_en_txt, zh=cap_zh_txt),
                    headers_en=hdr_en,
                    headers_zh=hdr_zh,
                    rows_en=rows_en,
                    rows_zh=rows_zh,
                    sec_label=f"Table {tbl_i}",
                )
            )
            _collect_item_review_data(cap_en_item, f"{bid}-cap", "en", f"Table {tbl_i} Caption", en_p.comments_meta, init_baseline, init_comments, emitted_en)
            _collect_item_review_data(cap_zh_item, f"{bid}-cap", "zh", f"Table {tbl_i} Caption", zh_p.comments_meta, init_baseline, init_comments, emitted_zh)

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
    highlights = []
    for i in range(n_hl):
        en_h = en_p.highlights[i] if i < len(en_p.highlights) else None
        zh_h = zh_p.highlights[i] if i < len(zh_p.highlights) else None
        highlights.append(BiText(en=en_h.text if en_h else "", zh=zh_h.text if zh_h else ""))
        _collect_item_review_data(en_h, f"hl-{i + 1}", "en", f"Highlight {i + 1}", en_p.comments_meta, init_baseline, init_comments, emitted_en)
        _collect_item_review_data(zh_h, f"hl-{i + 1}", "zh", f"Highlight {i + 1}", zh_p.comments_meta, init_baseline, init_comments, emitted_zh)

    slug = slugify(en_path.stem)
    return PaperDocument(
        title=BiText(en=en_p.title.text, zh=zh_p.title.text),
        highlights=highlights,
        abstract=BiText(en=en_abs_txt, zh=zh_abs_txt),
        keywords=BiText(en=en_p.keywords.text, zh=zh_p.keywords.text),
        blocks=blocks,
        is_bilingual=True,
        primary_lang="en",
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=en_path.stem,
        source_info={"format": "docx_bilingual", "en": str(en_path), "zh": str(zh_path)},
        initial_comments=init_comments,
        initial_baseline=init_baseline,
    )
