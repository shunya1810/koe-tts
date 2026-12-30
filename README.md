# koe-tts

Apple Silicon Mac 上で、日本語の原稿を読み上げて保存するツールです。短文は音声が届いたところから再生でき、長文はバックグラウンドで合成して、途中から再開できます。

Local Japanese speech synthesis for Apple Silicon. Use the browser studio, CLI or opt-in OpenAI-compatible speech endpoint. The Python runtime uses only the standard library. Model weights and their outputs are subject to the Sakana AI LongTail-TTS Non-Commercial License.

**モデルの利用条件**　Sakana AI の LongTail-TTS には非商用ライセンスが適用されます。モデル、内蔵話者、変換後の重み、生成音声を利用する前に、用途と配布条件を確認してください。商用利用には別途許諾が必要です。[ライセンス全文](https://huggingface.co/SakanaAI/longtail-tts/blob/3b3882787e4ca1bf8ee3d2768d42c7f34fcd37b2/LICENSE) · [帰属表示](https://huggingface.co/SakanaAI/longtail-tts/blob/main/NOTICE)

## Quickstart

macOS の Apple Silicon 環境で、Command Line Tools、CMake 3.21 以上、Git、Python 3.9 以上を使います。クローンするには、シェル変数 `REPOSITORY_URL` にこのリポジトリの URL を設定してください。MP3 が必要な場合は LAME をインストールしてください。Homebrew では `brew install cmake lame` で両方を準備できます。

```bash
git clone "$REPOSITORY_URL" koe-tts
cd koe-tts
./scripts/setup.sh --download-models
./koe-tts doctor
./koe-tts serve --open
```

初回は表示されたリンクでライセンスを確認し、同意する場合は `yes` を入力します。変換用の Python 仮想環境を `build/conversion/` に作成し、固定リビジョンのモデルを取得して BF16・Q8・F に変換します。自動化では内容に同意した場合に限り `--accept-license` を追加できます。変換時は元の重み、中間ファイル、3 種類のモデルを保存します。変換後にも 20 GB（メモリ 10 GB 以下では 10 GB）の空きが必要です。

変換済みモデルを使う場合は `./scripts/setup.sh --no-models` でビルドします。引数なしでも同じ動作です。各ディレクトリに `talker.gguf` と `codec.gguf` を置きます。

| 精度 | ディレクトリ | 用途 |
| --- | --- | --- |
| BF16 | `models/bf16/` | 読みの品質を優先 |
| Q8 | `models/q8/` | メモリ使用量を抑えたい場合 |
| F | `models/policy-F/` | 混合量子化で軽量化。固有名詞の読みは要確認 |

ビルド後に Finder で **Koe TTS.command** をダブルクリックすると、ブラウザで [スタジオ](http://127.0.0.1:8733/) が起動します。⌘ Enter で合成、短文は WAV 保存、150 文字を超える文章は長文処理になります。履歴はタブ内に保持します。

## CLI

```bash
./koe-tts speak "おはようございます。今日は良い天気ですね。" -o out.wav
./koe-tts speak "本文を読み上げます。" --preset Q8 -o sample.wav
./koe-tts book input.txt -o out.mp3 --preset BF16 --batch 64
./koe-tts serve --host 127.0.0.1 --port 8733 --models-dir models --output-dir output/narration
```

短文は 24 kHz・モノラル・16-bit WAV。長文は UTF-8 のテキストを最大 50 万文字まで受け付けます。LAME があれば MP3、なければ macOS の afconvert で AAC 64 kbps の `.m4a` を保存します。M4A への変換中は作業用 PCM と WAV の領域が必要です。

長文は行をまたがずに約 110 文字ずつまとめ、512 区間の範囲で長い順に合成し、原稿順に書き出します。CLI は Control-C で一時停止し、同じ原稿・精度・出力先で再実行すると再開できます。ブラウザでは「一時停止」を押し、同じ原稿と精度でもう一度生成します。進捗と音声を既定で `output/narration/` に保存します。

## Supported Macs

| チップ | メモリ | 推奨精度 | 長文バッチ | 最大系列長 | ANE 用 CPU スレッド上限 |
| --- | ---: | --- | ---: | ---: | ---: |
| M1–M5 | 8–10 GB | F → Q8 | 16 | 384 | 2 |
| M1・M2 | 11–20 GB | Q8 | 64 | 512 | 4 |
| M3–M5 以降 | 11–20 GB | BF16 | 64 | 512 | 4 |
| M1–M5 以降 | 24–64 GB 以上 | BF16 | 64 | 768 | 6 |

スレッド数は高性能コア数までです。実機検証は M4・16 GB で行いました。メモリとディスクの保護設定は `doctor` で確認できます。`--max-rss-gb` と `--min-free-gb` で変更できます。ポート使用中は `--port` で空きポートを指定してください。

### Apple M4 · 16 GB · BF16

開発時に記録した参考値です。短文は起動済みのエンジンを使用し、長文は複数の区間をまとめて処理します。

| 処理 | 実時間に対する速度 | 所要時間 |
| --- | ---: | --- |
| 対話・ストリーミング | 1.37× RT | 最初の音声まで 71 ms（TTFA） |
| 長文・一括合成 | 25.7× RT | 約29万文字で 41.6 分 |

## OpenAI-compatible API

`./koe-tts serve --api` または `KOE_ENABLE_API=1 ./koe-tts serve` で有効になります。既定はループバックです。`KOE_API_KEY` を設定した場合は両方の API に Bearer ヘッダーが必要です。認証キーの範囲は `/v1/` です。スタジオは信頼できる端末内で使用してください。

```bash
curl -fsS http://127.0.0.1:8733/v1/models
curl -fsS http://127.0.0.1:8733/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"bf16","voice":"default","input":"おはようございます。","response_format":"wav"}' \
  -o greeting.wav
```

- `model` は `bf16`、`q8`、`f`、または自動選択の `longtail-tts`。声は `default`、入力は 1〜4,096 文字です。
- `response_format` は `wav`、`mp3`（LAME が必要）、`pcm`。PCM は 24 kHz、モノラル、ヘッダーなしの float32 little-endian です。
- `GET /health` はハードウェア情報、エンジンとモデルの有無を返します。`GET /ping` は `koe-tts-v1` を返します。
- モデル欠落やメモリ・空き容量の制限は 503、合成中の競合は 409 です。API エラーの詳細は `error.message` で確認できます。

## Build and test

```bash
./scripts/setup.sh --no-models
python3 -m unittest discover -s tests -v
```

[sources.json](sources.json) のコミットを取得し、[patches](patches/) の差分と ANE コーデックを適用します。ビルド時に ANE キャッシュをモデルの外に移し、8 GB 用に KV キャッシュの下限を 384 に調整します。Metal のライブラリは実行ファイルに埋め込みます。変換後の再量子化には `./scripts/quantize.sh bf16 q8 F` を使えます。

コードは [MIT](LICENSE)。依存先とモデルの条件は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。
