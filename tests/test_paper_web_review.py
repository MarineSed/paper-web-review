"""Automated unit & integration tests for the paper-web-review template tool."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from scripts.build_review_page import main as build_cli_main
from src.adapters import (
    load_docx_document,
    load_json_document,
    load_latex_document,
    load_markdown_document,
)
from src.config import EXAMPLES_DIR, ensure_safe_output_path
from src.html_builder import build_html_document
from src.review_sync import load_review_backup, summarize_review_for_ai


class TestPaperWebReview(unittest.TestCase):
    def test_raw_data_guardrail_blocks_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "data" / "raw"
            raw_dir.mkdir(parents=True)
            target = raw_dir / "should_fail.html"
            with self.assertRaises(PermissionError):
                ensure_safe_output_path(target)

            src_file = Path(tmp) / "manuscript.md"
            src_file.write_text("# Demo", encoding="utf-8")
            with self.assertRaises(PermissionError):
                ensure_safe_output_path(src_file, protected_paths=[src_file])

    def test_bilingual_markdown_to_self_contained_html(self) -> None:
        en_md = EXAMPLES_DIR / "dummy_paper_en.md"
        zh_md = EXAMPLES_DIR / "dummy_paper_zh.md"
        doc = load_markdown_document(en_md, zh_path=zh_md)
        self.assertTrue(doc.is_bilingual)
        self.assertEqual(len(doc.highlights), 3)
        self.assertTrue(doc.abstract.has_en() and doc.abstract.has_zh())

        html_out = build_html_document(doc, asset_base_dir=EXAMPLES_DIR, embed_images=True)
        self.assertIn('data-mode="side"', html_out)
        self.assertIn("data:image/svg+xml;base64,", html_out)
        self.assertIn("copyForAI()", html_out)
        self.assertIn("setTheme('dark')", html_out)
        self.assertIn("语言润色", html_out)
        self.assertIn("逻辑质疑", html_out)

    def test_monolingual_markdown_hides_bilingual_switcher(self) -> None:
        zh_md = EXAMPLES_DIR / "dummy_paper_zh.md"
        doc = load_markdown_document(zh_md)
        self.assertFalse(doc.is_bilingual)
        self.assertEqual(doc.primary_lang, "zh")

        html_out = build_html_document(doc, asset_base_dir=EXAMPLES_DIR, embed_images=True)
        self.assertIn('data-mode="zh"', html_out)
        self.assertNotIn("view-mode-box", html_out)
        self.assertIn("mono-row", html_out)

    def test_latex_adapter_with_macros_bib_and_zh_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sec_dir = tdir / "sections"
            sec_dir.mkdir()
            (sec_dir / "00_front_matter.tex").write_text(
                r"\title{Demo \SampleN\ Trials}"
                "\n"
                r"\begin{abstract}Measured \SampleN\ cups \citep{newton1701}.\end{abstract}",
                encoding="utf-8",
            )
            (sec_dir / "01_intro.tex").write_text(
                r"\section{Introduction}"
                "\n\n"
                r"Cooling follows $T(t) = T_0 e^{-kt}$ as proposed by \citet{newton1701}."
                "\n\n"
                r"\begin{equation} T(t) = T_{\mathrm{env}} + (T_0 - T_{\mathrm{env}}) e^{-k t} \end{equation}",
                encoding="utf-8",
            )
            macros_path = tdir / "key_numbers.tex"
            macros_path.write_text(r"\newcommand{\SampleN}{42}", encoding="utf-8")
            bib_path = tdir / "refs.bib"
            bib_path.write_text(
                "@article{newton1701, author={Newton, Isaac}, year={1701}, title={Scala graduum caloris}}",
                encoding="utf-8",
            )
            zh_path = tdir / "zh.json"
            zh_path.write_text(
                json.dumps(
                    {
                        "front_matter": {"title_zh": "42 组冷却实验演示", "abstract_zh": "测量 42 组样本。"},
                        "sections": {"01_intro": {"sec_zh": "引言", "paras_zh": ["冷却遵循 $T(t) = T_0 e^{-kt}$。"]}},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            doc = load_latex_document(sec_dir, bib_path=bib_path, macros_path=macros_path, zh_json_path=zh_path)
            self.assertTrue(doc.is_bilingual)
            self.assertIn("42", doc.title.en)
            self.assertIn("(Newton, 1701)", doc.abstract.en)
            html_out = build_html_document(doc, asset_base_dir=tdir, embed_images=False)
            self.assertIn("Scala graduum caloris", html_out)
            self.assertIn("引言", html_out)

    def test_docx_adapter_roundtrip(self) -> None:
        try:
            from docx import Document
        except ImportError:
            self.skipTest("python-docx not installed")

        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "dummy_draft.docx"
            d = Document()
            d.add_heading("Synthetic Word Paper", level=0)
            d.add_heading("Abstract", level=1)
            d.add_paragraph("This abstract verifies Word import.")
            d.add_heading("1. Results", level=1)
            d.add_paragraph("Measured cooling constant is $k = 0.052$.")
            tbl = d.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "Vessel"
            tbl.cell(0, 1).text = "Constant"
            tbl.cell(1, 0).text = "Ceramic Mug"
            tbl.cell(1, 1).text = "0.052"
            d.save(str(docx_path))

            doc = load_docx_document(docx_path)
            self.assertEqual(doc.title.en, "Synthetic Word Paper")
            self.assertEqual(doc.abstract.en, "This abstract verifies Word import.")
            html_out = build_html_document(doc)
            self.assertIn("Ceramic Mug", html_out)
            self.assertIn("Synthetic Word Paper", html_out)

    def test_cli_and_ir_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_html = Path(tmp) / "out.html"
            ir_json = Path(tmp) / "paper_ir.json"
            rc = build_cli_main(
                [
                    "--input",
                    str(EXAMPLES_DIR / "dummy_paper_en.md"),
                    "--zh",
                    str(EXAMPLES_DIR / "dummy_paper_zh.md"),
                    "--out",
                    str(out_html),
                    "--dump-ir",
                    str(ir_json),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_html.is_file())
            self.assertTrue(ir_json.is_file())

            reloaded = load_json_document(ir_json)
            self.assertTrue(reloaded.is_bilingual)
            self.assertEqual(reloaded.title.en, "Thermal Cooling Dynamics of Pour-Over Coffee: A Synthetic Benchmark")

    def test_review_sync_parses_v1_and_v2_backups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bk_path = Path(tmp) / "backup.json"
            bk_path.write_text(
                json.dumps(
                    {
                        "schema": "paper_web_review_v2",
                        "docTitle": "Demo Paper",
                        "exportedAt": "2026-12-18T03:00:00Z",
                        "edits": {
                            "p-1::en": {
                                "bid": "p-1",
                                "lang": "en",
                                "sec": "1. Introduction (¶1)",
                                "origText": "Old sentence.",
                                "newText": "Improved sentence.",
                            }
                        },
                        "comments": [
                            {
                                "id": "c1",
                                "bid": "abstract-body",
                                "lang": "zh",
                                "sec": "Abstract / 摘要",
                                "tag": "logic",
                                "quote": "指数冷却常数",
                                "text": "建议先用通俗语言解释该物理含义。",
                                "status": "open",
                            },
                            {
                                "id": "c2",
                                "bid": "p-2",
                                "lang": "zh",
                                "sec": "2. Model",
                                "tag": "polish",
                                "quote": "",
                                "text": "已处理完的旧批注",
                                "status": "resolved",
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            loaded = load_review_backup(bk_path)
            md_open = summarize_review_for_ai(loaded, only_open=True)
            self.assertIn("[逻辑质疑]", md_open)
            self.assertIn("Improved sentence.", md_open)
            self.assertNotIn("已处理完的旧批注", md_open)

            md_all = summarize_review_for_ai(loaded, only_open=False)
            self.assertIn("已处理完的旧批注", md_all)

    def test_legacy_html_upgrade_preserves_content_and_storage_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "legacy_preview.html"
            upgraded = Path(tmp) / "upgraded_preview.html"
            legacy.write_text(
                '<!DOCTYPE html><html><head><title>Legacy Title | 中英对照版</title></head><body>'
                '<nav class="toc"><a href="#sec-1">1. 引言</a></nav>'
                '<main class="paper"><div class="bi-row rev-row" data-bid="p1" data-sec="1. 引言">'
                '<div class="en-col rev-slot" data-lang="en"><p class="txt">Hello</p></div>'
                '<div class="zh-col rev-slot" data-lang="zh"><p class="txt">你好</p></div></div>'
                '<figure class="ms-fig"><img src="data:image/png;base64,AAAA"/></figure></main>'
                "<script>const STORAGE_KEY = 'legacy_custom_key_123';</script></body></html>",
                encoding="utf-8",
            )
            rc = build_cli_main(["--input", str(legacy), "--out", str(upgraded)])
            self.assertEqual(rc, 0)
            out_txt = upgraded.read_text(encoding="utf-8")
            self.assertIn("legacy_custom_key_123", out_txt)
            self.assertIn("data:image/png;base64,AAAA", out_txt)
            self.assertIn("copyForAI()", out_txt)
            self.assertIn("setTheme('dark')", out_txt)
            self.assertIn("语言润色", out_txt)

    def test_baseline_diff_tracks_only_changed_slots_and_protects_baseline(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            v1_en = tdir / "v1_en.md"
            v1_zh = tdir / "v1_zh.md"
            v2_en = tdir / "v2_en.md"
            v2_zh = tdir / "v2_zh.md"

            v1_en.write_text("# Demo\n\n## 1. Intro\n\nCooling gradually lowers temperature.\n\nSecond paragraph stays identical.\n", encoding="utf-8")
            v1_zh.write_text("# 演示\n\n## 1. 引言\n\n冷却过程逐步降低温度。\n\n第二段保持完全不变。\n", encoding="utf-8")
            v2_en.write_text("# Demo\n\n## 1. Intro\n\nCooling gradually reduces temperature.\n\nSecond paragraph stays identical.\n", encoding="utf-8")
            v2_zh.write_text("# 演示\n\n## 1. 引言\n\n冷却过程逐步减小温差。\n\n第二段保持完全不变。\n", encoding="utf-8")

            v1_html = tdir / "v1_review.html"
            v2_html = tdir / "v2_review.html"
            self.assertEqual(build_cli_main(["--input", str(v1_en), "--zh", str(v1_zh), "--out", str(v1_html)]), 0)

            # Baseline HTML must be protected against accidental overwrite
            with self.assertRaises(PermissionError):
                build_cli_main(["--input", str(v2_en), "--zh", str(v2_zh), "--baseline", str(v1_html), "--out", str(v1_html)])

            rc = build_cli_main([
                "--input", str(v2_en),
                "--zh", str(v2_zh),
                "--baseline", str(v1_html),
                "--storage-key", "demo_v2",
                "--out", str(v2_html),
            ])
            self.assertEqual(rc, 0)

            out_txt = v2_html.read_text(encoding="utf-8")
            m_cfg = re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', out_txt, re.S)
            self.assertIsNotNone(m_cfg)
            cfg = json.loads(m_cfg.group(1))
            self.assertTrue(cfg["defaultShowDiff"])
            base_map = cfg.get("baselineOrigHtml", {})
            self.assertEqual(len(base_map), 2)
            self.assertTrue(any("lowers" in v for v in base_map.values()))
            self.assertTrue(any("降低温度" in v for v in base_map.values()))
            self.assertFalse(any("Second paragraph" in v or "第二段" in v for v in base_map.values()))

    def test_html_upgrade_with_baseline_and_bid_alias(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            v1_html = tdir / "old_review.html"
            v2_raw = tdir / "new_raw.html"
            v2_out = tdir / "new_review.html"

            v1_html.write_text(
                '<!DOCTYPE html><html><head><title>Paper</title></head><body><main class="paper">'
                '<div class="bi-row rev-row" data-bid="p1"><div class="en-col rev-slot" data-lang="en"><p class="txt">Unchanged.</p></div>'
                '<div class="zh-col rev-slot" data-lang="zh"><p class="txt">未改动。</p></div></div>'
                '<div class="bi-row rev-row" data-bid="table-s3-cap"><div class="en-col rev-slot" data-lang="en"><div class="txt">Table S3. Proxy types.</div></div>'
                '<div class="zh-col rev-slot" data-lang="zh"><div class="txt">表 S3. 代用指标类型。</div></div></div>'
                "</main></body></html>",
                encoding="utf-8",
            )
            v2_raw.write_text(
                '<!DOCTYPE html><html><head><title>Paper</title></head><body><main class="paper">'
                '<div class="bi-row rev-row" data-bid="p1"><div class="en-col rev-slot" data-lang="en"><p class="txt">Unchanged.</p></div>'
                '<div class="zh-col rev-slot" data-lang="zh"><p class="txt">未改动。</p></div></div>'
                '<div class="bi-row rev-row" data-bid="table3-cap"><div class="en-col rev-slot" data-lang="en"><div class="txt">Table 3. Proxy types.</div></div>'
                '<div class="zh-col rev-slot" data-lang="zh"><div class="txt">表 3. 代用指标类型。</div></div></div>'
                "</main></body></html>",
                encoding="utf-8",
            )

            rc = build_cli_main([
                "--input", str(v2_raw),
                "--baseline", str(v1_html),
                "--bid-alias", "table3-cap=table-s3-cap",
                "--storage-key", "paper_v2",
                "--out", str(v2_out),
            ])
            self.assertEqual(rc, 0)
            out_txt = v2_out.read_text(encoding="utf-8")
            m_cfg = re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', out_txt, re.S)
            cfg = json.loads(m_cfg.group(1))
            base_map = cfg["baselineOrigHtml"]
            self.assertEqual(sorted(base_map.keys()), ["table3-cap::en", "table3-cap::zh"])
            self.assertIn("Table S3.", base_map["table3-cap::en"])
            self.assertIn("表 S3.", base_map["table3-cap::zh"])
            self.assertIn("baselineDiffs", out_txt)
            self.assertIn("相对", out_txt)

    def test_omml_converter_covers_academic_math_structures(self) -> None:
        import xml.etree.ElementTree as ET
        from src.adapters.omml_converter import MATH_NS, omml_to_latex

        omml_xml = f"""
        <m:oMath xmlns:m="{MATH_NS}">
          <m:f>
            <m:num><m:sSub><m:e><m:r><m:t>P</m:t></m:r></m:e><m:sub><m:r><m:t>old</m:t></m:r></m:sub></m:sSub></m:num>
            <m:den><m:sSub><m:e><m:r><m:t>P</m:t></m:r></m:e><m:sub><m:r><m:t>young</m:t></m:r></m:sub></m:sSub></m:den>
          </m:f>
          <m:r><m:t>=</m:t></m:r>
          <m:nary>
            <m:naryPr><m:chr m:val="∫"/></m:naryPr>
            <m:sub><m:r><m:t>0</m:t></m:r></m:sub>
            <m:sup><m:r><m:t>∞</m:t></m:r></m:sup>
            <m:e><m:rad><m:e><m:sSup><m:e><m:r><m:t>α</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:e></m:rad></m:e>
          </m:nary>
        </m:oMath>
        """
        ltx = omml_to_latex(ET.fromstring(omml_xml))
        self.assertIn(r"\frac{P_{old}}{P_{young}}", ltx)
        self.assertIn(r"\int_{0}^{\infty}", ltx)
        self.assertIn(r"\sqrt{\alpha^{2}}", ltx.replace(" ", ""))

    def test_docx_track_changes_comments_and_omml_end_to_end(self) -> None:
        try:
            from docx import Document
            from docx.oxml import parse_xml
        except ImportError:
            self.skipTest("python-docx not installed")
        import re
        import zipfile

        W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
        W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"

        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "tracked_math.docx"
            d = Document()
            d.add_heading("OMML and Track Changes Demo", level=0)
            d.add_heading("1. Methods", level=1)

            # Paragraph 1: Track Changes (<w:del> + <w:ins>) + open comment (id=0) + resolved comment (id=1)
            p1 = d.add_paragraph()
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t xml:space="preserve">Cooling gradually </w:t></w:r>'))
            p1._p.append(parse_xml(f'<w:commentRangeStart xmlns:w="{W_NS}" w:id="0"/>'))
            p1._p.append(parse_xml(
                f'<w:del xmlns:w="{W_NS}" w:id="10" w:author="Reviewer A" w:date="2026-12-18T10:00:00Z">'
                f'<w:r><w:delText>lowers</w:delText></w:r></w:del>'
            ))
            p1._p.append(parse_xml(
                f'<w:ins xmlns:w="{W_NS}" w:id="11" w:author="Reviewer A" w:date="2026-12-18T10:01:00Z">'
                f'<w:r><w:t>reduces</w:t></w:r></w:ins>'
            ))
            p1._p.append(parse_xml(f'<w:commentRangeEnd xmlns:w="{W_NS}" w:id="0"/>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:commentReference w:id="0"/></w:r>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t xml:space="preserve"> beverage </w:t></w:r>'))
            p1._p.append(parse_xml(f'<w:commentRangeStart xmlns:w="{W_NS}" w:id="1"/>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t>temperature</w:t></w:r>'))
            p1._p.append(parse_xml(f'<w:commentRangeEnd xmlns:w="{W_NS}" w:id="1"/>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:commentReference w:id="1"/></w:r>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t>.</w:t></w:r>'))

            # Paragraph 2: Inline OMML fraction
            p2 = d.add_paragraph()
            p2._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t xml:space="preserve">The power ratio is </w:t></w:r>'))
            p2._p.append(parse_xml(
                f'<m:oMath xmlns:m="{M_NS}"><m:f>'
                f'<m:num><m:r><m:t>P</m:t></m:r></m:num>'
                f'<m:den><m:r><m:t>Q</m:t></m:r></m:den>'
                f'</m:f></m:oMath>'
            ))
            p2._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t>.</w:t></w:r>'))

            # Paragraph 3: Standalone display OMML equation
            p3 = d.add_paragraph()
            p3._p.append(parse_xml(
                f'<m:oMathPara xmlns:m="{M_NS}"><m:oMath>'
                f'<m:r><m:t>E=mc</m:t></m:r>'
                f'<m:sSup><m:e><m:r><m:t></m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>'
                f'</m:oMath></m:oMathPara>'
            ))

            # Table with OMML cell
            tbl = d.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "Param"
            tbl.cell(0, 1).text = "Value"
            tbl.cell(1, 0).text = "D"
            c_p = tbl.cell(1, 1).paragraphs[0]
            c_p._p.append(parse_xml(
                f'<m:oMath xmlns:m="{M_NS}"><m:sSup>'
                f'<m:e><m:r><m:t>10</m:t></m:r></m:e>'
                f'<m:sup><m:r><m:t>-3</m:t></m:r></m:sup>'
                f'</m:sSup></m:oMath>'
            ))
            d.save(str(docx_path))

            # Inject word/comments.xml and word/commentsExtended.xml into the zip archive
            comments_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:comments xmlns:w="{W_NS}" xmlns:w14="{W14_NS}">'
                f'<w:comment w:id="0" w:author="张三" w:date="2026-12-18T11:20:00Z">'
                f'<w:p w14:paraId="11111111"><w:r><w:t>请确认这里用词更符合热力学表述惯例</w:t></w:r></w:p></w:comment>'
                f'<w:comment w:id="1" w:author="Dr. Smith" w:date="2026-12-18T12:00:00Z">'
                f'<w:p w14:paraId="22222222"><w:r><w:t>Already addressed.</w:t></w:r></w:p></w:comment>'
                f'</w:comments>'
            )
            comments_ext_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w15:commentsEx xmlns:w15="{W15_NS}">'
                f'<w15:commentEx w15:paraId="11111111" w15:done="0"/>'
                f'<w15:commentEx w15:paraId="22222222" w15:done="1"/>'
                f'</w15:commentsEx>'
            )
            with zipfile.ZipFile(docx_path, "a") as zf:
                zf.writestr("word/comments.xml", comments_xml)
                zf.writestr("word/commentsExtended.xml", comments_ext_xml)

            # 1) Default track mode
            doc = load_docx_document(docx_path, revision_mode="track")
            para_blocks = [b for b in doc.blocks if b.kind == "paragraph"]
            eq_blocks = [b for b in doc.blocks if b.kind == "equation"]
            tbl_blocks = [b for b in doc.blocks if b.kind == "table"]

            self.assertIn("reduces", para_blocks[0].text.en)
            self.assertNotIn("lowers", para_blocks[0].text.en)
            self.assertIn("lowers", doc.initial_baseline["p-1::en"])
            self.assertIn(r"$\frac{P}{Q}$", para_blocks[1].text.en)
            self.assertEqual(len(eq_blocks), 1)
            self.assertIn("E=mc", eq_blocks[0].latex)
            self.assertIn("10^{-3}", tbl_blocks[0].rows_en[0][1])

            self.assertEqual(len(doc.initial_comments), 2)
            c0, c1 = doc.initial_comments[0], doc.initial_comments[1]
            self.assertEqual(c0["tag"], "other")
            self.assertEqual(c0["author"], "Word · 张三")
            self.assertEqual(c0["status"], "open")
            self.assertEqual(c0["quote"], "reduces")
            self.assertEqual(c1["author"], "Word · Dr. Smith")
            self.assertEqual(c1["status"], "resolved")
            self.assertEqual(c1["quote"], "temperature")

            html_out = build_html_document(doc, use_pandoc=False)
            m_cfg = re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', html_out, re.S)
            cfg = json.loads(m_cfg.group(1))
            self.assertTrue(cfg["defaultShowDiff"])
            self.assertIn("p-1::en", cfg["baselineOrigHtml"])
            self.assertEqual(len(cfg["initialComments"]), 2)
            self.assertEqual(len(cfg["versionHistory"]), 1)

            # 2) Reject mode restores pre-revision text with empty baseline
            doc_rej = load_docx_document(docx_path, revision_mode="reject")
            p_rej = [b for b in doc_rej.blocks if b.kind == "paragraph"][0]
            self.assertIn("lowers", p_rej.text.en)
            self.assertEqual(doc_rej.initial_baseline, {})

    def test_multi_version_history_chain_v1_to_v2_to_v3(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            m1 = tdir / "v1.md"
            m2 = tdir / "v2.md"
            m3 = tdir / "v3.md"
            h1 = tdir / "v1.html"
            h2 = tdir / "v2.html"
            h3 = tdir / "v3.html"

            m1.write_text("# Paper\n\n## 1. Intro\n\nAlpha version text.\n\nStable paragraph.\n", encoding="utf-8")
            m2.write_text("# Paper\n\n## 1. Intro\n\nBeta version text.\n\nStable paragraph.\n", encoding="utf-8")
            m3.write_text("# Paper\n\n## 1. Intro\n\nGamma final text.\n\nStable paragraph.\n", encoding="utf-8")

            self.assertEqual(build_cli_main(["--input", str(m1), "--version-label", "v1 初稿", "--out", str(h1)]), 0)
            self.assertEqual(
                build_cli_main([
                    "--input", str(m2),
                    "--baseline", str(h1),
                    "--version-label", "v2 一修",
                    "--version-note", "Alpha -> Beta",
                    "--out", str(h2),
                ]),
                0,
            )
            self.assertEqual(
                build_cli_main([
                    "--input", str(m3),
                    "--baseline", str(h2),
                    "--version-label", "v3 二修",
                    "--version-note", "Beta -> Gamma",
                    "--out", str(h3),
                ]),
                0,
            )

            out3 = h3.read_text(encoding="utf-8")
            m_cfg = re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', out3, re.S)
            cfg3 = json.loads(m_cfg.group(1))
            self.assertEqual(cfg3["versionInfo"]["label"], "v3 二修")
            self.assertEqual(cfg3["versionInfo"]["note"], "Beta -> Gamma")
            hist = cfg3["versionHistory"]
            self.assertEqual(len(hist), 2)
            self.assertEqual(hist[0]["label"], "v1 初稿")
            self.assertEqual(hist[1]["label"], "v2 一修")
            # v3 vs v1 should show Alpha, v3 vs v2 should show Beta; Stable paragraph absent in both
            self.assertTrue(any("Alpha" in v for v in hist[0]["slots"].values()))
            self.assertTrue(any("Beta" in v for v in hist[1]["slots"].values()))
            self.assertFalse(any("Stable" in v for v in hist[0]["slots"].values()))
            self.assertFalse(any("Stable" in v for v in hist[1]["slots"].values()))

    def test_baseline_auto_emits_marked_and_clean_pair(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            v1_md = tdir / "paper_v1.md"
            v2_md = tdir / "paper_v2.md"
            v3_md = tdir / "paper_v3.md"
            v1_clean = tdir / "paper_v1_Clean.html"
            v2_marked = tdir / "paper_v2_Marked.html"
            v2_clean = tdir / "paper_v2_Clean.html"
            v3_marked = tdir / "paper_v3_Marked.html"

            v1_md.write_text("# Paper\n\n## 1. Intro\n\nFirst draft with $k = 0.05$.\n", encoding="utf-8")
            v2_md.write_text("# Paper\n\n## 1. Intro\n\nSecond draft with $k = 0.04$.\n", encoding="utf-8")
            v3_md.write_text("# Paper\n\n## 1. Intro\n\nThird draft with $k = 0.03$.\n", encoding="utf-8")

            # v1 with explicit --clean-out
            self.assertEqual(build_cli_main(["--input", str(v1_md), "--out", str(tdir / "paper_v1_Marked.html"), "--clean-out", str(v1_clean), "--storage-key", "sk_v1"]), 0)
            self.assertTrue(v1_clean.is_file())

            # v2 with --baseline pointing to v1 Clean -> auto-emits paper_v2_Clean.html
            self.assertEqual(
                build_cli_main([
                    "--input", str(v2_md),
                    "--baseline", str(v1_clean),
                    "--version-label", "v2",
                    "--storage-key", "sk_v2",
                    "--out", str(v2_marked),
                ]),
                0,
            )
            self.assertTrue(v2_marked.is_file())
            self.assertTrue(v2_clean.is_file())

            m_cfg = json.loads(re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', v2_marked.read_text(encoding="utf-8"), re.S).group(1))
            c_cfg = json.loads(re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', v2_clean.read_text(encoding="utf-8"), re.S).group(1))
            self.assertFalse(m_cfg["isClean"])
            self.assertTrue(m_cfg["defaultShowDiff"])
            self.assertEqual(m_cfg["cleanName"], "paper_v2_Clean.html")
            self.assertIn("p-1::en", m_cfg["baselineOrigHtml"])

            self.assertTrue(c_cfg["isClean"])
            self.assertFalse(c_cfg["defaultShowDiff"])
            self.assertEqual(c_cfg["storageKey"], "sk_v2_clean")
            self.assertEqual(c_cfg["versionHistory"], [])
            self.assertNotIn("baselineOrigHtml", c_cfg)
            self.assertIn("Second draft", v2_clean.read_text(encoding="utf-8"))

            # v3 uses v2 Clean as baseline -> diff reflects ONLY v2 -> v3 change
            self.assertEqual(
                build_cli_main([
                    "--input", str(v3_md),
                    "--baseline", str(v2_clean),
                    "--no-clean",
                    "--out", str(v3_marked),
                ]),
                0,
            )
            self.assertFalse((tdir / "paper_v3_Clean.html").exists())
            m3_cfg = json.loads(re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', v3_marked.read_text(encoding="utf-8"), re.S).group(1))
            self.assertIn("Second draft", m3_cfg["baselineOrigHtml"]["p-1::en"])
            self.assertNotIn("First draft", m3_cfg["baselineOrigHtml"]["p-1::en"])

    def test_js_diff_and_edit_math_renderer_present(self) -> None:
        html_out = build_html_document(
            load_markdown_document(EXAMPLES_DIR / "dummy_paper_en.md", zh_path=EXAMPLES_DIR / "dummy_paper_zh.md"),
            asset_base_dir=EXAMPLES_DIR,
            embed_images=False,
        )
        for token in (
            "buildMathCache()",
            "renderMathTokenHtml(",
            "renderRichMathHtml(",
            "renderLatexMiniHtml(",
            "sanitizeEditableHtml(",
            "d-ws",
        ):
            self.assertIn(token, html_out)

    def test_source_info_strips_local_directory_paths(self) -> None:
        import re

        html_out = build_html_document(
            load_markdown_document(EXAMPLES_DIR / "dummy_paper_en.md", zh_path=EXAMPLES_DIR / "dummy_paper_zh.md"),
            asset_base_dir=EXAMPLES_DIR,
            embed_images=False,
        )
        cfg = json.loads(re.search(r'<script id="paper-config" type="application/json">(.*?)</script>', html_out, re.S).group(1))
        src_info = cfg["sourceInfo"]
        self.assertEqual(src_info["en"], "dummy_paper_en.md")
        self.assertEqual(src_info["zh"], "dummy_paper_zh.md")
        for val in src_info.values():
            self.assertNotIn("\\", str(val))
            self.assertNotIn("/", str(val))

    def test_omml_advanced_unicode_styles_escaping_and_pandoc_roundtrip(self) -> None:
        import xml.etree.ElementTree as ET
        from src.adapters.omml_converter import omml_to_latex
        from src.math_renderer import MathMlCache

        M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        cases = [
            (
                f'<m:oMath xmlns:m="{M}"><m:r><m:t>𝑥∈ℝ, 𝛽</m:t></m:r><m:sSup><m:e><m:r><m:t>q</m:t></m:r></m:e><m:sup><m:r><m:t>⊤</m:t></m:r></m:sup></m:sSup></m:oMath>',
                ["x", r"\in", r"\mathbb{R}", r"\beta", r"\top"],
            ),
            (
                f'<m:oMath xmlns:m="{M}">'
                f'<m:r><m:rPr><m:sty m:val="b"/></m:rPr><m:t>q</m:t></m:r>'
                f'<m:r><m:t>=</m:t></m:r>'
                f'<m:r><m:rPr><m:sty m:val="bi"/></m:rPr><m:t>β</m:t></m:r>'
                f'<m:r><m:t>+</m:t></m:r>'
                f'<m:r><m:rPr><m:scr m:val="script"/></m:rPr><m:t>L</m:t></m:r>'
                f'<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>o</m:t></m:r>'
                f'<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>l</m:t></m:r>'
                f'<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>d</m:t></m:r>'
                f'</m:oMath>',
                [r"\mathbf{q}", r"\boldsymbol{\beta}", r"\mathcal{L}", r"\mathrm{old}"],
            ),
            (
                f'<m:oMath xmlns:m="{M}"><m:r><m:rPr><m:nor/></m:rPr><m:t>err_5%</m:t></m:r></m:oMath>',
                [r"\mathrm{err\_5\%}"],
            ),
            (
                f'<m:oMath xmlns:m="{M}"><m:limLow><m:e><m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>lim</m:t></m:r></m:e><m:lim><m:r><m:t>t→∞</m:t></m:r></m:lim></m:limLow><m:r><m:t>T(t)</m:t></m:r></m:oMath>',
                [r"\lim_{t\rightarrow \infty}", "T(t)"],
            ),
            (
                f'<m:oMath xmlns:m="{M}"><m:d><m:dPr><m:begChr m:val="{{"/>'
                f'<m:endChr m:val=""/></m:dPr><m:e><m:r><m:t>x+1</m:t></m:r></m:e></m:d></m:oMath>',
                [r"\left\{", r"\right."],
            ),
        ]
        all_ltx = []
        for xml_str, expected in cases:
            ltx = omml_to_latex(ET.fromstring(xml_str))
            self.assertNotIn("$", ltx.replace(r"\$", ""))
            for tok in expected:
                self.assertIn(tok, ltx)
            all_ltx.append(ltx)

        mml = MathMlCache(use_pandoc=True)
        if mml.pandoc_available:
            mml.warm(all_ltx, [])
            for expr in all_ltx:
                rendered = mml.inline(expr)
                self.assertNotIn("math-fallback", rendered, f"Pandoc failed on OMML LaTeX: {expr}")
                self.assertIn("<math", rendered)

    def test_docx_nested_revisions_table_comments_replies_and_math_revisions(self) -> None:
        import zipfile
        try:
            from docx import Document
            from docx.oxml import parse_xml
        except ImportError:
            self.skipTest("python-docx not installed")

        W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
        W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
        W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            docx_path = tdir / "stress_review.docx"
            d = Document()
            d.add_heading("Word Stress Test", level=0)
            d.add_heading("1. Methods", level=1)

            p1 = d.add_paragraph()
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:t xml:space="preserve">Rate </w:t></w:r>'))
            p1._p.append(parse_xml(
                f'<w:ins xmlns:w="{W_NS}" w:id="1" w:author="A">'
                f'<w:del w:id="2" w:author="B"><w:r><w:delText>phantom </w:delText></w:r></w:del>'
                f'<w:r><w:t>constant </w:t></w:r>'
                f'</w:ins>'
            ))
            p1._p.append(parse_xml(
                f'<w:del xmlns:w="{W_NS}" w:id="3" w:author="A">'
                f'<m:oMath xmlns:m="{M_NS}"><m:r><m:t>k=0.1</m:t></m:r></m:oMath>'
                f'</w:del>'
            ))
            p1._p.append(parse_xml(
                f'<w:ins xmlns:w="{W_NS}" w:id="4" w:author="A">'
                f'<m:oMath xmlns:m="{M_NS}"><m:r><m:t>k=0.05</m:t></m:r></m:oMath>'
                f'</w:ins>'
            ))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:commentReference w:id="10"/></w:r>'))
            p1._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:commentReference w:id="11"/></w:r>'))

            tbl = d.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "Vessel"
            tbl.cell(0, 1).text = "Value"
            tbl.cell(1, 0).text = "Flask"
            c_p = tbl.cell(1, 1).paragraphs[0]
            c_p._p.append(parse_xml(f'<w:commentRangeStart xmlns:w="{W_NS}" w:id="12"/>'))
            c_p._p.append(parse_xml(f'<w:del xmlns:w="{W_NS}" w:id="5"><w:r><w:delText>90</w:delText></w:r></w:del>'))
            c_p._p.append(parse_xml(f'<w:ins xmlns:w="{W_NS}" w:id="6"><w:r><w:t>81.6</w:t></w:r></w:ins>'))
            c_p._p.append(parse_xml(f'<w:commentRangeEnd xmlns:w="{W_NS}" w:id="12"/>'))
            c_p._p.append(parse_xml(f'<w:r xmlns:w="{W_NS}"><w:commentReference w:id="12"/></w:r>'))

            d.save(str(docx_path))

            comments_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:comments xmlns:w="{W_NS}" xmlns:w14="{W14_NS}" xmlns:m="{M_NS}">'
                f'<w:comment w:id="10" w:author="Reviewer &lt;img src=x onerror=alert(1)&gt;" w:date="2026-12-19T08:00:00Z">'
                f'<w:p w14:paraId="AAAA0001"><w:r><w:t>Check </w:t></w:r><m:oMath><m:r><m:t>k</m:t></m:r></m:oMath></w:p>'
                f'<w:p w14:paraId="AAAA0002"><w:r><w:t>Second line of comment.</w:t></w:r></w:p>'
                f'</w:comment>'
                f'<w:comment w:id="11" w:author="Author" w:date="2026-12-19T09:00:00Z">'
                f'<w:p w14:paraId="BBBB0001"><w:r><w:t>Fixed in v2.</w:t></w:r></w:p>'
                f'</w:comment>'
                f'<w:comment w:id="12" w:author="Table Reviewer" w:date="2026-12-19T10:00:00Z">'
                f'<w:p w14:paraId="CCCC0001"><w:r><w:t>Verify table number.</w:t></w:r></w:p>'
                f'</w:comment>'
                f'</w:comments>'
            )
            comments_ext_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w15:commentsEx xmlns:w15="{W15_NS}">'
                f'<w15:commentEx w15:paraId="AAAA0001" w15:done="0"/>'
                f'<w15:commentEx w15:paraId="BBBB0001" w15:paraIdParent="AAAA0001" w15:done="0"/>'
                f'<w15:commentEx w15:paraId="CCCC0001" w15:done="0"/>'
                f'</w15:commentsEx>'
            )
            with zipfile.ZipFile(docx_path, "a") as zf:
                zf.writestr("word/comments.xml", comments_xml)
                zf.writestr("word/commentsExtended.xml", comments_ext_xml)

            doc = load_docx_document(docx_path, revision_mode="track")
            p_blk = [b for b in doc.blocks if b.kind == "paragraph"][0]
            tbl_blk = [b for b in doc.blocks if b.kind == "table"][0]

            self.assertNotIn("phantom", p_blk.text.en)
            self.assertNotIn("phantom", doc.initial_baseline["p-1::en"])
            self.assertIn("$k=0.05$", p_blk.text.en)
            self.assertIn("$k=0.1$", doc.initial_baseline["p-1::en"])
            self.assertEqual(tbl_blk.rows_en[0][1], "81.6")

            self.assertEqual(len(doc.initial_comments), 3)
            c_by_id = {c["id"]: c for c in doc.initial_comments}
            self.assertIn("$k$", c_by_id["word_c_en_10"]["text"])
            self.assertIn("Second line of comment.", c_by_id["word_c_en_10"]["text"])
            self.assertTrue(c_by_id["word_c_en_11"]["text"].startswith("(回复)"))
            self.assertEqual(c_by_id["word_c_en_12"]["bid"], "table-1-cap")
            self.assertEqual(c_by_id["word_c_en_12"]["quote"], "81.6")

            html_out = build_html_document(doc, use_pandoc=False)
            self.assertIn('data-bid="table-1-cap"', html_out)

            doc_rej = load_docx_document(docx_path, revision_mode="reject")
            p_rej = [b for b in doc_rej.blocks if b.kind == "paragraph"][0]
            tbl_rej = [b for b in doc_rej.blocks if b.kind == "table"][0]
            self.assertIn("$k=0.1$", p_rej.text.en)
            self.assertNotIn("phantom", p_rej.text.en)
            self.assertEqual(tbl_rej.rows_en[0][1], "90")

    def test_editor_save_safeguards_and_inline_math_edit(self) -> None:
        js_path = SKILL_ROOT / "templates" / "paper_review.js"
        css_path = SKILL_ROOT / "templates" / "paper_review.css"
        js = js_path.read_text(encoding="utf-8")
        css = css_path.read_text(encoding="utf-8")

        # 1. localStorage failure surfaces explicit warning instead of silent catch
        self.assertIn("localStorage save failed:", js)
        self.assertIn("showToast('⚠", js)
        self.assertIn("return false;", js)
        self.assertIn(".toast.error", css)

        # 2. Line-break / formatting-only edits preserved & newText derived from newHtml
        self.assertIn("function normalizeEditableSignature(", js)
        self.assertIn("const newText = extractTextFromHtml(newHtml);", js)
        self.assertIn("newText === orig.text && newSig === origSig", js)

        # 3. Inline formulas expandable to $...$ on click while editing
        self.assertIn("function expandEditableMath(", js)
        self.assertIn(".rev-slot.is-editing math", css)

        # 4. Unsaved edit guard before slot switches / diff toggle / unload
        self.assertIn("function resolveActiveEditBeforeAction(", js)
        self.assertIn("window.addEventListener('beforeunload'", js)

    def test_docx_prose_table_ref_omml_nary_and_fig_prefix(self) -> None:
        from docx import Document as DocxDoc
        from lxml import etree
        from src.adapters.docx_adapter import load_docx_document
        from src.adapters.omml_converter import omml_to_latex
        from src.html_builder import build_html_document
        from src.schema import BiText, FigureBlock, PaperDocument

        # 1. OMML n-ary symbols inside <m:t> emit trailing space (never \sumh / \sumw)
        M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
        om = etree.fromstring(f'<m:oMath xmlns:m="{M[1:-1]}"><m:r><m:t>∑h+∫x+∏y</m:t></m:r></m:oMath>')
        ltx = omml_to_latex(om)
        self.assertEqual(ltx, r"\sum h+\int x+\prod y")

        # 2. Bilingual DOCX prose starting with "Table 1 ..." / "表 1 ..." is NOT swallowed as caption
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            en_doc = td_p / "en.docx"
            zh_doc = td_p / "zh.docx"
            for path, title, cap, prose, next_cap in (
                (en_doc, "Title", "Table 1. Summary.", "Table 1 summarizes two processes.", "Table 2. Results."),
                (zh_doc, "标题", "表 1. 汇总。", "表 1 中的另外两类过程无需扩散。", "表 2. 结果。"),
            ):
                d = DocxDoc()
                d.add_heading(title, level=1)
                d.add_paragraph(cap)
                t1 = d.add_table(rows=1, cols=2)
                t1.rows[0].cells[0].text = "A"
                t1.rows[0].cells[1].text = "B"
                d.add_paragraph(prose)
                d.add_paragraph(next_cap)
                t2 = d.add_table(rows=1, cols=2)
                t2.rows[0].cells[0].text = "C"
                t2.rows[0].cells[1].text = "D"
                d.save(str(path))
            paper = load_docx_document(en_doc, zh_path=zh_doc)
            paras = [b for b in paper.blocks if b.kind == "paragraph"]
            tbls = [b for b in paper.blocks if b.kind == "table"]
            self.assertEqual(len(paras), 1)
            self.assertIn("Table 1 summarizes", paras[0].text.en)
            self.assertIn("表 1 中的另外两类过程", paras[0].text.zh)
            self.assertEqual(len(tbls), 2)
            self.assertEqual(tbls[1].caption.zh, "表 2. 结果。")

        # 3. Figure captions with existing labels do not duplicate prefixes (including Fig. S1)
        fig_doc = PaperDocument(
            title=BiText(en="Test", zh="测试"),
            blocks=[
                FigureBlock(
                    bid="fig-1",
                    image_path="",
                    label=BiText(en="Fig. 1", zh="图 1"),
                    caption=BiText(en="Fig. 1. Forward model.", zh="图 1. 正演模型。"),
                    embedded_data_uri="data:image/png;base64,iVBORw0KGgo=",
                ),
                FigureBlock(
                    bid="fig-2",
                    image_path="",
                    label=BiText(en="Fig. 7", zh="图 7"),
                    caption=BiText(en="Fig. S1. Supplementary plot.", zh="图 S1. 补充图。"),
                    embedded_data_uri="data:image/png;base64,iVBORw0KGgo=",
                ),
                FigureBlock(
                    bid="fig-3",
                    image_path="",
                    label=BiText(en="Fig. 3", zh="图 3"),
                    caption=BiText(en="No prefix caption.", zh="无前缀图注。"),
                    embedded_data_uri="data:image/png;base64,iVBORw0KGgo=",
                ),
            ],
        )
        html_out = build_html_document(fig_doc, use_pandoc=False, embed_images=False)
        self.assertIn("<strong>Fig. 1.</strong> Forward model.", html_out)
        self.assertNotIn("Fig. 1. Fig. 1.", html_out)
        self.assertIn("<strong>图 1.</strong> 正演模型。", html_out)
        self.assertNotIn("图 1. 图 1.", html_out)
        self.assertIn("<strong>Fig. S1.</strong> Supplementary plot.", html_out)
        self.assertNotIn("Fig. 7. Fig. S1.", html_out)
        self.assertIn("<strong>图 S1.</strong> 补充图。", html_out)
        self.assertIn("<strong>Fig. 3.</strong> No prefix caption.", html_out)
        self.assertIn("<strong>图 3.</strong> 无前缀图注。", html_out)


if __name__ == "__main__":
    unittest.main()
