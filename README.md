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
│   ├── html_builder.py          # IR + templates -> Base64 single-file HTML5
│   ├── review_sync.py           # v1/v2 review JSON parser & Markdown synthesizer
│   └── adapters/
│       ├── markdown_adapter.py  # Monolingual & bilingual Markdown parser
│       ├── latex_adapter.py     # Single & modular LaTeX + BibTeX + zh_translation.json
│       ├── docx_adapter.py      # Monolingual & bilingual Word (.docx) + embedded images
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

### 1. Build a Bilingual Review Page from the Bundled Dummy Paper
```powershell
python scripts/build_review_page.py `
  --input examples/dummy_paper_en.md `
  --zh examples/dummy_paper_zh.md `
  --out examples/dummy_bilingual_preview.html
```

### 2. Build from a Word (`.docx`) File
```powershell
python scripts/build_review_page.py --input draft.docx --out outputs/draft_review.html
```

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

### 4. Parse Exported JSON Backup Back into an AI Checklist
```powershell
python scripts/sync_review_notes.py --input Revisions_Backup.json --out outputs/revision_tasks.md
```

## Running Unit Tests
```powershell
python -m unittest discover -s tests -v
```
