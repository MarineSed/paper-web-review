"""JSON IR adapter for loading canonical PaperDocument JSON directly."""

from __future__ import annotations

import json
from pathlib import Path

from ..schema import PaperDocument


def load_json_document(json_path: Path, storage_key: str | None = None) -> PaperDocument:
    """Load a PaperDocument IR JSON file."""
    json_path = Path(json_path).resolve()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    doc = PaperDocument.from_dict(data)
    if storage_key:
        doc.storage_key = storage_key
    doc.source_info.setdefault("format", "json")
    doc.source_info.setdefault("source", str(json_path))
    return doc
