"""Export and sanitize Antigravity session transcripts into ai-logs/ Markdown."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SECRET_PATTERNS = (
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"gsk_[0-9A-Za-z]{16,}"),
    re.compile(r"sk-or-v1-[0-9A-Za-z]{16,}"),
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/]+:)([^@\s/]+)(@)"),
)
USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def sanitize_text(text: str) -> str:
    """Scrub API tokens, bearer headers, and DB passwords from transcript text."""
    out = text
    for idx, pat in enumerate(SECRET_PATTERNS):
        if idx == 4:
            out = pat.sub(r"\1***REDACTED***\3", out)
        else:
            out = pat.sub("***REDACTED***", out)
    return out


def clean_user_input(raw: str) -> str:
    """Extract primary prompt body without IDE state metadata wrappers."""
    match = USER_REQ_RE.search(raw)
    body = match.group(1) if match else raw
    return sanitize_text(body.strip())


def export_transcript(
    src: Path,
    dest: Path,
    *,
    min_step: int | None = None,
    max_step: int | None = None,
) -> int:
    """Convert raw Antigravity transcript.jsonl into a clean sanitized Markdown log."""
    lines_out: list[str] = [
        "# Antigravity AI Engineering Log — Trackaroo Service Desk Agent",
        "",
        "- Source format: Antigravity `transcript.jsonl` (sanitized automatically by `scripts/export_ai_logs.py`)",
        "- Note: Raw secrets/tokens and IDE metadata wrappers scrubbed; only executed steps are included.",
        "",
    ]
    exported_steps = 0
    for raw_line in src.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        entry = json.loads(raw_line)
        step = entry.get("step_index")
        if min_step is not None and isinstance(step, int) and step < min_step:
            continue
        if max_step is not None and isinstance(step, int) and step > max_step:
            continue
        etype = entry.get("type", "")
        ts = entry.get("created_at", "")
        if etype == "USER_INPUT":
            content = clean_user_input(str(entry.get("content", "")))
            lines_out.append(f"## Step {step} — User Direction ({ts})")
            lines_out.append("")
            lines_out.append(
                content[:4000]
                + ("\n\n...[truncated long prompt]..." if len(content) > 4000 else "")
            )
            lines_out.append("")
            exported_steps += 1
        elif etype == "PLANNER_RESPONSE":
            content = sanitize_text(str(entry.get("content", "")).strip())
            tool_calls = entry.get("tool_calls") or []
            tool_names = [
                tc.get("name", "tool") for tc in tool_calls if isinstance(tc, dict)
            ]
            if content or tool_names:
                lines_out.append(f"### Step {step} — Assistant Response & Actions ({ts})")
                if tool_names:
                    lines_out.append(f"- Tool calls: `{', '.join(tool_names)}`")
                if content:
                    lines_out.append("")
                    lines_out.append(
                        content[:3000]
                        + ("\n\n...[truncated]..." if len(content) > 3000 else "")
                    )
                lines_out.append("")
                exported_steps += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines_out).rstrip() + "\n", encoding="utf-8")
    return exported_steps


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--min-step", type=int, default=None)
    parser.add_argument("--max-step", type=int, default=None)
    args = parser.parse_args()
    count = export_transcript(
        args.src, args.dest, min_step=args.min_step, max_step=args.max_step
    )
    print(f"Exported {count} sanitized entries to {args.dest}")


if __name__ == "__main__":
    main()
