"""HTML5 builder converting a canonical PaperDocument IR into a zero-install offline review page."""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path

from .config import ANNOTATION_TAGS, SUPPORTED_IMAGE_MIMES, TEMPLATES_DIR
from .math_renderer import MathMlCache, collect_inline_math, render_inline_html
from .versioning import (
    build_version_payload,
    compute_baseline_orig_map,
    extract_review_slots,
)
from .schema import (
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


def encode_image_data_uri(image_path: Path) -> str | None:
    """Read an image file and return a base64 data URI, or None if unreadable."""
    if not image_path.is_file():
        return None
    mime = SUPPORTED_IMAGE_MIMES.get(image_path.suffix.lower())
    if not mime:
        return None
    raw = image_path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _resolve_figure_src(fig: FigureBlock, asset_base_dir: Path | None, embed_images: bool) -> str:
    if fig.embedded_data_uri:
        return fig.embedded_data_uri
    if not fig.image_path:
        return ""
    if fig.image_path.startswith(("data:", "http://", "https://")):
        return fig.image_path

    candidate = Path(fig.image_path)
    if not candidate.is_absolute() and asset_base_dir is not None:
        candidate = (asset_base_dir / candidate).resolve()

    if embed_images:
        uri = encode_image_data_uri(candidate)
        if uri:
            return uri
    return fig.image_path.replace("\\", "/")


def _render_slot_pair(
    en_html: str,
    zh_html: str,
    is_bilingual: bool,
    primary_lang: str,
    tag: str = "p",
    cls: str = "",
    bid: str | None = None,
    sec_label: str = "",
    hid: str = "",
) -> str:
    extra = f" {cls}" if cls else ""
    id_attr = f' id="{html.escape(hid)}"' if hid else ""
    lbl_attr = f' data-sec="{html.escape(sec_label)}"' if sec_label else ""

    if is_bilingual:
        if bid:
            return (
                f'<div class="bi-row rev-row{extra}"{id_attr} data-bid="{html.escape(bid)}"{lbl_attr}>'
                f'<div class="en-col rev-slot" data-lang="en"><{tag} class="txt">{en_html}</{tag}></div>'
                f'<div class="zh-col rev-slot" data-lang="zh"><{tag} class="txt">{zh_html}</{tag}></div>'
                f"</div>"
            )
        return (
            f'<div class="bi-row{extra}"{id_attr}>'
            f'<{tag} class="en-col">{en_html}</{tag}>'
            f'<{tag} class="zh-col">{zh_html}</{tag}>'
            f"</div>"
        )

    # Monolingual clean single-column layout
    lang = primary_lang
    col_cls = "zh-col" if lang == "zh" else "en-col"
    content_html = zh_html if lang == "zh" else en_html
    if bid:
        return (
            f'<div class="mono-row rev-row{extra}"{id_attr} data-bid="{html.escape(bid)}"{lbl_attr}>'
            f'<div class="{col_cls} rev-slot" data-lang="{lang}"><{tag} class="txt">{content_html}</{tag}></div>'
            f"</div>"
        )
    return f'<div class="mono-row{extra}"{id_attr}><{tag} class="{col_cls}">{content_html}</{tag}></div>'


def _render_cell(
    en_val: str,
    zh_val: str | None,
    mml: MathMlCache,
    is_bilingual: bool,
    primary_lang: str,
    is_header: bool = False,
) -> str:
    if not is_bilingual:
        raw = zh_val if (primary_lang == "zh" and zh_val) else en_val
        return render_inline_html(raw, mml)
    en_h = render_inline_html(en_val, mml)
    if not zh_val or zh_val == en_val:
        return en_h
    zh_h = render_inline_html(zh_val, mml)
    sub_cls = "zh cell-zh-hdr" if is_header else "zh cell-zh"
    return f'<span class="en">{en_h}</span><span class="{sub_cls}">{zh_h}</span>'


def _render_table(tbl: TableBlock, mml: MathMlCache, is_bilingual: bool, primary_lang: str) -> str:
    cls_map = {"L": "al-l", "C": "al-c", "R": "al-r"}
    n_cols = max(len(tbl.headers_en), len(tbl.headers_zh), len(tbl.rows_en[0]) if tbl.rows_en else 0)
    aligns = tbl.col_aligns if len(tbl.col_aligns) >= n_cols else (["L"] + ["C"] * max(0, n_cols - 1))
    pb_cls = " si-page-break" if tbl.page_break_before else ""

    out = [f'<div class="table-block{pb_cls}">']
    if tbl.caption.has_en() or tbl.caption.has_zh():
        out.append(
            _render_slot_pair(
                render_inline_html(tbl.caption.en, mml),
                render_inline_html(tbl.caption.zh, mml),
                is_bilingual,
                primary_lang,
                tag="div",
                cls="table-caption",
                bid=f"{tbl.bid}-cap",
                sec_label=f"{tbl.sec_label} Caption",
            )
        )

    out.append('<table class="academic">')
    headers_en = tbl.headers_en or tbl.headers_zh
    headers_zh = tbl.headers_zh or tbl.headers_en
    if headers_en:
        out.append("<thead><tr>")
        for idx in range(len(headers_en)):
            h_en = headers_en[idx]
            h_zh = headers_zh[idx] if idx < len(headers_zh) else None
            out.append(
                f'<th class="al-c">{_render_cell(h_en, h_zh, mml, is_bilingual, primary_lang, is_header=True)}</th>'
            )
        out.append("</tr></thead>")

    out.append("<tbody>")
    rows_primary = tbl.rows_en if tbl.rows_en else (tbl.rows_zh or [])
    for ri, r_en in enumerate(rows_primary):
        r_zh = tbl.rows_zh[ri] if (tbl.rows_zh is not None and ri < len(tbl.rows_zh)) else None
        cells = []
        for ci, c_en in enumerate(r_en):
            c_zh = r_zh[ci] if (r_zh is not None and ci < len(r_zh)) else tbl.term_map.get(c_en)
            align_cls = cls_map.get(aligns[ci] if ci < len(aligns) else "C", "al-c")
            cells.append(f'<td class="{align_cls}">{_render_cell(c_en, c_zh, mml, is_bilingual, primary_lang)}</td>')
        out.append(f"<tr>{''.join(cells)}</tr>")
    out.append("</tbody></table>")

    if tbl.footnote.has_en() or tbl.footnote.has_zh():
        out.append(
            _render_slot_pair(
                render_inline_html(tbl.footnote.en, mml),
                render_inline_html(tbl.footnote.zh, mml),
                is_bilingual,
                primary_lang,
                tag="div",
                cls="table-footnote",
                bid=f"{tbl.bid}-fn",
                sec_label=f"{tbl.sec_label} Footnote",
            )
        )
    out.append("</div>")
    return "\n".join(out)


_FIG_PREFIX_RE = re.compile(
    r"^((?:Fig(?:ure)?\.?|图|附图)\s*[A-Za-z]*\d+[A-Za-z0-9.\-]*\s*[.:：](?!\d))\s*(.*)$",
    re.I | re.S,
)
_FIG_BOLD_PREFIX_RE = re.compile(
    r"^\*{2}(?:Fig(?:ure)?\.?|图|附图)\s*[A-Za-z]*\d+[A-Za-z0-9.\-]*\s*[.:：](?!\d)\s*\*{2}",
    re.I,
)


def _format_fig_caption(label: str, raw_cap: str, mml: MathMlCache) -> str:
    """Avoid duplicating prefixes like 'Fig. 1. Fig. 1.' or 'Fig. 7. Fig. S1.'."""
    stripped = raw_cap.lstrip()
    if _FIG_BOLD_PREFIX_RE.match(stripped):
        return render_inline_html(raw_cap, mml)
    m = _FIG_PREFIX_RE.match(stripped)
    if m:
        prefix, body = m.group(1).strip(), m.group(2)
        body_html = render_inline_html(body, mml) if body else ""
        return f"<strong>{html.escape(prefix)}</strong> {body_html}".strip()
    body_html = render_inline_html(raw_cap, mml)
    return f"<strong>{html.escape(label)}.</strong> {body_html}" if label else body_html


def _render_figure(
    fig: FigureBlock,
    mml: MathMlCache,
    is_bilingual: bool,
    primary_lang: str,
    asset_base_dir: Path | None,
    embed_images: bool,
) -> str:
    pb_cls = " si-page-break" if fig.page_break_before else ""
    src = _resolve_figure_src(fig, asset_base_dir, embed_images)
    lbl_en = fig.label.en.strip()
    lbl_zh = fig.label.zh.strip()
    en_cap = _format_fig_caption(lbl_en, fig.caption.en, mml)
    zh_cap = _format_fig_caption(lbl_zh, fig.caption.zh, mml)

    alt_text = html.escape(lbl_en or lbl_zh or fig.sec_label)
    img_tag = (
        f'<img src="{html.escape(src, quote=True)}" alt="{alt_text}" style="max-width:{html.escape(fig.max_width)};"/>'
        if src
        else f'<div class="img-placeholder">[Missing image: {html.escape(fig.image_path)}]</div>'
    )
    cap_html = _render_slot_pair(
        en_cap,
        zh_cap,
        is_bilingual,
        primary_lang,
        tag="div",
        cls="figcap-grid",
        bid=f"{fig.bid}-cap",
        sec_label=f"{fig.sec_label} Caption",
    )
    return f'<figure class="ms-fig{pb_cls}">{img_tag}<figcaption>{cap_html}</figcaption></figure>'


def _collect_all_math(doc: PaperDocument) -> tuple[list[str], list[str]]:
    inline_texts: list[str] = []
    block_eqs: list[str] = []

    inline_texts.extend(doc.title.all_texts())
    inline_texts.extend(doc.subtitle.all_texts())
    inline_texts.extend(doc.abstract.all_texts())
    inline_texts.extend(doc.keywords.all_texts())
    for hl in doc.highlights:
        inline_texts.extend(hl.all_texts())

    for blk in doc.blocks:
        if isinstance(blk, (HeadingBlock, ParagraphBlock)):
            inline_texts.extend(blk.text.all_texts())
        elif isinstance(blk, EquationBlock):
            block_eqs.append(blk.latex)
        elif isinstance(blk, FigureBlock):
            inline_texts.extend(blk.caption.all_texts())
        elif isinstance(blk, TableBlock):
            inline_texts.extend(blk.caption.all_texts())
            inline_texts.extend(blk.footnote.all_texts())
            inline_texts.extend(blk.headers_en)
            inline_texts.extend(blk.headers_zh)
            for row in blk.rows_en:
                inline_texts.extend(row)
            if blk.rows_zh:
                for row in blk.rows_zh:
                    inline_texts.extend(row)
            inline_texts.extend(blk.term_map.keys())
            inline_texts.extend(blk.term_map.values())
        elif isinstance(blk, ReferenceListBlock):
            inline_texts.extend(blk.heading.all_texts())
            inline_texts.extend(blk.items)

    inline_texts.extend(doc.initial_baseline.values())
    return collect_inline_math(inline_texts), block_eqs


def _embed_relative_images(body_html: str, asset_base_dir: Path) -> str:
    """Replace relative `<img src="...">` paths in HTML with Base64 data URIs."""
    def _repl(m: re.Match[str]) -> str:
        prefix, src, suffix = m.group(1), m.group(2), m.group(3)
        if src.startswith(("data:", "http://", "https://")):
            return m.group(0)
        candidate = Path(html.unescape(src))
        if not candidate.is_absolute():
            candidate = (asset_base_dir / candidate).resolve()
        uri = encode_image_data_uri(candidate)
        if not uri:
            return m.group(0)
        return f'{prefix}{html.escape(uri, quote=True)}{suffix}'

    return re.sub(r'(<img\b[^>]*\bsrc=")([^"]+)(")', _repl, body_html, flags=re.I)


def derive_clean_output_path(marked_out_path: Path) -> Path:
    """Derive the companion Clean HTML filename for a Marked/Review output path."""
    p = Path(marked_out_path)
    stem = p.stem
    m = re.match(r"^(.*)_(?:Marked|Review)(.*)$", stem, re.I)
    if m:
        clean_stem = f"{m.group(1)}_Clean{m.group(2)}"
    elif re.search(r"_clean$", stem, re.I):
        clean_stem = f"{stem}_v2"
    else:
        clean_stem = f"{stem}_Clean"
    return p.with_name(f"{clean_stem}{p.suffix}")


def _clean_storage_key(storage_key: str) -> str:
    return storage_key if storage_key.endswith("_clean") else f"{storage_key}_clean"


def _sanitize_source_info(info: dict | None) -> dict:
    """Keep only basenames (never absolute local directories or usernames) in exported HTML config."""
    if not isinstance(info, dict):
        return {}
    path_keys = {"source", "en", "zh", "bib", "zh_json"}
    out: dict = {}
    for k, v in info.items():
        if k in path_keys and isinstance(v, str) and v.strip():
            out[k] = Path(v).name
        else:
            out[k] = v
    return out


def build_html_document(
    doc: PaperDocument,
    asset_base_dir: Path | None = None,
    embed_images: bool = True,
    use_pandoc: bool = True,
    baseline_html_path: Path | None = None,
    bid_aliases: dict[str, str] | None = None,
    default_show_diff: bool | None = None,
    version_label: str | None = None,
    version_note: str = "",
    is_clean: bool = False,
    clean_name: str = "",
) -> str:
    """Compile a PaperDocument IR into a self-contained offline HTML5 review workbench."""
    doc.detect_language_profile()
    is_bi = doc.is_bilingual
    p_lang = doc.primary_lang

    inline_math, block_eqs = _collect_all_math(doc)
    mml = MathMlCache(use_pandoc=use_pandoc)
    mml.warm(inline_math, block_eqs)

    body: list[str] = []
    toc: list[tuple[str, str]] = list(doc.toc)
    auto_toc = len(toc) == 0

    # Header (Title & optional subtitle/authors)
    body.append('<header class="ms-header">')
    body.append(
        _render_slot_pair(
            render_inline_html(doc.title.en, mml),
            render_inline_html(doc.title.zh, mml),
            is_bi,
            p_lang,
            tag="h1",
            cls="bi-head",
            bid="title",
            sec_label="Title / 题目",
        )
    )
    if doc.subtitle.has_en() or doc.subtitle.has_zh():
        body.append(
            _render_slot_pair(
                render_inline_html(doc.subtitle.en, mml),
                render_inline_html(doc.subtitle.zh, mml),
                is_bi,
                p_lang,
                tag="p",
                cls="ms-subtitle",
                bid="subtitle",
                sec_label="Authors & Meta / 作者与元信息",
            )
        )
    body.append("</header>")

    # Highlights
    if doc.highlights:
        body.append('<section class="front-box" id="highlights">')
        body.append(
            _render_slot_pair(
                "Highlights",
                "研究亮点",
                is_bi,
                p_lang,
                tag="h2",
                cls="bi-head",
            )
        )
        body.append('<div class="hl-list">')
        for idx, hl in enumerate(doc.highlights, 1):
            en_h = f"• {render_inline_html(hl.en, mml)}" if hl.has_en() else ""
            zh_h = f"• {render_inline_html(hl.zh, mml)}" if hl.has_zh() else ""
            body.append(
                _render_slot_pair(
                    en_h,
                    zh_h,
                    is_bi,
                    p_lang,
                    tag="p",
                    cls="hl-item",
                    bid=f"hl-{idx}",
                    sec_label=f"Highlight {idx}",
                )
            )
        body.append("</div></section>")
        if auto_toc:
            toc.append(("highlights", "Highlights / 研究亮点" if is_bi else ("研究亮点" if p_lang == "zh" else "Highlights")))

    # Abstract & Keywords
    if doc.abstract.has_en() or doc.abstract.has_zh() or doc.keywords.has_en() or doc.keywords.has_zh():
        body.append('<section class="front-box" id="abstract">')
        body.append(
            _render_slot_pair(
                "Abstract",
                "摘要",
                is_bi,
                p_lang,
                tag="h2",
                cls="bi-head",
            )
        )
        if doc.abstract.has_en() or doc.abstract.has_zh():
            body.append(
                _render_slot_pair(
                    render_inline_html(doc.abstract.en, mml),
                    render_inline_html(doc.abstract.zh, mml),
                    is_bi,
                    p_lang,
                    tag="p",
                    bid="abstract-body",
                    sec_label="Abstract / 摘要",
                )
            )
        if doc.keywords.has_en() or doc.keywords.has_zh():
            en_kw = f"<strong>Keywords:</strong> {render_inline_html(doc.keywords.en, mml)}" if doc.keywords.has_en() else ""
            zh_kw = f"<strong>关键词：</strong>{render_inline_html(doc.keywords.zh, mml)}" if doc.keywords.has_zh() else ""
            body.append(
                _render_slot_pair(
                    en_kw,
                    zh_kw,
                    is_bi,
                    p_lang,
                    tag="p",
                    cls="keywords",
                    bid="keywords",
                    sec_label="Keywords / 关键词",
                )
            )
        body.append("</section>")
        if auto_toc:
            toc.append(("abstract", "Abstract / 摘要" if is_bi else ("摘要" if p_lang == "zh" else "Abstract")))

    # Main content blocks
    for blk in doc.blocks:
        if isinstance(blk, HeadingBlock):
            tag = f"h{min(max(blk.level, 2), 4)}"
            cls = f"bi-head {blk.css_class}".strip()
            body.append(
                _render_slot_pair(
                    render_inline_html(blk.text.en, mml),
                    render_inline_html(blk.text.zh, mml),
                    is_bi,
                    p_lang,
                    tag=tag,
                    cls=cls,
                    bid=blk.bid,
                    sec_label=blk.sec_label or blk.text.primary(p_lang),
                    hid=blk.anchor_id,
                )
            )
            if auto_toc and blk.level == 2 and blk.anchor_id:
                toc_lbl = blk.text.zh or blk.text.en if is_bi else blk.text.primary(p_lang)
                toc.append((blk.anchor_id, toc_lbl))
        elif isinstance(blk, ParagraphBlock):
            body.append(
                _render_slot_pair(
                    render_inline_html(blk.text.en, mml),
                    render_inline_html(blk.text.zh, mml),
                    is_bi,
                    p_lang,
                    tag="p",
                    cls=blk.css_class,
                    bid=blk.bid,
                    sec_label=blk.sec_label or blk.bid,
                )
            )
        elif isinstance(blk, EquationBlock):
            num_html = f'<div class="eq-num">({html.escape(blk.number)})</div>' if blk.number else ""
            body.append(
                f'<div class="eq-row" data-bid="{html.escape(blk.bid)}">'
                f'<div class="eq-body">{mml.block(blk.latex)}</div>{num_html}</div>'
            )
        elif isinstance(blk, TableBlock):
            body.append(_render_table(blk, mml, is_bi, p_lang))
        elif isinstance(blk, FigureBlock):
            body.append(_render_figure(blk, mml, is_bi, p_lang, asset_base_dir, embed_images))
        elif isinstance(blk, DividerBlock):
            body.append(f'<hr class="{html.escape(blk.css_class)}"/>')
        elif isinstance(blk, ReferenceListBlock):
            body.append(
                _render_slot_pair(
                    render_inline_html(blk.heading.en, mml),
                    render_inline_html(blk.heading.zh, mml),
                    is_bi,
                    p_lang,
                    tag="h2",
                    cls="bi-head",
                    hid=blk.anchor_id,
                )
            )
            if auto_toc and blk.anchor_id:
                toc_lbl = "References / 参考文献" if is_bi else blk.heading.primary(p_lang)
                toc.append((blk.anchor_id, toc_lbl))
            body.append('<div class="refs">')
            for idx_ref, rs in enumerate(blk.items, 1):
                body.append(f'<p data-ref-idx="{idx_ref}">{render_inline_html(rs, mml)}</p>')
            body.append("</div>")

    toc_html = "\n".join(f'<a href="#{html.escape(sid)}">{html.escape(lbl)}</a>' for sid, lbl in toc)

    shell = (TEMPLATES_DIR / "shell.html").read_text(encoding="utf-8")
    css = (TEMPLATES_DIR / "paper_review.css").read_text(encoding="utf-8")
    js = (TEMPLATES_DIR / "paper_review.js").read_text(encoding="utf-8")

    default_mode = "side" if is_bi else p_lang
    title_str = doc.title.primary(p_lang)
    page_title = f"{title_str} | {'中英对照审阅版' if is_bi else '交互式审阅版'}"

    body_html = "\n".join(body)
    rendered_initial_baseline = (
        {k: render_inline_html(v, mml) for k, v in doc.initial_baseline.items()}
        if doc.initial_baseline
        else None
    )
    version_info, version_history, baseline_map = build_version_payload(
        body_html,
        baseline_html_path=None if is_clean else baseline_html_path,
        bid_aliases=bid_aliases,
        version_label=version_label,
        version_note=version_note,
        initial_baseline_map=None if is_clean else rendered_initial_baseline,
    )
    if is_clean:
        base_lbl = version_info.get("label") or version_info.get("id") or "v1"
        if "clean" not in base_lbl.lower():
            version_info["label"] = f"{base_lbl} (Clean)"
        version_info["note"] = version_note or "已接受全部修改，无修订痕迹与批注（下一轮审阅与修订基准）"
        version_history = []
        baseline_map = {}

    show_diff_default = (
        False
        if is_clean
        else (
            bool(default_show_diff)
            if default_show_diff is not None
            else bool(baseline_map)
        )
    )
    effective_storage_key = _clean_storage_key(doc.storage_key) if is_clean else doc.storage_key

    config_payload = {
        "storageKey": effective_storage_key,
        "docTitle": title_str,
        "exportPrefix": doc.export_prefix,
        "isBilingual": is_bi,
        "primaryLang": p_lang,
        "defaultMode": default_mode,
        "defaultShowDiff": show_diff_default,
        "isClean": is_clean,
        "versionInfo": version_info,
        "versionHistory": version_history,
        "tags": list(ANNOTATION_TAGS),
        "sourceInfo": _sanitize_source_info(doc.source_info),
    }
    if clean_name and not is_clean:
        config_payload["cleanName"] = clean_name
    if baseline_map and not is_clean:
        config_payload["baselineOrigHtml"] = baseline_map
        config_payload["baselineName"] = (
            Path(baseline_html_path).name
            if baseline_html_path
            else (version_history[-1]["label"] if version_history else "")
        )
    if doc.initial_comments and not is_clean:
        config_payload["initialComments"] = doc.initial_comments

    mode_switcher_html = (
        """<div class="ctrl-box" id="view-mode-box">
      <div class="ctrl-label">View Mode / 阅读模式</div>
      <div class="mode-grid">
        <button class="ui-btn active" data-set-mode="side" onclick="setMode('side')">双栏对照</button>
        <button class="ui-btn" data-set-mode="inter" onclick="setMode('inter')">逐段对照</button>
        <button class="ui-btn" data-set-mode="en" onclick="setMode('en')">仅英文</button>
        <button class="ui-btn" data-set-mode="zh" onclick="setMode('zh')">仅中文</button>
      </div>
    </div>"""
        if is_bi
        else ""
    )

    replacements = {
        "{{HTML_LANG}}": "zh-CN" if p_lang == "zh" else "en",
        "{{DEFAULT_MODE}}": default_mode,
        "{{PAGE_TITLE}}": html.escape(page_title),
        "{{INLINE_CSS}}": css,
        "{{TOC_HTML}}": toc_html,
        "{{MODE_SWITCHER_HTML}}": mode_switcher_html,
        "{{BODY_HTML}}": body_html,
        "{{CONFIG_JSON}}": json.dumps(config_payload, ensure_ascii=False).replace("</", "<\\/"),
        "{{INLINE_JS}}": js,
    }
    output = shell
    for k, v in replacements.items():
        output = output.replace(k, v)
    return output


def upgrade_legacy_review_html(
    legacy_html_path: Path,
    storage_key: str | None = None,
    export_prefix: str | None = None,
    embed_images: bool = False,
    asset_base_dir: Path | None = None,
    baseline_html_path: Path | None = None,
    bid_aliases: dict[str, str] | None = None,
    default_show_diff: bool | None = None,
    version_label: str | None = None,
    version_note: str = "",
    is_clean: bool = False,
    clean_name: str = "",
    preserve_history: bool = True,
) -> str:
    """Losslessly upgrade an existing offline preview HTML into the latest review template.

    Preserves 100% of `<main class="paper">` (prose, MathML, tables, Base64 figures,
    and `data-bid` anchors) and TOC links while injecting Light/Sepia/Dark themes,
    categorized annotation tags, drawer filtering, one-click Copy-for-AI, and optional
    baseline Track Changes comparison against a prior review HTML.
    """
    raw = Path(legacy_html_path).read_text(encoding="utf-8")

    m_main = re.search(r'<main\b[^>]*class="[^"]*paper[^"]*"[^>]*>(.*?)</main>', raw, re.S | re.I)
    if not m_main:
        raise ValueError(f"Could not locate `<main class=\"paper\">` block in {legacy_html_path}")
    body_html = m_main.group(1).strip()
    if embed_images:
        base_dir = asset_base_dir if asset_base_dir is not None else Path(legacy_html_path).resolve().parent
        body_html = _embed_relative_images(body_html, base_dir)

    m_nav = re.search(r'<nav\b[^>]*class="[^"]*toc[^"]*"[^>]*>(.*?)</nav>', raw, re.S | re.I)
    toc_links = re.findall(r'<a\b[^>]*href="#[^"]*"[^>]*>.*?</a>', m_nav.group(1), re.S | re.I) if m_nav else []
    toc_html = "\n".join(toc_links)

    m_title = re.search(r"<title>(.*?)</title>", raw, re.S | re.I)
    raw_title = html.unescape(m_title.group(1).strip()) if m_title else Path(legacy_html_path).stem
    doc_title = raw_title.split("|")[0].strip() or raw_title

    old_cfg: dict = {}
    m_cfg = re.search(r'<script\s+id="paper-config"[^>]*>(.*?)</script>', raw, re.S)
    if m_cfg:
        try:
            parsed_cfg = json.loads(m_cfg.group(1))
            if isinstance(parsed_cfg, dict):
                old_cfg = parsed_cfg
        except Exception:
            old_cfg = {}

    m_sk = re.search(r"""STORAGE_KEY\s*=\s*['"]([^'"]+)['"]""", raw)
    old_sk = m_sk.group(1) if m_sk else old_cfg.get("storageKey")

    final_storage_key = storage_key or old_sk or f"paper_review_{Path(legacy_html_path).stem}"
    if is_clean:
        final_storage_key = _clean_storage_key(final_storage_key)
    final_export_prefix = export_prefix or Path(legacy_html_path).stem

    is_bi = ('data-lang="en"' in body_html and 'data-lang="zh"' in body_html) or ('class="en-col' in body_html and 'class="zh-col' in body_html)
    p_lang = "en" if is_bi else ("zh" if 'data-lang="zh"' in body_html else "en")
    default_mode = "side" if is_bi else p_lang

    shell = (TEMPLATES_DIR / "shell.html").read_text(encoding="utf-8")
    css = (TEMPLATES_DIR / "paper_review.css").read_text(encoding="utf-8")
    js = (TEMPLATES_DIR / "paper_review.js").read_text(encoding="utf-8")

    if is_clean:
        old_ver = old_cfg.get("versionInfo") if isinstance(old_cfg.get("versionInfo"), dict) else {}
        base_id = str(old_ver.get("id") or "v1")
        base_lbl = version_label or str(old_ver.get("label") or base_id)
        if "clean" not in base_lbl.lower():
            base_lbl = f"{base_lbl} (Clean)"
        version_info = {
            "id": base_id,
            "label": base_lbl,
            "createdAt": str(old_ver.get("createdAt") or ""),
            "note": version_note or "已接受全部修改，无修订痕迹与批注（下一轮审阅与修订基准）",
        }
        version_history = []
        baseline_map = {}
    elif baseline_html_path is not None:
        version_info, version_history, baseline_map = build_version_payload(
            body_html,
            baseline_html_path=baseline_html_path,
            bid_aliases=bid_aliases,
            version_label=version_label,
            version_note=version_note,
        )
    elif preserve_history and isinstance(old_cfg.get("versionHistory"), list) and old_cfg.get("versionHistory"):
        version_info = old_cfg.get("versionInfo") if isinstance(old_cfg.get("versionInfo"), dict) else {"id": "v1", "label": version_label or "v1", "createdAt": "", "note": version_note}
        if version_label:
            version_info = dict(version_info, label=version_label)
        if version_note:
            version_info = dict(version_info, note=version_note)
        version_history = old_cfg["versionHistory"]
        baseline_map = old_cfg.get("baselineOrigHtml") if isinstance(old_cfg.get("baselineOrigHtml"), dict) else {}
    else:
        version_info, version_history, baseline_map = build_version_payload(
            body_html,
            baseline_html_path=None,
            bid_aliases=bid_aliases,
            version_label=version_label,
            version_note=version_note,
        )

    show_diff_default = (
        False
        if is_clean
        else (
            bool(default_show_diff)
            if default_show_diff is not None
            else bool(baseline_map)
        )
    )

    config_payload = {
        "storageKey": final_storage_key,
        "docTitle": doc_title,
        "exportPrefix": final_export_prefix,
        "isBilingual": is_bi,
        "primaryLang": p_lang,
        "defaultMode": default_mode,
        "defaultShowDiff": show_diff_default,
        "isClean": is_clean,
        "versionInfo": version_info,
        "versionHistory": version_history,
        "tags": list(ANNOTATION_TAGS),
        "sourceInfo": {"format": "html_upgrade", "source": Path(legacy_html_path).name},
    }
    if clean_name and not is_clean:
        config_payload["cleanName"] = clean_name
    if baseline_map and not is_clean:
        config_payload["baselineOrigHtml"] = baseline_map
        config_payload["baselineName"] = (
            Path(baseline_html_path).name
            if baseline_html_path
            else str(old_cfg.get("baselineName") or (version_history[-1]["label"] if version_history else ""))
        )

    mode_switcher_html = (
        """<div class="ctrl-box" id="view-mode-box">
      <div class="ctrl-label">View Mode / 阅读模式</div>
      <div class="mode-grid">
        <button class="ui-btn active" data-set-mode="side" onclick="setMode('side')">双栏对照</button>
        <button class="ui-btn" data-set-mode="inter" onclick="setMode('inter')">逐段对照</button>
        <button class="ui-btn" data-set-mode="en" onclick="setMode('en')">仅英文</button>
        <button class="ui-btn" data-set-mode="zh" onclick="setMode('zh')">仅中文</button>
      </div>
    </div>"""
        if is_bi
        else ""
    )

    page_title = f"{doc_title} | {'中英对照审阅版' if is_bi else '交互式审阅版'}"
    replacements = {
        "{{HTML_LANG}}": "zh-CN" if p_lang == "zh" else "en",
        "{{DEFAULT_MODE}}": default_mode,
        "{{PAGE_TITLE}}": html.escape(page_title),
        "{{INLINE_CSS}}": css,
        "{{TOC_HTML}}": toc_html,
        "{{MODE_SWITCHER_HTML}}": mode_switcher_html,
        "{{BODY_HTML}}": body_html,
        "{{CONFIG_JSON}}": json.dumps(config_payload, ensure_ascii=False).replace("</", "<\\/"),
        "{{INLINE_JS}}": js,
    }
    output = shell
    for k, v in replacements.items():
        output = output.replace(k, v)
    return output
