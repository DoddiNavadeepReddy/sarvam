import os
from sarvamai import SarvamAI
from sarvamai.play import save

with open(".env", encoding="utf-8-sig") as f:
    for line in f:
        name, _, value = line.strip().partition("=")
        if name in ("SARVAM_API_KEY", "SARVAM_TTS_MODEL") and value:
            os.environ[name] = value

client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], timeout=90)

lines = [
    ("boy.wav", "shubh_en_narration",
     "Hi, I'm Navadeep, and I'm a beta tester. <happy>Sarvam gave me early access to its latest voice model!"),
    ("girl.wav", "neha_en_latenight",
     "<confused>But your first command did not work. What did you do next?"),
]

for filename, voice, text in lines:
    try:
        response = client.text_to_speech.convert(
            text=text,
            language_code="en-IN",
            model=os.environ["SARVAM_TTS_MODEL"],
            speaker=voice,
        )
        save(response, filename)
        print("Saved", filename)
    except Exception as e:
        print(f"Request failed: {e}")