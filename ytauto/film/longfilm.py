"""Long films from a plain-text script: stories/*.film.txt -> chapters -> one 16:9 video.

  title: ... / cast lines    ID kind voice(m|f) pitch rate
  === Chapter title          starts a chapter (a title card is added; "=== -" has none)
  @ set time music amb [fx,fx] [trans] | ID x [pose] [emo] [back] [hold:item] ; ID x ...
  N text                     narrator;   ID [emo] [pose] : text   a character speaks
  * ID, ID: English text    a drawn picture of what the next line tells, shown full screen while it is spoken
  > ID [to:x] [x:x] [walk|run|slow] [pose] [emo] [hold:item] ; ID ...    happens with the next line and stays
  . seconds                  silence (on a listener's face)
  {cam=close:A sfx=boom flash shake hold=1 insert official title=..}  may start any line

The director part chooses cameras, who faces whom and small gestures, so the script holds only the story. Every chapter is
rendered on its own (a 40-minute sound mix would not fit in memory) and is kept: a stopped run continues where it was.
"""
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

import yaml

from ytauto.config import DATA_DIR
from ytauto.film.film import load_film, make_film
from ytauto.film.puppet import CAST, EMO, POSES
from ytauto.film.scene import SPEED
from ytauto.film.sets import SETS, TINT
from ytauto.film.sound import MOODS
from ytauto.media import ffmpeg_exe

VOICE = {"m": "hi-IN-MadhurNeural", "f": "hi-IN-SwaraNeural"}
GESTURES = {"angry": ["point"], "happy": ["offer", "idle"], "fear": ["plead"], "shock": ["shock"], "cry": ["cry", "plead"],
            "worry": ["think", "idle"], "neutral": ["idle", "offer", "idle"], "tender": ["idle", "heart"], "sad": ["idle"]}
SEATED = {"offer": "sit_offer", "cry": "sit_cry", "heart": "sit_heart", "read": "sit_read", "bless": "sit_bless"}
TRANS = {"fade", "flash", "cut", "slide", "zoom", "dissolve"}


def _words(tokens: list[str], where: str) -> dict:
    d = {}
    for w in tokens:
        k, _, v = w.partition(":")
        if k in ("to", "x"):
            d[k] = int(v)
        elif k == "hold":
            d[k] = v
        elif w in SPEED:
            d["gait"] = w
        elif w == "back":
            d[w] = True
        elif w in EMO:
            d["emo"] = w
        elif w in POSES or w == "idle":
            d["pose"] = w
        else:
            raise SystemExit(f"{where}: unknown word '{w}'")
    return d


class Director:
    def __init__(self, cast: dict):
        self.cast, self.n = cast, 0

    def scene(self, head: str, where: str) -> dict:
        place, _, people = head.partition("|")
        w = place.split()
        if w[0] not in SETS or w[1] not in TINT or w[2] not in MOODS:
            raise SystemExit(f"{where}: unknown set, time or music in '{place}'")
        sc = {"set": w[0], "time": w[1], "music": w[2], "amb": None if w[3] == "-" else w[3], "beats": [], "actors": {}}
        for x in w[4:]:
            sc.update({"trans": x} if x in TRANS else {"fx": x.split(",")})
        self.at, self.base, self.last = {}, {}, None
        for p in filter(None, (q.split() for q in people.split(";"))):
            if p[0] not in self.cast:
                raise SystemExit(f"{where}: {p[0]} is not in the cast")
            d = {"x": int(p[1]), "pose": "idle", "emo": "neutral", **_words(p[2:], where)}
            sc["actors"][p[0]], self.at[p[0]], self.base[p[0]] = d, d["x"], d["pose"]
        for a, d in sc["actors"].items():
            d["face"] = self.facing(a)
        self.sc, self.do, self.shown, self.temp, self.art = sc, {}, None, None, None
        return sc

    def seen(self) -> list[str]:
        return [a for a, x in self.at.items() if 40 <= x <= 1880]

    def free(self, a: str, x: int, gap: int = 330) -> int:
        """The place nearest to x with room for one more person."""
        if not 0 <= x <= 1900:                                       # leaving the scene
            return x
        others = [v for b, v in self.at.items() if b != a and 0 <= v <= 1900]
        good = [v for v in range(260, 1661, 10) if all(abs(v - o) >= gap for o in others)]
        return min(good, key=lambda v: abs(v - x)) if good else x

    def facing(self, a: str) -> int:
        others = [x for b, x in self.at.items() if b != a and -100 <= x <= 2000]
        if not others:
            return 1 if self.at[a] < 1100 else -1
        return 1 if min(others, key=lambda x: abs(x - self.at[a])) >= self.at[a] else -1

    def move(self, text: str, where: str) -> None:
        for p in (q.split() for q in text.split(";")):
            d = _words(p[1:], where)
            if p[0] not in self.at:
                if p[0] not in self.cast or "x" not in d:
                    raise SystemExit(f"{where}: {p[0]} is not in this scene (to bring them in, give x: and to:)")
                away = 2600 if d["x"] > 960 else -700                # waits out of sight until this line
                self.sc["actors"][p[0]] = {"x": away, "pose": "idle", "emo": "neutral", "face": -1 if away > 0 else 1}
                self.at[p[0]], self.base[p[0]] = away, "idle"
            if "pose" in d:
                self.base[p[0]] = d["pose"]
            if "to" in d and CAST[self.cast[p[0]]["kind"]].get("picture"):        # drawn characters stand still: never on top of each other
                d["to"] = self.free(p[0], d["to"])
            if "to" in d or "x" in d:
                self.at[p[0]] = d.get("to", d.get("x"))
            self.do[p[0]] = {**self.do.get(p[0], {}), **d}
        for a in list(self.do):
            if "to" in self.do[a]:
                self.do[a]["face"] = self.facing(a) if 0 <= self.at[a] <= 1900 else (1 if self.at[a] > 960 else -1)

    def pair(self, a: str) -> str | None:
        near = [b for b in self.seen() if b != a]
        if self.last in near:
            return self.last
        return min(near, key=lambda b: abs(self.at[b] - self.at[a])) if near else None

    def camera(self, who: str, emo: str) -> str:
        seen = self.seen()
        self.n += 1
        if who in self.at:
            other = self.pair(who)
            if CAST[self.cast[who]["kind"]].get("picture"):          # drawn characters: the camera goes to whoever speaks
                tight = emo in ("cry", "shock", "fear", "angry") or self.shown == f"mid:{who}"
                self.shown = f"close:{who}" if tight and self.shown != f"close:{who}" else f"mid:{who}"
                return self.shown
            if emo in ("cry", "shock", "fear") or self.shown == f"two:{who}" or not other:
                self.shown = f"close:{who}" if self.shown != f"close:{who}" else f"mid:{who}"
                return self.shown
            if self.shown and self.shown.startswith("two"):          # answer in the same conversation: go to the face
                self.shown = f"mid:{who}" if self.n % 2 else f"close:{who}"
                return self.shown
            self.shown = f"two:{who}"
            a, b = sorted((who, other), key=self.at.get)
            return f"two:{a},{b}"
        kinds = ["wide"] + [f"mid:{a}" for a in seen] + [f"close:{a}" for a in seen[:2]]
        cam = kinds[self.n % len(kinds)] if self.sc["beats"] else "wide"
        cam = "wide" if cam == self.shown and cam != "wide" else cam
        self.shown = cam
        return cam

    def beat(self, who: str, emo: str, pose: str | None, text: str | None, o: dict) -> None:
        b: dict = {"push": 0.05 if self.n % 3 else 0.08}
        do = self.do
        if self.temp and self.temp in self.at and "pose" not in do.get(self.temp, {}):
            do.setdefault(self.temp, {})["pose"] = self.base[self.temp]     # a gesture lasts one line
        self.temp, self.do = None, {}
        if who in self.at and who != "N":
            base = self.base[who]
            g = pose or GESTURES.get(emo, ["idle"])[self.n % len(GESTURES.get(emo, ["idle"]))]
            if base.startswith("sit"):
                g = g if g.startswith("sit") else SEATED.get(g, base)
            elif base.startswith("kneel") or (g == "idle" and not pose):
                g = pose or base
            moving = "to" in do.get(who, {})
            if g != base and not moving:
                do.setdefault(who, {})["pose"], self.temp = g, who
            b["emo"] = emo
        if text:
            b.update(who="narrator" if who == "N" else who, say=text)
        b["cam"] = o.get("cam") or self.camera(who, emo)
        if b["cam"].startswith("close") and who not in self.at and text is None and "zoom" not in o:
            b["push"] = 0.1
        for a, d in do.items():
            d = {k: v for k, v in d.items() if k != "back"}
            b.setdefault("do", {})[a] = d
        if "sfx" in o:
            b["sfx"] = [[s, 0.1, 0.5] for s in o["sfx"].split(",")]
        if "flash" in o:
            b["flash"] = [0.2]
        if "shake" in o:
            b["shake"] = [0.1]
        if "insert" in o:
            b["insert"], b["voice_over"] = {"official": "official" in o, "full": "official" in o}, True
        b["hold"] = float(o.get("hold", 0.05 if emo in ("neutral", "happy", "angry") else 0.3))
        if text is None:
            b["pause"], b["hold"] = float(o["pause"]), 0
        if who in self.at:
            self.last = who
        if text and self.art:
            b["art"], self.art = self.art, None
        before = self.sc["beats"][-1] if self.sc["beats"] else None
        if before and b["cam"].startswith("mid") and before["cam"] != b["cam"] and "insert" not in before:      # glide to the next speaker
            b["move"], b["move_s"] = True, 0.7
        self.sc["beats"].append(b)


def parse(path: Path) -> tuple[str, dict, list[dict]]:
    title, cast, chapters, director = path.stem, {}, [], None
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line, where = line.strip(), f"{path.name}:{no}"
        if not line or line.startswith("#"):
            continue
        if line.startswith("title:"):
            title = line[6:].strip()
            continue
        if line.startswith("==="):
            director = director or Director(cast)
            chapters.append({"name": line[3:].strip(), "scenes": []})
            continue
        if not chapters:
            i, kind, v, pitch, rate = line.split()
            if i != "N" and kind not in CAST:
                raise SystemExit(f"{where}: unknown kind {kind}")
            cast["narrator" if i == "N" else i] = {"kind": kind, "voice": VOICE[v], "pitch": int(pitch), "rate": int(rate)}
            continue
        o = {}
        if m := re.match(r"\{(.*?)\}\s*", line):
            o = {k: v or True for k, _, v in (w.partition("=") for w in m[1].split())}
            line = line[m.end():]
        if line[0] == "*":
            ids, sep, what = line[1:].partition(":")
            ids = [i.strip() for i in ids.split(",") if i.strip()]
            if not sep or not what.strip() or not chapters[-1]["scenes"] or any(i not in cast for i in ids):
                raise SystemExit(f"{where}: a picture line is '* ID, ID: what is seen', inside a scene, with IDs of the cast")
            director.art = {"ids": ids[:2], "what": what.strip()}
        elif line[0] == "@":
            chapters[-1]["scenes"].append(director.scene(line[1:].strip(), where))
        elif line[0] == ">":
            director.move(line[1:].strip(), where)
        elif line[0] == ".":
            listener = director.pair(director.last) if director.last else (director.seen() or [None])[0]
            o["pause"] = line[1:].strip()
            if listener and "cam" not in o:
                o["cam"] = f"close:{listener}"
            director.beat("", "sad", None, None, o)
        elif line.startswith("N "):
            director.beat("N", "neutral", None, line[2:].strip(), o)
        else:
            head, sep, text = line.partition(":")
            w = head.split()
            if not sep or w[0] not in (cast if "insert" in o else director.at):   # a letter may be read by someone who is away
                raise SystemExit(f"{where}: who is speaking here? ({line[:40]})")
            d = _words(w[1:], where)
            director.beat(w[0], d.get("emo", "neutral"), d.get("pose"), text.strip(), o)
    real = 0
    for c in chapters:
        if c["name"] == "-":
            continue
        real += 1
        first = c["scenes"][0]
        card = {"set": first["set"], "time": first["time"], "music": first["music"], "amb": first["amb"], "fx": first.get("fx", []),
                "trans": "fade", "actors": {}, "lead": 0.4,
                "beats": [{"pause": 3.4, "cam": "wide", "push": 0.06, "title": c["name"], "subtitle": f"अध्याय {real}",
                           "sfx": [["chime", 0.1, 0.25]]}]}
        first.setdefault("trans", "dissolve")
        c["scenes"].insert(0, card)
    return title, cast, chapters


def write_chapters(path: Path) -> tuple[str, Path, list[Path], list[str]]:
    title, cast, chapters = parse(path)
    out = DATA_DIR / "films" / path.name.split(".")[0]
    files = []
    for i, c in enumerate(chapters):
        d = out / f"ch{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "script.film.yaml"
        f.write_text(yaml.safe_dump({"title": title, "cast": cast, "scenes": c["scenes"]}, allow_unicode=True, sort_keys=False),
                     encoding="utf-8")
        files.append(f)
    return title, out, files, [c["name"] for c in chapters]


def _stamp(s: float) -> str:
    return f"{int(s) // 60:02d}:{int(s) % 60:02d}"


def make_chapter(path: Path, i: int, workers: int = 3) -> Path:
    """Render one chapter (for machines that share a film)."""
    _, out, files, _ = write_chapters(path)
    f = files[i]
    make_film(f, workers, f.parent)
    total = load_film(f, f.parent / "_work")["total"]
    (f.parent / "done.json").write_text(json.dumps({"key": _key(f), "total": total}))
    return f.parent / f"{f.parent.name}.mp4"


def _key(f: Path) -> str:
    return hashlib.sha1(f.read_text(encoding="utf-8").encode()).hexdigest()      # the same on Windows and Linux


def make_long_film(path: Path, workers: int = 3) -> Path:
    t0 = time.time()
    title, out, files, names = write_chapters(path)
    parts, marks, at = [], [], 0.0
    for f, name in zip(files, names):
        mp4, done = f.parent / f"{f.parent.name}.mp4", f.parent / "done.json"
        key = _key(f)
        old = json.loads(done.read_text()) if done.exists() else {}
        if old.get("key") != key or not mp4.exists():
            make_film(f, workers, f.parent)
            total = load_film(f, f.parent / "_work")["total"]
            done.write_text(json.dumps({"key": key, "total": total}))
            old = {"total": total}
        marks.append(f"{_stamp(at)} {'शुरुआत' if name == '-' else name}")
        at += old["total"]
        parts.append(mp4)
        print(f"== {f.parent.name} ready, film so far {at / 60:.1f} min ({(time.time() - t0) / 60:.0f} min of work)", flush=True)
    (out / "parts.txt").write_text("".join(f"file '{p.relative_to(out).as_posix()}'\n" for p in parts), encoding="utf-8")
    mp4 = out / f"{out.name}.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "parts.txt", "-c", "copy",
                    "-movflags", "+faststart", mp4.name], cwd=out, check=True)
    (out / "chapters.txt").write_text("\n".join(marks) + "\n", encoding="utf-8")
    print(f"'{title}': {at / 60:.1f} min -> {mp4}", flush=True)
    return mp4
