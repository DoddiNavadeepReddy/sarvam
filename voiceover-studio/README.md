# Voiceover Studio — Sarvam Year-End Hackathon, Beta Testers track

Paste a script, get an expressive voiceover in 11 Indian languages, and flag any line that sounds wrong.
Every flag becomes a reproducible bug report for the Bulbul beta model.

**Why it exists:** the Beta Testers track hands you the newest voice model. A tester's job is two things
at once — make something a user wants, and find what breaks. This app does both in one flow: the
"Flag this line" button saves the exact request, the audio, and what the listener heard, and
`FEEDBACK.md` turns those flags into bug tickets with a copy-paste cURL for each.

## What it does

1. **Script → beats.** Sarvam 105B splits your script into short beats (under the beta model's
   character limit) and places an emotion/sound tag where it fits.
2. **Beats → speech.** Each beat is rendered with the beta TTS model. Audio is cached on disk by
   text + language + voice, so replaying costs 0 credits.
3. **Listen and flag.** Every clip has a "Flag this line" button: pick the problem
   (tag ignored, tag leaked, wrong number, wrong stress, cut off, wrong pronunciation, other),
   write what you heard, save.
4. **Report.** `FEEDBACK.md` groups the flags by issue, with the clip text, language, voice and a
   cURL that reproduces it.
5. **Tag Atlas** (`/atlas`, built by `python atlas.py`): one neutral sentence per language with
   every tag, so a listener can vote "heard it / ignored / leaked". Its counts go into the same report.

## Sarvam products used

| Step | Product |
| --- | --- |
| Split and tag the script | Sarvam 105B (`POST /v2/chat/completions`, model `sarvam-105b`) |
| Speak the beats | Bulbul beta TTS (`POST /text-to-speech`, model from `SARVAM_TTS_MODEL`) |
| Speech to text (optional, for round-trip checks) | Saaras v4 |

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # then put your Indus API key in .env
.venv/bin/uvicorn app:app --reload --port 8000
# open http://127.0.0.1:8000
```

Optional Tag Atlas:

```bash
.venv/bin/python atlas.py     # renders one clip per language × tag into atlas.json
# then open http://127.0.0.1:8000/atlas and vote
```

Tests (no key, no network):

```bash
.venv/bin/pip install pytest
.venv/bin/pytest -q
```

## Settings (`.env`)

| Variable | Meaning |
| --- | --- |
| `SARVAM_API_KEY` | Indus API key. Never commit it. |
| `SARVAM_TTS_MODEL` | The beta model id from your access email (default `latest-tts-model`) |
| `SARVAM_TTS_MAX_CHARS` | Character limit per call (default 500) |
| `SARVAM_TAGS` | The tag tokens, comma separated, e.g. `[LAUGH],[SIGH]` |
| `SARVAM_SPEAKER` | Default voice; empty = the API's default |
| `SARVAM_LLM_MODEL` | Default `sarvam-105b` |

The tag tokens and the model id default to the values seen in public posts about the beta.
**Check them against your access email and fix `.env` if they differ.**

## Files

```
app.py             FastAPI routes: /api/plan, /api/render, /api/flag, /api/report, /api/atlas
sarvam_client.py   Sarvam calls, beat splitting, disk cache
store.py           JSONL store: clips, flags, atlas votes
report.py          builds FEEDBACK.md
atlas.py           renders the Tag Atlas clips
static/index.html  the studio page
static/atlas.html  the listening lab
tests/test_app.py  offline tests
```

## Credit notes

- One TTS call per beat; every repeat of the same beat is served from the disk cache.
- A full Tag Atlas sweep is `languages × tags` calls (11 × 5 = 55 by default).
- The 105B call is one request per script.
