#!/usr/bin/env python3
"""Step 1 empirical count for #92: do coding agents rewrite existing helpers
that name+signature similarity (no embeddings) can catch?

Usage:
  python3 bench/helper_reuse_count.py --repos-dir /tmp/spoor-92-repos \
      --out-dir /path/to/out [--seed 9202027] [--target 200]

Reads pre-cloned public repositories (cloned with --filter=blob:none
--no-checkout --depth=2000), selects 200 non-merge agent-assisted commits
(Co-authored-by / Generated with) that add >= 1 non-trivial function (body >= 3
lines, excluding tests, overrides, and trait/interface implementations), finds
candidate pairs in each commit's parent tree using rarity-weighted name word
overlap (>= 60% of weight) and compatible parameter count (|delta| <= 1), and
writes:
  - sample_meta.json   (full provenance, scores, commit SHAs, repo breakdown)
  - pairs_meta.json    (candidate pairs with scores and repo/commit metadata)
  - pairs_blind.json   (strictly blinded code pairs for independent judges)
"""
import argparse
import hashlib
import json
import math
import os
import random
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

# 16 public repositories across 5 languages (excluding Django, Hugo, TypeORM, Ruff, spoor).
REPOS = [
    ("go", "cli/cli", ".go"),
    ("go", "caddyserver/caddy", ".go"),
    ("go", "ollama/ollama", ".go"),
    ("python", "simonw/datasette", ".py"),
    ("python", "BerriAI/litellm", ".py"),
    ("python", "modelcontextprotocol/python-sdk", ".py"),
    ("python", "simonw/llm", ".py"),
    ("ruby", "rails/rails", ".rb"),
    ("ruby", "rubocop/rubocop", ".rb"),
    ("rust", "astral-sh/uv", ".rs"),
    ("rust", "zed-industries/zed", ".rs"),
    ("rust", "tauri-apps/tauri", ".rs"),
    ("typescript", "modelcontextprotocol/typescript-sdk", ".ts"),
    ("typescript", "anthropics/anthropic-sdk-typescript", ".ts"),
    ("typescript", "cline/cline", ".ts"),
    ("typescript", "vercel/ai", ".ts"),
]

AGENT_PAT = (
    r"Co-Authored-By:.*(Claude|Codex|Copilot|Cursor|Gemini|OpenAI|Anthropic|Devin|Amp)"
    r"|Generated with.*(Claude|Codex|Copilot|Cursor|Gemini)"
)

STOP_WORDS = {
    "a", "an", "the", "of", "in", "to", "for", "with", "on", "at", "from", "by",
    "as", "and", "or", "not", "self", "cls", "this", "fn", "def", "func", "is",
}
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*|[0-9]{2,}")
PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

SKIP_DIR_PARTS = {
    "node_modules", "vendor", "third_party", "dist", "build", "target", "out",
    "generated", "gen", "__pycache__", ".git", "fixtures", "testdata", "examples",
    "docs", "doc", "migrations", "benchmarks", "bench", "mocks", "__mocks__",
}

PY_SKIP_NAMES = {
    "__init__", "__new__", "__del__", "__repr__", "__str__", "__bytes__", "__format__",
    "__lt__", "__le__", "__eq__", "__ne__", "__gt__", "__ge__", "__hash__", "__bool__",
    "__getattr__", "__getattribute__", "__setattr__", "__delattr__", "__dir__", "__get__",
    "__set__", "__delete__", "__call__", "__len__", "__iter__", "__next__", "__reversed__",
    "__contains__", "__getitem__", "__setitem__", "__delitem__", "__enter__", "__exit__",
    "__aenter__", "__aexit__", "__aiter__", "__anext__", "__copy__", "__deepcopy__",
    "__reduce__", "__reduce_ex__", "__getstate__", "__setstate__",
}
GO_SKIP_NAMES = {
    "init", "main", "Error", "String", "Close", "Read", "Write", "Seek", "Reset",
    "ServeHTTP", "MarshalJSON", "UnmarshalJSON", "MarshalText", "UnmarshalText",
    "Scan", "Value", "Len", "Less", "Swap", "Validate",
}
RB_SKIP_NAMES = {
    "initialize", "to_s", "to_str", "to_h", "to_a", "to_i", "inspect", "call",
    "==", "!=", "===", "eql?", "hash", "<=>", "dup", "clone", "freeze",
    "method_missing", "respond_to_missing?",
}
TS_SKIP_NAMES = {
    "constructor", "toString", "valueOf", "toJSON", "render", "dispose", "close",
}

PY_DEF_RE = re.compile(r"^([ \t]*)(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\((.*)$")
GO_DEF_RE = re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\((.*)$")
RS_DEF_RE = re.compile(r"^([ \t]*)(?:pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*fn\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\((.*)$")
RS_IMPL_TRAIT_RE = re.compile(r"^\s*(?:unsafe\s+)?impl(?:\s*<[^>]*>)?\s+[^\{;]+\s+for\s+[^\{;]+\{")
RS_IMPL_PLAIN_RE = re.compile(r"^\s*(?:unsafe\s+)?impl(?:\s*<[^>]*>)?\s+[^\{;]+\{")
TS_FN_RE = re.compile(r"^([ \t]*)(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$]\w*)\s*(?:<[^>]*>)?\s*\((.*)$")
TS_METHOD_RE = re.compile(r"^([ \t]{2,})(?:(?:public|private|protected|static|async|readonly|override|get|set)\s+)*([A-Za-z_$]\w*)\s*(?:<[^>]*>)?\s*\(([^;]*)\)\s*(?::[^{;]+)?\{")
TS_ARROW_RE = re.compile(r"^([ \t]*)(?:export\s+)?const\s+([A-Za-z_$]\w*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\(([^)]*)\)|([A-Za-z_$]\w*))\s*(?::[^=]+)?=>\s*\{")
RB_DEF_RE = re.compile(r"^([ \t]*)def\s+(?:self\.)?([A-Za-z_]\w*[!?=]?)(?:\s*\(([^)]*)\))?")


def is_test_path(path: str) -> bool:
    low = path.lower().replace("\\", "/")
    parts = low.split("/")
    if any(p in ("test", "tests", "spec", "specs", "__tests__", "testdata", "fixtures", "mocks", "__mocks__", "e2e") for p in parts[:-1]):
        return True
    name = parts[-1]
    if (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith("_test.go")
        or name.endswith("_test.rs")
        or name.endswith("_spec.rb")
        or name.endswith(".test.ts")
        or name.endswith(".spec.ts")
        or name.endswith(".test.tsx")
        or name.endswith(".spec.tsx")
        or name in ("conftest.py", "tests.py", "test.py", "test.rs", "tests.rs")
    ):
        return True
    return False


def is_skipped_path(path: str) -> bool:
    parts = path.lower().replace("\\", "/").split("/")
    if any(p in SKIP_DIR_PARTS for p in parts[:-1]):
        return True
    name = parts[-1]
    if name.endswith(".d.ts") or name.endswith(".pb.go") or name.endswith("_gen.go") or name.endswith(".generated.ts"):
        return True
    return False


def name_words(name: str) -> list[str]:
    out = []
    for tok in WORD_RE.findall(name):
        parts = PART_RE.findall(tok)
        for p in parts:
            lw = p.lower()
            if len(lw) >= 2 and lw not in STOP_WORDS:
                out.append(lw)
    return list(dict.fromkeys(out))


def count_params(raw: str, ext: str) -> int:
    # Strip balanced generic angle brackets and default values at top level.
    s = raw.strip()
    if not s:
        return 0
    parts = []
    cur = []
    depth_p = depth_b = depth_c = depth_a = 0
    for ch in s:
        if ch == "(":
            depth_p += 1
        elif ch == ")" and depth_p > 0:
            depth_p -= 1
        elif ch == "[":
            depth_b += 1
        elif ch == "]" and depth_b > 0:
            depth_b -= 1
        elif ch == "{":
            depth_c += 1
        elif ch == "}" and depth_c > 0:
            depth_c -= 1
        elif ch == "<":
            depth_a += 1
        elif ch == ">" and depth_a > 0:
            depth_a -= 1
        elif ch == "," and depth_p == depth_b == depth_c == depth_a == 0:
            tok = "".join(cur).strip()
            if tok:
                parts.append(tok)
            cur = []
            continue
        cur.append(ch)
    last = "".join(cur).strip()
    if last:
        parts.append(last)
    cleaned = []
    for p in parts:
        if p in ("/", "*"):
            continue
        first = re.split(r"[\s:=]", p.lstrip("*&"), maxsplit=1)[0]
        if ext == ".py" and first in ("self", "cls"):
            continue
        if ext == ".rs" and (first == "self" or p.startswith("&self") or p.startswith("&mut self") or p.startswith("mut self")):
            continue
        if ext == ".ts" and first == "this":
            continue
        cleaned.append(p)
    return len(cleaned)


def collect_paren_params(lines: list[str], start_idx: int, rest: str) -> tuple[str, int]:
    buf = [rest]
    depth = 1
    i = start_idx
    while i < len(lines):
        seg = rest if i == start_idx else lines[i]
        if i != start_idx:
            buf.append(seg)
        for pos, ch in enumerate(seg):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    joined = " ".join(buf)
                    # Cut at the matching close paren
                    prefix = " ".join(buf[:-1])
                    end_part = seg[:pos]
                    param_str = (prefix + " " + end_part).strip() if prefix else end_part.strip()
                    return param_str, i
        i += 1
        if i - start_idx > 12:
            break
    return rest.split(")", 1)[0], start_idx


def is_comment_or_blank(line: str, ext: str) -> bool:
    s = line.strip()
    if not s:
        return True
    if ext in (".py", ".rb") and s.startswith("#"):
        return True
    if ext in (".go", ".rs", ".ts") and (s.startswith("//") or s.startswith("/*") or s.startswith("*")):
        return True
    return False


def brace_body_len(lines: list[str], start_idx: int, max_scan: int = 120) -> tuple[int, int]:
    depth = 0
    seen_open = False
    code_lines = 0
    end_idx = start_idx
    for i in range(start_idx, min(len(lines), start_idx + max_scan)):
        line = lines[i]
        # Ignore strings naively? Good enough for line-count filter and snippet extraction.
        stripped = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", line)
        stripped = re.sub(r"//.*", "", stripped)
        opens = stripped.count("{")
        closes = stripped.count("}")
        if opens > 0:
            seen_open = True
        depth += opens - closes
        if i > start_idx and seen_open and not is_comment_or_blank(line, ".go"):
            if line.strip() not in ("{", "}"):
                code_lines += 1
        end_idx = i
        if seen_open and depth <= 0:
            break
    return (code_lines if seen_open else 0), end_idx


def parse_functions(data: bytes, path: str, ext: str) -> list[dict]:
    if b"\x00" in data[:4096]:
        return []
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    out = []

    if ext == ".py":
        for i, line in enumerate(lines):
            m = PY_DEF_RE.match(line)
            if not m:
                continue
            indent, name, rest = m.group(1), m.group(2), m.group(3)
            if name in PY_SKIP_NAMES or name.startswith("test_") or name.startswith("visit_") or name.startswith("leave_"):
                continue
            # Check decorator lines directly above for @override or @abstractmethod.
            skip_dec = False
            for d in range(i - 1, max(-1, i - 5), -1):
                ds = lines[d].strip()
                if ds.startswith("@"):
                    if "override" in ds or "abstractmethod" in ds:
                        skip_dec = True
                elif ds:
                    break
            if skip_dec:
                continue
            params_raw, sig_end = collect_paren_params(lines, i, rest)
            ind_len = len(indent.expandtabs(4))
            code_lines = 0
            end_i = sig_end
            for j in range(sig_end + 1, min(len(lines), sig_end + 120)):
                lj = lines[j]
                if not lj.strip():
                    continue
                if len(lj.expandtabs(4)) - len(lj.expandtabs(4).lstrip()) <= ind_len:
                    break
                end_i = j
                if not is_comment_or_blank(lj, ext):
                    code_lines += 1
            if code_lines < 3:
                continue
            snippet = "\n".join(lines[i : min(end_i + 1, i + 40)])
            out.append({
                "name": name,
                "path": path,
                "line": i + 1,
                "params": count_params(params_raw, ext),
                "sig": lines[i].strip()[:140],
                "body_lines": code_lines,
                "snippet": snippet,
            })

    elif ext == ".go":
        for i, line in enumerate(lines):
            m = GO_DEF_RE.match(line)
            if not m:
                continue
            name, rest = m.group(1), m.group(2)
            if name in GO_SKIP_NAMES or name.startswith("Test") or name.startswith("Benchmark") or name.startswith("Example"):
                continue
            params_raw, sig_end = collect_paren_params(lines, i, rest)
            code_lines, end_i = brace_body_len(lines, sig_end)
            if code_lines < 3:
                continue
            snippet = "\n".join(lines[i : min(end_i + 1, i + 40)])
            out.append({
                "name": name,
                "path": path,
                "line": i + 1,
                "params": count_params(params_raw, ext),
                "sig": lines[i].strip()[:140],
                "body_lines": code_lines,
                "snippet": snippet,
            })

    elif ext == ".rs":
        # Track brace depth for `mod tests` and `impl Trait for Type` blocks.
        depth = 0
        skip_depths = []  # list of (enter_depth, reason)
        for i, line in enumerate(lines):
            s = line.strip()
            in_skip = len(skip_depths) > 0
            if not in_skip:
                if s.startswith("mod tests") or (s == "#[cfg(test)]"):
                    if "{" in s:
                        skip_depths.append((depth, "test"))
                elif RS_IMPL_TRAIT_RE.match(line):
                    skip_depths.append((depth, "trait_impl"))
                elif i > 0 and lines[i - 1].strip() == "#[cfg(test)]" and "{" in s:
                    skip_depths.append((depth, "test"))
            if not in_skip:
                m = RS_DEF_RE.match(line)
                if m:
                    name, rest = m.group(2), m.group(3)
                    if not name.startswith("test_") and not name.startswith("fmt"):
                        prev_test = i > 0 and ("#[test]" in lines[i - 1] or "#[tokio::test]" in lines[i - 1])
                        if not prev_test:
                            params_raw, sig_end = collect_paren_params(lines, i, rest)
                            if "{" in "\n".join(lines[i : min(len(lines), sig_end + 3)]):
                                code_lines, end_i = brace_body_len(lines, sig_end)
                                if code_lines >= 3:
                                    snippet = "\n".join(lines[i : min(end_i + 1, i + 40)])
                                    out.append({
                                        "name": name,
                                        "path": path,
                                        "line": i + 1,
                                        "params": count_params(params_raw, ext),
                                        "sig": lines[i].strip()[:140],
                                        "body_lines": code_lines,
                                        "snippet": snippet,
                                    })
            stripped = re.sub(r'"(?:\\.|[^"\\])*"', "", line)
            stripped = re.sub(r"//.*", "", stripped)
            depth += stripped.count("{") - stripped.count("}")
            while skip_depths and depth <= skip_depths[-1][0]:
                skip_depths.pop()

    elif ext == ".ts":
        for i, line in enumerate(lines):
            if "override " in line or line.strip().startswith("if ") or line.strip().startswith("for ") or line.strip().startswith("while ") or line.strip().startswith("switch ") or line.strip().startswith("catch "):
                continue
            m = TS_FN_RE.match(line)
            if m:
                name, rest = m.group(2), m.group(3)
                params_raw, sig_end = collect_paren_params(lines, i, rest)
            else:
                m2 = TS_ARROW_RE.match(line)
                if m2:
                    name = m2.group(2)
                    params_raw = m2.group(3) if m2.group(3) is not None else (m2.group(4) or "")
                    sig_end = i
                else:
                    m3 = TS_METHOD_RE.match(line)
                    if not m3:
                        continue
                    if "override" in line.split(m3.group(2), 1)[0]:
                        continue
                    name, params_raw = m3.group(2), m3.group(3)
                    sig_end = i
            if name in TS_SKIP_NAMES or name.startswith("test") or name.startswith("handle"):
                if name in TS_SKIP_NAMES:
                    continue
            code_lines, end_i = brace_body_len(lines, sig_end)
            if code_lines < 3:
                continue
            snippet = "\n".join(lines[i : min(end_i + 1, i + 40)])
            out.append({
                "name": name,
                "path": path,
                "line": i + 1,
                "params": count_params(params_raw, ext),
                "sig": lines[i].strip()[:140],
                "body_lines": code_lines,
                "snippet": snippet,
            })

    elif ext == ".rb":
        for i, line in enumerate(lines):
            m = RB_DEF_RE.match(line)
            if not m:
                continue
            indent, name, params_raw = m.group(1), m.group(2), (m.group(3) or "")
            if name in RB_SKIP_NAMES or name.startswith("test_"):
                continue
            ind_len = len(indent.expandtabs(2))
            code_lines = 0
            end_i = i
            found_end = False
            for j in range(i + 1, min(len(lines), i + 120)):
                lj = lines[j]
                if not lj.strip():
                    continue
                cur_ind = len(lj.expandtabs(2)) - len(lj.expandtabs(2).lstrip())
                if cur_ind == ind_len and lj.strip() == "end":
                    end_i = j
                    found_end = True
                    break
                if cur_ind < ind_len:
                    break
                if not is_comment_or_blank(lj, ext):
                    code_lines += 1
                end_i = j
            if not found_end or code_lines < 3:
                continue
            snippet = "\n".join(lines[i : min(end_i + 1, i + 40)])
            out.append({
                "name": name,
                "path": path,
                "line": i + 1,
                "params": count_params(params_raw, ext),
                "sig": lines[i].strip()[:140],
                "body_lines": code_lines,
                "snippet": snippet,
            })
    return out


class GitBatchReader:
    def __init__(self, repo_path: Path):
        self.repo_path = repo_path
        self.proc = subprocess.Popen(
            ["git", "-C", str(repo_path), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self.cache = {}

    def read(self, oid: str) -> bytes:
        if oid in self.cache:
            return self.cache[oid]
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write((oid + "\n").encode("ascii"))
        self.proc.stdin.flush()
        hdr = self.proc.stdout.readline().decode("ascii", "replace").split()
        if len(hdr) < 3 or hdr[1] == "missing":
            return b""
        size = int(hdr[2])
        data = self.proc.stdout.read(size)
        self.proc.stdout.read(1)
        if len(data) <= 256_000:
            self.cache[oid] = data
        return data

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def list_agent_commits(repo_path: Path) -> list[tuple[str, str]]:
    r = subprocess.run(
        [
            "git", "-C", str(repo_path), "log", "--no-merges",
            "--extended-regexp", "--regexp-ignore-case", f"--grep={AGENT_PAT}",
            "--format=%H\t%P",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False,
    )
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].strip() and " " not in parts[1].strip():
            out.append((parts[0].strip(), parts[1].strip()))
    return out


def list_tree_blobs(repo_path: Path, rev: str, ext: str) -> list[tuple[str, str]]:
    r = subprocess.run(
        ["git", "-C", str(repo_path), "ls-tree", "-r", "-z", rev],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    if r.returncode != 0:
        return []
    out = []
    for entry in r.stdout.split(b"\x00"):
        if not entry or b"\t" not in entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mp = meta.decode("ascii", "replace").split()
        if len(mp) != 3 or mp[1] != "blob":
            continue
        path = raw_path.decode("utf-8", "replace")
        if not path.endswith(ext) or is_test_path(path) or is_skipped_path(path):
            continue
        out.append((path, mp[2]))
    return out


def changed_files_am(repo_path: Path, sha: str, parent: str, ext: str) -> list[str]:
    r = subprocess.run(
        ["git", "-C", str(repo_path), "diff-tree", "--no-commit-id", "--name-only", "-r", "--diff-filter=AM", "-z", parent, sha],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    if r.returncode != 0:
        return []
    out = []
    for raw in r.stdout.split(b"\x00"):
        if not raw:
            continue
        p = raw.decode("utf-8", "replace")
        if p.endswith(ext) and not is_test_path(p) and not is_skipped_path(p):
            out.append(p)
    return out


def get_blob_oid(repo_path: Path, rev: str, path: str) -> str | None:
    r = subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", f"{rev}:{path}"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False,
    )
    if r.returncode != 0:
        return None
    s = r.stdout.strip()
    return s if len(s) == 40 else None


def find_candidates_for_commit(new_funcs: list[dict], parent_funcs: list[dict]) -> list[dict]:
    if not new_funcs or not parent_funcs:
        return []
    # Compute rarity weight (IDF) over all parent functions in the repo.
    n_docs = len(parent_funcs)
    df = Counter()
    parent_words = []
    by_word = defaultdict(list)
    for idx, pf in enumerate(parent_funcs):
        ws = name_words(pf["name"])
        parent_words.append(ws)
        for w in ws:
            df[w] += 1
            by_word[w].append(idx)

    def idf(w: str) -> float:
        return math.log(1.0 + n_docs / (1.0 + df.get(w, 0)))

    matches = []
    for nf in new_funcs:
        nw = name_words(nf["name"])
        if not nw:
            continue
        n_total = sum(idf(w) for w in nw)
        if n_total <= 0:
            continue
        cand_idxs = set()
        for w in nw:
            for idx in by_word.get(w, ()):
                cand_idxs.add(idx)
        nw_set = set(nw)
        scored = []
        for idx in cand_idxs:
            pf = parent_funcs[idx]
            if pf["path"] == nf["path"] and pf["name"] == nf["name"]:
                continue
            if abs(pf["params"] - nf["params"]) > 1:
                continue
            pw = parent_words[idx]
            if not pw:
                continue
            shared = nw_set.intersection(pw)
            if not shared:
                continue
            sw = sum(idf(w) for w in shared)
            p_total = sum(idf(w) for w in pw)
            cov_new = sw / n_total
            cov_old = sw / p_total if p_total > 0 else 0.0
            # Rule from #92: share telling words weighted by rarity, >= 60% of weight.
            if cov_new >= 0.60 and cov_old >= 0.60:
                score = (cov_new + cov_old) * 0.5 + 0.01 * len(shared)
                scored.append((score, cov_new, cov_old, sorted(shared), pf))
        scored.sort(key=lambda x: (-x[0], x[4]["path"], x[4]["line"]))
        # Keep at most 2 candidate old helpers per new function (matching #92 Step 2).
        for score, cov_new, cov_old, shared, pf in scored[:2]:
            matches.append({
                "new": nf,
                "old": pf,
                "score": round(score, 4),
                "cov_new": round(cov_new, 4),
                "cov_old": round(cov_old, 4),
                "shared_words": shared,
            })
    return matches


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos-dir", default="/tmp/spoor-92-repos")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--seed", type=int, default=9202027)
    ap.add_argument("--target", type=int, default=200)
    args = ap.parse_args()

    repos_dir = Path(args.repos_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    # 1. Build pre-shuffled commit queues per repo with fixed seed (round-robin stratified sampling).
    queues = {}
    readers = {}
    parsed_cache = {}  # (repo_slug, oid) -> list[dict]
    repo_meta = {}
    for lang, slug, ext in REPOS:
        rp = repos_dir / slug.replace("/", "__")
        if not rp.exists():
            print(f"WARN: missing {rp}, skipping")
            continue
        commits = list_agent_commits(rp)
        rng.shuffle(commits)
        queues[slug] = commits
        readers[slug] = GitBatchReader(rp)
        repo_meta[slug] = (lang, ext, rp)
        print(f"pool: {lang:10} {slug:38} {len(commits):4d} agent commits")

    def parse_blob(slug: str, oid: str, path: str, ext: str) -> list[dict]:
        key = (slug, oid, path)
        if key not in parsed_cache:
            data = readers[slug].read(oid)
            parsed_cache[key] = parse_functions(data, path, ext)
        return parsed_cache[key]

    def sparse_init(rp: Path, ext: str):
        subprocess.run(
            ["git", "-C", str(rp), "sparse-checkout", "set", "--no-cone", f"/*{ext}", f"/**/*{ext}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )

    def sparse_fetch_rev(rp: Path, rev: str):
        subprocess.run(
            ["git", "-C", str(rp), "checkout", "-q", "-f", "--detach", rev],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )

    # Pre-warm each repo's sparse checkout at HEAD in parallel (1 HTTPS pack per repo).
    import concurrent.futures
    def warm_repo(slug: str):
        lang, ext, rp = repo_meta[slug]
        sparse_init(rp, ext)
        sparse_fetch_rev(rp, "HEAD")
        return slug

    slugs = [slug for _, slug, _ in REPOS if slug in queues]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(warm_repo, slugs))
    print(f"warmed sparse checkouts for {len(slugs)} repos", flush=True)

    sample_commits = []
    all_pairs_meta = []
    total_new_funcs = 0
    per_repo_selected = Counter()
    per_lang_selected = Counter()
    per_repo_scanned = Counter()
    pair_id = 0

    try:
        # Round-robin across shuffled repos until target qualifying commits are collected.
        cursors = {slug: 0 for slug in slugs}
        while len(sample_commits) < args.target:
            made_progress = False
            for slug in slugs:
                if len(sample_commits) >= args.target:
                    break
                cur = cursors[slug]
                q = queues[slug]
                while cur < len(q):
                    sha, parent = q[cur]
                    cur += 1
                    per_repo_scanned[slug] += 1
                    lang, ext, rp = repo_meta[slug]
                    touched = changed_files_am(rp, sha, parent, ext)
                    if not touched or len(touched) > 40:
                        continue
                    sparse_fetch_rev(rp, sha)
                    sparse_fetch_rev(rp, parent)
                    new_funcs = []
                    for rel in touched:
                        new_oid = get_blob_oid(rp, sha, rel)
                        if not new_oid:
                            continue
                        cur_fns = parse_blob(slug, new_oid, rel, ext)
                        if not cur_fns:
                            continue
                        old_oid = get_blob_oid(rp, parent, rel)
                        old_names = {f["name"] for f in parse_blob(slug, old_oid, rel, ext)} if old_oid else set()
                        for f in cur_fns:
                            if f["name"] not in old_names:
                                new_funcs.append(f)
                    if not new_funcs:
                        continue
                    # Qualifying commit! Now parse parent tree and run Step 2 candidate filter.
                    parent_blobs = list_tree_blobs(rp, parent, ext)
                    parent_funcs = []
                    for p_rel, p_oid in parent_blobs:
                        parent_funcs.extend(parse_blob(slug, p_oid, p_rel, ext))
                    cands = find_candidates_for_commit(new_funcs, parent_funcs)
                    c_idx = len(sample_commits)
                    sample_commits.append({
                        "commit_idx": c_idx,
                        "lang": lang,
                        "repo": slug,
                        "sha": sha,
                        "parent": parent,
                        "new_funcs": len(new_funcs),
                        "parent_funcs": len(parent_funcs),
                        "candidates": len(cands),
                    })
                    total_new_funcs += len(new_funcs)
                    per_repo_selected[slug] += 1
                    per_lang_selected[lang] += 1
                    for c in cands:
                        pair_id += 1
                        all_pairs_meta.append({
                            "pair_id": pair_id,
                            "commit_idx": c_idx,
                            "lang": lang,
                            "repo": slug,
                            "sha": sha,
                            "score": c["score"],
                            "cov_new": c["cov_new"],
                            "cov_old": c["cov_old"],
                            "shared_words": c["shared_words"],
                            "old_path": c["old"]["path"],
                            "old_line": c["old"]["line"],
                            "old_name": c["old"]["name"],
                            "old_params": c["old"]["params"],
                            "old_sig": c["old"]["sig"],
                            "old_snippet": c["old"]["snippet"],
                            "new_path": c["new"]["path"],
                            "new_line": c["new"]["line"],
                            "new_name": c["new"]["name"],
                            "new_params": c["new"]["params"],
                            "new_sig": c["new"]["sig"],
                            "new_snippet": c["new"]["snippet"],
                        })
                    made_progress = True
                    if len(sample_commits) % 10 == 0:
                        print(f"progress: {len(sample_commits)}/{args.target} commits, {len(all_pairs_meta)} candidate pairs", flush=True)
                    break
                cursors[slug] = cur
            if not made_progress:
                break
    finally:
        for r in readers.values():
            r.close()

    # Deterministic blinded shuffle so judges cannot infer commit order or score.
    blind = [
        {
            "pair_id": p["pair_id"],
            "lang": p["lang"],
            "old_path": p["old_path"],
            "old_sig": p["old_sig"],
            "old_snippet": p["old_snippet"],
            "new_path": p["new_path"],
            "new_sig": p["new_sig"],
            "new_snippet": p["new_snippet"],
        }
        for p in all_pairs_meta
    ]
    rng.shuffle(blind)

    summary = {
        "seed": args.seed,
        "target": args.target,
        "qualifying_commits": len(sample_commits),
        "total_repos": len(per_repo_selected),
        "total_languages": len(per_lang_selected),
        "per_lang": dict(per_lang_selected),
        "per_repo": dict(per_repo_selected),
        "total_scanned": dict(per_repo_scanned),
        "total_new_funcs": total_new_funcs,
        "total_candidate_pairs": len(all_pairs_meta),
        "commits_with_candidates": len({p["commit_idx"] for p in all_pairs_meta}),
        "commits": sample_commits,
    }
    (out_dir / "sample_meta.json").write_text(json.dumps(summary, indent=2))
    (out_dir / "pairs_meta.json").write_text(json.dumps(all_pairs_meta, indent=2))
    (out_dir / "pairs_blind.json").write_text(json.dumps(blind, indent=2))

    print(f"\nDONE: {len(sample_commits)} commits, {len(per_repo_selected)} repos, {len(per_lang_selected)} langs")
    print(f"new_funcs={total_new_funcs} candidate_pairs={len(all_pairs_meta)} commits_with_candidates={summary['commits_with_candidates']}")
    print("per_lang:", dict(per_lang_selected))
    print("per_repo:", dict(sorted(per_repo_selected.items())))


if __name__ == "__main__":
    main()
