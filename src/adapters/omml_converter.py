"""Pure recursive Office Math Markup Language (OMML) to LaTeX converter.

Converts Word `.docx` `<m:oMath>` and `<m:oMathPara>` XML trees into clean LaTeX
strings so they flow seamlessly through `MathMlCache` into offline native MathML.
Zero file I/O; safe fallback preserves raw `<m:t>` text for any uncommon extension node.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

# Common Unicode mathematical symbols used inside OMML `<m:t>` / `<m:chr>` -> LaTeX
_UNICODE_TO_LATEX: dict[str, str] = {
    "α": r"\alpha ",
    "β": r"\beta ",
    "γ": r"\gamma ",
    "δ": r"\delta ",
    "ε": r"\varepsilon ",
    "ϵ": r"\epsilon ",
    "ζ": r"\zeta ",
    "η": r"\eta ",
    "θ": r"\theta ",
    "ϑ": r"\vartheta ",
    "ι": r"\iota ",
    "κ": r"\kappa ",
    "λ": r"\lambda ",
    "μ": r"\mu ",
    "ν": r"\nu ",
    "ξ": r"\xi ",
    "π": r"\pi ",
    "ρ": r"\rho ",
    "σ": r"\sigma ",
    "ς": r"\varsigma ",
    "τ": r"\tau ",
    "υ": r"\upsilon ",
    "φ": r"\varphi ",
    "ϕ": r"\phi ",
    "χ": r"\chi ",
    "ψ": r"\psi ",
    "ω": r"\omega ",
    "Γ": r"\Gamma ",
    "Δ": r"\Delta ",
    "Θ": r"\Theta ",
    "Λ": r"\Lambda ",
    "Ξ": r"\Xi ",
    "Π": r"\Pi ",
    "Σ": r"\Sigma ",
    "Υ": r"\Upsilon ",
    "Φ": r"\Phi ",
    "Ψ": r"\Psi ",
    "Ω": r"\Omega ",
    "±": r"\pm ",
    "∓": r"\mp ",
    "×": r"\times ",
    "÷": r"\div ",
    "·": r"\cdot ",
    "⋅": r"\cdot ",
    "∘": r"\circ ",
    "≤": r"\leq ",
    "≥": r"\geq ",
    "≠": r"\neq ",
    "≈": r"\approx ",
    "≡": r"\equiv ",
    "∼": r"\sim ",
    "≃": r"\simeq ",
    "∝": r"\propto ",
    "∞": r"\infty ",
    "∂": r"\partial ",
    "∇": r"\nabla ",
    "⊤": r"\top ",
    "⊥": r"\perp ",
    "∈": r"\in ",
    "∉": r"\notin ",
    "⊂": r"\subset ",
    "⊆": r"\subseteq ",
    "∪": r"\cup ",
    "∩": r"\cap ",
    "∀": r"\forall ",
    "∃": r"\exists ",
    "→": r"\rightarrow ",
    "←": r"\leftarrow ",
    "↔": r"\leftrightarrow ",
    "⇒": r"\Rightarrow ",
    "⇔": r"\Leftrightarrow ",
    "−": "-",
    "–": "-",
    "∑": r"\sum ",
    "∏": r"\prod ",
    "∫": r"\int ",
    "∬": r"\iint ",
    "∭": r"\iiint ",
    "∮": r"\oint ",
    "⋃": r"\bigcup ",
    "⋂": r"\bigcap ",
    "…": r"\dots ",
    "⋯": r"\cdots ",
    "⋮": r"\vdots ",
    "⋱": r"\ddots ",
    "°": r"^{\circ}",
    "′": "'",
    "″": "''",
    "⟨": r"\langle ",
    "⟩": r"\rangle ",
    "‖": r"\|",
    "√": r"\sqrt",
    "ℝ": r"\mathbb{R}",
    "ℕ": r"\mathbb{N}",
    "ℤ": r"\mathbb{Z}",
    "ℚ": r"\mathbb{Q}",
    "ℂ": r"\mathbb{C}",
    "𝔼": r"\mathbb{E}",
    "ℙ": r"\mathbb{P}",
    "ℓ": r"\ell ",
    "ℏ": r"\hbar ",
    "\u2009": r"\,",
    "\u200a": r"\,",
    "\u200b": "",
    "\ufeff": "",
}

_NARY_MAP: dict[str, str] = {
    "∑": r"\sum",
    "∏": r"\prod",
    "∐": r"\coprod",
    "∫": r"\int",
    "∬": r"\iint",
    "∭": r"\iiint",
    "∮": r"\oint",
    "⋃": r"\bigcup",
    "⋂": r"\bigcap",
    "⋁": r"\bigvee",
    "⋀": r"\bigwedge",
}

_ACCENT_MAP: dict[str, str] = {
    "\u0302": r"\hat",      # combining circumflex
    "^": r"\hat",
    "\u0303": r"\tilde",    # combining tilde
    "~": r"\tilde",
    "\u0304": r"\bar",      # combining macron
    "\u0305": r"\overline", # combining overline
    "\u0307": r"\dot",      # combining dot above
    "\u0308": r"\ddot",     # combining diaeresis
    "\u20d7": r"\vec",      # combining right arrow above
    "→": r"\vec",
    "\u0306": r"\breve",
    "\u030c": r"\check",
}

_KNOWN_FUNCS: set[str] = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "exp", "ln", "log", "lg", "lim", "limsup", "liminf",
    "max", "min", "sup", "inf", "arg", "det", "dim", "gcd", "ker", "Pr", "deg",
}

_LIMIT_OPS: set[str] = {"lim", "limsup", "liminf", "max", "min", "sup", "inf"}

_DELIM_ESCAPE: dict[str, str] = {
    "(": "(",
    ")": ")",
    "[": "[",
    "]": "]",
    "{": r"\{",
    "}": r"\}",
    "|": "|",
    "‖": r"\|",
    "⟨": r"\langle",
    "⟩": r"\rangle",
    "⌊": r"\lfloor",
    "⌋": r"\rfloor",
    "⌈": r"\lceil",
    "⌉": r"\rceil",
    "/": "/",
    "\\": r"\backslash",
    "": ".",
}

_LATEX_SPECIAL_ESCAPE: dict[str, str] = {
    "%": r"\%",
    "&": r"\&",
    "#": r"\#",
    "$": r"\$",
    "_": r"\_",
}


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _attr_val(el: Any, name: str = "val") -> str | None:
    for k, v in el.attrib.items():
        if _local(k) == name:
            return str(v)
    return None


def _child(el: Any, local_name: str) -> Any | None:
    for ch in el:
        if _local(ch.tag) == local_name:
            return ch
    return None


def _children(el: Any, local_name: str) -> list[Any]:
    return [ch for ch in el if _local(ch.tag) == local_name]


def _translate_math_char(ch: str) -> str:
    if ch in _UNICODE_TO_LATEX:
        return _UNICODE_TO_LATEX[ch]
    if ch in _LATEX_SPECIAL_ESCAPE:
        return _LATEX_SPECIAL_ESCAPE[ch]
    cp = ord(ch)
    # Handle Unicode Mathematical Alphanumeric Symbols (U+1D400-U+1D7FF) emitted by Word Equation Editor
    if 0x1D400 <= cp <= 0x1D7FF:
        norm = unicodedata.normalize("NFKD", ch)
        if norm and norm != ch:
            mapped = "".join(_UNICODE_TO_LATEX.get(c, c) for c in norm)
            # Detect bold / blackboard-bold / script / fraktur styles via Unicode name
            uname = unicodedata.name(ch, "")
            if "DOUBLE-STRUCK" in uname and norm.isalnum():
                return rf"\mathbb{{{norm}}}"
            if "SCRIPT" in uname and norm.isalpha():
                return rf"\mathcal{{{norm}}}"
            if "FRAKTUR" in uname and norm.isalpha():
                return rf"\mathfrak{{{norm}}}"
            if "BOLD" in uname:
                if "ITALIC" in uname or mapped.startswith("\\"):
                    return rf"\boldsymbol{{{mapped.strip()}}}"
                if norm.isalnum():
                    return rf"\mathbf{{{norm}}}"
            return mapped
    return ch


def _translate_math_text(raw: str) -> str:
    return "".join(_translate_math_char(ch) for ch in raw)


def _escape_for_mathrm(raw: str) -> str:
    out: list[str] = []
    for ch in raw:
        if ch in _LATEX_SPECIAL_ESCAPE:
            out.append(_LATEX_SPECIAL_ESCAPE[ch])
        elif ch == " ":
            out.append(r"\,")
        elif ch in ("−", "–"):
            out.append("-")
        elif ch in ("\u200b", "\ufeff"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def _convert_run(el: Any) -> str:
    parts: list[str] = []
    is_normal_text = False
    sty_val = ""
    scr_val = ""
    rpr = _child(el, "rPr")
    if rpr is not None:
        nor = _child(rpr, "nor")
        sty = _child(rpr, "sty")
        scr = _child(rpr, "scr")
        if sty is not None and _attr_val(sty):
            sty_val = _attr_val(sty) or ""
        if scr is not None and _attr_val(scr):
            scr_val = _attr_val(scr) or ""
        if nor is not None or sty_val == "p":
            is_normal_text = True

    for ch in el:
        loc = _local(ch.tag)
        if loc == "t" and ch.text:
            parts.append(ch.text)
    raw = "".join(parts)
    if not raw:
        return ""

    # Clean zero-width characters
    raw_clean = raw.replace("\u200b", "").replace("\ufeff", "")
    if not raw_clean:
        return ""

    if scr_val == "double-struck" and re.fullmatch(r"[A-Za-z0-9]+", raw_clean):
        return rf"\mathbb{{{raw_clean}}}"
    if scr_val == "script" and re.fullmatch(r"[A-Za-z]+", raw_clean):
        return rf"\mathcal{{{raw_clean}}}"
    if scr_val == "fraktur" and re.fullmatch(r"[A-Za-z]+", raw_clean):
        return rf"\mathfrak{{{raw_clean}}}"

    converted = _translate_math_text(raw_clean)

    if sty_val == "b":
        if re.fullmatch(r"[A-Za-z0-9]+", raw_clean):
            return rf"\mathbf{{{raw_clean}}}"
        return rf"\boldsymbol{{{converted.strip()}}}"
    if sty_val == "bi":
        return rf"\boldsymbol{{{converted.strip()}}}"

    # Only wrap alphabetic upright runs in \mathrm{...} (never wrap bare punctuation or pure numbers)
    if is_normal_text and re.search(r"[A-Za-z]", raw_clean) and re.fullmatch(r"[A-Za-z0-9.,;: _\-/%]+", raw_clean):
        return rf"\mathrm{{{_escape_for_mathrm(raw_clean)}}}"
    return converted


def _convert_children(el: Any) -> str:
    if el is None:
        return ""
    return "".join(_convert_node(ch) for ch in el)


def _convert_frac(el: Any) -> str:
    num = _convert_children(_child(el, "num"))
    den = _convert_children(_child(el, "den"))
    fpr = _child(el, "fPr")
    ftype = None
    if fpr is not None:
        t_el = _child(fpr, "type")
        if t_el is not None:
            ftype = _attr_val(t_el)
    if ftype == "noBar":
        return rf"\binom{{{num}}}{{{den}}}"
    if ftype == "lin":
        return f"({num})/({den})"
    return rf"\frac{{{num}}}{{{den}}}"


def _convert_rad(el: Any) -> str:
    deg = _convert_children(_child(el, "deg")).strip()
    body = _convert_children(_child(el, "e"))
    if deg:
        return rf"\sqrt[{deg}]{{{body}}}"
    return rf"\sqrt{{{body}}}"


def _convert_nary(el: Any) -> str:
    op = r"\int"
    npr = _child(el, "naryPr")
    if npr is not None:
        chr_el = _child(npr, "chr")
        if chr_el is not None:
            val = _attr_val(chr_el)
            if val:
                op = _NARY_MAP.get(val, _translate_math_text(val).strip() or op)
    sub = _convert_children(_child(el, "sub")).strip()
    sup = _convert_children(_child(el, "sup")).strip()
    body = _convert_children(_child(el, "e")).strip()
    res = op
    if sub:
        res += f"_{{{sub}}}"
    if sup:
        res += f"^{{{sup}}}"
    return f"{res} {body}".strip()


def _convert_delim(el: Any) -> str:
    beg = "("
    end = ")"
    sep = ","
    dpr = _child(el, "dPr")
    if dpr is not None:
        b_el = _child(dpr, "begChr")
        e_el = _child(dpr, "endChr")
        s_el = _child(dpr, "sepChr")
        if b_el is not None and _attr_val(b_el) is not None:
            beg = _attr_val(b_el) or ""
        if e_el is not None and _attr_val(e_el) is not None:
            end = _attr_val(e_el) or ""
        if s_el is not None and _attr_val(s_el) is not None:
            sep = _attr_val(s_el) or ""

    elems = [_convert_children(e) for e in _children(el, "e")]
    sep_out = _translate_math_text(sep) if sep else ""
    inner = (f" {sep_out} " if sep_out else " ").join(elems)

    if beg in _DELIM_ESCAPE and end in _DELIM_ESCAPE:
        lb = _DELIM_ESCAPE[beg]
        rb = _DELIM_ESCAPE[end]
        return rf"\left{lb} {inner} \right{rb}"
    # Graceful fallback if Word uses an exotic non-TeX delimiter symbol
    return f"{_translate_math_text(beg)}{inner}{_translate_math_text(end)}"


def _convert_func(el: Any) -> str:
    fname = _convert_children(_child(el, "fName")).strip()
    body = _convert_children(_child(el, "e")).strip()
    # Coalesce adjacent \mathrm{l}\mathrm{n} before checking known function names
    fname_merged = _coalesce_mathrm(fname)
    clean_name = re.sub(r"^\\mathrm\{([A-Za-z]+)\}$", r"\1", fname_merged).strip()
    if clean_name in _KNOWN_FUNCS:
        return rf"\{clean_name} {body}".strip()
    return f"{fname_merged} {body}".strip()


def _convert_acc(el: Any) -> str:
    acc_cmd = r"\hat"
    apr = _child(el, "accPr")
    if apr is not None:
        chr_el = _child(apr, "chr")
        if chr_el is not None and _attr_val(chr_el):
            acc_cmd = _ACCENT_MAP.get(_attr_val(chr_el) or "", r"\hat")
    body = _convert_children(_child(el, "e")).strip()
    return rf"{acc_cmd}{{{body}}}"


def _convert_bar(el: Any) -> str:
    pos = "top"
    bpr = _child(el, "barPr")
    if bpr is not None:
        p_el = _child(bpr, "pos")
        if p_el is not None and _attr_val(p_el):
            pos = _attr_val(p_el) or "top"
    body = _convert_children(_child(el, "e")).strip()
    cmd = r"\underline" if pos == "bot" else r"\overline"
    return rf"{cmd}{{{body}}}"


def _convert_matrix(el: Any) -> str:
    rows: list[str] = []
    for mr in _children(el, "mr"):
        cells = [_convert_children(e).strip() for e in _children(mr, "e")]
        rows.append(" & ".join(cells))
    return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"


def _convert_eq_arr(el: Any) -> str:
    lines = [_convert_children(e).strip() for e in _children(el, "e")]
    lines = [ln for ln in lines if ln]
    if len(lines) <= 1:
        return lines[0] if lines else ""
    return r"\begin{aligned} " + r" \\ ".join(lines) + r" \end{aligned}"


def _wrap_script_base(base: str) -> str:
    if not base:
        return ""
    if base.startswith("{") and base.endswith("}"):
        return base
    if re.fullmatch(r"[A-Za-z0-9]+|\\[A-Za-z]+", base):
        return base
    return f"{{{base}}}"


def _convert_node(el: Any) -> str:
    loc = _local(el.tag)
    if loc in ("oMath", "oMathPara", "e", "box", "borderBox", "groupChr", "phant", "deg", "num", "den", "sub", "sup", "lim"):
        if loc == "groupChr":
            body = _convert_children(_child(el, "e")).strip()
            gpr = _child(el, "groupChrPr")
            chr_v = ""
            pos_v = "bot"
            if gpr is not None:
                c_el = _child(gpr, "chr")
                p_el = _child(gpr, "pos")
                if c_el is not None and _attr_val(c_el):
                    chr_v = _attr_val(c_el) or ""
                if p_el is not None and _attr_val(p_el):
                    pos_v = _attr_val(p_el) or "bot"
            if chr_v in ("⏞", "︷") or (chr_v == "" and pos_v == "top"):
                return rf"\overbrace{{{body}}}"
            if chr_v in ("⏟", "︸"):
                return rf"\underbrace{{{body}}}"
            return body
        return _convert_children(el)

    if loc == "r":
        return _convert_run(el)
    if loc == "f":
        return _convert_frac(el)
    if loc == "sSup":
        base = _wrap_script_base(_convert_children(_child(el, "e")).strip())
        sup = _convert_children(_child(el, "sup")).strip()
        return f"{base}^{{{sup}}}"
    if loc == "sSub":
        base = _wrap_script_base(_convert_children(_child(el, "e")).strip())
        sub = _convert_children(_child(el, "sub")).strip()
        return f"{base}_{{{sub}}}"
    if loc == "sSubSup":
        base = _wrap_script_base(_convert_children(_child(el, "e")).strip())
        sub = _convert_children(_child(el, "sub")).strip()
        sup = _convert_children(_child(el, "sup")).strip()
        return f"{base}_{{{sub}}}^{{{sup}}}"
    if loc == "sPre":
        base = _convert_children(_child(el, "e")).strip()
        sub = _convert_children(_child(el, "sub")).strip()
        sup = _convert_children(_child(el, "sup")).strip()
        return f"{{}}_{{{sub}}}^{{{sup}}}{base}"
    if loc == "rad":
        return _convert_rad(el)
    if loc == "nary":
        return _convert_nary(el)
    if loc == "d":
        return _convert_delim(el)
    if loc == "func":
        return _convert_func(el)
    if loc == "acc":
        return _convert_acc(el)
    if loc == "bar":
        return _convert_bar(el)
    if loc == "m":
        return _convert_matrix(el)
    if loc == "eqArr":
        return _convert_eq_arr(el)
    if loc == "limLow":
        base = _coalesce_mathrm(_convert_children(_child(el, "e")).strip())
        lim = _convert_children(_child(el, "lim")).strip()
        clean_base = re.sub(r"^\\mathrm\{([A-Za-z]+)\}$", r"\1", base).strip()
        if clean_base in _LIMIT_OPS:
            return rf"\{clean_base}_{{{lim}}}"
        return rf"\underset{{{lim}}}{{{base}}}"
    if loc == "limUpp":
        base = _convert_children(_child(el, "e")).strip()
        lim = _convert_children(_child(el, "lim")).strip()
        return rf"\overset{{{lim}}}{{{base}}}"
    if loc.endswith("Pr") or loc in ("ctrlPr", "argPr", "rPr"):
        return ""
    if loc == "t" and el.text:
        return _translate_math_text(el.text)

    # Safe fallback: walk children so unknown OMML wrapper tags never drop text
    return _convert_children(el)


def _coalesce_mathrm(latex: str) -> str:
    """Merge adjacent `\\mathrm{a}\\mathrm{b}` runs emitted character-by-character by Word."""
    prev = None
    cur = latex
    while prev != cur:
        prev = cur
        cur = re.sub(r"\\mathrm\{([^{}]+)\}\\mathrm\{([^{}]+)\}", r"\\mathrm{\1\2}", cur)
    return cur


def omml_to_latex(omml_element: Any) -> str:
    """Convert an OMML XML element (`<m:oMath>` or `<m:oMathPara>`) into a clean LaTeX string."""
    raw = _convert_node(omml_element)
    merged = _coalesce_mathrm(raw)
    cleaned = re.sub(r"\s+", " ", merged).strip()
    return cleaned
