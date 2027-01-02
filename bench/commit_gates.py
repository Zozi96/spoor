#!/usr/bin/env python3
"""Compare two spoor binaries on frozen past-commit ranking gates (#84).

Usage:
  python3 bench/commit_gates.py SPOOR BASELINE [--set design|heldout]
      [--corpora /tmp/spoor-corpora] [--what all|concept|tests] [--no-ref]
      [--min-points 10] [--baseline-without-git]

Runs both binaries on the same parent trees, each in a worktree of its own
(so that neither reads the Index of the other) with its own daemon, runs repos
in parallel, computes exact one-sided binomial sign test p-values, and checks
all three gate conditions:
  - >= +10 percentage points over BASELINE (top-5 for concept, top-10 for tests)
  - one-sided sign test p < 0.05 on differing tasks
  - no gated repo with >= 20 tasks loses more than 5 percentage points

Nothing may know the commit that it is asked about. The co-change history comes
from `git log` of the parent, and a question waits until it does. Worktrees share
the history of their main checkout when that one has an Index, so a clone with
an Index is refused. What the history adds is measured by the same binary
against itself without it:
  python3 bench/commit_gates.py ./spoor ./spoor --baseline-without-git --what tests --min-points 5

Reference scores (two_stages / by_facts) are printed for comparison only and
do not take part in the verdict. Extra non-gated repos are reported separately.
"""
import argparse
import concurrent.futures
import json
import math
import os
import re
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

DEF_RE = {
    ".py": r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)|^([A-Z_]{3,})\s*=",
    ".go": r"^(?:func\s+(?:\([^)]*\)\s*)?(\w+)|type\s+(\w+))",
    ".ts": (
        r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(?:async\s+)?"
        r"(?:function|class|interface|enum|type)\s+(\w+)"
        r"|^\s{4}(?:(?:public|private|protected|static|async|readonly|get|set)\s+)*(\w+)\s*(?:<[^>]*>)?\([^;]*$"
    ),
    ".rs": (
        r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*"
        r"(?:fn|struct|enum|trait|mod|macro_rules!|type)\s+(\w+)"
        r"|^\s*impl\b[^{]*?\b(\w+)\s*(?:<[^{]*)?\{"
    ),
    ".java": r"^\s*(?:public|private|protected|static|final|abstract|\s)*(?:class|interface|enum|record)\s+(\w+)|\b(\w+)\s*\([^;]*\)\s*\{",
    ".rb": r"^\s*(?:def|class|module)\s+([A-Za-z_]\w*)",
    ".cs": r"^\s*(?:public|private|protected|internal|static|async|virtual|override|abstract|\s)*(?:class|struct|interface|enum|record)\s+(\w+)|\b(\w+)\s*\([^;]*\)\s*\{",
}

STOP = set(
    "a an the is are was were be been being have has had do does did will would could should may might must can "
    "of in to for with on at from by about as into like through after over between out against during without "
    "before under around among how what where when why which who whom whose that this these those and or but if "
    "then else so than too very just not no yes all any both each few more most other some such only own same "
    "its their there here when it".split()
)
SUFFIX = [
    ("ization", "ize"), ("ational", "ate"), ("fulness", "ful"), ("iveness", "ive"),
    ("ations", "ate"), ("ation", "ate"), ("ators", "ate"), ("ator", "ate"),
    ("ings", ""), ("ing", ""), ("edly", ""), ("ies", "y"), ("ied", "y"),
    ("sses", "ss"), ("ers", "er"), ("ed", ""), ("es", "e"), ("ly", ""), ("s", ""),
]
GENERIC = {"test", "tests", "unit", "functional", "src", "packages", "init", "django"}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*|[0-9]{2,}")
PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


def stem(w: str) -> str:
    for suf, rep in SUFFIX:
        if w.endswith(suf) and len(w) - len(suf) + len(rep) >= 3 and not (suf == "s" and w.endswith("ss")):
            w = w[: len(w) - len(suf)] + rep
            break
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "ls":
        w = w[:-1]
    return w


def words(text: str) -> list[str]:
    out = []
    for w in WORD.findall(text):
        parts = PART.findall(w)
        if len(parts) > 1:
            out.append(w.lower())
        out += [stem(p) for p in map(str.lower, parts) if len(p) >= 2 and p not in STOP]
    return out


class RefIndex:
    def __init__(self, clone: Path, ext: str, test_pat: str):
        self.clone = clone
        self.ext = ext
        self.is_test = re.compile(test_pat).search
        self.def_re = re.compile(DEF_RE[ext])
        self.parsed = {}
        self.blobs = subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=clone,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def close(self):
        try:
            if self.blobs.stdin:
                self.blobs.stdin.close()
            self.blobs.wait(timeout=5)
        except Exception:
            self.blobs.kill()

    def tree(self, rev: str):
        out = subprocess.run(
            ["git", "ls-tree", "-r", rev],
            cwd=self.clone,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            check=True,
        ).stdout
        return [(l.split("\t", 1)[1], l.split()[2]) for l in out.splitlines() if l.endswith(self.ext)]

    def parse(self, oid: str, path: str):
        key = (oid, path)
        if key not in self.parsed:
            assert self.blobs.stdin is not None and self.blobs.stdout is not None
            self.blobs.stdin.write(oid.encode() + b"\n")
            self.blobs.stdin.flush()
            header = self.blobs.stdout.readline().split()
            size = int(header[2])
            data = self.blobs.stdout.read(size)
            self.blobs.stdout.read(1)
            low = data.lower()
            lines = data.decode("utf-8", "replace").splitlines()
            starts = [(0, "")]
            for i, l in enumerate(lines):
                m = self.def_re.match(l)
                if m:
                    starts.append((i, next((g for g in m.groups() if g), "")))
            chunks = []
            for j, (at, name) in enumerate(starts):
                end = min(starts[j + 1][0] if j + 1 < len(starts) else len(lines), at + 150)
                if end <= at:
                    continue
                c = Counter(words("\n".join(lines[at:end])))
                for w in words(name):
                    c[w] += 3
                for w in words(path.rsplit(".", 1)[0]):
                    c[w] += 2
                chunks.append((c, sum(c.values()), name))
            self.parsed[key] = (
                frozenset(low[i : i + 3] for i in range(len(low) - 2)),
                chunks,
                frozenset(re.findall(rb"[A-Za-z_]\w*", data)),
            )
        return self.parsed[key]

    def two_stages(self, rev: str, query: str, keep: int = 40, k1: float = 1.2, b: float = 0.75) -> list[str]:
        files = self.tree(rev)
        q = [w for w in dict.fromkeys(words(query)) if len(w) >= 3]
        tri = {w: {w.encode()[i : i + 3] for i in range(len(w) - 2)} for w in q}
        holds = {w: {p for p, o in files if tri[w] <= self.parse(o, p)[0]} for w in q}
        idf = {w: math.log(1 + (len(files) - len(holds[w]) + 0.5) / (len(holds[w]) + 0.5)) for w in q}
        first = Counter()
        for p, _ in files:
            in_path = set(words(p.rsplit(".", 1)[0]))
            s = sum(idf[w] * ((p in holds[w]) + (w in in_path)) for w in q)
            if s:
                first[p] = s * (0.5 if self.is_test(p) else 1)
        oid = dict(files)
        best = sorted(first, key=lambda p: (-first[p], p))[:keep]
        chunks = [(p, c, n) for p in best for c, n, _ in self.parse(oid[p], p)[1]]
        avg = sum(n for *_, n in chunks) / max(1, len(chunks))
        per = defaultdict(list)
        for p, c, n in chunks:
            s = sum(idf[w] * c[w] * (k1 + 1) / (c[w] + k1 * (1 - b + b * n / avg)) for w in q if c[w])
            if s:
                per[p].append(s * (0.5 if self.is_test(p) else 1))
        score = {p: sum(x * f for x, f in zip(sorted(v, reverse=True), (1, 0.5, 0.25))) for p, v in per.items()}
        return sorted(score, key=lambda p: (-score[p], p))

    def by_facts(self, rev: str, edited: list[str]) -> list[str]:
        files = self.tree(rev)
        oid = dict(files)
        tests = [(p, o) for p, o in files if self.is_test(p) and "/resources/" not in p and "/testdata/" not in p]
        names = {
            n
            for p in edited
            if p in oid
            for _, _, n in self.parse(oid[p], p)[1]
            if len(n) >= 3 and not (n.startswith("__") and n.endswith("__"))
        }
        has = {n: [p for p, o in tests if n.encode() in self.parse(o, p)[2]] for n in names}
        by_name = Counter()
        for n, where in has.items():
            for p in where:
                by_name[p] += math.log(1 + len(tests) / (1 + len(where)))
        own = {p: set(words(p.rsplit(".", 1)[0])) for p, _ in tests}
        df = Counter(w for v in own.values() for w in v)
        by_path = Counter()
        for e in edited:
            parts = e.rsplit(".", 1)[0].split("/")
            want = {w: 1 for d in parts[:-1] for w in words(d)}
            want.update((w, 3) for w in words(parts[-1]))
            for p, v in own.items():
                s = sum(x * math.log(1 + len(tests) / (1 + df[w])) for w, x in want.items() if w in v and w not in GENERIC)
                s += 3 * (os.path.dirname(p) == os.path.dirname(e))
                by_path[p] = max(by_path[p], s / (1 + 0.1 * len(v)))
        fused = Counter()
        for c in (by_name, by_path):
            for i, p in enumerate(sorted((p for p in c if c[p]), key=lambda p: (-c[p], p))[:200]):
                fused[p] += 1 / (20 + i)
        return sorted(fused, key=lambda p: (-fused[p], p))


def one_sided_sign_p(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    total = sum(math.comb(n, k) for k in range(wins, n + 1))
    return total / (2 ** n)


def run_spoor(binary: str, args: list[str], cwd: Path, env: dict) -> str:
    r = subprocess.run(
        [binary, *args],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        errors="replace",
    )
    return r.stdout


def wait_for_history(binary: str, wt: Path, env: dict, head: str):
    """The co-change history is built in the background. Until then the answers use the one of the
    task before, which can hold the commit that this task asks about."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        history = json.loads(run_spoor(binary, ["index", "status", "--json"], wt, env) or "{}").get("history")
        if history is None or history.get("head") == head:
            return  # None: a version without a history
        time.sleep(0.2)
    raise RuntimeError(f"{binary} has no co-change history of {head} in {wt}")


def extract_explore_paths(stdout: str) -> list[str]:
    try:
        data = json.loads(stdout)
    except Exception:
        return []
    out = []
    seen = set()
    for src in data.get("sources") or []:
        p = src.get("path")
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    for d in data.get("definitions") or []:
        p = d.get("path")
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def extract_impact_tests(stdout: str) -> list[str]:
    try:
        data = json.loads(stdout)
    except Exception:
        return []
    return [t["path"] for t in (data.get("affected_tests") or []) if isinstance(t, dict) and t.get("path")]


def fuse_test_lists(lists: list[list[str]]) -> list[str]:
    if not lists:
        return []
    if len(lists) == 1:
        return lists[0]
    scores = defaultdict(float)
    first_seen = {}
    for lst in lists:
        seen_here = set()
        for rank, p in enumerate(lst):
            if p in seen_here:
                continue
            seen_here.add(p)
            scores[p] += 1.0 / (20 + rank)
            if p not in first_seen:
                first_seen[p] = (rank, len(first_seen))
    return sorted(scores.keys(), key=lambda p: (-scores[p], first_seen[p]))


def eval_repo(repo: str, meta: dict, items: list[dict], corpora: Path, cand_bin: str, base_bin: str, what: str, use_ref: bool, base_git: bool):
    clone = corpora / repo
    if not clone.exists():
        raise FileNotFoundError(f"missing corpus clone: {clone}")
    for name in ("base.bgi", "history.bgi"):
        if (clone / ".spoor" / name).exists():
            raise RuntimeError(f"{clone} has an Index, and its co-change history holds the commits asked about: remove {clone / '.spoor'}")
    concept_rows = []
    tests_rows = []
    same_bin = base_git and os.path.samefile(cand_bin, base_bin)

    def git(cwd: Path, *args: str, check: bool = True) -> str:
        return subprocess.run(["git", "-C", str(cwd), *args], check=check, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout.strip()

    with tempfile.TemporaryDirectory(prefix=f"spoor-cg-{repo}-") as td:
        sides = []
        for name, binary, has_git in [("cand", cand_bin, True)] + ([] if same_bin else [("base", base_bin, base_git)]):
            top = Path(td) / name
            for d in ("rt", "xdg", "home", "no-git"):
                (top / d).mkdir(parents=True)
            env = dict(os.environ, HOME=str(top / "home"), SPOOR_RUNTIME_DIR=str(top / "rt"), XDG_CACHE_HOME=str(top / "xdg"))
            env.pop("SPOOR_CACHE_DIR", None)
            if not has_git:
                env["PATH"] = str(top / "no-git")
            sides.append((binary, top / "wt", env, has_git))
        ref = None
        try:
            for _, wt, _, _ in sides:
                git(clone, "worktree", "add", "-f", "--detach", str(wt), "HEAD")
            ref = RefIndex(clone, meta["ext"], meta["test_pat"]) if use_ref else None
            for item in items:
                want_c = what in ("all", "concept") and "concept" in item["tasks"]
                want_t = what in ("all", "tests") and "tests" in item["tasks"] and bool(item.get("gold_tests"))
                if not want_c and not want_t:
                    continue
                parent = item["parent"]
                explored, impacted = [], []
                for binary, wt, env, has_git in sides:
                    # Checkout first so partial-clone blobs are fetched locally before RefIndex reads them.
                    git(wt, "checkout", "-q", "-f", "--detach", parent)
                    run_spoor(binary, ["index", "--rebuild"], wt, env)
                    if want_c:
                        explored.append(extract_explore_paths(run_spoor(binary, ["explore", item["query"], "--json"], wt, env)))
                    if want_t:
                        if has_git:
                            wait_for_history(binary, wt, env, git(wt, "rev-parse", "HEAD"))
                        impacted.append(fuse_test_lists([
                            extract_impact_tests(run_spoor(binary, ["graph", "impact", e, "--json", "--budget", "0"], wt, env))
                            for e in item["edited"]
                        ]))
                if want_c:
                    ref_out = ref.two_stages(parent, item["query"]) if ref else []
                    concept_rows.append({"sha": item["sha"], "gold": item["edited"], "cand": explored[0], "base": explored[-1], "ref": ref_out})
                if want_t:
                    ref_t = ref.by_facts(parent, item["edited"]) if ref else []
                    tests_rows.append({"sha": item["sha"], "gold": item["gold_tests"], "cand": impacted[0], "base": impacted[-1], "ref": ref_t})
        finally:
            if ref:
                ref.close()
            for binary, wt, env, _ in sides:
                if wt.exists():
                    run_spoor(binary, ["daemon", "stop"], wt, env)
                git(clone, "worktree", "remove", "--force", str(wt), check=False)
    return repo, meta["gated"], concept_rows, tests_rows


def hit_at(row: dict, key: str, k: int) -> bool:
    gold = set(row["gold"])
    return any(p in gold for p in row[key][:k])


def pct(rows: list[dict], key: str, k: int) -> float:
    return (100.0 * sum(hit_at(r, key, k) for r in rows) / len(rows)) if rows else 0.0


def report_section(title: str, k_gate: int, ks: tuple[int, ...], per_repo: dict[str, tuple[bool, list[dict]]], show_ref: bool, min_points: float):
    print(f"\n=== {title} (gate: top-{k_gate}) ===")
    gated_all = []
    extra_all = []
    no_big_loss = True
    print(f"{'repo':16} {'n':>3}  {'cand ' + '/'.join(f'@{k}' for k in ks):22}  {'base ' + '/'.join(f'@{k}' for k in ks):22}  {'W/L @' + str(k_gate):>9}  {'delta':>7}" + ("  ref" if show_ref else ""))
    for repo in sorted(per_repo.keys()):
        gated, rows = per_repo[repo]
        if not rows:
            continue
        if gated:
            gated_all.extend(rows)
        else:
            extra_all.extend(rows)
        cp = "/".join(f"{pct(rows, 'cand', k):4.0f}" for k in ks)
        bp = "/".join(f"{pct(rows, 'base', k):4.0f}" for k in ks)
        wins = sum(1 for r in rows if hit_at(r, "cand", k_gate) and not hit_at(r, "base", k_gate))
        losses = sum(1 for r in rows if hit_at(r, "base", k_gate) and not hit_at(r, "cand", k_gate))
        delta = pct(rows, "cand", k_gate) - pct(rows, "base", k_gate)
        if gated and len(rows) >= 20 and delta < -5.0:
            no_big_loss = False
        tag = "" if gated else " (non-gated)"
        ref_str = ""
        if show_ref:
            ref_str = "  " + "/".join(f"{pct(rows, 'ref', k):4.0f}" for k in ks)
        print(f"{repo + tag:16} {len(rows):3d}  {cp:22}  {bp:22}  {wins:>4}/{losses:<4}  {delta:+6.1f}%{ref_str}")

    if gated_all:
        cp = "/".join(f"{pct(gated_all, 'cand', k):4.0f}" for k in ks)
        bp = "/".join(f"{pct(gated_all, 'base', k):4.0f}" for k in ks)
        wins = sum(1 for r in gated_all if hit_at(r, "cand", k_gate) and not hit_at(r, "base", k_gate))
        losses = sum(1 for r in gated_all if hit_at(r, "base", k_gate) and not hit_at(r, "cand", k_gate))
        delta = pct(gated_all, "cand", k_gate) - pct(gated_all, "base", k_gate)
        pval = one_sided_sign_p(wins, losses)
        ref_str = ("  " + "/".join(f"{pct(gated_all, 'ref', k):4.0f}" for k in ks)) if show_ref else ""
        print(f"{'GATED TOTAL':16} {len(gated_all):3d}  {cp:22}  {bp:22}  {wins:>4}/{losses:<4}  {delta:+6.1f}%{ref_str}")
        passed = (delta >= min_points) and (pval < 0.05) and no_big_loss
        verdict = "PASS" if passed else "FAIL"
        print(f"verdict: {verdict} (delta={delta:+.1f} pts vs >=+{min_points:.1f}, sign-test p={pval:.6f} vs <0.05, no_repo>=20_drop>5pts={no_big_loss})")
        return {"delta": delta, "wins": wins, "losses": losses, "p": pval, "no_big_loss": no_big_loss, "passed": passed, "n": len(gated_all)}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spoor")
    ap.add_argument("baseline")
    ap.add_argument("--set", dest="dataset", choices=("design", "heldout"), default="design")
    ap.add_argument("--corpora", default="/tmp/spoor-corpora")
    ap.add_argument("--what", choices=("all", "concept", "tests"), default="all")
    ap.add_argument("--no-ref", action="store_true")
    ap.add_argument("--min-points", type=float, default=10.0, help="what SPOOR must win by")
    ap.add_argument("--baseline-without-git", action="store_true", help="BASELINE finds no git, so it has no co-change history")
    args = ap.parse_args()

    cand_bin = os.path.abspath(args.spoor)
    base_bin = os.path.abspath(args.baseline)
    corpora = Path(args.corpora)
    data_path = Path("bench") / f"commits_{args.dataset}.json"
    data = json.loads(data_path.read_text())

    by_repo = defaultdict(list)
    for item in data["items"]:
        by_repo[item["repo"]].append(item)

    concept_res = {}
    tests_res = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(data["repos"]), os.cpu_count() or 1)) as pool:
        futs = [
            pool.submit(eval_repo, repo, meta, by_repo[repo], corpora, cand_bin, base_bin, args.what, not args.no_ref, not args.baseline_without_git)
            for repo, meta in data["repos"].items()
        ]
        for fut in concurrent.futures.as_completed(futs):
            repo, gated, c_rows, t_rows = fut.result()
            concept_res[repo] = (gated, c_rows)
            tests_res[repo] = (gated, t_rows)

    print(f"dataset={data_path} cand={cand_bin} base={base_bin}{' without git' if args.baseline_without_git else ''}")
    if args.what in ("all", "concept"):
        report_section("Questions in words (concept)", 5, (1, 3, 5, 10), concept_res, not args.no_ref, args.min_points)
    if args.what in ("all", "tests"):
        report_section("Affected tests", 10, (1, 3, 5, 10, 20), tests_res, not args.no_ref, args.min_points)


if __name__ == "__main__":
    main()
