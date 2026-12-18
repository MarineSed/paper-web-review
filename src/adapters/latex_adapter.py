"""LaTeX input adapter supporting single .tex files and modular sections/*.tex + zh_translation.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..config import slugify
from ..schema import (
    BiText,
    EquationBlock,
    FigureBlock,
    HeadingBlock,
    PaperDocument,
    ParagraphBlock,
    ReferenceListBlock,
)


def load_latex_macros(macros_path: Path | None) -> dict[str, str]:
    """Parse `\\newcommand{\\Name}{Value}` definitions from a macros `.tex` file."""
    if macros_path is None or not macros_path.is_file():
        return {}
    text = macros_path.read_text(encoding="utf-8")
    macros: dict[str, str] = {}
    for m in re.finditer(r"\\newcommand\{\\([A-Za-z]+)\}\{((?:[^{}]|\{[^{}]*\})*)\}", text):
        macros[m.group(1)] = m.group(2)
    return macros


def parse_bibtex(bib_path: Path | None) -> dict[str, dict]:
    """Lightweight BibTeX parser producing Harvard-style inline citations and reference strings."""
    if bib_path is None or not bib_path.is_file():
        return {}
    raw = bib_path.read_text(encoding="utf-8")
    entries: dict[str, dict] = {}
    for block in re.split(r"\n(?=@)", raw.strip()):
        m = re.match(r"@(\w+)\{([^,]+),(.*)\}\s*$", block, re.S)
        if not m:
            continue
        etype, key, body = m.group(1).lower(), m.group(2).strip(), m.group(3)
        fields: dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*\{((?:[^{}]|\{[^{}]*\})*)\}", body):
            val = fm.group(2).strip()
            val = (
                val.replace(r'{\"o}', "ö")
                .replace(r'{\"a}', "ä")
                .replace(r'{\"u}', "ü")
                .replace(r"{\'e}", "é")
                .replace(r"\&", "&")
            )
            fields[fm.group(1).lower()] = val
        authors_raw = [a.strip() for a in fields.get("author", "").split(" and ") if a.strip()]
        surnames = [a.split(",")[0].strip().replace("{", "").replace("}", "") for a in authors_raw]
        year = fields.get("year", "").replace("{", "").replace("}", "")
        if len(surnames) == 1:
            short = surnames[0]
        elif len(surnames) == 2:
            short = f"{surnames[0]} and {surnames[1]}"
        elif len(surnames) > 2:
            short = f"{surnames[0]} et al."
        else:
            short = key
        entries[key] = {
            "type": etype,
            "key": key,
            "short": short,
            "year": year,
            "surnames": surnames or [key],
            "fields": fields,
        }
    return entries


def format_reference_harvard(entry: dict) -> str:
    f = entry["fields"]
    author = f.get("author", entry["short"]).replace("{", "").replace("}", "")
    year = entry.get("year", "")
    title = f.get("title", "").replace("{", "").replace("}", "")
    journal = f.get("journal", f.get("booktitle", "")).replace("{", "").replace("}", "")
    vol = f.get("volume", "")
    pages = f.get("pages", "").replace("--", "–")
    doi = f.get("doi", "")
    parts = [f"{author} ({year})." if year else f"{author}."]
    if title:
        parts.append(f"{title}.")
    if journal:
        j_str = f"\\emph{{{journal}}}"
        if vol:
            j_str += f", {vol}"
        if pages:
            j_str += f", {pages}"
        parts.append(f"{j_str}.")
    if doi:
        parts.append(f"https://doi.org/{doi}")
    return " ".join(parts)


def strip_tex_comments(text: str) -> str:
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", ln) for ln in text.splitlines())


def preprocess_tex(
    text: str,
    macros: dict[str, str],
    bib: dict[str, dict],
    cited: set[str],
) -> str:
    """Expand macros, resolve citations, and clean common LaTeX typography while preserving `$math$`."""
    s = strip_tex_comments(text)
    for name, val in macros.items():
        s = re.sub(rf"\\{re.escape(name)}(?![A-Za-z])", lambda _m, v=val: v, s)

    def _cite_rep(m: re.Match) -> str:
        cmd = m.group(1)
        keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
        chunks = []
        for k in keys:
            cited.add(k)
            if k in bib:
                ent = bib[k]
                if cmd in ("citet", "textcite"):
                    chunks.append(f"{ent['short']} ({ent['year']})")
                else:
                    chunks.append(f"{ent['short']}, {ent['year']}")
            else:
                chunks.append(k)
        joined = "; ".join(chunks)
        return joined if cmd in ("citet", "textcite") else f"({joined})"

    s = re.sub(r"\\(citep|citet|cite|parencite|textcite)\{([^}]+)\}", _cite_rep, s)
    s = re.sub(r"\\label\{[^}]*\}", "", s)
    s = re.sub(r"\\ref\{([^}]+)\}", r"[\1]", s)
    s = re.sub(r"\\eqref\{([^}]+)\}", r"(\1)", s)
    s = s.replace("~", " ").replace("---", "—").replace("--", "–").replace(r"\&", "&")
    s = re.sub(r"\\(?:noindent|centering|clearpage|newpage)\b", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def _extract_balanced_arg(text: str, cmd: str) -> str | None:
    m = re.search(rf"\\{cmd}\{{", text)
    if not m:
        return None
    idx = m.end()
    depth = 1
    out = []
    while idx < len(text) and depth > 0:
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                break
        out.append(ch)
        idx += 1
    return "".join(out).strip()


def _extract_tokens_from_tex(
    raw_tex: str,
    macros: dict[str, str],
    bib: dict[str, dict],
    cited: set[str],
    eq_counter: list[int],
) -> list[tuple[str, object]]:
    cleaned = strip_tex_comments(raw_tex)
    tokens: list[tuple[str, object]] = []
    # Split on structural commands/environments while keeping them
    pattern = re.compile(
        r"(\\section\*?\{[^}]+\}"
        r"|\\subsection\*?\{[^}]+\}"
        r"|\\subsubsection\*?\{[^}]+\}"
        r"|\\begin\{equation\*?\}.*?\\end\{equation\*?\}"
        r"|\\begin\{align\*?\}.*?\\end\{align\*?\}"
        r"|\\begin\{figure\*?\}.*?\\end\{figure\*?\})",
        re.S,
    )
    parts = pattern.split(cleaned)
    for chunk in parts:
        c = chunk.strip()
        if not c:
            continue
        m_sec = re.match(r"^\\(sub)*section\*?\{([^}]+)\}$", c, re.S)
        if m_sec:
            lvl = 2 + c.count("sub")
            tokens.append(("heading", (lvl, preprocess_tex(m_sec.group(2), macros, bib, cited))))
            continue
        m_eq = re.match(r"^\\begin\{(equation|align)(\*?)\}(.*?)\\end\{\1\2\}$", c, re.S)
        if m_eq:
            eq_body = re.sub(r"\\label\{[^}]*\}", "", m_eq.group(3)).strip()
            if m_eq.group(2) == "*":
                num = ""
            else:
                eq_counter[0] += 1
                num = str(eq_counter[0])
            tokens.append(("equation", (eq_body, num)))
            continue
        m_fig = re.match(r"^\\begin\{figure\*?\}(.*?)\\end\{figure\*?\}$", c, re.S)
        if m_fig:
            fig_body = m_fig.group(1)
            m_img = re.search(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", fig_body)
            img_path = m_img.group(1).strip() if m_img else ""
            cap_raw = _extract_balanced_arg(fig_body, "caption") or ""
            tokens.append(("figure", (img_path, preprocess_tex(cap_raw, macros, bib, cited))))
            continue

        # Regular prose paragraphs separated by blank lines
        for para in re.split(r"\n\s*\n+", c):
            p = para.strip()
            if not p or p.startswith(("\\documentclass", "\\usepackage", "\\begin{document}", "\\end{document}", "\\bibliography", "\\input", "\\maketitle")):
                continue
            p_clean = preprocess_tex(p, macros, bib, cited)
            if p_clean:
                tokens.append(("paragraph", p_clean))
    return tokens


def load_latex_document(
    source_path: Path,
    bib_path: Path | None = None,
    macros_path: Path | None = None,
    zh_json_path: Path | None = None,
    storage_key: str | None = None,
) -> PaperDocument:
    """Load a single `.tex` file or modular `sections/` directory into PaperDocument IR."""
    source_path = Path(source_path).resolve()
    macros = load_latex_macros(macros_path)
    bib = parse_bibtex(bib_path)
    zh_data = json.loads(Path(zh_json_path).read_text(encoding="utf-8")) if zh_json_path and Path(zh_json_path).is_file() else {}
    has_zh = bool(zh_data)
    cited: set[str] = set()

    if source_path.is_dir():
        tex_files = sorted(source_path.glob("*.tex"))
    else:
        tex_files = [source_path]

    title_en = "LaTeX Manuscript"
    highlights_en: list[str] = []
    abstract_en = ""
    keywords_en = ""
    eq_counter = [0]
    blocks = []
    sec_num = 0
    sub_num = 0
    fig_num = 0

    fm_zh = zh_data.get("front_matter", {})
    sec_zh_map = zh_data.get("sections", {})
    figs_zh = zh_data.get("figures_zh", [])

    for tf in tex_files:
        raw = tf.read_text(encoding="utf-8")
        stem = tf.stem

        # Extract front matter if present
        m_title = _extract_balanced_arg(raw, "title")
        if m_title:
            title_en = preprocess_tex(m_title, macros, bib, cited)
        m_hl = re.search(r"\\begin\{highlights\}(.*?)\\end\{highlights\}", raw, re.S)
        if m_hl:
            highlights_en = [preprocess_tex(it, macros, bib, cited) for it in re.findall(r"\\item\s+(.+)", m_hl.group(1))]
        m_abs = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", raw, re.S)
        if m_abs:
            abstract_en = preprocess_tex(m_abs.group(1), macros, bib, cited)
        m_kw = re.search(r"\\begin\{keywords?\}(.*?)\\end\{keywords?\}", raw, re.S)
        if m_kw:
            keywords_en = preprocess_tex(m_kw.group(1).replace(r"\sep", ";"), macros, bib, cited)

        # Skip pure front-matter or figure-caption-only files from body prose
        if stem.startswith("00_front") or stem.endswith("figure_captions"):
            continue

        # Strip preamble & front-matter environments if single-file tex
        body_raw = raw
        if r"\begin{document}" in body_raw:
            body_raw = body_raw.split(r"\begin{document}", 1)[1]
        if r"\end{document}" in body_raw:
            body_raw = body_raw.split(r"\end{document}", 1)[0]
        for env in ("abstract", "highlights", "keywords", "keyword"):
            body_raw = re.sub(rf"\\begin\{{{env}\}}.*?\\end\{{{env}\}}", "", body_raw, flags=re.S)
        body_raw = re.sub(r"\\title\{[^}]*\}", "", body_raw)

        zsec = sec_zh_map.get(stem, {})
        z_sub_idx = 0
        z_para_idx = 0
        cur_sec_lbl = stem

        tokens = _extract_tokens_from_tex(body_raw, macros, bib, cited, eq_counter)
        for kind, val in tokens:
            if kind == "heading":
                lvl, h_en = val  # type: ignore[misc]
                if lvl == 2:
                    sec_num += 1
                    sub_num = 0
                    h_zh = zsec.get("sec_zh", "") if has_zh else ""
                    en_lbl = f"{sec_num}. {h_en}"
                    zh_lbl = f"{sec_num}. {h_zh}" if h_zh else ""
                    cur_sec_lbl = f"{en_lbl} / {h_zh}" if h_zh else en_lbl
                    blocks.append(
                        HeadingBlock(
                            bid=f"sec-{sec_num}-h",
                            level=2,
                            text=BiText(en=en_lbl, zh=zh_lbl),
                            anchor_id=f"sec-{sec_num}",
                            sec_label=cur_sec_lbl,
                        )
                    )
                else:
                    sub_num += 1
                    sub_zh_list = zsec.get("subsecs_zh", [])
                    h_zh = sub_zh_list[z_sub_idx] if (has_zh and z_sub_idx < len(sub_zh_list)) else ""
                    z_sub_idx += 1
                    en_lbl = f"{sec_num}.{sub_num}. {h_en}" if sec_num > 0 else h_en
                    zh_lbl = f"{sec_num}.{sub_num}. {h_zh}" if (h_zh and sec_num > 0) else h_zh
                    cur_sec_lbl = f"{en_lbl} / {h_zh}" if h_zh else en_lbl
                    blocks.append(
                        HeadingBlock(
                            bid=f"sec-{sec_num}-{sub_num}-h",
                            level=lvl,
                            text=BiText(en=en_lbl, zh=zh_lbl),
                            sec_label=cur_sec_lbl,
                        )
                    )
            elif kind == "equation":
                eq_body, num = val  # type: ignore[misc]
                blocks.append(EquationBlock(bid=f"eq-{num or len(blocks)}", latex=eq_body, number=num, sec_label=cur_sec_lbl))
            elif kind == "figure":
                img_path, cap_en = val  # type: ignore[misc]
                cap_zh = figs_zh[fig_num] if (has_zh and fig_num < len(figs_zh)) else ""
                fig_num += 1
                blocks.append(
                    FigureBlock(
                        bid=f"fig-{fig_num}",
                        image_path=img_path,
                        label=BiText(en=f"Fig. {fig_num}", zh=f"图 {fig_num}" if has_zh else ""),
                        caption=BiText(en=cap_en, zh=cap_zh),
                        sec_label=f"Fig. {fig_num}",
                    )
                )
            elif kind == "paragraph":
                paras_zh = zsec.get("paras_zh", [])
                p_zh = paras_zh[z_para_idx] if (has_zh and z_para_idx < len(paras_zh)) else ""
                z_para_idx += 1
                blocks.append(
                    ParagraphBlock(
                        bid=f"{stem}-p{z_para_idx}",
                        text=BiText(en=str(val), zh=p_zh),
                        sec_label=f"{cur_sec_lbl} (¶{z_para_idx})",
                    )
                )

    if bib and cited:
        sorted_keys = sorted(
            [k for k in cited if k in bib],
            key=lambda k: (bib[k]["surnames"][0].lower(), bib[k]["year"], k.lower()),
        )
        blocks.append(
            ReferenceListBlock(
                bid="references",
                heading=BiText(en="References", zh="参考文献" if has_zh else ""),
                anchor_id="references",
                items=[format_reference_harvard(bib[k]) for k in sorted_keys],
            )
        )

    hl_zh_list = fm_zh.get("highlights_zh", [])
    highlights = [
        BiText(en=it, zh=hl_zh_list[i] if i < len(hl_zh_list) else "")
        for i, it in enumerate(highlights_en)
    ]

    slug = slugify(source_path.stem)
    doc = PaperDocument(
        title=BiText(en=title_en, zh=fm_zh.get("title_zh", "")),
        highlights=highlights,
        abstract=BiText(en=abstract_en, zh=fm_zh.get("abstract_zh", "")),
        keywords=BiText(en=keywords_en, zh=fm_zh.get("keywords_zh", "")),
        blocks=blocks,
        is_bilingual=has_zh,
        primary_lang="en",
        storage_key=storage_key or f"paper_review_{slug}",
        export_prefix=source_path.stem,
        source_info={
            "format": "latex",
            "source": str(source_path),
            "bib": str(bib_path) if bib_path else "",
            "zh_json": str(zh_json_path) if zh_json_path else "",
        },
    )
    doc.detect_language_profile()
    return doc
