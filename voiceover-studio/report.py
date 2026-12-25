"""Builds FEEDBACK.md from what the tester flagged while using the studio."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import store

ATLAS = Path("atlas.json")
ATLAS_AUDIO = Path("media/atlas")


def _curl(clip: dict) -> str:
    body = {"text": clip["text"], "language_code": clip["language_code"], "model": clip["model"]}
    if clip.get("speaker"):
        body["speaker"] = clip["speaker"]
    payload = json.dumps(body, ensure_ascii=False)
    return (
        "curl -X POST https://api.sarvam.ai/text-to-speech \\\n"
        '  -H "api-subscription-key: $SARVAM_API_KEY" \\\n'
        '  -H "Content-Type: application/json" \\\n'
        f"  -d '{payload}' | jq -r '.audios[0]' | base64 --decode > repro.wav"
    )


def _atlas_section() -> str:
    if not ATLAS.exists():
        return ""
    entries = json.loads(ATLAS.read_text(encoding="utf-8"))
    votes = store.list_votes()
    by_entry: dict[str, Counter] = {}
    for v in votes:
        by_entry.setdefault(v["entry_id"], Counter())[v["verdict"]] += 1

    rows = []
    for e in entries:
        c = by_entry.get(e["id"], Counter())
        rows.append(
            "| {lang} | {tag} | {ok} | {ignored} | {leaked} |".format(
                lang=e["language_code"],
                tag=e["tag"],
                ok=c.get("ok", 0),
                ignored=c.get("ignored", 0),
                leaked=c.get("leaked", 0),
            )
        )
    return (
        "\n## Tag Atlas — votes per language and tag\n\n"
        "Verdicts are from the listening lab at `/atlas`. `ignored` means the tag was in the text and "
        "nothing happened; `leaked` means the sound was made but the word/tag also came out as speech.\n\n"
        "| Language | Tag | Heard it | Ignored | Leaked |\n| --- | --- | ---: | ---: | ---: |\n"
        + "\n".join(rows)
        + "\n"
    )


def build_markdown() -> str:
    clips = store.list_clips()
    flags = store.list_flags()
    by_id = {c["id"]: c for c in clips}

    lines: list[str] = []
    lines.append("# Bulbul beta — feedback from the Voiceover Studio")
    lines.append("")
    lines.append(f"Generated {time.strftime('%Y-%m-%d %H:%M')} from {len(clips)} rendered clips and {len(flags)} flagged clips.")
    lines.append("")
    lines.append("Model under test: `{model}` · beats per clip: at most {chars} characters".format(
        model=(clips[0]["model"] if clips else "unknown"), chars="the configured limit"))
    lines.append("")

    lines.append("## Flags by issue")
    lines.append("")
    if not flags:
        lines.append("_No flags yet. Render a clip and press \"Flag this line\" on anything that sounds wrong._")
    else:
        counts = Counter(f["issue"] for f in flags)
        lines.append("| Issue | Count |")
        lines.append("| --- | ---: |")
        for issue, n in counts.most_common():
            lines.append(f"| {issue} | {n} |")
        lines.append("")

        for issue, _ in counts.most_common():
            lines.append(f"### {issue}")
            lines.append("")
            for f in flags:
                if f["issue"] != issue:
                    continue
                clip = by_id.get(f["clip_id"])
                if not clip:
                    continue
                lines.append(f"- **{clip['language_code']}** · speaker `{clip.get('speaker') or 'default'}` · clip `{clip['id']}`")
                lines.append(f"  - Text: `{clip['text']}`")
                if f.get("note"):
                    lines.append(f"  - Heard: {f['note']}")
                lines.append("  - Repro:")
                lines.append("")
                lines.append("    ```bash")
                for ln in _curl(clip).splitlines():
                    lines.append("    " + ln)
                lines.append("    ```")
            lines.append("")

    lines.append(_atlas_section())

    lines.append("## Clips rendered")
    lines.append("")
    if clips:
        lines.append("| Clip | Language | Speaker | Chars | Text |")
        lines.append("| --- | --- | --- | ---: | --- |")
        for c in clips[-100:]:
            text = c["text"].replace("|", "\\|")
            lines.append(f"| {c['id']} | {c['language_code']} | {c.get('speaker') or 'default'} | {c['chars']} | {text} |")
    else:
        lines.append("_Nothing rendered yet._")
    lines.append("")
    return "\n".join(lines)


def write_feedback(path: str = "FEEDBACK.md") -> str:
    md = build_markdown()
    Path(path).write_text(md, encoding="utf-8")
    return md
