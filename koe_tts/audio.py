import array
import io
import subprocess
import wave

from .hardware import HW


def encode(raw, fmt):
    samples = array.array("f", raw)
    if not samples:
        raise RuntimeError("No audio returned")
    if fmt == "pcm":
        return raw
    pcm = array.array(
        "h", (max(-32768, min(32767, round(x * 32768))) for x in samples)
    ).tobytes()
    if fmt == "mp3":
        if not HW["lame"]:
            raise RuntimeError("Install lame for MP3 output")
        return subprocess.run(
            [HW["lame"], "--silent", "-r", "-s", "24", "-m", "m", "-b", "64", "-", "-"],
            input=pcm,
            stdout=subprocess.PIPE,
            check=True,
            timeout=60,
        ).stdout
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        wav.writeframes(pcm)
    return buf.getvalue()
