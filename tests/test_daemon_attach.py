#!/usr/bin/env python3
"""Attach 8 repos at once, then reload each one.
Regression test for #77 (daemon hang when two repos attach concurrently).
Usage: python3 tests/test_daemon_attach.py <spoor_bin> [laps]
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def stop_daemons_for(rt):
    try:
        out = subprocess.run(
            ["pgrep", "-f", "daemon-run --runtime-dir " + rt],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ).stdout
        for pid in out.split():
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
    except FileNotFoundError:
        pass


def main():
    if len(sys.argv) < 2:
        print("usage: test_daemon_attach.py <spoor_bin> [laps]", file=sys.stderr)
        sys.exit(2)
    spoor = os.path.abspath(sys.argv[1])
    laps = int(sys.argv[2]) if len(sys.argv) > 2 else 160
    top = tempfile.mkdtemp(prefix="spoor-attach-")
    rt = os.path.join(top, "rt")
    os.makedirs(rt, exist_ok=True)
    env = dict(os.environ, HOME=top, XDG_CACHE_HOME=os.path.join(top, "cache"), SPOOR_RUNTIME_DIR=rt)
    env.setdefault("SPOOR_MAX_WATCHED_REPOS", "3")
    repos = [os.path.join(top, f"r{i}") for i in range(8)]

    def start(cwd, *args):
        return subprocess.Popen(
            [spoor, *args],
            cwd=cwd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    try:
        for d in repos:
            os.makedirs(os.path.join(d, ".git"))
            for j in range(5):
                with open(os.path.join(d, f"m{j}.py"), "w", encoding="utf-8") as fh:
                    fh.write(f"def f{j}():\n    return {j}\n")
            start(d, "index").wait()

        began = time.time()
        hung = None
        lap = 0
        for lap in range(1, laps + 1):
            start(top, "daemon", "stop").wait()
            for f in os.listdir(rt):
                if f.startswith("watched"):
                    os.remove(os.path.join(rt, f))
            start(top, "daemon", "start").wait()
            for p in [start(d, "search", "return") for d in repos]:
                p.wait()
            for d in repos:
                t = time.time()
                start(d, "index").wait()
                took = time.time() - t
                if took > 3.0:
                    hung = f"`spoor index` in {os.path.basename(d)} (5 files) took {took:.1f} s"
                    break
            if hung:
                break

        elapsed = time.time() - began
        if hung:
            print(f"HUNG at lap {lap}: {hung} ({elapsed:.1f} s)")
            sys.exit(1)
        print(f"ok   no hang in {lap} concurrent attach laps ({elapsed:.1f} s)")
    finally:
        start(top, "daemon", "stop").wait()
        stop_daemons_for(rt)
        shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__":
    main()
