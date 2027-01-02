#!/usr/bin/env python3
"""Verify daemon, --no-daemon, and --scan route parity across covered folders,
ignored/left-out folders, nested linked worktrees, and linked worktrees outside
the repo (#84, #78, #79)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BIN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("./spoor")


def run(cmd, cwd=None, env=None, check=True):
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, encoding="utf-8", capture_output=True, check=check)


def git(repo: Path, *args):
    env = dict(os.environ)
    env.setdefault("GIT_AUTHOR_NAME", "t")
    env.setdefault("GIT_AUTHOR_EMAIL", "t@example.com")
    env.setdefault("GIT_COMMITTER_NAME", "t")
    env.setdefault("GIT_COMMITTER_EMAIL", "t@example.com")
    return run(["git", "-C", str(repo), *args], env=env)


def norm_json(text: str) -> dict:
    data = json.loads(text)
    files = []
    for f in data.get("files", []):
        files.append((f.get("path"), [(m.get("line"), m.get("text")) for m in f.get("matches", [])]))
    files.sort()
    return {"files": files, "total": data.get("total")}


def check_parity(label: str, pattern: str, target: Path, env: dict, extra_args=()):
    outs = {}
    for route, flags in [
        ("daemon", []),
        ("disk", ["--no-daemon"]),
        ("scan", ["--scan"]),
    ]:
        r = run(
            [BIN, "search", pattern, str(target), "--json", "--budget", "0", *extra_args, *flags],
            env=env,
            check=False,
        )
        assert r.returncode in (0, 1), f"{label} {route}: rc={r.returncode} stderr={r.stderr}"
        if route == "scan":
            assert r.stdout.strip(), f"{label} scan empty stdout"
        outs[route] = norm_json(r.stdout)
        if "left-out" in label and route in ("daemon", "disk"):
            assert "leaves out" in r.stderr.lower() or "left out" in r.stderr.lower(), (
                f"{label} {route}: expected left-out explanation in stderr, got {r.stderr!r}"
            )
    assert outs["daemon"] == outs["disk"] == outs["scan"], (
        f"route parity mismatch on {label}:\n"
        f"  daemon={outs['daemon']}\n"
        f"  disk={outs['disk']}\n"
        f"  scan={outs['scan']}"
    )
    print(f"ok   {label} ({len(outs['daemon']['files'])} files)")


def main():
    with tempfile.TemporaryDirectory(prefix="spoor-parity-", ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        rt = tmp / "rt"
        xdg = tmp / "xdg"
        rt.mkdir()
        xdg.mkdir()
        env = dict(os.environ)
        env.pop("SPOOR_CACHE_DIR", None)
        env["SPOOR_RUNTIME_DIR"] = str(rt)
        env["XDG_CACHE_HOME"] = str(xdg)

        repo = tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        (repo / ".gitignore").write_text("ignored_pkg/\n.claude/\n")
        (repo / "src").mkdir()
        (repo / "src" / "app.py").write_text("def parity_token():\n    return 'main_src'\n")
        (repo / "src" / "sub").mkdir()
        (repo / "src" / "sub" / "helper.py").write_text("from src.app import parity_token\nx = parity_token()\n")
        (repo / "ignored_pkg").mkdir()
        (repo / "ignored_pkg" / "dep.py").write_text("def parity_token():\n    return 'ignored'\n")
        (repo / "node_modules").mkdir()
        (repo / "node_modules" / "lib.js").write_text("function parity_token() { return 'noise'; }\n")
        git(repo, "add", ".gitignore", "src")
        git(repo, "commit", "-m", "init")

        # Nested linked worktree (both visible and under ignored .claude/worktrees/)
        nested_wt = repo / "wt_inside"
        git(repo, "worktree", "add", "-b", "nested", str(nested_wt))
        (nested_wt / "src" / "nested_only.py").write_text("def parity_token():\n    return 'nested'\n")

        dot_wt = repo / ".claude" / "worktrees" / "agent"
        git(repo, "worktree", "add", "-b", "dotwt", str(dot_wt))
        (dot_wt / "src" / "dot_only.py").write_text("def parity_token():\n    return 'dotwt'\n")

        # External linked worktree outside the repo
        ext_wt = tmp / "ext_wt"
        git(repo, "worktree", "add", "-b", "extwt", str(ext_wt))
        (ext_wt / "src" / "ext_only.py").write_text("def parity_token():\n    return 'extwt'\n")

        try:
            r = run([BIN, "index", str(repo)], env=env)
            assert r.returncode == 0, r.stderr

            # Covered root & subdir
            check_parity("covered root", "parity_token", repo, env)
            check_parity("covered subdir", "parity_token", repo / "src" / "sub", env)
            check_parity("covered root --include-noise", "parity_token", repo, env, ["--include-noise"])

            # Left-out / ignored / noise folders
            check_parity("left-out ignored folder", "parity_token", repo / "ignored_pkg", env)
            check_parity("left-out noise folder", "parity_token", repo / "node_modules", env)

            # Nested worktrees (unindexed on their own; must match across routes and never see main index)
            check_parity("nested worktree (visible)", "parity_token", nested_wt, env)
            check_parity("nested worktree (under .claude/worktrees)", "parity_token", dot_wt, env)

            # External worktree (both before and after indexing it)
            check_parity("external worktree (unindexed)", "parity_token", ext_wt, env)
            r_ext = run([BIN, "index", str(ext_wt)], env=env)
            assert r_ext.returncode == 0, r_ext.stderr
            check_parity("external worktree (indexed)", "parity_token", ext_wt, env)
            check_parity("external worktree subdir (indexed)", "parity_token", ext_wt / "src", env)
            check_parity("covered root after ext indexed", "parity_token", repo, env)
        finally:
            run([BIN, "daemon", "stop"], env=env, check=False)

    print("ALL ROUTE PARITY TESTS PASSED")


if __name__ == "__main__":
    main()
