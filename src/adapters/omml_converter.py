"""Pure recursive Office Math Markup Language (OMML) to LaTeX converter.

Converts Word `.docx` `<m:oMath>` and `<m:oMathPara>` XML trees into clean LaTeX
strings so they flow seamlessly through `MathMlCache` into offline native MathML.
Zero file I/O; safe fallback preserves raw `<m:t>` text for any uncommon extension node.
"""

from __future__ import annotations

import re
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
    "∝": r"\propto ",
    "∞": r"\infty ",
    "∂": r"\partial ",
    "∇": r"\nabla ",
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
    "∑": r"\sum",
    "∏": r"\prod",
    "∫": r"\int",
    "∬": r"\iint",
    "∭": r"\iiint",
    "∮": r"\oint",
    "⋃": r"\bigcup",
    "⋂": r"\bigcap",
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

_DELIM_ESCAPE: dict[str, str] = {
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
    "": ".",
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


def _translate_math_text(raw: str) -> str:
    out: list[str] = []
    for ch in raw:
        out.append(_UNICODE_TO_LATEX.get(ch, ch))
    return "".join(out)


def _convert_run(el: Any) -> str:
    parts: list[str] = []
    is_normal_text = False
    rpr = _child(el, "rPr")
    if rpr is not None:
        nor = _child(rpr, "nor")
        sty = _child(rpr, "sty")
        if nor is not None:
            is_normal_text = True
        elif sty is not None and _attr_val(sty) == "p":
            is_normal_text = True

    for ch in el:
        loc = _local(ch.tag)
        if loc == "t" and ch.text:
            parts.append(ch.text)
    raw = "".join(parts)
    if not raw:
        return ""
    converted = _translate_math_text(raw)
    if is_normal_text and re.fullmatch(r"[A-Za-z0-9.,;: _\-]+", raw):
        return rf"\mathrm{{{raw}}}"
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

    lb = _DELIM_ESCAPE.get(beg, beg)
    rb = _DELIM_ESCAPE.get(end, end)
    elems = [_convert_children(e) for e in _children(el, "e")]
    inner = (f" {sep} " if sep else " ").join(elems)
    return rf"\left{lb} {inner} \right{rb}"


def _convert_func(el: Any) -> str:
    fname = _convert_children(_child(el, "fName")).strip()
    body = _convert_children(_child(el, "e")).strip()
    # Unwrap \mathrm{sin} if present
    clean_name = re.sub(r"^\\mathrm\{([A-Za-z]+)\}$", r"\1", fname).strip()
    if clean_name in _KNOWN_FUNCS:
        return rf"\{clean_name} {body}".strip()
    return f"{fname} {body}".strip()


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
        base = _convert_children(_child(el, "e")).strip()
        lim = _convert_children(_child(el, "lim")).strip()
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


def omml_to_latex(omml_element: Any) -> str:
    """Convert an OMML XML element (`<m:oMath>` or `<m:oMathPara>`) into a clean LaTeX string."""
    raw = _convert_node(omml_element)
    cleaned = re.sub(r"\s+", " ", raw).strip()
    return cleaned
