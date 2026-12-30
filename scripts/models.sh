#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" != "--accept-license" ]; then
    echo "Use scripts/setup.sh --download-models to review the model license."
    exit 1
fi
mkdir -p models
python3 -m venv build/conversion
py=build/conversion/bin/python
"$py" -m pip install gguf numpy safetensors huggingface_hub torch
"$py" - <<'PY'
import json
from huggingface_hub import snapshot_download
pin = json.load(open("sources.json"))["model"]
snapshot_download(pin["url"].split("huggingface.co/")[1], revision=pin["rev"],
                  local_dir="build/model", max_workers=1,
                  allow_patterns=["*.safetensors","*.json","merges.txt","LICENSE","NOTICE"])
PY
"$py" scripts/convert.py vendor/qwentts.cpp build/model models/gguf
./scripts/quantize.sh bf16 q8 F
