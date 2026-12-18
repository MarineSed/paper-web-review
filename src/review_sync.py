"""Parse exported webpage Revisions_Backup.json (v1/v2) into actionable AI revision checklists."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from .config import TAG_LABEL_MAP


def load_review_backup(json_path: Path) -> dict[str, Any]:
    """Load and normalize a v1 or v2 review backup JSON."""
    raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
    edits = raw.get("edits") or {}
    raw_comments = raw.get("comments") or []
    comments = []
    for c in raw_comments:
        norm = dict(c)
        norm.setdefault("tag", "other")
        norm.setdefault("status", "open")
        norm.setdefault("quote", "")
        norm.setdefault("lang", "en")
        comments.append(norm)
    return {
        "schema": raw.get("schema", "unknown"),
        "docTitle": raw.get("docTitle", Path(json_path).stem),
        "exportedAt": raw.get("exportedAt", ""),
        "edits": edits,
        "comments": comments,
    }


def summarize_review_for_ai(
    backup: dict[str, Any],
    only_open: bool = True,
) -> str:
    """Render a clean Markdown revision brief grouped by edits and categorized comments."""
    edits = list((backup.get("edits") or {}).values())
    all_cmts = backup.get("comments") or []
    cmts = [c for c in all_cmts if (not only_open or c.get("status") != "resolved")]

    tag_counts = Counter(c.get("tag", "other") for c in cmts)
    tag_summary = " · ".join(
        f"{TAG_LABEL_MAP.get(k, k)} {v}" for k, v in tag_counts.most_common()
    ) or "无"

    lines = [
        f"# 论文审阅修订任务清单 — {backup.get('docTitle', 'Manuscript')}",
        "",
        f"- **来源 Schema**：`{backup.get('schema', 'unknown')}`",
        f"- **导出时间**：{backup.get('exportedAt', 'N/A')}",
        f"- **直接文本修改**：{len(edits)} 处",
        f"- **{'待处理' if only_open else '全部'}批注**：{len(cmts)} 条（总计 {len(all_cmts)} 条）",
        f"- **批注分类分布**：{tag_summary}",
        "",
        "---",
        "",
        "## 一、直接文本修改（建议按 `bid` 精准同步至源文件）",
        "",
    ]

    if not edits:
        lines.append("（无直接文本修改）\n")
    else:
        for idx, ed in enumerate(edits, 1):
            bid = ed.get("bid", "unknown")
            lang = str(ed.get("lang", "")).upper()
            sec = ed.get("sec", bid)
            lines.append(f"### {idx}. `[{bid}]` [{lang}] {sec}")
            lines.append(f"- **原文**：{ed.get('origText', '')}")
            lines.append(f"- **改为**：{ed.get('newText', '')}")
            lines.append("")

    lines.extend(["---", "", "## 二、审稿批注（按分类与段落位置汇总）", ""])
    if not cmts:
        lines.append("（无待处理批注）\n")
    else:
        priority = {"logic": 0, "data": 1, "polish": 2, "format": 3, "other": 4}
        ordered = sorted(cmts, key=lambda c: (priority.get(c.get("tag", "other"), 9), str(c.get("bid", ""))))
        for idx, c in enumerate(ordered, 1):
            tag_id = c.get("tag", "other")
            tag_lbl = TAG_LABEL_MAP.get(tag_id, tag_id)
            bid = c.get("bid", "unknown")
            lang = str(c.get("lang", "")).upper()
            sec = c.get("sec", bid)
            status = "已解决" if c.get("status") == "resolved" else "待处理"
            lines.append(f"### {idx}. [{tag_lbl}] `[{bid}]` [{lang} · {status}] {sec}")
            if c.get("quote"):
                lines.append(f"- **引用片段**：> {c['quote']}")
            lines.append(f"- **批注意见**：{c.get('text', '')}")
            lines.append("")

    return "\n".join(lines).strip() + "\n"
