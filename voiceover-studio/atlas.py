"""Tag Atlas — render one neutral sentence per language with every beta tag,
so a listener can say whether the tag was heard, ignored or leaked.

    python atlas.py

Writes atlas.json. Then open http://127.0.0.1:8000/atlas and vote.
Credits: one call per (language, tag) pair, cached on disk.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import sarvam_client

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


def main() -> int:
    if not sarvam_client.TAGS:
        print("SARVAM_TAGS is empty. Set it in .env to the tags from your beta access email.")
        return 1

    entries = []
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
                "id": f"{lang}-{tag.strip('[]<>').lower()}",
                "language_code": lang,
                "tag": tag,
                "text": text,
                "audio_file": f"/media/{path.name}",
                "from_cache": cached,
            })
            print(f"ok  {lang:6} {tag:10} {'(cached)' if cached else ''}")

    Path("atlas.json").write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nWrote atlas.json with {len(entries)} entries. Open /atlas and vote.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
