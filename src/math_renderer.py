"""Offline MathML batch renderer powered by Pandoc with safe graceful fallback."""

from __future__ import annotations

import html
import re
import shutil
import subprocess


class MathMlCache:
    """Batch-convert LaTeX math strings into native offline HTML5 MathML via Pandoc.

    If `pandoc` is not installed on PATH or fails, falls back cleanly to escaped
    styled LaTeX code spans so builds never crash on minimal environments.
    """

    def __init__(self, use_pandoc: bool = True) -> None:
        self._inline: dict[str, str] = {}
        self._block: dict[str, str] = {}
        self._pandoc_bin = shutil.which("pandoc") if use_pandoc else None

    @property
    def pandoc_available(self) -> bool:
        return self._pandoc_bin is not None

    def warm(self, inline_exprs: list[str], block_exprs: list[str]) -> None:
        in_todo = [e.strip() for e in dict.fromkeys(inline_exprs) if e and e.strip() and e.strip() not in self._inline]
        bl_todo = [e.strip() for e in dict.fromkeys(block_exprs) if e and e.strip() and e.strip() not in self._block]
        if not in_todo and not bl_todo:
            return

        if not self._pandoc_bin:
            for e in in_todo:
                self._inline[e] = self._fallback_inline(e)
            for e in bl_todo:
                self._block[e] = self._fallback_block(e)
            return

        lines: list[str] = []
        for i, e in enumerate(in_todo):
            lines.append(f"INL{i}TAG ${e}$ INL{i}END")
        for j, e in enumerate(bl_todo):
            lines.append(f"BLK{j}START\n\n$${e}$$\n\nBLK{j}END")

        try:
            res = subprocess.run(
                [self._pandoc_bin, "-f", "markdown+tex_math_dollars", "-t", "html5", "--mathml"],
                input=("\n\n".join(lines) + "\n").encode("utf-8"),
                capture_output=True,
                check=True,
            )
            out = res.stdout.decode("utf-8")
        except (subprocess.SubprocessError, OSError):
            for e in in_todo:
                self._inline[e] = self._fallback_inline(e)
            for e in bl_todo:
                self._block[e] = self._fallback_block(e)
            return

        for i, e in enumerate(in_todo):
            m = re.search(rf"INL{i}TAG\s*(.*?)\s*INL{i}END", out, re.S)
            self._inline[e] = m.group(1).strip() if m else self._fallback_inline(e)
        for j, e in enumerate(bl_todo):
            m = re.search(rf"BLK{j}START</p>\s*(.*?)\s*<p>BLK{j}END", out, re.S)
            if m:
                body = re.sub(r"^<p>|</p>$", "", m.group(1).strip())
                self._block[e] = body
            else:
                self._block[e] = self._fallback_block(e)

    @staticmethod
    def _fallback_inline(expr: str) -> str:
        return f'<code class="math-fallback">${html.escape(expr)}$</code>'

    @staticmethod
    def _fallback_block(expr: str) -> str:
        return f'<div class="math-fallback-block">$${html.escape(expr)}$$</div>'

    def inline(self, expr: str) -> str:
        key = expr.strip()
        return self._inline.get(key, self._fallback_inline(key))

    def block(self, expr: str) -> str:
        key = expr.strip()
        return self._block.get(key, self._fallback_block(key))


_INLINE_MATH_RE = re.compile(r"(?<!\\)\$([^$\n]+?)(?<!\\)\$")
_INLINE_TOKEN_RE = re.compile(
    r"((?<!\\)\$[^$\n]+?(?<!\\)\$"
    r"|\\emph\{[^}]*\}"
    r"|\\textbf\{[^}]*\}"
    r"|\\texttt\{[^}]*\}"
    r"|\*\*[^*\n]+?\*\*"
    r"|\*[^*\n]+?\*"
    r"|`[^`\n]+?`)"
)


def collect_inline_math(strings: list[str]) -> list[str]:
    """Extract all inline `$...$` LaTeX expressions from a list of text strings."""
    out: list[str] = []
    for s in strings:
        if not s:
            continue
        for m in _INLINE_MATH_RE.finditer(s):
            out.append(m.group(1).strip())
    return out


def render_inline_html(text: str, mml: MathMlCache) -> str:
    """Render inline LaTeX/Markdown emphasis, bold, code, and `$math$` into safe HTML."""
    if not text:
        return ""
    text = text.replace("``", "“").replace("''", "”")
    parts: list[str] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            chunk = text[pos : m.start()].replace(r"\%", "%").replace(r"\$", "$")
            parts.append(html.escape(chunk))
        tok = m.group(0)
        if tok.startswith("$") and tok.endswith("$"):
            parts.append(mml.inline(tok[1:-1].strip()))
        elif tok.startswith(r"\emph{"):
            parts.append(f"<em>{render_inline_html(tok[6:-1], mml)}</em>")
        elif tok.startswith(r"\textbf{"):
            parts.append(f"<strong>{render_inline_html(tok[8:-1], mml)}</strong>")
        elif tok.startswith(r"\texttt{"):
            parts.append(f"<code>{html.escape(tok[8:-1])}</code>")
        elif tok.startswith("**") and tok.endswith("**"):
            parts.append(f"<strong>{render_inline_html(tok[2:-2], mml)}</strong>")
        elif tok.startswith("*") and tok.endswith("*"):
            parts.append(f"<em>{render_inline_html(tok[1:-1], mml)}</em>")
        elif tok.startswith("`") and tok.endswith("`"):
            parts.append(f"<code>{html.escape(tok[1:-1])}</code>")
        pos = m.end()
    if pos < len(text):
        tail = text[pos:].replace(r"\%", "%").replace(r"\$", "$")
        parts.append(html.escape(tail))
    return "".join(parts)
