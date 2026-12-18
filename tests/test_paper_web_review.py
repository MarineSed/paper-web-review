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

            v1_en.write_text("# Demo\n\n## 1. Intro\n\nBurial gradually erodes variance.\n\nSecond paragraph stays identical.\n", encoding="utf-8")
            v1_zh.write_text("# 演示\n\n## 1. 引言\n\n埋藏作用逐步侵蚀方差。\n\n第二段保持完全不变。\n", encoding="utf-8")
            v2_en.write_text("# Demo\n\n## 1. Intro\n\nBurial gradually diminishes variance.\n\nSecond paragraph stays identical.\n", encoding="utf-8")
            v2_zh.write_text("# 演示\n\n## 1. 引言\n\n埋藏作用逐步削弱方差。\n\n第二段保持完全不变。\n", encoding="utf-8")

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
            self.assertTrue(any("erodes" in v for v in base_map.values()))
            self.assertTrue(any("侵蚀" in v for v in base_map.values()))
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
            self.assertIn("相对上一版修订", out_txt)


if __name__ == "__main__":
    unittest.main()
