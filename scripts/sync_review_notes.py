"""Thin CLI entry point converting exported Revisions_Backup.json into an AI revision brief."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from src.config import ensure_safe_output_path  # noqa: E402
from src.review_sync import load_review_backup, summarize_review_for_ai  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarize webpage Revisions_Backup.json into an AI-ready Markdown checklist."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to exported *_Revisions_Backup.json.")
    parser.add_argument("--out", "-o", help="Optional output Markdown path (prints to stdout if omitted).")
    parser.add_argument("--include-resolved", action="store_true", help="Include already resolved comments.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    in_path = Path(args.input).resolve()
    backup = load_review_backup(in_path)
    report = summarize_review_for_ai(backup, only_open=not args.include_resolved)

    if args.out:
        out_path = ensure_safe_output_path(Path(args.out), protected_paths=[in_path])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")
        print(f"[paper-web-review] Wrote AI revision checklist -> {out_path}")
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
