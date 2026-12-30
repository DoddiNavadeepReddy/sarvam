"""Builds FEEDBACK.md from what the tester flagged while using the studio."""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

import store

BASE = Path(__file__).resolve().parent
ATLAS = BASE / "atlas.json"
ATLAS_AUDIO = BASE / "media" / "atlas"


def _md_text(value: object) -> str:
    text = " ".join(str(value or "").replace("\r", "\n").splitlines()).strip()
    return re.sub(r"([\\`*_<>[\]|!#])", r"\\\1", text)


def _md_code(value: object) -> str:
    text = " ".join(str(value or "").replace("\r", "\n").splitlines()).strip()
    runs = [len(m.group(0)) for m in re.finditer(r"`+", text)]
    fence = "`" * ((max(runs) if runs else 0) + 1)
    if text.startswith("`") or text.endswith("`"):
        return f"{fence} {text} {fence}"
    return f"{fence}{text}{fence}"


def _curl(clip: dict) -> str:
    body = {"text": clip["text"], "language_code": clip["language_code"], "model": clip["model"]}
    if clip.get("speaker"):
        body["speaker"] = clip["speaker"]
    payload = json.dumps(body, ensure_ascii=False).replace("'", "'\\''")
    return (
        "curl -X POST https://api.sarvam.ai/text-to-speech \\\n"
        '  -H "api-subscription-key: $SARVAM_API_KEY" \\\n'
        '  -H "Content-Type: application/json" \\\n'
        f"  -d '{payload}' | jq -r '.audios[0]' | base64 --decode > repro.wav"
    )


def _atlas_section(workspace_id: str) -> str:
    if not ATLAS.is_file():
        return ""
    try:
        entries = json.loads(ATLAS.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ""
    if not isinstance(entries, list):
        return ""
    votes = store.list_votes(workspace_id)
    by_entry: dict[str, Counter] = {}
    for v in votes:
        entry_id = v.get("entry_id")
        verdict = v.get("verdict")
        if isinstance(entry_id, str) and isinstance(verdict, str):
            by_entry.setdefault(entry_id, Counter())[verdict] += 1

    rows = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        c = by_entry.get(str(e["id"]), Counter())
        rows.append(
            "| {lang} | {tag} | {ok} | {ignored} | {leaked} |".format(
                lang=_md_text(e.get("language_code", "")),
                tag=_md_text(e.get("tag", "")),
                ok=c.get("ok", 0),
                ignored=c.get("ignored", 0),
                leaked=c.get("leaked", 0),
            )
        )
    if not rows:
        return ""
    return (
        "\n## Tag Atlas — votes per language and tag\n\n"
        "Verdicts are from the listening lab at `/atlas`. `ignored` means the tag was in the text and "
        "nothing happened; `leaked` means the sound was made but the word/tag also came out as speech.\n\n"
        "| Language | Tag | Heard it | Ignored | Leaked |\n| --- | --- | ---: | ---: | ---: |\n"
        + "\n".join(rows)
        + "\n"
    )


def build_markdown(workspace_id: str) -> str:
    if not isinstance(workspace_id, str) or not re.fullmatch(r"[a-f0-9]{32}", workspace_id):
        raise ValueError("Provide a valid workspace ID.")
    clips = store.list_clips(workspace_id)
    flags = store.list_flags(workspace_id)
    roundtrips = store.list_roundtrips(workspace_id)
    by_id = {c["id"]: c for c in clips if isinstance(c.get("id"), str)}
    resolved_flags = [f for f in flags if f.get("clip_id") in by_id]
    flagged_clip_count = len({f["clip_id"] for f in resolved_flags})

    lines: list[str] = []
    lines.append("# Bulbul beta — feedback from the Voiceover Studio")
    lines.append("")
    lines.append(f"Generated {time.strftime('%Y-%m-%d %H:%M')} from {len(clips)} rendered clips and {flagged_clip_count} flagged clips.")
    lines.append("")
    lines.append("Model under test: {model} · beats per clip: at most {chars} characters".format(
        model=_md_code(clips[0].get("model") if clips else "unknown"), chars="the configured limit"))
    lines.append("")

    lines.append("## Flags by issue")
    lines.append("")
    if not resolved_flags:
        lines.append("_No flags yet. Render a clip and press \"Flag this line\" on anything that sounds wrong._")
    else:
        counts = Counter(str(f.get("issue", "other")) for f in resolved_flags)
        lines.append("| Issue | Count |")
        lines.append("| --- | ---: |")
        for issue, n in counts.most_common():
            lines.append(f"| {_md_text(issue)} | {n} |")
        lines.append("")

        for issue, _ in counts.most_common():
            lines.append(f"### {_md_text(issue)}")
            lines.append("")
            for f in resolved_flags:
                if f.get("issue") != issue:
                    continue
                clip = by_id[f["clip_id"]]
                lines.append(
                    f"- **{_md_text(clip.get('language_code', ''))}** · "
                    f"speaker {_md_code(clip.get('speaker') or 'default')} · "
                    f"clip {_md_code(clip['id'])}"
                )
                lines.append(f"  - Text: {_md_code(clip.get('text', ''))}")
                if f.get("note"):
                    lines.append(f"  - Heard: {_md_text(f['note'])}")
                lines.append("  - Repro:")
                lines.append("")
                lines.append("    ````bash")
                for ln in _curl(clip).splitlines():
                    lines.append("    " + ln)
                lines.append("    ````")
            lines.append("")

    lines.append(_atlas_section(workspace_id))

    lines.append("## Saaras round-trip checks")
    lines.append("")
    if roundtrips:
        for result in roundtrips:
            match_pct = round(float(result.get("match") or 0) * 100)
            transcript = _md_text(result.get("transcript") or "") or "(no transcript)"
            lines.append(
                f"- Clip {_md_code(result.get('clip_id', ''))} · match {match_pct}% · "
                f"heard: {transcript}"
            )
            missing = result.get("missing") or []
            if isinstance(missing, list) and missing:
                lines.append(f"  - Missing: {', '.join(_md_text(w) for w in missing)}")
    else:
        lines.append("_No round-trip checks yet._")
    lines.append("")

    lines.append("## Clips rendered")
    lines.append("")
    if clips:
        lines.append("| Clip | Language | Speaker | Chars | Text |")
        lines.append("| --- | --- | --- | ---: | --- |")
        for c in clips[-100:]:
            text = _md_text(c.get("text", ""))
            lines.append(
                f"| {_md_text(c.get('id', ''))} | {_md_text(c.get('language_code', ''))} | "
                f"{_md_text(c.get('speaker') or 'default')} | {int(c.get('chars') or 0)} | {text} |"
            )
    else:
        lines.append("_Nothing rendered yet._")
    lines.append("")
    return "\n".join(lines)


def write_feedback(workspace_id: str, out_path: Path | None = None) -> str:
    md = build_markdown(workspace_id)
    target = Path(out_path) if out_path else BASE / "FEEDBACK.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(md, encoding="utf-8")
    return md


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a local feedback report for one workspace.")
    parser.add_argument("--workspace-id", required=True, help="Workspace ID shown in the signed-in studio")
    parser.add_argument("--out", default="", help="Optional output markdown file path (default: FEEDBACK.md)")
    args = parser.parse_args()
    store.DATA_DIR = BASE / "data"
    store.CLIPS = store.DATA_DIR / "clips.jsonl"
    store.FLAGS = store.DATA_DIR / "flags.jsonl"
    store.VOTES = store.DATA_DIR / "atlas_votes.jsonl"
    store.FEEDBACK = store.DATA_DIR / "feedback.jsonl"
    target = Path(args.out) if args.out else BASE / "FEEDBACK.md"
    try:
        write_feedback(args.workspace_id, target)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Generated local report: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
