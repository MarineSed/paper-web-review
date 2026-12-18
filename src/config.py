"""Configuration, path resolution, annotation taxonomy, and read-only safety guardrails."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

SKILL_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = SKILL_ROOT / "templates"
EXAMPLES_DIR = SKILL_ROOT / "examples"

REVIEW_JSON_SCHEMA = "paper_web_review_v2"

# Canonical annotation category taxonomy shared across UI, exports, and AI sync reports.
ANNOTATION_TAGS: tuple[dict[str, str], ...] = (
    {"id": "polish", "label": "语言润色", "en": "Language Polish", "color": "#0284c7"},
    {"id": "logic", "label": "逻辑质疑", "en": "Logic / Argument", "color": "#dc2626"},
    {"id": "data", "label": "数据核对", "en": "Data / Numbers", "color": "#d97706"},
    {"id": "format", "label": "格式调整", "en": "Formatting / Fig", "color": "#7c3aed"},
    {"id": "other", "label": "其他", "en": "General", "color": "#475569"},
)

TAG_LABEL_MAP: dict[str, str] = {t["id"]: t["label"] for t in ANNOTATION_TAGS}

SUPPORTED_IMAGE_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def slugify(text: str, max_len: int = 48) -> str:
    """Create a stable ASCII/alphanumeric slug for storage keys and filenames."""
    cleaned = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "_", text.strip()).strip("_")
    if not cleaned:
        return "paper_review"
    return cleaned[:max_len].lower()


def ensure_safe_output_path(
    output_path: Path,
    protected_paths: Iterable[Path] = (),
) -> Path:
    """Block writing into read-only raw data directories or overwriting source files.

    Raises:
        PermissionError: If `output_path` targets a `data/raw` tree or matches a protected source file.
    """
    resolved_out = Path(output_path).resolve()

    # Guardrail 1: never write inside any `data/raw` directory.
    parts_lower = [p.lower() for p in resolved_out.parts]
    for i in range(len(parts_lower) - 1):
        if parts_lower[i] == "data" and parts_lower[i + 1] == "raw":
            raise PermissionError(
                f"Refusing to write inside protected read-only raw data directory: {resolved_out}"
            )

    # Guardrail 2: never overwrite declared source inputs.
    for prot in protected_paths:
        if prot is None:
            continue
        resolved_prot = Path(prot).resolve()
        if resolved_prot.is_file() and resolved_out == resolved_prot:
            raise PermissionError(
                f"Refusing to overwrite protected source file: {resolved_out}"
            )
        if resolved_prot.is_dir() and resolved_prot.name.lower() == "raw":
            try:
                resolved_out.relative_to(resolved_prot)
                raise PermissionError(
                    f"Refusing to write inside protected raw directory: {resolved_out}"
                )
            except ValueError:
                pass

    return resolved_out
