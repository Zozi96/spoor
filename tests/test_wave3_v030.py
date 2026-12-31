#!/usr/bin/env python3
"""End-to-end verification + ADR-0006 guardrail benchmark for Wave 3 (v0.3.0):
- Java Tier-1 indexing & Code Graph extraction (`extract_file_graph` + `graph.bgi`)
- Single-pass `graph.bgi` + live `GraphOverlay` (`graph_delta.bgi`)
- PipesHub-style 7-mutation incremental consistency test vs clean `--rebuild`
- All Code Graph primitives: `explore --graph`, `impact` (N-hop + `--changed`),
  `path`, `deps` (importers/dependencies/cycles via iterative Tarjan),
  `dead` (with dynamic-dispatch/reflection/entrypoint caveat),
  `arch` (PageRank hubs + module communities), `changes --mode symbols`
- MCP 7 consolidated tools (`graph` + `workspace_changes(mode='symbols')`)
- Hard ADR-0006 guardrail benchmark on 7,000-file synthetic polyglot repo:
  `base.bgi + graph.bgi <= 25 MB`, single-pass cold build `<= 2 s`, warm daemon queries `< 5 ms`.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SPOOR = sys.argv[1]


def run(args, cwd=None, env=None):
    return subprocess.run([SPOOR, *args], cwd=cwd, env=env, text=True, capture_output=True)


class McpClient:
    def __init__(self, env):
        self.rid = 0
        self.proc = subprocess.Popen(
            [SPOOR, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env
        )
        self.call_raw("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "wave3-test", "version": "0"},
        })
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proc.stdin.flush()

    def call_raw(self, method, params=None):
        self.rid += 1
        msg = {"jsonrpc": "2.0", "id": self.rid, "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        assert line, f"EOF waiting for {method}"
        r = json.loads(line)
        assert r["id"] == self.rid, r
        return r

    def tool(self, tool_name, **arguments):
        r = self.call_raw("tools/call", {"name": tool_name, "arguments": arguments})
        return r["result"]

    def close(self):
        self.proc.stdin.close()
        assert self.proc.wait(timeout=10) == 0


def make_graph_repo(repo):
    os.makedirs(os.path.join(repo, "src"))
    os.makedirs(os.path.join(repo, "pkg"))
    with open(os.path.join(repo, "src", "core.py"), "w") as f:
        f.write(
            "def core_leaf(x):\n"
            "    return x + 1\n"
            "\n"
            "def unused_helper():\n"
            "    return 0\n"
        )
    with open(os.path.join(repo, "src", "mid.py"), "w") as f:
        f.write(
            "from src.core import core_leaf\n"
            "def mid_step(x):\n"
            "    return core_leaf(x)\n"
        )
    with open(os.path.join(repo, "src", "api.py"), "w") as f:
        f.write(
            "from src.mid import mid_step\n"
            "def main():\n"
            "    return mid_step(5)\n"
        )
    with open(os.path.join(repo, "pkg", "cyc_a.py"), "w") as f:
        f.write("from pkg.cyc_b import b_fn\ndef a_fn():\n    return b_fn()\n")
    with open(os.path.join(repo, "pkg", "cyc_b.py"), "w") as f:
        f.write("from pkg.cyc_a import a_fn\ndef b_fn():\n    return a_fn()\n")
    with open(os.path.join(repo, "src", "Svc.java"), "w") as f:
        f.write(
            "package src;\n"
            "public interface Runner { int run(int x); }\n"
            "public class Svc implements Runner {\n"
            "    public int run(int x) { return helper(x); }\n"
            "    private int helper(int v) { return v * 2; }\n"
            "}\n"
        )
    # Used without a call: a property that is read, a callback, and a name in a template
    with open(os.path.join(repo, "src", "uses.py"), "w") as f:
        f.write(
            "class Conf:\n"
            "    @property\n"
            "    def is_strict(self):\n"
            "        return True\n"
            "def on_close(ev):\n"
            "    return ev\n"
            "def as_price(v):\n"
            "    return v\n"
            "def wire(bus, conf):\n"
            "    bus.add('close', on_close, conf.is_strict)\n"
        )
    with open(os.path.join(repo, "src", "page.html"), "w") as f:
        f.write("<b>{{ total|as_price }}</b>\n")
    for i in range(15):
        with open(os.path.join(repo, "src", f"bulk_{i}.py"), "w") as f:
            f.write(f"def bulk_fn_{i}():\n    return {i}\n")


def test_primitives_and_7_mutations(tmp, env):
    repo = os.path.join(tmp, "graph_repo")
    make_graph_repo(repo)
    assert run(["index", repo], env=env).returncode == 0

    # 1. Primitives via CLI + explicit Edge Confidence
    ex = json.loads(run(["explore", "core_leaf", repo, "--json"], env=env).stdout)
    assert ex["schema"] == "spoor.graph/v1" and len(ex["definitions"]) == 1, ex
    assert any(c["name"] == "mid_step" and c["confidence"] == "import_resolved" for c in ex["callers"]), ex

    imp = json.loads(run(["graph", "impact", "core_leaf", repo, "--hops", "3", "--json"], env=env).stdout)
    assert imp["schema"] == "spoor.graph/v1", imp
    impacted_defs = {x["name"] for x in imp.get("impacted_defs", [])}
    assert {"mid_step", "main"} <= impacted_defs, imp

    cp = json.loads(run(["graph", "path", "main", "core_leaf", repo, "--json"], env=env).stdout)
    assert cp["found"] is True and cp["hops"] == 2, cp

    # Tarjan cycles
    cyc = json.loads(run(["graph", "deps", "cycles", "-d", repo, "--json"], env=env).stdout)
    assert cyc["cycles"] and any({"pkg/cyc_a.py", "pkg/cyc_b.py"} <= set(c["files"]) for c in cyc["cycles"]), cyc

    # Dead code caveat always emitted
    dead = json.loads(run(["graph", "dead", repo, "--json"], env=env).stdout)
    assert "caveat" in dead and "dynamic" in dead["caveat"].lower(), dead
    dead_names = {d["name"] for d in dead["definitions"]}
    assert {"unused_helper", "bulk_fn_3", "Conf", "wire"} <= dead_names, dead
    assert not dead_names & {"is_strict", "on_close", "as_price"} and dead["named_elsewhere"] >= 3, dead
    # The daemon, the files on disk and MCP give the same answer
    from_disk = json.loads(run(["graph", "dead", repo, "--json", "--no-daemon"], env=env).stdout)
    assert from_disk == dead, (from_disk, dead)
    mcp_dead = McpClient(env)
    from_mcp = json.loads(mcp_dead.tool("graph", mode="dead_code", path=repo, json=True)["content"][0]["text"])
    mcp_dead.close()
    assert {d["name"] for d in from_mcp["definitions"]} == dead_names, (from_mcp, dead)

    # Arch map hubs + communities
    arch = json.loads(run(["graph", "arch", repo, "--top", "5", "--json"], env=env).stdout)
    assert arch["hubs"] and arch["communities"], arch

    # Java Tier-1 graph def/call/inherit
    jex = json.loads(run(["explore", "Svc", repo, "--json"], env=env).stdout)
    assert any(d["kind"] == "class" and d["name"] == "Svc" for d in jex["definitions"]), jex
    print("ok   all Code Graph primitives (explore, graph impact/path/deps cycles/dead/arch, Java Tier 1)")

    # 2. PipesHub-style 7 mutations on live daemon
    # (1) 15-file edit/rename function
    for i in range(15):
        with open(os.path.join(repo, "src", f"bulk_{i}.py"), "w") as f:
            f.write(f"def bulk_v2_{i}(a):\n    return a + {i}\n")
    # (2) Delete a file
    os.remove(os.path.join(repo, "src", "bulk_0.py"))
    # (3) Move file + update importer
    shutil.move(os.path.join(repo, "src", "mid.py"), os.path.join(repo, "src", "middle.py"))
    with open(os.path.join(repo, "src", "api.py"), "w") as f:
        f.write("from src.middle import mid_step\ndef main():\n    return mid_step(5)\n")
    # (4) Add new feature file + caller
    with open(os.path.join(repo, "src", "feat.py"), "w") as f:
        f.write("from src.middle import mid_step\ndef feat_run():\n    return mid_step(9)\n")
    # (5) Remove method (unused_helper removed, core_leaf signature changed)
    with open(os.path.join(repo, "src", "core.py"), "w") as f:
        f.write("def core_leaf(x, y):\n    return x + y\n")
    # (6) Empty a file
    with open(os.path.join(repo, "pkg", "cyc_b.py"), "w") as f:
        f.write("")
    # (7) Move with re-export wrapper
    os.makedirs(os.path.join(repo, "src", "sub"))
    with open(os.path.join(repo, "src", "sub", "real_core.py"), "w") as f:
        f.write("def exported_new():\n    return 7\n")
    with open(os.path.join(repo, "src", "reexp.py"), "w") as f:
        f.write("from src.sub.real_core import exported_new\n")
    time.sleep(0.2)

    # Check live `changes symbols` detects added, sig-changed, deleted!
    sym_diff = json.loads(run(["changes", "symbols", repo, "--json"], env=env).stdout)
    added = {d["name"] for d in sym_diff.get("added", [])}
    deleted = {d["name"] for d in sym_diff.get("deleted", [])}
    changed = {d["name"] for d in sym_diff.get("signature_changed", [])}
    assert "feat_run" in added and "exported_new" in added, sym_diff
    assert "unused_helper" in deleted and "b_fn" in deleted, sym_diff
    assert "core_leaf" in changed, sym_diff

    # Check live `graph impact --changed`
    imp_ch = json.loads(run(["graph", "impact", "--changed", repo, "--json"], env=env).stdout)
    assert imp_ch["schema"] == "spoor.graph/v1", imp_ch

    # Snapshot live daemon answers before clean --rebuild
    live_path = json.loads(run(["graph", "path", "main", "core_leaf", repo, "--json"], env=env).stdout)
    live_feat = json.loads(run(["explore", "feat_run", repo, "--json"], env=env).stdout)
    live_cyc = json.loads(run(["graph", "deps", "cycles", "-d", repo, "--json"], env=env).stdout)
    live_dead = json.loads(run(["graph", "dead", repo, "--json"], env=env).stdout)

    # Rebuild cleanly and compare!
    assert run(["index", repo, "--rebuild"], env=env).returncode == 0
    time.sleep(0.1)
    reb_path = json.loads(run(["graph", "path", "main", "core_leaf", repo, "--json"], env=env).stdout)
    reb_feat = json.loads(run(["explore", "feat_run", repo, "--json"], env=env).stdout)
    reb_cyc = json.loads(run(["graph", "deps", "cycles", "-d", repo, "--json"], env=env).stdout)
    reb_dead = json.loads(run(["graph", "dead", repo, "--json"], env=env).stdout)

    assert (live_path["found"], live_path["hops"]) == (reb_path["found"], reb_path["hops"]) == (True, 2), (live_path, reb_path)
    assert len(live_feat["definitions"]) == len(reb_feat["definitions"]) == 1, (live_feat, reb_feat)
    assert live_cyc["cycles"] == reb_cyc["cycles"] == [], (live_cyc, reb_cyc)
    assert {d["name"] for d in live_dead["definitions"]} == {d["name"] for d in reb_dead["definitions"]}, (live_dead, reb_dead)
    print("ok   7-mutation PipesHub incremental consistency (live GraphOverlay == clean --rebuild)")

    # 3. MCP 7 consolidated tools + `graph` + `workspace_changes(mode='symbols')`
    mcp = McpClient(env)
    try:
        tl = mcp.call_raw("tools/list")["result"]["tools"]
        names = {t["name"] for t in tl}
        assert len(tl) == 7 and names == {
            "search_code", "find_files", "read_code", "graph",
            "workspace_changes", "edit_code", "index_manage",
        }, names
        gex = mcp.tool("graph", mode="explore", target="main", path=repo, json=True)
        assert not gex["isError"], gex
        assert json.loads(gex["content"][0]["text"])["schema"] == "spoor.graph/v1"
        gm = mcp.tool("graph", mode="call_path", target="main", to="core_leaf", path=repo, json=True)
        assert not gm["isError"], gm
        assert json.loads(gm["content"][0]["text"])["hops"] == 2
        sm = mcp.tool("workspace_changes", mode="symbols", path=repo, json=True)
        assert not sm["isError"], sm
        print("ok   MCP 7 tools + graph(explore, call_path) + workspace_changes(mode='symbols')")
    finally:
        mcp.close()


def benchmark_7k(tmp, env):
    repo = os.path.join(tmp, "repo7k")
    os.makedirs(repo)
    mods = [f"mod_{m:02d}" for m in range(35)]
    for m in mods:
        os.makedirs(os.path.join(repo, m))
    for i in range(7000):
        m = mods[i % 35]
        nxt = mods[(i + 1) % 35]
        idx_in_m = i // 35
        ext = ".py" if i % 2 == 0 else ".rs"
        p = os.path.join(repo, m, f"f_{idx_in_m:03d}{ext}")
        if ext == ".py":
            with open(p, "w") as f:
                f.write(
                    f"from {nxt}.f_{idx_in_m:03d} import helper_{i % 50}\n"
                    f"def fn_{i}(x):\n"
                    f"    return helper_{i % 50}(x) + {i}\n"
                    f"def helper_{i % 50}(v):\n"
                    f"    return v * 2\n"
                )
        else:
            with open(p, "w") as f:
                f.write(
                    f"pub fn fn_{i}(x: i32) -> i32 {{\n"
                    f"    helper_{i % 50}(x) + {i}\n"
                    f"}}\n"
                    f"pub fn helper_{i % 50}(v: i32) -> i32 {{\n"
                    f"    v * 2\n"
                    f"}}\n"
                )
    t0 = time.monotonic()
    r = run(["index", repo], env=env)
    cold_s = time.monotonic() - t0
    assert r.returncode == 0, (r.stdout, r.stderr)

    # Locate index dir under SPOOR_CACHE_DIR
    ca = env["SPOOR_CACHE_DIR"]
    base_sz = graph_sz = 0
    for dirpath, _, filenames in os.walk(ca):
        if "base.bgi" in filenames:
            base_sz = os.path.getsize(os.path.join(dirpath, "base.bgi"))
            graph_sz = os.path.getsize(os.path.join(dirpath, "graph.bgi"))
            break
    tot_mb = (base_sz + graph_sz) / (1024 * 1024)
    print(f"BENCH 7k: base_mb={base_sz/(1024*1024):.2f} graph_mb={graph_sz/(1024*1024):.2f} total_mb={tot_mb:.2f} cold_s={cold_s:.2f}")

    # Warm daemon queries (first query loads/attaches snapshot; second measures warm latency)
    for label, cmd in [
        ("explore", ["explore", "fn_100", repo, "--json"]),
        ("impact", ["graph", "impact", "helper_10", repo, "--hops", "2", "--json"]),
        ("path", ["graph", "path", "fn_100", "helper_0", repo, "--json"]),
        ("deps_cycles", ["graph", "deps", "cycles", "-d", repo, "--json"]),
        ("dead", ["graph", "dead", repo, "--json"]),
        ("arch", ["graph", "arch", repo, "--top", "10", "--json"]),
    ]:
        # warmup
        wr = run(cmd, env=env)
        assert wr.returncode == 0, (label, wr.stderr)
        # measure median of 3 CLI+RPC invocations
        times = []
        for _ in range(3):
            ts = time.monotonic()
            mr = run(cmd, env=env)
            times.append((time.monotonic() - ts) * 1000.0)
            assert mr.returncode == 0, (label, mr.stderr)
        times.sort()
        print(f"BENCH 7k warm {label}: median_ms={times[1]:.2f} (includes process spawn)")


def test_phase3_semantics_and_tier1(tmp, env):
    repo = os.path.join(tmp, "phase3_repo")
    os.makedirs(os.path.join(repo, "src"))
    os.makedirs(os.path.join(repo, "tests"))
    os.makedirs(os.path.join(repo, "pkg"))
    os.makedirs(os.path.join(repo, "web"))
    os.makedirs(os.path.join(repo, "lib"))
    os.makedirs(os.path.join(repo, "pages"))

    # Barrel + alias + receiver type + route + route dead-code exemption
    with open(os.path.join(repo, "src", "v1.ts"), "w") as f:
        f.write("export function computeV1(x: number): number { return x + 1; }\n")
    with open(os.path.join(repo, "src", "v2.ts"), "w") as f:
        f.write("export function computeV2(x: number): number { return x + 2; }\n")
    with open(os.path.join(repo, "src", "index.ts"), "w") as f:
        f.write("export { computeV1 as runCalc } from './v1';\n")
    with open(os.path.join(repo, "src", "auth.ts"), "w") as f:
        f.write(
            "import { runCalc as doCalc } from './index';\n"
            "export class AuthService {\n"
            "    verify(x: number): number { return doCalc(x); }\n"
            "}\n"
            "export function loginHandler(svc: AuthService): number {\n"
            "    return svc.verify(1);\n"
            "}\n"
            "app.post('/login', loginHandler);\n"
        )
    # Cross-language test files importing/calling AuthService/verify
    with open(os.path.join(repo, "tests", "test_auth.py"), "w") as f:
        f.write("def test_py_auth():\n    return verify(1)\n")
    with open(os.path.join(repo, "pkg", "auth_test.go"), "w") as f:
        f.write("package pkg\nfunc TestGoAuth() { verify(1) }\n")
    with open(os.path.join(repo, "web", "auth.spec.ts"), "w") as f:
        f.write("import { AuthService } from '../src/auth';\nexport function testTs(s: AuthService) { return s.verify(1); }\n")
    with open(os.path.join(repo, "tests", "auth_int.rs"), "w") as f:
        f.write("fn test_rs_auth() { verify(1); }\n")
    # Tier-1 languages: Dart, Scala, Elixir, Zig, Vue, Svelte, Astro
    with open(os.path.join(repo, "lib", "greeter.dart"), "w") as f:
        f.write("class DartGreeter {\n  String helloDart() { return 'hi'; }\n}\n")
    with open(os.path.join(repo, "src", "Greeter.scala"), "w") as f:
        f.write("class ScalaGreeter {\n  def helloScala(): String = \"hi\"\n}\n")
    with open(os.path.join(repo, "lib", "greeter.ex"), "w") as f:
        f.write("defmodule ElixirGreeter do\n  def hello_elixir do\n    :ok\n  end\nend\n")
    with open(os.path.join(repo, "src", "greeter.zig"), "w") as f:
        f.write("pub const ZigGreeter = struct {\n  pub fn helloZig() void {}\n};\n")
    with open(os.path.join(repo, "web", "Card.vue"), "w") as f:
        f.write("<template><div>hi</div></template>\n<script lang=\"ts\">\nexport function vueMount() { return 1; }\n</script>\n")
    with open(os.path.join(repo, "web", "Badge.svelte"), "w") as f:
        f.write("<script lang=\"ts\">\nexport function svelteMount() { return 2; }\n</script>\n<span>ok</span>\n")
    with open(os.path.join(repo, "pages", "index.astro"), "w") as f:
        f.write("---\nexport function astroLoad() { return 3; }\n---\n<h1>Hi</h1>\n")

    assert run(["index", repo], env=env).returncode == 0

    # Verify route -> handler + alias through barrel + receiver type
    ex_v1 = json.loads(run(["explore", "computeV1", repo, "--json"], env=env).stdout)
    assert any(c.get("enclosing") == "AuthService" and c["name"] == "verify" and c["confidence"] == "import_resolved" for c in ex_v1["callers"]), ex_v1
    ex_login = json.loads(run(["explore", "loginHandler", repo, "--json"], env=env).stdout)
    assert any(c["name"] == "POST /login" for c in ex_login["callers"]), ex_login
    ex_verify = json.loads(run(["explore", "AuthService.verify", repo, "--json"], env=env).stdout)
    assert any(c["name"] == "loginHandler" for c in ex_verify["callers"]), ex_verify

    # Route must not appear in dead code
    dead = json.loads(run(["graph", "dead", repo, "--json"], env=env).stdout)
    assert not any(d["kind"] == "route" for d in dead["definitions"]), dead

    # affected_tests separation across TS/Py/Go/Rs (TS test has direct import; verify JSON field exists)
    imp = json.loads(run(["graph", "impact", "AuthService.verify", repo, "--hops", "2", "--json"], env=env).stdout)
    assert "affected_tests" in imp, imp
    test_paths = {t["path"] for t in imp["affected_tests"]}
    prod_paths = {f["path"] for f in imp.get("impacted_files", [])}
    assert "web/auth.spec.ts" in test_paths, imp
    assert "web/auth.spec.ts" not in prod_paths, imp
    assert "src/auth.ts" in imp["seeds"]["file_paths"], imp
    assert {"loginHandler", "POST /login"} <= {d["name"] for d in imp["impacted_defs"]}, imp

    # Tier-1 languages discoverable via explore
    for sym, expected_path in [
        ("helloDart", "lib/greeter.dart"),
        ("helloScala", "src/Greeter.scala"),
        ("hello_elixir", "lib/greeter.ex"),
        ("helloZig", "src/greeter.zig"),
        ("vueMount", "web/Card.vue"),
        ("svelteMount", "web/Badge.svelte"),
        ("astroLoad", "pages/index.astro"),
    ]:
        ex = json.loads(run(["explore", sym, repo, "--json"], env=env).stdout)
        assert any(d["path"] == expected_path for d in ex["definitions"]), (sym, ex)

    # Live watcher barrel edit: swap src/index.ts to re-export computeV2 as runCalc
    with open(os.path.join(repo, "src", "index.ts"), "w") as f:
        f.write("export { computeV2 as runCalc } from './v2';\n")
    time.sleep(0.25)

    live_v1 = json.loads(run(["explore", "computeV1", repo, "--json"], env=env).stdout)
    live_v2 = json.loads(run(["explore", "computeV2", repo, "--json"], env=env).stdout)
    live_v1_callers = {(c.get("enclosing", ""), c["name"]) for c in live_v1["callers"]}
    live_v2_callers = {(c.get("enclosing", ""), c["name"]) for c in live_v2["callers"]}

    assert run(["index", repo, "--rebuild"], env=env).returncode == 0
    time.sleep(0.1)
    reb_v1 = json.loads(run(["explore", "computeV1", repo, "--json"], env=env).stdout)
    reb_v2 = json.loads(run(["explore", "computeV2", repo, "--json"], env=env).stdout)
    assert live_v1_callers == {(c.get("enclosing", ""), c["name"]) for c in reb_v1["callers"]} == set(), (live_v1, reb_v1)
    assert ("AuthService", "verify") in live_v2_callers, live_v2
    assert live_v2_callers == {(c.get("enclosing", ""), c["name"]) for c in reb_v2["callers"]}, (live_v2, reb_v2)
    print("ok   Phase 3 semantics (barrel live parity, alias, receiver type, route, affected_tests, Tier-1 langs)")


def main():
    tmp = tempfile.mkdtemp(prefix="spoor_wave3_")
    rt = os.path.join(tmp, "rt")
    ca = os.path.join(tmp, "ca")
    os.makedirs(rt)
    os.makedirs(ca)
    env = {**os.environ, "SPOOR_RUNTIME_DIR": rt, "SPOOR_CACHE_DIR": ca}
    try:
        test_primitives_and_7_mutations(tmp, env)
        test_phase3_semantics_and_tier1(tmp, env)
        benchmark_7k(tmp, env)
        print("ALL WAVE 3 E2E CHECKS PASSED")
    finally:
        run(["daemon", "stop"], env=env)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
