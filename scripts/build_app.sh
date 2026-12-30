#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x build/koe-tts-engine ]]; then
  ./scripts/setup.sh --no-models
else
  cmake --build build --target koe-tts-engine -j 4
fi
mkdir -p dist
stage=$(mktemp -d dist/app.XXXXXX)
trap 'rm -rf "$stage"' EXIT
app="$stage/Koe TTS.app"
contents="$app/Contents"
bin="$contents/MacOS"
resources="$contents/Resources"
mkdir -p "$bin" "$resources" "$stage/AppIcon.iconset"
swiftc -O -target arm64-apple-macosx14.0 "$PWD"/macos/KoeTTSApp/*.swift -o "$bin/KoeTTSApp"
cp build/koe-tts-engine "$bin/"
mkdir -p "$resources/web" "$resources/koe_tts"
cp koe_tts/*.py "$resources/koe_tts/"
cp web/*.js web/*.html web/*.svg web/*.css "$resources/web/"
cp LICENSE *NOTICES.md "$resources/"
swift scripts/icon.swift "$stage/AppIcon.iconset"
iconutil -c icns "$stage/AppIcon.iconset" -o "$resources/AppIcon.icns"
cat > "$contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>KoeTTSApp</string>
<key>CFBundleName</key><string>Koe TTS</string>
<key>CFBundleIdentifier</key><string>dev.koe.tts</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>AppIcon.icns</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
plutil -lint "$contents/Info.plist"
dependencies=$(otool -L "$bin/koe-tts-engine")
if grep -E '/opt/homebrew/|/usr/local/' <<< "$dependencies"; then
  exit 1
fi
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
rm -rf "dist/Koe TTS.app"
mv "$app" dist/
