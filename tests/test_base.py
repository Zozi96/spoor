#!/usr/bin/env python3
"""E2E tests for `--base <ref>` on `changes` and `graph impact --changed` (#89)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

SPOOR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./spoor")


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def git(cwd, *args, env=None):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    r = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    assert r.returncode == 0, (cmd, r.stdout, r.stderr)
    return r.stdout.strip()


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


def mcp_calls(env, calls):
    proc = subprocess.Popen(
        [SPOOR, "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    proc.stdin.write(json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test_base", "version": "1"}},
    }) + "\n")
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    for idx, (name, args) in enumerate(calls, start=2):
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": idx, "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }) + "\n")
    proc.stdin.flush()
    init_r = json.loads(proc.stdout.readline())
    assert init_r["id"] == 1 and "result" in init_r, init_r
    out = []
    for idx in range(2, 2 + len(calls)):
        r = json.loads(proc.stdout.readline())
        assert r["id"] == idx, r
        out.append(r["result"])
    proc.stdin.close()
    assert proc.wait(timeout=30) == 0
    return out


def init_repo(path):
    os.makedirs(path, exist_ok=True)
    git(path, "init", "-q", "-b", "main", ".")
    return path


def main():
    work = tempfile.mkdtemp(prefix="spoor-base-test-")
    rt = os.path.join(work, "rt")
    cache = os.path.join(work, "cache")
    empty_bin = os.path.join(work, "empty_bin")
    os.makedirs(rt, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    os.makedirs(empty_bin, exist_ok=True)

    env = dict(os.environ, HOME=work, SPOOR_RUNTIME_DIR=rt, SPOOR_CACHE_DIR=cache)
    env_nogit = dict(env, PATH=empty_bin)

    try:
        # 1. branch.sh scenario over CLI (daemon + --no-daemon) and MCP.
        repo = init_repo(os.path.join(work, "branch_repo"))
        write(repo, "lib.py", "def helper(x):\n    return x\n\ndef old_name():\n    return 1\n")
        write(repo, "app.py", "from lib import helper, old_name\n\ndef main():\n    return helper(1) + old_name()\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "init")
        mb_main = git(repo, "rev-parse", "HEAD")
        mb_short = mb_main[:7]
        # Set origin/HEAD for the without---base branch hint test.
        git(repo, "update-ref", "refs/remotes/origin/main", mb_main)
        git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(repo, "checkout", "-qb", "feat")
        write(repo, "lib.py", "def helper(x, y):\n    return x + y\n\ndef new_name():\n    return 1\n")
        git(repo, "commit", "-qam", "change a signature and rename a function")
        # Wait briefly so daemon watch start timestamp is strictly after feat commit mtime.
        time.sleep(1.1)
        r_idx = run(["index", "--local", repo], env)
        assert r_idx.returncode == 0, r_idx.stderr

        # Without --base: must say complete since HH:MM and emit branch hint.
        r_nobase = run(["changes", "files", repo], env)
        assert r_nobase.returncode == 0, (r_nobase.stdout, r_nobase.stderr)
        assert re.search(r"complete since \d\d:\d\d", r_nobase.stdout), r_nobase.stdout
        assert re.search(r"only changes since \d\d:\d\d are known; for the whole branch, add --base main", r_nobase.stdout), r_nobase.stdout
        print("ok   without --base reports 'complete since HH:MM' and branch hint")

        # CLI with --base main (daemon and --no-daemon).
        hdr_expected = f"compared with main (merge base {mb_short}) and the files on disk"
        for extra in [[], ["--no-daemon"]]:
            rf = run(["changes", "files", "--base", "main", repo, *extra], env)
            assert rf.returncode == 0, (extra, rf.stdout, rf.stderr)
            assert rf.stdout.splitlines()[0] == hdr_expected, (extra, rf.stdout)
            assert "lib.py" in rf.stdout, rf.stdout

            rfj = run(["changes", "files", "--base", "main", "--json", repo, *extra], env)
            assert rfj.returncode == 0, rfj.stderr
            jf = json.loads(rfj.stdout)
            assert jf["base"] == "main" and jf["merge_base"] == mb_main, jf

            rs = run(["changes", "symbols", "--base", "main", repo, *extra], env)
            assert rs.returncode == 0, (extra, rs.stdout, rs.stderr)
            assert rs.stdout.splitlines()[0] == hdr_expected, (extra, rs.stdout)
            assert "helper" in rs.stdout and "old_name" in rs.stdout and "new_name" in rs.stdout, rs.stdout

            rsj = run(["changes", "symbols", "--base", "main", "--json", repo, *extra], env)
            assert rsj.returncode == 0, rsj.stderr
            js = json.loads(rsj.stdout)
            assert js["base"] == "main" and js["merge_base"] == mb_main, js
            sig_names = {x["name"] for x in js.get("signature_changed", [])}
            del_names = {x["name"] for x in js.get("deleted", [])}
            add_names = {x["name"] for x in js.get("added", [])}
            assert "helper" in sig_names, js
            assert "old_name" in del_names, js
            assert "new_name" in add_names, js

            rd = run(["changes", "dangling", "--base", "main", repo, *extra], env)
            assert rd.returncode == 1, (extra, rd.stdout, rd.stderr)
            assert rd.stdout.splitlines()[0] == hdr_expected, (extra, rd.stdout)
            assert "app.py" in rd.stdout and "old_name" in rd.stdout, rd.stdout

            ri = run(["graph", "impact", "--changed", "--base", "main", repo, *extra], env)
            assert ri.returncode == 0, (extra, ri.stdout, ri.stderr)
            assert ri.stdout.splitlines()[0] == hdr_expected, (extra, ri.stdout)
            assert "app.py" in ri.stdout and "old_name" in ri.stdout and "main" in ri.stdout, ri.stdout

            rij = run(["graph", "impact", "--changed", "--base", "main", "--json", repo, *extra], env)
            assert rij.returncode == 0, rij.stderr
            ji = json.loads(rij.stdout)
            assert ji["base"] == "main" and ji["merge_base"] == mb_main, ji
            assert any(g["file"] == "app.py" and g["target"] == "old_name" for g in ji.get("gone_refs", [])), ji
        print("ok   branch.sh CLI (daemon + --no-daemon) matches right answers")

        # MCP with base="main".
        mres = mcp_calls(env, [
            ("workspace_changes", {"mode": "files", "path": repo, "base": "main"}),
            ("workspace_changes", {"mode": "symbols", "path": repo, "base": "main", "json": True}),
            ("workspace_changes", {"mode": "dangling", "path": repo, "base": "main"}),
            ("graph", {"mode": "impact", "path": repo, "changed": True, "base": "main", "json": True}),
            ("graph", {"mode": "impact", "path": repo, "changed": False, "base": "main"}),
        ])
        assert not mres[0]["isError"] and hdr_expected in mres[0]["content"][0]["text"], mres[0]
        mjs = json.loads(mres[1]["content"][0]["text"])
        assert mjs["base"] == "main" and mjs["merge_base"] == mb_main, mjs
        assert "helper" in {x["name"] for x in mjs.get("signature_changed", [])}, mjs
        assert "app.py" in mres[2]["content"][0]["text"] and "old_name" in mres[2]["content"][0]["text"], mres[2]
        mji = json.loads(mres[3]["content"][0]["text"])
        assert any(g["file"] == "app.py" and g["target"] == "old_name" for g in mji.get("gone_refs", [])), mji
        assert mres[4]["isError"] is True, mres[4]
        print("ok   branch.sh MCP matches right answers")

        # 2. Delete-only branch (no helper signature change) -> impact --changed --base main still surfaces app.py.
        del_repo = init_repo(os.path.join(work, "del_only"))
        write(del_repo, "lib.py", "def old_name():\n    return 1\n\ndef stay():\n    return 2\n")
        write(del_repo, "app.py", "from lib import old_name\n\ndef caller():\n    return old_name()\n")
        git(del_repo, "add", "-A")
        git(del_repo, "commit", "-qm", "init")
        git(del_repo, "checkout", "-qb", "del-feat")
        write(del_repo, "lib.py", "def stay():\n    return 2\n")
        git(del_repo, "commit", "-qam", "delete old_name only")
        assert run(["index", "--local", del_repo], env).returncode == 0
        rdi = run(["graph", "impact", "--changed", "--base", "main", "--json", del_repo], env)
        assert rdi.returncode == 0, (rdi.stdout, rdi.stderr)
        jdi = json.loads(rdi.stdout)
        assert any(g["file"] == "app.py" and g["target"] == "old_name" for g in jdi.get("gone_refs", [])), jdi
        print("ok   delete-only branch surfaces referencing file via gone_refs in impact")

        # 3. Advancing main after fork does NOT show up in --base main.
        git(repo, "checkout", "-q", "main")
        write(repo, "on_main_only.py", "def main_only_fn():\n    return 42\n")
        git(repo, "add", "on_main_only.py")
        git(repo, "commit", "-qm", "advance main")
        git(repo, "checkout", "-q", "feat")
        r_adv = run(["changes", "files", "--base", "main", repo], env)
        assert r_adv.returncode == 0 and "on_main_only.py" not in r_adv.stdout, r_adv.stdout
        assert r_adv.stdout.splitlines()[0] == hdr_expected, r_adv.stdout
        print("ok   changes made on advancing main do not leak into merge-base comparison")

        # 4. Unstaged, staged, and untracked files all appear; moved fn is NOT dangling; pure file rename has no signature_changed or dangling.
        mv_repo = init_repo(os.path.join(work, "move_rename"))
        write(mv_repo, "a.py", "def moved_fn(x):\n    return x + 1\n")
        write(mv_repo, "orig.py", "def pure_fn(a, b):\n    return a * b\n")
        write(mv_repo, "use.py", "from a import moved_fn\n\ndef f():\n    return moved_fn(2)\n")
        write(mv_repo, "tracked_u.py", "def u():\n    return 1\n")
        write(mv_repo, "tracked_s.py", "def s():\n    return 1\n")
        git(mv_repo, "add", "-A")
        git(mv_repo, "commit", "-qm", "init")
        git(mv_repo, "checkout", "-qb", "mv")
        # Move moved_fn from a.py to b.py (not dangling).
        write(mv_repo, "a.py", "\n")
        write(mv_repo, "b.py", "def moved_fn(x):\n    return x + 1\n")
        # Pure rename orig.py -> renamed.py (no body change).
        git(mv_repo, "mv", "orig.py", "renamed.py")
        git(mv_repo, "add", "a.py", "b.py")
        git(mv_repo, "commit", "-qm", "move and rename")
        # Staged change, unstaged change, untracked file.
        write(mv_repo, "tracked_s.py", "def s(x):\n    return x\n")
        git(mv_repo, "add", "tracked_s.py")
        write(mv_repo, "tracked_u.py", "def u(y):\n    return y\n")
        write(mv_repo, "brand_new.py", "def brand():\n    return 9\n")
        assert run(["index", "--local", mv_repo], env).returncode == 0
        rmf = run(["changes", "files", "--base", "main", mv_repo], env)
        assert rmf.returncode == 0, rmf.stderr
        for name in ["a.py", "b.py", "orig.py", "renamed.py", "tracked_s.py", "tracked_u.py", "brand_new.py"]:
            assert name in rmf.stdout, (name, rmf.stdout)
        rms = run(["changes", "symbols", "--base", "main", "--json", mv_repo], env)
        assert rms.returncode == 0, rms.stderr
        jms = json.loads(rms.stdout)
        sig_set = {x["name"] for x in jms.get("signature_changed", [])}
        assert "pure_fn" not in sig_set and "moved_fn" not in sig_set, jms
        assert "s" in sig_set and "u" in sig_set, jms
        assert "brand" in {x["name"] for x in jms.get("added", [])}, jms
        rmd = run(["changes", "dangling", "--base", "main", "--json", mv_repo], env)
        assert rmd.returncode == 0, (rmd.stdout, rmd.stderr)
        jmd = json.loads(rmd.stdout)
        assert len(jmd.get("dangling", [])) == 0, jmd
        print("ok   moved fn not dangling, pure rename has no sig change/dangling, staged/unstaged/untracked included")

        # 5. Error cases: bad ref, leading '-', orphan branch, shallow clone, no git (with daemon running!), missing --changed.
        r_bad = run(["changes", "files", "--base", "does-not-exist", repo], env)
        assert r_bad.returncode != 0 and r_bad.stderr.strip(), (r_bad.stdout, r_bad.stderr)
        r_dash = run(["changes", "files", "--base", "-n", repo], env)
        assert r_dash.returncode != 0 and r_dash.stderr.strip(), (r_dash.stdout, r_dash.stderr)
        r_noch = run(["graph", "impact", "--base", "main", repo], env)
        assert r_noch.returncode == 2, (r_noch.stdout, r_noch.stderr)

        # Orphan branch (no common ancestor).
        git(repo, "checkout", "-q", "--orphan", "orphan_br")
        write(repo, "orphan.py", "def only_here():\n    return 0\n")
        git(repo, "add", "orphan.py")
        git(repo, "commit", "-qm", "orphan")
        r_orp = run(["changes", "files", "--base", "main", repo], env)
        assert r_orp.returncode != 0 and r_orp.stderr.strip(), (r_orp.stdout, r_orp.stderr)
        git(repo, "checkout", "-q", "feat")

        # Shallow clone without merge base.
        full_src = init_repo(os.path.join(work, "shallow_src"))
        write(full_src, "f.py", "def a():\n    return 1\n")
        git(full_src, "add", "-A"); git(full_src, "commit", "-qm", "c1")
        git(full_src, "checkout", "-qb", "side")
        write(full_src, "f.py", "def a():\n    return 2\n")
        git(full_src, "commit", "-qam", "c2")
        write(full_src, "f.py", "def a():\n    return 3\n")
        git(full_src, "commit", "-qam", "c3")
        git(full_src, "checkout", "-q", "main")
        write(full_src, "m.py", "def m():\n    return 1\n")
        git(full_src, "add", "-A"); git(full_src, "commit", "-qm", "m2")
        shallow_dst = os.path.join(work, "shallow_dst")
        subprocess.run(
            ["git", "clone", "-q", "--depth=1", "--no-single-branch", f"file://{full_src}", shallow_dst],
            check=True,
        )
        git(shallow_dst, "checkout", "-q", "side")
        r_sh = run(["changes", "files", "--base", "main", shallow_dst], env)
        assert r_sh.returncode != 0 and r_sh.stderr.strip(), (r_sh.stdout, r_sh.stderr)

        # No git on PATH (even while daemon with git is already running!).
        for cmd in [
            ["changes", "files", "--base", "main", repo],
            ["changes", "symbols", "--base", "main", repo],
            ["changes", "dangling", "--base", "main", repo],
            ["graph", "impact", "--changed", "--base", "main", repo],
        ]:
            rng = run(cmd, env_nogit)
            assert rng.returncode != 0, (cmd, rng.stdout, rng.stderr)
            combined = rng.stdout + rng.stderr
            assert "git is not installed" in combined, (cmd, combined)
        print("ok   error cases (bad ref, leading '-', orphan, shallow, no git with live daemon, missing --changed)")

        # 6. Linked worktree with --base main.
        wt_path = os.path.join(work, "linked_wt")
        git(repo, "worktree", "add", "-q", "-b", "wt-feat", wt_path, "main")
        write(wt_path, "wt_new.py", "def wt_helper():\n    return 7\n")
        assert run(["index", "--local", wt_path], env).returncode == 0
        r_wt = run(["changes", "symbols", "--base", "main", "--json", wt_path], env)
        assert r_wt.returncode == 0, (r_wt.stdout, r_wt.stderr)
        jwt = json.loads(r_wt.stdout)
        assert "wt_helper" in {x["name"] for x in jwt.get("added", [])}, jwt
        print("ok   linked worktree supports --base main")

        # 7. Git submodule with --base main.
        sub_src = init_repo(os.path.join(work, "sub_src"))
        write(sub_src, "s.py", "def sub_fn(a):\n    return a\n")
        git(sub_src, "add", "-A"); git(sub_src, "commit", "-qm", "sub init")
        parent = init_repo(os.path.join(work, "parent_repo"))
        subprocess.run(
            ["git", "-c", "protocol.file.allow=always", "-c", "user.name=t", "-c", "user.email=t@example.com",
             "submodule", "add", "-q", sub_src, "deps/sub"],
            cwd=parent, check=True,
        )
        git(parent, "commit", "-qm", "add sub")
        sub_dir = os.path.join(parent, "deps/sub")
        git(sub_dir, "checkout", "-qb", "sub-feat")
        write(sub_dir, "s.py", "def sub_fn(a, b):\n    return a + b\n")
        git(sub_dir, "commit", "-qam", "sub sig change")
        assert run(["index", "--local", sub_dir], env).returncode == 0
        r_sub = run(["changes", "symbols", "--base", "main", "--json", sub_dir], env)
        assert r_sub.returncode == 0, (r_sub.stdout, r_sub.stderr)
        jsub = json.loads(r_sub.stdout)
        assert "sub_fn" in {x["name"] for x in jsub.get("signature_changed", [])}, jsub
        print("ok   git submodule supports --base main")

        # 8. Filenames with spaces, quotes, and leading/embedded newlines.
        sp_repo = init_repo(os.path.join(work, "special_names"))
        names = ['with space.py', 'quote"name.py', 'line\nbreak.py', '\nlead.py']
        for n in names:
            write(sp_repo, n, "def ok_fn():\n    return 1\n")
        git(sp_repo, "add", "-A"); git(sp_repo, "commit", "-qm", "special init")
        git(sp_repo, "checkout", "-qb", "sp-feat")
        for n in names:
            write(sp_repo, n, "def ok_fn(x):\n    return x\n")
        git(sp_repo, "commit", "-qam", "modify special names")
        r_spf = run(["changes", "files", "--base", "main", "--json", sp_repo], env)
        assert r_spf.returncode == 0, (r_spf.stdout, r_spf.stderr)
        jspf = json.loads(r_spf.stdout)
        found_paths = {e["rel"] for e in jspf.get("files", [])}
        for n in names:
            assert n in found_paths, (n, found_paths)
        print("ok   filenames with spaces, quotes, and newlines round-trip cleanly")

        print("ALL BASE COMPARISON TESTS PASSED")
    finally:
        run(["daemon", "stop"], env)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
