"""Japanese-mixed English, acronym, path and symbol reading normalizer for TTS."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

_JP_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]")
_DIVIDER_RE = re.compile(r"^\s*[=\-*_~─━═—–·•#]{3,}\s*$")
_URL_RE = re.compile(r"https?://[^\s\u3000）」』】>]+", re.IGNORECASE)
_PATH_RE = re.compile(
    r"(?:~|\.{1,2})?(?:/[A-Za-z0-9._-]+(?: [A-Za-z0-9][A-Za-z0-9._-]*)*)+/?|[A-Za-z0-9._-]+/[A-Za-z0-9._/-]*"
)
_FLAG_RE = re.compile(r"(?<![A-Za-z0-9])--([A-Za-z][A-Za-z0-9_-]*)")
_KEY_COMBO_RE = re.compile(
    r"\b(Command|Cmd|Option|Opt|Alt|Shift|Control|Ctrl|Fn|Enter|Return|Space|Tab|Esc|Escape|[A-Z])\s*\+\s*(?=(?:Command|Cmd|Option|Opt|Alt|Shift|Control|Ctrl|Fn|Enter|Return|Space|Tab|Esc|Escape|[A-Z0-9])\b)",
    re.IGNORECASE,
)
_DECIMAL_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+)\.(\d+)(?![A-Za-z0-9.])")
_FILE_EXT_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_-]*)\.(gguf|wav|mp3|m4a|mp4|flac|ogg|webm|mov|dmg|app|pkg|zip|tar|gz|sh|py|rb|js|ts|jsx|tsx|html|css|svg|png|jpg|jpeg|webp|pdf|txt|md|json|yaml|yml|toml|ini|cfg|conf|log|csv|sql|cpp|hpp|cc|hh|mm|swift|rs|go|java|kt|cs|c|h)\b",
    re.IGNORECASE,
)
_ALNUM_MODEL_RE = re.compile(r"\b([A-Za-z]{1,4})(\d+(?:\.\d+)?)\b")
_WORD_RE = re.compile(r"[A-Za-z]+")

_LETTERS = {
    "a": "エー",
    "b": "ビー",
    "c": "シー",
    "d": "ディー",
    "e": "イー",
    "f": "エフ",
    "g": "ジー",
    "h": "エイチ",
    "i": "アイ",
    "j": "ジェー",
    "k": "ケー",
    "l": "エル",
    "m": "エム",
    "n": "エヌ",
    "o": "オー",
    "p": "ピー",
    "q": "キュー",
    "r": "アール",
    "s": "エス",
    "t": "ティー",
    "u": "ユー",
    "v": "ブイ",
    "w": "ダブリュー",
    "x": "エックス",
    "y": "ワイ",
    "z": "ゼット",
}

_PHRASES = [
    ("Command Line Tools", "コマンドラインツールズ"),
    ("Application Support", "アプリケーションサポート"),
    ("Apple Silicon", "アップルシリコン"),
    ("Apple Neural Engine", "アップルニューラルエンジン"),
    ("Core ML", "コアエムエル"),
    ("Mac mini", "マックミニ"),
    ("MacBook Air", "マックブックエアー"),
    ("MacBook Pro", "マックブックプロ"),
    ("Mac Studio", "マックスタジオ"),
    ("Aqua Voice", "アクアボイス"),
    ("Voice Memos", "ボイスメモ"),
    ("Open Model License", "オープンモデルライセンス"),
    ("Non-Commercial License", "ノンコマーシャルライセンス"),
    ("LongTail-TTS", "ロングテール ティーティーエス"),
    ("Cohere Transcribe", "コヒア トランスクライブ"),
    ("Flash Attention", "フラッシュアテンション"),
    ("Pull Request", "プルリクエスト"),
    ("GitHub Actions", "ギットハブアクションズ"),
    ("GitHub Releases", "ギットハブリリーシズ"),
    ("Visual Studio Code", "ビジュアルスタジオコード"),
    ("VS Code", "ブイエスコード"),
    ("OpenAI", "オープンエーアイ"),
    ("ChatGPT", "チャットジーピーティー"),
    ("Claude Code", "クロードコード"),
    ("TypeScript", "タイプスクリプト"),
    ("JavaScript", "ジャバスクリプト"),
    ("Objective-C", "オブジェクティブシー"),
    ("C++", "シープラスプラス"),
    ("C#", "シーシャープ"),
    ("Next.js", "ネクストジェイエス"),
    ("Node.js", "ノードジェイエス"),
    ("koe-tts", "コエ ティーティーエス"),
    ("koe-asr", "コエ エーエスアール"),
    ("Koe TTS", "コエ ティーティーエス"),
    ("Koe ASR", "コエ エーエスアール"),
    ("homebrew-koe", "ホームブルー コエ"),
]

_WORDS = {
    # Tools, OS, brands, AI/ML
    "python": "パイソン",
    "homebrew": "ホームブルー",
    "brew": "ブルー",
    "github": "ギットハブ",
    "git": "ギット",
    "cmake": "シーメイク",
    "xcode": "エックスコード",
    "swift": "スウィフト",
    "rust": "ラスト",
    "java": "ジャバ",
    "kotlin": "コトリン",
    "ruby": "ルビー",
    "golang": "ゴーラング",
    "macos": "マックオーエス",
    "mac": "マック",
    "apple": "アップル",
    "silicon": "シリコン",
    "metal": "メタル",
    "coreml": "コアエムエル",
    "ane": "エーエヌイー",
    "finder": "ファインダー",
    "spotlight": "スポットライト",
    "terminal": "ターミナル",
    "safari": "サファリ",
    "chrome": "クローム",
    "firefox": "ファイアフォックス",
    "slack": "スラック",
    "notion": "ノーション",
    "obsidian": "オブシディアン",
    "raycast": "レイキャスト",
    "cursor": "カーソル",
    "codex": "コーデックス",
    "gemini": "ジェミニ",
    "claude": "クロード",
    "docker": "ドッカー",
    "linux": "リナックス",
    "windows": "ウィンドウズ",
    "ubuntu": "ウブントゥ",
    "nvidia": "エヌビディア",
    "sakana": "サカナ",
    "cohere": "コヒア",
    "whisper": "ウィスパー",
    "sortformer": "ソートフォーマー",
    "qwen": "クウェン",
    "llama": "ラマ",
    "mlx": "エムエルエックス",
    "ggml": "ジージーエムエル",
    "gguf": "ジーガーフ",
    "lame": "レイム",
    "ffmpeg": "エフエフエムペグ",
    "libevent": "リブイベント",
    "afconvert": "エーエフコンバート",
    "gatekeeper": "ゲートキーパー",
    "notarization": "ノータリゼーション",
    "codesign": "コードサイン",
    "xattr": "エックスアトリビュート",
    "sysctl": "シスコントロール",
    "curl": "カール",
    "wget": "ダブリューゲット",
    "pip": "ピップ",
    "uv": "ユーブイ",
    "npm": "エヌピーエム",
    "pnpm": "ピーエヌピーエム",
    "yarn": "ヤーン",
    # Keys & UI
    "command": "コマンド",
    "cmd": "コマンド",
    "option": "オプション",
    "opt": "オプション",
    "alt": "オルト",
    "shift": "シフト",
    "control": "コントロール",
    "ctrl": "コントロール",
    "space": "スペース",
    "enter": "エンター",
    "return": "リターン",
    "escape": "エスケープ",
    "esc": "エスケープ",
    "delete": "デリート",
    "backspace": "バックスペース",
    "tab": "タブ",
    "fn": "エフエヌ",
    "click": "クリック",
    "drag": "ドラッグ",
    "drop": "ドロップ",
    "menu": "メニュー",
    "button": "ボタン",
    "dialog": "ダイアログ",
    "window": "ウィンドウ",
    "panel": "パネル",
    "hud": "ハッド",
    "dock": "ドック",
    "toolbar": "ツールバー",
    "sidebar": "サイドバー",
    "header": "ヘッダー",
    "footer": "フッター",
    "dark": "ダーク",
    "light": "ライト",
    "theme": "テーマ",
    "system": "システム",
    # Paths, files, CLI, common tech words
    "library": "ライブラリ",
    "application": "アプリケーション",
    "applications": "アプリケーションズ",
    "support": "サポート",
    "users": "ユーザーズ",
    "user": "ユーザー",
    "desktop": "デスクトップ",
    "documents": "ドキュメント",
    "downloads": "ダウンロード",
    "projects": "プロジェクツ",
    "project": "プロジェクト",
    "scripts": "スクリプト",
    "script": "スクリプト",
    "setup": "セットアップ",
    "install": "インストール",
    "uninstall": "アンインストール",
    "upgrade": "アップグレード",
    "update": "アップデート",
    "download": "ダウンロード",
    "upload": "アップロード",
    "models": "モデルズ",
    "model": "モデル",
    "policy": "ポリシー",
    "talker": "トーカー",
    "codec": "コーデック",
    "audio": "オーディオ",
    "speech": "スピーチ",
    "voice": "ボイス",
    "sound": "サウンド",
    "speaker": "スピーカー",
    "speakers": "スピーカーズ",
    "studio": "スタジオ",
    "server": "サーバー",
    "client": "クライアント",
    "local": "ローカル",
    "localhost": "ローカルホスト",
    "remote": "リモート",
    "cloud": "クラウド",
    "default": "デフォルト",
    "preset": "プリセット",
    "presets": "プリセッツ",
    "profile": "プロファイル",
    "config": "コンフィグ",
    "setting": "セッティング",
    "settings": "セッティングス",
    "readme": "リードミー",
    "license": "ライセンス",
    "notice": "ノーティス",
    "notices": "ノーティス",
    "release": "リリース",
    "releases": "リリーシズ",
    "version": "バージョン",
    "build": "ビルド",
    "builds": "ビルズ",
    "dist": "ディスト",
    "vendor": "ベンダー",
    "patches": "パッチズ",
    "patch": "パッチ",
    "source": "ソース",
    "sources": "ソーシズ",
    "src": "ソース",
    "bin": "ビン",
    "lib": "リブ",
    "tmp": "テンプ",
    "temp": "テンプ",
    "test": "テスト",
    "tests": "テスツ",
    "unittest": "ユニットテスト",
    "ctest": "シーテスト",
    "doctor": "ドクター",
    "serve": "サーブ",
    "speak": "スピーク",
    "book": "ブック",
    "transcribe": "トランスクライブ",
    "transcription": "トランスクリプション",
    "transcriptions": "トランスクリプションズ",
    "diarize": "ダイアライズ",
    "diarization": "ダイアライゼーション",
    "dictation": "ディクテーション",
    "live": "ライブ",
    "realtime": "リアルタイム",
    "streaming": "ストリーミング",
    "stream": "ストリーム",
    "buffered": "バッファード",
    "buffer": "バッファ",
    "batch": "バッチ",
    "cache": "キャッシュ",
    "memory": "メモリ",
    "swap": "スワップ",
    "disk": "ディスク",
    "thread": "スレッド",
    "threads": "スレッズ",
    "process": "プロセス",
    "worker": "ワーカー",
    "daemon": "デーモン",
    "queue": "キュー",
    "async": "エーシンク",
    "sync": "シンク",
    "lock": "ロック",
    "guard": "ガード",
    "token": "トークン",
    "tokens": "トークンズ",
    "tokenizer": "トークナイザー",
    "prompt": "プロンプト",
    "prefill": "プリフィル",
    "decode": "デコード",
    "encode": "エンコード",
    "encoder": "エンコーダー",
    "decoder": "デコーダー",
    "quantize": "クォンタイズ",
    "formula": "フォーミュラ",
    "formulae": "フォーミュラ",
    "cask": "カスク",
    "casks": "カスクス",
    "tap": "タップ",
    "trust": "トラスト",
    "clone": "クローン",
    "commit": "コミット",
    "push": "プッシュ",
    "pull": "プル",
    "merge": "マージ",
    "branch": "ブランチ",
    "main": "メイン",
    "master": "マスター",
    "tag": "タグ",
    "diff": "ディフ",
    "status": "ステータス",
    "log": "ログ",
    "logs": "ログス",
    "debug": "デバッグ",
    "error": "エラー",
    "warning": "ワーニング",
    "info": "インフォ",
    "ok": "オーケー",
    "yes": "イエス",
    "no": "ノー",
    "on": "オン",
    "off": "オフ",
    "true": "トゥルー",
    "false": "フォルス",
    "null": "ヌル",
    "none": "ノン",
    "auto": "オート",
    "clean": "クリーン",
    "verbatim": "バーバティム",
    "raw": "ロー",
    "open": "オープン",
    "close": "クローズ",
    "start": "スタート",
    "stop": "ストップ",
    "pause": "ポーズ",
    "resume": "レジューム",
    "copy": "コピー",
    "paste": "ペースト",
    "clear": "クリア",
    "reset": "リセット",
    "save": "セーブ",
    "load": "ロード",
    "export": "エクスポート",
    "import": "インポート",
    "input": "インプット",
    "output": "アウトプット",
    "file": "ファイル",
    "files": "ファイルズ",
    "folder": "フォルダ",
    "directory": "ディレクトリ",
    "path": "パス",
    "root": "ルート",
    "home": "ホーム",
    "text": "テキスト",
    "line": "ライン",
    "lines": "ラインズ",
    "word": "ワード",
    "words": "ワーズ",
    "string": "ストリング",
    "number": "ナンバー",
    "int": "イント",
    "float": "フロート",
    "bool": "ブール",
    "array": "アレイ",
    "list": "リスト",
    "dict": "ディクト",
    "map": "マップ",
    "set": "セット",
    "type": "タイプ",
    "value": "バリュー",
    "data": "データ",
    "metadata": "メタデータ",
    "title": "タイトル",
    "author": "オーサー",
    "language": "ランゲージ",
    "identifier": "アイデンティファイア",
    "code": "コード",
    "class": "クラス",
    "method": "メソッド",
    "function": "ファンクション",
    "object": "オブジェクト",
    "module": "モジュール",
    "package": "パッケージ",
    "interface": "インターフェース",
    "design": "デザイン",
    "pattern": "パターン",
    "refactor": "リファクター",
    "constructor": "コンストラクタ",
    "instance": "インスタンス",
    "variable": "バリアブル",
    "constant": "コンスタント",
    "final": "ファイナル",
    "static": "スタティック",
    "public": "パブリック",
    "private": "プライベート",
    "check": "チェック",
    "verify": "ベリファイ",
    "format": "フォーマット",
    "tools": "ツールズ",
    "tool": "ツール",
    "web": "ウェブ",
    "app": "アップ",
    "apps": "アップス",
    "page": "ページ",
    "link": "リンク",
    "host": "ホスト",
    "port": "ポート",
    "health": "ヘルス",
    "ping": "ピング",
    "get": "ゲット",
    "post": "ポスト",
    "header": "ヘッダー",
    "body": "ボディ",
    "key": "キー",
    "keys": "キーズ",
    "auth": "オース",
    "bearer": "ベアラー",
    "origin": "オリジン",
    "quickstart": "クイックスタート",
    "benchmark": "ベンチマーク",
    "benchmarks": "ベンチマークス",
    "sample": "サンプル",
    "example": "サンプル",
    "accept": "アクセプト",
    "custom": "カスタム",
    "koe": "コエ",
    # Acronyms / units / file extensions
    "tts": "ティーティーエス",
    "asr": "エーエスアール",
    "api": "エーピーアイ",
    "cli": "シーエルアイ",
    "gui": "ジーユーアイ",
    "ui": "ユーアイ",
    "ux": "ユーエックス",
    "url": "ユーアールエル",
    "uri": "ユーアールアイ",
    "http": "エイチティーティーピー",
    "https": "エイチティーティーピーエス",
    "html": "エイチティーエムエル",
    "css": "シーエスエス",
    "js": "ジェイエス",
    "ts": "ティーエス",
    "json": "ジェイソン",
    "yaml": "ヤムル",
    "yml": "ヤムル",
    "toml": "トムル",
    "xml": "エックスエムエル",
    "csv": "シーエスブイ",
    "sql": "エスキューエル",
    "svg": "エスブイジー",
    "png": "ピング",
    "jpg": "ジェイペグ",
    "jpeg": "ジェイペグ",
    "webp": "ウェッピー",
    "pdf": "ピーディーエフ",
    "txt": "テキスト",
    "md": "エムディー",
    "sh": "エスエイチ",
    "py": "パイ",
    "rb": "アールビー",
    "cpp": "シーピーピー",
    "wav": "ワブ",
    "mp3": "エムピースリー",
    "m4a": "エムフォーエー",
    "mp4": "エムピーフォー",
    "flac": "フラック",
    "aac": "エーエーシー",
    "pcm": "ピーシーエム",
    "srt": "エスアールティー",
    "vtt": "ブイティーティー",
    "dmg": "ディーエムジー",
    "pkg": "ピーケージー",
    "zip": "ジップ",
    "tar": "ター",
    "gz": "ジーゼット",
    "cpu": "シーピーユー",
    "gpu": "ジーピーユー",
    "ram": "ラム",
    "vram": "ブイラム",
    "rss": "アールエスエス",
    "ssd": "エスエスディー",
    "os": "オーエス",
    "sdk": "エスディーケー",
    "abi": "エービーアイ",
    "ffi": "エフエフアイ",
    "ai": "エーアイ",
    "ml": "エムエル",
    "llm": "エルエルエム",
    "vad": "ブイエーディー",
    "cer": "シーイーアール",
    "wer": "ダブリューイーアール",
    "snr": "エスエヌアール",
    "eos": "イーオーエス",
    "kv": "ケーブイ",
    "ttfa": "ティーティーエフエー",
    "rt": "アールティー",
    "rtf": "アールティーエフ",
    "csrf": "シーエスアールエフ",
    "utf": "ユーティーエフ",
    "ascii": "アスキー",
    "arm": "アーム",
    "ja": "ジェーエー",
    "en": "イーエヌ",
    "gb": "ギガバイト",
    "gib": "ギガバイト",
    "mb": "メガバイト",
    "mib": "メガバイト",
    "kb": "キロバイト",
    "kib": "キロバイト",
    "tb": "テラバイト",
    "ms": "ミリ秒",
    "hz": "ヘルツ",
    "khz": "キロヘルツ",
    "kbps": "キロビーピーエス",
    "sec": "秒",
    "min": "分",
    "bf": "ビーエフ",
    "fp": "エフピー",
    "q": "キュー",
    "v": "バージョン",
}

_FALLBACK_CLUSTERS = [
    ("tion", "ション"),
    ("sion", "ジョン"),
    ("ment", "メント"),
    ("ness", "ネス"),
    ("able", "エイブル"),
    ("ible", "イブル"),
    ("ing", "イング"),
    ("ght", "ト"),
    ("tch", "ッチ"),
    ("sch", "シュ"),
    ("shr", "シュル"),
    ("str", "ストル"),
    ("thr", "スル"),
    ("ph", "フ"),
    ("sh", "シュ"),
    ("ch", "チ"),
    ("th", "ス"),
    ("ck", "ック"),
    ("ng", "ング"),
    ("qu", "ク"),
    ("wh", "ウ"),
    ("kn", "ン"),
    ("wr", "ル"),
    ("ee", "イー"),
    ("oo", "ウー"),
    ("ea", "イー"),
    ("ai", "エイ"),
    ("ay", "エイ"),
    ("oa", "オー"),
    ("ou", "アウ"),
    ("ow", "オー"),
    ("au", "オー"),
    ("aw", "オー"),
    ("oi", "オイ"),
    ("oy", "オイ"),
    ("er", "アー"),
    ("or", "オー"),
    ("ar", "アー"),
    ("ir", "アー"),
    ("ur", "アー"),
    ("al", "アル"),
    ("le", "ル"),
]

_CV_TABLE = {
    "k": ("カ", "キ", "ク", "ケ", "コ", "ク"),
    "c": ("カ", "シ", "ク", "セ", "コ", "ク"),
    "g": ("ガ", "ギ", "グ", "ゲ", "ゴ", "グ"),
    "s": ("サ", "シ", "ス", "セ", "ソ", "ス"),
    "z": ("ザ", "ジ", "ズ", "ゼ", "ゾ", "ズ"),
    "t": ("タ", "ティ", "トゥ", "テ", "ト", "ト"),
    "d": ("ダ", "ディ", "ドゥ", "デ", "ド", "ド"),
    "n": ("ナ", "ニ", "ヌ", "ネ", "ノ", "ン"),
    "h": ("ハ", "ヒ", "フ", "ヘ", "ホ", "フ"),
    "f": ("ファ", "フィ", "フ", "フェ", "フォ", "フ"),
    "b": ("バ", "ビ", "ブ", "ベ", "ボ", "ブ"),
    "p": ("パ", "ピ", "プ", "ペ", "ポ", "プ"),
    "m": ("マ", "ミ", "ム", "メ", "モ", "ム"),
    "y": ("ヤ", "イ", "ユ", "イェ", "ヨ", "イ"),
    "r": ("ラ", "リ", "ル", "レ", "ロ", "ル"),
    "l": ("ラ", "リ", "ル", "レ", "ロ", "ル"),
    "w": ("ワ", "ウィ", "ウ", "ウェ", "ウォ", "ウ"),
    "v": ("バ", "ビ", "ブ", "ベ", "ボ", "ブ"),
    "j": ("ジャ", "ジ", "ジュ", "ジェ", "ジョ", "ジ"),
    "x": ("クサ", "キシ", "クス", "クセ", "クソ", "クス"),
    "q": ("クァ", "クィ", "ク", "クェ", "クォ", "ク"),
}
_VOWELS = {"a": 0, "i": 1, "u": 2, "e": 3, "o": 4}
_STANDALONE_VOWELS = {"a": "ア", "i": "イ", "u": "ウ", "e": "エ", "o": "オ"}

_USER_DICT_CACHE: tuple[float, dict[str, str]] = (0.0, {})


def _user_dict_path() -> Path:
    custom = os.environ.get("KOE_TTS_DICT")
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".config/koe-tts/dictionary.json"


def _load_user_dict() -> dict[str, str]:
    global _USER_DICT_CACHE
    path = _user_dict_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _USER_DICT_CACHE[0] == mtime:
        return _USER_DICT_CACHE[1]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cleaned = {
                str(k): str(v)
                for k, v in raw.items()
                if isinstance(k, str) and isinstance(v, str) and k and v
            }
            _USER_DICT_CACHE = (mtime, cleaned)
            return cleaned
    except (OSError, ValueError):
        pass
    return {}


def _spell(word: str) -> str:
    return "".join(_LETTERS.get(ch.lower(), ch) for ch in word)


def _phonetic_katakana(word: str) -> str:
    s = word.lower()
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        if i == n - 1 and s[i] == "e" and n > 2 and s[i - 1] not in _VOWELS:
            break
        matched = False
        for pat, kana in _FALLBACK_CLUSTERS:
            if s.startswith(pat, i):
                out.append(kana)
                i += len(pat)
                matched = True
                break
        if matched:
            continue
        ch = s[i]
        if ch in _STANDALONE_VOWELS:
            out.append(_STANDALONE_VOWELS[ch])
            i += 1
            continue
        if ch in _CV_TABLE:
            row = _CV_TABLE[ch]
            if i + 1 < n and s[i + 1] == ch and ch not in "aeiou":
                out.append("ッ")
                i += 1
                continue
            if i + 1 < n and s[i + 1] in _VOWELS:
                out.append(row[_VOWELS[s[i + 1]]])
                i += 2
            else:
                out.append(row[5])
                i += 1
            continue
        out.append(_LETTERS.get(ch, ch))
        i += 1
    return "".join(out)


def _split_camel(word: str) -> list[str]:
    return re.findall(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[A-Z]+", word) or [word]


def _word_to_kana(word: str) -> str:
    low = word.lower()
    if low in _WORDS:
        return _WORDS[low]
    parts = _split_camel(word)
    if len(parts) > 1:
        return "".join(_word_to_kana(p) for p in parts)
    if len(word) == 1:
        return _LETTERS.get(low, word)
    # Short all-caps acronyms (<= 4 chars) or consonant-only tokens -> spell out
    if (word.isupper() and len(word) <= 4) or (
        len(word) <= 4 and not any(c in "aeiouy" for c in low)
    ):
        return _spell(word)
    return _phonetic_katakana(word)


def _normalize_alnum(match: re.Match[str]) -> str:
    prefix, digits = match.group(1), match.group(2)
    low = prefix.lower()
    if low == "m" and digits in ("1", "2", "3", "4", "5"):
        m_names = {"1": "ワン", "2": "ツー", "3": "スリー", "4": "フォー", "5": "ファイブ"}
        return "エム" + m_names[digits]
    if low in ("bf", "fp", "f", "q", "b", "n", "t", "r", "v"):
        head = _WORDS.get(low, _spell(prefix))
        return f"{head}{digits}"
    if prefix.isupper() or len(prefix) <= 2:
        return f"{_spell(prefix)}{digits}"
    return f"{_word_to_kana(prefix)}{digits}"


def _normalize_path(match: re.Match[str]) -> str:
    raw = match.group(0)
    # Keep ratios like 1/2 or 3/4 untouched if numeric only
    if re.fullmatch(r"\d+/\d+", raw):
        return raw
    prefix = ""
    rest = raw
    if rest.startswith("~/"):
        prefix = "ホーム、"
        rest = rest[2:]
    elif rest.startswith("./"):
        rest = rest[2:]
    elif rest.startswith("../"):
        prefix = "上のフォルダ、"
        rest = rest[3:]
    segments = [seg for seg in rest.split("/") if seg]
    if not segments:
        return "スラッシュ"
    spoken_segs = []
    for seg in segments:
        for phrase, reading in _PHRASES:
            seg = re.sub(
                r"(?<![A-Za-z0-9])" + re.escape(phrase) + r"(?![A-Za-z0-9])",
                reading,
                seg,
                flags=re.IGNORECASE,
            )
        seg = _FILE_EXT_RE.sub(
            lambda m: f"{_normalize_inline_tokens(m.group(1))} ドット {_word_to_kana(m.group(2))}",
            seg,
        )
        spoken_segs.append(_normalize_inline_tokens(seg))
    return prefix + "、".join(spoken_segs)


def _normalize_inline_tokens(text: str) -> str:
    # Split hyphens/underscores inside identifiers cleanly
    text = re.sub(r"(?<=[A-Za-z0-9])[-_]+(?=[A-Za-z0-9])", " ", text)
    text = _ALNUM_MODEL_RE.sub(_normalize_alnum, text)
    text = _WORD_RE.sub(lambda m: _word_to_kana(m.group(0)), text)
    return text


def normalize_japanese(text: str) -> str:
    """Normalize Japanese-mixed English words, paths, flags and symbols for natural TTS."""
    if not text or not _JP_RE.search(text):
        return text

    user_dict = _load_user_dict()
    out_lines: list[str] = []
    for raw_line in text.splitlines():
        if _DIVIDER_RE.match(raw_line):
            continue
        line = raw_line

        # 1. User dictionary (longest keys first)
        for src in sorted(user_dict, key=len, reverse=True):
            line = line.replace(src, user_dict[src])

        # 2. Replace full URLs concisely
        line = _URL_RE.sub(
            lambda m: "ユーアールエル "
            + _normalize_inline_tokens(
                re.sub(r"^https?://", "", m.group(0)).split("/")[0].replace(".", " ドット ")
            ),
            line,
        )

        # 3. Clean em-dash/box-drawing dividers that LongTail-TTS misreads
        line = re.sub(r"[─━═—–]{2,}", "、", line)
        line = re.sub(r"(?<=[\u3040-\u9FFF])／(?=[\u3040-\u9FFF])", "、", line)

        # 4. Key shortcuts like "Option + Shift + Space" -> "Option プラス Shift プラス Space"
        line = _KEY_COMBO_RE.sub(lambda m: f"{m.group(1)} プラス ", line)

        # 5. File paths like ./scripts/setup.sh or ~/Library/Application Support/...
        line = _PATH_RE.sub(_normalize_path, line)

        # 6. Curated multi-word phrases (case-insensitive boundary match)
        for phrase, reading in _PHRASES:
            line = re.sub(
                r"(?<![A-Za-z0-9])" + re.escape(phrase) + r"(?![A-Za-z0-9])",
                reading,
                line,
                flags=re.IGNORECASE,
            )

        # 7. CLI flags like --download-models -> ダウンロード モデルズ
        line = _FLAG_RE.sub(
            lambda m: _normalize_inline_tokens(m.group(1)),
            line,
        )

        # 8. Standalone filenames with extensions like talker.gguf
        line = _FILE_EXT_RE.sub(
            lambda m: f"{_normalize_inline_tokens(m.group(1))} ドット {_word_to_kana(m.group(2))}",
            line,
        )

        # 9. Decimal numbers like 3.9 -> 3点9
        line = _DECIMAL_RE.sub(r"\1点\2", line)

        # 10. Remaining English/alphanumeric tokens (bf16, q8, policy-F, Python, etc.)
        line = _normalize_inline_tokens(line)

        # 11. Clean leftover stray punctuation & spacing (keep numeric 12:30 / 1/2)
        line = re.sub(r"(?<!\d)/(?!\d)", "、", line)
        line = re.sub(r"(?<!\d):(?!\d)", "、", line)
        line = re.sub(r"--+", "、", line)
        line = re.sub(r"[`*_~]+", "", line)
        line = re.sub(r"\s*、\s*", "、", line)
        line = re.sub(r"、{2,}", "、", line)
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if line:
            out_lines.append(line)

    return "\n".join(out_lines)
