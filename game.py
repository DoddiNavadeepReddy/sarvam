"""Andhera: a choose-what-happens audio story, voiced with Sarvam text-to-speech."""
import hashlib
import os

from sarvamai import SarvamAI
from sarvamai.play import save

if os.path.exists(".env"):
    with open(".env", encoding="utf-8-sig") as f:
        for line in f:
            name, sep, value = line.strip().partition("=")
            if sep and value and not name.startswith("#"):
                os.environ[name] = value

STORY = {
    "en": {
        "start": "<whisper>It's midnight. You're testing a new voice on your computer. Suddenly it speaks on its own. Someone has locked your project, it says. You can open the old folder, or ask the voice who it is.",
        "a": "<fear>The folder opens. Inside is one file with your name on it. You didn't make it. [SIGH] You can play it, or delete it.",
        "b": "<confused>Who are you? The voice waits, then answers. I'm the first mistake you fixed. I remember every one.",
        "play": "<happy>It's your own voice! You recorded a message for yourself. It says, don't give up. [LAUGH]",
        "delete": "<sad>The file is gone. The computer goes quiet. You'll never know what it said.",
        "build": "<happy>Then let's build together, says the voice. And your project unlocks.",
    },
    "hi": {
        "start": "<whisper>आधी रात है। तुम अपने computer पर एक नई आवाज़ test कर रहे हो। अचानक वह अपने आप बोल पड़ती है। किसी ने तुम्हारा project lock कर दिया है, वह कहती है। पुराना folder खोलोगे, या आवाज़ से पूछोगे कि वह कौन है?",
        "a": "<fear>Folder खुलता है। अंदर एक ही file है, जिस पर तुम्हारा नाम लिखा है। वह तुमने नहीं बनाई। [SIGH] उसे चलाओगे, या delete करोगे?",
        "b": "<confused>तुम कौन हो? आवाज़ थोड़ा रुकती है, फिर कहती है। मैं तुम्हारी पहली गलती हूँ, जिसे तुमने ठीक किया था। मुझे हर एक याद है।",
        "play": "<happy>यह तो तुम्हारी ही आवाज़ है! तुमने अपने लिए एक message record किया था। वह कहती है, हार मत मानना। [LAUGH]",
        "delete": "<sad>File चली गई। Computer चुप हो गया। अब तुम कभी नहीं जान पाओगे कि उसमें क्या था।",
        "build": "<happy>तो चलो साथ मिलकर बनाते हैं, आवाज़ कहती है। और तुम्हारा project खुल जाता है।",
    },
    "te": {
        "start": "<whisper>అర్ధరాత్రి అయింది. నువ్వు నీ కంప్యూటర్‌లో ఒక కొత్త వాయిస్‌ని టెస్ట్ చేస్తున్నావు. ఉన్నట్టుండి అది తనంతట తానే మాట్లాడింది. ఎవరో నీ ప్రాజెక్ట్‌కి తాళం వేశారు, అంది. పాత ఫోల్డర్ తెరుస్తావా, లేక నువ్వెవరని ఆ గొంతుని అడుగుతావా?",
        "a": "<fear>ఫోల్డర్ తెరుచుకుంది. లోపల ఒకే ఒక ఫైల్, దాని మీద నీ పేరు. అది నువ్వు చేసింది కాదు. [SIGH] దాన్ని ప్లే చేస్తావా, డిలీట్ చేస్తావా?",
        "b": "<confused>నువ్వు ఎవరు? ఆ గొంతు కాసేపు ఆగి ఇలా అంది. నువ్వు సరిచేసిన మొదటి తప్పుని నేనే. ప్రతి ఒక్కటీ నాకు గుర్తుంది.",
        "play": "<happy>అది నీ గొంతే! నీ కోసం నువ్వే ఒక మెసేజ్ రికార్డ్ చేసుకున్నావు. వదిలేయొద్దు, అని అంటోంది. [LAUGH]",
        "delete": "<sad>ఫైల్ పోయింది. కంప్యూటర్ మూగబోయింది. అది ఏం చెప్పిందో నీకు ఇక ఎప్పటికీ తెలియదు.",
        "build": "<happy>అయితే కలిసి తయారు చేద్దాం, అంది ఆ గొంతు. నీ ప్రాజెక్ట్ అన్‌లాక్ అయింది.",
    },
}


def tell(lang, part):
    """Play a saved clip, or generate it first. Saved clips cost no credits."""
    version = hashlib.sha256(STORY[lang][part].encode("utf-8")).hexdigest()[:8]
    filename = f"{lang}_{part}_{version}.wav"
    if not os.path.exists(filename):
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], timeout=90)
        audio = client.text_to_speech.convert(
            text=STORY[lang][part],
            language_code=f"{lang}-IN",
            model=os.environ["SARVAM_TTS_MODEL"],
            speaker=os.environ[f"VOICE_{lang.upper()}"],
        )
        save(audio, filename)
    os.startfile(filename)  # Windows


def main():
    lang = input("Language (en / hi / te): ").strip().lower()
    if lang not in STORY:
        lang = "en"
    try:
        play_story(lang)
    except KeyError as e:
        print(f"Missing setting {e}. Add it to your .env file.")
    except Exception as e:
        print(f"Could not play the story: {e}")


def play_story(lang):
    tell(lang, "start")
    input("Press Enter when the voice ends: ")
    if input("1 = Open folder, 2 = Ask the voice: ") == "1":
        tell(lang, "a")
        tell(lang, "play" if input("1 = Play file, 2 = Delete file: ") == "1" else "delete")
    else:
        tell(lang, "b")
        input("Press Enter to continue: ")
        tell(lang, "build")


if __name__ == "__main__":
    main()
