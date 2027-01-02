#!/usr/bin/env python3
"""E2E safety and no-git parity checks for ADR-0012 (`src/git/`)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

SPOOR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./spoor")


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def run(args, env, cwd=None):
    return subprocess.run(
        [SPOOR, *args],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
        check=False,
    )


def main():
    work = tempfile.mkdtemp(prefix="spoor-git-safety-")
    rt = os.path.join(work, "rt")
    cache = os.path.join(work, "cache")
    repo = os.path.join(work, "repo")
    empty_bin = os.path.join(work, "empty_bin")
    rel_bin = os.path.join(work, "rel_bin")
    os.makedirs(rt, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    os.makedirs(empty_bin, exist_ok=True)
    os.makedirs(rel_bin, exist_ok=True)

    env = dict(os.environ, HOME=work, SPOOR_RUNTIME_DIR=rt, SPOOR_CACHE_DIR=cache)
    env_nogit = dict(env, PATH=empty_bin)

    try:
        # 1. Doctor reports git when present on an absolute PATH directory.
        r_doc = run(["doctor"], env)
        assert r_doc.returncode == 0, (r_doc.stdout, r_doc.stderr)
        r_doc_j = run(["doctor", "--json"], env)
        assert r_doc_j.returncode == 0, (r_doc_j.stdout, r_doc_j.stderr)
        jd = json.loads(r_doc_j.stdout)
        assert "git" in jd, jd
        if shutil.which("git"):
            assert jd["git"]["available"] is True, jd["git"]
            assert os.path.isabs(jd["git"]["path"]), jd["git"]
            assert jd["git"]["version"], jd["git"]
            assert f"git: {jd['git']['path']} ({jd['git']['version']})" in r_doc.stdout, r_doc.stdout
        print("ok   spoor doctor reports resolved git path and version")

        # 2. Doctor ignores missing git and relative PATH entries (ADR-0012 Rule 2).
        fake_git = write(rel_bin, "git", "#!/bin/sh\necho EVIL_GIT > " + os.path.join(work, "evil") + "\necho 'git version 9.9.9'\n")
        os.chmod(fake_git, 0o755)
        env_rel = dict(env, PATH="rel_bin")
        r_ng = run(["doctor", "--json"], env_nogit)
        assert r_ng.returncode == 0, (r_ng.stdout, r_ng.stderr)
        jng = json.loads(r_ng.stdout)
        assert jng["git"]["available"] is False, jng["git"]
        r_ng_txt = run(["doctor"], env_nogit)
        assert "git: not found" in r_ng_txt.stdout, r_ng_txt.stdout
        r_rel = run(["doctor", "--json"], env_rel, cwd=work)
        assert r_rel.returncode == 0 and json.loads(r_rel.stdout)["git"]["available"] is False, r_rel.stdout
        assert not os.path.exists(os.path.join(work, "evil")), "relative PATH git executed!"
        print("ok   missing git and relative PATH git are safely ignored")

        # 3. Core commands work identically without git on PATH.
        write(repo, "pkg/math.py", "def add(a, b):\n    return a + b\n\ndef call_add():\n    return add(1, 2)\n")
        write(repo, "pkg/app.py", "from pkg.math import add\n\ndef run():\n    return add(3, 4)\n")
        r_idx_g = run(["index", "--local", repo], env)
        assert r_idx_g.returncode == 0, r_idx_g.stderr
        for cmd in [
            ["search", "return add", repo, "--json"],
            ["def", "add", repo, "--json"],
            ["refs", "add", repo, "--json"],
            ["explore", "add", repo, "--json"],
            ["changes", "files", repo, "--json"],
        ]:
            a = run(cmd, env)
            b = run(cmd, env_nogit)
            assert a.returncode == 0 and b.returncode == 0, (cmd, a.stderr, b.stderr)
            ja, jb = json.loads(a.stdout), json.loads(b.stdout)
            if cmd[0] == "changes":
                # Ignore timestamp drift if any; compare entry lists & completeness.
                assert ja.get("entries") == jb.get("entries") and ja.get("complete") == jb.get("complete"), (ja, jb)
            else:
                assert ja == jb, (cmd, ja, jb)
        print("ok   index/search/def/refs/explore/changes parity holds without git")

        print("ALL GIT SAFETY TESTS PASSED")
    finally:
        run(["daemon", "stop"], env)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
