# Paper Web Review — Offline Interactive Manuscript Workbench

**English** | [简体中文](./README_ZH.md)

A modular, zero-install HTML5 generator that turns academic manuscripts (**Markdown**, **LaTeX**, **Word `.docx`**, or **Paper IR JSON**) into self-contained interactive webpages optimized for reading, bilingual comparison, inline editing, categorized annotation, and closed-loop AI revision.

## Directory Layout

```text
paper-web-review/
├── SKILL.md                     # Antigravity global skill runbook
├── README.md                    # Documentation & CLI reference
├── requirements.txt             # Optional dependencies
├── scripts/
│   ├── build_review_page.py     # Thin CLI: manuscript source -> offline HTML5
│   └── sync_review_notes.py     # Thin CLI: Revisions_Backup.json -> AI checklist
├── src/
│   ├── config.py                # Paths, annotation taxonomy & read-only guardrails
│   ├── schema.py                # Canonical PaperDocument IR dataclasses
│   ├── math_renderer.py         # Pandoc batch MathML renderer with safe fallback
│   ├── versioning.py            # Incremental multi-version history chain & baseline diff
│   ├── html_builder.py          # IR + templates -> Base64 single-file HTML5
│   ├── review_sync.py           # v1/v2 review JSON parser & Markdown synthesizer
│   └── adapters/
│       ├── markdown_adapter.py  # Monolingual & bilingual Markdown parser
│       ├── latex_adapter.py     # Single & modular LaTeX + BibTeX + zh_translation.json
│       ├── docx_adapter.py      # Monolingual & bilingual Word (.docx) + OMML + Track Changes + Comments
│       ├── docx_xml_utils.py    # OOXML parser for <w:ins>/<w:del>, comments.xml & OMML
│       ├── omml_converter.py    # Pure recursive OMML (<m:oMath>/<m:oMathPara>) -> LaTeX converter
│       └── json_adapter.py      # Canonical Paper IR JSON loader
├── templates/
│   ├── shell.html               # HTML5 page structure
│   ├── paper_review.css         # Light / Sepia / Dark themes + print stylesheet
│   └── paper_review.js          # WYSIWYG edit, LCS diff, tags, drawer, Copy-for-AI
├── examples/
│   ├── dummy_paper_en.md        # Synthetic bilingual test paper (EN)
│   ├── dummy_paper_zh.md        # Synthetic bilingual test paper (ZH)
│   └── dummy_fig.svg            # Synthetic test figure
└── tests/
    └── test_paper_web_review.py # Automated end-to-end unit tests
```

## Quick Start

### 1. Build & Preview a Bilingual Demo Page (Open Directly in Browser)
```bash
python scripts/build_review_page.py \
  --input examples/dummy_paper_en.md \
  --zh examples/dummy_paper_zh.md \
  --out examples/demo_bilingual_preview.html
```
Double-click `examples/demo_bilingual_preview.html` to open it in any browser (no server required; `examples/*_preview.html` is ignored by `.gitignore`).

### 2. Build from a Word (`.docx`) File (with OMML Math, Track Changes & Comments)
```bash
python scripts/build_review_page.py --input draft.docx --docx-revisions track --out outputs/draft_review.html
```
- **OMML Equations (`<m:oMath>` / `<m:oMathPara>`)**: Converts fractions, scripts, radicals, n-ary ops, matrices, delimiters, accents, bold/script/blackboard-bold styles (`\mathbf`, `\boldsymbol`, `\mathbb`, `\mathcal`), and Unicode Math Alphanumerics (`𝑥`, `𝛽`, `ℝ`, `⊤`) into clean LaTeX → native offline MathML (coalescing split `\mathrm` runs and escaping `%`/`_`/`$` safely).
- **Word Track Changes (`--docx-revisions track|accept|reject`)**: Handles `<w:ins>`, `<w:del>`, `<w:moveFrom>`, `<w:moveTo>`, nested `<w:ins><w:del>` revisions, edited OMML formulas, and table-cell edits.
- **Word Comments (`word/comments.xml` + `commentsExtended.xml`)**: Imports comments from paragraphs, keywords, cross-paragraph ranges, and **table cells** (preserving `Word · <author>` badges, quoted spans, threaded replies, resolved status, and OMML math inside comments).

### 3. Build from a Modular LaTeX Project
```powershell
python scripts/build_review_page.py `
  --input manuscript/sections `
  --bib manuscript/references.bib `
  --macros manuscript/data_contract/key_numbers.tex `
  --zh-json manuscript/data_contract/zh_translation.json `
  --assets manuscript `
  --out outputs/manuscript_review.html
```

### 4. Multi-Version Management (`Marked` + `Clean` Pair via `--baseline`)
```bash
python scripts/build_review_page.py \
  --input paper_v2_en.md --zh paper_v2_zh.md \
  --baseline outputs/paper_v1_Clean.html \
  --version-label "v2 (Revision 1)" \
  --version-note "Addressed reviewer comments" \
  --storage-key my_paper_v2 \
  --out outputs/paper_v2_Marked.html
```
Passing `--baseline` automatically emits **both** the **Marked** diff HTML (`outputs/paper_v2_Marked.html`) and a companion **Clean** HTML (`outputs/paper_v2_Clean.html`, zero diffs/comments, isolated `*_clean` `storageKey`). Always open the **Clean** HTML for the next round of annotations and pass it as `--baseline` in the next revision round. Diff previews and inline edits render math formulas as native offline MathML (with a lightweight offline LaTeX→HTML fallback for newly typed formulas). Optional `--clean-out`, `--no-clean`, and `--bid-alias NEW_BID=OLD_BID` flags are supported.

### 5. Parse Exported JSON Backup Back into an AI Checklist
```powershell
python scripts/sync_review_notes.py --input Revisions_Backup.json --out outputs/revision_tasks.md
```

## Privacy & Security Safeguards
- **Zero Local Path Leakage**: Generated HTML `paper-config` metadata strips absolute directory paths and stores basenames only, so sharing single-file `.html` reviews never exposes local directories or OS usernames.
- **Read-Only Source Guardrail**: `ensure_safe_output_path()` blocks overwriting source manuscripts or writing inside `data/raw/`.
- **Offline XSS Sanitization**: Inline edit rendering and JSON backup import run through `sanitizeEditableHtml()`, stripping `<script>`, `<iframe>`, `on*=` attributes, and `javascript:` URLs.
- **Resilient Inline Editing & Saving**: Click any inline math formula in edit mode to expand and edit its `$...$` source directly; line-break/formatting-only edits are preserved; switching slots/views/leaving the page prompts before discarding unsaved changes; and `localStorage` quota/write failures trigger a prominent warning toast while keeping edits in memory for JSON export.

## Running Unit Tests
```bash
python -m unittest discover -s tests -v
```
> **Note:** Unit tests (19 automated cases covering all adapters, OMML + Pandoc round-trip, Word nested revisions/table comments, `Marked` + `Clean` pairs, inline edit save/formula safeguards, privacy path stripping, and guardrails) run inside temporary directories that are automatically deleted on completion. To generate a persistent HTML file you can open in a browser, run **Quick Start #1** above.
