---
name: paper-web-review
description: >-
  Build zero-install, 100% offline interactive HTML5 manuscript review workbenches
  from Markdown, LaTeX, Word (.docx), or Paper IR JSON (monolingual or EN/ZH bilingual),
  complete with Base64 embedded figures, native MathML equations, Light/Sepia/Dark themes,
  inline WYSIWYG editing with Track Changes diff, categorized annotations, one-click
  "Copy for AI" prompts, and JSON backup sync back to source manuscripts.
  Use whenever the user asks to generate a paper review webpage, turn a draft/manuscript
  into an annotatable HTML preview, or apply exported webpage annotations/revisions back
  to manuscript source files.
---

# Paper Web Review Workbench (`paper-web-review`)

A reusable, modular, offline-first academic manuscript review workflow.
Instead of reviewing dense LaTeX/Markdown/Word files in plain editors, compile any paper into a single portable HTML5 workbench where the author can read, compare EN/ZH side-by-side, edit inline, leave categorized annotations, and feed revisions cleanly back to the agent.

---

## Core Capabilities

- **Multi-Format Pluggable Adapters** (read-only on sources, protected by `ensure_safe_output_path`):
  - **Markdown (`.md`)**: Single-language (auto-detects EN/ZH) or bilingual `--input en.md --zh zh.md`.
  - **LaTeX (`.tex` or `sections/`)**: Supports modular `sections/*.tex`, `.bib`, `key_numbers.tex` macros, and `zh_translation.json`.
  - **Word (`.docx`)**: Single-language or bilingual pair via `python-docx` — auto-extracts tables, embedded images, **OMML equations** (`<m:oMath>` / `<m:oMathPara>` → LaTeX → MathML), **Word Track Changes** (`<w:ins>` / `<w:del>`, default `--docx-revisions track`), and **Word existing comments** (`word/comments.xml` + resolved status, tagged as `其他` with `Word · <author>` badge).
  - **Paper IR JSON (`.json`)**: Direct canonical schema for complex bespoke tables/figures.
  - **Legacy Preview HTML (`.html`)**: Losslessly upgrades any older review HTML into the latest template (preserving `<main class="paper">`, Base64 figures, MathML, `data-bid`, and `STORAGE_KEY`).
- **Built-In Multi-Version Management (`Marked` + `Clean` Pair, `versionHistory`, Local Snapshots)**:
  - **Every revision round outputs BOTH a `Marked` version and a `Clean` version**: Passing `--baseline <previous_Clean.html>` automatically generates the **Marked** HTML at `--out` (showing diffs against the previous Clean baseline + inherited `versionHistory`) AND a companion **Clean** HTML at `--clean-out` (or auto-derived `*_Clean.html`, zero diffs/comments, isolated `*_clean` `storageKey`). Pass `--no-clean` only if explicitly unwanted.
  - **Next round baseline**: Always perform the next round of reading/annotation and pass `--baseline` using the previous round's **`Clean`** HTML so revisions stay strictly incremental and spotless.
  - The sidebar **Version / 版本管理** panel displays the current version badge, lets the author switch the Track Changes comparison target to **any** prior version in the history dropdown, and supports saving/restoring local browser snapshots in `localStorage`.
- **Formula-Aware Diff & Inline Edit Rendering**:
  - Atomic `$...$` tokenization keeps math formulas intact during LCS Track Changes diff, rendering native `<math>` MathML (reused from the document/baseline DOM cache) with an offline LaTeX→HTML fallback formatter for brand-new formulas in both diff previews and edited paragraphs.
- **Zero-Install Offline HTML5 Output**:
  - **Base64 Image Embedding (default ON)**: Single `.html` file ready for WeChat/email/local archiving with zero broken images (`--no-embed-images` to link externally).
  - **Offline Native MathML**: Batch-rendered via Pandoc when available, with graceful fallback if Pandoc is absent.
  - **3 Reading Themes**: `☀ 明亮 (Light)`, `📜 护眼 (Sepia)`, `🌙 暗色 (Dark)` (auto-resets to crisp white when printing/exporting PDF).
  - **4 Bilingual View Modes**: `双栏对照` / `逐段对照` / `仅英文` / `仅中文` (monolingual papers render clean single-column A4 canvas automatically).
- **Closed-Loop Edit & Annotate System**:
  - Inline WYSIWYG editing (`contenteditable`) with MathML formula protection and word/character-level LCS Track Changes diff.
  - Categorized annotations: `语言润色` (`polish`), `逻辑质疑` (`logic`), `数据核对` (`data`), `格式调整` (`format`), `其他` (`other`), with Review Drawer filtering and click-to-jump highlight.
  - **One-Click `✨ 一键复制给 AI 修订`**: Copies structured revision prompt with `[bid]` anchors straight to clipboard (`file://` compatible).
  - Export/Import `.md` and `.json` (`paper_web_review_v2`, backward-compatible with `v1`), plus `localStorage` auto-save isolated per manuscript.

---

## Standard Operating Procedure (Closed-Loop Workflow)

### Stage 1: Generate the Offline Review Webpage
Identify the user's manuscript format and run [build_review_page.py](./scripts/build_review_page.py) (resolve `<SKILL_DIR>` to the directory containing this `SKILL.md` file), routing output into the project's `outputs/` (or `manuscript/`) folder — **never** overwriting source files or writing inside `data/raw/`:

```bash
# 1. Bilingual Markdown
python "<SKILL_DIR>/scripts/build_review_page.py" \
  --input path/to/paper_en.md --zh path/to/paper_zh.md \
  --out outputs/paper_review.html

# 2. Monolingual Markdown (EN or ZH auto-detected)
python "<SKILL_DIR>/scripts/build_review_page.py" \
  --input path/to/draft.md --out outputs/draft_review.html

# 3. Modular LaTeX + optional BibTeX / macros / zh_translation.json
python "<SKILL_DIR>/scripts/build_review_page.py" \
  --input manuscript/sections --bib manuscript/references.bib \
  --macros manuscript/data_contract/key_numbers.tex \
  --zh-json manuscript/data_contract/zh_translation.json \
  --assets manuscript --out outputs/manuscript_review.html

# 4. Word (.docx), monolingual or bilingual (supports OMML math, Track Changes & Comments)
python "<SKILL_DIR>/scripts/build_review_page.py" \
  --input manuscript_en.docx --zh manuscript_zh.docx \
  --docx-revisions track \
  --version-label "v1 (Word导入)" \
  --out outputs/docx_review.html

# 5. Lossless upgrade / multi-version rebuild (auto-outputs Marked + companion *_Clean.html!)
python "<SKILL_DIR>/scripts/build_review_page.py" \
  --input path/to/revised_preview.html \
  --baseline path/to/previous_Clean.html \
  --version-label "v2 (审读修订)" \
  --version-note "Addressed 12 reviewer comments" \
  --storage-key my_paper_v2 \
  --out outputs/paper_v2_Marked.html
  # Automatically also writes outputs/paper_v2_Clean.html (override with --clean-out or disable with --no-clean)
```

**Marked + Clean Dual-Version Workflow (`--baseline`)**: Every revision round produces **two** HTML files:
- **`Marked` (`*_Marked.html` / `*_Review_vN.html`)**: Contains `baselineOrigHtml`, `versionHistory`, and `defaultShowDiff: true` so the author can verify every change vs. the previous Clean baseline (and click **`↶ 还原为上一版`** to reject any change).
- **`Clean` (`*_Clean.html`)**: Contains the exact accepted prose and MathML with zero diffs, zero inherited comments, `defaultShowDiff: false`, and an isolated `*_clean` `storageKey`. **Always use the `Clean` file for the next round of reading, edits, and annotations — and pass that `Clean` file as `--baseline` in the next revision round.**
- **`✨ 一键复制给 AI 修订`** exports ONLY the author's new edits and open comments from the current round — never re-sending already-applied baseline revisions.

### Stage 2: Author Reviews & Annotates in Browser
Remind the user they can:
1. Open the generated `.html` directly in any browser (no server needed).
2. Switch `☀ 明亮 / 📜 护眼 / 🌙 暗色` and bilingual view modes freely.
3. Turn on **修改与批注模式**, double-click paragraphs to edit inline, or select text to attach categorized annotations (`语言润色` / `逻辑质疑` / `数据核对` / `格式调整`).
4. Click **`✨ 一键复制给 AI 修订`** and paste directly into chat — OR click **`导出备份 (.json)`** and share the JSON path.

### Stage 3: Sync Annotations Back & Revise Manuscript
When the user provides a `*_Revisions_Backup.json` file (or pastes the copied AI prompt):
1. If given a `.json` backup, parse it first using [sync_review_notes.py](./scripts/sync_review_notes.py):
   ```bash
   python "<SKILL_DIR>/scripts/sync_review_notes.py" \
     --input path/to/Revisions_Backup.json
   ```
2. Map each `[bid]` (`data-bid` anchor) and quoted span back to the exact paragraph in the source file(s) (`.md`, `.tex`, `zh_translation.json`, etc.).
3. Apply revisions cleanly, keeping EN/ZH translations and quantitative numbers strictly synchronized.
4. Rebuild the review HTML page (Stage 1) as a **new versioned `Marked` + `Clean` pair** by passing `--baseline <previous_Clean.html>` and a new `--storage-key` (never overwriting previous versions). Tell the user which file is the **Marked** diff view and which is the **Clean** baseline for the next round of annotations, and report a concise change table summarizing every addressed edit and annotation.

---

## Verification & Self-Test
Run the bundled unit test suite (uses synthetic dummy papers under `examples/`, never touches user data):

```bash
python -m unittest discover -s "<SKILL_DIR>/tests" -v
```
