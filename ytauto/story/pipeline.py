"""Story -> all Shorts: screenplay, characters, backgrounds, voices, render, SEO metadata.

Output folder data/stories/<slug>/:
  part01.mp4 ... partNN.mp4   ready-to-upload Shorts
  partNN.cover.jpg            a preview frame of each
  metadata.md / .json         titles, descriptions, tags, hashtags, pinned comments
  screenplay.json             the script (edit it and re-run with --screenplay to change lines)
  cast/                       character cut-outs and backgrounds (reused on re-runs)
"""
import json
import os
import re
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ytauto.config import DATA_DIR
from ytauto.story import actors, audio, images, render, seo
from ytauto.story.screenplay import LANGUAGES, STYLES, fix_ctas, load, make_screenplay, word_count


PICTURES = ("mixed", "offline", "ai")


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:50] or f"story-{int(time.time())}"


def read_story(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)  # tolerate front matter


def _render(job: tuple) -> tuple[dict, float]:
    """One part, in its own process. The actors are cast again here (same result): drawings cannot cross processes."""
    p, sp, of, language, cast, sprites, backgrounds, out, offline_people = job
    t, n = time.time(), p["part"]
    people = actors.cast_story(sp)[0] if offline_people else {}
    r = render.render_part(p, sp, n, of, language, cast, sprites, backgrounds,
                           out / f"part{n:02d}.mp4", out / "_work" / f"part{n:02d}", people=people)
    return r, time.time() - t


def run_story(story: str | None, language: str, style: str, parts: str = "auto",
              screenplay_path: Path | None = None, name: str | None = None,
              only_parts: list[int] | None = None, pictures: str = "mixed") -> Path:
    """pictures: mixed = offline characters, AI backgrounds (offline if the service is busy); offline = no picture service
    at all; ai = characters and backgrounds from the online service."""
    if pictures not in PICTURES:
        raise SystemExit(f"pictures must be one of {list(PICTURES)}")
    if language not in LANGUAGES:
        raise SystemExit(f"language must be one of {list(LANGUAGES)}")
    if style not in STYLES:
        raise SystemExit(f"style must be one of {list(STYLES)}")
    t0 = time.time()

    if screenplay_path:
        sp = fix_ctas(load(screenplay_path), language)  # older screenplays said "follow"
        print(f"Screenplay loaded from {screenplay_path}")
    else:
        if not story or len(story.strip()) < 80:
            raise SystemExit("The story is empty or too short (need at least a paragraph).")
        print(f"Writing the screenplay with Gemini ({language}, parts: {parts}) ...")
        sp = make_screenplay(story, language, parts, animals=pictures == "ai")

    slug = slugify(name or sp.get("series_title_en") or sp["series_title"])
    out = DATA_DIR / "stories" / slug
    cast_dir = out / "cast"
    cast_dir.mkdir(parents=True, exist_ok=True)
    sp["language"], sp["style"] = language, style
    (out / "screenplay.json").write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    of = len(sp["parts"])
    print(f"'{sp['series_title']}': {of} parts, {len(sp['characters'])} characters, "
          f"{len(sp['locations'])} locations -> {out}")
    for p in sp["parts"]:
        print(f"  part {p['part']}: {len(p['scenes'])} scenes, ~{word_count(p)} words")

    key = f"{slug}|{style}"
    people, missing = ({}, [c["id"] for c in sp["characters"]]) if pictures == "ai" else actors.cast_story(sp)
    for cid, a in people.items():
        print(f"  {cid}: " + (f"saved pictures of {a.id}" if isinstance(a, actors.PictureActor) else "drawn offline"))
    if missing and pictures == "offline":
        for c in sp["characters"]:
            if c["id"] in missing:
                images.failures.append(f"character {c['name']}: not a person and no saved picture; left out of the picture "
                                       f"(add one: uv run ytauto character add <id> --keywords ... --prompt \"{c['look'][:60]}\")")
        missing = []
    sprites = {c["id"]: images.character_image(cast_dir / f"{c['id']}.png", key, c, style)
               for c in sp["characters"] if c["id"] in missing}
    print("Backgrounds ...")
    used_locs = {sc["location"] for p in sp["parts"] for sc in p["scenes"]}
    backgrounds = {l["id"]: images.background_image(
                       cast_dir / (f"{l['id']}.offline.jpg" if pictures == "offline" else f"{l['id']}.jpg"), key, l, style,
                       online=pictures != "offline")
                   for l in sp["locations"] if l["id"] in used_locs}

    cast = audio.cast_voices(sp, language)
    (out / "voices.json").write_text(json.dumps(cast, indent=2), encoding="utf-8")

    jobs = [(p, sp, of, language, cast, sprites, backgrounds, out, bool(people)) for p in sp["parts"]
            if not only_parts or p["part"] in only_parts]
    # half the processors: ffmpeg needs the rest. AI cut-outs may ask Gemini for mouths, so those go one at a time.
    workers = 1 if sprites else max(1, min(len(jobs), (os.cpu_count() or 2) // 2))
    print(f"Rendering {len(jobs)} part(s), {workers} at a time ...")
    results = []
    with ProcessPoolExecutor(workers) as pool:
        for r, took in pool.map(_render, jobs):
            results.append(r)
            print(f"  part{r['part']:02d}.mp4  {r['seconds']} s  (rendered in {took:.0f} s)", flush=True)

    print("Writing SEO metadata ...")
    meta = seo.make_metadata(sp, language)
    md = seo.write_markdown(out / "metadata.md", sp, meta, results)

    _summary(out, sp, results, md, time.time() - t0)
    return out


def _summary(out: Path, sp: dict, results: list[dict], md: str, seconds: float) -> None:
    lines = [f"## {sp['series_title']} — {len(results)} Shorts ready", "",
             f"Language **{sp['language']}**, style **{sp['style']}**, built in {seconds / 60:.1f} min. "
             "Download the artifact below the run summary.", "",
             "| Part | Length | File |", "|---|---|---|"]
    lines += [f"| {r['part']} | {r['seconds']} s | `{r['file']}` |" for r in results]
    long = [r for r in results if r["seconds"] > 45]
    if long:
        lines += ["", f"⚠️ {len(long)} part(s) are over 45 s (target is 30-35 s): shorten their lines in "
                      "screenplay.json and re-run with --screenplay."]
    if images.failures:
        lines += ["", "⚠️ Some characters have no proper picture:"]
        lines += [f"- {f}" for f in images.failures]
    text = "\n".join(lines) + "\n\n---\n\n" + md
    print("\n" + "\n".join(lines))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
