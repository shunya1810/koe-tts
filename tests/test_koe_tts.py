import array
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import wave
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from koe_tts import book, hardware, normalize, server


class Profiles(unittest.TestCase):
    def test_presets(self):
        for chip, gb, preset, batch, seq, threads, rss, free in [
            ("M1", 8, "F", 16, 384, 2, 5.2, 4),
            ("M1 Pro", 16, "Q8", 64, 512, 4, 12, 4),
            ("M2", 16, "Q8", 64, 512, 4, 12, 4),
            ("M4", 16, "BF16", 64, 512, 4, 12, 4),
            ("M4 Max", 32, "BF16", 64, 768, 6, 22.4, 4),
            ("M5", 64, "BF16", 64, 768, 6, 24, 4),
        ]:
            p = hardware.profile("Apple " + chip, gb, 8)
            self.assertEqual(
                (
                    p["preset"],
                    p["book_batch"],
                    p["book_max_seq"],
                    p["ane_cpu_threads"],
                    p["rss_limit_gb"],
                    p["min_free_gb"],
                ),
                (preset, batch, seq, threads, rss, free),
            )
        self.assertEqual(hardware.profile("M4", 32, 3)["ane_cpu_threads"], 3)


class Normalization(unittest.TestCase):
    def test_japanese_mixed_english_and_paths(self):
        sample = (
            "Python 3.9 以降（Command Line Tools または Homebrew）が必要です。\n"
            "./scripts/setup.sh --download-models を実行します。models/ 内の bf16、q8、policy-F。\n"
            "talker.gguf と codec.gguf を ~/Library/Application Support/koe-tts/models/ にコピー。\n"
            "Option + Shift + Space で開始。"
        )
        out = normalize.normalize_japanese(sample)
        self.assertIn("パイソン 3点9 以降", out)
        self.assertIn("コマンドラインツールズ", out)
        self.assertIn("ホームブルー", out)
        self.assertIn("ビーエフ16", out)
        self.assertIn("キュー8", out)
        self.assertIn("ポリシー エフ", out)
        self.assertIn("トーカー ドット ジーガーフ", out)
        self.assertIn("オプション プラス シフト プラス スペース", out)
        self.assertNotIn("/", out)
        self.assertNotIn("--", out)
        self.assertNotRegex(out, r"[A-Za-z]")

    def test_pure_english_untouched(self):
        en = "Hello, Python 3.9 and Homebrew work great."
        self.assertEqual(normalize.normalize_japanese(en), en)

    def test_divider_and_user_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dict.json"
            p.write_text(json.dumps({"SakanaAI": "サカナエーアイ"}), encoding="utf-8")
            with patch.dict(os.environ, {"KOE_TTS_DICT": str(p)}):
                out = normalize.normalize_japanese("======\nSakanaAI の ──モデル")
            self.assertEqual(out, "サカナエーアイ の、モデル")


class Narration(unittest.TestCase):
    def test_pack(self):
        self.assertEqual(
            list(book.packed_utterances("朝。昼。\n夜。")), ["朝。昼。", "夜。"]
        )
        self.assertEqual(list(book._feed_order(["ab", "a", "abc"], 0, 512)), [2, 0, 1])
        self.assertTrue(all(len(p) <= 150 for p in book.packed_utterances("あ" * 501)))

    def test_resume_batch(self):
        # A protocol fixture emits the input indices as signed samples in bucket order.
        worker = """import sys
print(0,flush=True)
for line in sys.stdin:
    i=int(line.split()[0])
    print(i,1,flush=True)
    sys.stdout.buffer.write(i.to_bytes(2,"little"))
    sys.stdout.flush()
"""
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(book, "LAME", "fake"),
            patch.object(book, "encode_s16", lambda pcm: pcm),
        ):
            folder = Path(tmp)
            job = book.Book(folder)
            lock = threading.Lock()
            for attempt in range(2):
                self.assertTrue(lock.acquire(timeout=2))
                job.start(
                    "一。\n二番目。\n三。",
                    "BF16",
                    [sys.executable, "-c", worker, "--batch", "2", "--s16"],
                    None,
                    lock,
                    threading.Event(),
                )
                self.assertTrue(lock.acquire(timeout=6))
                lock.release()
                self.assertEqual(job.state["phase"], "done")
                path = folder / job.state["file"]
                self.assertEqual(path.read_bytes(), b"\0\0\1\0\2\0")
                self.assertEqual(
                    json.loads(path.with_suffix(".mp3.json").read_text()), [3, 6]
                )
                if attempt == 0:
                    path.with_suffix(".mp3.json").write_text("[1,2]")
                    path.write_bytes(b"\0\0incomplete")


class HTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.httpd = server.PrivateHTTP(("127.0.0.1", 0), server.LocalUI)
        self.origin = "http://127.0.0.1:%d" % self.httpd.server_port
        for obj, name, value in [
            (server, "WORK", Path(tmp.name)),
            (server, "ORIGIN", self.origin),
            (server, "API", True),
            (server, "RUNNER", Path(__file__)),
        ]:
            item = patch.object(obj, name, value)
            item.start()
            self.addCleanup(item.stop)
        for f in server.model_files("BF16"):
            f.parent.mkdir(exist_ok=True)
            f.touch()
        env = patch.dict(os.environ, {"KOE_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)
        threading.Thread(
            target=self.httpd.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, data=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        try:
            headers["Content-Type"] = "application/json"
            conn.request(
                "GET" if data is None else "POST",
                path,
                json.dumps(data) if data is not None else None,
                headers,
            )
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def test_csrf(self):
        headers = {"Origin": self.origin, "X-Local-Form": server.TOKEN}
        for route in ("/speak", "/book", "/pause", "/progress", "/folder"):
            self.assertEqual(self.call(route, {}, Origin=self.origin)[0], 403)
            self.assertEqual(
                self.call(route, {}, **dict(headers, Origin="https://invalid.example"))[
                    0
                ],
                403,
            )
        self.assertEqual(self.call("/progress", {}, **headers)[0], 200)
        self.assertEqual(self.call("/", Host="invalid.example")[0], 403)

    def test_custom_web_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "index.html").write_bytes(b"bundled studio")
            with patch.object(server, "WEB", path):
                self.assertEqual(self.call("/"), (200, b"bundled studio"))

    def test_health_and_models(self):
        self.assertEqual(self.call("/ping"), (200, b"koe-tts-v1"))
        self.assertNotIn(b"__PAGE_TOKEN__", self.call("/")[1])
        self.assertNotIn(b"__PRESETS__", self.call("/")[1])
        self.assertEqual(json.loads(self.call("/health")[1])["presets"], ["BF16"])
        self.assertEqual(
            json.loads(self.call("/v1/models")[1])["data"][0]["id"], "bf16"
        )
        with patch.object(server, "API", False):
            self.assertEqual(self.call("/v1/models")[0], 404)
            self.assertEqual(self.call("/v1/audio/speech", {})[0], 404)

    def test_speech(self):
        req = dict(model="bf16", voice="default", input="こんにちは。")
        pcm = array.array("f", [0.5, -0.5] * 960).tobytes()
        with (
            patch.object(server, "generate", return_value=[pcm]),
            patch.object(server.shutil, "disk_usage") as disk,
        ):
            disk.return_value.free = 100e9
            code, raw = self.call("/v1/audio/speech", req)
            self.assertEqual(code, 200)
            with wave.open(io.BytesIO(raw)) as wav:
                self.assertEqual(wav.getparams()[:4], (1, 2, 24000, 1920))
            self.assertEqual(
                self.call("/v1/audio/speech", dict(req, response_format="pcm")),
                (200, pcm),
            )
            self.assertEqual(
                self.call("/v1/audio/speech", dict(req, model="q8"))[0], 503
            )
            self.assertEqual(
                self.call("/v1/audio/speech", dict(req, voice="unknown"))[0], 400
            )
            disk.return_value.free = 1
            self.assertEqual(self.call("/v1/audio/speech", req)[0], 503)

    def test_auth(self):
        with patch.dict(os.environ, {"KOE_API_KEY": "unit-test"}):
            self.assertEqual(self.call("/v1/models")[0], 401)
            self.assertEqual(self.call("/v1/audio/speech", {})[0], 401)
            self.assertEqual(
                self.call("/v1/models", Authorization="Bearer unit-test")[0], 200
            )
