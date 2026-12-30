"""Monitor a private process group on macOS."""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time

if __package__:
    from .hardware import HW, sysctl
else:
    from hardware import HW, sysctl


def swap():
    return float(sysctl("vm.swapusage").split("used =")[1].split("M")[0])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-rss-gb", type=float, default=HW["rss_limit_gb"])
    parser.add_argument("--min-free-gb", type=float, default=HW["min_free_gb"])
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()

    initial = swap()
    peak = delta = 0
    child = subprocess.Popen(args.command, start_new_session=True)
    try:
        while child.poll() is None:
            rows = subprocess.check_output(["ps", "-axo", "pgid=,rss="], text=True)
            rss = sum(
                int(m) * 1024
                for g, m in map(str.split, rows.splitlines())
                if int(g) == child.pid
            )
            peak = max(peak, rss)
            delta = max(delta, swap() - initial)
            if (
                peak > args.max_rss_gb * 1e9
                or delta >= 2048
                or shutil.disk_usage(".").free < args.min_free_gb * 1e9
                or int(sysctl("kern.memorystatus_vm_pressure_level")) >= 4
            ):
                raise SystemExit(
                    f"Memory/disk guard: RSS {peak / 1e9:.2f}/{args.max_rss_gb} GB, swap growth {delta} MiB, free disk {shutil.disk_usage('.').free / 1e9:.1f}/{args.min_free_gb} GB"
                )
            time.sleep(0.5)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        print("group_peak_rss_bytes", peak, "swap_growth_MiB", delta, file=sys.stderr)
    sys.exit(child.returncode)


if __name__ == "__main__":
    main()
