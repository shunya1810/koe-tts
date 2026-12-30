"""Convert the pinned checkpoint with the upstream GGUF writer."""

import json
import runpy
import sys
from pathlib import Path

src, model, out = map(Path, sys.argv[1:])
api = runpy.run_path(str(src / "convert.py"))
if json.loads((model / "config.json").read_text())["talker_config"]["spk_id"] != {
    "ref_audio": 3000
}:
    raise ValueError("Unexpected speaker mapping in model config")
out.mkdir(parents=True, exist_ok=True)
for kind, folder, args in [
    ("codec", model / "speech_tokenizer", ()),
    ("talker", model, ("1.7B",)),
]:
    dest = out / (kind + ".gguf")
    fn = api["convert_tokenizer_12hz" if kind == "codec" else "convert_talker_base"]
    temp = dest.with_suffix(".partial")
    if fn(folder, temp, *args):
        raise RuntimeError(kind)
    temp.replace(dest)
