#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
root=scripts
py=python3
cpp=vendor/qwentts.cpp
build=build
cmake --build "$build" --target quantize -j4
"$py" "$root/mixed.py" "$cpp" build/mixed.cpp
# Reuse CMake for the generated quantizer, including GGML flags.
cmake -S . -B "$build" -DLOCAL_MIXED="$PWD/build/mixed.cpp"
cmake --build "$build" --target mixed -j4
for mode in "$@"; do
    case "$mode" in
        bf16) tool="$build/quantize"; fmt=BF16 ;;
        q8) tool="$build/quantize"; fmt=Q8_0 ;;
        B|C|E|F|half) tool="$build/mixed"; export KOE_POLICY="$mode"; fmt=Q8_0; mode=policy-$mode ;;
        *) exit 2 ;;
    esac
    dest="models/$mode"
    if [ -L "$dest" ]; then echo "Skipping linked $dest"; continue; fi
    mkdir -p "$dest"
    if [ -f "$dest/talker.gguf" ]; then
        echo "Already present: $mode"
        continue
    fi
    ln -sf ../gguf/codec.gguf "$dest/codec.gguf"
    "$py" koe_tts/guard.py "$tool" models/gguf/talker.gguf "$dest/talker.partial" "$fmt"
    mv "$dest/talker.partial" "$dest/talker.gguf"
done
