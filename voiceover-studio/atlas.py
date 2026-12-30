"""Tag Atlas — render one neutral sentence per language with every beta tag,
so a listener can say whether the tag was heard, ignored or leaked.

    python atlas.py

Writes atlas.json. Then open http://127.0.0.1:8000/atlas and vote.
Credits: one call per (language, tag) pair, cached on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

import sarvam_client

ATLAS_FILE = Path(__file__).resolve().parent / "atlas.json"

SAMPLE = {
    "en-IN": "I finally finished the project I was stuck on.",
    "hi-IN": "मैंने आखिरकार अपना काम पूरा कर लिया।",
    "bn-IN": "আমি অবশেষে আমার কাজ শেষ করেছি।",
    "ta-IN": "நான் இறுதியாக என் வேலையை முடித்துவிட்டேன்.",
    "te-IN": "నేను చివరకు నా పనిని పూర్తి చేశాను.",
    "kn-IN": "ನಾನು ಕೊನೆಗೆ ನನ್ನ ಕೆಲಸವನ್ನು ಮುಗಿಸಿದೆ.",
    "ml-IN": "ഞാൻ ഒടുവിൽ എന്റെ ജോലി പൂർത്തിയാക്കി.",
    "mr-IN": "मी शेवटी माझे काम पूर्ण केले.",
    "gu-IN": "મેં છેવટે મારું કામ પૂરું કર્યું.",
    "pa-IN": "ਮੈਂ ਆਖ਼ਰਕਾਰ ਆਪਣਾ ਕੰਮ ਪੂਰਾ ਕਰ ਲਿਆ।",
    "od-IN": "ମୁଁ ଶେଷରେ ମୋ କାମ ସାରିଲି।",
}


def _entry_id(lang: str, tag: str, seen: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", tag.lower()).strip("-") or "tag"
    candidate = f"{lang}-{slug}"
    if candidate in seen:
        suffix = hashlib.sha1(tag.encode("utf-8")).hexdigest()[:4]
        candidate = f"{candidate}-{suffix}"
        while candidate in seen:
            candidate += "x"
    seen.add(candidate)
    return candidate


def main() -> int:
    if not sarvam_client.TAGS:
        print("SARVAM_TAGS is empty. Set it in .env to the tags from your beta access email.")
        return 1

    entries = []
    seen_ids: set[str] = set()
    for lang, sentence in SAMPLE.items():
        for tag in sarvam_client.TAGS:
            text = f"{tag} {sentence}"
            if len(text) > sarvam_client.MAX_CHARS:
                print(f"skip {lang} {tag}: over the character limit")
                continue
            try:
                path, cached = sarvam_client.synthesize(text, lang, os.getenv("SARVAM_SPEAKER", ""))
            except sarvam_client.SarvamError as e:
                print(f"FAILED {lang} {tag}: {e}")
                continue
            entries.append({
                "id": _entry_id(lang, tag, seen_ids),
                "language_code": lang,
                "tag": tag,
                "text": text,
                "audio_file": f"/media/{path.name}",
                "from_cache": cached,
            })
            print(f"ok  {lang:6} {tag:10} {'(cached)' if cached else ''}")

    if not entries:
        print("No atlas entries were generated; leaving any existing atlas.json untouched.")
        return 1

    ATLAS_FILE.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nWrote {ATLAS_FILE} with {len(entries)} entries. Open /atlas and vote.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
