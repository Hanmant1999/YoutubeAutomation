"""Minimal Gemini REST client (free tier, API key from https://aistudio.google.com/apikey).

Model names change often, so by default the client asks the API which models exist and
picks the newest "flash" text model. Set GEMINI_MODEL to force one.

Keys: the Shorts and the channel's own jobs use GEMINI_API_KEY, then GEMINI_API_KEY_1 and GEMINI_API_KEY_2. Stories and films use
only GEMINI_API_KEY_STORY (story_keys_only(), called by ytauto/cli.py): neither side ever touches the other's quota. A usage limit (HTTP 429) moves on to the next key
at once; any other temporary error is tried again with exponential backoff (8, 16, 32 seconds). A model that hangs or stays
overloaded is asked last for the next 20 minutes, so that the following requests do not wait for it again.
"""
import base64
import json
import os
import random
import re
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
_SKIP = ("lite", "image", "tts", "audio", "live", "embedding", "vision", "thinking-exp", "learnlm", "gemma")


class GeminiError(RuntimeError):
    pass


KEY_NAMES = ("GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2")
STORY_KEY_NAMES = ("GEMINI_API_KEY_STORY",)
_names = KEY_NAMES
TRIES, BACKOFF = 4, 8                                      # tries per model; seconds before the 2nd try, doubled each time
_busy: dict[str, float] = {}                                # model: when it last hung or stayed overloaded
BUSY_FOR = 20 * 60
_rejected: set[str] = set()                                # keys Google refused in this run (invalid, blocked)


def story_keys_only() -> None:
    """From now on this run uses the key for stories and films, never the ones reserved for the daily Shorts."""
    global _names
    _names = STORY_KEY_NAMES


def api_keys() -> list[tuple[str, str]]:
    """(name, key) of every usable key, in the order they are used."""
    found: dict[str, str] = {}
    for name in _names:
        key = os.getenv(name, "").strip()
        if key:
            found.setdefault(key, name)
    if not found:
        raise GeminiError(f"{_names[0]} is not set (GitHub: repo secret; laptop: add it to .env)")
    keys = [(name, key) for key, name in found.items() if key not in _rejected]
    if not keys:
        raise GeminiError(f"Gemini rejected every API key ({', '.join(found.values())})")
    return keys


def _wait(attempt: int, base: float) -> None:
    time.sleep(base * 2 ** attempt * random.uniform(1, 1.25))


def call(model: str, body: dict, errors: list[str], timeout: float = 300, tries: int = TRIES, base: float = BACKOFF,
         video: bool = False) -> tuple[dict, str] | None:
    """One request to one model: (reply, key name), or None if it gave no answer (the reasons are added to `errors`).

    Usage limit: the next key, at once. Overload, server or network error: again after 8, 16, 32 seconds.
    """
    live = api_keys()
    for attempt in range(tries):
        for name, key in list(live):
            try:                                           # the key goes in a header: URLs show up in error messages
                r = requests.post(f"{API}/models/{model}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=timeout)
            except requests.RequestException as e:
                errors.append(f"{model}: {type(e).__name__}")
                if isinstance(e, requests.Timeout):
                    _busy[model] = time.time()
                    return None                            # this model hangs now: the next one answers sooner
                break
            if r.status_code == 200:
                return r.json(), name
            if r.status_code == 429:
                day = "PerDay" in r.text
                errors.append(f"{model}: {name} {'daily' if day else 'per-minute'} usage limit reached")
                print(f"  {errors[-1]}", flush=True)
                if day:
                    live.remove((name, key))               # waiting does not help today
                continue
            if r.status_code >= 500:
                errors.append(f"{model}: HTTP {r.status_code}")
                break
            if r.status_code == 401 or (r.status_code in (400, 403) and "API key" in r.text):
                print(f"  ! Gemini rejected {name} (HTTP {r.status_code}); it is not used any more in this run", flush=True)
                errors.append(f"{name}: rejected by Gemini")
                _rejected.add(key)
            elif video and r.status_code in (400, 403):
                raise GeminiError(f"Gemini could not watch the video: HTTP {r.status_code} {r.text[:200]}")
            else:                                          # e.g. a model this key's project may not use
                errors.append(f"{model}: {name} HTTP {r.status_code} {r.text[:200]}")
            live.remove((name, key))
        if not live:
            return None
        if attempt < tries - 1:
            _wait(attempt, base)
    _busy[model] = time.time()
    return None


def _version(name: str) -> tuple:
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return tuple(float(n) for n in nums[:1]) or (0.0,)


def rested(models: list[str]) -> list[str]:
    """The same models, those that were hanging or overloaded a short while ago at the end."""
    return sorted(models, key=lambda m: time.time() - _busy.get(m, -BUSY_FOR) < BUSY_FOR)


def candidate_models(lite: bool = False) -> list[str]:
    """Models to try, best first. lite=True puts the "flash-lite" models first: they have their own free-tier
    quota (each model allows only ~20 requests a day), so simple jobs like sorting headlines spare the flash quota."""
    forced = os.getenv("GEMINI_MODEL", "").strip()
    if forced:
        return [forced]
    models: list[str] = []
    for name, key in api_keys():
        try:
            r = requests.get(f"{API}/models", headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
            r.raise_for_status()
            models = [m["name"].removeprefix("models/") for m in r.json().get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", [])]
            break
        except Exception as e:  # noqa: BLE001
            print(f"  ! could not list Gemini models with {name} ({type(e).__name__})")
    flash = [m for m in models if "flash" in m and not any(s in m for s in _SKIP)]
    # stable before preview/exp, newest version first
    flash.sort(key=lambda m: (("preview" in m or "exp" in m), [-v for v in _version(m)], "latest" in m, len(m)))
    pro = [m for m in models if "pro" in m and not any(s in m for s in _SKIP)]
    pro.sort(key=lambda m: (("preview" in m or "exp" in m), [-v for v in _version(m)]))
    fallback = ["gemini-flash-latest", "gemini-2.5-flash"]
    lites = [m for m in models if "flash-lite" in m and not any(s in m for s in _SKIP if s != "lite")]
    lites.sort(key=lambda m: (("preview" in m or "exp" in m), [-v for v in _version(m)], "latest" in m, len(m)))
    if os.getenv("GEMINI_LITE_ONLY"):                      # leaves the flash quota (20 requests a day per model) to the daily Shorts
        return lites[:3] or ["gemini-flash-lite-latest"]
    out: list[str] = []
    for m in (lites[:3] if lite else []) + flash[:4] + fallback + pro[:2]:
        if m not in out:
            out.append(m)
    return out


def _extract_json(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


def _as_object(result, expect: str | None) -> dict:
    """Models sometimes return a bare list instead of the asked-for {"key": [...]} object."""
    if isinstance(result, dict):
        return result
    if isinstance(result, list):
        if len(result) == 1 and isinstance(result[0], dict) and (not expect or expect in result[0]):
            return result[0]  # the object wrapped in a list
        if expect:
            return {expect: result}  # the list that belongs under `expect`
    raise ValueError(f"expected a JSON object, got {type(result).__name__}")


def generate_json(*args, **kw) -> dict:
    """ask_json(), and if every model is busy or out of quota: again after 1, 2, 4, 8, then every 10 minutes, for GEMINI_PATIENCE_MIN minutes
    (set in the film workflows, where nobody waits for the answer; without it a failure is raised at once).
    After that the flash-lite models, which have their own quota, do the rest."""
    start = time.time()
    end = start + 60 * float(os.getenv("GEMINI_PATIENCE_MIN") or 0)
    pause = 60
    while True:
        try:
            return ask_json(*args, **kw)
        except GeminiError as e:
            if "API key" in str(e) or "is not set" in str(e):
                raise
            if time.time() + pause > end:
                if not end - start or os.getenv("GEMINI_LITE_ONLY") or os.getenv("GEMINI_MODEL"):
                    raise
                print("  Gemini stayed busy; using the lighter models", flush=True)
                os.environ["GEMINI_LITE_ONLY"] = "1"       # for the rest of this program: a plainer text beats no film
                end, pause = time.time() + 1800, 60
                continue
            print(f"  Gemini is busy; trying again in {pause // 60} minutes", flush=True)
            time.sleep(pause)
            pause = min(2 * pause, 600)


def ask_json(prompt: str, temperature: float = 0.9, max_tokens: int = 32768,
             video_url: str | None = None, expect: str | None = None, lite: bool = False, images: list[bytes] = ()) -> dict:
    """Send one prompt, get a parsed JSON object back. Tries the other keys, then other models, on quota/overload errors.

    lite: try the flash-lite models first (simple jobs; spares the flash quota).
    expect: the key whose list the prompt asks for (e.g. "videos"); a bare list reply is put under it.

    images: PNG or JPEG files to look at, in order, before the prompt.
    video_url: a public YouTube link for Gemini to watch along with the prompt. If Gemini can't read it
    (private video, unsupported model) this raises GeminiError at once, so the caller can retry without it.
    """
    parts = [{"text": prompt}]
    if video_url:
        parts.insert(0, {"file_data": {"file_uri": video_url}})
    parts = [{"inline_data": {"mime_type": "image/png" if b[:4] == b"\x89PNG" else "image/jpeg", "data": base64.b64encode(b).decode()}} for b in images] + parts
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens,
                             "responseMimeType": "application/json"},
    }
    errors = []
    for model in rested(candidate_models(lite=lite)):
        for attempt in range(3):                           # an answer that is no usable JSON is asked for again
            got = call(model, body, errors, timeout=90 if images else 300, video=bool(video_url))
            if not got:
                break                                      # model not available: try the next one
            data, name = got
            try:
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                result = _as_object(_extract_json(text), expect)
                print(f"  Gemini model used: {model} ({name})")
                return result
            except (KeyError, IndexError, ValueError) as e:  # JSONDecodeError is a ValueError
                reason = (data.get("candidates") or [{}])[0].get("finishReason") or data.get("promptFeedback")
                errors.append(f"{model}: unusable reply ({type(e).__name__}, {reason})")
                if attempt < 2:
                    _wait(attempt, 3)
    raise GeminiError("All Gemini attempts failed:\n  " + "\n  ".join(errors[-8:]))
