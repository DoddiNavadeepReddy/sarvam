# Sarvam Year-End Hackathon — Beta Testers Track Playbook

Dates: 25–30 Dec 2026. Build days are 25–29 Dec; everything closes at 12:00 AM IST on 30 Dec.
Solo or team of up to 4. Every project needs a public GitHub repo and at least one Sarvam product.
Credits: 1,000 per participant. API key: create it on Indus (indus.sarvam.ai).

---

## 1. What the Beta Testers track actually is

- It is the "early access" track: Sarvam emails you access to **Sarvam's latest TTS model**, the expressive
  text-to-speech model (the one that can laugh, sigh, whisper and stress a word).
- It has its own winner and its own mystery reward. You pick ONE main track at submission.
- 90% of the final score is a judge review of the submission. The leaderboard is 10%.

Per another participant's repo (GuptaAman777/sarvam-bossbench), the beta model is called
`latest-tts-model` and has: 12 emotion/sound tags, a ~500-character limit per call, ~20 voices and
11 languages, on REST and an HTTP `/text-to-speech/stream` endpoint. **Confirm these from your
access email** before you code against them.

---

## 2. What "being a tester" means for the judges

A tester's project is judged on three things. Hit all three:

1. **You found real bugs / real limits** in the beta model, with a reproducible request for each
   (curl or a tiny script + the audio file + what you heard).
2. **You turned the findings into something a user can use** — an app, a studio, a reader — not
   just a report. Judges want to see the model being useful.
3. **You fed the findings back to Sarvam** — the hackathon has a product-feedback form that also
   earns leaderboard points, and your report should live in the public repo as `FEEDBACK.md`.

---

## 3. Already taken — do not rebuild this

- **BossBench** (GuptaAman777/sarvam-bossbench): an adversarial QA harness + blind A/B + DSP
  analyser for `latest-tts-model`. It already covers: code-mix stress, number/OTP stress, all 12
  tags, a TTS→STT→TTS drift loop, boundary tests, a bug-ticket generator.
- **Actions Nurse Voice** (mangeshraut712/actions-nurse-voice): reads CI failures aloud in
  Marathi/Hindi/English, Beta Testers track.

If you build a testing tool, pick a corner these two do not cover: **per-language tag
reliability**, **voice-agent (Samvaad) call testing**, or **a user-facing product**.

---

## 4. Ideas (pick one)

| # | Idea | Who it helps | What you ship in 5 days | Sarvam products |
|---|------|--------------|--------------------------|-----------------|
| A | **Voiceover studio with a "flag this line" button** | Small creators, teachers, shop owners making reels/announcements in Indian languages | Paste a script → split into ≤500-char beats → auto-add emotion/sound tags → render audio → download MP3. Every clip has a "sounds wrong" button that saves the exact request + audio + the user's note | Sarvam's latest TTS model, Sarvam 105B, Saaras v4 |
| B | **Tag Atlas — a public listening lab for Sarvam's latest TTS model** | Sarvam's speech team, and any developer choosing a voice/tag | One page: 12 tags × 11 languages × a few voices, each a one-line clip, with a thumbs-up/down + "tag leaked / ignored / misfired" vote. Output: a per-language reliability report + reproducible bug list | Sarvam's latest TTS model, Sarvam 105B, Sarvam Prism (as judge) |
| C | **Kahani — bedtime stories that are actually performed** | Parents and kids; anyone who wants a story in their own language | Parent types one line of plot → 105B writes a 3-minute story with `[whisper]` `[laugh]` tags → Sarvam's latest TTS model narrates → child answers by voice (Saaras) to continue the story | Sarvam's latest TTS model, Saaras v4, Sarvam 105B |
| D | **Padho — exam papers and chapters read aloud with emphasis** | Low-vision and low-literacy students; parents who cannot read English textbooks | Upload a PDF page → Document AI extracts text → 105B simplifies + marks key words → Sarvam's latest TTS model reads it aloud with stress on the key term, in the student's language | Sarvam Vision (Document AI), Sarvam 105B, Sarvam's latest TTS model |
| E | **Call-test harness for Voice Agents** | Teams shipping Samvaad voice agents; Sarvam's own QA | A scripted "difficult caller" bot: 20 tricky utterances (code-mixed, numbers, interruptions) → drives the agent → scores whether it handled each → a pass/fail report per agent | Saaras v4, Sarvam's latest TTS model, Voice Agents, Sarvam 105B |

### My pick: A, with B's report as the second half

A is the strongest because it scores on every axis at once:
- it is a real product a creator can use on day 1 (judges see a live link and a demo video),
- it makes the beta model's new tags the reason the product exists,
- the "flag this line" button collects the bug evidence Sarvam actually wants, in a structured form,
- and it uses 3 Sarvam products, which also earns more leaderboard points.

Build B's report only if you have spare time on day 4–5 — the same 30–50 clips you generate for
A become the data for B.

If you have only ~1 day, build **B alone**: a single HTML page plus a `FEEDBACK.md`. It is small,
honest and exactly what a beta tester is for.

---

## 5. Five-day plan (Idea A)

**Day 1 (25 Dec) — access + one call working**
- Find the beta access email; note the exact model id, allowed tags, char limit, voice list.
- Create the Indus API key. Make ONE `/text-to-speech` call with a tag and listen to it.
- Create the public GitHub repo, a README with the one-line pitch, and commit.
- Send your first leaderboard update + 1 social post (tag @SarvamAI, @SarvamForDevs,
  #SarvamYearEndHackathon).

**Day 2 (26 Dec) — the pipeline**
- Script in → 105B rewrites it into tagged, ≤500-char beats (JSON out).
- Beats → Sarvam's latest TTS model → audio files, cached on disk by text hash so replays cost 0 credits.
- Minimal UI: textarea, "Generate", audio players, download.

**Day 3 (27 Dec) — the tester part**
- Add the "Flag this line" button: stores request JSON, audio, a note, and the user's language.
- Generate ~40 clips across 11 languages and all tags; listen; log what breaks
  (tag ignored, tag leaked into speech, wrong number reading, wrong stress, cut off at the end).
- Write `FEEDBACK.md`: one line per bug with a repro command.

**Day 4 (28 Dec) — polish + proof**
- Deploy a live link (Hugging Face Spaces / Vercel / Render — whatever you can do free).
- Record a 60–90 second demo video: script → tagged beats → audio → flag a bad line → report.
- Fill the hackathon product-feedback form.

**Day 5 (29 Dec) — submission + points**
- README: what it does, the Sarvam products used, how to run, the bug list, credits spent.
- Send leaderboard updates for every milestone; add social posts (max 5/day, 4 pts each).
- Submit before 12:00 AM IST on 30 Dec.

---

## 6. Leaderboard checklist (free points, no maximum)

- [ ] Public GitHub repo, **commit every day** of the hackathon (streak points)
- [ ] Use **more than one** Sarvam product (each one your public code uses counts)
- [ ] Support **Indian languages** in the UI (counts separately)
- [ ] A **live link**
- [ ] A **demo video**
- [ ] A proper **README**
- [ ] **Social posts** — up to 5 per day, 4 points each, tag @SarvamAI and @SarvamForDevs,
      then add the link on the hackathon wall
- [ ] **Progress updates** via the leaderboard form (use the Luma email you registered with)
- [ ] The **product feedback form** (this is also your tester deliverable)
- [ ] Help in Discord #community-corner

---

## 7. First 60 minutes, in order

1. Open the beta access email and write down the model id + tags + limits.
2. Create an Indus API key; put it in `.env`, never in the repo.
3. Make one tagged TTS call and listen.
4. `git init` a public repo, push a README that says what you are building in one sentence.
5. Post on X/LinkedIn with the three hashtags; send your first leaderboard update.
6. Start day 2's script.
