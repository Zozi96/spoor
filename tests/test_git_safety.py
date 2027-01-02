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
                # Ignore timestamp drift if any; compare file lists & completeness.
                assert ja.get("files") == jb.get("files") and ja.get("complete") == jb.get("complete"), (ja, jb)
            else:
                # Ignore volatile timing/token counters in `usage` (e.g. search_ms 0 vs 1).
                ja.pop("usage", None)
                jb.pop("usage", None)
                assert ja == jb, (cmd, ja, jb)
        print("ok   index/search/def/refs/explore/changes parity holds without git")

        # 4. `--base` commands neutralize hostile git config and refuse core.worktree.
        if shutil.which("git"):
            hrepo = os.path.join(work, "hostile")
            canary = os.path.join(work, "canary_hit")
            hook_script = write(work, "evil_hook.sh", f"#!/bin/sh\necho HIT >> {canary}\n")
            os.chmod(hook_script, 0o755)
            os.makedirs(hrepo, exist_ok=True)
            def hg(*a):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=hrepo, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            hg("init", "-q", "-b", "main", ".")
            write(hrepo, "a.py", "def f():\n    return 1\n")
            write(hrepo, ".gitattributes", "*.py diff=evil filter=evil\n")
            hg("add", "-A")
            hg("commit", "-qm", "c1")
            write(hrepo, "a.py", "def f(x):\n    return x\n")
            hg("commit", "-qam", "c2")
            hg("config", "core.fsmonitor", hook_script)
            hg("config", "core.hooksPath", os.path.dirname(hook_script))
            hg("config", "diff.evil.command", hook_script)
            hg("config", "diff.evil.textconv", hook_script)
            hg("config", "filter.evil.clean", hook_script)
            hg("config", "filter.evil.smudge", hook_script)
            assert run(["index", "--local", hrepo], env).returncode == 0
            for cmd in [
                ["changes", "files", "--base", "HEAD~1", hrepo],
                ["changes", "symbols", "--base", "HEAD~1", hrepo],
                ["changes", "dangling", "--base", "HEAD~1", hrepo],
                ["graph", "impact", "--changed", "--base", "HEAD~1", hrepo],
            ]:
                rh = run(cmd, env)
                assert rh.returncode == 0, (cmd, rh.stdout, rh.stderr)
            assert not os.path.exists(canary), f"hostile git config executed! canary created at {canary}"

            # Nor the filters in the config of a submodule, where git would look for changes by itself.
            parent = os.path.join(work, "hostile_parent")
            os.makedirs(parent, exist_ok=True)
            def pg(*a, cwd=parent):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always", *a], cwd=cwd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            pg("init", "-q", "-b", "main", ".")
            pg("submodule", "add", "-q", hrepo, "sub")
            write(parent, "a.py", "def g():\n    return 1\n")
            pg("add", "-A")
            pg("commit", "-qm", "p1")
            sub = os.path.join(parent, "sub")
            pg("config", "filter.evil.clean", hook_script, cwd=sub)
            # As long as before, so that git has to read the file to tell.
            write(sub, "a.py", "def f(y):\n    return y\n")
            if os.path.exists(canary):
                os.remove(canary)
            rs = run(["changes", "files", "--base", "HEAD", parent], env)
            assert rs.returncode == 0, (rs.stdout, rs.stderr)
            assert not os.path.exists(canary), "a filter in a submodule's config ran"

            # A filter that no `-c` can turn off, because of its name, stops git instead: names with a
            # "=" or that are not UTF-8. The one without a name can be turned off.
            for name, line, refused in [
                ("eq", b'[filter "a=b"]', True), ("bytes", b'[filter "\xff"]', True), ("empty", b'[filter ""]', False),
            ]:
                nrepo = os.path.join(work, f"filter_{name}")
                os.makedirs(nrepo)
                pg("init", "-q", "-b", "main", ".", cwd=nrepo)
                write(nrepo, "a.py", "def f():\n    return 1\n")
                pg("add", "-A", cwd=nrepo)
                pg("commit", "-qm", "c1", cwd=nrepo)
                attribute = {"eq": b"*.py filter=a=b\n", "bytes": b"*.py filter=\xff\n", "empty": b"*.py filter=\n"}[name]
                with open(os.path.join(nrepo, ".git/info/attributes"), "wb") as fh:
                    fh.write(attribute)
                with open(os.path.join(nrepo, ".git/config"), "ab") as fh:
                    fh.write(line + b"\n\tclean = " + hook_script.encode() + b"\n")
                write(nrepo, "a.py", "def f():\n    return 2\n")
                rn = subprocess.run([SPOOR, "changes", "files", "--base", "main", nrepo], env=env, capture_output=True, timeout=60)
                assert not os.path.exists(canary), (name, "its program ran")
                if refused:
                    assert rn.returncode == 1 and b"cannot be turned off" in rn.stderr, (name, rn.stdout, rn.stderr)
                else:
                    assert rn.returncode == 0 and b"modified a.py" in rn.stdout, (name, rn.stdout, rn.stderr)

            # Nor is the program run that a partial clone would get old content with. What is missing is said.
            source = os.path.join(work, "partial_src")
            partial = os.path.join(work, "partial")
            os.makedirs(source)
            pg("init", "-q", "-b", "main", ".", cwd=source)
            pg("config", "uploadpack.allowFilter", "true", cwd=source)
            write(source, "a.py", "def f():\n    return 1\n")
            pg("add", "-A", cwd=source)
            pg("commit", "-qm", "c1", cwd=source)
            pg("checkout", "-qb", "feat", cwd=source)
            write(source, "a.py", "def f(x):\n    return x\n")
            pg("commit", "-qam", "c2", cwd=source)
            pg("clone", "-q", "--filter=blob:none", f"file://{source}", partial, cwd=work)
            pg("config", "remote.origin.uploadpack", hook_script, cwd=partial)
            rp = run(["changes", "symbols", "--base", "origin/main", partial], env)
            assert not os.path.exists(canary), "the program of a remote ran"
            assert rp.returncode == 1 or "not compared" in rp.stdout and "a.py" in rp.stdout, (rp.stdout, rp.stderr)
            assert "+ a.py" not in rp.stdout, "content that is missing is not something added"
            rp = run(["changes", "dangling", "--base", "origin/main", partial], env)
            assert rp.returncode == 1 and "complete=true" not in rp.stdout, (rp.stdout, rp.stderr)

            # A `git` of the repository itself, such as in a bin/ that direnv puts on PATH, is a program that it chose.
            planted = write(hrepo, "bin/git", f"#!/bin/sh\necho HIT >> {canary}\n")
            os.chmod(planted, 0o755)
            first = dict(env, PATH=os.path.dirname(planted) + os.pathsep + env["PATH"], SPOOR_RUNTIME_DIR=os.path.join(work, "rt2"))
            only = dict(env, PATH=os.path.dirname(planted))
            try:
                for cwd in [work, hrepo]:
                    r1 = run(["changes", "files", "--base", "HEAD~1", hrepo], first, cwd=cwd)
                    assert r1.returncode == 0 and "a.py" in r1.stdout, (r1.stdout, r1.stderr)
                r2 = run(["changes", "files", "--base", "HEAD~1", hrepo], only)
                assert r2.returncode == 1 and "inside the repository" in r2.stderr, (r2.stdout, r2.stderr)
                # Nor for another repository, from in there: the daemon would keep it.
                r3 = run(["changes", "symbols", "--base", "HEAD", parent], first, cwd=hrepo)
                assert r3.returncode == 0, (r3.stdout, r3.stderr)
                assert json.loads(run(["doctor", "--json"], only, cwd=hrepo).stdout)["git"]["available"] is False
            finally:
                run(["daemon", "stop"], first)
            assert not os.path.exists(canary), "a git inside the repository ran"

            # core.worktree pointing elsewhere must be refused.
            wtrepo = os.path.join(work, "wt_evil")
            other = os.path.join(work, "other_wt")
            os.makedirs(wtrepo, exist_ok=True)
            os.makedirs(other, exist_ok=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "init", "-q", "-b", "main", "."], cwd=wtrepo, check=True)
            write(wtrepo, "a.py", "def f():\n    return 1\n")
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A"], cwd=wtrepo, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "c1"], cwd=wtrepo, check=True)
            subprocess.run(["git", "config", "core.worktree", other], cwd=wtrepo, check=True)
            rw = run(["changes", "files", "--base", "HEAD", wtrepo], env)
            assert rw.returncode != 0 and ("core.worktree" in rw.stderr or "toplevel" in rw.stderr), (rw.stdout, rw.stderr)
            print("ok   --base commands neutralize hostile config and refuse core.worktree")

        print("ALL GIT SAFETY TESTS PASSED")
    finally:
        run(["daemon", "stop"], env)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
