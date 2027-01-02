#!/usr/bin/env python3
"""MCP smoke client for `spoor mcp`: real handshake over stdio,
tools/list, a tools/call search against the small fixture, and the time
limit on slow patterns.
Usage: mcp_client.py <spoor_bin> <fixture_dir>
"""
import json
import os
import pathlib
import select
import subprocess
import sys
import tempfile
import time

# Slow inside a single line, where no check between lines could stop it.
SLOW_PATTERN = r"(?:\w??){4000}[~%]"


def search_request(rid, pattern, path):
    return json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                       "params": {"name": "search_code",
                                  "arguments": {"pattern": pattern, "path": path}}}) + "\n"


def check_time_limit(tri, fixture, slow_dir):
    proc = subprocess.Popen([tri, "mcp", "--timeout", "1"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    start = time.monotonic()
    proc.stdin.write(search_request(1, SLOW_PATTERN, slow_dir))
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n")
    proc.stdin.flush()
    r = json.loads(proc.stdout.readline())
    took = time.monotonic() - start
    assert r["id"] == 1 and r["result"]["isError"] is True, r
    assert "1 s time limit" in r["result"]["content"][0]["text"], r
    assert 1 <= took < 3, took
    print("ok   slow search stops at the time limit with a clear error")

    r = json.loads(proc.stdout.readline())
    assert r["id"] == 2 and r["result"] == {}, r
    print("ok   ping after a stopped search is answered")

    proc.stdin.write(search_request(3, "SPOOR_NEEDLE", fixture))
    proc.stdin.flush()
    r = json.loads(proc.stdout.readline())
    assert r["id"] == 3 and r["result"]["isError"] is False, r
    assert "main.rs" in r["result"]["content"][0]["text"], r
    print("ok   the next search works")

    proc.stdin.close()
    assert proc.wait(timeout=30) == 0


def check_no_orphan(tri, fixture, slow_dir):
    proc = subprocess.Popen([tri, "mcp", "--timeout", "600"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    # The first reply shows that the search process is up.
    proc.stdin.write(search_request(1, "SPOOR_NEEDLE", fixture))
    proc.stdin.write(search_request(2, SLOW_PATTERN, slow_dir))
    proc.stdin.flush()
    assert json.loads(proc.stdout.readline())["id"] == 1
    time.sleep(0.5)
    if sys.platform != "win32":
        assert not select.select([proc.stdout], [], [], 0)[0], "the slow search is already over"
    else:
        assert proc.poll() is None, "the server exited before kill"
    proc.kill()
    # The search process shares stderr, so it only ends when both are gone.
    proc.communicate(timeout=5)
    print("ok   killing the server also ends a search in progress")


def check_scan_note(tri, repo, expect_newline_escape=True):
    """A search that had to do without the index says so to the agent."""
    for i in range(2000):
        with open(os.path.join(repo, f"f{i}.txt"), "w") as f:
            f.write("SPOOR_NOTE_NEEDLE\n" if i == 7 else "hay\n")
    proc = subprocess.Popen([tri, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8")

    def texts(pattern):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "search_code",
                                                "arguments": {"pattern": pattern, "path": repo, "json": True, "schema": "v1"}}}) + "\n")
        proc.stdin.flush()
        r = json.loads(proc.stdout.readline())["result"]
        assert r["isError"] is False, r
        assert json.loads(r["content"][0]["text"])["examined_files"] == 2000, r
        return [c["text"] for c in r["content"]]

    note = texts("SPOOR_NOTE_NEEDLE")
    assert len(note) == 2 and "without the index" in note[1] and "spoor index" in note[1], note
    if expect_newline_escape:
        assert "\n" not in note[1] and "repo\\u{a}note: forged" in note[1], note
    subprocess.run([tri, "index", repo], check=True, stdout=subprocess.DEVNULL)
    assert len(texts("SPOOR_NOTE_NEEDLE")) == 1
    note = texts("[0-9]{4}")
    assert len(note) == 2 and "no literal run" in note[1], note
    print("ok   a search without the index tells the agent why")
    proc.stdin.close()
    assert proc.wait(timeout=30) == 0 and proc.stderr.read() == ""


def check_initialize_warmup(tri):
    """MCP initialize warms up only already-indexed, watch-enabled roots."""
    tri_abs = os.path.abspath(tri)
    with tempfile.TemporaryDirectory(prefix="spoor-mcp-warmup-") as tmp:
        rt = os.path.join(tmp, "rt")
        cache = os.path.join(tmp, "cache")
        state = os.path.join(tmp, "state")
        home = os.path.join(tmp, "home")
        indexed_repo = os.path.join(tmp, "indexed_repo")
        unindexed_repo = os.path.join(tmp, "unindexed_repo")
        for d in (rt, cache, state, home, indexed_repo, unindexed_repo):
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(indexed_repo, "main.py"), "w", encoding="utf-8") as f:
            f.write("def indexed_fn():\n    return 'SPOOR_WARMUP'\n")
        with open(os.path.join(unindexed_repo, "main.py"), "w", encoding="utf-8") as f:
            f.write("def unindexed_fn():\n    return 'SPOOR_NO_WARMUP'\n")

        env = os.environ.copy()
        env["SPOOR_RUNTIME_DIR"] = rt
        env["SPOOR_CACHE_DIR"] = cache
        env["SPOOR_STATE_DIR"] = state
        env["HOME"] = home
        env["USERPROFILE"] = home
        env["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
        env["XDG_CACHE_HOME"] = os.path.join(home, ".cache")
        env["XDG_STATE_DIR"] = state
        env.pop("SPOOR_NO_DAEMON", None)

        def send_init(proc, root_dir):
            proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "spoor-test", "version": "0"},
                    "rootUri": pathlib.Path(root_dir).as_uri(),
                },
            }) + "\n")
            proc.stdin.flush()
            r = json.loads(proc.stdout.readline())
            assert r["id"] == 1 and r["result"]["serverInfo"]["name"] == "spoor", r

        try:
            subprocess.run([tri_abs, "index", indexed_repo], env=env, check=True, stdout=subprocess.DEVNULL)
            subprocess.run([tri_abs, "daemon", "stop"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pre = subprocess.run([tri_abs, "daemon", "status", "--json"], env=env, capture_output=True, text=True, timeout=15)
            assert pre.returncode == 1, (pre.returncode, pre.stdout, pre.stderr)

            # Test A: unindexed rootUri does not start the daemon or create .spoor.
            pa = subprocess.Popen(
                [tri_abs, "mcp"],
                cwd=unindexed_repo,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            try:
                send_init(pa, unindexed_repo)
                time.sleep(0.5)
                ds_a = subprocess.run([tri_abs, "daemon", "status", "--json"], env=env, capture_output=True, text=True, timeout=15)
                assert ds_a.returncode == 1 and json.loads(ds_a.stdout)["running"] is False, (ds_a.returncode, ds_a.stdout, ds_a.stderr)
                assert not os.path.exists(os.path.join(unindexed_repo, ".spoor")), "unindexed repo must not get .spoor"
                pa.stdin.close()
                assert pa.wait(timeout=15) == 0
                err_a = pa.stderr.read()
                assert err_a == "", err_a
            finally:
                if pa.poll() is None:
                    pa.kill()
            print("ok   MCP initialize on unindexed rootUri skips daemon warmup")

            # Test B: indexed rootUri auto-starts daemon and attaches with zero tool calls.
            pb = subprocess.Popen(
                [tri_abs, "mcp"],
                cwd=unindexed_repo,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            try:
                send_init(pb, indexed_repo)
                indexed_real = os.path.realpath(indexed_repo)
                deadline = time.monotonic() + 3.0
                matched = None
                ds_b = None
                while True:
                    ds_b = subprocess.run([tri_abs, "daemon", "status", "--json"], env=env, capture_output=True, text=True, timeout=15)
                    if ds_b.returncode == 0:
                        obj = json.loads(ds_b.stdout)
                        for rep in obj.get("repos", []):
                            if (
                                os.path.realpath(rep["root"]) == indexed_real
                                and rep.get("watching") is True
                                and rep.get("watcher_healthy") is True
                            ):
                                matched = rep
                                break
                    if matched is not None or time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
                assert matched is not None, (ds_b.returncode, ds_b.stdout, ds_b.stderr)
                pb.stdin.close()
                assert pb.wait(timeout=15) == 0
                err_b = pb.stderr.read()
                assert err_b == "", err_b
            finally:
                if pb.poll() is None:
                    pb.kill()
            print("ok   MCP initialize on indexed rootUri warms up daemon and watcher")
        finally:
            subprocess.run([tri_abs, "daemon", "stop"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    tri, fixture = sys.argv[1], sys.argv[2]
    proc = subprocess.Popen([tri, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def recv():
        line = proc.stdout.readline()
        assert line, "server closed stdout unexpectedly"
        return json.loads(line)

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                     "clientInfo": {"name": "spoor-test", "version": "0"}}})
    r = recv()
    assert r["id"] == 1 and r["result"]["serverInfo"]["name"] == "spoor", r
    assert r["result"]["protocolVersion"] == "2024-11-05", r
    assert "search_code" in r["result"].get("instructions", ""), r
    print("ok   initialize handshake and instructions")

    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    r = recv()
    tools = r["result"]["tools"]
    by_name = {t["name"]: t for t in tools}
    assert len(tools) == 7, tools
    assert set(by_name.keys()) == {"search_code", "find_files", "read_code", "graph", "workspace_changes", "edit_code", "index_manage"}, tools
    for ro_name in ("search_code", "find_files", "read_code", "graph", "workspace_changes"):
        assert by_name[ro_name]["annotations"] == {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False
        }, by_name[ro_name]
    assert by_name["edit_code"]["annotations"] == {
        "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False
    }, by_name["edit_code"]
    assert by_name["index_manage"]["annotations"] == {
        "readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False
    }, by_name["index_manage"]
    for always_name in ("search_code", "find_files", "graph"):
        assert by_name[always_name].get("_meta") == {"anthropic/alwaysLoad": True}, by_name[always_name]
    for deferred_name in ("read_code", "workspace_changes", "edit_code", "index_manage"):
        assert by_name[deferred_name].get("_meta") == {"anthropic/alwaysLoad": False}, by_name[deferred_name]
    expected_props = {
        "search_code": {
            "pattern", "path", "fixed", "ignore_case", "word", "multiline",
            "globs", "types", "types_not", "context", "expr",
            "budget", "max_files", "max_per_file", "files_only", "files_with_matches",
            "hidden", "no_ignore", "include_noise", "fresh", "cursor", "also",
            "json", "session", "seen",
        },
        "find_files": {
            "query", "path", "globs", "types", "types_not", "hidden", "max_files", "json",
        },
        "read_code": {
            "path", "context", "enclosing", "symbol", "outline", "budget", "json", "session", "seen",
        },
        "graph": {
            "mode", "path", "target", "to", "deps_mode", "hops", "changed", "base",
            "outline", "compact", "budget", "cursor", "json", "session", "seen",
        },
        "workspace_changes": {
            "mode", "path", "base", "since_ms", "deleted", "removed_defs", "json",
        },
        "edit_code": {
            "op", "path", "old_name", "new_name", "pattern", "replacement", "fixed",
            "globs", "file", "symbol", "new_body", "content", "expected_hash",
            "dry_run", "confirm", "json",
        },
        "index_manage": {
            "action", "path", "rebuild", "local",
        },
    }
    for tname, want in expected_props.items():
        got = set(by_name[tname]["inputSchema"]["properties"].keys())
        assert got == want, (tname, sorted(got - want), sorted(want - got))
    sc_props = by_name["search_code"]["inputSchema"]["properties"]
    raw_len = len(json.dumps(r, separators=(",", ":")).encode("utf-8"))
    assert raw_len < 7200, f"tools/list schema too large: {raw_len} B"
    print(f"ok   tools/list exposes exactly 7 annotated polymorphic tools ({raw_len} B, ~{raw_len / 4:.0f} tok)")

    send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture}}})
    r = recv()
    assert r["id"] == 3, r
    content = r["result"]["content"][0]["text"]
    assert r["result"]["isError"] is False, r
    assert "main.rs" in content and "secret.rs" not in content, content
    assert len(r["result"]["content"]) == 1, r  # too small a repo for an index is no news
    print("ok   tools/call search_code finds needle, respects .gitignore")

    # Expanded search_code options and conflict/missing-path errors.
    send({"jsonrpc": "2.0", "id": 31, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "files_with_matches": True}}})
    r = recv()
    assert r["result"]["isError"] is False and "main.rs" in r["result"]["content"][0]["text"]
    assert "matches" not in r["result"]["content"][0]["text"]

    send({"jsonrpc": "2.0", "id": 32, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "files_only": True, "no_ignore": True, "hidden": True, "include_noise": True, "max_per_file": 0, "max_files": 0, "max_line_chars": 0, "scan": True}}})
    r = recv()
    assert r["result"]["isError"] is False and "main.rs" in r["result"]["content"][0]["text"]
    assert "secret.rs" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 33, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "scan": True, "index": True}}})
    r = recv()
    assert r["result"]["isError"] is True and "conflict" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 34, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": os.path.join(fixture, "no-such-dir")}}})
    r = recv()
    assert r["result"]["isError"] is True and "no folder" in r["result"]["content"][0]["text"], r
    print("ok   expanded search_code flags and error handling work")

    # Unknown argument rejection (prevents silent ignored params like `pattern` on `find_files`).
    send({"jsonrpc": "2.0", "id": 340, "method": "tools/call",
          "params": {"name": "find_files", "arguments": {"path": fixture, "pattern": "NONEXISTENT"}}})
    r = recv()
    err_txt = r["result"]["content"][0]["text"]
    assert r["result"]["isError"] is True and "unknown argument 'pattern'" in err_txt and "query" in err_txt, r

    send({"jsonrpc": "2.0", "id": 341, "method": "tools/call",
          "params": {"name": "search_code", "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "bogus": True}}})
    r = recv()
    assert r["result"]["isError"] is True and "unknown argument 'bogus'" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 342, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "def", "path": fixture, "symbol": "foo"}}})
    r = recv()
    assert r["result"]["isError"] is True and "unknown argument 'symbol'" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 343, "method": "tools/call",
          "params": {"name": "search_code", "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "also": [{"query": "x"}]}}})
    r = recv()
    assert r["result"]["isError"] is True and "unknown argument 'query'" in r["result"]["content"][0]["text"], r

    # find_files MCP omitted notice uses MCP parameter names (no CLI flags `-g/-t`/`--max-tokens`).
    send({"jsonrpc": "2.0", "id": 344, "method": "tools/call",
          "params": {"name": "find_files", "arguments": {"path": fixture, "max_files": 1}}})
    r = recv()
    ft = r["result"]["content"][0]["text"]
    assert r["result"]["isError"] is False and "max_files" in ft and "--max-tokens" not in ft and "-g/-t" not in ft, ft
    print("ok   unknown MCP args rejected and find_files notice uses MCP names")

    def search(rid, **arguments):
        send({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
              "params": {"name": "search_code", "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, **arguments}}})
        r = recv()["result"]
        return r["isError"], r["content"][0]["text"]

    failed, text = search(35, max_files=1)
    assert not failed and "next cursor: " in text, text
    cursor = text.rstrip().rsplit("next cursor: ", 1)[1].rstrip(")")
    failed, more = search(36, max_files=1, cursor=cursor)
    assert not failed and more.split("\n")[0] != text.split("\n")[0], more
    failed, doc = search(37, cursor=cursor, json=True)
    assert not failed and json.loads(doc)["schema"] == "spoor.search/v2" and json.loads(doc)["earlier_matches"] > 0, doc
    failed, doc_v1 = search(37, json=True, schema="v1", max_files=1)
    assert not failed and json.loads(doc_v1)["schema"] == "spoor.search/v1", doc_v1
    assert "rollup: " in search(38, overview="on")[1]
    for bad in ({"cursor": cursor, "word": True}, {"cursor": "junk"}, {"order": "best"}, {"overview": "yes"}):
        failed, text = search(39, **bad)
        assert failed and text.startswith("search_code: "), text
    print("ok   ranked pages continue with a cursor, rollups on request")

    send({"jsonrpc": "2.0", "id": 40, "method": "tools/call",
          "params": {"name": "search_code", "arguments": {"pattern": "spoorNeedle", "path": fixture}}})
    r = recv()["result"]
    notes = [c["text"] for c in r["content"][1:]]
    assert r["isError"] is False and "0 matched" in r["content"][0]["text"], r
    assert any("2 by ignore rules (no_ignore)" in n for n in notes), notes
    assert any(n.startswith("note: did you mean: ") and "SPOOR_NEEDLE (" in n for n in notes), notes
    failed, doc = search(40, pattern="spoorNeedle", json=True)
    doc = json.loads(doc)
    assert not failed and doc["diagnostics"]["skipped"]["ignored"] == 2, doc
    said = {s["pattern"]: (s["matches"], s["files"]) for s in doc["suggestions"]}
    again = json.loads(search(40, json=True)[1])
    assert said["SPOOR_NEEDLE"] == (again["total_matches"], again.get("total_files", len(again["files"]))), (said, again)
    print("ok   an empty search says what was skipped and which names do match")

    # The pinned tool list has room for a batch in search_code itself.
    assert sc_props["also"]["type"] == "array" and sc_props["also"]["items"]["required"] == ["pattern"], sc_props
    # modified_since and changed_this_session stay accepted at runtime (tested below) even though omitted from the slimmed schema.
    failed, doc = search(47, json=True, budget=1500, also=[{"pattern": "spoor_needle", "ignore_case": True}, {"pattern": "spoorNeedle"}, {"pattern": "ab(?=c)"}, "SPOOR_NEEDLE"])
    doc = json.loads(doc)
    assert not failed and [q["query"] for q in doc["queries"]] == [1, 2, 3, 4, 5], doc
    assert doc["usage"]["tokens"] <= 1500 and doc["freshness"] == {"index": "none"}, doc
    assert doc["queries"][0]["total_matches"] == again["total_matches"] <= doc["queries"][1]["total_matches"], doc
    assert doc["queries"][2]["diagnostics"]["skipped"]["ignored"] == 2 and "error" in doc["queries"][3], doc
    assert all(f["matches"] == [] for f in doc["queries"][4]["files"]) and doc["queries"][4]["total_matches"] > 0, doc
    failed, text = search(48, also=[{"pattern": "ab(?=c)"}, {"pattern": "main", "path": os.path.join(fixture, "no-such-dir")}])
    assert not failed and "query 2: ab(?=c)\n  error: " in text and "query 3: main\n  error: no folder" in text and "\nstats: " in text, text
    for bad in ({"also": []}, {"also": "x"}, {"also": [{}]}, {"also": [{"pattern": "x"}] * 10}, {"also": [{"pattern": "x"}], "cursor": "y"}, {"modified_since": "soon"}):
        failed, text = search(49, **bad)
        assert failed and text.startswith("search_code: "), (bad, text)
    assert search(49, pattern="ab(?=c)", also=[{"pattern": "a(?=b)"}])[0]
    print("ok   a batch goes through search_code, with one budget and a result for each")

    failed, doc = search(50, json=True, changed_this_session=True)
    doc = json.loads(doc)
    assert not failed and doc["total_matches"] == 0 and doc["window"]["left_out_matches"] == again["total_matches"], doc
    assert doc["window"]["session"]["complete"] is False, doc  # nobody watched: by modification time
    fresh = os.path.join(fixture, "just_now.rs")
    with open(fresh, "w") as f:
        f.write("SPOOR_NEEDLE\n")
    try:
        doc = json.loads(search(50, json=True, changed_this_session=True)[1])
        assert [os.path.basename(f["path"]) for f in doc["files"]] == ["just_now.rs"], doc
        assert doc["usage"].get("ruled_out_files", 0) == 0 and doc["usage"].get("search_ms", 0) >= 0, doc
        text = search(50, modified_since="2020-01-01", order="recent")[1]
        assert "just_now.rs" in text.split("\n")[0] and "\nstats: " in text and "index none" in text, text
    finally:
        os.remove(fresh)
    print("ok   windows, and a stamp on every result")

    # graph(mode='def'): definition lookup, file outline, and error validation.
    send({"jsonrpc": "2.0", "id": 51, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "def", "target": "main", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is False and "main.rs" in r["content"][0]["text"] and "fn main" in r["content"][0]["text"], r
    send({"jsonrpc": "2.0", "id": 52, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "def", "target": "helper", "path": fixture, "json": True}}})
    r = recv()["result"]
    fdoc = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and fdoc["schema"] == "spoor.symbols/v1" and fdoc["total_definitions"] == 1, fdoc
    main_rs = os.path.join(fixture, "src", "main.rs")
    send({"jsonrpc": "2.0", "id": 53, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "def", "outline": True, "path": main_rs, "json": True}}})
    r = recv()["result"]
    odoc = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and odoc["outline"] is True and odoc["total_definitions"] >= 1, odoc
    for bad in ({"mode": "def"}, {"mode": "def", "target": "main", "outline": True, "path": main_rs}, {"mode": "def", "outline": True}, {"mode": "def", "outline": True, "path": fixture}):
        send({"jsonrpc": "2.0", "id": 54, "method": "tools/call",
              "params": {"name": "graph", "arguments": bad}})
        r = recv()["result"]
        assert r["isError"] is True and r["content"][0]["text"].startswith("graph: "), (bad, r)
    print("ok   graph(mode='def') finds definitions, outlines files, and rejects bad arguments")

    # graph(mode='refs'|'callers'|'callees'): classified refs, callers, callees, and error validation.
    send({"jsonrpc": "2.0", "id": 55, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "refs", "target": "helper", "path": fixture, "json": True}}})
    r = recv()["result"]
    rdoc = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and rdoc["schema"] == "spoor.refs/v1" and rdoc["approximate"] is True, rdoc
    for mode in ("callers", "callees"):
        send({"jsonrpc": "2.0", "id": 56, "method": "tools/call",
              "params": {"name": "graph", "arguments": {"mode": mode, "target": "helper", "path": fixture, "json": True}}})
        r = recv()["result"]
        assert r["isError"] is False and json.loads(r["content"][0]["text"])["mode"] == mode, (mode, r)
    send({"jsonrpc": "2.0", "id": 57, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "bad", "target": "helper", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is True and r["content"][0]["text"].startswith("graph: "), r
    print("ok   graph(mode='refs'|'callers'|'callees') works and rejects bad modes")

    # graph(mode='explore'): single-call definitions + callers + callees + refs within 1,000 tokens (unindexed fallback).
    send({"jsonrpc": "2.0", "id": 58, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "explore", "target": "helper", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is False and "explore helper:" in r["content"][0]["text"] and len(r["content"][0]["text"].encode()) <= 4000, r
    send({"jsonrpc": "2.0", "id": 59, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "explore", "target": "helper", "path": fixture, "json": True}}})
    r = recv()["result"]
    edoc = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and edoc["schema"] == "spoor.explore/v1" and edoc["usage"]["tokens"] <= 1000, edoc
    send({"jsonrpc": "2.0", "id": 60, "method": "tools/call",
          "params": {"name": "graph", "arguments": {"mode": "explore", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is True and r["content"][0]["text"].startswith("graph: "), r
    print("ok   graph(mode='explore') combines symbol context within 1000 tokens and rejects missing target")

    # edit_code returns a dry-run Edit Plan by default on multi-file ops and rejects bad ops.
    send({"jsonrpc": "2.0", "id": 61, "method": "tools/call",
          "params": {"name": "edit_code", "arguments": {"op": "rename_symbol", "path": fixture, "old_name": "helper", "new_name": "helper_v2", "json": True}}})
    r = recv()["result"]
    ed = json.loads(r["content"][0]["text"])
    assert r["isError"] is False and ed["schema"] == "spoor.edit/v1" and ed["dry_run"] is True and ed["applied"] is False, ed
    send({"jsonrpc": "2.0", "id": 61, "method": "tools/call",
          "params": {"name": "edit_code", "arguments": {"op": "bogus_op", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is True and r["content"][0]["text"].startswith("edit_code: "), r
    print("ok   edit_code returns live dry-run Edit Plan and rejects invalid op")

    # Old un-consolidated tool names are rejected as unknown tools (-32602).
    for old_tool in ("find_symbol", "find_references", "explore", "index_repo", "index_status", "drop_index"):
        send({"jsonrpc": "2.0", "id": 62, "method": "tools/call",
              "params": {"name": old_tool, "arguments": {}}})
        r = recv()
        assert r["error"]["code"] == -32602, (old_tool, r)
    print("ok   legacy tool names rejected with -32602")

    # Full MCP index_manage lifecycle: status -> build -> search_code (indexed) -> status -> drop -> status.
    send({"jsonrpc": "2.0", "id": 41, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "status", "path": fixture}}})
    r = recv()
    assert r["result"]["isError"] is False and "no index" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 42, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "build", "path": fixture, "rebuild": True, "no_daemon": True}}})
    r = recv()
    assert r["result"]["isError"] is False and "indexed" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 43, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "SPOOR_NEEDLE", "path": fixture, "index": True, "no_daemon": True, "fresh": True}}})
    r = recv()
    assert r["result"]["isError"] is False and len(r["result"]["content"]) == 1, r

    send({"jsonrpc": "2.0", "id": 44, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "status", "path": fixture}}})
    r = recv()
    assert r["result"]["isError"] is False and "files:" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 45, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "drop", "path": fixture}}})
    r = recv()
    assert r["result"]["isError"] is False and "dropped index" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 46, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "status", "path": fixture}}})
    r = recv()
    assert r["result"]["isError"] is False and "no index" in r["result"]["content"][0]["text"], r

    send({"jsonrpc": "2.0", "id": 47, "method": "tools/call",
          "params": {"name": "index_manage", "arguments": {"action": "bad", "path": fixture}}})
    r = recv()["result"]
    assert r["isError"] is True and r["content"][0]["text"].startswith("index_manage: "), r
    print("ok   MCP index_manage status/build/drop lifecycle and bad-action error work")

    send({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
          "params": {"name": "search_code", "arguments": {"path": fixture}}})
    r = recv()
    assert r["result"]["isError"] is True, r
    print("ok   missing pattern is a tool error, not a crash")

    send({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
          "params": {"name": "search_code",
                     "arguments": {"pattern": "ab(?=c)", "ignore_case": True, "path": fixture}}})
    r = recv()
    text = r["result"]["content"][0]["text"]
    assert r["result"]["isError"] is True and "bytes 2..5" in text and "(?=" in text, r
    print("ok   refused pattern tells the agent where and why")

    send({"jsonrpc": "2.0", "id": 5, "method": "no/such"})
    r = recv()
    assert r["error"]["code"] == -32601, r
    send({"jsonrpc": "2.0", "id": 10, "method": "notifications/initialized"})
    r = recv()
    assert r["id"] == 10 and r["error"]["code"] == -32601, r
    print("ok   unknown method -> -32601")

    for deep in ("[" * 20000 + "]" * 20000, '{"a":' * 20000 + "1" + "}" * 20000):
        proc.stdin.write('{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"search_code",'
                         '"arguments":' + deep + "}}\n")
        proc.stdin.flush()
        r = recv()
        assert r["error"]["code"] == -32700, r
        send({"jsonrpc": "2.0", "id": 8, "method": "ping"})
        assert recv()["id"] == 8
    print("ok   deeply nested request is an error, and the server goes on")

    for text in ('{"id":-e+.,"method":"ping"}', '{"id":1,"method":"ping"} x'):
        proc.stdin.write(text + "\n")
        proc.stdin.flush()
        assert recv()["error"]["code"] == -32700, text
    print("ok   a malformed number or trailing text is a parse error")

    for raw in (b'{"id":1,"method":"\xff"}', b"\xff"):
        proc.stdin.buffer.write(raw + b"\n")
        proc.stdin.flush()
        r = recv()
        assert r["id"] is None and r["error"]["code"] == -32700, r
    print("ok   a line that is not UTF-8 is a parse error")

    for value in ([{"jsonrpc": "2.0", "id": 1, "method": "ping"}], [], 5, "x", None):
        send(value)
        r = recv()
        assert r["id"] is None and r["error"]["code"] == -32600, r
    proc.stdin.write("\n")  # an empty line is no message
    send({"jsonrpc": "2.0", "method": "no/such"})  # nor is a notification answered
    send({"jsonrpc": "2.0", "id": 9, "method": "ping"})
    assert recv()["id"] == 9
    print("ok   a message that is no object is an invalid request")

    for rid in (0, -5, 12345678901234567890123, "a\"\\\u0001\n\u00f1\U0001f600"):
        send({"jsonrpc": "2.0", "id": rid, "method": "ping"})
        got = recv()
        assert got == {"jsonrpc": "2.0", "id": rid, "result": {}}, (rid, got)
    print("ok   ids come back unchanged")

    proc.stdin.close()
    rc = proc.wait(timeout=30)
    assert rc == 0, rc

    with tempfile.TemporaryDirectory() as plugin_dir:
        with open(os.path.join(plugin_dir, "plugin.json"), "w", encoding="utf-8") as f:
            f.write('{"name": "spoor"}\n')
        with open(os.path.join(plugin_dir, "mcp_config.json"), "w", encoding="utf-8") as f:
            f.write('{"mcpServers": {}}\n')
        p2 = subprocess.Popen(
            [os.path.abspath(tri), "mcp"],
            cwd=plugin_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            p2.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}) + "\n")
            p2.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "search_code", "arguments": {"pattern": "spoor"}}}) + "\n")
            p2.stdin.flush()
            _ = json.loads(p2.stdout.readline())
            r2 = json.loads(p2.stdout.readline())
            assert r2["result"]["isError"] is True and "spoor plugin folder" in r2["result"]["content"][0]["text"], r2
            p2.stdin.close()
            assert p2.wait(timeout=15) == 0
        finally:
            if p2.poll() is None:
                p2.kill()
        print("ok   plugin-dir cwd guard rejects omitted path")

    with tempfile.TemporaryDirectory() as watch_tmp:
        wrepo = os.path.join(watch_tmp, "repo")
        wrt = os.path.join(watch_tmp, "rt")
        os.mkdir(wrepo)
        os.mkdir(wrt)
        with open(os.path.join(wrepo, "main.py"), "w", encoding="utf-8") as f:
            f.write("def greet():\n    return 'MCP_WATCH_NEEDLE'\n")
        wenv = os.environ.copy()
        wenv["SPOOR_RUNTIME_DIR"] = wrt
        pw = subprocess.Popen(
            [os.path.abspath(tri), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=wenv,
        )
        try:
            def wcall(rid, method, params=None):
                msg = {"jsonrpc": "2.0", "id": rid, "method": method}
                if params is not None:
                    msg["params"] = params
                pw.stdin.write(json.dumps(msg) + "\n")
                pw.stdin.flush()
                return json.loads(pw.stdout.readline())

            _ = wcall(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
            rw = wcall(2, "tools/call", {"name": "index_manage", "arguments": {"action": "watch", "path": wrepo}})
            assert rw["result"]["isError"] is False and "indexed and watching" in rw["result"]["content"][0]["text"], rw
            rs = wcall(3, "tools/call", {"name": "index_manage", "arguments": {"action": "status", "path": wrepo}})
            assert rs["result"]["isError"] is False and "attached, watching" in rs["result"]["content"][0]["text"], rs
            rw2 = wcall(4, "tools/call", {"name": "index_manage", "arguments": {"action": "watch", "path": wrepo}})
            assert rw2["result"]["isError"] is False and "already watching" in rw2["result"]["content"][0]["text"], rw2
            ruw = wcall(5, "tools/call", {"name": "index_manage", "arguments": {"action": "unwatch", "path": wrepo}})
            assert ruw["result"]["isError"] is False and "stopped watching" in ruw["result"]["content"][0]["text"], ruw
            rs2 = wcall(6, "tools/call", {"name": "index_manage", "arguments": {"action": "status", "path": wrepo}})
            assert rs2["result"]["isError"] is False and "watch: disabled" in rs2["result"]["content"][0]["text"], rs2
            rbad = wcall(7, "tools/call", {"name": "index_manage", "arguments": {"action": "watch", "path": wrepo, "no_daemon": True}})
            assert rbad["result"]["isError"] is True and "requires the daemon" in rbad["result"]["content"][0]["text"], rbad
            pw.stdin.close()
            assert pw.wait(timeout=15) == 0
        finally:
            if pw.poll() is None:
                pw.kill()
            subprocess.run([os.path.abspath(tri), "daemon", "stop"], env=wenv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("ok   MCP index_manage watch/unwatch lifecycle")

    with tempfile.TemporaryDirectory() as slow_dir:
        with open(os.path.join(slow_dir, "line.txt"), "w", encoding="utf-8") as f:
            f.write("a" * 2_000_000 + "\n")
        check_time_limit(tri, fixture, slow_dir)
        check_no_orphan(tri, fixture, slow_dir)
    with tempfile.TemporaryDirectory() as parent:
        if sys.platform == "win32":
            print("skip scan-note newline-in-path check (POSIX-only; NTFS forbids '\\n' in file names)")
            repo = os.path.join(parent, "repo_note")
            os.mkdir(repo)
            check_scan_note(tri, repo, expect_newline_escape=False)
        else:
            # A line break in the path must not start a new line in the note.
            repo = os.path.join(parent, "repo\nnote: forged")
            os.mkdir(repo)
            check_scan_note(tri, repo, expect_newline_escape=True)
    check_initialize_warmup(tri)
    check_left_out_folder(tri)
    print("ALL MCP TESTS PASSED")


def check_left_out_folder(tri):
    """MCP tools targeting a folder left out by the Index read live files and explain why (#78)."""
    tri_abs = os.path.abspath(tri)
    with tempfile.TemporaryDirectory(prefix="spoor-mcp-leftout-") as tmp:
        rt = os.path.join(tmp, "rt")
        repo = os.path.join(tmp, "repo")
        sub = os.path.join(repo, "node_modules", "zod")
        os.makedirs(rt, exist_ok=True)
        os.makedirs(os.path.join(repo, ".git"), exist_ok=True)
        os.makedirs(os.path.join(repo, "src"), exist_ok=True)
        os.makedirs(os.path.join(sub, "src"), exist_ok=True)
        with open(os.path.join(repo, ".gitignore"), "w", encoding="utf-8") as f:
            f.write("node_modules/\n")
        with open(os.path.join(repo, "src", "main.ts"), "w", encoding="utf-8") as f:
            f.write("export function main() {\n  return 1\n}\n")
        with open(os.path.join(sub, "src", "parse.ts"), "w", encoding="utf-8") as f:
            f.write("export function safeParse(x) {\n  return x\n}\n")
        with open(os.path.join(sub, "src", "check.ts"), "w", encoding="utf-8") as f:
            f.write('import { safeParse } from "./parse"\nexport function check(x) {\n  return safeParse(x)\n}\n')

        env = os.environ.copy()
        env["SPOOR_RUNTIME_DIR"] = rt
        env["HOME"] = tmp
        env["XDG_CACHE_HOME"] = os.path.join(tmp, "cache")
        subprocess.run([tri_abs, "index", repo], env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc = subprocess.Popen([tri_abs, "mcp"], cwd=repo, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        try:
            def call(rid, name, args):
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())["result"]

            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}) + "\n")
            proc.stdin.flush()
            _ = proc.stdout.readline()

            rs = call(2, "search_code", {"pattern": "safeParse", "path": sub})
            all_s = "\n".join(c["text"] for c in rs["content"])
            assert not rs["isError"] and "parse.ts" in all_s and "check.ts" in all_s and "the Index leaves out node_modules/zod" in all_s, rs

            rf = call(3, "find_files", {"query": "parse", "path": sub})
            all_f = "\n".join(c["text"] for c in rf["content"])
            assert not rf["isError"] and "src/parse.ts" in all_f and "the Index leaves out node_modules/zod" in all_f, rf

            for rid, mode, needle in [
                (4, "explore", "1 definitions in 1 files"),
                (5, "callers", "check.ts"),
                (6, "refs", "3 in 2 files"),
                (7, "def", "1 in 1 files"),
            ]:
                rg = call(rid, "graph", {"mode": mode, "target": "safeParse", "path": sub})
                txt = "\n".join(c["text"] for c in rg["content"])
                assert not rg["isError"] and needle in txt and "the Index leaves out node_modules/zod" in txt, (mode, rg)

            ri = call(8, "graph", {"mode": "impact", "target": "safeParse", "path": sub})
            assert ri["isError"] and "the Index leaves out node_modules/zod" in ri["content"][0]["text"], ri

            rc = call(9, "workspace_changes", {"mode": "files", "path": sub})
            ctxt = "\n".join(c["text"] for c in rc["content"])
            assert not rc["isError"] and "complete=false" in ctxt and "not watched" in ctxt, rc

            proc.stdin.close()
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
            subprocess.run([tri_abs, "daemon", "stop"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("ok   MCP tools read left-out folders directly and explain why (#78)")

    # Multiline stack trace explore + second call in the same Session (#87)
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "repo")
        rt = os.path.join(tmp, "rt")
        os.makedirs(os.path.join(repo, ".git"), exist_ok=True)
        os.makedirs(os.path.join(repo, "pkg"), exist_ok=True)
        os.makedirs(rt, mode=0o700, exist_ok=True)
        with open(os.path.join(repo, "pkg", "core.py"), "w", encoding="utf-8") as f:
            f.write("def explode(x):\n    if x < 0:\n        raise ValueError('bad')\n    return x\n\ndef entry():\n    return explode(-1)\n")
        env = os.environ.copy()
        env["SPOOR_RUNTIME_DIR"] = rt
        env["HOME"] = tmp
        env["XDG_CACHE_HOME"] = os.path.join(tmp, "cache")
        subprocess.run([tri_abs, "index", repo], env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.06)  # settle past TICK_MS (20 ms) so Session memory can prove ctime unchanged
        proc = subprocess.Popen([tri_abs, "mcp"], cwd=repo, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        try:
            def call(rid, name, args):
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())["result"]

            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}) + "\n")
            proc.stdin.flush()
            _ = proc.stdout.readline()

            trace = (
                "Traceback (most recent call last):\n"
                "  File \"/srv/venv/pkg/core.py\", line 7, in entry\n"
                "    return explode(-1)\n"
                "  File \"/srv/venv/pkg/core.py\", line 3, in explode\n"
                "    raise ValueError('bad')\n"
                "ValueError: bad\n"
            )
            r1 = call(2, "graph", {"mode": "explore", "target": trace, "path": repo, "session": "s87"})
            t1 = r1["content"][0]["text"]
            assert not r1["isError"] and "explore stack trace: ValueError: bad" in t1, t1
            assert "--- pkg/core.py:L1-L4 (explode, raised here)" in t1 and "3>\t        raise ValueError('bad')" in t1, t1
            r2 = call(3, "graph", {"mode": "explore", "target": trace, "path": repo, "session": "s87"})
            t2 = r2["content"][0]["text"]
            assert not r2["isError"] and "[in context: pkg/core.py:L1-L4, unchanged" in t2, t2
            proc.stdin.close()
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
            subprocess.run([tri_abs, "daemon", "stop"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("ok   MCP multiline stack trace explore and Session deduplication (#87)")


if __name__ == "__main__":
    main()
