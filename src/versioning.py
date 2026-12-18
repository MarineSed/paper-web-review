"""Multi-version snapshot management and baseline diff computation for Paper Web Review.

Stores incremental per-slot text snapshots across manuscript revisions (never duplicating
Base64 figures) so any offline review HTML carries its complete version history chain
and supports switching the Track Changes comparison target to any prior version.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def strip_tags_for_compare(inner_html: str) -> str:
    """Normalize slot HTML into comparable plain text (matching JS extractReadableText)."""
    def _math_repl(m: re.Match[str]) -> str:
        ann = re.search(r"<annotation[^>]*>(.*?)</annotation>", m.group(0), re.S | re.I)
        if ann:
            return "$" + html.unescape(ann.group(1)).strip() + "$"
        return html.unescape(re.sub(r"<[^>]+>", "", m.group(0))).strip()

    s = re.sub(r"<math\b[^>]*>.*?</math>", _math_repl, inner_html, flags=re.S | re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\s+", " ", s).strip()


def extract_review_slots(html_str: str) -> dict[tuple[str, str], str]:
    """Extract `{(bid, lang): inner_html}` from a Paper Web Review HTML document."""
    slots: dict[tuple[str, str], str] = {}
    bids = list(re.finditer(r'data-bid="([^"]+)"', html_str))
    for idx, mb in enumerate(bids):
        bid = html.unescape(mb.group(1))
        start = mb.start()
        end = bids[idx + 1].start() if idx + 1 < len(bids) else len(html_str)
        chunk = html_str[start:end]
        for lang in ("en", "zh"):
            ms = re.search(
                rf'<div\b[^>]*class="[^"]*rev-slot[^"]*"[^>]*data-lang="{lang}"[^>]*>\s*<(?:p|div|h[1-6]|span)\b[^>]*class="[^"]*\btxt\b[^"]*"[^>]*>(.*?)</(?:p|div|h[1-6]|span)>\s*</div>',
                chunk,
                re.S | re.I,
            )
            if ms:
                slots[(bid, lang)] = ms.group(1)
    return slots


def extract_paper_config(html_str: str) -> dict[str, Any]:
    """Extract parsed JSON from `<script id="paper-config">`, returning `{}` if absent."""
    m = re.search(r'<script\s+id="paper-config"[^>]*>(.*?)</script>', html_str, re.S | re.I)
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def compute_baseline_orig_map(
    new_body_html: str,
    baseline_html_path: Path,
    bid_aliases: dict[str, str] | None = None,
) -> dict[str, str]:
    """Compare new review slots against a previous review HTML and return changed originals.

    Returns a dict mapping `"{bid}::{lang}"` -> previous slot inner HTML for every
    slot whose normalized readable text differs from the baseline HTML.
    """
    baseline_raw = Path(baseline_html_path).read_text(encoding="utf-8")
    m_base_main = re.search(r'<main\b[^>]*class="[^"]*paper[^"]*"[^>]*>(.*?)</main>', baseline_raw, re.S | re.I)
    base_scope = m_base_main.group(1) if m_base_main else baseline_raw

    old_slots = extract_review_slots(base_scope)
    new_slots = extract_review_slots(new_body_html)
    aliases = bid_aliases or {}

    diff_map: dict[str, str] = {}
    for (bid, lang), new_inner in new_slots.items():
        lookup_bid = aliases.get(bid, bid)
        old_inner = old_slots.get((lookup_bid, lang))
        if old_inner is None:
            continue
        if strip_tags_for_compare(old_inner) != strip_tags_for_compare(new_inner):
            diff_map[f"{bid}::{lang}"] = old_inner
    return diff_map


def _remap_slots_dict(
    slots_map: dict[str, str],
    new_slots: dict[tuple[str, str], str],
    aliases: dict[str, str],
) -> dict[str, str]:
    """Project an older version's `bid::lang -> html` map onto current `new_slots` keys."""
    # Reverse alias: old_bid -> new_bid
    rev_alias: dict[str, list[str]] = {}
    for new_b, old_b in aliases.items():
        rev_alias.setdefault(old_b, []).append(new_b)

    out: dict[str, str] = {}
    for key, old_html in slots_map.items():
        if "::" not in key:
            continue
        old_bid, lang = key.rsplit("::", 1)
        candidates = rev_alias.get(old_bid, [old_bid])
        for cand_bid in candidates:
            new_inner = new_slots.get((cand_bid, lang))
            if new_inner is not None and strip_tags_for_compare(old_html) != strip_tags_for_compare(new_inner):
                out[f"{cand_bid}::{lang}"] = old_html
    return out


def build_version_payload(
    new_body_html: str,
    *,
    baseline_html_path: Path | None = None,
    bid_aliases: dict[str, str] | None = None,
    version_label: str | None = None,
    version_note: str = "",
    initial_baseline_map: dict[str, str] | None = None,
    initial_baseline_label: str = "Word 修订前原文",
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
    """Build `(version_info, version_history, default_baseline_map)` for `paper-config`.

    When `baseline_html_path` is provided, inherits any prior `versionHistory` stored
    inside that baseline HTML and appends the baseline itself as the most recent prior
    snapshot (storing ONLY slots that differ from the current version so file size stays tiny).
    When `initial_baseline_map` is provided (e.g., from Word Track Changes) and no
    HTML `--baseline` is given, records it as an initial baseline snapshot.
    """
    now_iso = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    aliases = bid_aliases or {}
    new_slots = extract_review_slots(new_body_html)

    history: list[dict[str, Any]] = []
    default_baseline: dict[str, str] = {}

    if baseline_html_path is not None:
        base_path = Path(baseline_html_path)
        base_raw = base_path.read_text(encoding="utf-8")
        m_base_main = re.search(r'<main\b[^>]*class="[^"]*paper[^"]*"[^>]*>(.*?)</main>', base_raw, re.S | re.I)
        base_scope = m_base_main.group(1) if m_base_main else base_raw
        base_slots = extract_review_slots(base_scope)
        base_cfg = extract_paper_config(base_raw)

        # 1. Reconstruct and carry forward any earlier versions already in baseline's history
        prior_hist = base_cfg.get("versionHistory")
        if isinstance(prior_hist, list):
            for entry in prior_hist:
                if not isinstance(entry, dict):
                    continue
                old_changed = entry.get("slots") if isinstance(entry.get("slots"), dict) else {}
                # Reconstruct full state of that older version = base_slots overlaid with old_changed
                reconstructed: dict[str, str] = {
                    f"{b}::{lg}": h for (b, lg), h in base_slots.items()
                }
                reconstructed.update(old_changed)
                projected = _remap_slots_dict(reconstructed, new_slots, aliases)
                history.append(
                    {
                        "id": str(entry.get("id") or f"v{len(history) + 1}"),
                        "label": str(entry.get("label") or entry.get("id") or f"v{len(history) + 1}"),
                        "createdAt": str(entry.get("createdAt") or ""),
                        "note": str(entry.get("note") or ""),
                        "changedCount": len(projected),
                        "slots": projected,
                    }
                )

        # 2. Compute direct diff against the immediate baseline HTML
        direct_diff: dict[str, str] = {}
        for (bid, lang), new_inner in new_slots.items():
            lookup_bid = aliases.get(bid, bid)
            old_inner = base_slots.get((lookup_bid, lang))
            if old_inner is not None and strip_tags_for_compare(old_inner) != strip_tags_for_compare(new_inner):
                direct_diff[f"{bid}::{lang}"] = old_inner

        base_ver = base_cfg.get("versionInfo") if isinstance(base_cfg.get("versionInfo"), dict) else {}
        base_id = str(base_ver.get("id") or f"v{len(history) + 1}")
        base_label = str(base_ver.get("label") or base_path.stem)
        base_created = str(base_ver.get("createdAt") or "")
        base_note = str(base_ver.get("note") or f"基线文件：{base_path.name}")
        history.append(
            {
                "id": base_id,
                "label": base_label,
                "createdAt": base_created,
                "note": base_note,
                "changedCount": len(direct_diff),
                "slots": direct_diff,
            }
        )
        default_baseline = direct_diff

    elif initial_baseline_map:
        # Filter to slots that actually differ from current body
        filtered: dict[str, str] = {}
        for key, old_html in initial_baseline_map.items():
            if "::" not in key:
                continue
            bid, lang = key.rsplit("::", 1)
            new_inner = new_slots.get((bid, lang))
            if new_inner is not None and strip_tags_for_compare(old_html) != strip_tags_for_compare(new_inner):
                filtered[key] = old_html
        if filtered:
            history.append(
                {
                    "id": "orig",
                    "label": initial_baseline_label,
                    "createdAt": now_iso,
                    "note": "源文档内自带的修订前原文（Track Changes）",
                    "changedCount": len(filtered),
                    "slots": filtered,
                }
            )
            default_baseline = filtered

    cur_num = len(history) + 1
    cur_id = f"v{cur_num}"
    version_info = {
        "id": cur_id,
        "label": version_label or cur_id,
        "createdAt": now_iso,
        "note": version_note,
    }
    return version_info, history, default_baseline
