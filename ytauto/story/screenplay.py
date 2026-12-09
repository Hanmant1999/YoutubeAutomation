"""Story text -> screenplay JSON (characters, locations, parts -> scenes -> beats) via Gemini.

The screenplay is the single source of truth for everything later: who appears, where,
who speaks which line with what emotion. Rendering follows it exactly, so characters
"act" only as the story says.
"""
import json
import re
from pathlib import Path

from ytauto.story.gemini import generate_json

LANGUAGES = {
    "Hindi": {
        "code": "hi", "voices": {"male": "hi-IN-MadhurNeural", "female": "hi-IN-SwaraNeural"},
        "write": "Hindi in Devanagari script (simple everyday spoken Hindi, not formal/shuddh).",
        "words_per_part": "110-130", "part": "भाग {n}/{N}", "next": "अगला भाग {n} देखें",
        "end": "समाप्त", "hl": "hi",
    },
    "Hinglish": {
        "code": "hi", "voices": {"male": "hi-IN-MadhurNeural", "female": "hi-IN-SwaraNeural"},
        "write": ("Hinglish: Hindi sentences in Devanagari script, with common English words kept in "
                  "Latin script (e.g. 'उसने phone उठाया और बोला, sorry yaar'). Never write Hindi words in "
                  "Latin script, the voice engine reads Devanagari for Hindi."),
        "words_per_part": "110-130", "part": "Part {n}/{N}", "next": "Part {n} dekhiye",
        "end": "The End", "hl": "hi",
    },
    "English": {
        "code": "en", "voices": {"male": "en-IN-PrabhatNeural", "female": "en-IN-NeerjaNeural"},
        "write": "Simple, vivid spoken English (Indian audience).",
        "words_per_part": "120-140", "part": "Part {n}/{N}", "next": "Watch Part {n} next",
        "end": "The End", "hl": "en",
    },
    "Marathi": {
        "code": "mr", "voices": {"male": "mr-IN-ManoharNeural", "female": "mr-IN-AarohiNeural"},
        "write": "Marathi in Devanagari script (simple everyday spoken Marathi).",
        "words_per_part": "95-115", "part": "भाग {n}/{N}", "next": "पुढचा भाग {n} पहा",
        "end": "समाप्त", "hl": "mr",
    },
}

STYLES = {
    "2D cartoon": ("2D cartoon illustration, flat vibrant colors, clean bold outlines, storybook style, "
                   "simple shading"),
    "Anime": "anime style illustration, cel shading, clean lineart, expressive, high quality",
    "Semi-realistic": ("semi-realistic digital painting, cinematic lighting, painterly, detailed, "
                       "natural proportions"),
    "3D animated": "3D animated movie style render, soft global illumination, cute stylized proportions",
}

EMOTIONS = ["neutral", "happy", "sad", "angry", "shock", "fear", "tense", "funny"]
MOODS = ["mystery", "emotional", "happy", "tense", "adventure", "horror", "funny", "inspiring"]

PROMPT = """You are a screenwriter for a vertical-video YouTube Shorts story series. Convert the STORY
below into a serialized screenplay that a simple animation engine can play: illustrated character
cut-outs standing on illustrated backgrounds, each line voiced, with captions.

LANGUAGE for everything spoken and shown: {language}. Writing rules: {write}
Visual descriptions ("look" fields) must always be in English.

GOALS (viewers must watch every part to the end and want the next one):
- Split into {parts_rule}. Each part is one Short of about 45-55 seconds, i.e. {words} spoken words
  per part in total (count all beats). Never exceed this.
- Beat 1 of every part is a HOOK: one gripping line (a question, danger, secret or shocking fact),
  never a greeting, never "this is the story of".
- Parts 2+ start right after the hook with a 1-sentence recap by the narrator.
- Every part except the last ends on a cliffhanger line (unresolved question or danger).
  The last part ends with a satisfying payoff and, if natural, a one-line lesson.
- Prefer dialogue between characters over narration (at least half the beats should be dialogue).
  Short punchy sentences, max ~18 words per beat. Show emotion through the lines.
- Keep the story's events, logic and characters faithful, but tell it in fresh words of your own
  (original retelling with added drama and dialogue). Do not use copyrighted characters, brand names
  or real celebrities. Make it feel like a real, grounded story.

CHARACTERS: list every character who appears or speaks (max 6; merge minor ones into "narrator").
Each needs a precise, fixed English "look" used to draw them identically in every scene: age,
build, skin tone, face, hair, facial hair, exact clothing with colors, one distinctive accessory.
No text, no background in the look. Animals are allowed as characters (describe them likewise).

LOCATIONS: max 8. English "look" = an empty establishing shot of the place (no people), time of
day and lighting, matching the story's era and region.

Return ONLY JSON with exactly this shape:
{{
  "series_title": "catchy title in the target language (max 40 chars)",
  "series_title_en": "same title in English",
  "genre": "e.g. thriller / folk tale / romance / horror / moral story / comedy",
  "mood": one of {moods},
  "characters": [{{"id": "c1", "name": "name in target language", "gender": "male|female",
                  "age": "child|young|adult|old", "look": "English visual description"}}],
  "locations": [{{"id": "l1", "name": "short English name", "look": "English visual description"}}],
  "parts": [{{
     "part": 1,
     "mood": one of {moods},
     "hook_text": "on-screen hook, max 6 words, target language",
     "scenes": [{{
        "location": "l1",
        "characters": ["c1", "c2"],
        "beats": [{{"speaker": "narrator or a character id", "text": "spoken line",
                    "emotion": one of {emotions}, "camera": "wide|close"}}]
     }}],
     "cta": "short spoken line asking viewers to follow and watch the next part (last part: follow for more stories)"
  }}],
  "seed_queries": ["5 short phrases people type into YouTube search to find stories like this, in the
                    target language AND in romanized form, e.g. 'hindi kahani', 'moral story'"]
}}
Rules: max 3 characters per scene; 2-4 scenes per part; "camera": "close" when a character says
something emotional or important; every speaker id must be listed in that scene's "characters".

STORY:
\"\"\"
{story}
\"\"\"
"""


def parts_rule(parts: str) -> str:
    if str(parts).isdigit():
        return f"exactly {int(parts)} parts"
    return ("as many parts as the story naturally needs (usually 3-8; short stories can be 1-2, "
            "long ones up to 15). Do not pad and do not rush")


def make_screenplay(story: str, language: str, parts: str = "auto") -> dict:
    lang = LANGUAGES[language]
    prompt = PROMPT.format(language=language, write=lang["write"], parts_rule=parts_rule(parts),
                           words=lang["words_per_part"], moods=" | ".join(MOODS),
                           emotions=" | ".join(EMOTIONS), story=story.strip())
    return normalize(generate_json(prompt))


def _id(s) -> str:
    return re.sub(r"[^a-z0-9_]", "", str(s).lower()) or "x"


def normalize(sp: dict) -> dict:
    """Repair the small mistakes LLMs make so rendering never crashes."""
    chars = []
    for i, c in enumerate(sp.get("characters") or []):
        chars.append({
            "id": _id(c.get("id") or f"c{i + 1}"),
            "name": str(c.get("name") or f"Character {i + 1}"),
            "gender": "female" if str(c.get("gender", "")).lower().startswith("f") else "male",
            "age": c.get("age") if c.get("age") in ("child", "young", "adult", "old") else "adult",
            "look": str(c.get("look") or c.get("name") or "a person"),
        })
    sp["characters"] = chars[:6]
    char_ids = {c["id"] for c in sp["characters"]}

    locs = [{"id": _id(l.get("id") or f"l{i + 1}"), "name": str(l.get("name") or f"place {i + 1}"),
             "look": str(l.get("look") or l.get("name") or "a quiet place")}
            for i, l in enumerate(sp.get("locations") or [])]
    if not locs:
        locs = [{"id": "l1", "name": "place", "look": "a softly lit empty room"}]
    sp["locations"] = locs[:10]
    loc_ids = [l["id"] for l in sp["locations"]]

    sp["mood"] = sp.get("mood") if sp.get("mood") in MOODS else "emotional"
    parts = []
    for n, p in enumerate(sp.get("parts") or [], start=1):
        scenes = []
        for sc in p.get("scenes") or []:
            loc = _id(sc.get("location", ""))
            loc = loc if loc in loc_ids else loc_ids[0]
            present = [_id(c) for c in sc.get("characters") or [] if _id(c) in char_ids]
            beats = []
            for b in sc.get("beats") or []:
                text = str(b.get("text") or "").strip()
                if not text:
                    continue
                spk = _id(b.get("speaker") or "narrator")
                spk = spk if spk in char_ids else "narrator"
                if spk != "narrator" and spk not in present:
                    present.append(spk)
                beats.append({"speaker": spk, "text": text,
                              "emotion": b.get("emotion") if b.get("emotion") in EMOTIONS else "neutral",
                              "camera": "close" if b.get("camera") == "close" else "wide"})
            if beats:
                # keep speakers on screen first if a scene lists too many characters
                speakers = [b["speaker"] for b in beats if b["speaker"] != "narrator"]
                present.sort(key=lambda c: 0 if c in speakers else 1)
                scenes.append({"location": loc, "characters": present[:3], "beats": beats})
        if scenes:
            parts.append({"part": n, "mood": p.get("mood") if p.get("mood") in MOODS else sp["mood"],
                          "hook_text": str(p.get("hook_text") or "").strip(), "scenes": scenes,
                          "cta": str(p.get("cta") or "").strip()})
    if not parts:
        raise ValueError("Screenplay has no playable parts")
    # a speaker dropped by the 3-on-screen limit is voiced as the narrator
    for p in parts:
        for sc in p["scenes"]:
            for b in sc["beats"]:
                if b["speaker"] != "narrator" and b["speaker"] not in sc["characters"]:
                    b["speaker"] = "narrator"
    sp["parts"] = parts
    sp["series_title"] = str(sp.get("series_title") or sp.get("series_title_en") or "Story")
    sp["series_title_en"] = str(sp.get("series_title_en") or sp["series_title"])
    sp["seed_queries"] = [str(q) for q in (sp.get("seed_queries") or [])][:8]
    return sp


def word_count(part: dict) -> int:
    return sum(len(b["text"].split()) for sc in part["scenes"] for b in sc["beats"]) + len(part["cta"].split())


def load(path: Path) -> dict:
    return normalize(json.loads(path.read_text(encoding="utf-8")))
