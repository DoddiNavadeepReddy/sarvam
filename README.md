# Andhera and Voiceover Studio

Turn a script into Indian-language voiceover, review every line, and flag anything that sounds wrong. The repo also includes **Andhera**, a choose-what-happens audio mystery.

Built for the Sarvam Year-End Hackathon 2026, Beta Testers track.

## Features

- Split a script into short, tagged lines and generate voice for each one
- Load a script from a `.txt` or PDF file, or dictate it from a WAV file
- Check a clip by converting it back to text
- Download audio and flag problem lines
- Translate text across 22 Indian languages and English
- Sign in, share a workspace and send feedback
- Tag Atlas to compare how tags sound
- Andhera: a story in English, Hindi and Telugu with three endings

Voice generation covers Bengali, Gujarati, Hindi, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu and English. Other languages are text only.

## Sarvam products in the code

Sarvam 105B, Token Factory, Bulbul (latest TTS model), Saaras, Dictate, Sarvam Translate, Document AI and Sarvam Prism.

## Project status

The offline tests pass. Live testing of the newer features is paused while API credits are unavailable.

## Run the studio (Windows)

```powershell
cd voiceover-studio
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # first time only
notepad .env                  # add your key, model and voice
python -m uvicorn app:app --port 8000
```

Open http://localhost:8000.

## Run Andhera

From the main folder:

```powershell
python -m pip install sarvamai
Copy-Item .env.example .env   # first time only
notepad .env
python game.py
```

## Tests

```powershell
cd voiceover-studio
python -m pip install pytest
python -m pytest -q
```

## Safety

- Keep API keys in `.env`. Never commit it.
- The sign-in has no rate limiting or email verification. Use it locally, not as a public service.
