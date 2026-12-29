"""Used by film-pictures.yml.  list <dir>: JSON of the pictures in pictures.yaml missing from <dir>;  draw <name> <sd binary> <models> <out>."""
import json
import subprocess
import sys
from pathlib import Path

import yaml

cfg = yaml.safe_load(Path("ytauto/film/pictures.yaml").read_text(encoding="utf-8"))
jobs = {**{k: (cfg["character"].format(who=v), 768, 1344) for k, v in (cfg.get("characters") or {}).items()},
        **{k: (cfg["place"].format(what=v), 1344, 768) for k, v in (cfg.get("places") or {}).items()}}
if sys.argv[1] == "list":
    have = {p.stem for p in Path(sys.argv[2]).glob("*.png")}
    print(json.dumps([k for k in jobs if not all(f"{k}_{s}" in have for s in cfg["seeds"])]))
else:
    name, sd, models, out = sys.argv[2:6]
    prompt, w, h = jobs[name]
    Path(out).mkdir(exist_ok=True)
    for seed in cfg["seeds"]:
        subprocess.run([sd, "--diffusion-model", f"{models}/flux.gguf", "--vae", f"{models}/ae.safetensors", "--clip_l", f"{models}/clip_l.gguf",
                        "--t5xxl", f"{models}/t5xxl.gguf", "-p", prompt, "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", "4",
                        "-W", str(w), "-H", str(h), "-s", str(seed), "--vae-tiling", "-t", "4", "-o", f"{out}/{name}_{seed}.png"], check=True)
