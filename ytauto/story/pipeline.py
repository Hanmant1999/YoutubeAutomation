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
from pathlib import Path

from ytauto.config import DATA_DIR
from ytauto.story import audio, images, render, seo
from ytauto.story.screenplay import LANGUAGES, STYLES, fix_ctas, load, make_screenplay, word_count


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:50] or f"story-{int(time.time())}"


def read_story(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)  # tolerate front matter


def run_story(story: str | None, language: str, style: str, parts: str = "auto",
              screenplay_path: Path | None = None, name: str | None = None,
              only_parts: list[int] | None = None) -> Path:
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
        sp = make_screenplay(story, language, parts)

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

    print("Drawing characters and backgrounds (free generator, ~15 s each) ...")
    key = f"{slug}|{style}"
    sprites = {c["id"]: images.character_image(cast_dir / f"{c['id']}.png", key, c, style) for c in sp["characters"]}
    used_locs = {sc["location"] for p in sp["parts"] for sc in p["scenes"]}
    backgrounds = {l["id"]: images.background_image(cast_dir / f"{l['id']}.jpg", key, l, style)
                   for l in sp["locations"] if l["id"] in used_locs}

    cast = audio.cast_voices(sp, language)
    (out / "voices.json").write_text(json.dumps(cast, indent=2), encoding="utf-8")

    results = []
    for p in sp["parts"]:
        n = p["part"]
        if only_parts and n not in only_parts:
            continue
        t = time.time()
        print(f"Rendering part {n}/{of} ...")
        r = render.render_part(p, sp, n, of, language, cast, sprites, backgrounds,
                               out / f"part{n:02d}.mp4", out / "_work" / f"part{n:02d}")
        results.append(r)
        print(f"  part{n:02d}.mp4  {r['seconds']} s  (rendered in {time.time() - t:.0f} s)")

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
        lines += ["", "⚠️ Some pictures could not be generated and were replaced by placeholders:"]
        lines += [f"- {f}" for f in images.failures]
        lines += ["", "Run the workflow again later to retry (the free picture service is sometimes busy)."]
    text = "\n".join(lines) + "\n\n---\n\n" + md
    print("\n" + "\n".join(lines))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
