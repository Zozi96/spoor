#!/usr/bin/env python3
"""The memory of the daemon while files change, and once nobody asks it anything (#81).

Usage:
  python3 bench/daemon_memory.py SPOOR CLONE [--cache-mb 256] [--laps 6] [--files 1500]

Each lap appends a line to FILES Python files of a copy of CLONE, as a change of
branch would touch them, and then asks for the callers of a function and for one
search. Linux only: the memory comes from /proc. On a busy machine a request may
not wait for the daemon, which then keeps less in its cache: that is counted.
"""
import argparse
import json
import os
import random
import subprocess
import tempfile
import time
from pathlib import Path

QUIET_S = 9


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spoor")
    ap.add_argument("clone")
    ap.add_argument("--cache-mb", type=int, default=256)
    ap.add_argument("--laps", type=int, default=6)
    ap.add_argument("--files", type=int, default=1500)
    args = ap.parse_args()
    spoor = os.path.abspath(args.spoor)

    with tempfile.TemporaryDirectory(prefix="spoor-memory-", ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp, "repo")
        env = dict(os.environ, HOME=tmp, SPOOR_RUNTIME_DIR=f"{tmp}/rt", SPOOR_CACHE_MB=str(args.cache_mb))
        os.mkdir(f"{tmp}/rt")
        subprocess.run(["git", "clone", "-q", "--shared", args.clone, str(repo)], check=True)

        without = []

        def run(*cmd):
            r = subprocess.run([spoor, *cmd], cwd=repo, env=env, capture_output=True, text=True, timeout=120)
            if cmd[0] in ("graph", "search") and "daemon" in r.stderr:
                without.append(r.stderr.strip())
            return r

        def status():
            return json.loads(run("daemon", "status", "--json").stdout)

        def rss_mb():
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
            raise AssertionError("no VmRSS")

        try:
            assert run("index").returncode == 0
            run("search", "return")
            pid = status()["pid"]
            idle = rss_mb()
            files = sorted(repo.rglob("*.py"))
            rnd = random.Random(1)
            laps = []
            for _ in range(args.laps):
                for f in rnd.sample(files, min(args.files, len(files))):
                    with open(f, "a", encoding="utf-8") as fh:
                        fh.write("\n")
                run("graph", "callers", "is_naive")
                run("search", "return")
                laps.append(rss_mb())
            time.sleep(QUIET_S)
            quiet = rss_mb()
            st = status()
            told = {"cache": st["cache_used_bytes"]}
            for k, v in st["repos"][0].items():
                if k.endswith("_bytes"):
                    told[k.removesuffix("_bytes")] = v
            total = sum(told.values()) / 2**20
            print(f"MB with a cache of {args.cache_mb}: {idle:.0f} idle; {' '.join(f'{m:.0f}' for m in laps)} after each lap; "
                  f"{quiet:.0f} after {QUIET_S} s of quiet")
            print(f"`daemon status` tells {total:.0f} of these {quiet:.0f} MB ({100 * total / quiet:.0f}%): "
                  + ", ".join(f"{k} {v / 2**20:.1f}" for k, v in told.items()))
            if without:
                print(f"{len(without)} requests were answered without the daemon, such as: {without[0][:200]}")
        finally:
            run("daemon", "stop")


if __name__ == "__main__":
    main()
