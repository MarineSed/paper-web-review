"""Thin CLI entry point to compile Markdown, LaTeX, Word (.docx), or IR JSON into an offline review HTML page.

Examples:
    # Monolingual Markdown -> single-file HTML (images base64-embedded by default)
    python build_review_page.py --input draft.md --out outputs/draft_review.html

    # Bilingual Markdown (EN + ZH)
    python build_review_page.py --input paper_en.md --zh paper_zh.md --out outputs/paper_bilingual_review.html

    # Modular LaTeX project (sections/*.tex + references.bib + key_numbers.tex + zh_translation.json)
    python build_review_page.py --input manuscript/sections --bib manuscript/references.bib \
        --macros manuscript/data_contract/key_numbers.tex --zh-json manuscript/data_contract/zh_translation.json \
        --assets manuscript --out outputs/manuscript_review.html

    # Word (.docx), monolingual or bilingual
    python build_review_page.py --input manuscript_en.docx --zh manuscript_zh.docx --out outputs/docx_review.html
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from src.adapters import (  # noqa: E402
    load_docx_document,
    load_json_document,
    load_latex_document,
    load_markdown_document,
)
from src.config import ensure_safe_output_path  # noqa: E402
from src.html_builder import (  # noqa: E402
    build_html_document,
    derive_clean_output_path,
    upgrade_legacy_review_html,
)


def _detect_format(input_path: Path, explicit: str | None) -> str:
    if explicit and explicit != "auto":
        return explicit
    if input_path.is_dir():
        return "latex"
    ext = input_path.suffix.lower()
    if ext in (".md", ".markdown", ".txt"):
        return "markdown"
    if ext == ".tex":
        return "latex"
    if ext == ".docx":
        return "docx"
    if ext == ".json":
        return "json"
    if ext in (".html", ".htm"):
        return "html"
    raise ValueError(f"Cannot auto-detect manuscript format for: {input_path}. Pass --format explicitly.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a zero-install, offline interactive paper review HTML5 workbench."
    )
    parser.add_argument("--input", "-i", required=True, help="Primary manuscript file (.md/.tex/.docx/.json) or LaTeX sections directory.")
    parser.add_argument("--zh", help="Optional Chinese companion file (.md or .docx) for bilingual side-by-side mode.")
    parser.add_argument("--zh-json", help="Optional zh_translation.json for bilingual LaTeX mode.")
    parser.add_argument("--bib", help="Optional BibTeX (.bib) file for LaTeX mode.")
    parser.add_argument("--macros", help="Optional LaTeX macros file (e.g., key_numbers.tex).")
    parser.add_argument("--assets", help="Base directory for resolving relative figure paths (defaults to input parent).")
    parser.add_argument("--format", "-f", choices=("auto", "markdown", "latex", "docx", "json", "html"), default="auto")
    parser.add_argument("--out", "-o", required=True, help="Output Marked/Review HTML path (e.g., outputs/paper_v2_Marked.html).")
    parser.add_argument("--clean-out", help="Optional companion Clean HTML path (auto-derived as *_Clean.html whenever --baseline is provided).")
    parser.add_argument("--no-clean", action="store_true", help="Do not auto-generate a companion Clean HTML when --baseline is provided.")
    parser.add_argument("--storage-key", help="Optional localStorage key for isolating browser review state.")
    parser.add_argument("--baseline", help="Optional previous Clean (preferred) or Marked review HTML for Track Changes diff.")
    parser.add_argument("--version-label", help="Human-readable label for this version (e.g. 'v2 (审读修订)').")
    parser.add_argument("--version-note", default="", help="Optional short changelog note stored in version metadata.")
    parser.add_argument(
        "--docx-revisions",
        choices=("track", "accept", "reject"),
        default="track",
        help="How to handle Word (.docx) Track Changes (<w:ins>/<w:del>): 'track' (default), 'accept', or 'reject'.",
    )
    parser.add_argument(
        "--bid-alias",
        action="append",
        default=[],
        help="Optional repeatable NEW_BID=OLD_BID mapping when a block ID was renamed/renumbered (e.g. table3-cap=table-s3-cap).",
    )
    parser.add_argument("--no-auto-diff", action="store_true", help="Do not open Track Changes diff automatically when --baseline is provided.")
    parser.add_argument("--no-embed-images", action="store_true", help="Keep relative image URLs instead of Base64 embedding.")
    parser.add_argument("--no-pandoc", action="store_true", help="Skip Pandoc MathML rendering and use lightweight fallback.")
    parser.add_argument("--dump-ir", help="Optional path to save the intermediate PaperDocument JSON.")
    return parser.parse_args(argv)


def _parse_bid_aliases(items: list[str]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for raw in items:
        if "=" not in raw:
            raise ValueError(f"Invalid --bid-alias value (expected NEW_BID=OLD_BID): {raw}")
        new_bid, old_bid = raw.split("=", 1)
        aliases[new_bid.strip()] = old_bid.strip()
    return aliases


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    in_path = Path(args.input).resolve()
    if not in_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {in_path}")

    zh_path = Path(args.zh).resolve() if args.zh else None
    zh_json_path = Path(args.zh_json).resolve() if args.zh_json else None
    bib_path = Path(args.bib).resolve() if args.bib else None
    macros_path = Path(args.macros).resolve() if args.macros else None
    baseline_path = Path(args.baseline).resolve() if args.baseline else None
    if baseline_path is not None and not baseline_path.exists():
        raise FileNotFoundError(f"Baseline HTML does not exist: {baseline_path}")
    bid_aliases = _parse_bid_aliases(args.bid_alias)
    default_show_diff = False if args.no_auto_diff else None

    protected = [p for p in (in_path, zh_path, zh_json_path, bib_path, macros_path, baseline_path) if p is not None]
    out_path = ensure_safe_output_path(Path(args.out), protected_paths=protected)

    should_emit_clean = bool(args.clean_out) or (baseline_path is not None and not args.no_clean)
    clean_out_path = None
    if should_emit_clean:
        raw_clean = Path(args.clean_out) if args.clean_out else derive_clean_output_path(out_path)
        clean_out_path = ensure_safe_output_path(raw_clean, protected_paths=protected + [out_path])

    asset_base = Path(args.assets).resolve() if args.assets else (in_path if in_path.is_dir() else in_path.parent)
    fmt = _detect_format(in_path, args.format)
    if fmt == "html":
        html_str = upgrade_legacy_review_html(
            in_path,
            storage_key=args.storage_key,
            embed_images=not args.no_embed_images,
            asset_base_dir=asset_base,
            baseline_html_path=baseline_path,
            bid_aliases=bid_aliases,
            default_show_diff=default_show_diff,
            version_label=args.version_label,
            version_note=args.version_note,
            clean_name=clean_out_path.name if clean_out_path else "",
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html_str, encoding="utf-8")
        print(f"[paper-web-review] Upgraded legacy HTML (Marked) -> {out_path} ({len(html_str):,} bytes)")
        if clean_out_path is not None:
            clean_html_str = upgrade_legacy_review_html(
                in_path,
                storage_key=args.storage_key,
                embed_images=not args.no_embed_images,
                asset_base_dir=asset_base,
                version_label=args.version_label,
                is_clean=True,
                preserve_history=False,
            )
            clean_out_path.parent.mkdir(parents=True, exist_ok=True)
            clean_out_path.write_text(clean_html_str, encoding="utf-8")
            print(f"[paper-web-review] Built companion Clean HTML -> {clean_out_path} ({len(clean_html_str):,} bytes)")
        return 0

    if fmt == "markdown":
        doc = load_markdown_document(in_path, zh_path=zh_path, storage_key=args.storage_key)
    elif fmt == "latex":
        doc = load_latex_document(
            in_path,
            bib_path=bib_path,
            macros_path=macros_path,
            zh_json_path=zh_json_path,
            storage_key=args.storage_key,
        )
    elif fmt == "docx":
        doc = load_docx_document(
            in_path,
            zh_path=zh_path,
            storage_key=args.storage_key,
            revision_mode=args.docx_revisions,
        )
    elif fmt == "json":
        doc = load_json_document(in_path, storage_key=args.storage_key)
    else:
        raise ValueError(f"Unsupported format: {fmt}")

    html_str = build_html_document(
        doc,
        asset_base_dir=asset_base,
        embed_images=not args.no_embed_images,
        use_pandoc=not args.no_pandoc,
        baseline_html_path=baseline_path,
        bid_aliases=bid_aliases,
        default_show_diff=default_show_diff,
        version_label=args.version_label,
        version_note=args.version_note,
        clean_name=clean_out_path.name if clean_out_path else "",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_str, encoding="utf-8")

    mode_lbl = "bilingual" if doc.is_bilingual else f"monolingual ({doc.primary_lang})"
    img_lbl = "base64-embedded" if not args.no_embed_images else "linked"
    print(f"[paper-web-review] Built {mode_lbl} Marked HTML ({img_lbl}) -> {out_path} ({len(html_str):,} bytes)")

    if clean_out_path is not None:
        clean_html_str = build_html_document(
            doc,
            asset_base_dir=asset_base,
            embed_images=not args.no_embed_images,
            use_pandoc=not args.no_pandoc,
            version_label=args.version_label,
            is_clean=True,
        )
        clean_out_path.parent.mkdir(parents=True, exist_ok=True)
        clean_out_path.write_text(clean_html_str, encoding="utf-8")
        print(f"[paper-web-review] Built companion Clean HTML -> {clean_out_path} ({len(clean_html_str):,} bytes)")

    if args.dump_ir:
        ir_path = ensure_safe_output_path(Path(args.dump_ir), protected_paths=protected)
        ir_path.parent.mkdir(parents=True, exist_ok=True)
        ir_path.write_text(json.dumps(doc.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
