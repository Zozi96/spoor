#!/usr/bin/env python3
"""$0 gates for `graph(mode="explore")` and `callers`: can one reply close the question?

Usage:
  bench/explore_gates.py SPOOR [--cache DIR] [--sample N] [--seed S] [--json OUT]

No agent and no model runs: it indexes the 4 pinned corpora of
`explore_tasks.json`, asks a real `spoor mcp` server, and checks each reply
against the corpus on disk. Exits 1 when a gate fails.

  impact     every required file of the impact tasks is named by `explore`, and by `callers`
  focal      no body asked for by name is cut while neighbours got the bytes it needed
             (bodies too large for the Budget, and containers over 180 lines, stay cut)
  counts     every "callers"/"callees" header agrees with the rows under it, within the Budget
  text       an `explore` or `callers` reply that says `text check` agrees with a scan made
             here, in Python, and the text of each call is the line it names
  path       `path` naming one file answers as well as the folder does
  latency    median warm round trip through MCP is under 5 ms

`impact`, `focal` and `path` use the benchmark's own tasks, which have been looked
at while tuning spoor: passing them shows that nothing regressed, not that spoor
wins. `counts` and `text` also run on symbols drawn at random from the corpora
(`--sample`, `--seed`), which nobody tuned for. Neither replaces a paid run of
`explore_eval.py`, the only evidence for ADR-0009's bar.
"""
import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import explore_eval  # noqa: E402

GATES = ("impact", "focal", "counts", "text", "path", "latency")
CONTAINERS = ("class", "struct", "interface", "trait", "enum", "impl", "module", "namespace", "type", "object")
CONTAINER_LINES = 180
LARGE_NON_CODE = 262144
BUDGET_BYTES = 12000
CALLERS_BUDGET_BYTES = 8000  # the default Budget of `callers`
DEF_RE = {
    "python": re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)", re.M),
    "go": re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?|type\s+)(\w+)", re.M),
    "typescript": re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?(?:async\s+)?(?:function|class|interface|const)\s+(\w+)", re.M),
    "rust": re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:fn|struct|enum|trait)\s+(\w+)", re.M),
}
SOURCE_EXT = {"python": (".py",), "go": (".go",), "typescript": (".ts", ".tsx"), "rust": (".rs",)}


class Server:
    """One `spoor mcp` process whose working directory is the corpus."""

    def __init__(self, spoor, root, env):
        self.proc = subprocess.Popen(
            [spoor, "mcp"], cwd=root, env=env, text=True, encoding="utf-8",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.next_id = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "gates", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params):
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"spoor mcp ended during {method}")
            got = json.loads(line)
            if got.get("id") == self.next_id:
                return got.get("result") or {}

    def graph(self, **arguments):
        if arguments["mode"] == "explore":
            arguments.setdefault("seen", "full")  # each reply on its own, whatever was sent before
        got = self.rpc("tools/call", {"name": "graph", "arguments": arguments})
        return "\n".join(c.get("text", "") for c in got.get("content", []))

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def task_names(task):
    """The identifiers a task's own prompt names, as an agent would pass them on."""
    prompt = task["prompt"].split("End your response with")[0]
    names = []
    for name in re.findall(r"`([^`]+)`", prompt):
        if re.fullmatch(r"[A-Za-z_][\w.:]*", name) and name not in ("json", "files", "true", "false") and name not in names:
            names.append(name)
    return names[:8]


def check_counts(reply):
    """Headers of caller and callee lists that do not match their rows."""
    bad = []
    lines = reply.split("\n")
    for i, line in enumerate(lines):
        head = re.fullmatch(r"(callers|callees) \((?:(\d+) of )?(\d+)\):", line)
        if not head:
            continue
        rows = 0
        more = 0
        for row in lines[i + 1:]:
            if not row.startswith("  "):
                break
            cut = re.match(r"  \.\.\. \(\+(\d+) more", row)
            if cut:
                more = int(cut[1])
            elif re.match(r"  (?:<-|->) .*:\d+ ", row):
                rows += 1
            elif row.startswith("  <- "):
                rows += len(row.split("]: ", 1)[1].split(", "))
        total = int(head[3])
        shown = int(head[2]) if head[2] else total
        if rows != shown or (more and rows + more != total):
            bad.append(f"{line} has {rows} rows, +{more} more")
    return bad


def check_focals(reply, root):
    """Named bodies cut although neighbours got at least the bytes they needed."""
    spans = {}
    neighbour_bytes = 0
    current = None
    for line in reply.split("\n"):
        head = re.match(r"--- (.+):L(\d+)-L(\d+) \((\w+)(?:: (.*))?\)", line)
        cut = re.match(r"\.\.\. \(\+(\d+) lines omitted in (.+):L(\d+)-L(\d+)\)", line)
        if head:
            current = head[4] == "focal"
            if current:
                spans[(head[1], int(head[2]))] = [head[5] or "", int(head[3]) - int(head[2]) + 1, None]
                last = (head[1], int(head[2]))
        elif cut and current:
            spans[last][2] = (cut[2], int(cut[3]), int(cut[4]))
        elif current is False and re.match(r"\d+\t", line):
            neighbour_bytes += len(line.encode()) + 1
    bad = []
    for label, shown, missing in spans.values():
        if not missing:
            continue
        path, first, last_line = missing
        if label.split(" ")[0] in CONTAINERS and shown + last_line - first + 1 > CONTAINER_LINES:
            continue
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
            body = fh.read().split("\n")[first - 1:last_line]
        need = sum(len(f"{first + i}\t{text}".encode()) + 1 for i, text in enumerate(body))
        if neighbour_bytes >= need:
            bad.append(f"{label}: {last_line - first + 1} lines ({need} B) cut, neighbours got {neighbour_bytes} B")
    return bad


def check_text(reply, name, files):
    """Whether the reply made a text check, and where it differs from `files`."""
    said = re.search(r"^text check: `(.+?)` occurs in (\d+) indexed files(?: \((\d+) large)?", reply, re.M)
    if not said:
        return False, []
    word = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])")
    truth = {p for p, text in files.items() if name in text and word.search(text)}
    # Large files that are not code may go unread; the reply has to say so.
    large = {p for p in truth if len(files[p].encode()) > LARGE_NON_CODE}
    bad = []
    claimed = int(said[2])
    if not (len(truth - large) <= claimed <= len(truth)) or (claimed < len(truth) and not said[3]):
        bad.append(f"says {claimed} files, the scan finds {len(truth)}")
    # A reply that leaves occurrences or definitions out says how many.
    if "more occurrences;" not in reply and not re.search(r"^(?:defined at .* \(\+\d+ more\)|definitions \(\d+ of \d+\):)$", reply, re.M):
        for path in sorted(truth - large):
            if path not in reply:
                bad.append(f"does not name {path}")
    return True, bad


def check_sites(reply, files):
    """Rows of a `callers` reply whose text is not the line of the file they name."""
    bad = []
    path = None
    for line in reply.split("\n"):
        head = re.fullmatch(r"(\S.*?)(?: \[\w+\])?", line)
        row = re.match(r"  (\d+) (\S+)(?: \[\w+\])*: (.*)", line)
        if head and head[1] in files:
            path = head[1]
        elif row and path:
            lines = files[path].split("\n")
            text = lines[int(row[1]) - 1] if int(row[1]) <= len(lines) else ""
            if not row[3] or not text.strip().startswith(row[3].removesuffix("...")):
                bad.append(f"{path}:{row[1]} is not `{row[3][:60]}`")
    return bad


def read_text(root, paths):
    """Text of each indexed file, by path; binary files are left out."""
    files = {}
    for path in paths:
        with open(os.path.join(root, path), "rb") as fh:
            raw = fh.read()
        if b"\x00" not in raw[:8192]:
            files[path] = raw.decode("utf-8", errors="replace")
    return files


def sample_names(files, language, count, rng, taken):
    """Names of definitions drawn at random from the corpus' own source."""
    names = set()
    for path, text in files.items():
        if path.endswith(SOURCE_EXT[language]):
            names.update(n for n in DEF_RE[language].findall(text) if len(n) >= 3)
    return rng.sample(sorted(names - taken), count)


def run_corpus(spoor, name, meta, tasks, args):
    language = meta["language"].lower()
    pristine = explore_eval.fetch(name, meta, args.cache)
    fails = {g: [] for g in GATES}
    stats = {"impact_explore": [0, 0], "impact_callers": [0, 0], "replies": 0, "largest": 0, "largest_callers": 0, "text_checks": 0, "latency_ms": []}
    work = tempfile.mkdtemp(prefix=f"gates-{name}-")
    try:
        root = os.path.join(work, "repo")
        shutil.copytree(pristine, root, symlinks=True)
        os.makedirs(os.path.join(root, ".git"), exist_ok=True)
        env = explore_eval.agent_env(work)
        subprocess.run([spoor, "index", root], env=env, check=True, capture_output=True)
        listed = subprocess.run(
            [spoor, "files", "-d", root, "--hidden", "--json", "--max-files", "0", "--budget", "0"], env=env, check=True, capture_output=True, text=True,
        ).stdout
        files = read_text(root, [f["path"] for f in json.loads(listed)["files"]])
        server = Server(spoor, root, env)
        try:
            taken = set()
            for task in tasks:
                names = task_names(task)
                taken.update(re.split(r"[.:]+", ".".join(names)))
                target = " ".join(names)
                reply = server.graph(mode="explore", target=target)
                stats["replies"] += 1
                stats["largest"] = max(stats["largest"], len(reply.encode()))
                fails["counts"] += [f"{task['id']}: {x}" for x in check_counts(reply)]
                fails["focal"] += [f"{task['id']}: {x}" for x in check_focals(reply, root)]
                times = []
                for _ in range(9):
                    start = time.perf_counter()
                    server.graph(mode="explore", target=target)
                    times.append((time.perf_counter() - start) * 1000)
                stats["latency_ms"].append((round(statistics.median(times), 2), task["id"]))

            for task in tasks:
                if task["category"] != "impact":
                    continue
                symbol = task["target_symbol"]
                required = task["required_files"]
                home = task["forbidden_files"][0]
                for mode in ("explore", "callers"):
                    reply = server.graph(mode=mode, target=symbol)
                    missing = [p for p in required if p not in reply]
                    if mode == "callers":
                        fails["text"] += [f"{task['id']}: callers {x}" for x in check_sites(reply, files)]
                        times = []
                        for _ in range(9):
                            start = time.perf_counter()
                            server.graph(mode=mode, target=symbol)
                            times.append((time.perf_counter() - start) * 1000)
                        stats["latency_ms"].append((round(statistics.median(times), 2), f"{task['id']}, callers"))
                    stats[f"impact_{mode}"][0] += len(required) - len(missing)
                    stats[f"impact_{mode}"][1] += len(required)
                    fails["impact"] += [f"{task['id']}: {mode} does not name {p}" for p in missing]
                for path in (home, os.path.join(root, home)):
                    reply = server.graph(mode="explore", target=symbol, path=path)
                    if f"{home}:" not in reply or "focal:" not in reply:
                        fails["path"].append(f"{task['id']}: no definition with path={path.replace(root, '<root>')}")
                    lost = [p for p in required if p not in reply]
                    if lost:
                        fails["path"].append(f"{task['id']}: path={path.replace(root, '<root>')} loses callers in {', '.join(lost)}")
                # An agent that passes the file of one name together with names from others.
                other = next(t for t in tasks if t["id"] != task["id"] and task_names(t))
                outside = task_names(other)[0]
                whole = server.graph(mode="explore", target=f"{symbol} {outside}", compact=True)
                hinted = server.graph(mode="explore", target=f"{symbol} {outside}", compact=True, path=home)
                defs = [set(re.findall(r"^  (\S+:\d+) \w+ ", r.split("\ncall", 1)[0], re.M)) for r in (whole, hinted)]
                if not defs[0] <= defs[1]:
                    fails["path"].append(f"{task['id']}: path={home} hides {sorted(defs[0] - defs[1])[:3]}")

            rng = random.Random(f"{args.seed}:{name}")
            for symbol in sample_names(files, language, args.sample, rng, taken):
                reply = server.graph(mode="explore", target=symbol)
                stats["replies"] += 1
                stats["largest"] = max(stats["largest"], len(reply.encode()))
                fails["counts"] += [f"{name} {symbol}: {x}" for x in check_counts(reply)]
                callers = server.graph(mode="callers", target=symbol)
                stats["largest_callers"] = max(stats["largest_callers"], len(callers.encode()))
                fails["text"] += [f"{name} {symbol}: callers {x}" for x in check_sites(callers, files)]
                for mode, text in (("explore", reply), ("callers", callers)):
                    made, bad = check_text(text, symbol, files)
                    stats["text_checks"] += made
                    fails["text"] += [f"{name} {symbol}: {mode} {x}" for x in bad]
        finally:
            server.close()
            subprocess.run([spoor, "daemon", "stop"], env=env, capture_output=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return fails, stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spoor", help="binary to check")
    ap.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "spoor-explore-corpora"), help="where the corpora are kept")
    ap.add_argument("--sample", type=int, default=60, help="random symbols per corpus (60)")
    ap.add_argument("--seed", default="1", help="seed of that sample (1)")
    ap.add_argument("--json", help="also write the result here")
    args = ap.parse_args()
    spoor = os.path.abspath(args.spoor)
    manifest = explore_eval.load_manifest()

    fails = {g: [] for g in GATES}
    total = {"impact_explore": [0, 0], "impact_callers": [0, 0], "replies": 0, "largest": 0, "largest_callers": 0, "text_checks": 0, "latency_ms": []}
    with concurrent.futures.ThreadPoolExecutor(len(manifest["corpora"])) as pool:
        jobs = [
            pool.submit(run_corpus, spoor, name, meta, [t for t in manifest["tasks"] if t["corpus"] == name], args)
            for name, meta in manifest["corpora"].items()
        ]
        for job in jobs:
            got, stats = job.result()
            for gate in GATES:
                fails[gate] += got[gate]
            for key in ("impact_explore", "impact_callers"):
                total[key] = [a + b for a, b in zip(total[key], stats[key])]
            total["replies"] += stats["replies"]
            total["text_checks"] += stats["text_checks"]
            for key in ("largest", "largest_callers"):
                total[key] = max(total[key], stats[key])
            total["latency_ms"] += stats["latency_ms"]

    times = [ms for ms, _task in total["latency_ms"]]
    median = statistics.median(times)
    if median >= 5.0:
        fails["latency"].append(f"median {median:.2f} ms")
    if total["largest"] > BUDGET_BYTES:
        fails["counts"].append(f"a reply has {total['largest']} B, over the default Budget of {BUDGET_BYTES} B")
    if total["largest_callers"] > CALLERS_BUDGET_BYTES:
        fails["counts"].append(f"a callers reply has {total['largest_callers']} B, over its default Budget of {CALLERS_BUDGET_BYTES} B")
    if not total["text_checks"]:
        fails["text"].append("no reply made a text check")
    slowest = max(total["latency_ms"])
    notes = {
        "impact": "explore {}/{}, callers {}/{} required files".format(*total["impact_explore"], *total["impact_callers"]),
        "focal": f"{len(manifest['tasks'])} tasks",
        "counts": f"{total['replies']} replies, the largest of {total['largest']} B",
        "text": f"{total['text_checks']} explore and callers replies made one, for {args.sample * len(manifest['corpora'])} random symbols",
        "path": "file as path, relative and absolute",
        "latency": f"median {median:.2f} ms, slowest {slowest[0]:.2f} ms ({slowest[1]})",
    }
    for gate in GATES:
        print(f"{'FAIL' if fails[gate] else 'ok  '} {gate:8} {notes[gate]}" + (f"; {len(fails[gate])} failures" if fails[gate] else ""))
        for line in fails[gate][:12]:
            print(f"       {line}")
        if len(fails[gate]) > 12:
            print(f"       ... (+{len(fails[gate]) - 12} more)")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"failures": fails, **total}, fh, indent=1)
    return 1 if any(fails.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
