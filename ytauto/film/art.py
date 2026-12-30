"""Pictures of what is being told: drawn on GitHub's machines by FLUX.2 klein (Apache-2.0), which gets our own character drawings as
references, so that a person looks the same in every picture.

  * O, Y: the old man gives a small wooden boat to the young man      (a line in the film script, before the line it belongs to)

film-art list <script> -> the pictures that are still missing;  film-art draw <script> <part> <parts> -> draws a share of them.
A picture that is missing when the film is rendered is simply left out: the camera then stays on the speaker.
"""
import hashlib
import json
import subprocess
import time
from pathlib import Path

import yaml
from PIL import Image

from ytauto.config import DATA_DIR
from ytauto.film import cutout

SIZE, STEPS = (1024, 576), 4
REF = {1: (432, 768), 2: (320, 576)}      # smaller references for two people: every reference makes the drawing slower
STYLE = "2D cartoon animation film still, clean thick dark outlines, bright flat colours, cinematic composition, no text. "
LIGHT = {"day": "in daylight", "morning": "in soft morning light", "sunset": "in warm sunset light", "night": "at night, dark blue moonlight",
         "storm": "at night in heavy rain"}
ORDER = ("first", "second")


def _about(kind: str, group: str) -> str:
    """How pictures.yaml describes a character or place."""
    cfg = yaml.safe_load((Path(__file__).parent / "pictures.yaml").read_text(encoding="utf-8"))
    d = cfg[group].get(kind.removesuffix("_ai"))
    if d is None:                                                    # drawn before pictures.yaml existed
        f = (cutout.CAST_DIR if group == "characters" else Path(__file__).parent / "backdrops") / f"{kind}.yaml"
        d = str((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("about", "")).split(";")[0] if f.exists() else ""
    if kind == "mother_ai":
        d = d.replace("green salwar kameez with short kurta, loose trousers", "green sari")
    return d.replace(" mouth closed,", "").rstrip(". ")


def prompt(film: dict, sc: dict, art: dict) -> tuple[str, list[str]]:
    kinds = [film["cast"][i]["kind"] for i in art["ids"]]
    who = [f"The person from the {ORDER[n] + ' ' if len(kinds) > 1 else ''}reference image, with the same face, hair and clothes: {_about(k, 'characters')}."
           for n, k in enumerate(kinds)]
    place = _about(sc["set"], "places").replace(" in daylight", "").replace(", blue sky", "")
    count = {0: "No people in the foreground.", 1: "Only this one person.", 2: "Only these two people."}[len(kinds)]
    return f"{STYLE}{' '.join(who)} Scene: {art['what'].rstrip('.')}. {count} Place, unless the scene names another one: {place}, {LIGHT.get(sc['time'], '')}.", kinds


def key(film: dict, sc: dict, art: dict) -> str:
    return hashlib.sha1(prompt(film, sc, art)[0].encode()).hexdigest()[:14]


def folder(script: Path) -> Path:
    """data/films/<film>/art, for the film's own script and for the chapter files made from it."""
    return DATA_DIR / "films" / (script.name.split(".")[0] if script.name != "script.film.yaml" else script.parent.parent.name) / "art"


def find(script: Path, film: dict, sc: dict, art: dict) -> Path | None:
    f = folder(script) / f"{key(film, sc, art)}.jpg"
    return f if f.exists() else None


def wanted(script: Path) -> list[dict]:
    """Every picture of a film, in the order they are seen."""
    from ytauto.film.longfilm import parse
    _, cast, chapters = parse(script)
    out: dict[str, dict] = {}
    for c in chapters:
        for sc in c["scenes"]:
            for b in sc["beats"]:
                if b.get("art"):
                    text, kinds = prompt({"cast": cast}, sc, b["art"])
                    out.setdefault(key({"cast": cast}, sc, b["art"]), {"prompt": text, "kinds": kinds, "say": b["say"], "what": b["art"]["what"]})
    return [{"key": k, **v} for k, v in out.items()]


def _reference(kind: str, to: Path, size: tuple[int, int]) -> Path:
    im = cutout.whole(kind)
    im.thumbnail((size[0] - 24, size[1] - 24))
    paper = Image.new("RGB", size, (255, 255, 255))
    paper.paste(im, ((size[0] - im.width) // 2, size[1] - im.height - 12), im)
    paper.save(to)
    return to


def draw(script: Path, part: int, parts: int, sd: str, models: str, hours: float = 4.5) -> int:
    """Draws every `parts`-th missing picture; stops before the machine's time is up."""
    out, end, n = folder(script), time.time() + hours * 3600, 0
    out.mkdir(parents=True, exist_ok=True)
    jobs = [j for j in wanted(script)[part::parts] if not (out / f"{j['key']}.jpg").exists()]
    jobs.sort(key=lambda j: j["key"])                                # mixed: if time runs out, the gaps are spread over the film
    for j in jobs:
        t0 = time.time()
        if t0 > end:
            print(f"  time is up: {len(jobs) - n} pictures left out")
            break
        refs = [a for k in j["kinds"] for a in ("-r", str(_reference(k, out / f"_{k}.png", REF[len(j["kinds"])])))]
        png = out / f"_{j['key']}.png"
        r = subprocess.run([sd, "--diffusion-model", f"{models}/klein.gguf", "--vae", f"{models}/vae.safetensors", "--llm", f"{models}/qwen.gguf",
                            "-p", j["prompt"], "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", str(STEPS), "-W", str(SIZE[0]),
                            "-H", str(SIZE[1]), "-s", str(int(j["key"][:6], 16)), "-t", "4", "--diffusion-fa", "--vae-tiling", "-o", str(png), *refs],
                           capture_output=True, text=True, errors="replace")
        if r.returncode or not png.exists():
            print(f"  ! {j['key']} failed: {(r.stdout + r.stderr)[-400:]}", flush=True)
            continue
        Image.open(png).convert("RGB").save(out / f"{j['key']}.jpg", quality=92)
        n += 1
        print(f"  {n}/{len(jobs)} {j['key']} ({time.time() - t0:.0f}s): {j['prompt'][len(STYLE):][:140]}", flush=True)
    for f in out.glob("_*.png"):
        f.unlink()
    return n


def shares(script: Path, most: int) -> str:
    """JSON list of part numbers for the workflow: one machine per few pictures."""
    n = len([j for j in wanted(script) if not (folder(script) / f"{j['key']}.jpg").exists()])
    return json.dumps(list(range(min(most, n))))
