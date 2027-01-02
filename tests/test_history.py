#!/usr/bin/env python3
"""E2E tests for git co-change history sidecar (`history.bgi`, #90)."""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SPOOR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./spoor")


def run(args, env, cwd=None):
    return subprocess.run(
        [SPOOR, *args],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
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
        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test_history", "version": "1"}},
    }) + "\n")
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    for idx, (name, args) in enumerate(calls, start=2):
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": idx, "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }) + "\n")
    proc.stdin.flush()
    out = {}
    want = set(range(2, 2 + len(calls)))
    while want:
        line = proc.stdout.readline()
        if not line:
            raise AssertionError(f"MCP EOF waiting for {want}; stderr={proc.stderr.read()}")
        msg = json.loads(line)
        if msg.get("id") in want:
            out[msg["id"]] = msg
            want.remove(msg["id"])
    proc.stdin.close()
    proc.wait(timeout=15)
    return [out[i] for i in range(2, 2 + len(calls))]


def wait_for_history(repo, env, timeout_s=15.0):
    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        r = run(["index", "status", "--json", repo], env)
        if r.returncode == 0:
            data = json.loads(r.stdout)
            last = data.get("history")
            if last and last.get("present"):
                return data
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for history.bgi in {repo}; last={last}")


def parse_history_neighbors(path: Path) -> dict[str, list[tuple[str, int, int]]]:
    data = path.read_bytes()
    assert data[:8] == b"BGHIS001" and data[-8:] == b"BGHEND01"
    ver, flags, _commits_read, file_count, _built_ms, hlen = struct.unpack_from("<IIIIQH", data, 8)
    assert ver == 1 and flags == 0
    off = 34 + hlen
    (table_len,) = struct.unpack_from("<I", data, off)
    off += 4
    table = []
    for _ in range(table_len):
        (slen,) = struct.unpack_from("<H", data, off)
        off += 2
        table.append(data[off : off + slen].decode("utf-8", "replace"))
        off += slen
    out = {}
    for _ in range(file_count):
        pid, _tc, nc = struct.unpack_from("<IIH", data, off)
        off += 10
        nbs = []
        for _ in range(nc):
            nid, wm, sc = struct.unpack_from("<III", data, off)
            off += 12
            nbs.append((table[nid], wm, sc))
        out[table[pid]] = nbs
    assert off == len(data) - 8
    return out


def commit_entry(stream, idx, files, deletes=()):
    msg = f"commit {idx}\n".encode("utf-8")
    stream.write(b"commit refs/heads/main\n")
    stream.write(f"committer Test <t@example.com> {1700000000 + idx} +0000\n".encode("utf-8"))
    stream.write(f"data {len(msg)}\n".encode("utf-8"))
    stream.write(msg)
    for rel, content in files.items():
        b = content.encode("utf-8")
        stream.write(f"M 100644 inline {rel}\n".encode("utf-8"))
        stream.write(f"data {len(b)}\n".encode("utf-8"))
        stream.write(b)
        stream.write(b"\n")
    for rel in deletes:
        stream.write(f"D {rel}\n".encode("utf-8"))
    stream.write(b"\n")


def build_fixture_repo(repo_dir: str):
    os.makedirs(repo_dir, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main", repo_dir], check=True, stdout=subprocess.DEVNULL)
    base_files = {
        "core.py": "def process_core(val):\n    return val + 1\n",
        "caller_a.py": "from core import process_core\n\ndef run_a(x):\n    return process_core(x)\n",
        "caller_z.py": "from core import process_core\n\ndef run_z(x):\n    return process_core(x)\n",
        "docs_guide.md": "# Guide\nUnrelated prose without any code reference.\n",
        "deleted_companion.md": "# Deleted later\n",
        "package-lock.json": '{"lockfileVersion": 3}\n',
        "CHANGELOG.md": "# Changelog\n",
        "tests/test_alpha.py": "def test_alpha():\n    return process_core(1)\n",
        "tests/test_zeta.py": "def test_zeta():\n    return process_core(1)\n",
        "tests/test_only_history.py": "def test_unrelated():\n    assert 2 + 2 == 4\n",
    }
    for i in range(25):
        base_files[f"nb_{i:02d}.md"] = f"# Neighbor {i}\n"
    for i in range(30):
        base_files[f"bulk_{i:02d}.md"] = f"# Bulk {i}\n"

    fi = subprocess.Popen(["git", "-C", repo_dir, "fast-import", "--quiet"], stdin=subprocess.PIPE)
    idx = 0
    commit_entry(fi.stdin, idx, base_files)
    idx += 1

    # 10 commits co-changing core.py with caller_z.py, docs_guide.md, deleted_companion.md,
    # lockfile, changelog, tests/test_zeta.py, and tests/test_only_history.py (7 files -> weight = 1000/isqrt(6)).
    for j in range(10):
        commit_entry(fi.stdin, idx, {
            "core.py": f"def process_core(val):\n    return val + {j + 2}\n",
            "caller_z.py": f"from core import process_core\n\ndef run_z(x):\n    return process_core(x) + {j}\n",
            "docs_guide.md": f"# Guide\nUpdated revision {j}\n",
            "deleted_companion.md": f"# Deleted later\nrev {j}\n",
            "package-lock.json": f'{{"lockfileVersion": 3, "rev": {j}}}\n',
            "CHANGELOG.md": f"# Changelog\n- rev {j}\n",
            "tests/test_zeta.py": f"def test_zeta():\n    return process_core({j + 1})\n",
            "tests/test_only_history.py": f"def test_unrelated():\n    assert {j} == {j}\n",
        })
        idx += 1

    # 5 commits touching >30 files (must be ignored entirely).
    for j in range(5):
        bulk = {"core.py": f"def process_core(val):\n    return val + {100 + j}\n"}
        for i in range(30):
            bulk[f"bulk_{i:02d}.md"] = f"# Bulk {i}\nrev {j}\n"
        commit_entry(fi.stdin, idx, bulk)
        idx += 1

    # 25 neighbor files each co-changed 3 times with core.py to verify top-20 cap.
    for i in range(25):
        for j in range(3):
            commit_entry(fi.stdin, idx, {
                "core.py": f"def process_core(val):\n    return val + {200 + i * 3 + j}\n",
                f"nb_{i:02d}.md": f"# Neighbor {i}\nrev {j}\n",
            })
            idx += 1

    # Pad to >= 210 total commits with unrelated single-file noise commits.
    while idx < 210:
        commit_entry(fi.stdin, idx, {"noise.txt": f"noise {idx}\n"})
        idx += 1

    # Delete deleted_companion.md in HEAD so it must be filtered out of results.
    commit_entry(fi.stdin, idx, {"noise.txt": "final\n"}, deletes=("deleted_companion.md",))
    fi.stdin.close()
    assert fi.wait() == 0
    subprocess.run(["git", "-C", repo_dir, "checkout", "-q", "-f", "main"], check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="spoor-hist-", ignore_cleanup_errors=True) as td:
        rt = os.path.join(td, "rt")
        cache = os.path.join(td, "cache")
        os.makedirs(rt, exist_ok=True)
        os.makedirs(cache, exist_ok=True)
        env = dict(os.environ, HOME=td, SPOOR_RUNTIME_DIR=rt)
        env.pop("SPOOR_CACHE_DIR", None)
        env["XDG_CACHE_HOME"] = cache

        repo = os.path.join(td, "repo")
        build_fixture_repo(repo)

        try:
            # 1. Index repo and wait for daemon background history build.
            ri = run(["index", repo], env)
            assert ri.returncode == 0, (ri.stdout, ri.stderr)
            st = wait_for_history(repo, env)
            h_info = st["history"]
            assert h_info["present"] and h_info["valid"], h_info
            assert h_info["commits"] >= 210, h_info
            head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
            assert h_info["head"] == head, h_info
            idx_dir = Path(st["path"]).parent
            hist_path = idx_dir / "history.bgi"
            assert hist_path.exists()

            # Check `spoor index status` text line.
            rst = run(["index", "status", repo], env)
            assert rst.returncode == 0, (rst.stdout, rst.stderr)
            assert "history:" in rst.stdout and "commits" in rst.stdout, rst.stdout

            # Check binary sidecar rules: top-20 cap, lockfile/changelog/bulk skips.
            nbs = parse_history_neighbors(hist_path)
            core_nbs = nbs.get("core.py", [])
            assert len(core_nbs) == 20, len(core_nbs)
            core_nb_paths = {p for p, _, _ in core_nbs}
            assert "package-lock.json" not in core_nb_paths
            assert "CHANGELOG.md" not in core_nb_paths
            assert not any(p.startswith("bulk_") for p in core_nb_paths)
            assert "docs_guide.md" in core_nb_paths
            print("ok   history.bgi skips lockfiles/changelogs/>30-file commits and enforces top-20 cap")

            # 2. Daemon, --no-daemon, and MCP worker parity + ordering + changed_together + rerank_only.
            r_d = run(["graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            assert r_d.returncode == 0, (r_d.stdout, r_d.stderr)
            j_d = json.loads(r_d.stdout)

            r_txt = run(["graph", "impact", "core.py", repo], env)
            assert r_txt.returncode == 0, (r_txt.stdout, r_txt.stderr)
            assert "often changed together, no code link: docs_guide.md" in r_txt.stdout, r_txt.stdout

            r_nd = run(["--no-daemon", "graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            assert r_nd.returncode == 0, (r_nd.stdout, r_nd.stderr)
            j_nd = json.loads(r_nd.stdout)

            [m_resp] = mcp_calls(env, [("graph", {"mode": "impact", "target": "core.py", "path": repo, "json": True, "budget": 0})])
            m_text = m_resp["result"]["content"][0]["text"]
            j_mcp = json.loads(m_text)

            assert j_d["impacted_files"] == j_nd["impacted_files"] == j_mcp["impacted_files"], (j_d["impacted_files"], j_nd["impacted_files"], j_mcp["impacted_files"])
            assert j_d["affected_tests"] == j_nd["affected_tests"] == j_mcp["affected_tests"]
            assert j_d.get("changed_together") == j_nd.get("changed_together") == j_mcp.get("changed_together")

            imp_paths = [x["path"] for x in j_d["impacted_files"]]
            assert imp_paths.index("caller_z.py") < imp_paths.index("caller_a.py"), imp_paths

            test_paths = [x["path"] for x in j_d["affected_tests"]]
            assert test_paths.index("tests/test_zeta.py") < test_paths.index("tests/test_alpha.py"), test_paths
            assert "tests/test_only_history.py" not in test_paths, test_paths

            ct = j_d.get("changed_together") or []
            assert 1 <= len(ct) <= 5, ct
            ct_paths = [x["path"] for x in ct]
            assert "docs_guide.md" in ct_paths, ct
            assert "deleted_companion.md" not in ct_paths, ct
            assert "package-lock.json" not in ct_paths, ct
            assert "CHANGELOG.md" not in ct_paths, ct
            docs_entry = next(x for x in ct if x["path"] == "docs_guide.md")
            assert docs_entry["commits"] == 10 and docs_entry["of"] >= 10, docs_entry
            print("ok   daemon/--no-daemon/MCP parity, rerank_only tests, within-hop files, changed_together")

            # 3. Missing, corrupt, and newer-version history.bgi all degrade cleanly to no-history order.
            saved_bytes = hist_path.read_bytes()
            hist_path.unlink()
            r_miss = run(["--no-daemon", "graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            j_miss = json.loads(r_miss.stdout)

            hist_path.write_bytes(b"CORRUPT!!" + saved_bytes[9:])
            r_bad = run(["--no-daemon", "graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            j_bad = json.loads(r_bad.stdout)

            newer = bytearray(saved_bytes)
            struct.pack_into("<I", newer, 8, 99)
            hist_path.write_bytes(bytes(newer))
            r_new = run(["--no-daemon", "graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            j_new = json.loads(r_new.stdout)

            # A damaged count of texts once ended the process, and with it the daemon of every repository.
            huge = bytearray(saved_bytes)
            struct.pack_into("<I", huge, 34 + struct.unpack_from("<H", huge, 32)[0], 0xFFFFFFF0)
            hist_path.write_bytes(bytes(huge))
            r_huge = run(["--no-daemon", "graph", "impact", "core.py", repo, "--json", "--budget", "0"], env)
            assert r_huge.returncode == 0, r_huge.stderr[-500:]
            j_huge = json.loads(r_huge.stdout)

            hist_path.write_bytes(saved_bytes)
            for label, jj in (("missing", j_miss), ("corrupt", j_bad), ("newer", j_new), ("huge count", j_huge)):
                assert "changed_together" not in jj, (label, jj.get("changed_together"))
                ip = [x["path"] for x in jj["impacted_files"]]
                assert ip.index("caller_a.py") < ip.index("caller_z.py"), (label, ip)
                tp = [x["path"] for x in jj["affected_tests"]]
                assert tp.index("tests/test_alpha.py") < tp.index("tests/test_zeta.py"), (label, tp)
            print("ok   missing, corrupt, and newer-version history.bgi degrade cleanly to baseline order")

            # 4. Linked worktree shares main checkout's history.bgi.
            wt = os.path.join(td, "wt-shared")
            subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", "wt-branch", wt], check=True)
            r_wi = run(["index", wt], env)
            assert r_wi.returncode == 0, (r_wi.stdout, r_wi.stderr)
            r_wst = run(["index", "status", "--json", wt], env)
            j_wst = json.loads(r_wst.stdout)
            wt_idx_dir = Path(j_wst["path"]).parent
            assert wt_idx_dir != idx_dir
            assert not (wt_idx_dir / "history.bgi").exists(), f"worktree created duplicate history.bgi in {wt_idx_dir}"
            assert j_wst["history"]["valid"] is True
            r_wimp = run(["graph", "impact", "core.py", wt, "--json", "--budget", "0"], env)
            j_wimp = json.loads(r_wimp.stdout)
            assert j_wimp.get("changed_together") == j_d.get("changed_together")
            print("ok   linked worktree shares main checkout history.bgi")

            # 5. Shallow clone reports `history: none (shallow clone, 50 commits)`.
            shallow = os.path.join(td, "shallow")
            subprocess.run(["git", "clone", "-q", "--depth", "50", f"file://{repo}", shallow], check=True)
            r_si = run(["index", shallow], env)
            assert r_si.returncode == 0, (r_si.stdout, r_si.stderr)
            s_st = wait_for_history(shallow, env)
            assert s_st["history"]["present"] is True and s_st["history"]["valid"] is False, s_st["history"]
            assert s_st["history"]["commits"] == 50, s_st["history"]
            r_stxt = run(["index", "status", shallow], env)
            assert "history: none (shallow clone, 50 commits)" in r_stxt.stdout, r_stxt.stdout
            print("ok   shallow clone reports `history: none (shallow clone, 50 commits)`")

            # 6. A git that fails does not pass for a repository without commits, nor does it stay like that.
            unread = os.path.join(td, "unread")
            subprocess.run(["git", "clone", "-q", repo, unread], check=True)
            ref = Path(unread, ".git", subprocess.check_output(["git", "-C", unread, "symbolic-ref", "HEAD"], text=True).strip())
            good_oid = ref.read_text()
            ref.write_text("1" * 40 + "\n")
            assert run(["index", unread], env).returncode == 0
            u_st = wait_for_history(unread, env)
            assert u_st["history"]["status"] == "none (git could not read the history)", u_st["history"]
            ref.write_text(good_oid)
            assert run(["daemon", "stop"], env).returncode == 0
            assert run(["index", unread], env).returncode == 0
            deadline = time.monotonic() + 15
            while not wait_for_history(unread, env)["history"]["valid"]:
                assert time.monotonic() < deadline, "the history is not read again"
                time.sleep(0.05)
            print("ok   a failed git is reported and tried again")

            # 7. An Index that goes away while git reads the log stays away: `git worktree remove` fails on what is left.
            if os.name != "nt":
                slow = Path(td, "slow-git")
                slow.mkdir()
                Path(slow, "git").write_text(
                    "#!/bin/sh\n"
                    f'case " $* " in *" log "*) : > "{slow}/began"; while [ ! -e "{slow}/go" ]; do sleep 0.02; done; : > "{slow}/went";; esac\n'
                    f'exec "{shutil.which("git")}" "$@"\n'
                )
                Path(slow, "git").chmod(0o755)
                gone = os.path.join(td, "gone")
                subprocess.run(["git", "clone", "-q", repo, gone], check=True)
                assert run(["daemon", "stop"], env).returncode == 0
                assert run(["index", "--local", gone], {**env, "PATH": f"{slow}{os.pathsep}{env['PATH']}"}).returncode == 0

                def wait_for(name):
                    deadline = time.monotonic() + 15
                    while not (slow / name).exists():
                        assert time.monotonic() < deadline, f"git was not asked for the log ({name})"
                        time.sleep(0.02)

                wait_for("began")
                shutil.rmtree(os.path.join(gone, ".spoor"))
                (slow / "go").touch()
                wait_for("went")
                time.sleep(1.0)
                assert not os.path.exists(os.path.join(gone, ".spoor")), os.listdir(os.path.join(gone, ".spoor"))
                print("ok   the history does not bring back an Index that was removed")
        finally:
            run(["daemon", "stop"], env)
    print("PASS tests/test_history.py")


if __name__ == "__main__":
    main()
