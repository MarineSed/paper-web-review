"""Markdown input adapter supporting monolingual and bilingual (EN + ZH) academic drafts."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import slugify
from ..schema import (
    BiText,
    DividerBlock,
    EquationBlock,
    FigureBlock,
    HeadingBlock,
    PaperDocument,
    ParagraphBlock,
    ReferenceListBlock,
    TableBlock,
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_IMG_RE = re.compile(r"^!\[(.*?)\]\(([^)]+)\)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
_CAPTION_PREFIX_RE = re.compile(r"^(?:\*\*)?(Table|Fig\.?|Figure|表|图)\s*([A-Za-z0-9.\-]+)?(?:\*\*)?[.:：]?\s*(.*)$", re.I)


def _detect_lang(text: str) -> str:
    cjk = len(_CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk > latin * 0.25 and cjk >= 12 else "en"


@dataclass
class _ParsedMd:
    title: str = "Untitled Manuscript"
    subtitle: str = ""
    highlights: list[str] = field(default_factory=list)
    abstract: str = ""
    keywords: str = ""
    elements: list[tuple[str, object]] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    ref_heading: str = "References"


def _split_md_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _parse_aligns(sep_line: str) -> list[str]:
    cells = _split_md_row(sep_line)
    out = []
    for c in cells:
        c = c.strip()
        if c.startswith(":") and c.endswith(":"):
            out.append("C")
        elif c.endswith(":"):
            out.append("R")
        else:
            out.append("L")
    return out


def _parse_single_markdown(text: str) -> _ParsedMd:
    res = _ParsedMd()
    lines = text.splitlines()
    n = len(lines)
    i = 0

    # Skip optional YAML front matter (`--- ... ---`)
    if n > 0 and lines[0].strip() == "---":
        end_fm = 1
        while end_fm < n and lines[end_fm].strip() != "---":
            fm_line = lines[end_fm]
            if fm_line.lower().startswith("title:"):
                res.title = fm_line.split(":", 1)[1].strip().strip("\"'")
            elif fm_line.lower().startswith("author:") or fm_line.lower().startswith("authors:"):
                res.subtitle = fm_line.split(":", 1)[1].strip().strip("\"'")
            end_fm += 1
        if end_fm < n:
            i = end_fm + 1

    section_mode = "body"  # body | highlights | abstract | references
    pending_table_caption = ""
    eq_counter = 0

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # H1 Title
        if stripped.startswith("# ") and not stripped.startswith("## "):
            res.title = stripped[2:].strip()
            i += 1
            # Optional subtitle/authors immediately following H1
            while i < n and not lines[i].strip():
                i += 1
            if i < n and (lines[i].strip().startswith("**Authors") or lines[i].strip().startswith("作者") or (lines[i].strip().startswith("*") and lines[i].strip().endswith("*") and not lines[i].strip().startswith("**"))):
                res.subtitle = lines[i].strip().strip("*")
                i += 1
            continue

        # Horizontal divider
        if stripped in ("---", "***", "___"):
            section_mode = "body"
            res.elements.append(("divider", None))
            i += 1
            continue

        # Headings H2-H4
        hm = re.match(r"^(#{2,4})\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            htxt = hm.group(2).strip()
            low = htxt.lower()
            if lvl == 2 and any(k in low for k in ("highlights", "研究亮点", "文章亮点")):
                section_mode = "highlights"
                i += 1
                continue
            if lvl == 2 and any(k in low for k in ("abstract", "摘要")):
                section_mode = "abstract"
                i += 1
                continue
            if lvl == 2 and any(k in low for k in ("references", "参考文献")):
                section_mode = "references"
                res.ref_heading = htxt
                i += 1
                continue
            section_mode = "body"
            res.elements.append(("heading", (lvl, htxt)))
            i += 1
            continue

        # Highlights mode
        if section_mode == "highlights":
            if stripped.startswith(("- ", "* ", "• ")):
                res.highlights.append(stripped[2:].strip())
                i += 1
                continue
            bm = re.match(r"^\d+[.)]\s+(.+)$", stripped)
            if bm:
                res.highlights.append(bm.group(1).strip())
                i += 1
                continue
            section_mode = "body"

        # References mode
        if section_mode == "references":
            ref_txt = re.sub(r"^(?:[-*•]|\[\d+\]|\d+\.)\s+", "", stripped)
            res.references.append(ref_txt)
            i += 1
            continue

        # Block equation `$$ ... $$`
        if stripped.startswith("$$"):
            eq_lines: list[str] = []
            if stripped.endswith("$$") and len(stripped) > 4:
                eq_body = stripped[2:-2].strip()
                i += 1
            else:
                first_part = stripped[2:].strip()
                if first_part:
                    eq_lines.append(first_part)
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    eq_lines.append(lines[i])
                    i += 1
                if i < n:
                    last_part = lines[i].strip()[:-2].strip()
                    if last_part:
                        eq_lines.append(last_part)
                    i += 1
                eq_body = "\n".join(eq_lines).strip()
            tag_m = re.search(r"\\tag\{([^}]+)\}", eq_body)
            if tag_m:
                eq_num = tag_m.group(1).strip()
                eq_body = re.sub(r"\\tag\{[^}]+\}", "", eq_body).strip()
            else:
                eq_counter += 1
                eq_num = str(eq_counter)
            res.elements.append(("equation", (eq_body, eq_num)))
            continue

        # Figure `![caption](path)`
        im = _IMG_RE.match(stripped)
        if im:
            cap_raw = im.group(1).strip()
            img_src = im.group(2).strip()
            cm = _CAPTION_PREFIX_RE.match(cap_raw)
            if cm and cm.group(1).lower().startswith(("fig", "图")):
                lbl = f"{cm.group(1)} {cm.group(2) or ''}".strip()
                cap_clean = cm.group(3).strip()
            else:
                lbl = ""
                cap_clean = cap_raw
            res.elements.append(("figure", (img_src, lbl, cap_clean)))
            i += 1
            continue

        # Markdown pipe table
        if "|" in stripped and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            headers = _split_md_row(stripped)
            aligns = _parse_aligns(lines[i + 1])
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_split_md_row(lines[i]))
                i += 1
            footnote = ""
            if i < n and re.match(r"^(?:\*?(?:Note|Footnote|注)[.:：]\*?)\s*", lines[i].strip(), re.I):
                footnote = lines[i].strip().strip("*")
                i += 1
            res.elements.append(("table", (pending_table_caption, headers, rows, aligns, footnote)))
            pending_table_caption = ""
            continue

        # Accumulate paragraph lines
        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "$$", "---", "***", "___"))
                or _IMG_RE.match(nxt)
                or ("|" in nxt and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            para_lines.append(nxt)
            i += 1
        para_text = " ".join(para_lines).strip()

        # Check if Keywords line
        kw_m = re.match(r"^(?:\*\*)?(?:Keywords|关键词)(?:\*\*)?\s*[:：]\s*(.+)$", para_text, re.I)
        if kw_m:
            res.keywords = kw_m.group(1).strip()
            continue

        # Check if table caption right before a Markdown table
        if i < n:
            look = i
            while look < n and not lines[look].strip():
                look += 1
            if look + 1 < n and "|" in lines[look] and _TABLE_SEP_RE.match(lines[look + 1]):
                pending_table_caption = para_text
                continue

        if section_mode == "abstract":
            res.abstract = (res.abstract + "\n\n" + para_text).strip() if res.abstract else para_text
        else:
            res.elements.append(("paragraph", para_text))

    return res


def load_markdown_document(
    primary_path: Path,
    zh_path: Path | None = None,
    storage_key: str | None = None,
) -> PaperDocument:
    """Load a monolingual or bilingual Markdown manuscript into PaperDocument IR."""
    primary_path = Path(primary_path).resolve()
    raw_primary = primary_path.read_text(encoding="utf-8")
    p_main = _parse_single_markdown(raw_primary)

    if zh_path is not None:
        zh_path = Path(zh_path).resolve()
        p_zh = _parse_single_markdown(zh_path.read_text(encoding="utf-8"))
        doc = _merge_bilingual_markdown(p_main, p_zh, primary_path, zh_path, storage_key)
    else:
        lang = _detect_lang(raw_primary)
        doc = _build_monolingual_markdown(p_main, lang, primary_path, storage_key)

    doc.detect_language_profile()
    return doc


def _bi(val: str, lang: str) -> BiText:
    return BiText(zh=val) if lang == "zh" else BiText(en=val)


def _build_monolingual_markdown(
    parsed: _ParsedMd,
    lang: str,
    src_path: Path,
    storage_key: str | None,
) -> PaperDocument:
    blocks = []
    sec_idx = 0
    para_idx = 0
    fig_idx = 0
    tbl_idx = 0
    eq_idx = 0
    cur_sec = "Body"

    for kind, val in parsed.elements:
        if kind == "heading":
            lvl, htxt = val  # type: ignore[misc]
            sec_idx += 1
            cur_sec = htxt
            anchor = f"sec-{sec_idx}" if lvl == 2 else f"sub-{sec_idx}"
            blocks.append(
                HeadingBlock(
                    bid=f"h-{sec_idx}",
                    level=lvl,
                    text=_bi(htxt, lang),
                    anchor_id=anchor,
                    sec_label=htxt,
                )
            )
        elif kind == "paragraph":
            para_idx += 1
            blocks.append(
                ParagraphBlock(
                    bid=f"p-{para_idx}",
                    text=_bi(str(val), lang),
                    sec_label=f"{cur_sec} (¶{para_idx})",
                )
            )
        elif kind == "equation":
            eq_body, eq_num = val  # type: ignore[misc]
            eq_idx += 1
            blocks.append(EquationBlock(bid=f"eq-{eq_idx}", latex=eq_body, number=eq_num, sec_label=cur_sec))
        elif kind == "figure":
            img_src, lbl, cap = val  # type: ignore[misc]
            fig_idx += 1
            default_lbl = f"图 {fig_idx}" if lang == "zh" else f"Fig. {fig_idx}"
            blocks.append(
                FigureBlock(
                    bid=f"fig-{fig_idx}",
                    image_path=img_src,
                    label=_bi(lbl or default_lbl, lang),
                    caption=_bi(cap, lang),
                    sec_label=lbl or default_lbl,
                )
            )
        elif kind == "table":
            cap, headers, rows, aligns, fn = val  # type: ignore[misc]
            tbl_idx += 1
            t_lbl = f"表 {tbl_idx}" if lang == "zh" else f"Table {tbl_idx}"
            blocks.append(
                TableBlock(
                    bid=f"table-{tbl_idx}",
                    caption=_bi(cap, lang),
                    headers_en=headers if lang == "en" else [],
                    headers_zh=headers if lang == "zh" else [],
                    rows_en=rows if lang == "en" else [],
                    rows_zh=rows if lang == "zh" else None,
                    footnote=_bi(fn, lang),
                    col_aligns=aligns,
                    sec_label=t_lbl,
                )
            )
        elif kind == "divider":
            blocks.append(DividerBlock())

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
        subtitle=_bi(parsed.subtitle, lang),
        highlights=[_bi(h, lang) for h in parsed.highlights],
        abstract=_bi(parsed.abstract, lang),
        keywords=_bi(parsed.keywords, lang),
        blocks=blocks,
        is_bilingual=False,
        primary_lang=lang,
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=src_path.stem,
        source_info={"format": "markdown", "source": str(src_path)},
    )


def _merge_bilingual_markdown(
    en_p: _ParsedMd,
    zh_p: _ParsedMd,
    en_path: Path,
    zh_path: Path,
    storage_key: str | None,
) -> PaperDocument:
    # Group ZH elements by kind so alignment stays resilient even if dividers/equations differ slightly
    zh_by_kind: dict[str, list[object]] = {}
    for k, v in zh_p.elements:
        zh_by_kind.setdefault(k, []).append(v)
    zh_cursors: dict[str, int] = {}

    def _next_zh(kind: str) -> object | None:
        arr = zh_by_kind.get(kind, [])
        idx = zh_cursors.get(kind, 0)
        if idx < len(arr):
            zh_cursors[kind] = idx + 1
            return arr[idx]
        return None

    blocks = []
    sec_idx = 0
    para_idx = 0
    fig_idx = 0
    tbl_idx = 0
    eq_idx = 0
    cur_sec = "Body"

    for kind, val in en_p.elements:
        if kind == "heading":
            lvl, h_en = val  # type: ignore[misc]
            zh_item = _next_zh("heading")
            h_zh = zh_item[1] if isinstance(zh_item, tuple) else ""
            sec_idx += 1
            cur_sec = f"{h_en} / {h_zh}" if h_zh else h_en
            anchor = f"sec-{sec_idx}" if lvl == 2 else f"sub-{sec_idx}"
            blocks.append(
                HeadingBlock(
                    bid=f"h-{sec_idx}",
                    level=lvl,
                    text=BiText(en=h_en, zh=h_zh),
                    anchor_id=anchor,
                    sec_label=cur_sec,
                )
            )
        elif kind == "paragraph":
            para_idx += 1
            z_txt = str(_next_zh("paragraph") or "")
            blocks.append(
                ParagraphBlock(
                    bid=f"p-{para_idx}",
                    text=BiText(en=str(val), zh=z_txt),
                    sec_label=f"{cur_sec} (¶{para_idx})",
                )
            )
        elif kind == "equation":
            eq_body, eq_num = val  # type: ignore[misc]
            _next_zh("equation")
            eq_idx += 1
            blocks.append(EquationBlock(bid=f"eq-{eq_idx}", latex=eq_body, number=eq_num, sec_label=cur_sec))
        elif kind == "figure":
            img_src, lbl_en, cap_en = val  # type: ignore[misc]
            zh_fig = _next_zh("figure")
            lbl_zh = zh_fig[1] if isinstance(zh_fig, tuple) else ""
            cap_zh = zh_fig[2] if isinstance(zh_fig, tuple) else ""
            fig_idx += 1
            blocks.append(
                FigureBlock(
                    bid=f"fig-{fig_idx}",
                    image_path=img_src,
                    label=BiText(en=lbl_en or f"Fig. {fig_idx}", zh=lbl_zh or f"图 {fig_idx}"),
                    caption=BiText(en=cap_en, zh=cap_zh),
                    sec_label=lbl_en or f"Fig. {fig_idx}",
                )
            )
        elif kind == "table":
            cap_en, hdr_en, rows_en, aligns, fn_en = val  # type: ignore[misc]
            zh_tbl = _next_zh("table")
            if isinstance(zh_tbl, tuple):
                cap_zh, hdr_zh, rows_zh, _, fn_zh = zh_tbl
            else:
                cap_zh, hdr_zh, rows_zh, fn_zh = "", [], None, ""
            tbl_idx += 1
            blocks.append(
                TableBlock(
                    bid=f"table-{tbl_idx}",
                    caption=BiText(en=cap_en, zh=cap_zh),
                    headers_en=hdr_en,
                    headers_zh=hdr_zh,
                    rows_en=rows_en,
                    rows_zh=rows_zh,
                    footnote=BiText(en=fn_en, zh=fn_zh),
                    col_aligns=aligns,
                    sec_label=f"Table {tbl_idx}",
                )
            )
        elif kind == "divider":
            _next_zh("divider")
            blocks.append(DividerBlock())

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
        subtitle=BiText(en=en_p.subtitle, zh=zh_p.subtitle),
        highlights=highlights,
        abstract=BiText(en=en_p.abstract, zh=zh_p.abstract),
        keywords=BiText(en=en_p.keywords, zh=zh_p.keywords),
        blocks=blocks,
        is_bilingual=True,
        primary_lang="en",
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=en_path.stem,
        source_info={"format": "markdown_bilingual", "en": str(en_path), "zh": str(zh_path)},
    )
