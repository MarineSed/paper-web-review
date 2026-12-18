"""Canonical Paper Intermediate Representation (IR) shared by all input adapters and the HTML builder."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class BiText:
    """Bilingual or monolingual text unit."""

    en: str = ""
    zh: str = ""

    def has_en(self) -> bool:
        return bool(self.en and self.en.strip())

    def has_zh(self) -> bool:
        return bool(self.zh and self.zh.strip())

    def primary(self, lang: str = "en") -> str:
        if lang == "zh":
            return self.zh or self.en
        return self.en or self.zh

    def all_texts(self) -> list[str]:
        out: list[str] = []
        if self.en:
            out.append(self.en)
        if self.zh:
            out.append(self.zh)
        return out


@dataclass
class HeadingBlock:
    bid: str
    level: int  # 2 for section, 3 for subsection, 4 for subsubsection
    text: BiText
    anchor_id: str = ""
    sec_label: str = ""
    css_class: str = ""
    kind: str = "heading"


@dataclass
class ParagraphBlock:
    bid: str
    text: BiText
    sec_label: str = ""
    css_class: str = ""
    kind: str = "paragraph"


@dataclass
class EquationBlock:
    bid: str
    latex: str
    number: str = ""
    sec_label: str = ""
    kind: str = "equation"


@dataclass
class TableBlock:
    bid: str
    caption: BiText
    headers_en: list[str] = field(default_factory=list)
    headers_zh: list[str] = field(default_factory=list)
    rows_en: list[list[str]] = field(default_factory=list)
    rows_zh: list[list[str]] | None = None
    footnote: BiText = field(default_factory=BiText)
    col_aligns: list[str] = field(default_factory=list)
    term_map: dict[str, str] = field(default_factory=dict)
    sec_label: str = "Table"
    page_break_before: bool = False
    kind: str = "table"


@dataclass
class FigureBlock:
    bid: str
    image_path: str
    label: BiText = field(default_factory=lambda: BiText(en="Fig.", zh="图"))
    caption: BiText = field(default_factory=BiText)
    max_width: str = "92%"
    sec_label: str = "Figure"
    page_break_before: bool = False
    embedded_data_uri: str | None = None
    kind: str = "figure"


@dataclass
class DividerBlock:
    css_class: str = "si-divider"
    kind: str = "divider"


@dataclass
class ReferenceListBlock:
    bid: str
    heading: BiText = field(default_factory=lambda: BiText(en="References", zh="参考文献"))
    anchor_id: str = "references"
    items: list[str] = field(default_factory=list)
    kind: str = "references"


Block = (
    HeadingBlock
    | ParagraphBlock
    | EquationBlock
    | TableBlock
    | FigureBlock
    | DividerBlock
    | ReferenceListBlock
)


@dataclass
class PaperDocument:
    """Complete structured manuscript representation ready for offline HTML5 rendering."""

    title: BiText
    subtitle: BiText = field(default_factory=BiText)
    highlights: list[BiText] = field(default_factory=list)
    abstract: BiText = field(default_factory=BiText)
    keywords: BiText = field(default_factory=BiText)
    blocks: list[Block] = field(default_factory=list)
    toc: list[tuple[str, str]] = field(default_factory=list)
    is_bilingual: bool = False
    primary_lang: str = "en"  # "en" or "zh" when monolingual
    storage_key: str = "paper_web_review_default"
    export_prefix: str = "Paper_Review"
    source_info: dict[str, Any] = field(default_factory=dict)
    initial_comments: list[dict[str, Any]] = field(default_factory=list)
    initial_baseline: dict[str, str] = field(default_factory=dict)

    def detect_language_profile(self) -> None:
        """Auto-detect whether document has bilingual content and its primary language."""
        has_en = self.title.has_en() or self.abstract.has_en()
        has_zh = self.title.has_zh() or self.abstract.has_zh()
        for blk in self.blocks:
            if isinstance(blk, (HeadingBlock, ParagraphBlock)):
                has_en = has_en or blk.text.has_en()
                has_zh = has_zh or blk.text.has_zh()
            elif isinstance(blk, FigureBlock):
                has_en = has_en or blk.caption.has_en()
                has_zh = has_zh or blk.caption.has_zh()
            elif isinstance(blk, TableBlock):
                has_en = has_en or bool(blk.headers_en) or blk.caption.has_en()
                has_zh = has_zh or bool(blk.headers_zh) or blk.caption.has_zh()
        self.is_bilingual = has_en and has_zh
        if not self.is_bilingual:
            self.primary_lang = "zh" if has_zh and not has_en else "en"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PaperDocument":
        def _bi(val: Any) -> BiText:
            if isinstance(val, BiText):
                return val
            if isinstance(val, dict):
                return BiText(en=str(val.get("en", "")), zh=str(val.get("zh", "")))
            if isinstance(val, str):
                return BiText(en=val)
            return BiText()

        blocks: list[Block] = []
        for raw in data.get("blocks", []):
            kind = raw.get("kind", "paragraph")
            if kind == "heading":
                blocks.append(
                    HeadingBlock(
                        bid=raw["bid"],
                        level=int(raw.get("level", 2)),
                        text=_bi(raw.get("text")),
                        anchor_id=raw.get("anchor_id", ""),
                        sec_label=raw.get("sec_label", ""),
                        css_class=raw.get("css_class", ""),
                    )
                )
            elif kind == "paragraph":
                blocks.append(
                    ParagraphBlock(
                        bid=raw["bid"],
                        text=_bi(raw.get("text")),
                        sec_label=raw.get("sec_label", ""),
                        css_class=raw.get("css_class", ""),
                    )
                )
            elif kind == "equation":
                blocks.append(
                    EquationBlock(
                        bid=raw.get("bid", "eq"),
                        latex=raw["latex"],
                        number=str(raw.get("number", "")),
                        sec_label=raw.get("sec_label", ""),
                    )
                )
            elif kind == "table":
                blocks.append(
                    TableBlock(
                        bid=raw["bid"],
                        caption=_bi(raw.get("caption")),
                        headers_en=list(raw.get("headers_en", [])),
                        headers_zh=list(raw.get("headers_zh", [])),
                        rows_en=[list(r) for r in raw.get("rows_en", [])],
                        rows_zh=[list(r) for r in raw["rows_zh"]] if raw.get("rows_zh") is not None else None,
                        footnote=_bi(raw.get("footnote")),
                        col_aligns=list(raw.get("col_aligns", [])),
                        term_map=dict(raw.get("term_map", {})),
                        sec_label=raw.get("sec_label", "Table"),
                        page_break_before=bool(raw.get("page_break_before", False)),
                    )
                )
            elif kind == "figure":
                blocks.append(
                    FigureBlock(
                        bid=raw["bid"],
                        image_path=raw.get("image_path", ""),
                        label=_bi(raw.get("label", {"en": "Fig.", "zh": "图"})),
                        caption=_bi(raw.get("caption")),
                        max_width=raw.get("max_width", "92%"),
                        sec_label=raw.get("sec_label", "Figure"),
                        page_break_before=bool(raw.get("page_break_before", False)),
                        embedded_data_uri=raw.get("embedded_data_uri"),
                    )
                )
            elif kind == "divider":
                blocks.append(DividerBlock(css_class=raw.get("css_class", "si-divider")))
            elif kind == "references":
                blocks.append(
                    ReferenceListBlock(
                        bid=raw.get("bid", "references"),
                        heading=_bi(raw.get("heading", {"en": "References", "zh": "参考文献"})),
                        anchor_id=raw.get("anchor_id", "references"),
                        items=list(raw.get("items", [])),
                    )
                )

        doc = cls(
            title=_bi(data.get("title")),
            subtitle=_bi(data.get("subtitle")),
            highlights=[_bi(x) for x in data.get("highlights", [])],
            abstract=_bi(data.get("abstract")),
            keywords=_bi(data.get("keywords")),
            blocks=blocks,
            toc=[(str(a), str(b)) for a, b in data.get("toc", [])],
            is_bilingual=bool(data.get("is_bilingual", False)),
            primary_lang=str(data.get("primary_lang", "en")),
            storage_key=str(data.get("storage_key", "paper_web_review_default")),
            export_prefix=str(data.get("export_prefix", "Paper_Review")),
            source_info=dict(data.get("source_info", {})),
            initial_comments=list(data.get("initial_comments", [])),
            initial_baseline=dict(data.get("initial_baseline", {})),
        )
        doc.detect_language_profile()
        return doc
