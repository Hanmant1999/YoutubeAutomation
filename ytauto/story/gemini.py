"""Minimal Gemini REST client (free tier, API key from https://aistudio.google.com/apikey).

Model names change often, so by default the client asks the API which models exist and
picks the newest "flash" text model. Set GEMINI_MODEL to force one.
"""
import base64
import json
import os
import re
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
_SKIP = ("lite", "image", "tts", "audio", "live", "embedding", "vision", "thinking-exp", "learnlm", "gemma")


class GeminiError(RuntimeError):
    pass


def api_key() -> str:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set (GitHub: repo secret; laptop: add it to .env)")
    return key


def _version(name: str) -> tuple:
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return tuple(float(n) for n in nums[:1]) or (0.0,)


def candidate_models(key: str, lite: bool = False) -> list[str]:
    """Models to try, best first. lite=True puts the "flash-lite" models first: they have their own free-tier
    quota (each model allows only ~20 requests a day), so simple jobs like sorting headlines spare the flash quota."""
    forced = os.getenv("GEMINI_MODEL", "").strip()
    if forced:
        return [forced]
    try:
        r = requests.get(f"{API}/models", params={"key": key, "pageSize": 200}, timeout=30)
        r.raise_for_status()
        models = [m["name"].removeprefix("models/") for m in r.json().get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception as e:  # noqa: BLE001
        print(f"  ! could not list Gemini models ({e}); using defaults")
        models = []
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
    """ask_json(), and if every model is busy or out of quota: again every 10 minutes for GEMINI_PATIENCE_MIN minutes
    (set in the film workflows, where nobody waits for the answer; without it a failure is raised at once).
    After that the flash-lite models, which have their own quota, do the rest."""
    start = time.time()
    end = start + 60 * float(os.getenv("GEMINI_PATIENCE_MIN") or 0)
    while True:
        try:
            return ask_json(*args, **kw)
        except GeminiError as e:
            if "API key" in str(e) or "is not set" in str(e):
                raise
            if time.time() + 600 > end:
                if not end - start or os.getenv("GEMINI_LITE_ONLY") or os.getenv("GEMINI_MODEL"):
                    raise
                print("  Gemini stayed busy; using the lighter models", flush=True)
                os.environ["GEMINI_LITE_ONLY"] = "1"       # for the rest of this program: a plainer text beats no film
                end = time.time() + 1800
                continue
            print("  Gemini is busy; trying again in 10 minutes", flush=True)
            time.sleep(600)


def ask_json(prompt: str, temperature: float = 0.9, max_tokens: int = 32768,
             video_url: str | None = None, expect: str | None = None, lite: bool = False, images: list[bytes] = ()) -> dict:
    """Send one prompt, get a parsed JSON object back. Tries other models on quota/overload errors.

    lite: try the flash-lite models first (simple jobs; spares the flash quota).
    expect: the key whose list the prompt asks for (e.g. "videos"); a bare list reply is put under it.

    images: PNG or JPEG files to look at, in order, before the prompt.
    video_url: a public YouTube link for Gemini to watch along with the prompt. If Gemini can't read it
    (private video, unsupported model) this raises GeminiError at once, so the caller can retry without it.
    """
    key = api_key()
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
    for model in candidate_models(key, lite=lite):
        for attempt in range(3):
            try:
                r = requests.post(f"{API}/models/{model}:generateContent", params={"key": key},
                                  json=body, timeout=90 if images else 300)
            except requests.RequestException as e:
                errors.append(f"{model}: {type(e).__name__}")
                if images and isinstance(e, requests.Timeout):
                    break                                  # this model hangs now: the next one answers sooner
                time.sleep(5 * (attempt + 1))
                continue
            if r.status_code == 429 and "PerDay" in r.text:
                errors.append(f"{model}: daily free-tier quota used up")
                break  # waiting will not help until the quota resets: try the next model at once
            if r.status_code in (429, 500, 502, 503, 504):
                errors.append(f"{model}: HTTP {r.status_code}")
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code in (400, 403) and "API key" in r.text:
                raise GeminiError(f"Gemini rejected the API key: {r.text[:300]}")
            if video_url and r.status_code in (400, 403):
                raise GeminiError(f"Gemini could not watch the video: HTTP {r.status_code} {r.text[:200]}")
            if r.status_code != 200:
                errors.append(f"{model}: HTTP {r.status_code} {r.text[:200]}")
                break  # model not available: try the next one
            data = r.json()
            try:
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                print(f"  Gemini model used: {model}")
                return _as_object(_extract_json(text), expect)
            except (KeyError, IndexError, ValueError) as e:  # JSONDecodeError is a ValueError
                reason = (data.get("candidates") or [{}])[0].get("finishReason") or data.get("promptFeedback")
                errors.append(f"{model}: unusable reply ({type(e).__name__}, {reason})")
                time.sleep(3)
                continue
    raise GeminiError("All Gemini attempts failed:\n  " + "\n  ".join(errors[-8:]))
