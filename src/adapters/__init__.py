"""Pluggable manuscript input adapters converting Markdown, LaTeX, Word, or JSON into PaperDocument IR."""

from .docx_adapter import load_docx_document
from .json_adapter import load_json_document
from .latex_adapter import load_latex_document
from .markdown_adapter import load_markdown_document

__all__ = [
    "load_markdown_document",
    "load_latex_document",
    "load_docx_document",
    "load_json_document",
]
