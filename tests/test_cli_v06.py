#!/usr/bin/env python3
"""End-to-end checks for ADR-0011 CLI contract (issues #54, #55):
- Operational JSON schemas: spoor.status/v1, spoor.index/v1, spoor.daemon/v1, spoor.doctor/v1
- Generated shell completions (bash, zsh, fish, powershell) with zero hidden/deprecated leakage
- Dual-mode color rules (--color, NO_COLOR, CLICOLOR_FORCE, never ANSI in --json or -l)
- Removed v0.6 deprecated shims exit 2 with nested hints; --max-tokens remains a silent alias
- Canonical `changes dangling` linter exit codes (0/1) vs rejected `--mode dangling` (2)
- Unified `--since` (2h, ISO date, raw ms)
- Hook-suggested CLI commands execute cleanly with zero deprecation warnings
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

SPOOR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./spoor")


def run(args, env=None, cwd=None, stdin_text=None):
    return subprocess.run(
        [SPOOR, *args],
        env=env,
        cwd=cwd,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=60,
    )


def make_env(tmp):
    env = os.environ.copy()
    rt = os.path.join(tmp, "rt")
    cache = os.path.join(tmp, "cache")
    state = os.path.join(tmp, "state")
    home = os.path.join(tmp, "home")
    for d in (rt, cache, state, home):
        os.makedirs(d, exist_ok=True)
    env["SPOOR_RUNTIME_DIR"] = rt
    env["SPOOR_CACHE_DIR"] = cache
    env["SPOOR_STATE_DIR"] = state
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
    env["XDG_CACHE_HOME"] = os.path.join(home, ".cache")
    env["XDG_STATE_DIR"] = state
    env.pop("SPOOR_NO_DEPRECATION", None)
    env.pop("NO_COLOR", None)
    env.pop("CLICOLOR_FORCE", None)
    env.pop("SPOOR_SESSION", None)
    return env


def make_repo(repo):
    os.makedirs(os.path.join(repo, "src"), exist_ok=True)
    with open(os.path.join(repo, "src", "core.py"), "w", encoding="utf-8") as f:
        f.write(
            "def leaf_fn(x):\n"
            "    return x + 1\n\n"
            "def unused_fn():\n"
            "    return 42\n"
        )
    with open(os.path.join(repo, "src", "app.py"), "w", encoding="utf-8") as f:
        f.write(
            "from src.core import leaf_fn\n\n"
            "NEEDLE_V06 = 'needle_value'\n\n"
            "def main_entry():\n"
            "    return leaf_fn(1)\n"
        )
    with open(os.path.join(repo, "src", "helper.py"), "w", encoding="utf-8") as f:
        f.write("def helper_call():\n    return 'helper'\n")


def test_operational_json_schemas(repo, env):
    # 1. status before indexing -> exit 1, spoor.status/v1, index.present=False
    r_abs = run(["status", repo, "--json"], env=env)
    assert r_abs.returncode == 1, (r_abs.returncode, r_abs.stdout, r_abs.stderr)
    d_abs = json.loads(r_abs.stdout)
    assert d_abs["schema"] == "spoor.status/v1", d_abs
    assert d_abs["index"]["present"] is False, d_abs
    assert d_abs["graph"]["present"] is False, d_abs
    assert d_abs["daemon"]["running"] is False, d_abs
    assert d_abs["changes"]["tracked"] is False, d_abs

    # 2. daemon status when stopped -> exit 1, spoor.daemon/v1
    r_dstop = run(["daemon", "status", "--json"], env=env)
    assert r_dstop.returncode == 1, (r_dstop.returncode, r_dstop.stdout, r_dstop.stderr)
    d_dstop = json.loads(r_dstop.stdout)
    assert d_dstop["schema"] == "spoor.daemon/v1", d_dstop
    assert d_dstop["running"] is False and d_dstop["repos"] == [], d_dstop
    assert isinstance(d_dstop["log_path"], str) and d_dstop["log_path"] != "", d_dstop
    assert d_dstop["env_warnings"] == [], d_dstop

    # 3. index [build] --json -> spoor.index/v1
    r_idx = run(["index", repo, "--json"], env=env)
    assert r_idx.returncode == 0, (r_idx.returncode, r_idx.stdout, r_idx.stderr)
    d_idx = json.loads(r_idx.stdout)
    assert d_idx["schema"] == "spoor.index/v1", d_idx
    assert d_idx["action"] == "build" and d_idx["ok"] is True, d_idx
    assert d_idx["files"] >= 3, d_idx

    # 4. index status --json -> spoor.index/v1
    r_ist = run(["index", "status", repo, "--json"], env=env)
    assert r_ist.returncode == 0, (r_ist.returncode, r_ist.stdout, r_ist.stderr)
    d_ist = json.loads(r_ist.stdout)
    assert d_ist["schema"] == "spoor.index/v1", d_ist
    assert d_ist["action"] == "status" and d_ist["ok"] is True, d_ist
    assert d_ist["files"] >= 3 and d_ist["bytes"] > 0, d_ist

    # 5. status after indexing + daemon attached -> exit 0, spoor.status/v1 (watch active by default)
    r_st = run(["status", repo, "--json"], env=env)
    assert r_st.returncode == 0, (r_st.returncode, r_st.stdout, r_st.stderr)
    d_st = json.loads(r_st.stdout)
    assert d_st["schema"] == "spoor.status/v1", d_st
    assert d_st["index"]["present"] is True and d_st["index"]["format"] == "BGIDX002", d_st
    assert d_st["graph"]["present"] is True and d_st["graph"]["definitions"] >= 3, d_st
    assert d_st["daemon"]["running"] is True and d_st["daemon"]["attached"] is True and d_st["daemon"]["watching"] is True, d_st
    assert d_st["daemon"]["watcher_healthy"] is True and d_st["daemon"]["watch_errors"] == 0, d_st
    assert d_st["changes"]["tracked"] is True, d_st

    # 6. daemon status when running -> exit 0, spoor.daemon/v1
    r_drun = run(["daemon", "status", "--json"], env=env)
    assert r_drun.returncode == 0, (r_drun.returncode, r_drun.stdout, r_drun.stderr)
    d_drun = json.loads(r_drun.stdout)
    assert d_drun["schema"] == "spoor.daemon/v1", d_drun
    assert d_drun["running"] is True and d_drun["pid"] > 0, d_drun
    assert isinstance(d_drun["cache_root"], str) and d_drun["cache_root"] != "", d_drun
    assert isinstance(d_drun["log_path"], str) and d_drun["log_path"] != "", d_drun
    assert d_drun["env_warnings"] == [], d_drun
    assert isinstance(d_drun["repos"], list) and len(d_drun["repos"]) >= 1 and d_drun["repos"][0]["watching"] is True, d_drun
    assert d_drun["repos"][0]["watcher_healthy"] is True and d_drun["repos"][0]["watch_errors"] == 0, d_drun

    # 7. doctor --json -> exit 0, spoor.doctor/v1
    r_doc = run(["doctor", "--json", "-d", repo], env=env)
    assert r_doc.returncode == 0, (r_doc.returncode, r_doc.stdout, r_doc.stderr)
    d_doc = json.loads(r_doc.stdout)
    assert d_doc["schema"] == "spoor.doctor/v1", d_doc
    assert d_doc["ok"] is True, d_doc
    assert d_doc["binary"]["path"] and d_doc["binary"]["version"], d_doc
    assert d_doc["daemon"]["running"] is True and d_doc["daemon"]["pid"] > 0, d_doc
    assert isinstance(d_doc["daemon"]["log_path"], str) and d_doc["daemon"]["log_path"] != "", d_doc
    assert isinstance(d_doc["daemon"]["cache_root"], str) and d_doc["daemon"]["cache_root"] != "", d_doc
    assert d_doc["daemon"]["degraded_repos"] == [], d_doc
    assert d_doc["daemon"]["env_warnings"] == [], d_doc
    assert isinstance(d_doc["daemon"]["recent_errors"], list), d_doc
    assert isinstance(d_doc["agents"], list), d_doc

    # 7b. watched.tsv persists across daemon stop -> daemon start
    r_stop = run(["daemon", "stop"], env=env)
    assert r_stop.returncode == 0, (r_stop.returncode, r_stop.stdout, r_stop.stderr)
    r_start = run(["daemon", "start"], env=env)
    assert r_start.returncode == 0, (r_start.returncode, r_start.stdout, r_start.stderr)
    repo_real = os.path.realpath(repo)
    deadline = time.monotonic() + 3.0
    restored = None
    while True:
        r_poll = run(["daemon", "status", "--json"], env=env)
        if r_poll.returncode == 0:
            d_poll = json.loads(r_poll.stdout)
            for rep in d_poll.get("repos", []):
                if os.path.realpath(rep["root"]) == repo_real and rep.get("watching") is True:
                    restored = rep
                    break
        if restored is not None or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert restored is not None, (r_poll.returncode, r_poll.stdout, r_poll.stderr)

    # 8. index drop --dry-run --json -> keeps index; drop -> removes; second drop idempotent
    r_dry = run(["index", "drop", repo, "--dry-run", "--json"], env=env)
    assert r_dry.returncode == 0, (r_dry.returncode, r_dry.stdout, r_dry.stderr)
    d_dry = json.loads(r_dry.stdout)
    assert d_dry["schema"] == "spoor.index/v1" and d_dry["action"] == "drop", d_dry
    assert d_dry["dry_run"] is True and d_dry["would_drop"] is True and d_dry["dropped"] is False, d_dry
    assert run(["status", repo, "--json"], env=env).returncode == 0

    r_drop = run(["index", "drop", repo, "--json"], env=env)
    assert r_drop.returncode == 0, (r_drop.returncode, r_drop.stdout, r_drop.stderr)
    d_drop = json.loads(r_drop.stdout)
    assert d_drop["schema"] == "spoor.index/v1" and d_drop["action"] == "drop", d_drop
    assert d_drop["ok"] is True and d_drop["dropped"] is True, d_drop

    r_drop2 = run(["index", "drop", repo, "--json"], env=env)
    assert r_drop2.returncode == 0, (r_drop2.returncode, r_drop2.stdout, r_drop2.stderr)
    d_drop2 = json.loads(r_drop2.stdout)
    assert d_drop2["ok"] is True and d_drop2["dropped"] is False, d_drop2

    print("ok   operational JSON schemas (status/v1, index/v1, daemon/v1, doctor/v1)")


def find_bash():
    if os.name == "nt":
        candidates = []
        for env_key in ("ProgramFiles", "PROGRAMFILES", "ProgramW6432"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(os.path.join(base, "Git", "usr", "bin", "bash.exe"))
                candidates.append(os.path.join(base, "Git", "bin", "bash.exe"))
        which_bash = shutil.which("bash")
        if which_bash:
            low = which_bash.lower()
            if "system32" not in low and "windowsapps" not in low:
                candidates.append(which_bash)
        for cand in candidates:
            if os.path.isfile(cand):
                return cand
        return None
    return shutil.which("bash")


def test_completions(env):
    for sh in ("bash", "zsh", "fish", "powershell"):
        r = run(["completions", sh], env=env)
        assert r.returncode == 0, (sh, r.returncode, r.stderr)
        out = r.stdout
        assert len(out) > 200, (sh, len(out))
        for must in ("graph", "edit", "completions", "budget"):
            assert must in out, (sh, must)
        if sh == "fish":
            assert "-l budget" in out, sh
        else:
            assert "--budget" in out, sh
        for forbidden in ("daemon-run", "mcp-worker", "files-only"):
            assert forbidden not in out, (sh, forbidden)
        if sh == "bash":
            bash_bin = find_bash()
            if bash_bin:
                chk = subprocess.run(
                    [bash_bin, "-n"],
                    input=out.replace("\r\n", "\n").encode("utf-8"),
                    capture_output=True,
                    timeout=15,
                )
                assert chk.returncode == 0, (
                    bash_bin,
                    chk.stdout.decode("utf-8", errors="replace"),
                    chk.stderr.decode("utf-8", errors="replace"),
                )

    r_bad = run(["completions", "tcsh"], env=env)
    assert r_bad.returncode == 2, (r_bad.returncode, r_bad.stderr)
    print("ok   shell completions (bash/zsh/fish/powershell, bash -n, zero hidden/deprecated leakage)")


def test_color_discipline(repo, env):
    r_always = run(["search", "NEEDLE_V06", repo, "--color", "always"], env=env)
    assert r_always.returncode == 0 and "\x1b[" in r_always.stdout, r_always.stdout

    env_force = env.copy()
    env_force["CLICOLOR_FORCE"] = "1"
    r_force = run(["search", "NEEDLE_V06", repo], env=env_force)
    assert r_force.returncode == 0 and "\x1b[" in r_force.stdout, r_force.stdout

    r_never = run(["search", "NEEDLE_V06", repo, "--color", "never"], env=env_force)
    assert r_never.returncode == 0 and "\x1b[" not in r_never.stdout, r_never.stdout

    env_nc = env.copy()
    env_nc["NO_COLOR"] = "1"
    r_nc = run(["search", "NEEDLE_V06", repo], env=env_nc)
    assert r_nc.returncode == 0 and "\x1b[" not in r_nc.stdout, r_nc.stdout

    # Never emit ANSI in --json or -l even with --color always
    r_json = run(["search", "NEEDLE_V06", repo, "--json", "--color", "always"], env=env)
    assert r_json.returncode == 0 and "\x1b[" not in r_json.stdout, r_json.stdout
    json.loads(r_json.stdout)

    r_l = run(["search", "NEEDLE_V06", repo, "-l", "--color", "always"], env=env)
    assert r_l.returncode == 0 and "\x1b[" not in r_l.stdout, r_l.stdout

    print("ok   color discipline (--color always/never, NO_COLOR, CLICOLOR_FORCE, never in --json/-l)")


def test_removed_legacy_shims_rejected(repo, env):
    assert run(["index", repo], env=env).returncode == 0
    app_py = os.path.join(repo, "src", "app.py")
    rd = json.loads(run(["read", app_py, "--symbol", "main_entry", "--json"], env=env).stdout)
    chash = rd["content_hash"]

    removed_top_level = [
        (["callers", "leaf_fn", repo], "spoor graph callers"),
        (["callees", "main_entry", repo], "spoor graph callees"),
        (["impact", "leaf_fn", repo, "--json"], "spoor graph impact"),
        (["path", "main_entry", "leaf_fn", repo, "--json"], "spoor graph path"),
        (["deps", repo, "--mode", "cycles", "--json"], "spoor graph deps"),
        (["dead", repo, "--json"], "spoor graph dead"),
        (["arch", repo, "--json"], "spoor graph arch"),
        (["rename", "leaf_fn", "leaf_v2", repo, "--json"], "spoor edit rename"),
        (["replace", "needle_value", "needle_v2", repo, "-F", "--json"], "spoor edit replace"),
        (["drop", repo, "--dry-run"], "spoor index drop"),
    ]
    for args, hint in removed_top_level:
        r = run(args, env=env)
        assert r.returncode == 2, (args, r.returncode, r.stdout, r.stderr)
        assert hint in r.stderr, (args, hint, r.stderr)

    removed_flags_and_forms = [
        ["search", "NEEDLE_V06", repo, "--files-only"],
        ["def", "--outline", app_py],
        ["explore", "--graph", "leaf_fn", repo],
        ["explore", "--verbatim", "leaf_fn", repo],
        ["changes", repo, "--mode", "dangling"],
        ["setup", "--remove", "--agent", "claude"],
        ["edit", "rename", "leaf_fn", "leaf_v2", repo, "--confirm"],
        ["edit", app_py, "main_entry", "--expected-hash", chash, "--dry-run", "--body", "x"],
        ["files", "app", repo],
        ["search", "--expr", "leaf_fn", repo],
    ]
    for args in removed_flags_and_forms:
        r = run(args, env=env)
        assert r.returncode == 2, (args, r.returncode, r.stdout, r.stderr)

    # Silent alias --max-tokens continues to work without deprecation warnings
    r_mt = run(["search", "NEEDLE_V06", repo, "--max-tokens", "500"], env=env)
    assert r_mt.returncode == 0, (r_mt.returncode, r_mt.stdout, r_mt.stderr)
    assert "deprecated" not in r_mt.stderr.lower(), r_mt.stderr

    print("ok   removed legacy shims exit 2 with nested hints; --max-tokens remains a silent alias")


def test_changes_dangling_and_since(tmp, env):
    repo = os.path.join(tmp, "dang_repo")
    make_repo(repo)
    assert run(["index", repo], env=env).returncode == 0
    # Attach daemon watcher
    assert run(["changes", "files", repo, "--json"], env=env).returncode == 0

    # Clean repo: canonical exits 0; removed --mode dangling exits 2
    rc_clean = run(["changes", "dangling", repo, "--json"], env=env)
    assert rc_clean.returncode == 0, (rc_clean.returncode, rc_clean.stdout, rc_clean.stderr)
    assert run(["changes", repo, "--mode", "dangling", "--json"], env=env).returncode == 2

    # Before any changes, --since 2h predates daemon start (incomplete + empty -> exit 1)
    rs_empty = run(["changes", "files", repo, "--since", "2h", "--json"], env=env)
    assert rs_empty.returncode == 1, (rs_empty.returncode, rs_empty.stdout, rs_empty.stderr)
    d_empty = json.loads(rs_empty.stdout)
    assert d_empty["schema"] == "spoor.changes/v1" and d_empty["complete"] is False, d_empty

    # Delete src/core.py to create a dangling import/call in src/app.py
    os.remove(os.path.join(repo, "src", "core.py"))
    deadline = time.monotonic() + 2.0
    while True:
        ch = json.loads(run(["changes", "files", repo, "--json"], env=env).stdout)
        if any(e["rel"] == "src/core.py" and e["kind"] == "deleted" for e in ch["files"]) or time.monotonic() >= deadline:
            break
        time.sleep(0.05)

    # Unified --since accepts duration, ISO date, and raw epoch ms (non-empty -> exit 0)
    for since_val in ("2h", "2020-01-01", "0"):
        rs = run(["changes", "files", repo, "--since", since_val, "--json"], env=env)
        assert rs.returncode == 0, (since_val, rs.returncode, rs.stdout, rs.stderr)
        ds = json.loads(rs.stdout)
        assert ds["schema"] == "spoor.changes/v1" and any(e["rel"] == "src/core.py" for e in ds["files"]), ds

    # Dangling found: canonical exits 1; removed --mode dangling exits 2
    rc_found = run(["changes", "dangling", repo, "--json"], env=env)
    assert rc_found.returncode == 1, (rc_found.returncode, rc_found.stdout, rc_found.stderr)
    assert len(json.loads(rc_found.stdout)["dangling"]) >= 1, rc_found.stdout
    assert run(["changes", repo, "--mode", "dangling", "--json"], env=env).returncode == 2

    print("ok   changes dangling canonical exit codes (0/1), --mode dangling rejected (2), and unified --since")


def test_hook_suggestions_zero_deprecations(repo, env):
    assert run(["index", repo], env=env).returncode == 0
    cases = [
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "rg -c NEEDLE_V06"}, "cwd": repo}),
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "rg -g '*.py' NEEDLE_V06"}, "cwd": repo}),
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "find . -type f -name '*.py'"}, "cwd": repo}),
        ("codex", {"tool_name": "Bash", "tool_input": {"command": "fd -e py app"}, "cwd": repo}),
        ("opencode", {"tool": "glob", "args": {"pattern": "**/*.py"}, "cwd": repo}),
    ]
    checked = 0
    for agent, payload in cases:
        rh = run(["hook", "pre-tool", "--agent", agent], env=env, stdin_text=json.dumps(payload))
        assert rh.returncode == 0 and rh.stdout.strip(), (agent, payload, rh.stdout, rh.stderr)
        data = json.loads(rh.stdout)
        if agent == "codex":
            reason = data["hookSpecificOutput"]["permissionDecisionReason"]
        else:
            reason = data["reason"]
        assert "or run: spoor " in reason, (agent, payload, reason)
        cmd_line = reason.split("or run: ", 1)[1].splitlines()[0].strip()
        argv = shlex.split(cmd_line, posix=True)
        assert argv[0] == "spoor", argv
        rcmd = run(argv[1:], env=env, cwd=repo)
        assert rcmd.returncode == 0, (cmd_line, rcmd.returncode, rcmd.stdout, rcmd.stderr)
        assert "deprecated" not in rcmd.stderr.lower(), (cmd_line, rcmd.stderr)
        checked += 1

    print(f"ok   {checked} hook-suggested CLI commands run cleanly with zero deprecation warnings")


def test_index_watch_and_unwatch(tmp, env):
    wrepo = os.path.join(tmp, "watch_repo")
    make_repo(wrepo)

    # 1. spoor index watch auto-builds an unindexed repo and pins it in the daemon
    rw = run(["index", "watch", wrepo, "--json"], env=env)
    assert rw.returncode == 0, (rw.returncode, rw.stdout, rw.stderr)
    dw = json.loads(rw.stdout)
    assert dw["schema"] == "spoor.index/v1" and dw["action"] == "watch", dw
    assert dw["ok"] is True and dw["built"] is True and dw["watching"] is True and dw["already_watching"] is False, dw
    assert dw["files"] >= 3, dw

    # 2. Second watch is idempotent (already_watching=True, built=False)
    rw2 = run(["index", "watch", wrepo, "--json"], env=env)
    assert rw2.returncode == 0, (rw2.returncode, rw2.stdout, rw2.stderr)
    dw2 = json.loads(rw2.stdout)
    assert dw2["ok"] is True and dw2["built"] is False and dw2["watching"] is True and dw2["already_watching"] is True, dw2

    # 3. unwatch flushes, detaches, and persists opt-out; second unwatch is idempotent
    ruw = run(["index", "unwatch", wrepo, "--json"], env=env)
    assert ruw.returncode == 0, (ruw.returncode, ruw.stdout, ruw.stderr)
    duw = json.loads(ruw.stdout)
    assert duw["schema"] == "spoor.index/v1" and duw["action"] == "unwatch", duw
    assert duw["ok"] is True and duw["watching"] is False and duw["was_watching"] is True, duw

    ruw2 = run(["index", "unwatch", wrepo, "--json"], env=env)
    assert ruw2.returncode == 0, (ruw2.returncode, ruw2.stdout, ruw2.stderr)
    duw2 = json.loads(ruw2.stdout)
    assert duw2["ok"] is True and duw2["watching"] is False and duw2["was_watching"] is False, duw2

    # 4. Searching an unwatched repo attaches transiently without re-pinning it
    rs = run(["search", "NEEDLE_V06", wrepo], env=env)
    assert rs.returncode == 0, (rs.returncode, rs.stdout, rs.stderr)
    rst = run(["status", wrepo, "--json"], env=env)
    dst = json.loads(rst.stdout)
    assert dst["daemon"]["attached"] is True and dst["daemon"]["watching"] is False, dst

    # 5. Re-enabling watch pins it again cleanly
    rw3 = run(["index", "watch", wrepo, "--json"], env=env)
    assert rw3.returncode == 0, (rw3.returncode, rw3.stdout, rw3.stderr)
    dw3 = json.loads(rw3.stdout)
    assert dw3["ok"] is True and dw3["built"] is False and dw3["watching"] is True and dw3["already_watching"] is False, dw3

    print("ok   spoor index watch/unwatch lifecycle (auto-build, default pin, opt-out persists across search, re-enable)")


def main():
    tmp = tempfile.mkdtemp(prefix="spoor-cli-v06-")
    env = make_env(tmp)
    try:
        repo = os.path.join(tmp, "repo")
        make_repo(repo)
        test_operational_json_schemas(repo, env)
        test_index_watch_and_unwatch(tmp, env)
        test_completions(env)
        test_color_discipline(repo, env)
        test_removed_legacy_shims_rejected(repo, env)
        test_changes_dangling_and_since(tmp, env)
        test_hook_suggestions_zero_deprecations(repo, env)
        print("PASS tests/test_cli_v06.py")
    finally:
        run(["daemon", "stop"], env=env)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
