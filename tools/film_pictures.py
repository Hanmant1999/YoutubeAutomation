"""Used by film-pictures.yml.  list <dir>: JSON of the pictures in pictures.yaml missing from <dir>;  draw <name>_<seed> <sd binary> <models> <out>."""
import json
import subprocess
import sys
from pathlib import Path

import yaml

cfg = yaml.safe_load(Path("ytauto/film/pictures.yaml").read_text(encoding="utf-8"))
jobs = {f"{k}_{cfg['place_seed']}": (cfg["place"].format(what=v), 1344, 768) for k, v in (cfg.get("places") or {}).items()}
state = Path("ytauto/film/cast_state.json")                          # written by autorig.py: which drawings became characters
state = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
for k, v in (cfg.get("characters") or {}).items():
    st = state.get(k, {"ready": False, "tried": {}})
    if st["ready"]:
        continue
    for extra in (0, 10, 20):                                         # all drawings rejected: two new ones, at most twice
        jobs |= {f"{k}_{seed + extra}": (pose.format(who=v), 768, 1344) for seed, pose in cfg["poses"].items()}
        if not all(str(seed + extra) in st["tried"] for seed in cfg["poses"]):
            break
if sys.argv[1] == "list":
    have = {p.stem for p in Path(sys.argv[2]).glob("*.png")}
    print(json.dumps([k for k in jobs if k not in have]))
else:
    name, sd, models, out = sys.argv[2:6]
    prompt, w, h = jobs[name]
    Path(out).mkdir(exist_ok=True)
    subprocess.run([sd, "--diffusion-model", f"{models}/flux.gguf", "--vae", f"{models}/ae.safetensors", "--clip_l", f"{models}/clip_l.gguf",
                    "--t5xxl", f"{models}/t5xxl.gguf", "-p", prompt, "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", "4",
                    "-W", str(w), "-H", str(h), "-s", name.rsplit("_", 1)[1], "--vae-tiling", "-t", "4", "-o", f"{out}/{name}.png"], check=True)
