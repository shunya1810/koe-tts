#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/build_app.sh
stage=$(mktemp -d dist/image.XXXXXX)
trap 'rm -rf "$stage"' EXIT
ditto "dist/Koe TTS.app" "$stage/Koe TTS.app"
ln -s /Applications "$stage/Applications"
cat > "$stage/README-INSTALL.txt" <<'TXT'
Koe TTS · Apple Silicon / macOS 14+
Koe TTS.app を Applications へドラッグしてください。
開発者署名・公証のないビルドです。入手元を確認した上で、初回起動が
ブロックされた場合はターミナルで次を実行します。
xattr -cr "/Applications/Koe TTS.app"

Python 3.9 以降（Command Line Tools または Homebrew）が必要です。
モデルは別途必要です。非商用ライセンスを確認し、ソースのルートで
./scripts/setup.sh --download-models を実行します。models/ 内の bf16、
q8、policy-F のうち使うフォルダを talker.gguf と codec.gguf ごと
~/Library/Application Support/koe-tts/models/ にコピーしてください。
メニューの「モデルフォルダを開く」から配置できます。
Option + Shift + Space で読み上げ開始・停止。選択範囲のコピーには
アクセシビリティを許可してください。未許可時はクリップボードを読みます。
TXT
hdiutil create -ov -volname "Koe TTS" -srcfolder "$stage" -format UDZO dist/Koe-TTS-arm64.dmg
