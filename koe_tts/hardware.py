"""Hardware defaults for synthesis and process limits on Apple Silicon."""

import platform
import re
import shutil
import subprocess


def sysctl(key):
    return subprocess.check_output(["/usr/sbin/sysctl", "-n", key], text=True).strip()


def profile(chip, ram_gb, p_cores):
    if ram_gb <= 10:
        preset, batch, seq, threads, rss = "F", 16, 384, 2, ram_gb * 0.65
    elif ram_gb <= 20:
        preset = "Q8" if re.search(r"\bM[12]\b", chip) else "BF16"
        batch, seq, threads, rss = 64, 512, 4, 12.0
    else:
        preset, batch, seq, threads, rss = "BF16", 64, 768, 6, min(ram_gb * 0.70, 24.0)
    return dict(
        chip=chip,
        ram_gb=ram_gb,
        p_cores=p_cores,
        preset=preset,
        book_batch=batch,
        book_max_seq=seq,
        ane_cpu_threads=min(threads, p_cores),
        rss_limit_gb=rss,
        min_free_gb=10 if ram_gb <= 10 else 20,
    )


def detect():
    p = profile(
        sysctl("machdep.cpu.brand_string"),
        int(sysctl("hw.memsize")) / 2**30,
        int(sysctl("hw.perflevel0.physicalcpu")),
    )
    p.update(
        macos=platform.mac_ver()[0],
        lame=shutil.which("lame")
        or next(
            (
                x
                for x in ("/opt/homebrew/bin/lame", "/usr/local/bin/lame")
                if shutil.which(x)
            ),
            None,
        ),
        afconvert=shutil.which("/usr/bin/afconvert"),
    )
    return p


HW = detect()
