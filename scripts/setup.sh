#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
download=no
accept=no
for arg in "$@"; do
    case "$arg" in
        --no-models) download=no ;;
        --download-models) download=yes ;;
        --accept-license) accept=yes ;;
        *) echo "Usage: $0 [--no-models | --download-models [--accept-license]]"; exit 2 ;;
    esac
done
pin() {
    python3 -c 'import json,sys;print(json.load(open("sources.json"))[sys.argv[1]][sys.argv[2]])' "$@"
}
checkout() {
    local path=$1 name=$2 rev url
    rev=$(pin "$name" rev)
    url=$(pin "$name" url)
    if [ ! -d "$path/.git" ]; then
        git clone --no-checkout "$url" "$path"
    fi
    if [ ! -f "$path/CMakeLists.txt" ]; then
        git -C "$path" checkout --detach "$rev"
    fi
    if [ "$(git -C "$path" rev-parse HEAD)" != "$rev" ]; then
        echo "Unexpected revision in $path. Expected $rev from sources.json." >&2
        exit 1
    fi
    local patch="$PWD/patches/$name.patch"
    if ! git -C "$path" apply --reverse --check "$patch" 2>/dev/null; then
        git -C "$path" apply "$patch"
    fi
}
mkdir -p vendor
checkout vendor/qwentts.cpp qwentts
checkout vendor/qwentts.cpp/ggml ggml
cp patches/ane-codec/* vendor/qwentts.cpp/src/
# Keep Core ML products outside the model directory, even for linked models.
python3 - <<'PYTHON'
from pathlib import Path
p = Path("vendor/qwentts.cpp/src/ane-codec.mm")
raw = p.read_text()
location = 'fs::absolute(file).parent_path()/".ane_cache"'
if raw.count(location) != 1:
    raise RuntimeError("Unexpected codec cache location")
p.write_text(raw.replace(location, 'fs::absolute(getenv("KOE_CACHE") ? getenv("KOE_CACHE") : ".ane_cache")'))
PYTHON
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target koe-tts-engine koe-tokenize quantize -j4
if [ "$download" = yes ]; then
    echo "SakanaAI LongTail-TTS Non-Commercial License: $(pin model url)/blob/$(pin model rev)/LICENSE"
    if [ "$accept" != yes ]; then
        read -rp "Accept the non-commercial model license? [yes/no] " reply
        test "$reply" = yes || exit 1
    fi
    ./scripts/models.sh --accept-license
fi
