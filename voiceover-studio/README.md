Voiceover Studio — Sarvam Year-End Hackathon, Beta Testers track
Paste a script, get text support for 22 Indian languages plus English, and flag any line that sounds wrong. Voice generation is available for Bengali, Gujarati, Hindi, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu, and English.

Why it exists: the Beta Testers track hands you the newest voice model. A tester's job is two things at once — make something a user wants, and find what breaks. Sign in for a private workspace or create a team workspace. Flags and feedback stay in that workspace; reports are generated locally for one selected workspace only.

What it does
Script → beats. Sarvam 105B splits supported scripts into short beats. Other languages use local text splitting. Translation uses Sarvam Translate in formal mode and supports all 22 Indian languages plus English.
Beats → speech. Each beat is rendered with the beta TTS model. Audio is cached on disk by text + language + voice, so replaying costs 0 credits.
Listen and flag. Every clip has a "Flag this line" button: pick the problem (tag ignored, tag leaked, wrong number, wrong stress, cut off, wrong pronunciation, other), write what you heard, save.
Round-trip check. "Check with Saaras" sends the clip back through speech-to-text and shows the share of words that survived, plus any word that vanished.
Report. Run `python report.py --workspace-id <id>` from this folder to generate `FEEDBACK.md` locally for one workspace. The active workspace ID is shown after signing in. The website does not expose saved scripts or flags through report endpoints.
Tag Atlas (/atlas, built by python atlas.py): one neutral sentence per language with every tag, so a listener can vote "heard it / ignored / leaked". Its counts go into the same report.
You can also skip typing: dictate a voice note (Dictate) or upload a PDF / photo (Document AI Parse) and the text lands in the script box. A Splitter picker switches the beat-splitting between Sarvam 105B and an open-weight model from Token Factory, and Ask Prism for a tag asks Sarvam Prism which tag fits a beat.

Sarvam products used

Step Product
Split and tag the script Sarvam 105B (POST /v1/chat/completions, model sarvam-105b)
Same split with an open-weight model (the "Splitter" picker) Token Factory (POST /v2/chat/completions, model glm5.3)
Pick the tag for a beat ("Ask Prism for a tag") Sarvam Prism (POST /v2/systemone, model sarvam-prism)
Speak the script instead of typing it Dictate (POST /speech-to-text, model saaras:v4)
Upload a PDF or photo to get the script Document AI Parse (POST /doc-ai/v1/job/parse, model sarvam-vision-v1)
Translate between supported languages Sarvam Translate (POST /translate, formal mode)
Speak the beats Bulbul beta TTS (POST /text-to-speech, model from SARVAM_TTS_MODEL)
Round-trip check ("Check with Saaras") Saaras v4 (POST /speech-to-text, model saaras:v4)
Run it
bash

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env # then put your Indus API key in .env
.venv/bin/uvicorn app:app --reload --port 8000

# open http://127.0.0.1:8000

Optional Tag Atlas:

bash

.venv/bin/python atlas.py # renders one clip per language × tag into atlas.json

# then open http://127.0.0.1:8000/atlas and vote

Tests (no key, no network):

bash

.venv/bin/pip install pytest
.venv/bin/pytest -q
Settings (.env)

Variable Meaning
SARVAM_API_KEY Indus API key. Never commit it.
SARVAM_TTS_MODEL The beta model id from your access email (default latest-tts-model)
SARVAM_TTS_MAX_CHARS Character limit per call (default 500)
SARVAM_TAGS The tag tokens, comma separated, e.g. [LAUGH],[SIGH]
SARVAM_SPEAKER Default voice; empty = the API's default
SARVAM_LLM_MODEL Default sarvam-105b
SARVAM_STT_MODEL Default saaras:v4
SARVAM_OPEN_MODEL Open-weight model for the Splitter picker, default glm5.3
The tag tokens and the model id default to the values seen in public posts about the beta. Check them against your access email and fix .env if they differ.

Files

app.py FastAPI routes: voiceover, account, workspace, feedback, and Tag Atlas APIs
sarvam_client.py Sarvam calls, beat splitting, disk cache
store.py JSONL store: clips, flags, atlas votes, and feedback by workspace
report.py generates a workspace-scoped FEEDBACK.md locally; it is not served by the website
atlas.py renders the Tag Atlas clips
static/index.html the studio page
static/atlas.html the listening lab
tests/test_app.py offline tests
auth.py local accounts and membership-checked workspaces; its SQLite database is in ignored data/
Credit notes
One TTS call per beat; every repeat of the same beat is served from the disk cache.
A full Tag Atlas sweep is languages × tags calls (11 × 5 = 55 by default).
The 105B call is one request per script.

### Song mode (/songs)

Search a song by name or a lyric line (LRCLIB), take its timed lyrics, translate them with Sarvam Translate
if needed, render each line with Bulbul, and play the lines in sync with a copy of the song you
already own. Timings come from LRCLIB; the song audio is never uploaded.
