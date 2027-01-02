#!/usr/bin/env python3
"""End-to-end tests for N4 (`spoor explore` and MCP `explore`).

Verifies single-call combination of definitions, callable callees, approximate
callers, and key references under the 1,000-token (4,000 B) default budget,
`spoor.explore/v1` JSON schema, exact omission accounting, ambiguity disclosure,
usage errors, exit-1 empty handling, daemon/disk/scan parity, 0-byte index
guardrail, live edits, and MCP `explore`.

Usage: python3 tests/test_explore.py [./spoor]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SPOOR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./spoor")


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def run_cli(args, env):
    return subprocess.run([SPOOR, *args], capture_output=True, text=True, env=env, timeout=60, check=False)


def dir_size(path):
    return sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(path) for f in fs)


def dir_entries(path):
    return {os.path.relpath(os.path.join(dp, f), path) for dp, _, fs in os.walk(path) for f in fs}


class McpClient:
    def __init__(self, env):
        self.proc = subprocess.Popen(
            [SPOOR, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
        )
        self.rid = 0
        self.call("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "spoor-explore-test", "version": "0"}})
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proc.stdin.flush()

    def call(self, method, params):
        self.rid += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.rid, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        assert line, "MCP server closed unexpectedly"
        msg = json.loads(line)
        assert msg["id"] == self.rid, msg
        return msg

    def explore(self, **arguments):
        args = {"mode": "explore", **arguments}
        if "name" in args:
            args["target"] = args.pop("name")
        return self.call("tools/call", {"name": "graph", "arguments": args})["result"]

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=15)
        except Exception:
            self.proc.kill()


def populate_repo(repo):
    os.makedirs(os.path.join(repo, ".git"), exist_ok=True)
    # Django-like QuerySet with methods and 20 files referencing/calling it
    write(repo, "db/models/query.py", (
        "class QuerySet:\n"
        "    def filter(self, *args):\n"
        "        return self._clone()\n"
        "    def count(self):\n"
        "        return len(self)\n"
    ))
    for i in range(20):
        write(repo, f"db/consumers/c{i:02d}.py", (
            "from db.models.query import QuerySet\n"
            f"class Sub_{i:02d}(QuerySet):\n"
            f"    pass\n"
            f"def build_{i:02d}():\n"
            f"    return QuerySet()\n"
        ))
    # Function with callees, callers, imports, docs
    write(repo, "src/dates.py", (
        "from pkg.time import parse_datetime\n"
        "def parse_datetime(value):\n"
        "    m = datetime_re.match(value)\n"
        "    return get_fixed_timezone(m)\n"
        "def handler(raw):\n"
        "    return parse_datetime(raw)\n"
    ))
    write(repo, "README.md", "# Dates\nUse parse_datetime for ISO strings.\n")
    # Ambiguous symbol defined in 3 files
    write(repo, "src/a.py", "def save(x):\n    write_disk(x)\n")
    write(repo, "src/b.rs", "pub fn save(x: i32) { flush_buf(x); }\n")
    write(repo, "src/c.ts", "export function save(x: number) { return store(x); }\n")


def main():
    work = tempfile.mkdtemp(prefix="spoor-exp-")
    env = os.environ.copy()
    env["SPOOR_RUNTIME_DIR"] = os.path.join(work, "rt")
    env["SPOOR_CACHE_DIR"] = os.path.join(work, "cache")
    repo = os.path.join(work, "repo")
    populate_repo(repo)
    try:
        # 1. explore parse_datetime: defs + callees + callers + refs + ambiguity in one <=4000B call
        r = run_cli(["explore", "parse_datetime", repo], env)
        assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
        assert len(r.stdout.encode()) <= 4000, len(r.stdout.encode())
        for needle in ("explore parse_datetime:", "definitions:", "datetime_re.match", "get_fixed_timezone", "callers:", "handler", "references:", "README.md", "no type resolution"):
            assert needle in r.stdout, (needle, r.stdout)
        print("ok   spoor explore combines definitions, callees, callers, refs, and ambiguity in one call")

        # 2. explore QuerySet: <=4000B (<=4065B target), finds class QuerySet + >=3 files, declares omissions
        rq = run_cli(["explore", "QuerySet", repo], env)
        assert rq.returncode == 0, (rq.returncode, rq.stdout, rq.stderr)
        assert len(rq.stdout.encode()) <= 4000, len(rq.stdout.encode())
        assert "db/models/query.py" in rq.stdout and "class QuerySet" in rq.stdout, rq.stdout
        consumer_hits = sum(f"c{i:02d}.py" in rq.stdout for i in range(20))
        assert consumer_hits >= 3, (consumer_hits, rq.stdout)
        assert "omitted" in rq.stdout, rq.stdout
        print(f"ok   spoor explore QuerySet fits in {len(rq.stdout.encode())} B with {consumer_hits} consumer files and omission notice")

        # 3. JSON contract spoor.explore/v1 + exact accounting
        rqj = run_cli(["explore", "QuerySet", repo, "--json"], env)
        assert rqj.returncode == 0, (rqj.returncode, rqj.stdout, rqj.stderr)
        assert len(rqj.stdout.encode()) <= 4000, len(rqj.stdout.encode())
        doc = json.loads(rqj.stdout)
        assert doc["schema"] == "spoor.explore/v1" and doc["approximate"] is True, doc
        assert doc["usage"]["tokens"] <= 1000, doc["usage"]
        assert doc["truncated"] is True, doc
        assert len(doc["definitions"]) + doc["omitted"]["definitions"] == doc["summary"]["definitions"], doc
        assert len(doc["callers"]) + doc["omitted"]["callers"] == doc["summary"]["callers"], doc
        assert len(doc["references"]) + doc["omitted"]["references"] == doc["summary"]["other_references"], doc
        assert doc["shown_files"] + doc["omitted"]["files"] == doc["summary"]["total_files"], doc
        assert "freshness" in doc and "ambiguity" in doc, doc
        print("ok   spoor explore --json emits valid spoor.explore/v1 under 1000 tokens with exact counts")

        # 4. Ambiguous symbol
        rs = run_cli(["explore", "save", repo], env)
        assert rs.returncode == 0 and "save has 3 definitions across 3 files" in rs.stdout, rs.stdout
        print("ok   ambiguous symbol reports definition count across files")

        # 5. Empty symbol (exit 1) and usage errors (exit 2)
        re_empty = run_cli(["explore", "no_such_symbol_xyz", repo], env)
        assert re_empty.returncode == 1, re_empty.returncode
        for bad in (["explore"], ["explore", "a.*b", repo], ["explore", "save", repo, "--scan", "--index"], ["explore", "save", os.path.join(repo, "missing")]):
            rb = run_cli(bad, env)
            assert rb.returncode == 2, (bad, rb.returncode, rb.stdout, rb.stderr)
        print("ok   empty symbol exits 1 and usage errors exit 2")

        # 6. Index + daemon parity + 0-byte index guardrail + live edit
        assert run_cli(["index", "--local", repo], env).returncode == 0
        spoor_dir = os.path.join(repo, ".spoor")
        before_bytes, before_entries = dir_size(spoor_dir), dir_entries(spoor_dir)
        assert "sym.bgi" not in before_entries
        d_doc = json.loads(run_cli(["explore", "QuerySet", repo, "--no-graph", "--json"], env).stdout)
        nd_doc = json.loads(run_cli(["explore", "QuerySet", repo, "--no-graph", "--no-daemon", "--json"], env).stdout)
        sc_doc = json.loads(run_cli(["explore", "QuerySet", repo, "--no-graph", "--scan", "--json"], env).stdout)
        assert d_doc["summary"] == nd_doc["summary"] == sc_doc["summary"]
        assert d_doc["freshness"]["index"] == "live", d_doc["freshness"]
        assert nd_doc["freshness"]["index"] != "live", nd_doc["freshness"]
        assert dir_size(spoor_dir) == before_bytes and dir_entries(spoor_dir) == before_entries

        # Default CLI explore auto-uses Code Graph + verbatim sources; --compact omits sources; --session deduplicates
        g_def = run_cli(["explore", "QuerySet", repo, "--json", "--seen", "full"], env)
        assert g_def.returncode == 0, (g_def.returncode, g_def.stdout, g_def.stderr)
        g_doc = json.loads(g_def.stdout)
        assert g_doc["schema"] == "spoor.graph/v1" and isinstance(g_doc.get("sources"), list) and len(g_doc["sources"]) >= 1, g_doc
        g_cmp = run_cli(["explore", "QuerySet", repo, "--compact", "--json"], env)
        assert g_cmp.returncode == 0 and "sources" not in json.loads(g_cmp.stdout), (g_cmp.returncode, g_cmp.stdout)
        s1 = run_cli(["explore", "QuerySet", repo, "--session", "cli-ex1"], env)
        assert s1.returncode == 0 and "1\tclass QuerySet:" in s1.stdout, (s1.returncode, s1.stdout)
        s2 = run_cli(["explore", "QuerySet", repo, "--session", "cli-ex1"], env)
        assert s2.returncode == 0 and "[in context:" in s2.stdout, (s2.returncode, s2.stdout)

        write(repo, "db/live_qs.py", "def live_user():\n    return QuerySet()\n")
        deadline = time.monotonic() + 2.0
        live = json.loads(run_cli(["explore", "QuerySet", repo, "--no-graph", "--budget", "0", "--json"], env).stdout)
        while not any(c["path"].endswith("live_qs.py") for c in live["callers"]) and time.monotonic() < deadline:
            time.sleep(0.05)
            live = json.loads(run_cli(["explore", "QuerySet", repo, "--no-graph", "--budget", "0", "--json"], env).stdout)
        assert any(c["path"].endswith("live_qs.py") for c in live["callers"]), live["callers"]
        print("ok   daemon/disk/scan parity holds, index grows by 0 bytes, auto-graph + session dedup work, live edits are seen")

        # 7. MCP graph(mode='explore') end-to-end (verbatim default, compact, multi-mode, Session dedup, live scan=True)
        time.sleep(0.06)
        mcp = McpClient(env)
        try:
            # Default verbatim explore <= 12,000 B (3,000 tokens)
            m1 = mcp.explore(name="QuerySet", path=repo)
            t1 = m1["content"][0]["text"]
            assert m1["isError"] is False and len(t1.encode()) <= 12000 and "QuerySet" in t1, m1
            assert "no need to re-read shown lines with Read" in t1, t1
            assert "use read_code for more" not in t1, t1
            assert "1\tclass QuerySet:" in t1 and "2\t    def filter(" in t1, t1

            # Compact metadata-only mode <= 4,000 B
            mc = mcp.explore(name="QuerySet", path=repo, compact=True)
            tc = mc["content"][0]["text"]
            assert mc["isError"] is False and len(tc.encode()) <= 4000 and "QuerySet" in tc, mc
            assert "1\tclass QuerySet:" not in tc and "sources (" not in tc, tc

            # JSON mode includes sources array
            m2 = mcp.explore(name="QuerySet", path=repo, json=True, seen="full")
            d2 = json.loads(m2["content"][0]["text"])
            assert m2["isError"] is False and d2["schema"] == "spoor.graph/v1" and d2["mode"] == "explore", d2
            assert isinstance(d2.get("sources"), list) and len(d2["sources"]) >= 1, d2

            # Multi-symbol query with auto call_path + file-path + natural-language queries
            m_ms = mcp.explore(name="handler parse_datetime", path=repo)
            t_ms = m_ms["content"][0]["text"]
            assert m_ms["isError"] is False and "call_paths (" in t_ms and "handler" in t_ms and "parse_datetime" in t_ms, t_ms
            assert "def handler(" in t_ms and "def parse_datetime(" in t_ms, t_ms

            m_fp = mcp.explore(name="src/dates.py", path=repo, seen="full")
            t_fp = m_fp["content"][0]["text"]
            assert m_fp["isError"] is False and "parse_datetime" in t_fp and "def parse_datetime(" in t_fp, t_fp

            m_nl = mcp.explore(name="how does handler parse datetime", path=repo, seen="full")
            t_nl = m_nl["content"][0]["text"]
            assert m_nl["isError"] is False and "parse_datetime" in t_nl and "def parse_datetime(" in t_nl, t_nl

            # Session In Context dedup: repeat explore -> stub, seen=full -> body, follow-up read_code -> stub, edit invalidates
            m_rep = mcp.explore(name="QuerySet", path=repo)
            t_rep = m_rep["content"][0]["text"]
            assert m_rep["isError"] is False and "[in context:" in t_rep and "unchanged" in t_rep, t_rep
            assert "1\tclass QuerySet:" not in t_rep, t_rep

            m_full = mcp.explore(name="QuerySet", path=repo, seen="full")
            t_full = m_full["content"][0]["text"]
            assert m_full["isError"] is False and "1\tclass QuerySet:" in t_full, t_full

            # Ensure dates.py is remembered cleanly, then check read_code shares Session memory
            time.sleep(0.06)
            m_d1 = mcp.explore(name="parse_datetime", path=repo, session="shared-s1")
            assert m_d1["isError"] is False and "def parse_datetime(" in m_d1["content"][0]["text"], m_d1
            rc = mcp.call("tools/call", {"name": "read_code", "arguments": {
                "path": os.path.join(repo, "src/dates.py"), "symbol": "parse_datetime", "session": "shared-s1"
            }})["result"]
            assert rc["isError"] is False and "[in context:" in rc["content"][0]["text"], rc

            # Edit invalidates immediately on next explore
            write(repo, "src/dates.py", (
                "from pkg.time import parse_datetime\n"
                "def parse_datetime(value):\n"
                "    # updated body\n"
                "    m = datetime_re.match(value)\n"
                "    return get_fixed_timezone(m)\n"
                "def handler(raw):\n"
                "    return parse_datetime(raw)\n"
            ))
            deadline = time.monotonic() + 2.0
            t_chg = mcp.explore(name="parse_datetime", path=repo, session="shared-s1")["content"][0]["text"]
            while "# updated body" not in t_chg and time.monotonic() < deadline:
                time.sleep(0.05)
                t_chg = mcp.explore(name="parse_datetime", path=repo, session="shared-s1")["content"][0]["text"]
            assert "# updated body" in t_chg and "def parse_datetime(" in t_chg, t_chg

            m2_live = mcp.explore(name="QuerySet", path=repo, scan=True, json=True)
            d2_live = json.loads(m2_live["content"][0]["text"])
            assert m2_live["isError"] is False and d2_live["schema"] == "spoor.explore/v1" and d2_live["usage"]["tokens"] <= 1000, d2_live
            m3 = mcp.explore(name="QuerySet", path=repo, scan=True, budget=0, json=True)
            d3 = json.loads(m3["content"][0]["text"])
            assert d3["truncated"] is False and d3["omitted"]["callers"] == 0, d3
            err = mcp.explore(path=repo)
            assert err["isError"] is True and err["content"][0]["text"].startswith("graph: "), err
        finally:
            mcp.close()
        print("ok   MCP explore verbatim, compact, multi-symbol, file-path, NL, Session dedup, and errors pass")

        # 8. Rust module-path lookup + #[cfg(test)] separation in callers, impact, and explore
        rs_repo = os.path.join(work, "rs_repo")
        os.makedirs(os.path.join(rs_repo, ".git"), exist_ok=True)
        write(rs_repo, "crates/ruff-linter/src/linter.rs", (
            "pub fn check_path(path: &str) -> bool {\n"
            "    !path.is_empty()\n"
            "}\n"
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    use super::check_path;\n"
            "    #[test]\n"
            "    fn test_local() {\n"
            "        check_path(\"a.py\");\n"
            "    }\n"
            "}\n"
        ))
        write(rs_repo, "crates/ruff/src/commands/check.rs", (
            "use ruff_linter::linter::check_path;\n"
            "pub fn run_check() -> bool {\n"
            "    check_path(\"b.py\")\n"
            "}\n"
        ))
        write(rs_repo, "crates/ruff-linter/src/noqa.rs", (
            "use crate::linter::check_path;\n"
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    fn test_noqa_helper() {\n"
            "        check_path(\"c.py\");\n"
            "    }\n"
            "}\n"
        ))
        assert run_cli(["index", "--local", rs_repo], env).returncode == 0
        mcp_rs = McpClient(env)
        try:
            mc = mcp_rs.call("tools/call", {"name": "graph", "arguments": {
                "mode": "callers", "target": "ruff_linter::linter::check_path", "path": rs_repo,
            }})["result"]
            tc = mc["content"][0]["text"]
            assert mc["isError"] is False and "commands/check.rs" in tc and "noqa.rs" in tc, tc
            assert tc.find("commands/check.rs") < tc.find("noqa.rs"), tc
            assert "[test]" in tc and "test_noqa_helper" in tc, tc
            # One reply closes the question: where it is defined, each call with its text, and the text check.
            assert "\ndefined at crates/ruff-linter/src/linter.rs:" in tc and 'check_path("c.py");' in tc, tc
            assert "\ntext check: `check_path` occurs in " in tc, tc
            # The CLI without a daemon reads the same from disk.
            cold = run_cli(["graph", "callers", "ruff_linter::linter::check_path", rs_repo, "--no-daemon"], env)
            assert cold.returncode == 0 and cold.stdout.strip() == tc.strip(), (cold.stdout, tc)
            jc = json.loads(mcp_rs.call("tools/call", {"name": "graph", "arguments": {
                "mode": "callers", "target": "ruff_linter::linter::check_path", "path": rs_repo, "json": True,
            }})["result"]["content"][0]["text"])
            assert all("check_path" in c["text"] for c in jc["callers"]) and jc["text_check"].startswith("text check: "), jc
            assert jc["defined_at"][0].startswith("crates/ruff-linter/src/linter.rs:") and jc["truncated"] is False, jc

            mi = mcp_rs.call("tools/call", {"name": "graph", "arguments": {
                "mode": "impact", "target": "ruff_linter::linter::check_path", "path": rs_repo, "json": True,
            }})["result"]
            di = json.loads(mi["content"][0]["text"])
            assert mi["isError"] is False, di
            prod_files = {f["path"] for f in di["impacted_files"]}
            test_files = {f["path"] for f in di["affected_tests"]}
            prod_defs = {d["name"] for d in di["impacted_defs"]}
            assert "crates/ruff/src/commands/check.rs" in prod_files, di
            assert "crates/ruff-linter/src/noqa.rs" not in prod_files and "crates/ruff-linter/src/noqa.rs" in test_files, di
            assert "run_check" in prod_defs and "test_noqa_helper" not in prod_defs and "test_local" not in prod_defs, di
        finally:
            mcp_rs.close()
        print("ok   Rust module-path lookup and #[cfg(test)] separation pass")

        # 9. Hybrid trigram+graph explore: body-term method promotion in a large class + sparse-caller struct ref lookup
        hyb_repo = os.path.join(work, "hyb_repo")
        os.makedirs(os.path.join(hyb_repo, ".git"), exist_ok=True)
        body_lines = ["class QueryEngine:"]
        for i in range(2, 210):
            body_lines.append(f"    val_{i} = {i}")
        body_lines.extend([
            "    def execute_special(self, mode):",
            "        if mode == 'optimistic_magic':",
            "            raise EngineLockError('bad')",
            "        return True",
        ])
        write(hyb_repo, "src/engine.py", "\n".join(body_lines) + "\n")
        write(hyb_repo, "src/errors.py", (
            "REASON_FIRST = 'first'\n"
            "REASON_SECOND = 'second'\n"
            "class EngineLockError(Exception):\n"
            "    pass\n"
        ))
        write(hyb_repo, "src/callers.py", (
            "from src.errors import EngineLockError\n"
            "def call_one():\n"
            "    raise EngineLockError('one')\n"
            "def call_two():\n"
            "    raise EngineLockError('two')\n"
            "def call_three():\n"
            "    raise EngineLockError('three')\n"
        ))
        write(hyb_repo, "src/config.go", (
            "package config\n"
            "type CleanOption struct {\n"
            "    Keep bool\n"
            "}\n"
        ))
        write(hyb_repo, "src/runner.go", (
            "package runner\n"
            "func RunBuild(cleanOption bool) bool {\n"
            "    return cleanOption\n"
            "}\n"
        ))
        assert run_cli(["index", "--local", hyb_repo], env).returncode == 0
        mcp_hyb = McpClient(env)
        try:
            mh = mcp_hyb.explore(name="QueryEngine optimistic_magic", path=hyb_repo)
            th = mh["content"][0]["text"]
            assert mh["isError"] is False and len(th.encode()) <= 12000, mh
            assert "execute_special" in th and "optimistic_magic" in th, th
            assert "src/errors.py" in th or "EngineLockError" in th, th

            # Adjacent single-line constants both appear verbatim without false range overlap
            mc_const = mcp_hyb.explore(name="REASON_FIRST REASON_SECOND", path=hyb_repo)
            tc_const = mc_const["content"][0]["text"]
            assert mc_const["isError"] is False and "REASON_FIRST = 'first'" in tc_const and "REASON_SECOND = 'second'" in tc_const, tc_const

            # Leaf error class unlocks multiple caller source blocks in one call
            ml_err = mcp_hyb.explore(name="EngineLockError", path=hyb_repo)
            tl_err = ml_err["content"][0]["text"]
            assert ml_err["isError"] is False and "def call_one(" in tl_err and "def call_two(" in tl_err and "def call_three(" in tl_err, tl_err

            # Sparse-caller struct ref lookup (both daemon MCP and CLI --no-daemon)
            mr = mcp_hyb.explore(name="CleanOption", path=hyb_repo)
            tr = mr["content"][0]["text"]
            assert mr["isError"] is False and len(tr.encode()) <= 12000, mr
            assert "CleanOption" in tr and "src/runner.go" in tr and "RunBuild" in tr, tr
            assert "(ref:" in tr, tr

            r_nd = run_cli(["explore", "--no-daemon", "CleanOption", hyb_repo], env)
            assert r_nd.returncode == 0 and "src/runner.go" in r_nd.stdout and "RunBuild" in r_nd.stdout, r_nd.stdout
        finally:
            mcp_hyb.close()
        print("ok   hybrid trigram+graph explore (body terms, sparse refs, adjacent constants, multi-caller leaf) passes")

        # 10. One reply closes the question: whole body, every caller, text check, and `path` naming a file
        cl_repo = os.path.join(work, "cl_repo")
        os.makedirs(os.path.join(cl_repo, ".git"), exist_ok=True)
        write(cl_repo, "src/core.py", (
            "def run_core(x):\n" + "".join(f"    value_{i} = x + {i}\n" for i in range(2, 200)) + "    return finished_core\n"
            "def run_side(x):\n"
            "    return run_core(x)\n"
        ))
        write(cl_repo, "src/other.py", "class Elsewhere:\n    def go(self):\n        return 1\n")
        # The graph has no edge for a call outside any Definition, nor for documentation; the text check must show both.
        write(cl_repo, "docs/guide.md", "# Guide\nCall `run_core` first.\n")
        write(cl_repo, "src/startup.py", "from src.core import run_core\n\nif True:\n    run_core(7)\n")
        for i in range(24):
            write(cl_repo, f"src/users/u{i:02d}.py", f"from src.core import run_side\ndef use_{i:02d}():\n    return run_side({i})\n")
        assert run_cli(["index", "--local", cl_repo], env).returncode == 0
        mcp_cl = McpClient(env)
        try:
            def text_of(**arguments):
                got = mcp_cl.call("tools/call", {"name": "graph", "arguments": arguments})["result"]
                assert got["isError"] is False, got
                return got["content"][0]["text"]

            core = text_of(mode="explore", target="run_core", path=cl_repo, seen="full")
            assert len(core.encode()) <= 12000 and "return finished_core" in core and "lines omitted" not in core, core
            assert "text check: `run_core` occurs in 3 indexed files" in core, core
            assert "src/startup.py:4 run_core(7)" in core and "docs/guide.md:2 Call `run_core` first." in core, core

            side = text_of(mode="explore", target="run_side", path=cl_repo, seen="full")
            assert "callers (24):" in side and "more callers" not in side, side
            assert all(f"use_{i:02d}" in side for i in range(24)), side
            assert "[import_resolved]: return run_side(0)" in side, side

            # A live edit is part of the text check, and the CLI without a daemon agrees with it.
            write(cl_repo, "src/late.py", "from src.core import run_core\nrun_core(8)\n")
            deadline = time.monotonic() + 2.0
            live = text_of(mode="explore", target="run_core", path=cl_repo, seen="full")
            while "src/late.py:2" not in live and time.monotonic() < deadline:
                time.sleep(0.05)
                live = text_of(mode="explore", target="run_core", path=cl_repo, seen="full")
            assert "src/late.py:2 run_core(8)" in live, live
            assert run_cli(["index", "--local", cl_repo], env).returncode == 0
            disk = run_cli(["explore", "--no-daemon", "run_core", cl_repo], env)
            assert disk.returncode == 0 and "src/late.py:2 run_core(8)" in disk.stdout, disk.stdout

            # `path` may name one file: it narrows, and widens (and says so) for names defined elsewhere.
            one_file = os.path.join(cl_repo, "src/core.py")
            narrow = text_of(mode="explore", target="run_core run_side", path=one_file, seen="full")
            assert "def run_core(" in narrow and "def run_side(" in narrow and "note:" not in narrow, narrow
            wide = text_of(mode="explore", target="run_side Elsewhere", path=one_file, seen="full")
            assert "class Elsewhere" in wide and "def run_side(" in wide, wide
            assert "note: src/core.py does not define every name asked for" in wide, wide
            assert "use_03" in text_of(mode="impact", target="run_side", path=one_file)
        finally:
            mcp_cl.close()
        print("ok   explore closes the question (whole body, every caller, text check, path naming a file)")

        # 11. Evidence-based affected_tests ranking (#85): name-only, path-only, support split, stale drop, parity
        imp_repo = os.path.join(work, "imp_repo")
        os.makedirs(os.path.join(imp_repo, ".git"), exist_ok=True)
        write(imp_repo, "pkg/widget_core.py", "def render_gizmo_unique(x):\n    return x + 1\n")
        write(imp_repo, "tests/test_name_only.py", "# mentions render_gizmo_unique dynamically\ndef test_dyn():\n    return 'render_gizmo_unique'\n")
        write(imp_repo, "tests/test_widget_core.py", "def test_path_only():\n    return True\n")
        write(imp_repo, "tests/signals.py", "from pkg.widget_core import render_gizmo_unique\ndef helper_sig():\n    return render_gizmo_unique(1)\n")
        write(imp_repo, "tests/test_stale_nom.py", "def test_old():\n    return 'render_gizmo_unique'\n")
        assert run_cli(["index", "--local", imp_repo], env).returncode == 0
        # Edit stale file WITHOUT re-indexing disk base so --no-daemon nominates it via base.bgi and must drop it on live verify.
        write(imp_repo, "tests/test_stale_nom.py", "def test_old():\n    return 'gone_now'\n")
        # Wait briefly for daemon watcher if active, or verify directly via --no-daemon and daemon after refresh.
        rd = run_cli(["graph", "impact", "pkg/widget_core.py", imp_repo, "--no-daemon", "--json"], env)
        assert rd.returncode == 0, rd.stderr
        dd = json.loads(rd.stdout)
        trows = dd["affected_tests"]
        tpaths = [r["path"] for r in trows]
        assert "tests/test_stale_nom.py" not in tpaths, trows
        assert "tests/test_name_only.py" in tpaths and "tests/test_widget_core.py" in tpaths, trows
        assert tpaths[-1] == "tests/signals.py", trows
        by_p = {r["path"]: r for r in trows}
        assert by_p["tests/test_name_only.py"]["hop"] == 0
        assert by_p["tests/test_name_only.py"]["confidence"] == "name_match"
        assert "names_symbol" in by_p["tests/test_name_only.py"]["reasons"]
        assert by_p["tests/test_widget_core.py"]["hop"] == 0
        assert by_p["tests/test_widget_core.py"]["confidence"] == "none"
        assert "path_match" in by_p["tests/test_widget_core.py"]["reasons"]
        rt = run_cli(["graph", "impact", "pkg/widget_core.py", imp_repo, "--no-daemon"], env)
        assert rt.returncode == 0 and "test support (1):" in rt.stdout, rt.stdout
        assert "names render_gizmo_unique" in rt.stdout and "tests/test_stale_nom.py" not in rt.stdout, rt.stdout
        # Re-index so daemon and --no-daemon share identical snapshot and confirm parity.
        assert run_cli(["index", "--local", imp_repo], env).returncode == 0
        rd2 = run_cli(["graph", "impact", "pkg/widget_core.py", imp_repo, "--no-daemon", "--json"], env)
        rdae = run_cli(["graph", "impact", "pkg/widget_core.py", imp_repo, "--json"], env)
        assert json.loads(rd2.stdout)["affected_tests"] == json.loads(rdae.stdout)["affected_tests"], (rd2.stdout, rdae.stdout)
        # Test files that the Budget leaves unread are counted, not dropped in silence.
        many_repo = os.path.join(work, "many_repo")
        os.makedirs(os.path.join(many_repo, ".git"), exist_ok=True)
        write(many_repo, "src/core.py", "def rebuild_ledger(x):\n    return x\n")
        for i in range(120):
            write(many_repo, f"checks/tests/test_n{i}.py", f"def test_case_{i}():\n    assert getattr(mod, 'rebuild_ledger')({i})\n")
        assert run_cli(["index", "--local", many_repo], env).returncode == 0
        for route in ([], ["--no-daemon"]):
            jm = json.loads(run_cli(["graph", "impact", "rebuild_ledger", many_repo, "--json", *route], env).stdout)
            assert jm["total_affected_tests"] + jm["unread_tests"] == 120 and jm["truncated"] is True, jm
            tm = run_cli(["graph", "impact", "rebuild_ledger", many_repo, *route], env).stdout
            assert f"note: {jm['unread_tests']} more test files may name these symbols" in tm, tm[-400:]
        print("ok   evidence-based affected_tests ranking, live verify, support split, and parity (#85)")

        # 12. Two-stage concept search (#86): missing words, weak match, JSON concept, daemon/disk/MCP parity
        con_repo = os.path.join(work, "con_repo")
        os.makedirs(os.path.join(con_repo, ".git"), exist_ok=True)
        for i in range(4):
            write(con_repo, f"src/misc_{i}.py", f"def helper_{i}():\n    return 'configurationconfiguration'\n")
        write(con_repo, "src/hashers.py", "def hash_password(raw_pw):\n    return hash(raw_pw)\n")
        assert run_cli(["index", "--local", con_repo], env).returncode == 0
        q_con = "how are configurationconfiguration passwords hashed with fingerprint"
        rc_d = run_cli(["explore", q_con, con_repo, "--json"], env)
        rc_n = run_cli(["explore", "--no-daemon", q_con, con_repo, "--json"], env)
        assert rc_d.returncode == 0 and rc_n.returncode == 0, (rc_d.stderr, rc_n.stderr)
        jd = json.loads(rc_d.stdout)
        jn = json.loads(rc_n.stdout)
        assert jd == jn, (jd, jn)
        assert jd["query_kind"] == "natural_language", jd
        assert jd["sources"][0]["path"] == "src/hashers.py", jd
        assert "fingerprint" in jd["concept"]["missing"], jd["concept"]
        assert "hash" in jd["concept"]["words"], jd["concept"]
        rc_txt = run_cli(["explore", "--no-daemon", q_con, con_repo], env)
        assert "question in words: ranked by " in rc_txt.stdout, rc_txt.stdout
        assert "1 word found nowhere: fingerprint" in rc_txt.stdout, rc_txt.stdout
        # Weak / all-missing query still explains itself cleanly.
        rc_miss = run_cli(["explore", "--no-daemon", "zxqvbnm qwertyuiop", con_repo, "--json"], env)
        jm = json.loads(rc_miss.stdout)
        assert jm["concept"]["weak"] is True and len(jm["concept"]["missing"]) == 2, jm
        mcp_con = McpClient(env)
        try:
            rm = mcp_con.call("tools/call", {"name": "graph", "arguments": {"mode": "explore", "target": q_con, "path": con_repo, "json": True, "seen": "full"}})["result"]
            assert rm["isError"] is False, rm
            jm_mcp = json.loads(rm["content"][0]["text"])
            assert jm_mcp["concept"] == jd["concept"] and jm_mcp["sources"][0]["path"] == "src/hashers.py", jm_mcp
        finally:
            mcp_con.close()
        # `policies` is stemmed to `policy`, which it does not contain.
        write(con_repo, "src/load_rules.py", "def read_all(folder):\n    policies = list(folder)\n    return policies\n")
        assert run_cli(["index", "--local", con_repo], env).returncode == 0
        for route in ([], ["--no-daemon"]):
            jp = json.loads(run_cli(["explore", "where do policies get applied", con_repo, "--json", *route], env).stdout)
            assert "policy" in jp["concept"]["words"] and jp["sources"][0]["path"] == "src/load_rules.py", jp
        print("ok   two-stage concept search, missing/weak reporting, and 3-route parity (#86)")

        # 13. Stack trace explore (#87): CLI stdin '-', --scan, --json, daemon/disk parity
        tr_repo = os.path.join(work, "tr_repo")
        os.makedirs(os.path.join(tr_repo, ".git"), exist_ok=True)
        write(tr_repo, "pkg/calc.py", "def divide(a, b):\n    return a / b\n\ndef run():\n    return divide(1, 0)\n")
        assert run_cli(["index", "--local", tr_repo], env).returncode == 0
        trace_txt = (
            "Traceback (most recent call last):\n"
            "  File \"/opt/app/pkg/calc.py\", line 5, in run\n"
            "    return divide(1, 0)\n"
            "  File \"/opt/app/pkg/calc.py\", line 2, in divide\n"
            "    return a / b\n"
            "ZeroDivisionError: division by zero\n"
        )
        r_td = subprocess.run([SPOOR, "explore", "-", tr_repo, "--json"], input=trace_txt, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        r_tn = subprocess.run([SPOOR, "explore", "-", tr_repo, "--no-daemon", "--json"], input=trace_txt, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        r_ts = subprocess.run([SPOOR, "explore", "-", tr_repo, "--scan"], input=trace_txt, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert r_td.returncode == 0 and r_tn.returncode == 0 and r_ts.returncode == 0, (r_td.stderr, r_tn.stderr, r_ts.stderr)
        assert json.loads(r_td.stdout) == json.loads(r_tn.stdout), (r_td.stdout, r_tn.stdout)
        jt = json.loads(r_td.stdout)
        assert jt["query_kind"] == "stack_trace" and jt["frames"][0]["status"] == "found" and jt["frames"][0]["def_line"] == 1, jt
        assert "divide, raised here" in r_ts.stdout and "2>\t    return a / b" in r_ts.stdout, r_ts.stdout
        # A log can hold bytes that are not UTF-8.
        latin = trace_txt.replace("by zero", "par z\u00e9ro").encode("latin-1")
        r_l1 = subprocess.run([SPOOR, "explore", "-", tr_repo], input=latin, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert r_l1.returncode == 0 and b"divide, raised here" in r_l1.stdout, (r_l1.stdout, r_l1.stderr)
        # A file that changed since the trace: every route finds the function where it is now, and says so.
        def frames_of(extra, where="."):
            r = subprocess.run([SPOOR, "explore", "-", where, "--json", *extra], input=moved_txt, env=env, cwd=tr_repo, capture_output=True, text=True)
            j = json.loads(r.stdout)
            return [{k: f[k] for k in ("path", "line", "name", "def_line", "status")} for f in j["frames"]], [(s["path"], s["start_line"], s["end_line"]) for s in j["sources"]]
        write(tr_repo, "src/moved.py", "# a\n# b\n# c\n# d\n\ndef shifted():\n    raise ValueError('x')\n\ndef outer():\n    shifted()\n")
        moved_txt = (
            "Traceback (most recent call last):\n"
            "  File \"/srv/src/moved.py\", line 10, in outer\n"
            "  File \"/srv/src/moved.py\", line 9, in removed_since\n"
            "  File \"/srv/src/moved.py\", line 2, in shifted\n"
            "ValueError: x\n"
        )
        assert run_cli(["index", "--local", tr_repo], env).returncode == 0
        by_daemon = frames_of([])
        assert [(f["status"], f["def_line"]) for f in by_daemon[0]] == [("moved", 6), ("gone", 0), ("found", 9)], by_daemon
        assert by_daemon == frames_of(["--no-daemon"]) == frames_of(["--scan"]), (by_daemon, frames_of(["--scan"]))
        # Of two files that a frame can be in, the one in the asked folder; without one, the one with that very path.
        write(tr_repo, "web/src/moved.py", open(os.path.join(tr_repo, "src/moved.py"), encoding="utf-8").read())
        assert run_cli(["index", "--local", tr_repo], env).returncode == 0
        moved_txt = moved_txt.replace("/srv/", "")
        for where, want in ((".", "src/moved.py"), ("web", "web/src/moved.py")):
            by_daemon = frames_of([], where)
            assert {f["path"] for f in by_daemon[0]} == {want}, (where, by_daemon)
            assert by_daemon == frames_of(["--no-daemon"], where) == frames_of(["--scan"], where), (by_daemon, frames_of(["--scan"], where))
        r_web = subprocess.run([SPOOR, "explore", "-", "web", "--scan"], input=moved_txt, env=env, cwd=tr_repo, capture_output=True, text=True)
        assert "3 frames in web, 0 outside" in r_web.stdout, r_web.stdout
        print("ok   stack trace explore stdin '-', --scan, --json, and parity (#87)")

        print("ALL EXPLORE TESTS PASSED")
    finally:
        run_cli(["daemon", "stop"], env)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
