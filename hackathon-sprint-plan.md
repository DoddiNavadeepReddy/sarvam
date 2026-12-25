# Sarvam Year-End Hackathon — every step, every point

Dec 25 – 30, 2026. Build days: 25, 26, 27, 28, 29. Everything closes at 12:00 AM IST on 30 Dec.
Leaderboard = 10% of the score. Judges review = 90%. The list below is built from the points
table on the hackathon page (25 Dec, 3:26 pm).

---

## 0. First: the team size rule

- **A team is up to 4 people, including you.** Every teammate must have registered on Luma
  before registration closed. Only the teammates you name in the final submission count.
- So "unlimited members" cannot all be on one team. Two ways to use extra people:
  1. **4 on the main team** (roles below), and the rest help informally — they cannot be named
     in the submission, so do not promise them a share of the reward.
  2. **Extra people form their own teams** (solo or up to 4) and submit their own project on
     another track — e.g. a second team takes the same idea into Open Initiative, or builds a
     different track. Each track has its own winner, so this multiplies your chances.
- Pick **one main track at submission: Beta Testers.**

---

## 1. Points map — what is on the table

| Item | Points | How it is earned | Owner | Done by | Proof |
| --- | ---: | --- | --- | --- | --- |
| Progress: Started | 10 | Public repo exists and the code calls at least one Sarvam API | P1 | Day 1 | repo link in the update form |
| Progress: Building | 30 | Core feature works — live link does its main job, or a demo clip shows it | P2 | Day 2–3 | live link + demo video |
| Progress: Shipped | 50 | Final submission in: README with setup steps + a working link or demo video | P1 | Day 5 | submission form |
| Build with Sarvam | 10 × 3, then 5 each | Each Sarvam product a feature in your code really uses. Our app uses **4**: Sarvam 105B, Bulbul, Saaras, Mayura → **35** | P1 | Day 3 | code in the public repo |
| Build streak | 5/day + 15 bonus | Commit to the repo on all 5 days → 25 + 15 = **40** | P1 | every day | commit history |
| Project score | up to 50 | 5 questions × 10: does it work · Sarvam depth · usefulness · originality · polish | all | Day 5 | judges' review |
| Indian languages | 2 each, max 10 → **20** | Each Indian language that works in the app. Our language picker has 11 | P2 | Day 3 | try each language, screenshot |
| Live link | 10 | A link anyone can open and use | P2 | Day 4 | the URL |
| Demo video | 10 (+5 README) | A video of the project working; a README with clear setup steps adds 5 | P4 | Day 4 | video link |
| Share | 4 per post, 5/day → **20/day, 100 total** | Social post about your build, tagged, then added with the "Add a social post" form | P4 | every day | post links on the wall |
| Product feedback | 10 | Fill the Sarvam product feedback form with your registered email (tally.so/r/EqK2bo) | P3 | Day 4 | the form |

**Ceiling with this repo: about 330 points.** Adding one more Sarvam product to the code adds 5.

### Optional +5 per product (if a teammate has spare time)

| Product | A real, small use in this project |
| --- | --- |
| Sarvam Prism | Score which of two candidate taggings sounds better (a decision, not a chat) |
| Dictate | Turn a long voice note from a tester into clean text for `FEEDBACK.md` |
| Document AI | Upload a PDF page → extract text → read it aloud in the studio |
| Token Factory | Offer one open-weight model as a second script-splitter and compare |

---

## 2. Roles for a 4-person team

| Role | Person | Owns |
| --- | --- | --- |
| P1 — Builder / repo | you | repo, backend (`app.py`, `sarvam_client.py`), commits every day, submission form |
| P2 — UI + deploy | teammate 2 | `static/` pages, deploy (Hugging Face Spaces / Render / Vercel), the live link |
| P3 — Tester | teammate 3 | runs the Tag Atlas, listens, flags clips, writes `FEEDBACK.md`, fills the feedback form |
| P4 — Demo + social | teammate 4 | demo video, README polish, 5 social posts a day, leaderboard update forms |

One person owns each job; no two people edit the same file at the same time (merge conflicts
cost a day).

---

## 3. Every step, day by day

### Day 0 — today, 25 Dec (do all of these now)

- [ ] Search the leaderboard with your Luma email and confirm your name is there.
- [ ] Open the beta access email. Write down: model id, tag tokens, character limit, voice ids.
- [ ] Create the Indus API key → `.env` (never commit it).
- [ ] Create the public GitHub repo, push `voiceover-studio`, commit.
- [ ] Run the app once locally: `uvicorn app:app --reload` → make one real TTS call.
- [ ] Send **update #1** on the leaderboard form: repo link + product = Bulbul. → Started, 10 pts.
- [ ] Post 1 on X/LinkedIn with @SarvamAI, @SarvamForDevs, #SarvamYearEndHackathon → add it on the form.
- [ ] Tell the team: 4 named people max; who does what.

### Day 1 — 26 Dec: the core works

- [ ] P1: script → 105B beats → Bulbul audio, end to end, in 2 languages.
- [ ] P2: deploy a first live link (even if rough).
- [ ] P3: run `python atlas.py` (11 languages × tags), start voting on `/atlas`.
- [ ] P4: record a 30-second screen capture of it working (rough is fine — it is not the final video).
- [ ] Commit. Send **update #2**: live link + products 105B, Bulbul. → Building, 30 pts.
- [ ] 5 social posts (see §4), each added on the form.

### Day 2 — 27 Dec: the tester part

- [ ] P3: 40 clips across 11 languages, all tags; flag every problem; write `FEEDBACK.md`.
- [ ] P1: add Saaras round-trip ("Check with Saaras") and Mayura translate — 4 products total.
- [ ] P2: language picker works in all 10+ Indian languages; test each one.
- [ ] P4: README setup steps written and tested on a clean machine.
- [ ] Commit. Update #3: mention 4 Sarvam products. 5 social posts.

### Day 3 — 28 Dec: proof

- [ ] P4: record the final 60–90 second demo video: script → beats → audio → flag → report.
- [ ] P2: live link stable, no key errors on a fresh browser.
- [ ] P3: fill the product feedback form (tally.so/r/EqK2bo) with your registered email → 10 pts.
- [ ] P1: `FEEDBACK.md` committed; README links to it.
- [ ] Commit. Update #4. 5 social posts.

### Day 4 — 29 Dec: submission (last full day)

- [ ] P1: final commit; check the README has: what it does, products used, setup steps, demo link, live link.
- [ ] P1: fill the **final submission form** (shared on Discord) — name all teammates, track = Beta Testers.
- [ ] P2: open the live link on a phone and confirm it works.
- [ ] P4: last 5 social posts.
- [ ] Before 12:00 AM IST: everything submitted. Do not leave it to the last hour — review takes ~3 hours.

---

## 4. 25 social posts (5 a day, 4 pts each)

Every post: tag @SarvamAI and @SarvamForDevs, add #SarvamYearEndHackathon, then add the link
with the "Add a social post" form. Same idea can be a short X post and a longer LinkedIn post.

| Day | 5 post ideas |
| --- | --- |
| 25 | 1. "I'm building for the Sarvam Year-End Hackathon, Beta Testers track." 2. "Got early access to the new Sarvam voice model — here's the first clip." 3. "My plan for 5 days: a voiceover studio + a bug report from real use." 4. A screenshot of the empty studio. 5. "Trying to break the beta voice — ask me anything." |
| 26 | 1. First working script→audio clip. 2. "Beat 1 of 4: 105B split my script into tagged beats." 3. A screenshot of the studio. 4. "Live link is up (rough)." 5. "What should I test next: numbers, code-mix, or tags?" |
| 27 | 1. First real bug found, with the clip. 2. "Tag X was ignored in Tamil but worked in Hindi." 3. "Round-trip check: Saaras heard back 85% of the words." 4. A screenshot of `FEEDBACK.md`. 5. "4 Sarvam products in one flow." |
| 28 | 1. The demo video. 2. "Translate a script, get a voiceover in 11 languages." 3. "Filled the product feedback form — 6 bugs + 3 ideas." 4. A screenshot of the Tag Atlas. 5. "Thank you @SarvamAI for the early access." |
| 29 | 1. "Final submission is in." 2. A summary of the bug list. 3. "What I would build next with this model." 4. A thank-you to the community. 5. Link to the repo + live link + video. |

---

## 5. What to write in the product feedback form

Five short blocks, each with a repro:

1. **What I tested** — model id, the 11 languages, the tags, 40+ clips.
2. **Bugs** — one line each: what happened, language, the exact text, the cURL, what you heard.
3. **What worked well** — the tags that worked, the voices you liked.
4. **Limits I hit** — character limit, latency, anything that blocked a beat.
5. **Ideas** — the 3 changes that would help a voiceover studio most.

---

## 6. Submission checklist (paste this into the repo as `SUBMISSION.md`)

- [ ] Public GitHub repo, last commit on 29 Dec
- [ ] README: what it does · Sarvam products used · setup steps · live link · demo video
- [ ] Live link working on a phone
- [ ] Demo video (60–90 s)
- [ ] `FEEDBACK.md` with flags + round-trip results + atlas votes
- [ ] Teammates named (max 4, all registered on Luma)
- [ ] Track chosen: Beta Testers
- [ ] Final submission form filled before 12:00 AM IST on 30 Dec
