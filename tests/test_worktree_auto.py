#!/usr/bin/env python3
"""E2E tests for linked git worktree auto-indexing (#83, ADR-0013 Option A)."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BIN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("./spoor")
EXPECTED_NOTE = (
    "This worktree is being indexed, like its main checkout (`spoor index drop` to stop)."
)


def run(cmd, cwd=None, env=None, input_text=None, check=True):
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        input=input_text,
        text=True,
        capture_output=True,
        check=check,
    )


def git(repo, *args):
    env = dict(os.environ)
    env.setdefault("GIT_AUTHOR_NAME", "t")
    env.setdefault("GIT_AUTHOR_EMAIL", "t@example.com")
    env.setdefault("GIT_COMMITTER_NAME", "t")
    env.setdefault("GIT_COMMITTER_EMAIL", "t@example.com")
    return run(["git", "-C", str(repo), *args], env=env)


def make_repo(path: Path, extra_file: str = ""):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-b", "main")
    (path / "lib.py").write_text("def greet(name):\n    return f'hello {name}'\n")
    (path / "app.py").write_text("from lib import greet\n\ndef run():\n    return greet('world')\n")
    if extra_file:
        (path / extra_file).write_text("def extra_fn():\n    return 42\n")
    git(path, "add", ".")
    git(path, "commit", "-m", "init")


def base_env(rt: Path, xdg: Path, **extra):
    env = dict(os.environ)
    env.pop("SPOOR_CACHE_DIR", None)
    env["SPOOR_RUNTIME_DIR"] = str(rt)
    env["XDG_CACHE_HOME"] = str(xdg)
    env.update(extra)
    return env


def hook_session_start(cwd: Path, env: dict):
    payload = json.dumps({"cwd": str(cwd), "source": "startup", "session_id": "s1"})
    return run([BIN, "hook", "session-start", "--agent", "claude"], env=env, input_text=payload, check=False)


def wait_for_file(p: Path, timeout_s: float = 10.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if p.exists():
            return True
        time.sleep(0.05)
    return False


def wt_gitdir(wt: Path) -> Path:
    line = (wt / ".git").read_text().splitlines()[0]
    assert line.startswith("gitdir: "), line
    raw = Path(line[len("gitdir: "):])
    return raw if raw.is_absolute() else (wt / raw).resolve()


def main():
    with tempfile.TemporaryDirectory(prefix="spoor-wt83-") as td:
        tmp = Path(td)
        rt = tmp / "rt"
        xdg = tmp / "xdg"
        rt.mkdir()
        xdg.mkdir()
        env = base_env(rt, xdg)

        try:
            # 1. Happy path: indexed main checkout -> linked worktree auto-indexes via SessionStart
            main_repo = tmp / "main"
            make_repo(main_repo)
            r = run([BIN, "index", str(main_repo)], env=env)
            assert r.returncode == 0, r.stderr

            wt1 = tmp / "wt1"
            git(main_repo, "worktree", "add", "-b", "wt1", str(wt1))
            (wt1 / "only_wt1.py").write_text("from lib import greet\n\ndef wt_call():\n    return greet('wt1')\n")
            wt1_base = wt_gitdir(wt1) / "spoor" / "base.bgi"
            assert not wt1_base.exists()

            h = hook_session_start(wt1 / "subdir" if (wt1 / "subdir").exists() else wt1, env)
            assert h.returncode == 0, h.stderr
            assert EXPECTED_NOTE in h.stdout, f"missing note in {h.stdout!r}"
            assert wait_for_file(wt1_base, 10.0), "worktree base.bgi was not built in background"

            # Wait briefly for building marker removal and attach
            deadline = time.time() + 5.0
            while time.time() < deadline and (wt_gitdir(wt1) / "spoor" / "building").exists():
                time.sleep(0.05)

            c = run([BIN, "graph", "callers", "greet", str(wt1)], env=env)
            assert c.returncode == 0, c.stderr
            assert "only_wt1.py" in c.stdout, c.stdout
            assert not (wt1 / ".spoor").exists(), "must not create .spoor in linked worktree"

            # Main checkout index must not know about wt1's files
            cm = run([BIN, "graph", "callers", "greet", str(main_repo)], env=env)
            assert "only_wt1.py" not in cm.stdout, cm.stdout

            # Subdirectory inside a new linked worktree also triggers auto-index on root
            wt_sub = tmp / "wt_sub"
            git(main_repo, "worktree", "add", "-b", "wt_sub", str(wt_sub))
            (wt_sub / "pkg" / "deep").mkdir(parents=True)
            (wt_sub / "pkg" / "deep" / "m.py").write_text("def deep():\n    return 1\n")
            h_sub = hook_session_start(wt_sub / "pkg" / "deep", env)
            assert EXPECTED_NOTE in h_sub.stdout, h_sub.stdout
            assert wait_for_file(wt_gitdir(wt_sub) / "spoor" / "base.bgi", 10.0)
            print("ok   happy path (SessionStart note, background build, subdir root, main untouched)")

            # 2. Building marker makes search and graph fall back and report "the index of this worktree is being built"
            wt_bld = tmp / "wt_bld"
            git(main_repo, "worktree", "add", "-b", "wt_bld", str(wt_bld))
            bld_spoor = wt_gitdir(wt_bld) / "spoor"
            bld_spoor.mkdir(parents=True, exist_ok=True)
            (bld_spoor / "building").write_text(f"{int(time.time() * 1000)}\n")
            sb = run([BIN, "search", "greet", str(wt_bld)], env=env, check=False)
            assert "the index of this worktree is being built" in sb.stderr, sb.stderr
            gb = run([BIN, "graph", "callers", "greet", str(wt_bld)], env=env, check=False)
            # Without an Index the answer comes from the files, as for any other reason (ADR-0013 §2).
            assert gb.returncode == 0 and "callers of greet" in gb.stdout, (gb.stdout, gb.stderr)
            assert "the index of this worktree is being built" in gb.stderr, gb.stderr
            (bld_spoor / "building").unlink()
            print("ok   building marker notice on search and graph")

            # 3. MCP initialize triggers background build without corrupting stdout
            wt_mcp = tmp / "wt_mcp"
            git(main_repo, "worktree", "add", "-b", "wt_mcp", str(wt_mcp))
            init_req = json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                    "rootUri": wt_mcp.as_uri(),
                },
            }) + "\n"
            proc = subprocess.Popen(
                [BIN, "mcp"],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(init_req)
            proc.stdin.flush()
            resp_line = proc.stdout.readline()
            resp = json.loads(resp_line)
            assert resp.get("id") == 1 and "result" in resp, resp_line
            assert wait_for_file(wt_gitdir(wt_mcp) / "spoor" / "base.bgi", 10.0), "MCP warmup did not build worktree"
            proc.stdin.close()
            proc.wait(timeout=5)
            print("ok   MCP initialize triggers background worktree index")

            # 4. Five opt-outs: none builds an index
            # 4a. SPOOR_WORKTREE_INDEX=0
            wt_env0 = tmp / "wt_env0"
            git(main_repo, "worktree", "add", "-b", "wt_env0", str(wt_env0))
            h0 = hook_session_start(wt_env0, base_env(rt, xdg, SPOOR_WORKTREE_INDEX="0"))
            assert EXPECTED_NOTE not in h0.stdout, h0.stdout
            time.sleep(0.3)
            assert not (wt_gitdir(wt_env0) / "spoor" / "base.bgi").exists()

            # 4b. After `spoor index drop` in worktree (both after build and before build)
            d1 = run([BIN, "index", "drop", str(wt1)], env=env)
            assert d1.returncode == 0, d1.stderr
            assert not wt1_base.exists()
            assert (wt_gitdir(wt1) / "spoor" / "dropped").exists()
            hd1 = hook_session_start(wt1, env)
            assert EXPECTED_NOTE not in hd1.stdout, hd1.stdout
            time.sleep(0.3)
            assert not wt1_base.exists()

            wt_pre_drop = tmp / "wt_pre_drop"
            git(main_repo, "worktree", "add", "-b", "wt_pre_drop", str(wt_pre_drop))
            dp = run([BIN, "index", "drop", str(wt_pre_drop)], env=env)
            assert dp.returncode == 0, dp.stderr
            hp = hook_session_start(wt_pre_drop, env)
            assert EXPECTED_NOTE not in hp.stdout, hp.stdout
            time.sleep(0.3)
            assert not (wt_gitdir(wt_pre_drop) / "spoor" / "base.bgi").exists()

            # 4c. Main unwatched
            u = run([BIN, "index", "unwatch", str(main_repo)], env=env)
            assert u.returncode == 0, u.stderr
            wt_unwatch = tmp / "wt_unwatch"
            git(main_repo, "worktree", "add", "-b", "wt_unwatch", str(wt_unwatch))
            hu = hook_session_start(wt_unwatch, env)
            assert EXPECTED_NOTE not in hu.stdout, hu.stdout
            time.sleep(0.3)
            assert not (wt_gitdir(wt_unwatch) / "spoor" / "base.bgi").exists()
            run([BIN, "index", "watch", str(main_repo)], env=env)

            # 4d. Main not indexed
            unidx_main = tmp / "unidx_main"
            make_repo(unidx_main)
            wt_unidx = tmp / "wt_unidx"
            git(unidx_main, "worktree", "add", "-b", "wt_unidx", str(wt_unidx))
            hui = hook_session_start(wt_unidx, env)
            assert EXPECTED_NOTE not in hui.stdout, hui.stdout
            time.sleep(0.3)
            assert not (wt_gitdir(wt_unidx) / "spoor" / "base.bgi").exists()

            # 4e. Bare repository
            bare_repo = tmp / "bare.git"
            git(main_repo, "clone", "--bare", str(main_repo), str(bare_repo))
            wt_bare = tmp / "wt_bare"
            git(bare_repo, "worktree", "add", "--detach", str(wt_bare), "HEAD")
            hb = hook_session_start(wt_bare, env)
            assert EXPECTED_NOTE not in hb.stdout, hb.stdout
            time.sleep(0.3)
            assert not (wt_gitdir(wt_bare) / "spoor" / "base.bgi").exists()
            print("ok   all 5 opt-outs produce no index")

            # 5. 20 sequential worktrees (> default SPOOR_MAX_WATCHED_REPOS=16): no hang, no error, right answers
            wts = []
            for i in range(20):
                w = tmp / f"seq_wt_{i}"
                git(main_repo, "worktree", "add", "-b", f"seq-{i}", str(w))
                (w / f"marker_{i}.py").write_text(f"from lib import greet\n\ndef call_{i}():\n    return greet('{i}')\n")
                hw = hook_session_start(w, env)
                assert hw.returncode == 0, hw.stderr
                assert EXPECTED_NOTE in hw.stdout, hw.stdout
                wts.append((i, w))
            for i, w in wts:
                assert wait_for_file(wt_gitdir(w) / "spoor" / "base.bgi", 20.0), f"seq_wt_{i} not built"
            for i, w in wts:
                deadline = time.time() + 5.0
                while time.time() < deadline and (wt_gitdir(w) / "spoor" / "building").exists():
                    time.sleep(0.05)
                cs = run([BIN, "graph", "callers", "greet", str(w)], env=env)
                assert cs.returncode == 0, cs.stderr
                assert f"marker_{i}.py" in cs.stdout, f"seq_wt_{i}: {cs.stdout}"
            print("ok   20 sequential worktrees built and answered accurately")
        finally:
            run([BIN, "daemon", "stop"], env=env, check=False)

    print("ALL WORKTREE AUTO-INDEX TESTS PASSED")


if __name__ == "__main__":
    main()
