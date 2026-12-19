"""OOXML parser helpers for Word (.docx) Track Changes, Comments, and OMML equations."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .omml_converter import omml_to_latex


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _get_attr(el: Any, local_name: str) -> str:
    for k, v in el.attrib.items():
        if _local(k) == local_name:
            return str(v)
    return ""


@dataclass
class DocxCommentMeta:
    comment_id: str
    author: str
    date: str
    text: str
    status: str = "open"  # "open" | "resolved"
    parent_id: str = ""


@dataclass
class ParagraphCommentAnchor:
    comment_id: str
    quote: str = ""


@dataclass
class RichParagraph:
    text: str
    orig_text: str | None = None  # Non-None when Track Changes exist in `track` mode
    display_equations: list[str] = field(default_factory=list)
    comments: list[ParagraphCommentAnchor] = field(default_factory=list)
    revision_authors: list[str] = field(default_factory=list)


def _extract_comment_body_text(comment_el: ET.Element) -> str:
    """Extract clean text (including any OMML math) from a `<w:comment>` element."""
    paras: list[str] = []
    for p in comment_el.iter():
        if _local(p.tag) != "p":
            continue
        parts: list[str] = []
        for node in p:
            loc = _local(node.tag)
            if loc in ("oMath", "oMathPara"):
                ltx = omml_to_latex(node)
                if ltx:
                    parts.append(f"${ltx}$")
            else:
                for sub in node.iter():
                    sloc = _local(sub.tag)
                    if sloc == "t" and sub.text:
                        parts.append(sub.text)
                    elif sloc in ("tab", "br", "cr"):
                        parts.append(" ")
        line = re.sub(r"\s+", " ", "".join(parts)).strip()
        if line:
            paras.append(line)
    return "\n".join(paras)


def load_docx_comments_meta(docx_path: Path) -> dict[str, DocxCommentMeta]:
    """Read `word/comments.xml` (and optional `word/commentsExtended.xml`) from a `.docx` file."""
    comments: dict[str, DocxCommentMeta] = {}
    if not docx_path.is_file():
        return comments

    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            names = set(zf.namelist())
            if "word/comments.xml" not in names:
                return comments

            # Optional Word 2013+ extended status (`w15:done="1"`, threaded `paraIdParent`)
            done_by_para: dict[str, bool] = {}
            parent_para_map: dict[str, str] = {}
            if "word/commentsExtended.xml" in names:
                try:
                    ext_root = ET.fromstring(zf.read("word/commentsExtended.xml"))
                    for ex in ext_root.iter():
                        if _local(ex.tag) == "commentEx":
                            pid = _get_attr(ex, "paraId")
                            if pid:
                                done_by_para[pid] = _get_attr(ex, "done") == "1"
                                ppid = _get_attr(ex, "paraIdParent")
                                if ppid:
                                    parent_para_map[pid] = ppid
                except Exception:
                    pass

            c_root = ET.fromstring(zf.read("word/comments.xml"))
            para_id_to_cid: dict[str, str] = {}
            cid_para_ids: dict[str, list[str]] = {}

            for c_el in c_root:
                if _local(c_el.tag) != "comment":
                    continue
                cid = _get_attr(c_el, "id")
                if not cid:
                    continue
                author = _get_attr(c_el, "author").strip() or "Word Author"
                raw_date = _get_attr(c_el, "date").strip()
                # Format ISO timestamp cleanly: 2026-12-18T10:30:00Z -> 2026-12-18 10:30
                date_str = raw_date.replace("T", " ").rstrip("Z")[:16] if raw_date else ""
                body = _extract_comment_body_text(c_el)

                pids: list[str] = []
                for p in c_el.iter():
                    if _local(p.tag) == "p":
                        pid = _get_attr(p, "paraId")
                        if pid:
                            pids.append(pid)
                            para_id_to_cid[pid] = cid
                cid_para_ids[cid] = pids

                is_done = any(done_by_para.get(pid, False) for pid in pids)
                comments[cid] = DocxCommentMeta(
                    comment_id=cid,
                    author=author,
                    date=date_str,
                    text=body,
                    status="resolved" if is_done else "open",
                )

            # Link parent comment IDs for replies
            for cid, pids in cid_para_ids.items():
                for pid in pids:
                    ppid = parent_para_map.get(pid)
                    if ppid and ppid in para_id_to_cid:
                        comments[cid].parent_id = para_id_to_cid[ppid]
                        break
    except Exception:
        return comments

    return comments


def _clean_space(s: str) -> str:
    s = re.sub(r"[ \t\r\n]+", " ", s)
    return s.strip()


def extract_paragraph_rich(
    p_elem: Any,
    revision_mode: str = "track",
    active_comment_ranges: dict[str, list[str]] | None = None,
) -> RichParagraph:
    """Walk a `<w:p>` OOXML element extracting Track Changes, OMML equations, and comment anchors.

    Parameters
    ----------
    p_elem : lxml/ET element for `<w:p>`
    revision_mode : `"track"` | `"accept"` | `"reject"`
    active_comment_ranges : optional mutable dict `{comment_id: [quote_chunks]}` persisted
        across paragraphs so multi-paragraph Word comment ranges are captured accurately.
    """
    rev_parts: list[str] = []
    orig_parts: list[str] = []
    rev_display_eqs: list[str] = []
    orig_display_eqs: list[str] = []
    rev_authors: list[str] = []
    para_comment_quotes: dict[str, list[str]] = {}
    referenced_cids: list[str] = []

    active_ranges = active_comment_ranges if active_comment_ranges is not None else {}

    def _emit_rev(txt: str) -> None:
        if not txt:
            return
        rev_parts.append(txt)
        for cid in list(active_ranges.keys()):
            active_ranges[cid].append(txt)
            para_comment_quotes.setdefault(cid, []).append(txt)

    def _emit_orig(txt: str) -> None:
        if txt:
            orig_parts.append(txt)

    def _walk(node: Any, in_ins: bool = False, in_del: bool = False) -> None:
        loc = _local(node.tag)

        # Ignore property / non-text metadata elements
        if loc in ("pPr", "rPr", "tblPr", "tcPr", "sectPr", "bookmarkStart", "bookmarkEnd", "proofErr", "instrText"):
            return

        if loc == "commentRangeStart":
            cid = _get_attr(node, "id")
            if cid:
                active_ranges.setdefault(cid, [])
                para_comment_quotes.setdefault(cid, [])
                if cid not in referenced_cids:
                    referenced_cids.append(cid)
            return

        if loc == "commentRangeEnd":
            cid = _get_attr(node, "id")
            if cid:
                if cid not in referenced_cids:
                    referenced_cids.append(cid)
                if cid in active_ranges:
                    # Capture accumulated quote before closing
                    if cid not in para_comment_quotes or not para_comment_quotes[cid]:
                        para_comment_quotes[cid] = list(active_ranges[cid])
                    del active_ranges[cid]
            return

        if loc == "commentReference":
            cid = _get_attr(node, "id")
            if cid and cid not in referenced_cids:
                referenced_cids.append(cid)
            return

        if loc == "ins":
            author = _get_attr(node, "author").strip()
            if author and author not in rev_authors:
                rev_authors.append(author)
            for ch in node:
                _walk(ch, in_ins=True, in_del=in_del)
            return

        if loc in ("del", "moveFrom"):
            author = _get_attr(node, "author").strip()
            if author and author not in rev_authors:
                rev_authors.append(author)
            for ch in node:
                _walk(ch, in_ins=in_ins, in_del=True)
            return

        if loc == "moveTo":
            author = _get_attr(node, "author").strip()
            if author and author not in rev_authors:
                rev_authors.append(author)
            for ch in node:
                _walk(ch, in_ins=True, in_del=in_del)
            return

        if loc == "oMathPara":
            ltx = omml_to_latex(node)
            if ltx:
                if in_ins and in_del:
                    return
                if in_del:
                    orig_display_eqs.append(ltx)
                    _emit_orig(f"${ltx}$")
                elif in_ins:
                    rev_display_eqs.append(ltx)
                    _emit_rev(f"${ltx}$")
                else:
                    rev_display_eqs.append(ltx)
                    orig_display_eqs.append(ltx)
            return

        if loc == "oMath":
            ltx = omml_to_latex(node)
            if ltx:
                if in_ins and in_del:
                    return
                tok = f"${ltx}$"
                if in_del:
                    _emit_orig(tok)
                elif in_ins:
                    _emit_rev(tok)
                else:
                    _emit_rev(tok)
                    _emit_orig(tok)
            return

        if loc == "t":
            txt = node.text or ""
            if in_ins and in_del:
                return
            if in_del:
                _emit_orig(txt)
            elif in_ins:
                _emit_rev(txt)
            else:
                _emit_rev(txt)
                _emit_orig(txt)
            return

        if loc == "delText":
            txt = node.text or ""
            if not in_ins:
                _emit_orig(txt)
            return

        if loc in ("tab", "br", "cr"):
            if in_ins and in_del:
                return
            if in_del:
                _emit_orig(" ")
            elif in_ins:
                _emit_rev(" ")
            else:
                _emit_rev(" ")
                _emit_orig(" ")
            return

        if loc == "noBreakHyphen":
            if in_ins and in_del:
                return
            if in_del:
                _emit_orig("-")
            elif in_ins:
                _emit_rev("-")
            else:
                _emit_rev("-")
                _emit_orig("-")
            return

        # Recurse into `<w:r>`, `<w:hyperlink>`, `<w:smartTag>`, `<w:sdt>`, etc.
        for ch in node:
            _walk(ch, in_ins=in_ins, in_del=in_del)

    for child in p_elem:
        _walk(child)

    rev_str = _clean_space("".join(rev_parts))
    orig_str = _clean_space("".join(orig_parts))

    # Build comment anchors for this paragraph (deduplicated, preserving order)
    # Also attach any still-open cross-paragraph comment ranges that accumulated text here
    all_cids = list(referenced_cids)
    for cid in para_comment_quotes:
        if cid not in all_cids:
            all_cids.append(cid)

    anchors: list[ParagraphCommentAnchor] = []
    seen_cids: set[str] = set()
    for cid in all_cids:
        if cid in seen_cids:
            continue
        seen_cids.add(cid)
        q = _clean_space("".join(para_comment_quotes.get(cid, [])))[:260]
        # If a comment range started at the very end of this paragraph (still active, no text yet),
        # defer emitting it to the following paragraph where its quoted text appears.
        if cid in active_ranges and not q and cid not in [
            _get_attr(n, "id") for n in p_elem.iter() if _local(n.tag) == "commentReference"
        ]:
            continue
        anchors.append(ParagraphCommentAnchor(comment_id=cid, quote=q))

    if revision_mode == "accept":
        return RichParagraph(
            text=rev_str,
            orig_text=None,
            display_equations=rev_display_eqs,
            comments=anchors,
            revision_authors=rev_authors,
        )
    if revision_mode == "reject":
        return RichParagraph(
            text=orig_str,
            orig_text=None,
            display_equations=orig_display_eqs,
            comments=anchors,
            revision_authors=rev_authors,
        )

    # Default `"track"` mode: show revised text, preserve original text when different
    orig_out = orig_str if orig_str != rev_str else None
    return RichParagraph(
        text=rev_str,
        orig_text=orig_out,
        display_equations=rev_display_eqs,
        comments=anchors,
        revision_authors=rev_authors,
    )


def extract_table_cell_rich(
    cell_elem: Any,
    revision_mode: str = "track",
    active_comment_ranges: dict[str, list[str]] | None = None,
) -> tuple[str, list[ParagraphCommentAnchor]]:
    """Extract cell text (including OMML math and Track Changes) plus any Word comment anchors."""
    parts: list[str] = []
    cell_comments: list[ParagraphCommentAnchor] = []
    for ch in cell_elem:
        if _local(ch.tag) == "p":
            rp = extract_paragraph_rich(
                ch,
                revision_mode=revision_mode,
                active_comment_ranges=active_comment_ranges,
            )
            seg = rp.text
            if rp.display_equations:
                eq_join = " ".join(f"${eq}$" for eq in rp.display_equations)
                seg = f"{seg} {eq_join}".strip() if seg else eq_join
            if seg:
                parts.append(seg)
            for anc in rp.comments:
                if not anc.quote and seg:
                    cell_comments.append(ParagraphCommentAnchor(comment_id=anc.comment_id, quote=seg[:260]))
                else:
                    cell_comments.append(anc)
    return " ".join(parts).strip(), cell_comments


def extract_table_cell_text(cell_elem: Any, revision_mode: str = "track") -> str:
    """Extract rich text (including OMML math and Track Changes) from a `<w:tc>` cell."""
    txt, _ = extract_table_cell_rich(cell_elem, revision_mode=revision_mode)
    return txt
