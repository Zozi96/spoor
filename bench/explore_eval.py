#!/usr/bin/env python3
"""Large-repo exploration, call-path, impact, and debugging agent eval (ADR-0009 §1, ADR-0010).

Runs paired same-day `stock`, `spoor`, and `codegraph` Claude Code evaluations
over pinned tasks on 4 large open-source repositories (Python, Go, TypeScript,
Rust), grading answers deterministically without an LLM judge. Optional rival
arms (`cbm`, `semble`, `serena`, `lsp`) support the issue #41 head-to-head
comparisons and are never part of the `heldout` ADR-0010 gate.

There are two task sets. `tuned` (20 tasks, explore_tasks.json) has been used to
tune spoor, so it is a regression check. `heldout` (explore_tasks_heldout.json)
has not, and only a run on it can pass the amended Phase 1 gate of ADR-0010,
which `report` works out.

Usage:
  bench/explore_eval.py check [--cache DIR]
  bench/explore_eval.py run --model M --max-usd N [--effort E] [--arm stock spoor codegraph cbm semble serena lsp]
  bench/explore_eval.py run --set heldout --runs 3 --model M --max-usd N [--effort E]
  bench/explore_eval.py report [--set heldout] [--out DIR] [--json OUT]
  bench/explore_eval.py regrade [--out DIR] [--write] [--json OUT]

`check` runs at $0 with no agent: it downloads and SHA-256 verifies all 4
corpora, asserts each has >= 2,000 searchable text files and is <= 250 MB
unpacked, verifies every task's ground truth against the real source trees, and
runs built-in unit tests for the grader, `agent_env`, CLI isolation,
`stream-json` parsing, `one_run` writer persistence, `check_tmp_space`,
`report`, and `regrade`.

`run` skips completed non-error runs already saved in `--out`, so it can be
stopped and resumed safely. With `--set heldout` it needs all three arms and the
committed tasks, and an unfinished repetition starts again in every arm, so that
no arm is ever repeated alone; the runs it replaces are kept in `superseded/`.
Each run copies the target repository into an
isolated temporary directory with its own `TMPDIR`, `SPOOR_CACHE_DIR`,
`SPOOR_RUNTIME_DIR` (0700), and `XDG_STATE_HOME`. Cross-arm CLI leakage is
blocked on `PATH` so control arms cannot reach `spoor` or `codegraph` via Bash.

Every arm must start from the same context. `run` refuses a temporary directory
below an AGENTS.md, a CLAUDE.md or a `.claude` directory, because Claude Code
would load them (pass `--tmp`); no arm has web tools; and `run` stops as soon as
the first request of an arm changes size between repetitions, its distance to
`stock` changes, or Claude Code offers one arm other built-in tools or skills.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import datetime
import hashlib
import io
import json
import math
import os
import posixpath
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tokenize
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(HERE, "explore_tasks.json")
HELDOUT_PATH = os.path.join(HERE, "explore_tasks_heldout.json")
RETIRED_PATH = os.path.join(HERE, "explore_tasks_retired.json")
TASK_SETS = ("tuned", "heldout", "retired")

ARMS = ("stock", "spoor", "codegraph", "spoor-prompt-context", "cbm", "semble", "serena", "lsp")
# Rival arms added for issue #41 (head-to-head comparisons) are never part of the
# ADR-0010 gate; `--set heldout` stays restricted to these three arms.
RIVAL_ARMS = ("cbm", "semble", "serena", "lsp")
DEFAULT_RIVALS_DIR = "/tmp/spoor-rivals"
SERENA_INDEX_TIMEOUT = 120.0
# The amended ADR-0010 Phase 1 gate compares only these three arms.
HELDOUT_ARMS = ("stock", "spoor", "codegraph")
CATEGORIES = ("comprehension", "call_path", "impact", "debugging")
REQUIRED_LANGS = ("python", "go", "typescript", "rust")
MIN_SEARCHABLE_FILES = 2000
MAX_UNPACKED_MB = 250.0
ADR0009_SAVINGS_BAR_PCT = -15.0
# Amended Phase 1 gate (docs/adr/0010-beat-codegraph-strategy.md), against stock
# per category. The limits were set on 2026-12-27 and have not moved since; the
# second amendment changed what is compared with them and the number of tasks.
ADR0010_TURNS_PCT = {"call_path": -30.0, "impact": -30.0, "comprehension": 0.0, "debugging": 0.0}
ADR0010_STOCK_USD_PCT = 5.0
ADR0010_CODEGRAPH_USD_PCT = -10.0
ADR0010_MIN_TASKS = 5
ADR0010_MIN_RUNS = 3
# Saving money matters more than matching codegraph's turns (maintainer, 2026-12-27):
# when this is the only miss, the result is neither a pass nor a fail.
ADR0010_DECISION_CHECK = "turns vs codegraph"

EXCLUDED_DIRS = frozenset({
    ".git",
    ".claude",
    ".spoor",
    ".codegraph",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "build",
    "target",
})

USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)

SPOOR_MCP_TOOLS = (
    "mcp__spoor__search_code",
    "mcp__spoor__find_files",
    "mcp__spoor__read_code",
    "mcp__spoor__graph",
    "mcp__spoor__workspace_changes",
    "mcp__spoor__edit_code",
    "mcp__spoor__index_manage",
)

CODEGRAPH_MCP_TOOLS = (
    "mcp__codegraph__codegraph_explore",
    "mcp__codegraph__codegraph_search",
    "mcp__codegraph__codegraph_context",
    "mcp__codegraph__codegraph_callers",
    "mcp__codegraph__codegraph_callees",
    "mcp__codegraph__codegraph_impact",
    "mcp__codegraph__codegraph_node",
    "mcp__codegraph__codegraph_files",
    "mcp__codegraph__codegraph_status",
)

CBM_MCP_SERVER = "codebase-memory-mcp"
CBM_MCP_TOOLS = tuple(
    f"mcp__{CBM_MCP_SERVER}__{name}"
    for name in (
        "index_repository",
        "search_graph",
        "query_graph",
        "trace_path",
        "get_code_snippet",
        "get_file_outline",
        "get_graph_schema",
        "compare_graphs",
        "get_architecture",
        "search_code",
        "list_projects",
        "delete_project",
        "index_status",
        "check_index_coverage",
        "detect_changes",
        "manage_adr",
        "ingest_traces",
    )
)

SEMBLE_MCP_TOOLS = (
    "mcp__semble__search",
    "mcp__semble__find_related",
)

SERENA_MCP_TOOLS = (
    "mcp__serena__initial_instructions",
    "mcp__serena__serena_repl",
)

LSP_TOOL = "LSP"
LSP_SERVER_COMMANDS = {
    "pyright": ("pyright-langserver", ["--stdio"]),
    "gopls": ("gopls", ["serve"]),
    "tsls": ("typescript-language-server", ["--stdio"]),
    "rust-analyzer": ("rust-analyzer", []),
}
LSP_EXTENSIONS = {
    "pyright": {".py": "python", ".pyi": "python"},
    "gopls": {".go": "go"},
    "tsls": {".ts": "typescript", ".tsx": "typescriptreact", ".js": "javascript", ".jsx": "javascriptreact"},
    "rust-analyzer": {".rs": "rust"},
}

# No arm may use the web. Removing the tools, instead of leaving them without
# permission, keeps an attempt from counting as a permission denial.
DISALLOWED_TOOLS = ("WebFetch", "WebSearch")

# What Claude Code loads from the parents of its working directory.
INSTRUCTION_NAMES = ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", ".claude")
# Tokens that the first request of the same task and arm may vary: the random
# part of a run's directory is in it several times.
FIRST_REQUEST_SLACK = 64

UNIFORM_JSON_INSTRUCTION = (
    "End your response with a concise fenced ```json summary block containing "
    'keys "files" (array of repo-relative paths), "symbols" (array of exact '
    'definition names), and when applicable "call_path" (ordered array of '
    'symbols from caller to callee) and "facts" (array of concise verified findings).'
)

DOC_EXT = (".rst", ".md", ".txt", ".1")
C_LIKE_EXT = (".go", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".css", ".proto", ".c", ".h")
C_TOKEN_RE = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`[^`]*`)""",
    re.S,
)
RUST_TOKEN_RE = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\(?:[nrt\\'"0]|x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\})|[^'\\\n])')""",
    re.S,
)
JSON_FENCE_RE = re.compile(r"```(?:json|JSON)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)
PATH_LINE_SUFFIX_RE = re.compile(r"(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?|:L\d+(?:-L?\d+)?)$")
TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|testing|__tests__|testdata|spec|specs|benches|examples)/"
    r"|_test\.(go|py|rs|ts|tsx|js|mjs|cjs)$"
    r"|\.(test|spec)\.(ts|tsx|js|mjs|cjs)$"
    r"|(^|/)test_[^/]+\.py$",
    re.I,
)


# ---- manifest & corpora ----------------------------------------------------

def load_manifest(task_set="tuned"):
    """Load a task set. Both share the corpora of explore_tasks.json."""
    with open(MANIFEST_PATH, encoding="utf-8") as fh:
        manifest = json.load(fh)
    if task_set == "heldout":
        with open(HELDOUT_PATH, encoding="utf-8") as fh:
            manifest = {**json.load(fh), "corpora": manifest["corpora"], "subsets": {}}
    if task_set == "retired":
        with open(RETIRED_PATH, encoding="utf-8") as fh:
            manifest = {**json.load(fh), "corpora": manifest["corpora"], "subsets": {}}
    return manifest


def known_tasks():
    """Tasks that spoor has been tuned or explained with: the tuned and the retired held-out ones."""
    with open(RETIRED_PATH, encoding="utf-8") as fh:
        return load_manifest()["tasks"] + json.load(fh)["tasks"]


def task_sha256(task):
    """Identify a task's exact definition, so that a run says what it was graded on."""
    return hashlib.sha256(json.dumps(task, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fetch(name, corpus, cache):
    """Return path to the pristine unpacked corpus, verified against SHA-256."""
    folder = os.path.join(cache, f"{name}-{corpus['sha256'][:12]}")
    root = os.path.join(folder, corpus["root"])
    if os.path.isdir(root):
        return root
    os.makedirs(cache, exist_ok=True)
    req = urllib.request.Request(corpus["url"], headers={"User-Agent": "spoor-explore-eval"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = resp.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != corpus["sha256"]:
        raise SystemExit(f"{name}: SHA-256 is {digest}, expected {corpus['sha256']}")
    tmp = tempfile.mkdtemp(dir=cache)
    try:
        if corpus["url"].endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                zf.extractall(tmp)
        else:
            with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                tf.extractall(tmp, filter="data")
        os.replace(tmp, folder)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return root


def scan_corpus(root):
    """Walk an unpacked corpus excluding generated/vendor directories.

    Returns (files_dict, total_unpacked_bytes) where files_dict maps
    repo-relative POSIX path -> UTF-8 text for searchable non-binary files.
    """
    files = {}
    total_bytes = 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in sorted(dirs) if d not in EXCLUDED_DIRS]
        for name in sorted(names):
            path = os.path.join(folder, name)
            if os.path.islink(path):
                continue
            try:
                sz = os.path.getsize(path)
            except OSError:
                continue
            total_bytes += sz
            if sz > 4_000_000:
                continue
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if rel == ".mcp.json":
                continue
            try:
                with open(path, "rb") as fh:
                    raw = fh.read()
                if b"\x00" in raw[:8192]:
                    continue
                files[rel] = raw.decode("utf-8")
            except (UnicodeDecodeError, OSError):
                continue
    return files, total_bytes


# ---- text normalization & matching -----------------------------------------

def normalize_path(raw):
    """Normalize a repo-relative path citation (slashes, ./ prefix, line suffix)."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip().strip("`'\"")
    s = s.replace("\\", "/")
    s = PATH_LINE_SUFFIX_RE.sub("", s)
    while s.startswith("./"):
        s = s[2:]
    s = re.sub(r"/{2,}", "/", s)
    s = s.lstrip("/")
    if not s:
        return ""
    norm = posixpath.normpath(s)
    return "" if norm in (".", "") else norm


def normalize_symbol(raw):
    """Normalize a cited Definition name (strip backticks, parens, whitespace)."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip().strip("`'\",;:")
    s = re.sub(r"\(.*$", "", s)
    s = s.strip()
    return s


def _symbol_tail(sym):
    """Return bare method/function name after `.` or `::`."""
    if "::" in sym:
        return sym.rsplit("::", 1)[1]
    if "." in sym:
        return sym.rsplit(".", 1)[1]
    return sym


def _symbol_matches(required, candidate):
    """True if candidate matches required Definition name.

    If `required` is bare (no `.` or `::`), it matches any `.` or `::` segment
    of `candidate` (so `Class.method` satisfies both `Class` and `method`). If
    `required` is qualified, `candidate` must match it exactly or as a qualified
    suffix.
    """
    req = normalize_symbol(required)
    cand = normalize_symbol(candidate)
    if not req or not cand:
        return False
    if cand == req:
        return True
    if "." not in req and "::" not in req:
        return req in re.split(r"(?:\.|::)+", cand)
    return cand.endswith("." + req) or cand.endswith("::" + req)


def word_re(symbol):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(symbol) + r"(?![A-Za-z0-9_])")


def _path_in_text_re(rel_path):
    return re.compile(
        r"(?<![A-Za-z0-9_./-])" + re.escape(rel_path)
        + r"(?:(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?|:L\d+(?:-L?\d+)?))?"
        + r"(?![A-Za-z0-9_./-])"
    )


def _collapse_ws(text):
    return re.sub(r"\s+", " ", text).strip()


def _fact_spec(fact):
    """Normalize a fact entry (plain string or {pattern/text, regex}) into (expr, is_regex, label)."""
    if isinstance(fact, dict):
        is_regex = bool(fact.get("regex"))
        expr = fact.get("pattern") if is_regex else fact.get("text", fact.get("pattern", ""))
        label = fact.get("label") or expr
        return str(expr), is_regex, str(label)
    return str(fact), False, str(fact)


def _fact_matches(fact, text):
    expr, is_regex, _ = _fact_spec(fact)
    if not expr:
        return False
    if is_regex:
        return bool(re.search(expr, text, re.I | re.S))
    return _collapse_ws(expr).lower() in _collapse_ws(text).lower()


def _python_spans(text):
    starts, spans, statement_start = [0], [], True
    for line in text.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    middle = getattr(tokenize, "FSTRING_MIDDLE", -1)
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING, middle):
                a = starts[tok.start[0] - 1] + tok.start[1]
                b = starts[tok.end[0] - 1] + tok.end[1]
                docstring = tok.type == tokenize.STRING and statement_start
                spans.append((a, b, "comment" if tok.type == tokenize.COMMENT or docstring else "string"))
            if tok.type not in (tokenize.COMMENT, tokenize.NL):
                statement_start = tok.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING)
    except (tokenize.TokenError, SyntaxError):
        pass
    return spans


def has_code_reference(path, text, symbol):
    """True if `symbol` appears as a whole word outside comments, strings, and docs."""
    ext = os.path.splitext(path)[1].lower()
    if ext in DOC_EXT:
        return False
    rx = word_re(symbol)
    if ext in (".py", ".pyi"):
        spans = _python_spans(text)
    elif ext == ".rs":
        spans = [(m.start(), m.end(), m.lastgroup) for m in RUST_TOKEN_RE.finditer(text)]
    elif ext in C_LIKE_EXT:
        spans = [(m.start(), m.end(), m.lastgroup) for m in C_TOKEN_RE.finditer(text)]
    else:
        return bool(rx.search(text))
    for match in rx.finditer(text):
        pos = match.start()
        if not any(a <= pos < b for a, b, _ in spans):
            return True
    return False


# ---- deterministic grader --------------------------------------------------

_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,})([A-Za-z0-9_-]*)\s*$")
_FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,})\s*$")


def _extract_json_summary(answer_text):
    """Extract the last fenced JSON dict matching the task summary schema.

    Scans line by line so an earlier plain ``` block cannot swallow a later
    ```json summary block.
    """
    blocks = []
    in_fence = False
    fence_len = 0
    fence_lang = ""
    buf = []
    for line in answer_text.splitlines():
        if not in_fence:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                in_fence = True
                fence_len = len(m.group(1))
                fence_lang = m.group(2).lower()
                buf = []
        else:
            m_close = _FENCE_CLOSE_RE.match(line)
            if m_close and len(m_close.group(1)) >= fence_len:
                if fence_lang in ("", "json"):
                    blocks.append("\n".join(buf))
                in_fence = False
                fence_len = 0
                fence_lang = ""
                buf = []
            else:
                buf.append(line)
    for body in reversed(blocks):
        body = body.strip()
        try:
            obj = json.loads(body)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if any(isinstance(obj.get(k), list) for k in ("files", "symbols")):
            return obj
    return None


def _flatten_hop_candidates(raw_hops):
    """Flatten call_path entries (strings, arrow-separated strings, or dicts) into symbols."""
    out = []
    for item in raw_hops:
        if isinstance(item, dict):
            sym = item.get("symbol") or item.get("name") or item.get("function") or item.get("callee") or ""
            item = str(sym)
        if not isinstance(item, str):
            continue
        parts = re.split(r"\s*(?:->|→|=>)\s*", item.strip())
        for part in parts:
            part = part.strip().strip("`'\"")
            if not part:
                continue
            # Handle "path/to/file.py:symbol" or "path/to/file.py:12:symbol".
            if "/" in part and ":" in part:
                tail = part.rsplit(":", 1)[1]
                if tail and not tail.isdigit():
                    part = tail
            norm = normalize_symbol(part)
            if norm:
                out.append(norm)
    return out


def _missing_ordered_hops(required_hops, candidate_hops):
    """Return required hops not matched in strictly increasing order."""
    missing = []
    pos = 0
    for req in required_hops:
        found_at = None
        for idx in range(pos, len(candidate_hops)):
            if _symbol_matches(req, candidate_hops[idx]):
                found_at = idx
                break
        if found_at is None:
            missing.append(req)
        else:
            pos = found_at + 1
    return missing


def _missing_ordered_hops_prose(required_hops, answer_text):
    """Return required hops not appearing as whole words in increasing order."""
    missing = []
    pos = 0
    for req in required_hops:
        match = word_re(req).search(answer_text, pos)
        if match is None:
            missing.append(req)
        else:
            pos = match.end()
    return missing


def _prose_has_symbol(req, answer_text):
    if word_re(req).search(answer_text):
        return True
    # Also accept qualified Class.req / mod::req when req is bare.
    if "." not in req and "::" not in req:
        rx = re.compile(r"(?:[A-Za-z0-9_]+(?:\.|::))" + re.escape(req) + r"(?![A-Za-z0-9_])")
        return bool(rx.search(answer_text))
    return False


def grade_answer(task, answer_text, corpus_files):
    """Deterministically grade an agent answer without an LLM judge.

    Returns dict with: verdict, score, parsed_json, missing_files,
    missing_symbols, missing_hops, missing_facts, forbidden_hits, invalid_files.
    """
    req_files = [normalize_path(p) for p in task.get("required_files", [])]
    req_symbols = list(task.get("required_symbols", []))
    req_hops = list(task.get("required_hops", []))
    req_facts = list(task.get("required_facts", []))
    forbidden = {normalize_path(p) for p in task.get("forbidden_files", []) if normalize_path(p)}

    if not isinstance(answer_text, str) or not answer_text.strip():
        return {
            "verdict": "fail",
            "score": 0.0,
            "parsed_json": False,
            "missing_files": list(req_files),
            "missing_symbols": list(req_symbols),
            "missing_hops": list(req_hops),
            "missing_facts": [_fact_spec(f)[2] for f in req_facts],
            "forbidden_hits": [],
            "invalid_files": [],
        }

    obj = _extract_json_summary(answer_text)
    parsed_json = obj is not None
    corpus_set = set(corpus_files) if corpus_files is not None else None

    forbidden_hits = []
    invalid_files = []

    if parsed_json:
        cited_files = [normalize_path(p) for p in obj.get("files", []) if normalize_path(p)]
        cited_file_set = set(cited_files)
        cited_symbols = [normalize_symbol(s) for s in obj.get("symbols", []) if normalize_symbol(s)]
        cited_hops = _flatten_hop_candidates(obj.get("call_path") or [])
        facts_blob = "\n".join(str(x) for x in (obj.get("facts") or []))

        missing_files = [p for p in req_files if p not in cited_file_set]
        # Accept call_path symbols as evidence of cited symbols too.
        all_cited_syms = cited_symbols + cited_hops
        target_sym = task.get("target_symbol") if task.get("category") == "impact" else None
        missing_symbols = []
        for s in req_symbols:
            if any(_symbol_matches(s, c) for c in all_cited_syms):
                continue
            if target_sym and s == target_sym and (
                word_re(s).search(facts_blob) or word_re(s).search(answer_text)
            ):
                continue
            missing_symbols.append(s)
        missing_hops = _missing_ordered_hops(req_hops, cited_hops) if req_hops else []
        # Check facts inside JSON "facts" first, falling back to full answer text
        # so terse JSON blocks with verified prose explanations still grade cleanly.
        missing_facts = [
            _fact_spec(f)[2]
            for f in req_facts
            if not (_fact_matches(f, facts_blob) or _fact_matches(f, answer_text))
        ]

        seen_forb = set()
        seen_inv = set()
        for p in cited_files:
            if p in forbidden and p not in seen_forb:
                forbidden_hits.append(p)
                seen_forb.add(p)
            if corpus_set is not None and p not in corpus_set and p not in seen_inv:
                invalid_files.append(p)
                seen_inv.add(p)
    else:
        norm_text = answer_text.replace("\\", "/")
        norm_text = re.sub(r"(?<![A-Za-z0-9_.-])\./", "", norm_text)
        missing_files = [p for p in req_files if not _path_in_text_re(p).search(norm_text)]
        missing_symbols = [s for s in req_symbols if not _prose_has_symbol(s, answer_text)]
        missing_hops = _missing_ordered_hops_prose(req_hops, answer_text) if req_hops else []
        missing_facts = [_fact_spec(f)[2] for f in req_facts if not _fact_matches(f, answer_text)]

    total = len(req_files) + len(req_symbols) + len(req_hops) + len(req_facts)
    missing_total = len(missing_files) + len(missing_symbols) + len(missing_hops) + len(missing_facts)
    found = max(0, total - missing_total)
    penalties = len(forbidden_hits) + len(invalid_files)

    if total == 0:
        score = 1.0 if penalties == 0 else 0.0
    elif penalties:
        score = round(min(0.99, found / (total + penalties)), 4)
    else:
        score = round(found / total, 4)

    passed = (missing_total == 0) and (penalties == 0)
    return {
        "verdict": "pass" if passed else "fail",
        "score": score,
        "parsed_json": parsed_json,
        "missing_files": missing_files,
        "missing_symbols": missing_symbols,
        "missing_hops": missing_hops,
        "missing_facts": missing_facts,
        "forbidden_hits": forbidden_hits,
        "invalid_files": invalid_files,
    }


# ---- runtime isolation -----------------------------------------------------

def agent_env(run_dir):
    """Build isolated environment for one eval run, stripping Claude Code vars."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")
    }
    runtime = os.path.join(run_dir, "rt")
    sub_tmp = os.path.join(run_dir, "tmp")
    state = os.path.join(run_dir, "state")
    cache = os.path.join(run_dir, "cache")
    os.makedirs(runtime, mode=0o700, exist_ok=True)
    os.chmod(runtime, 0o700)
    os.makedirs(sub_tmp, exist_ok=True)
    os.makedirs(state, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    env.update(
        SPOOR_CACHE_DIR=cache,
        SPOOR_RUNTIME_DIR=runtime,
        TMPDIR=sub_tmp,
        XDG_STATE_HOME=state,
    )
    return env


def check_tmp_space(tmp_dir, jobs, free_bytes=None):
    """Warn if temporary directory lacks headroom for parallel repo copies."""
    if tmp_dir:
        os.makedirs(tmp_dir, exist_ok=True)
    target = tmp_dir or tempfile.gettempdir()
    free = shutil.disk_usage(target).free if free_bytes is None else free_bytes
    need = max(512 * 1024 * 1024, 300 * 1024 * 1024 * jobs)
    if free < need:
        msg = (
            f"warning: {target} has only {free // (1024 * 1024)} MB free "
            f"(need ~{need // (1024 * 1024)} MB for {jobs} jobs); "
            f"pass --tmp DIR or set TMPDIR=..."
        )
        print(msg, file=sys.stderr)
        return False
    return True


def instructions_above(directory):
    """Files that Claude Code would load from `directory` or its parents."""
    found = []
    current = os.path.realpath(directory)
    while True:
        found += [p for p in (os.path.join(current, n) for n in INSTRUCTION_NAMES) if os.path.lexists(p)]
        parent = os.path.dirname(current)
        if parent == current:
            return found
        current = parent


def _client_of(init, arm):
    """What Claude Code offers in a run, without what the arm itself adds."""
    own_skill = None
    if arm == "spoor-prompt-context":
        own, own_skill = "mcp__spoor__", "spoor"
    elif arm == "cbm":
        own = f"mcp__{CBM_MCP_SERVER}__"
    elif arm == "lsp":
        own = None
    else:
        own, own_skill = f"mcp__{arm}__", arm
    tools = []
    for t in init.get("tools") or []:
        name = str(t)
        if own and name.startswith(own):
            continue
        if arm == "lsp" and name == LSP_TOOL:
            continue
        # Claude Code adds its generic MCP-resource tools whenever any MCP
        # server is connected. They encode the arm's own configuration, not
        # the base client, so they are dropped for every arm (stock never
        # offers them).
        if name in ("ListMcpResourcesTool", "ReadMcpResourceTool", "ReadMcpResourceDirTool"):
            continue
        tools.append(name)
    return {
        "version": init.get("claude_code_version"),
        "tools": sorted(tools),
        "skills": sorted(s for s in init.get("skills") or [] if s != own_skill),
        "agents": sorted(str(a) for a in init.get("agents") or []),
    }


def context_drift(runs):
    """Reasons why `runs` did not all start from the same context, or [].

    The first request of a task in one arm has one size, whatever the repetition.
    Its distance to `stock` is what the arm adds, so it is the same for all the
    tasks of a corpus. Runs saved before this was recorded are left out.
    """
    sizes = collections.defaultdict(list)
    corpus_of = {}
    clients = collections.defaultdict(dict)  # by corpus: a project can bring its own skills
    for r in runs:
        name = f"{r['task']}.{r['arm']}.{r.get('n', 1)}"
        if r.get("first_request_tokens"):
            sizes[r["task"], r["arm"]].append(r["first_request_tokens"])
            corpus_of[r["task"]] = r.get("corpus")
        if r.get("client"):
            clients[r.get("corpus")].setdefault(json.dumps(r["client"], sort_keys=True), name)
    found = []
    for offers in clients.values():
        (first_text, first_name), *others = offers.items()
        first = json.loads(first_text)
        for text, name in others:
            differ = [k for k, v in json.loads(text).items() if v != first[k]]
            found.append(f"Claude Code offers other {', '.join(differ)} in {name} than in {first_name}")
    for (task, arm), got in sorted(sizes.items()):
        # The prompt-context arm injects hook context whose size depends on the
        # prompt by design: that variance is the variable under measurement, not
        # contamination. Its offered-tools check above still applies.
        if arm == "spoor-prompt-context":
            continue
        if max(got) - min(got) > FIRST_REQUEST_SLACK:
            found.append(f"{task}.{arm}: the first request has {min(got):,} to {max(got):,} tokens")
    added = collections.defaultdict(list)
    for (task, arm), got in sorted(sizes.items()):
        if arm != "stock" and arm != "spoor-prompt-context" and (task, "stock") in sizes:
            added[corpus_of[task], arm].append(statistics.median(got) - statistics.median(sizes[task, "stock"]))
    for (corpus, arm), got in sorted(added.items()):
        if max(got) - min(got) > FIRST_REQUEST_SLACK:
            found.append(f"{arm} adds {min(got):,.0f} to {max(got):,.0f} tokens to the first request in {corpus}")
    return found


def git(repo, *args):
    ident = [
        "-c", "user.name=bench",
        "-c", "user.email=bench@example.invalid",
        "-c", "commit.gpgsign=false",
        "-c", "core.hooksPath=/dev/null",
    ]
    return subprocess.run(
        ["git", *ident, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
    ).stdout


def _normalize_usage(raw):
    if not isinstance(raw, dict):
        return None
    return {k: int(raw.get(k) or 0) for k in USAGE_KEYS}


def _normalize_effort(effort):
    return effort if effort else None


def _block_clis_on_path(run_dir, env, blocked_names, allow_bins=None):
    """Return a copy of env whose PATH blocks `blocked_names` via exit-126 shims.

    If `allow_bins` maps tool_name -> abs_path, symlinks only those tools into a
    dedicated active-bin dir ahead of PATH (never exposing sibling binaries from
    shared system directories such as /usr/local/bin).
    """
    prefix_dirs = []
    if allow_bins:
        active_dir = os.path.join(run_dir, "active-bin")
        os.makedirs(active_dir, exist_ok=True)
        for name, target in allow_bins.items():
            link_path = os.path.join(active_dir, name)
            if os.path.lexists(link_path):
                os.unlink(link_path)
            os.symlink(os.path.abspath(target), link_path)
        prefix_dirs.append(active_dir)
    if blocked_names:
        blocked_dir = os.path.join(run_dir, "blocked-bin")
        os.makedirs(blocked_dir, exist_ok=True)
        for name in blocked_names:
            shim = os.path.join(blocked_dir, name)
            with open(shim, "w", encoding="utf-8") as fh:
                fh.write(
                    "#!/bin/sh\n"
                    f"echo 'explore_eval: {name} CLI is disabled in this benchmark arm' >&2\n"
                    "exit 126\n"
                )
            os.chmod(shim, 0o755)
        prefix_dirs.append(blocked_dir)
    old_path = env.get("PATH", "")
    new_path = os.pathsep.join(prefix_dirs + ([old_path] if old_path else []))
    return {**env, "PATH": new_path}


def _classify_tool_family(tool_name):
    if not tool_name:
        return "other"
    if tool_name.startswith("mcp__spoor__"):
        return "spoor"
    if tool_name.startswith("mcp__codegraph__"):
        return "codegraph"
    if tool_name in ("Read", "Grep", "Glob", "Bash"):
        return "file_access"
    return "other"


def _tool_result_len(content):
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for item in content:
            if isinstance(item, dict):
                total += len(str(item.get("text") or item.get("content") or ""))
            elif isinstance(item, str):
                total += len(item)
        return total
    return len(str(content or ""))


_COMPACT_ARG_KEYS = (
    "mode", "target", "to", "pattern", "query", "file_path", "path",
    "offset", "limit", "symbol", "compact", "budget", "command",
    "symbol_name", "query_text",
)


def _compact_tool_args(inp):
    if not isinstance(inp, dict):
        return ""
    parts = []
    total = 0
    for key in _COMPACT_ARG_KEYS:
        if key not in inp or inp[key] is None:
            continue
        val = str(inp[key]).replace("\n", " ").strip()
        if not val:
            continue
        if len(val) > 80:
            val = val[:77] + "..."
        seg = f"{key}={val}"
        if total + len(seg) + (1 if parts else 0) > 160:
            rem = 160 - total - (1 if parts else 0)
            if rem > 8:
                parts.append(seg[:rem - 3] + "...")
            break
        parts.append(seg)
        total += len(seg) + (1 if len(parts) > 1 else 0)
    return " ".join(parts)


def _denials(envelope):
    """The calls that Claude Code refused: tool, arguments at a glance, and complete input."""
    calls = [d for d in envelope.get("permission_denials") or [] if isinstance(d, dict)]
    return [
        {"tool": str(d.get("tool_name") or "?"), "args": _compact_tool_args(d.get("tool_input")), "input": d.get("tool_input")}
        for d in calls
    ]


def _parse_claude_output(stdout):
    """Parse Claude Code `--output-format json` or `stream-json --verbose` output.

    Returns `(envelope, trace)` where `trace` is None for plain JSON output, or a
    dict containing `init`, `first_request_tokens`, `final_context_tokens`,
    `tool_calls`, `total_tool_calls`, `tool_result_chars`, and `call_log` for
    `stream-json`. A call has its complete `input`, and `args` to read at a glance.
    """
    text = (stdout or "").strip()
    if not text:
        return {}, None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj, None
    except ValueError:
        pass

    envelope = {}
    tool_counts = collections.Counter()
    tool_id_to_name = {}
    tool_id_to_log_idx = {}
    call_log = []
    result_chars = {"spoor": 0, "codegraph": 0, "file_access": 0, "other": 0}
    init = {}
    first_ctx_tokens = final_ctx_tokens = None
    turn_num = 0
    last_message = None
    saw_event = False

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        saw_event = True
        etype = ev.get("type")
        if etype == "result":
            envelope = ev
        elif etype == "system" and ev.get("subtype") == "init":
            init = init or ev
        elif etype == "assistant":
            msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
            # One reply comes as several events, one per block, with the same id.
            if msg.get("id") is None or msg.get("id") != last_message:
                turn_num += 1
            last_message = msg.get("id")
            usage = msg.get("usage")
            if isinstance(usage, dict):
                ctx = (
                    int(usage.get("input_tokens") or 0)
                    + int(usage.get("cache_read_input_tokens") or 0)
                    + int(usage.get("cache_creation_input_tokens") or 0)
                )
                if ctx > 0:
                    first_ctx_tokens = first_ctx_tokens or ctx
                    final_ctx_tokens = ctx
            for block in msg.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tname = str(block.get("name") or "")
                    if tname:
                        tool_counts[tname] += 1
                    idx = len(call_log)
                    call_log.append({
                        "turn": turn_num,
                        "tool": tname,
                        "args": _compact_tool_args(block.get("input")),
                        "input": block.get("input"),
                        "chars": 0,
                    })
                    tid = block.get("id")
                    if tid:
                        tool_id_to_log_idx[tid] = idx
                        if tname:
                            tool_id_to_name[tid] = tname
        elif etype == "user":
            msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
            for block in msg.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    tuid = block.get("tool_use_id")
                    tname = tool_id_to_name.get(tuid, "")
                    fam = _classify_tool_family(tname)
                    rlen = _tool_result_len(block.get("content"))
                    result_chars[fam] += rlen
                    if tuid in tool_id_to_log_idx:
                        call_log[tool_id_to_log_idx[tuid]]["chars"] += rlen

    if not saw_event:
        return {}, None
    trace = {
        "init": init,
        "first_request_tokens": first_ctx_tokens,
        "final_context_tokens": final_ctx_tokens,
        "tool_calls": dict(sorted(tool_counts.items())),
        "total_tool_calls": sum(tool_counts.values()),
        "tool_result_chars": result_chars,
        "call_log": call_log,
    }
    return envelope, trace


# ---- run -------------------------------------------------------------------

def _probe_tool_version(bin_path):
    try:
        proc = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=15)
        line = ((proc.stdout or proc.stderr).strip().splitlines() or [""])[0]
        return line or None
    except (OSError, subprocess.SubprocessError):
        return None


def _probe_spoor_version(spoor_bin):
    return _probe_tool_version(spoor_bin)


def _stop_codegraph_daemon(repo):
    """Best-effort graceful shutdown of a per-project CodeGraph MCP daemon."""
    pid_path = os.path.join(repo, ".codegraph", "daemon.pid")
    if not os.path.isfile(pid_path):
        return
    try:
        raw = open(pid_path, encoding="utf-8").read().strip()
        pid = None
        if raw.startswith("{"):
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("pid"), int):
                pid = obj["pid"]
        elif raw.isdigit():
            pid = int(raw)
        if pid and pid > 1:
            os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    break
    except (OSError, ValueError):
        pass


_CG_CACHE_LOCKS_GUARD = threading.Lock()
_CG_CACHE_LOCKS = {}


def _cg_cache_lock(key):
    with _CG_CACHE_LOCKS_GUARD:
        lock = _CG_CACHE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _CG_CACHE_LOCKS[key] = lock
        return lock


def _prepare_codegraph_repo(repo, env, codegraph_bin, pristine, corpus_name, corpus_meta, codegraph_version, cache_dir, use_cache=True):
    """Build or restore a cached `.codegraph/` index in `repo`, then write `.mcp.json`.

    Returns elapsed setup/indexing seconds.
    """
    t0 = time.monotonic()
    cg_env = {
        **env,
        "CODEGRAPH_TELEMETRY": "0",
        "DO_NOT_TRACK": "1",
        "CODEGRAPH_NO_UPDATE_CHECK": "1",
    }
    restored = False
    if use_cache and cache_dir:
        ver_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", str(codegraph_version or "unknown"))[:32]
        sha_slug = str(corpus_meta.get("sha256", ""))[:12]
        cache_key = f"codegraph-idx-{corpus_name}-{sha_slug}-{ver_slug}"
        cached_dir = os.path.join(cache_dir, cache_key)
        with _cg_cache_lock(cache_key):
            if not os.path.isfile(os.path.join(cached_dir, "codegraph.db")):
                os.makedirs(cache_dir, exist_ok=True)
                tmp_build = tempfile.mkdtemp(prefix="cg-build-", dir=cache_dir)
                try:
                    build_repo = os.path.join(tmp_build, "repo")
                    shutil.copytree(pristine, build_repo, symlinks=True)
                    subprocess.run(
                        [codegraph_bin, "init", "--yes", "--local-only", build_repo],
                        env=cg_env,
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    _stop_codegraph_daemon(build_repo)
                    src_cg = os.path.join(build_repo, ".codegraph")
                    for transient in ("daemon.pid", "daemon.sock", "writer.pid", "rebuild.pid"):
                        tp = os.path.join(src_cg, transient)
                        if os.path.lexists(tp):
                            os.unlink(tp)
                    tmp_dest = os.path.join(cache_dir, f".tmp-{cache_key}-{os.getpid()}")
                    shutil.rmtree(tmp_dest, ignore_errors=True)
                    shutil.copytree(src_cg, tmp_dest)
                    if not os.path.isdir(cached_dir):
                        os.replace(tmp_dest, cached_dir)
                    else:
                        shutil.rmtree(tmp_dest, ignore_errors=True)
                finally:
                    shutil.rmtree(tmp_build, ignore_errors=True)
        dest_cg = os.path.join(repo, ".codegraph")
        shutil.copytree(cached_dir, dest_cg)
        sync = subprocess.run(
            [codegraph_bin, "sync", repo],
            env=cg_env,
            capture_output=True,
            text=True,
        )
        if sync.returncode == 0:
            restored = True
        else:
            shutil.rmtree(dest_cg, ignore_errors=True)

    if not restored:
        subprocess.run(
            [codegraph_bin, "init", "--yes", "--local-only", repo],
            env=cg_env,
            check=True,
            capture_output=True,
            text=True,
        )

    mcp_cfg = {
        "mcpServers": {
            "codegraph": {
                "type": "stdio",
                "command": codegraph_bin,
                "args": ["serve", "--mcp", "--no-telemetry", "--path", repo],
                "env": {
                    "CODEGRAPH_TELEMETRY": "0",
                    "DO_NOT_TRACK": "1",
                    "CODEGRAPH_NO_UPDATE_CHECK": "1",
                },
                "alwaysLoad": True,
            }
        }
    }
    with open(os.path.join(repo, ".mcp.json"), "w", encoding="utf-8") as fh:
        json.dump(mcp_cfg, fh, indent=2)
    return round(time.monotonic() - t0, 2)


def _write_mcp_json(repo, servers):
    with open(os.path.join(repo, ".mcp.json"), "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": servers}, fh, indent=2)


def _find_executable(explicit, candidates, name):
    if explicit:
        p = explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else shutil.which(explicit)
        return os.path.abspath(p) if p else None
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return os.path.abspath(cand)
    found = shutil.which(name)
    return os.path.abspath(found) if found else None


def _resolve_lsp_bins(rivals_dir):
    """Locate the pinned LSP servers inside `rivals_dir` (or PATH / *_BIN vars)."""
    ra = None
    if os.environ.get("RUST_ANALYZER_BIN"):
        ra = _find_executable(os.environ["RUST_ANALYZER_BIN"], [], "rust-analyzer")
    if not ra and shutil.which("rustup"):
        try:
            proc = subprocess.run(["rustup", "which", "rust-analyzer"], capture_output=True, text=True, timeout=10)
            p = proc.stdout.strip()
            if proc.returncode == 0 and p and os.path.isfile(p) and os.access(p, os.X_OK):
                ra = os.path.abspath(p)
        except (OSError, subprocess.SubprocessError):
            pass
    if not ra:
        ra = _find_executable(
            None,
            [
                os.path.join(rivals_dir, "rust-analyzer"),
                os.path.join(rivals_dir, "bin", "rust-analyzer"),
            ],
            "rust-analyzer",
        )
    return {
        "pyright": _find_executable(
            os.environ.get("PYRIGHT_BIN"),
            [os.path.join(rivals_dir, "node", "node_modules", ".bin", "pyright-langserver")],
            "pyright-langserver",
        ),
        "gopls": _find_executable(
            os.environ.get("GOPLS_BIN"),
            [os.path.join(rivals_dir, "bin", "gopls")],
            "gopls",
        ),
        "tsls": _find_executable(
            os.environ.get("TSLS_BIN"),
            [os.path.join(rivals_dir, "node", "node_modules", ".bin", "typescript-language-server")],
            "typescript-language-server",
        ),
        "rust_analyzer": ra,
    }


def _probe_command_version(cmd):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        line = ((proc.stdout or proc.stderr).strip().splitlines() or [""])[0]
        return line or None
    except (OSError, subprocess.SubprocessError):
        return None


def _probe_lsp_versions(lsp_bins):
    out = {}
    pyright = lsp_bins.get("pyright")
    if pyright:
        sibling = os.path.join(os.path.dirname(pyright), "pyright")
        out["pyright"] = _probe_command_version(
            [sibling if os.path.isfile(sibling) else pyright, "--version"]
        )
    if lsp_bins.get("gopls"):
        out["gopls"] = _probe_command_version([lsp_bins["gopls"], "version"])
    if lsp_bins.get("tsls"):
        out["tsls"] = _probe_command_version([lsp_bins["tsls"], "--version"])
    if lsp_bins.get("rust_analyzer"):
        out["rust_analyzer"] = _probe_command_version([lsp_bins["rust_analyzer"], "--version"])
    return out


def _rival_toolchain_env(run_dir, base_env):
    env = {
        "GOPATH": os.path.join(run_dir, "gopath"),
        "GOMODCACHE": os.path.join(run_dir, "gomodcache"),
        "GOCACHE": os.path.join(run_dir, "gocache"),
    }
    for k in ("RUSTUP_HOME", "CARGO_HOME", "RUSTUP_TOOLCHAIN"):
        if base_env.get(k):
            env[k] = base_env[k]
    return env


def _cbm_env(run_dir, base_env):
    home = os.path.join(run_dir, "cbm-home")
    cache = os.path.join(run_dir, "cbm-cache")
    data = os.path.join(run_dir, "cbm-data")
    for d in (home, cache, data):
        os.makedirs(d, exist_ok=True)
    return {**base_env, "HOME": home, "XDG_CACHE_HOME": cache, "XDG_DATA_HOME": data, "DO_NOT_TRACK": "1"}


def _prepare_cbm_repo(repo, run_dir, env, cbm_bin, corpus_name):
    """Pre-index `repo` with codebase-memory-mcp in an isolated HOME/cache and write `.mcp.json`."""
    t0 = time.monotonic()
    cbm_env = _cbm_env(run_dir, env)
    subprocess.run(
        [
            cbm_bin, "cli", "index_repository",
            "--repo-path", repo,
            "--name", f"bench-{corpus_name}",
        ],
        env=cbm_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    _write_mcp_json(repo, {
        CBM_MCP_SERVER: {
            "type": "stdio",
            "command": cbm_bin,
            "args": [],
            "env": {
                "HOME": cbm_env["HOME"],
                "XDG_CACHE_HOME": cbm_env["XDG_CACHE_HOME"],
                "XDG_DATA_HOME": cbm_env["XDG_DATA_HOME"],
                "DO_NOT_TRACK": "1",
            },
            "alwaysLoad": True,
        }
    })
    return round(time.monotonic() - t0, 2)


def _semble_env(run_dir, env, rivals_dir):
    home = os.path.join(run_dir, "semble-home")
    cache = os.path.join(run_dir, "semble-cache")
    hf_home = os.path.join(rivals_dir, "hf-home")
    for d in (home, cache):
        os.makedirs(d, exist_ok=True)
    return {
        **env,
        "HOME": home,
        "SEMBLE_CACHE_LOCATION": cache,
        "HF_HOME": hf_home,
        "HF_HUB_OFFLINE": "1",
    }


def _prepare_semble_repo(repo, run_dir, env, semble_bin, rivals_dir, task):
    """Warm Semble's per-repo index in an isolated cache and write `.mcp.json`."""
    t0 = time.monotonic()
    semble_env = _semble_env(run_dir, env, rivals_dir)
    query = next(iter(task.get("required_symbols") or []), "main")
    subprocess.run(
        [semble_bin, "search", str(query), repo, "-k", "1", "--format", "json"],
        env=semble_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    _write_mcp_json(repo, {
        "semble": {
            "type": "stdio",
            "command": semble_bin,
            "args": [],
            "env": {
                "HOME": semble_env["HOME"],
                "SEMBLE_CACHE_LOCATION": semble_env["SEMBLE_CACHE_LOCATION"],
                "HF_HOME": semble_env["HF_HOME"],
                "HF_HUB_OFFLINE": "1",
            },
            "alwaysLoad": True,
        }
    })
    return round(time.monotonic() - t0, 2)


_SERENA_LANGS = {"django": "python", "hugo": "go", "typeorm": "typescript", "ruff": "rust"}


def _serena_env(run_dir, base_env):
    home = os.path.join(run_dir, "serena-home")
    os.makedirs(home, exist_ok=True)
    env = {
        **base_env,
        **_rival_toolchain_env(run_dir, base_env),
        "HOME": home,
    }
    return env


def _prepare_serena_repo(repo, run_dir, env, serena_bin, corpus_name):
    """Index `repo` with Serena when it fits in the timeout, then write `.mcp.json`."""
    t0 = time.monotonic()
    serena_env = _serena_env(run_dir, env)
    lang = _SERENA_LANGS.get(corpus_name)
    cmd = [serena_bin, "project", "index"]
    if lang:
        cmd += ["--language", lang]
    cmd.append(repo)
    status = "ok"
    note = None
    try:
        proc = subprocess.run(
            cmd,
            env=serena_env,
            capture_output=True,
            text=True,
            timeout=SERENA_INDEX_TIMEOUT,
        )
        if proc.returncode != 0:
            status = "error"
            note = (proc.stderr or proc.stdout).strip()[-240:]
    except subprocess.TimeoutExpired:
        status = "timeout_lazy_fallback"
        note = f"serena project index exceeded {SERENA_INDEX_TIMEOUT:.0f}s; using lazy server start"
    server_env = {
        "HOME": serena_env["HOME"],
        "GOPATH": serena_env["GOPATH"],
        "GOMODCACHE": serena_env["GOMODCACHE"],
        "GOCACHE": serena_env["GOCACHE"],
    }
    for k in ("RUSTUP_HOME", "CARGO_HOME", "RUSTUP_TOOLCHAIN"):
        if serena_env.get(k):
            server_env[k] = serena_env[k]
    _write_mcp_json(repo, {
        "serena": {
            "type": "stdio",
            "command": serena_bin,
            "args": [
                "start-mcp-server",
                "--context", "claude-code",
                "--enable-web-dashboard", "False",
                "--project", repo,
            ],
            "env": server_env,
            "alwaysLoad": True,
        }
    })
    return round(time.monotonic() - t0, 2), status, note


def _lsp_allow_bins(lsp_bins, rivals_dir):
    bins = {}
    for key, name in (
        ("pyright", "pyright-langserver"),
        ("gopls", "gopls"),
        ("tsls", "typescript-language-server"),
        ("rust_analyzer", "rust-analyzer"),
    ):
        if lsp_bins.get(key):
            bins[name] = lsp_bins[key]
    go_bin = os.path.join(rivals_dir, "go", "bin", "go")
    if not os.path.isfile(go_bin):
        go_bin = shutil.which("go")
    if go_bin:
        bins["go"] = go_bin
    for name in ("cargo", "rustc"):
        found = shutil.which(name)
        if not found:
            home_candidate = os.path.expanduser(os.path.join("~", ".cargo", "bin", name))
            if os.path.isfile(home_candidate) and os.access(home_candidate, os.X_OK):
                found = home_candidate
        if found:
            bins[name] = found
    return bins


def _write_lsp_plugin(run_dir, lsp_bins):
    """Write a local Claude Code plugin with `lspServers` for the pinned servers."""
    plugin_dir = os.path.join(run_dir, "lsp-plugin")
    manifest_dir = os.path.join(plugin_dir, ".claude-plugin")
    os.makedirs(manifest_dir, exist_ok=True)
    server_env = {
        "HOME": os.path.join(run_dir, "lsp-home"),
        "XDG_CACHE_HOME": os.path.join(run_dir, "lsp-cache"),
        "GOPATH": os.path.join(run_dir, "gopath"),
        "GOMODCACHE": os.path.join(run_dir, "gomodcache"),
        "GOCACHE": os.path.join(run_dir, "gocache"),
    }
    os.makedirs(server_env["HOME"], exist_ok=True)
    os.makedirs(server_env["XDG_CACHE_HOME"], exist_ok=True)
    for k in ("RUSTUP_HOME", "CARGO_HOME", "RUSTUP_TOOLCHAIN"):
        if os.environ.get(k):
            server_env[k] = os.environ[k]
    servers = {}
    for key, server_name in (
        ("pyright", "pyright"),
        ("gopls", "gopls"),
        ("tsls", "tsls"),
        ("rust_analyzer", "rust-analyzer"),
    ):
        if not lsp_bins.get(key):
            raise ValueError(f"missing LSP server binary for {server_name}")
        command, args = LSP_SERVER_COMMANDS[server_name]
        servers[server_name] = {
            "command": command,
            "args": list(args),
            "extensionToLanguage": dict(LSP_EXTENSIONS[server_name]),
            "env": dict(server_env),
        }
    plugin = {
        "name": "spoor-bench-lsp",
        "version": "0.0.1",
        "description": "Local pinned LSP servers for the headless benchmark arm",
        "author": {"name": "spoor-bench"},
        "lspServers": servers,
    }
    with open(os.path.join(manifest_dir, "plugin.json"), "w", encoding="utf-8") as fh:
        json.dump(plugin, fh, indent=2)
    return plugin_dir


def _cleanup_processes_with_marker(marker):
    """Best-effort cleanup of child processes carrying `marker` in argv or env."""
    if not os.path.isdir("/proc") or not marker:
        return
    needle = os.fsencode(marker)
    me, parent = os.getpid(), os.getppid()
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid in (me, parent):
            continue
        hit = False
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                hit = needle in fh.read()
        except OSError:
            pass
        if not hit:
            try:
                with open(f"/proc/{pid}/environ", "rb") as fh:
                    hit = needle in fh.read()
            except OSError:
                pass
        if hit:
            try:
                os.kill(pid, signal.SIGTERM)
                found.append(pid)
            except OSError:
                pass
    if found:
        time.sleep(0.2)
        for pid in found:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def one_run(task, arm, n, args, pristine, spoor_version, codegraph_version=None, corpus_meta=None):
    tmp_root = getattr(args, "tmp", None)
    if tmp_root:
        os.makedirs(tmp_root, exist_ok=True)
    run_dir = tempfile.mkdtemp(prefix="explore-eval-", dir=tmp_root)
    repo = os.path.join(run_dir, "repo")
    env = agent_env(run_dir)
    base = os.path.join(args.out, f"{task['id']}.{arm}.{n}")
    effort = _normalize_effort(getattr(args, "effort", None))
    use_stream = not getattr(args, "no_stream_json", False)
    result = {
        "task": task["id"],
        "corpus": task["corpus"],
        "category": task["category"],
        "arm": arm,
        "n": n,
        "model": args.model,
        "effort": effort,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "spoor_version": spoor_version if arm in ("spoor", "spoor-prompt-context") else None,
        "codegraph_version": codegraph_version if arm == "codegraph" else None,
        "spoor_sha256": getattr(args, "spoor_sha256", None) if arm in ("spoor", "spoor-prompt-context") else None,
        "rival_version": getattr(args, "rival_versions", {}).get(arm) if arm in RIVAL_ARMS else None,
        "lsp_versions": getattr(args, "lsp_versions", None) if arm in ("lsp", "serena") else None,
        "session": getattr(args, "session", None),
        "task_sha256": task_sha256(task),
    }
    try:
        shutil.copytree(pristine, repo, symlinks=True)
        git(repo, "init", "-q")
        git(repo, "add", "-A", "-f")
        git(repo, "commit", "-q", "-m", "baseline")

        corpus_files, _ = scan_corpus(repo)
        cmd = [
            args.claude, "-p",
            "--model", args.model,
            "--output-format", "stream-json" if use_stream else "json",
            "--no-session-persistence",
            "--setting-sources", "project",
            "--strict-mcp-config",
            "--permission-mode", "acceptEdits",
            "--max-budget-usd", str(args.run_usd),
        ]
        if use_stream:
            cmd += ["--verbose"]
        if effort is not None:
            cmd += ["--effort", effort]

        allowed = ["Read", "Grep", "Glob", "Bash"]
        if arm == "stock":
            env = _block_clis_on_path(run_dir, env, ("spoor", "codegraph"))
        elif arm == "spoor":
            t_idx = time.monotonic()
            for step in (
                ["setup", "--agent", "claude", "--scope", "project", "--dir", repo, "--allow-tools"],
                ["index", repo],
            ):
                subprocess.run([args.spoor, *step], env=env, check=True, capture_output=True)
            result["index_seconds"] = round(time.monotonic() - t_idx, 2)
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(SPOOR_MCP_TOOLS)
            env = _block_clis_on_path(run_dir, env, ("codegraph",), allow_bins={"spoor": args.spoor})
        elif arm == "spoor-prompt-context":
            t_idx = time.monotonic()
            for step in (
                ["setup", "--agent", "claude", "--scope", "project", "--dir", repo, "--allow-tools", "--prompt-context"],
                ["index", repo],
                ["status", repo],  # prewarm the daemon, as SessionStart would in an interactive session
            ):
                subprocess.run([args.spoor, *step], env=env, check=True, capture_output=True)
            result["index_seconds"] = round(time.monotonic() - t_idx, 2)
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(SPOOR_MCP_TOOLS)
            env = _block_clis_on_path(run_dir, env, ("codegraph",), allow_bins={"spoor": args.spoor})
        elif arm == "codegraph":
            # Its telemetry switches go to its server (.mcp.json) and not to Claude
            # Code, where DO_NOT_TRACK changes the system prompt and the skills.
            result["index_seconds"] = _prepare_codegraph_repo(
                repo,
                env,
                args.codegraph,
                pristine,
                task["corpus"],
                corpus_meta or {},
                codegraph_version,
                getattr(args, "cache", None),
                use_cache=not getattr(args, "no_codegraph_cache", False),
            )
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(CODEGRAPH_MCP_TOOLS)
            # Block both CLIs on PATH just like CodeGraph's own harness so all
            # queries go through MCP (the MCP server runs via absolute path).
            env = _block_clis_on_path(run_dir, env, ("spoor", "codegraph"))
        elif arm == "cbm":
            result["index_seconds"] = _prepare_cbm_repo(
                repo, run_dir, env, args.cbm, task["corpus"]
            )
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(CBM_MCP_TOOLS)
            env = _block_clis_on_path(run_dir, env, ("spoor", "codegraph"))
        elif arm == "semble":
            result["index_seconds"] = _prepare_semble_repo(
                repo,
                run_dir,
                env,
                args.semble,
                getattr(args, "rivals_dir", None) or DEFAULT_RIVALS_DIR,
                task,
            )
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(SEMBLE_MCP_TOOLS)
            env = _block_clis_on_path(run_dir, env, ("spoor", "codegraph"))
        elif arm == "serena":
            lsp_bins = getattr(args, "lsp_bins", None) or {}
            rivals_dir = getattr(args, "rivals_dir", None) or DEFAULT_RIVALS_DIR
            env = _block_clis_on_path(
                run_dir,
                env,
                ("spoor", "codegraph"),
                allow_bins=_lsp_allow_bins(lsp_bins, rivals_dir),
            )
            index_seconds, index_status, index_note = _prepare_serena_repo(
                repo, run_dir, env, args.serena, task["corpus"]
            )
            result["index_seconds"] = index_seconds
            result["index_status"] = index_status
            if index_note:
                result["index_note"] = index_note
            cmd += ["--mcp-config", os.path.join(repo, ".mcp.json")]
            allowed += list(SERENA_MCP_TOOLS)
        elif arm == "lsp":
            lsp_bins = getattr(args, "lsp_bins", None) or {}
            rivals_dir = getattr(args, "rivals_dir", None) or DEFAULT_RIVALS_DIR
            env = _block_clis_on_path(
                run_dir,
                env,
                ("spoor", "codegraph"),
                allow_bins=_lsp_allow_bins(lsp_bins, rivals_dir),
            )
            plugin_dir = _write_lsp_plugin(run_dir, lsp_bins)
            cmd += ["--plugin-dir", plugin_dir]
            allowed.append(LSP_TOOL)
        else:
            raise ValueError(f"unknown arm: {arm}")
        cmd += ["--disallowedTools", *DISALLOWED_TOOLS, "--allowedTools", *allowed]

        started = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            cwd=repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(task["prompt"], timeout=args.timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            result["error"] = f"no answer in {args.timeout} s"
        result["seconds"] = round(time.monotonic() - started, 1)

        envelope, trace = _parse_claude_output(stdout)
        if not envelope:
            result.setdefault("error", (stderr or stdout).strip()[-400:] or f"exit code {proc.returncode}")
        if envelope.get("is_error"):
            result.setdefault("error", str(envelope.get("subtype") or "") + " " + str(envelope.get("result") or "")[:300])

        result["usd"] = envelope.get("total_cost_usd")
        result["turns"] = envelope.get("num_turns")
        result["denied"] = len(envelope.get("permission_denials") or [])
        result["denials"] = _denials(envelope)
        result["answer"] = envelope.get("result")
        result["usage"] = _normalize_usage(envelope.get("usage"))
        if trace is not None:
            result["client"] = _client_of(trace["init"], arm) if trace["init"] else None
            result["first_request_tokens"] = trace["first_request_tokens"]
            result["final_context_tokens"] = trace["final_context_tokens"]
            result["tool_calls"] = trace["tool_calls"]
            result["total_tool_calls"] = trace["total_tool_calls"]
            result["tool_result_chars"] = trace["tool_result_chars"]
            result["call_log"] = trace["call_log"]

        grade = grade_answer(task, result["answer"], corpus_files)
        if "error" in result:
            grade["verdict"] = "error"
        result["grade"] = grade
        result["verdict"] = grade["verdict"]

        tmp_json = base + ".json.tmp"
        with open(tmp_json, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1, ensure_ascii=False)
        os.replace(tmp_json, base + ".json")
        return result
    finally:
        if arm in ("spoor", "spoor-prompt-context"):
            subprocess.run([args.spoor, "daemon", "stop"], env=env, capture_output=True)
        elif arm == "codegraph":
            _stop_codegraph_daemon(repo)
        elif arm == "cbm":
            try:
                subprocess.run(
                    [args.cbm, "daemon", "stop"],
                    env=_cbm_env(run_dir, env),
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            _cleanup_processes_with_marker(run_dir)
        elif arm == "semble":
            _cleanup_processes_with_marker(run_dir)
        elif arm == "serena":
            shutil.rmtree(os.path.join(repo, ".serena"), ignore_errors=True)
            _cleanup_processes_with_marker(run_dir)
        elif arm == "lsp":
            _cleanup_processes_with_marker(run_dir)
        if args.keep:
            print(f"kept {run_dir}", file=sys.stderr)
        else:
            shutil.rmtree(run_dir, ignore_errors=True)


def _filter_tasks(manifest, task_ids=None, subset=None, categories=None, corpora=None):
    tasks = list(manifest["tasks"])
    if task_ids and subset:
        raise SystemExit("cannot pass both --task and --subset")
    if subset:
        subsets = manifest.get("subsets", {})
        if subset not in subsets:
            raise SystemExit(f"no such subset: {subset} (available: {', '.join(sorted(subsets)) or 'none'})")
        wanted = set(subsets[subset])
        tasks = [t for t in tasks if t["id"] in wanted]
    elif task_ids:
        unknown = set(task_ids) - {t["id"] for t in tasks}
        if unknown:
            raise SystemExit(f"no such task: {', '.join(sorted(unknown))}")
        wanted = set(task_ids)
        tasks = [t for t in tasks if t["id"] in wanted]
    if categories:
        wanted_cats = set(categories)
        tasks = [t for t in tasks if t["category"] in wanted_cats]
    if corpora:
        unknown = set(corpora) - set(manifest["corpora"])
        if unknown:
            raise SystemExit(f"no such corpus: {', '.join(sorted(unknown))}")
        wanted_corp = set(corpora)
        tasks = [t for t in tasks if t["corpus"] in wanted_corp]
    return tasks


def saved_runs(out):
    runs = []
    if not os.path.isdir(out):
        return runs
    for name in sorted(os.listdir(out)):
        if name.endswith(".json") and name != "summary.json":
            with open(os.path.join(out, name), encoding="utf-8") as fh:
                obj = json.load(fh)
            if isinstance(obj, dict) and "task" in obj and "arm" in obj:
                runs.append(obj)
    return runs


def _uncommitted(path):
    """True unless git holds exactly this content of `path` in HEAD."""
    out = subprocess.run(
        ["git", "-C", HERE, "status", "--porcelain", "--ignored", "--", path], capture_output=True, text=True
    )
    return out.returncode != 0 or bool(out.stdout.strip())


def _set_aside(out, task_id, arm, n):
    """Move a saved run that is about to be repeated to `superseded/`, never deleting it."""
    path = os.path.join(out, f"{task_id}.{arm}.{n}.json")
    if os.path.exists(path):
        aside = os.path.join(out, "superseded")
        os.makedirs(aside, exist_ok=True)
        taken = 1
        while os.path.exists(target := os.path.join(aside, f"{task_id}.{arm}.{n}.{taken}.json")):
            taken += 1
        os.replace(path, target)


def _unfinished(tasks, arms, n_runs, existing, whole_repetitions):
    """List the (task, arm, n) still to run.

    With `whole_repetitions`, a repetition that lacks any arm, or whose arms come
    from different sessions, starts again in every arm.
    """
    done = {(r["task"], r["arm"], r["n"]): r.get("session") for r in existing if r.get("verdict") != "error"}
    todo = []
    for n in range(1, n_runs + 1):
        for t in tasks:
            missing = [arm for arm in arms if (t["id"], arm, n) not in done]
            if whole_repetitions:
                sessions = {done.get((t["id"], arm, n)) for arm in arms}
                missing = list(arms) if missing or len(sessions) != 1 or None in sessions else []
            todo += [(t, arm, n) for arm in missing]
    return todo


def cmd_run(args):
    manifest = load_manifest(args.set)
    corpora = manifest["corpora"]
    held_out = args.set == "heldout"
    args.arm = args.arm or (list(HELDOUT_ARMS) if held_out else ["stock", "spoor"])
    if held_out:
        if set(args.arm) != set(HELDOUT_ARMS) or args.no_stream_json:
            raise SystemExit("--set heldout needs all three arms and stream-json: the gate compares them together")
        if _uncommitted(HELDOUT_PATH):
            raise SystemExit(f"commit {os.path.basename(HELDOUT_PATH)} before running any arm on it (ADR-0010)")
    tasks = _filter_tasks(manifest, args.task, args.subset, args.category, args.corpus)
    if not tasks:
        raise SystemExit("no tasks match the selected filters")

    above = instructions_above(args.tmp or tempfile.gettempdir())
    if above:
        raise SystemExit(
            f"Claude Code would load {', '.join(above)} in every run; "
            "pass --tmp with a directory that has none in it or above it"
        )
    check_tmp_space(args.tmp, args.jobs)
    args.claude = shutil.which(args.claude) or sys.exit(f"{args.claude}: not found")
    spoor_version = None
    if any(a in ("spoor", "spoor-prompt-context") for a in args.arm):
        args.spoor = os.path.abspath(shutil.which(args.spoor) or sys.exit(f"{args.spoor}: not found"))
        spoor_version = _probe_tool_version(args.spoor)
        with open(args.spoor, "rb") as fh:
            args.spoor_sha256 = hashlib.sha256(fh.read()).hexdigest()
    args.session = datetime.datetime.now(datetime.timezone.utc).isoformat()
    codegraph_version = None
    if "codegraph" in args.arm:
        args.codegraph = os.path.abspath(shutil.which(args.codegraph) or sys.exit(f"{args.codegraph}: not found"))
        codegraph_version = _probe_tool_version(args.codegraph)

    rivals_dir = os.path.abspath(getattr(args, "rivals_dir", None) or DEFAULT_RIVALS_DIR)
    args.rivals_dir = rivals_dir
    args.rival_versions = {}

    def need_rival(arm, attr, rel, name, flag):
        found = _find_executable(
            getattr(args, attr, None),
            [os.path.join(rivals_dir, rel)],
            name,
        )
        if not found:
            raise SystemExit(f"{name}: not found; pass {flag} or provision {os.path.join(rivals_dir, rel)}")
        setattr(args, attr, found)
        args.rival_versions[arm] = _probe_tool_version(found)

    if "cbm" in args.arm:
        need_rival("cbm", "cbm", os.path.join("cbm", "codebase-memory-mcp"), "codebase-memory-mcp", "--cbm")
    if "semble" in args.arm:
        need_rival("semble", "semble", os.path.join("venv-semble", "bin", "semble"), "semble", "--semble")
    if "serena" in args.arm:
        need_rival("serena", "serena", os.path.join("venv-serena", "bin", "serena"), "serena", "--serena")
    if any(a in ("lsp", "serena") for a in args.arm):
        args.lsp_bins = _resolve_lsp_bins(rivals_dir)
        missing = [k for k, v in args.lsp_bins.items() if not v]
        if missing:
            raise SystemExit(
                f"missing pinned LSP server binaries in {rivals_dir}: {', '.join(missing)}"
            )
        args.lsp_versions = _probe_lsp_versions(args.lsp_bins)

    args.out = os.path.abspath(args.out)
    os.makedirs(args.out, exist_ok=True)
    existing = saved_runs(args.out)
    effort = _normalize_effort(args.effort)
    other_models = {r.get("model") for r in existing} - {args.model}
    if other_models:
        raise SystemExit(f"{args.out} holds runs of model {', '.join(sorted(str(m) for m in other_models))}; use another --out")
    other_efforts = {_normalize_effort(r.get("effort")) for r in existing} - {effort}
    if other_efforts:
        raise SystemExit(
            f"{args.out} holds runs with effort {', '.join(sorted(str(e) for e in other_efforts))}; "
            f"current effort is {effort!r}; use another --out"
        )

    drift = context_drift(existing)
    if drift:
        raise SystemExit(f"{args.out} holds runs that started from different contexts: {'; '.join(drift)}")

    todo = _unfinished(tasks, args.arm, args.runs, existing, whole_repetitions=held_out)
    pristine = {name: fetch(name, corpora[name], args.cache) for name in sorted({t["corpus"] for t, _, _ in todo})}
    eff_label = effort or "default"
    print(
        f"{len(todo)} runs to do with {args.model} (effort {eff_label}), "
        f"at most ${args.max_usd:g} total and ${args.run_usd:g} each"
    )

    lock, money = threading.Condition(), {"spent": 0.0, "held": 0.0}
    seen = list(existing)

    def job(item):
        def over(held):
            return money["spent"] + held + args.run_usd > args.max_usd + 1e-9

        with lock:
            # What the running ones hold may come back: they rarely cost that much.
            while not drift and not over(0.0) and over(money["held"]):
                lock.wait()
            if drift or over(0.0):
                return item, None
            money["held"] += args.run_usd
        r = None
        try:
            if held_out:
                _set_aside(args.out, item[0]["id"], item[1], item[2])
            cname = item[0]["corpus"]
            r = one_run(
                *item,
                args,
                pristine[cname],
                spoor_version,
                codegraph_version=codegraph_version,
                corpus_meta=corpora[cname],
            )
            with lock:
                seen.append(r)
                drift[:] = context_drift(seen)
            return item, r
        finally:
            with lock:
                money["held"] -= args.run_usd
                money["spent"] += r["usd"] if r and r.get("usd") is not None else args.run_usd
                lock.notify_all()

    skipped = failed = 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for future in concurrent.futures.as_completed([pool.submit(job, i) for i in todo]):
            try:
                (task, arm, n), r = future.result()
            except (subprocess.CalledProcessError, OSError) as exc:
                failed += 1
                print(f"run failed: {exc} {getattr(exc, 'stderr', None) or ''}", file=sys.stderr)
                continue
            if r is None:
                skipped += 1
                continue
            g = r["grade"]
            ctx_part = f" ctx={r['final_context_tokens']:,}" if r.get("final_context_tokens") else ""
            if r.get("first_request_tokens"):
                ctx_part = f" first={r['first_request_tokens']:,}{ctx_part}"
            refused = ", ".join(d["tool"] for d in r.get("denials") or [])
            detail = r.get("error") or (
                f"score={g['score']:.2f} json={int(g['parsed_json'])} "
                f"turns={r.get('turns')} denied={r.get('denied', 0)}{f' ({refused})' if refused else ''}{ctx_part}"
            )
            print(f"{r['verdict']:5} {task['id']}.{arm}.{n}  ${r.get('usd') or 0:.2f}  {r.get('seconds', 0):.0f}s  {detail}", flush=True)
    if drift:
        print(f"\nSTOPPED, {skipped} runs not started: the context changed. " + "; ".join(drift))
    elif skipped:
        print(f"\n{skipped} runs not started: they could pass --max-usd {args.max_usd:g}. Run again to continue.")
    print(f"\nspent about ${money['spent']:.2f}\n")
    cmd_report(args)
    return 1 if failed or drift else 0


# ---- report ----------------------------------------------------------------

def wilson(p, n, z=1.96):
    if not n:
        return 0.0, 1.0
    mid = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    denom = 1 + z * z / n
    return max(0.0, (mid - half) / denom), min(1.0, (mid + half) / denom)


def accuracy_share(runs):
    """Per-task averaged pass rate with Wilson 95% confidence interval."""
    by_task = collections.defaultdict(list)
    for r in runs:
        by_task[r["task"]].append(r.get("verdict") == "pass")
    n = len(by_task)
    p = sum(sum(v) / len(v) for v in by_task.values()) / n if n else 0.0
    lo, hi = wilson(p, n)
    return {"rate": p, "ci_low": lo, "ci_high": hi, "tasks": n}


def _per_task_mean(runs, key):
    by_task = collections.defaultdict(list)
    for r in runs:
        val = r.get(key)
        if val is not None:
            by_task[r["task"]].append(float(val))
    return {t: sum(v) / len(v) for t, v in by_task.items()}


def _per_task_usage(runs):
    by_task = collections.defaultdict(list)
    for r in runs:
        norm = _normalize_usage(r.get("usage"))
        if norm is not None:
            by_task[r["task"]].append(norm)
    return {
        t: {k: sum(x[k] for x in vals) / len(vals) for k in USAGE_KEYS}
        for t, vals in by_task.items()
    }


def _pct_delta(stock_val, spoor_val):
    if not stock_val:
        return None
    return (spoor_val - stock_val) / stock_val * 100.0


def _fmt_pct(pct):
    return f"{pct:+.1f}%" if pct is not None else "n/a"


def _build_pair_comparison(runs, base_arm, target_arm, task_cat, task_corp, expected_tasks=None):
    """Build paired comparison dict from `base_arm` -> `target_arm`."""
    b_done = [r for r in runs if r["arm"] == base_arm and r.get("verdict") in ("pass", "fail")]
    t_done = [r for r in runs if r["arm"] == target_arm and r.get("verdict") in ("pass", "fail")]
    common = sorted({r["task"] for r in b_done} & {r["task"] for r in t_done})
    if not common:
        return None
    cset = set(common)
    br = [r for r in b_done if r["task"] in cset]
    tr = [r for r in t_done if r["task"] in cset]
    b_acc = accuracy_share(br)
    t_acc = accuracy_share(tr)

    b_pass_t = _per_task_mean([{"task": r["task"], "v": 1.0 if r["verdict"] == "pass" else 0.0} for r in br], "v")
    t_pass_t = _per_task_mean([{"task": r["task"], "v": 1.0 if r["verdict"] == "pass" else 0.0} for r in tr], "v")
    differ = [t for t in common if (b_pass_t[t] >= 0.5) != (t_pass_t[t] >= 0.5)]

    paired_metrics = {}
    for key in ("usd", "turns", "seconds", "final_context_tokens", "total_tool_calls"):
        bm, tm = _per_task_mean(br, key), _per_task_mean(tr, key)
        both = [t for t in common if t in bm and t in tm]
        if both:
            bv = [bm[t] for t in both]
            tv = [tm[t] for t in both]
            bt, tt = sum(bv), sum(tv)
            bmed, tmed = statistics.median(bv), statistics.median(tv)
            entry = {
                "tasks": len(both),
                "base_total": bt,
                "target_total": tt,
                "total_pct_delta": _pct_delta(bt, tt),
                "base_median": bmed,
                "target_median": tmed,
                "median_pct_delta": _pct_delta(bmed, tmed),
            }
            if base_arm == "stock" and target_arm == "spoor":
                entry["stock_total"] = bt
                entry["spoor_total"] = tt
                entry["stock_median"] = bmed
                entry["spoor_median"] = tmed
            paired_metrics[key] = entry

    bu, tu = _per_task_usage(br), _per_task_usage(tr)
    uboth = [t for t in common if t in bu and t in tu]
    paired_tokens = {}
    if uboth:
        for k in USAGE_KEYS:
            bv = [bu[t][k] for t in uboth]
            tv = [tu[t][k] for t in uboth]
            bt, tt = sum(bv), sum(tv)
            bmed, tmed = statistics.median(bv), statistics.median(tv)
            entry = {
                "tasks": len(uboth),
                "base_total": bt,
                "target_total": tt,
                "total_pct_delta": _pct_delta(bt, tt),
                "base_median": bmed,
                "target_median": tmed,
                "median_pct_delta": _pct_delta(bmed, tmed),
            }
            if base_arm == "stock" and target_arm == "spoor":
                entry["stock_total"] = bt
                entry["spoor_total"] = tt
                entry["stock_median"] = bmed
                entry["spoor_median"] = tmed
            paired_tokens[k] = entry

    b_den = sum(int(r.get("denied") or 0) for r in br)
    t_den = sum(int(r.get("denied") or 0) for r in tr)

    breakdown = []
    b_usd, t_usd = _per_task_mean(br, "usd"), _per_task_mean(tr, "usd")
    b_turns, t_turns = _per_task_mean(br, "turns"), _per_task_mean(tr, "turns")
    b_secs, t_secs = _per_task_mean(br, "seconds"), _per_task_mean(tr, "seconds")
    b_ctx, t_ctx = _per_task_mean(br, "final_context_tokens"), _per_task_mean(tr, "final_context_tokens")
    for t in common:
        t_br = [r for r in br if r["task"] == t]
        usd_d = _pct_delta(b_usd[t], t_usd[t]) if t in b_usd and t in t_usd else None
        turns_d = _pct_delta(b_turns[t], t_turns[t]) if t in b_turns and t in t_turns else None
        row = {
            "task": t,
            "corpus": task_corp(t_br[0]),
            "category": task_cat(t_br[0]),
            "base_verdict": "pass" if b_pass_t[t] >= 0.5 else "fail",
            "target_verdict": "pass" if t_pass_t[t] >= 0.5 else "fail",
            "base_usd": b_usd.get(t),
            "target_usd": t_usd.get(t),
            "usd_pct_delta": usd_d,
            "base_turns": b_turns.get(t),
            "target_turns": t_turns.get(t),
            "turns_pct_delta": turns_d,
            "base_seconds": b_secs.get(t),
            "target_seconds": t_secs.get(t),
            "base_final_context_tokens": b_ctx.get(t),
            "target_final_context_tokens": t_ctx.get(t),
        }
        if base_arm == "stock" and target_arm == "spoor":
            row["stock_verdict"] = row["base_verdict"]
            row["spoor_verdict"] = row["target_verdict"]
            row["stock_usd"] = row["base_usd"]
            row["spoor_usd"] = row["target_usd"]
            row["stock_turns"] = row["base_turns"]
            row["spoor_turns"] = row["target_turns"]
            row["stock_seconds"] = row["base_seconds"]
            row["spoor_seconds"] = row["target_seconds"]
        breakdown.append(row)

    acc_ok = t_acc["rate"] + 1e-12 >= b_acc["rate"]
    usd_med_d = paired_metrics.get("usd", {}).get("median_pct_delta")
    turns_med_d = paired_metrics.get("turns", {}).get("median_pct_delta")
    usd_ok = usd_med_d is not None and usd_med_d <= ADR0009_SAVINGS_BAR_PCT + 1e-12
    turns_ok = turns_med_d is not None and turns_med_d <= ADR0009_SAVINGS_BAR_PCT + 1e-12
    if usd_med_d is None and turns_med_d is None:
        bar_status = "no_verdict"
    elif acc_ok and (usd_ok or turns_ok):
        bar_status = "pass"
    else:
        bar_status = "fail"

    comp = {
        "base_arm": base_arm,
        "target_arm": target_arm,
        "tasks": len(common),
        "expected_tasks": expected_tasks,
        "base_accuracy": b_acc,
        "target_accuracy": t_acc,
        "accuracy_delta_pp": (t_acc["rate"] - b_acc["rate"]) * 100.0,
        "differing_tasks": differ,
        "metrics": paired_metrics,
        "usage_tasks": len(uboth),
        "missing_usage_tasks": len(common) - len(uboth),
        "tokens": paired_tokens,
        "permission_denials": {base_arm: b_den, target_arm: t_den},
        "breakdown": breakdown,
    }
    if base_arm == "stock" and target_arm == "spoor":
        comp["stock_accuracy"] = b_acc
        comp["spoor_accuracy"] = t_acc
        comp["adr0009_bar"] = {
            "status": bar_status,
            "accuracy_parity_or_better": acc_ok,
            "median_usd_delta_pct": usd_med_d,
            "median_turns_delta_pct": turns_med_d,
            "meets_usd_bar": usd_ok,
            "meets_turns_bar": turns_ok,
            "threshold_pct": ADR0009_SAVINGS_BAR_PCT,
        }
    return comp


def adr0010_gate(runs, tasks, task_set):
    """Work out the amended Phase 1 gate of ADR-0010.

    A comparison is the geometric mean, over the tasks, of the ratio between the
    medians of a task's runs in the two arms. Accuracy counts all runs.
    `status` is `pass`, `fail` or `decision` only for a run that meets the ADR's
    conditions; otherwise `not_eligible` (tasks used to tune spoor) or
    `no_verdict`, with the reasons in `problems`. `decision` means that the only
    miss is turns against codegraph, which the maintainer decides on. The checks
    are worked out whenever there is data.
    """
    by_id = {t["id"]: t for t in tasks}
    mine = [r for r in runs if r["task"] in by_id and r.get("arm") in HELDOUT_ARMS]
    done = [r for r in mine if r.get("verdict") in ("pass", "fail")]
    cells = collections.defaultdict(dict)
    for r in done:
        cells[r["task"], r["arm"]][r.get("n", 1)] = r

    problems = []
    per_cat = collections.Counter(t["category"] for t in tasks)
    short = [c for c in CATEGORIES if per_cat[c] < ADR0010_MIN_TASKS]
    if short:
        problems.append(f"fewer than {ADR0010_MIN_TASKS} tasks in {', '.join(short)}")
    few, uneven, split, stale = [], [], [], []
    for tid, task in by_id.items():
        numbers = [set(cells[tid, arm]) for arm in HELDOUT_ARMS]
        if min(map(len, numbers)) < ADR0010_MIN_RUNS:
            few.append(tid)
        if len(set(map(frozenset, numbers))) != 1:
            uneven.append(tid)
        for n in set.intersection(*numbers):
            sessions = {cells[tid, arm][n].get("session") for arm in HELDOUT_ARMS}
            if len(sessions) != 1 or None in sessions:
                split.append(tid)
        if any(r.get("task_sha256") != task_sha256(task) for arm in HELDOUT_ARMS for r in cells[tid, arm].values()):
            stale.append(tid)
    for found, reason in (
        (few, f"fewer than {ADR0010_MIN_RUNS} finished runs in some arm"),
        (uneven, "arms with different repetitions"),
        (split, "arms of one repetition not run in the same session"),
        (stale, "not run on the task as it is now"),
    ):
        if found:
            problems.append(f"{reason}: {len(set(found))} of {len(by_id)} tasks")
    builds = {r.get("spoor_sha256") for r in done if r["arm"] == "spoor"}
    if len(builds) != 1 or None in builds:
        problems.append("not one known spoor build")
    unmeasured = sum(
        1 for r in done
        if any(r.get(k) is None for k in ("usd", "turns", "first_request_tokens", "final_context_tokens", "client"))
        or r.get("call_log") is None
    )
    if unmeasured:
        problems.append(f"{unmeasured} runs without cost, turns, first request, final context or trace")
    problems += context_drift(done)

    def change(base, key, category=None):
        """Percent change from `base` to spoor: the geometric mean of the ratios per task."""
        logs = []
        for tid, task in by_id.items():
            if category in (None, task["category"]):
                sides = [[float(r[key]) for r in cells[tid, arm].values() if r.get(key)] for arm in (base, "spoor")]
                if all(sides):
                    theirs, ours = map(statistics.median, sides)
                    logs.append(math.log(ours / theirs))
        return (math.exp(sum(logs) / len(logs)) - 1) * 100.0 if logs else None

    checks = []

    def check(scope, what, ok, value, limit):
        checks.append({"scope": scope, "check": what, "ok": ok, "value": value, "limit": limit})

    def relative(scope, base, key, label, limit, category=None, strict=False):
        pct = change(base, key, category)
        ok = pct is not None and (pct < -1e-9 if strict else pct <= limit + 1e-9)
        limit_text = "lower" if strict else f"at most {limit:+.0f}%"
        check(scope, f"{label} vs {base}", ok, _fmt_pct(pct), limit_text)

    verdicts = {arm: [r["verdict"] == "pass" for r in done if r["arm"] == arm] for arm in HELDOUT_ARMS}
    share = {arm: sum(v) / len(v) if v else None for arm, v in verdicts.items()}
    for base in ("stock", "codegraph"):
        known = share["spoor"] is not None and share[base] is not None
        text = {a: f"{sum(verdicts[a])}/{len(verdicts[a])}" for a in ("spoor", base)}
        check("all tasks", f"accuracy vs {base}", known and share["spoor"] + 1e-12 >= share[base],
              text["spoor"], f"at least {text[base]}")
    for category in CATEGORIES:
        relative(category, "stock", "turns", "turns", ADR0010_TURNS_PCT[category], category)
        relative(category, "stock", "usd", "USD", ADR0010_STOCK_USD_PCT, category)
    relative("all tasks", "codegraph", "usd", "USD", ADR0010_CODEGRAPH_USD_PCT)
    relative("all tasks", "codegraph", "turns", "turns", 0.0)
    relative("all tasks", "codegraph", "final_context_tokens", "final context", None, strict=True)
    searches = sum(
        1 for r in mine
        if any(c.get("tool") == "ToolSearch" and c.get("turn") == 1 for c in r.get("call_log") or [])
    )
    check("all runs", "ToolSearch on turn 1", searches == 0, str(searches), "0")
    denied = sum(int(r.get("denied") or 0) for r in mine)
    check("all runs", "permission denials", denied == 0, str(denied), "0")

    if task_set != "heldout":
        status, problems = "not_eligible", ["these tasks were used to tune spoor"]
    elif problems:
        status = "no_verdict"
    else:
        missed = [c["check"] for c in checks if not c["ok"]]
        status = "pass" if not missed else "decision" if missed == [ADR0010_DECISION_CHECK] else "fail"
    return {"status": status, "task_set": task_set, "problems": problems, "checks": checks}


def _format_gate(gate):
    title = {
        "pass": "PASS",
        "fail": "FAIL",
        "decision": "MAINTAINER DECISION (only turns vs codegraph missed)",
        "no_verdict": "NO VERDICT",
        "not_eligible": "NOT ELIGIBLE (regression check only)",
    }[gate["status"]]
    lines = [f"\n== ADR-0010 Phase 1 gate: {title}", "   (changes are geometric means over tasks of the ratio of medians)"]
    lines += [f"   not a gate run: {p}" for p in gate["problems"]]
    for c in gate["checks"]:
        mark = "ok  " if c["ok"] else "MISS"
        lines.append(f"   {mark} {c['scope']:14} {c['check']:34} {c['value']:>8}  ({c['limit']})")
    return lines


def build_report(runs, tasks_meta=None, expected_tasks=None):
    """Compute structured report dict for per-arm metrics and pairwise comparisons."""
    meta = {t["id"]: t for t in (tasks_meta or [])}

    def task_cat(r):
        return r.get("category") or meta.get(r["task"], {}).get("category", "unknown")

    def task_corp(r):
        return r.get("corpus") or meta.get(r["task"], {}).get("corpus", "unknown")

    arms_out = {}
    for arm in sorted({r["arm"] for r in runs}):
        mine = [r for r in runs if r["arm"] == arm]
        done = [r for r in mine if r.get("verdict") in ("pass", "fail")]
        counts = collections.Counter(r.get("verdict", "error") for r in mine)
        by_cat = {}
        for cat in sorted({task_cat(r) for r in done}):
            by_cat[cat] = accuracy_share([r for r in done if task_cat(r) == cat])
        by_corp = {}
        for corp in sorted({task_corp(r) for r in done}):
            by_corp[corp] = accuracy_share([r for r in done if task_corp(r) == corp])

        metrics = {}
        for key in ("usd", "turns", "seconds", "first_request_tokens", "final_context_tokens", "total_tool_calls"):
            vals = [float(r[key]) for r in done if r.get(key) is not None]
            metrics[key] = {
                "count": len(vals),
                "total": sum(vals) if vals else None,
                "median": statistics.median(vals) if vals else None,
            }

        usage_runs = [_normalize_usage(r.get("usage")) for r in done]
        usage_runs = [u for u in usage_runs if u is not None]
        tokens = {}
        for k in USAGE_KEYS:
            vals = [float(u[k]) for u in usage_runs]
            tokens[k] = {
                "count": len(vals),
                "total": sum(vals) if vals else None,
                "median": statistics.median(vals) if vals else None,
            }

        denials = sum(int(r.get("denied") or 0) for r in mine)
        arms_out[arm] = {
            "runs": len(mine),
            "models": sorted({str(r.get("model")) for r in mine}),
            "efforts": sorted({str(_normalize_effort(r.get("effort")) or "default") for r in mine}),
            "verdicts": {v: counts[v] for v in ("pass", "fail", "error") if counts[v]},
            "accuracy": accuracy_share(done),
            "by_category": by_cat,
            "by_corpus": by_corp,
            "metrics": metrics,
            "tokens": tokens,
            "usage_runs": len(usage_runs),
            "missing_usage_runs": len(done) - len(usage_runs),
            "permission_denials": denials,
            # Runs saved before the calls were recorded have only their count.
            "denied_calls": [
                {"run": f"{r['task']}.{arm}.{r.get('n', 1)}", "tool": d["tool"], "args": d["args"]}
                for r in mine if r.get("denied")
                for d in r.get("denials") or [{"tool": "tool not recorded", "args": ""}]
            ],
        }

    comparisons = {}
    pair_specs = [
        ("stock", "spoor"),
        ("stock", "codegraph"),
        ("codegraph", "spoor"),
        ("spoor", "spoor-prompt-context"),
    ]
    for rival in RIVAL_ARMS:
        pair_specs.append((rival, "spoor"))
    for base_arm, target_arm in pair_specs:
        comp = _build_pair_comparison(runs, base_arm, target_arm, task_cat, task_corp, expected_tasks)
        if comp is not None:
            comparisons[f"{base_arm}_vs_{target_arm}".replace("-", "_")] = comp

    paired = comparisons.get("stock_vs_spoor")
    return {"arms": arms_out, "paired": paired, "comparisons": comparisons}


def _format_pair_section(comp):
    lines = []
    b_arm = comp["base_arm"]
    t_arm = comp["target_arm"]
    lines.append(f"\n== paired: {b_arm} vs {t_arm} ({comp['tasks']} common tasks)")
    ba, ta = comp["base_accuracy"], comp["target_accuracy"]
    diff_note = f"  (differ: {', '.join(comp['differing_tasks'])})" if comp["differing_tasks"] else ""
    lines.append(
        f"   {'accuracy':20} {b_arm} {ba['rate']:.1%} -> {t_arm} {ta['rate']:.1%} "
        f"({comp['accuracy_delta_pp']:+.1f} pp){diff_note}"
    )
    for key, label, fmt in (
        ("usd", "cost (usd)", "${:.2f}"),
        ("turns", "turns", "{:.1f}"),
        ("seconds", "time (s)", "{:.1f}"),
        ("final_context_tokens", "final ctx (tok)", "{:,.0f}"),
        ("total_tool_calls", "tool calls", "{:.1f}"),
    ):
        m = comp["metrics"].get(key)
        if not m:
            continue
        lines.append(
            f"   {label:20} total {fmt.format(m['base_total'])} -> {fmt.format(m['target_total'])} "
            f"({_fmt_pct(m['total_pct_delta'])})  "
            f"median {fmt.format(m['base_median'])} -> {fmt.format(m['target_median'])} "
            f"({_fmt_pct(m['median_pct_delta'])})"
        )
    den = comp["permission_denials"]
    den_warn = f"  WARNING: {t_arm} had permission denials!" if den[t_arm] > 0 else (
        f"  WARNING: {b_arm} had permission denials!" if den[b_arm] > 0 else ""
    )
    lines.append(f"   {'permission denials':20} {b_arm} {den[b_arm]}  {t_arm} {den[t_arm]}{den_warn}")
    if comp["tokens"]:
        parts = []
        for k, short in (
            ("input_tokens", "in"),
            ("output_tokens", "out"),
            ("cache_read_input_tokens", "cache_read"),
            ("cache_creation_input_tokens", "cache_create"),
        ):
            tk = comp["tokens"][k]
            parts.append(
                f"{short} {tk['base_total']:,.0f}->{tk['target_total']:,.0f} "
                f"(med {tk['base_median']:,.0f}->{tk['target_median']:,.0f}, {_fmt_pct(tk['median_pct_delta'])})"
            )
        lines.append(f"   tokens ({comp['usage_tasks']} tasks):    " + "  ".join(parts))
    if comp["missing_usage_tasks"]:
        lines.append(
            f"   note: {comp['missing_usage_tasks']} paired task(s) missing usage on one or both arms; "
            "excluded from token totals/medians"
        )

    lines.append("\n   per-task breakdown:")
    lines.append(
        f"   {'task':34} {'cat':14} {b_arm:18} {t_arm:18} {'usd%':>7} {'turns%':>7}"
    )
    for row in comp["breakdown"]:
        b_u = f"${row['base_usd']:.2f}" if row["base_usd"] is not None else "n/a"
        t_u = f"${row['target_usd']:.2f}" if row["target_usd"] is not None else "n/a"
        b_t = f"{row['base_turns']:.0f}t" if row["base_turns"] is not None else "n/a"
        t_t = f"{row['target_turns']:.0f}t" if row["target_turns"] is not None else "n/a"
        b_cell = f"{row['base_verdict']} {b_u}/{b_t}"
        t_cell = f"{row['target_verdict']} {t_u}/{t_t}"
        lines.append(
            f"   {row['task']:34} {row['category']:14} {b_cell:18} {t_cell:18} "
            f"{_fmt_pct(row['usd_pct_delta']):>7} {_fmt_pct(row['turns_pct_delta']):>7}"
        )

    if "adr0009_bar" in comp:
        bar = comp["adr0009_bar"]
        exp = comp.get("expected_tasks")
        cov = f" (provisional: {comp['tasks']}/{exp} tasks)" if exp and comp["tasks"] < exp else ""
        if bar["status"] == "no_verdict":
            lines.append(f"\n   ADR-0009 bar: NO VERDICT (missing paired cost/turns){cov}")
        elif bar["status"] == "pass":
            lines.append(
                f"\n   ADR-0009 bar: PASS{cov} "
                f"(acc parity/better, median usd {_fmt_pct(bar['median_usd_delta_pct'])}, "
                f"median turns {_fmt_pct(bar['median_turns_delta_pct'])}; target <= {bar['threshold_pct']:.0f}%)"
            )
        else:
            lines.append(
                f"\n   ADR-0009 bar: FAIL{cov} "
                f"(acc parity/better={bar['accuracy_parity_or_better']}, "
                f"median usd {_fmt_pct(bar['median_usd_delta_pct'])}, "
                f"median turns {_fmt_pct(bar['median_turns_delta_pct'])}; target <= {bar['threshold_pct']:.0f}%)"
            )
    return lines


def format_report(report):
    lines = []
    for arm, data in report["arms"].items():
        lines.append(
            f"== {arm}: {data['runs']} runs, model {', '.join(data['models'])}, "
            f"effort {', '.join(data['efforts'])}"
        )
        v_str = ", ".join(f"{data['verdicts'][v]} {v}" for v in ("pass", "fail", "error") if v in data["verdicts"])
        if v_str:
            lines.append(f"   {v_str}")
        acc = data["accuracy"]
        if acc["tasks"]:
            lines.append(
                f"   {'accuracy (overall)':28} {acc['rate']:6.1%} of {acc['tasks']:2d} tasks  "
                f"(95%: {acc['ci_low']:.0%} to {acc['ci_high']:.0%})"
            )
            for cat, cacc in data["by_category"].items():
                lines.append(
                    f"   {'  category: ' + cat:28} {cacc['rate']:6.1%} of {cacc['tasks']:2d} tasks  "
                    f"(95%: {cacc['ci_low']:.0%} to {cacc['ci_high']:.0%})"
                )
            for corp, cacc in data["by_corpus"].items():
                lines.append(
                    f"   {'  corpus: ' + corp:28} {cacc['rate']:6.1%} of {cacc['tasks']:2d} tasks  "
                    f"(95%: {cacc['ci_low']:.0%} to {cacc['ci_high']:.0%})"
                )
            for key, label, fmt in (
                ("usd", "cost (usd)", "${:.2f}"),
                ("turns", "turns", "{:.1f}"),
                ("seconds", "time (s)", "{:.1f}"),
                ("first_request_tokens", "first request (tok)", "{:,.0f}"),
                ("final_context_tokens", "final ctx (tok)", "{:,.0f}"),
                ("total_tool_calls", "tool calls", "{:.1f}"),
            ):
                m = data["metrics"].get(key)
                if m and m["count"]:
                    lines.append(
                        f"   {label:28} total {fmt.format(m['total'])}  median {fmt.format(m['median'])}"
                    )
            if data["usage_runs"]:
                t = data["tokens"]
                lines.append(
                    f"   tokens ({data['usage_runs']} runs)"
                    + f"           in {t['input_tokens']['total']:,.0f} (med {t['input_tokens']['median']:,.0f})  "
                    + f"out {t['output_tokens']['total']:,.0f} (med {t['output_tokens']['median']:,.0f})  "
                    + f"cache_read {t['cache_read_input_tokens']['total']:,.0f}  "
                    + f"cache_create {t['cache_creation_input_tokens']['total']:,.0f}"
                )
            if data["missing_usage_runs"]:
                lines.append(f"   note: {data['missing_usage_runs']} finished run(s) missing usage tokens")
            den_warn = "  WARNING: permission denials!" if data["permission_denials"] > 0 else ""
            lines.append(f"   {'permission denials':28} {data['permission_denials']}{den_warn}")
            for d in data["denied_calls"]:
                lines.append(f"     {d['run']}: {d['tool']} {d['args']}".rstrip())

    comps = report.get("comparisons") or {}
    if comps:
        for key in (
            "stock_vs_spoor",
            "stock_vs_codegraph",
            "codegraph_vs_spoor",
            "spoor_vs_spoor_prompt_context",
            "cbm_vs_spoor",
            "semble_vs_spoor",
            "serena_vs_spoor",
            "lsp_vs_spoor",
        ):
            if key in comps:
                lines.extend(_format_pair_section(comps[key]))
    elif report.get("paired"):
        lines.extend(_format_pair_section(report["paired"]))
    if report.get("adr0010_gate"):
        lines.extend(_format_gate(report["adr0010_gate"]))
    return "\n".join(lines)


def cmd_report(args):
    runs = saved_runs(args.out)
    if not runs:
        print(f"no runs in {args.out}")
        return 1
    manifest = load_manifest(args.set)
    selected = _filter_tasks(
        manifest,
        getattr(args, "task", None),
        getattr(args, "subset", None),
        getattr(args, "category", None),
        getattr(args, "corpus", None),
    )
    selected_ids = {t["id"] for t in selected}
    runs = [r for r in runs if r["task"] in selected_ids]
    if not runs:
        print(f"no runs matching filters in {args.out}")
        return 1
    report = build_report(runs, tasks_meta=manifest["tasks"], expected_tasks=len(selected_ids))
    # The gate is about the whole set, so a filtered report leaves it out.
    if len(selected_ids) == len(manifest["tasks"]) and {r["arm"] for r in runs} >= set(HELDOUT_ARMS):
        report["adr0010_gate"] = adr0010_gate(runs, manifest["tasks"], args.set)
    print(format_report(report))
    superseded = saved_runs(os.path.join(args.out, "superseded"))
    if superseded:
        cost = sum(r.get("usd") or 0 for r in superseded)
        print(f"\n{len(superseded)} runs were repeated and do not count (${cost:.2f}); they are in superseded/")
    json_out = getattr(args, "json", None)
    if json_out:
        out_path = os.path.abspath(json_out)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, out_path)
    return 0


# ---- check & built-in self-tests -------------------------------------------

def _synthetic_complete_json(task):
    obj = {
        "files": list(task["required_files"]),
        "symbols": list(task["required_symbols"]),
    }
    if task.get("required_hops"):
        obj["call_path"] = list(task["required_hops"])
    if task.get("required_facts"):
        obj["facts"] = [_fact_spec(f)[0] if not _fact_spec(f)[1] else _fact_spec(f)[2] for f in task["required_facts"]]
    return "Summary follows.\n\n```json\n" + json.dumps(obj, indent=2) + "\n```"


def _synthetic_complete_prose(task):
    lines = ["I traced the relevant code:"]
    lines.append("Files: " + ", ".join(task["required_files"]))
    lines.append("Symbols: " + ", ".join(task["required_symbols"]))
    if task.get("required_hops"):
        lines.append("Call path: " + " -> ".join(task["required_hops"]))
    if task.get("required_facts"):
        lines.append("Findings: " + "; ".join(_fact_spec(f)[2] for f in task["required_facts"]))
    return "\n".join(lines)


def _test_adr0010_gate(expect):
    """A run that meets every limit exactly passes; each broken limit or condition does not."""
    tasks = [{"id": f"{c}-{i}", "category": c} for c in CATEGORIES for i in range(5)]
    ours = {"call_path": (7, 1.05), "impact": (7, 1.05), "comprehension": (10, 1.05), "debugging": (10, 1.05)}

    def make(change=None):
        runs = []
        for t in tasks:
            for arm in HELDOUT_ARMS:
                for n in (1, 2, 3):
                    turns, usd = ours[t["category"]] if arm == "spoor" else (10, 1.0 if arm == "stock" else 1.05 / 0.9)
                    r = {"task": t["id"], "category": t["category"], "arm": arm, "n": n, "verdict": "pass",
                         "usd": usd, "turns": turns, "denied": 0, "session": f"s{n}", "task_sha256": task_sha256(t),
                         "spoor_sha256": "b" if arm == "spoor" else None, "call_log": [{"turn": 1, "tool": "Read"}],
                         "first_request_tokens": 600 if arm == "spoor" else 500, "client": {"version": "1"},
                         "final_context_tokens": 999 if arm == "spoor" else 1000}
                    if change:
                        change(r)
                    runs.append(r)
        return runs

    def one(r, task="impact-0", arm="spoor", n=1):
        return (r["task"], r["arm"], r["n"]) == (task, arm, n)

    def spoor_in(r, category):
        return r["arm"] == "spoor" and r["category"] == category

    def status(change=None, task_set="heldout", keep=lambda r: True, of=tasks):
        gate = adr0010_gate([r for r in make(change) if keep(r)], of, task_set)
        _format_gate(gate)
        return gate["status"], [c["scope"] + ": " + c["check"] for c in gate["checks"] if not c["ok"]], gate["problems"]

    got = status()
    expect(got == ("pass", [], []), f"gate at its exact limits should pass: {got}")
    # The geometric mean of the ratios, not the ratio of the middle tasks: two dear tasks out
    # of five count, and a task that costs ten times more does not weigh more than another.
    def dear(r):
        if r["arm"] == "codegraph":
            r.update(usd=2.0)
        elif spoor_in(r, "impact"):
            r.update(usd=1.4 if r["task"] in ("impact-0", "impact-1") else 1.0)

    got = status(dear)
    expect(got[:2] == ("fail", ["impact: USD vs stock"]), f"two dear tasks should count: {got}")
    gate = adr0010_gate(make(dear), tasks, "heldout")
    value = next(c["value"] for c in gate["checks"] if (c["scope"], c["check"]) == ("impact", "USD vs stock"))
    expect(value == f"{(1.4 ** 0.4 - 1) * 100:+.1f}%", f"geometric mean over tasks: {value}")
    got = status(lambda r: r.update(usd=r["usd"] * 10) if r["task"] == "impact-0" else None)
    expect(got[0] == "pass", f"the size of a task should not matter: {got}")
    # One slow run out of three does not move the median of its task.
    got = status(lambda r: r.update(turns=99, usd=9.0) if one(r) else None)
    expect(got[0] == "pass", f"gate should use the median of each task's runs: {got}")
    for name, change, missed in (
        ("accuracy", lambda r: r.update(verdict="fail") if one(r) else None,
         ["all tasks: accuracy vs stock", "all tasks: accuracy vs codegraph"]),
        ("turns", lambda r: r.update(turns=8) if spoor_in(r, "impact") else None, ["impact: turns vs stock"]),
        ("usd", lambda r: r.update(usd=1.06 if spoor_in(r, "debugging") else 2.0 if r["arm"] == "codegraph" else r["usd"]),
         ["debugging: USD vs stock"]),
        ("codegraph usd", lambda r: r.update(usd=1.1) if r["arm"] == "codegraph" else None,
         ["all tasks: USD vs codegraph"]),
        ("codegraph turns and usd", lambda r: r.update(turns=6, usd=1.1) if r["arm"] == "codegraph" else None,
         ["all tasks: USD vs codegraph", "all tasks: turns vs codegraph"]),
        ("equal context", lambda r: r.update(final_context_tokens=1000), ["all tasks: final context vs codegraph"]),
        ("ToolSearch", lambda r: r.update(call_log=[{"turn": 1, "tool": "Read"}, {"turn": 1, "tool": "ToolSearch"}]) if one(r) else None,
         ["all runs: ToolSearch on turn 1"]),
        ("denial", lambda r: r.update(denied=1) if one(r, arm="stock") else None, ["all runs: permission denials"]),
    ):
        got = status(change)
        expect(got == ("fail", missed, []), f"gate check {name!r}: {got}")
    got = status(lambda r: r.update(turns=6) if r["arm"] == "codegraph" else None)
    expect(got == ("decision", ["all tasks: turns vs codegraph"], []), f"only turns vs codegraph missed: {got}")
    for name, change, keep in (
        ("four tasks in a category", None, lambda r: True),
        ("two repetitions", None, lambda r: r["n"] < 3),
        ("one arm repeated alone", lambda r: r.update(session="later") if one(r) else None, lambda r: True),
        ("run without a session", lambda r: r.update(session=None), lambda r: True),
        ("two builds", lambda r: r.update(spoor_sha256="c") if one(r) else None, lambda r: True),
        ("task edited after its run", lambda r: r.update(task_sha256="old") if one(r) else None, lambda r: True),
        ("error left in one arm", lambda r: r.update(verdict="error") if one(r) else None, lambda r: True),
        ("missing cost", lambda r: r.update(usd=None) if one(r) else None, lambda r: True),
        ("other context in one run", lambda r: r.update(first_request_tokens=3000) if one(r) else None, lambda r: True),
        ("missing first request", lambda r: r.update(first_request_tokens=None) if one(r) else None, lambda r: True),
    ):
        got = status(change, keep=keep, of=tasks[1:] if name.startswith("four") else tasks)
        expect(got[0] == "no_verdict" and got[2], f"gate condition {name!r}: {got}")
    got = status(task_set="tuned")
    expect(got[0] == "not_eligible", f"tuned tasks must never pass the gate: {got}")

    # Resuming: tuned runs only what is missing, heldout repeats the whole repetition.
    left = [r for r in make() if not one(r)]
    todo = [(t["id"], arm, n) for t, arm, n in _unfinished(tasks, HELDOUT_ARMS, 3, left, whole_repetitions=False)]
    expect(todo == [("impact-0", "spoor", 1)], f"resume should run only the missing arm: {todo}")
    todo = [(t["id"], arm, n) for t, arm, n in _unfinished(tasks, HELDOUT_ARMS, 3, left, whole_repetitions=True)]
    expect(todo == [("impact-0", arm, 1) for arm in HELDOUT_ARMS], f"heldout resume should repeat every arm: {todo}")
    expect(not _unfinished(tasks, HELDOUT_ARMS, 3, make(), whole_repetitions=True), "a finished heldout run has nothing left")
    with tempfile.TemporaryDirectory(prefix="explore-aside-") as td:
        for cost in (1, 2):
            with open(os.path.join(td, "t.spoor.1.json"), "w", encoding="utf-8") as fh:
                json.dump({"task": "t", "arm": "spoor", "n": 1, "usd": cost}, fh)
            _set_aside(td, "t", "spoor", 1)
        _set_aside(td, "t", "stock", 1)
        kept = [r["usd"] for r in saved_runs(os.path.join(td, "superseded"))]
        expect(kept == [1, 2] and not saved_runs(td), f"repeated runs must be kept aside: {kept}")


def _test_same_context(expect):
    """Files above the temporary directory, drift between runs, and the stop of `run`."""
    with tempfile.TemporaryDirectory(prefix="explore-above-") as td:
        inner = os.path.join(td, "a", "b")
        os.makedirs(inner)
        clean = instructions_above(inner)
        for name in ("AGENTS.md", "CLAUDE.md"):
            open(os.path.join(td, name), "w").close()
        found = [p for p in instructions_above(inner) if p not in clean]
        expect([os.path.basename(p) for p in found] == ["AGENTS.md", "CLAUDE.md"], f"files above not found: {found}")

    def make(change=None):
        runs = []
        for task, corpus, size in (("t1", "c", 20000), ("t2", "c", 20300), ("t3", "d", 25000)):
            for arm, more in (("stock", 0), ("spoor", 900), ("codegraph", 1500)):
                for n in (1, 2, 3):
                    r = {"task": task, "corpus": corpus, "arm": arm, "n": n, "first_request_tokens": size + more + n,
                         "client": {"version": "1", "tools": ["Read"], "skills": [corpus], "agents": []}}
                    if change:
                        change(r)
                    runs.append(r)
        return runs

    got = context_drift(make())
    expect(got == [], f"equal contexts reported as drift: {got}")
    for name, change, word in (
        ("one repetition", lambda r: r.update(first_request_tokens=22901) if (r["task"], r["arm"], r["n"]) == ("t1", "spoor", 3) else None, "t1.spoor"),
        ("one arm in one task", lambda r: r.update(first_request_tokens=24000) if (r["task"], r["arm"]) == ("t2", "spoor") else None, "spoor adds"),
        ("another client in one arm", lambda r: r.update(client={**r["client"], "skills": []}) if r["arm"] == "codegraph" else None, "other skills"),
    ):
        got = context_drift(make(change))
        expect(got and any(word in g for g in got), f"drift {name!r} not found: {got}")
    old = [{k: v for k, v in r.items() if k not in ("client", "first_request_tokens")} for r in make()]
    expect(context_drift(old) == [], "runs saved without this data should be left out")

    # `run` stops at the first repetition with another context, and will not resume on top of it.
    with tempfile.TemporaryDirectory(prefix="explore-stop-", dir="/var/tmp" if os.path.isdir("/var/tmp") else None) as td:
        pristine = os.path.join(td, "pristine")
        os.makedirs(pristine)
        with open(os.path.join(pristine, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        argv_path = os.path.join(td, "argv")
        fake = os.path.join(td, "claude")
        event = json.dumps({"type": "assistant", "message": {"id": "m", "usage": {"input_tokens": 0}, "content": []}})
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(
                "#!/bin/sh\ncat >/dev/null\n"
                f"echo \"$*\" >> '{argv_path}'\n"
                f"size=100; [ \"$(wc -l < '{argv_path}')\" -ge 2 ] && size=3000\n"
                f"echo '{event}' | sed \"s/\\\"input_tokens\\\": 0/\\\"input_tokens\\\": $size/\"\n"
                "echo '" + json.dumps({"type": "result", "total_cost_usd": 0.01, "num_turns": 1, "result": "done"}) + "'\n"
            )
        os.chmod(fake, 0o755)
        task = {"id": "unit-stop", "corpus": "unit", "category": "comprehension", "prompt": "p",
                "required_files": ["a.py"], "required_symbols": ["x"]}
        ns = argparse.Namespace(
            set="tuned", arm=["stock"], task=None, subset=None, category=None, corpus=None, claude=fake, spoor="", codegraph="",
            out=os.path.join(td, "out"), tmp=os.path.join(td, "tmp"), cache=td, model="m", effort=None, runs=5, jobs=1,
            max_usd=100.0, run_usd=1.0, timeout=30, keep=False, no_stream_json=False, no_codegraph_cache=False, json=None,
        )
        real = {name: globals()[name] for name in ("load_manifest", "fetch")}
        globals()["load_manifest"] = lambda task_set="tuned": {"corpora": {"unit": {}}, "tasks": [task], "subsets": {}}
        globals()["fetch"] = lambda name, corpus, cache: pristine
        try:
            text = io.StringIO()
            with contextlib.redirect_stdout(text), contextlib.redirect_stderr(io.StringIO()):
                code = cmd_run(ns)
            done = saved_runs(ns.out)
            expect(code == 1 and len(done) == 2 and "STOPPED, 3 runs not started" in text.getvalue(),
                   f"run did not stop on another context: {code}, {len(done)} runs, {text.getvalue()[-400:]}")
            with open(argv_path, encoding="utf-8") as fh:
                expect(all("--disallowedTools WebFetch WebSearch --allowedTools" in line for line in fh), "web tools were not removed")
            os.unlink(argv_path)
            with open(fake, encoding="utf-8") as fh:
                steady = fh.read().replace("&& size=3000", "&& size=100")
            with open(fake, "w", encoding="utf-8") as fh:
                fh.write(steady)
            for cap, runs in ((1.045, 5), (1.025, 3)):
                capped = argparse.Namespace(**{**vars(ns), "out": os.path.join(td, f"cap{runs}"), "jobs": 3, "max_usd": cap})
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    cmd_run(capped)
                done = len(saved_runs(capped.out))
                expect(done == runs, f"with a cap of ${cap} and $1 held per run, {done} runs were made instead of {runs}")
            for name, change in (("resume on other contexts", {}), ("directory below AGENTS.md", {"out": os.path.join(td, "new")})):
                if change:
                    open(os.path.join(td, "AGENTS.md"), "w").close()
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        cmd_run(argparse.Namespace(**{**vars(ns), **change}))
                    expect(False, f"{name}: run should refuse to start")
                except SystemExit as exc:
                    expect(("AGENTS.md" if change else "different contexts") in str(exc), f"{name}: {exc}")
        finally:
            globals().update(real)


def _run_self_tests():
    """Run built-in unit tests for grader normalization, agent_env, tmp check, and report."""
    failures = []

    def expect(cond, msg):
        if not cond:
            failures.append(msg)

    # 1. Path & symbol normalization + bare method matching.
    norm_task = {
        "id": "unit-norm",
        "required_files": ["pkg/mod/file.py", "pkg/mod/other.rs"],
        "required_symbols": ["execute", "handle"],
        "required_hops": ["entry", "middle", "leaf"],
        "required_facts": ["default timeout is 30"],
        "forbidden_files": ["pkg/mod/file_test.py"],
    }
    corpus = {"pkg/mod/file.py", "pkg/mod/other.rs", "pkg/mod/file_test.py"}
    ans_norm = (
        "Done.\n```json\n"
        + json.dumps({
            "files": ["./pkg\\mod\\file.py:L42", "pkg/mod/other.rs#L10-L20"],
            "symbols": ["Runner.execute()", "worker::handle"],
            "call_path": ["app.entry -> svc::middle() -> pkg/mod/other.rs:leaf"],
            "facts": ["Default   timeout is 30 seconds."],
        })
        + "\n```"
    )
    g = grade_answer(norm_task, ans_norm, corpus)
    expect(g["verdict"] == "pass" and g["parsed_json"] and g["score"] == 1.0, f"norm json failed: {g}")

    # Forbidden file in prose does not fail when not in JSON files.
    ans_prose_forb = (
        "Checked pkg/mod/file.py and pkg/mod/other.rs (excluded pkg/mod/file_test.py). "
        "Symbols: Runner.execute, worker::handle. Call path: entry -> middle -> leaf. "
        "The default timeout is 30."
    )
    gp = grade_answer(norm_task, ans_prose_forb, corpus)
    expect(gp["verdict"] == "pass" and not gp["parsed_json"], f"prose fallback failed: {gp}")

    # Forbidden file explicitly listed in JSON fails.
    ans_forb = "```json\n" + json.dumps({
        "files": ["pkg/mod/file.py", "pkg/mod/other.rs", "pkg/mod/file_test.py"],
        "symbols": ["execute", "handle"],
        "call_path": ["entry", "middle", "leaf"],
        "facts": ["default timeout is 30"],
    }) + "\n```"
    gf = grade_answer(norm_task, ans_forb, corpus)
    expect(gf["verdict"] == "fail" and gf["forbidden_hits"] == ["pkg/mod/file_test.py"], f"forbidden check failed: {gf}")

    # Reversed call_path fails.
    ans_rev = "```json\n" + json.dumps({
        "files": ["pkg/mod/file.py", "pkg/mod/other.rs"],
        "symbols": ["execute", "handle"],
        "call_path": ["leaf", "middle", "entry"],
        "facts": ["default timeout is 30"],
    }) + "\n```"
    gr = grade_answer(norm_task, ans_rev, corpus)
    expect(gr["verdict"] == "fail" and bool(gr["missing_hops"]), f"reversed hop check failed: {gr}")

    # Empty answer fails.
    ge = grade_answer(norm_task, "   ", corpus)
    expect(ge["verdict"] == "fail" and ge["score"] == 0.0, f"empty answer check failed: {ge}")

    # Multiple JSON fences: last valid matching fence wins.
    ans_multi = (
        "```json\n{\"unrelated\": true}\n```\n"
        "```json\n" + json.dumps({
            "files": ["pkg/mod/file.py", "pkg/mod/other.rs"],
            "symbols": ["execute", "handle"],
            "call_path": ["entry", "middle", "leaf"],
            "facts": ["default timeout is 30"],
        }) + "\n```\n"
        "```json\n{\"note\": \"trailing non-summary\"}\n```"
    )
    gm = grade_answer(norm_task, ans_multi, corpus)
    expect(gm["verdict"] == "pass" and gm["parsed_json"], f"multi-fence selection failed: {gm}")

    # 2. agent_env isolation & 0700 runtime dir.
    saved_env = dict(os.environ)
    try:
        os.environ["CLAUDECODE"] = "1"
        os.environ["CLAUDE_CODE_SESSION_ID"] = "abc"
        os.environ["CLAUDE_CODE_CUSTOM_TEST"] = "xyz"
        with tempfile.TemporaryDirectory() as td:
            env = agent_env(td)
            expect("CLAUDECODE" not in env, "agent_env kept CLAUDECODE")
            expect(not any(k.startswith("CLAUDE_CODE_") for k in env), "agent_env kept CLAUDE_CODE_*")
            expect(env["TMPDIR"] == os.path.join(td, "tmp"), "agent_env TMPDIR mismatch")
            expect(env["SPOOR_CACHE_DIR"] == os.path.join(td, "cache"), "agent_env SPOOR_CACHE_DIR mismatch")
            expect(env["SPOOR_RUNTIME_DIR"] == os.path.join(td, "rt"), "agent_env SPOOR_RUNTIME_DIR mismatch")
            mode = os.stat(env["SPOOR_RUNTIME_DIR"]).st_mode & 0o777
            expect(mode == 0o700, f"agent_env runtime dir mode is {oct(mode)}, expected 0o700")
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    # 3. check_tmp_space warning.
    with tempfile.TemporaryDirectory() as td:
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            ok_low = check_tmp_space(td, jobs=2, free_bytes=100 * 1024 * 1024)
        expect(not ok_low and "warning:" in err_buf.getvalue(), "check_tmp_space did not warn on low space")
        err_buf2 = io.StringIO()
        with contextlib.redirect_stderr(err_buf2):
            ok_hi = check_tmp_space(td, jobs=2, free_bytes=2 * 1024 * 1024 * 1024)
        expect(ok_hi and err_buf2.getvalue() == "", "check_tmp_space warned unexpectedly on plenty of space")

    # 4. report unit tests: complete, partial, wrong, missing usage on one arm,
    #    permission denials warning, Wilson 95% CIs, paired medians/totals, ADR-0009 bar.
    sample_runs = [
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "stock", "n": 1, "model": "m",
         "effort": "high", "verdict": "pass", "usd": 1.00, "turns": 20, "seconds": 100.0, "denied": 0,
         "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 300}},
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "spoor", "n": 1, "model": "m",
         "effort": "high", "verdict": "pass", "usd": 0.70, "turns": 14, "seconds": 70.0, "denied": 2,
         "usage": {"input_tokens": 700, "output_tokens": 150, "cache_read_input_tokens": 3000, "cache_creation_input_tokens": 200}},
        {"task": "t2", "corpus": "go", "category": "call_path", "arm": "stock", "n": 1, "model": "m",
         "effort": "high", "verdict": "fail", "usd": 2.00, "turns": 30, "seconds": 150.0, "denied": 0,
         "usage": {"input_tokens": 2000, "output_tokens": 400, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500}},
        # Missing usage on spoor arm for t2.
        {"task": "t2", "corpus": "go", "category": "call_path", "arm": "spoor", "n": 1, "model": "m",
         "effort": "high", "verdict": "pass", "usd": 1.50, "turns": 24, "seconds": 120.0, "denied": 0,
         "usage": None},
    ]
    rep = build_report(sample_runs, expected_tasks=2)
    text = format_report(rep)
    expect(rep["paired"]["tasks"] == 2, f"paired tasks != 2: {rep['paired']}")
    expect(rep["paired"]["usage_tasks"] == 1 and rep["paired"]["missing_usage_tasks"] == 1, f"missing usage mismatch: {rep['paired']}")
    expect(abs(rep["paired"]["metrics"]["usd"]["stock_total"] - 3.00) < 1e-9, "stock usd total mismatch")
    expect(abs(rep["paired"]["metrics"]["usd"]["spoor_total"] - 2.20) < 1e-9, "spoor usd total mismatch")
    expect(abs(rep["paired"]["metrics"]["usd"]["stock_median"] - 1.50) < 1e-9, "stock usd median mismatch")
    expect(abs(rep["paired"]["metrics"]["usd"]["spoor_median"] - 1.10) < 1e-9, "spoor usd median mismatch")
    expect(rep["paired"]["adr0009_bar"]["status"] == "pass", f"ADR-0009 bar should pass: {rep['paired']['adr0009_bar']}")
    expect("WARNING: spoor had permission denials!" in text, "missing permission denial warning")
    expect("95%:" in text, "missing Wilson 95% CI in formatted report")
    expect("ADR-0009 bar: PASS" in text, "missing ADR-0009 PASS line")
    expect("missing usage" in text, "missing usage exclusion note")

    # Verify ADR-0009 FAIL when savings < 15% or accuracy drops.
    fail_runs = [
        {"task": "t1", "corpus": "py", "category": "debugging", "arm": "stock", "n": 1, "model": "m",
         "verdict": "pass", "usd": 1.00, "turns": 10, "seconds": 50.0, "denied": 0},
        {"task": "t1", "corpus": "py", "category": "debugging", "arm": "spoor", "n": 1, "model": "m",
         "verdict": "pass", "usd": 0.90, "turns": 9, "seconds": 48.0, "denied": 0},
    ]
    rep_fail = build_report(fail_runs, expected_tasks=1)
    expect(rep_fail["paired"]["adr0009_bar"]["status"] == "fail", "ADR-0009 bar should fail at -10%")

    acc_drop_runs = [
        {"task": "t1", "corpus": "py", "category": "debugging", "arm": "stock", "n": 1, "model": "m",
         "verdict": "pass", "usd": 1.00, "turns": 10, "seconds": 50.0, "denied": 0},
        {"task": "t1", "corpus": "py", "category": "debugging", "arm": "spoor", "n": 1, "model": "m",
         "verdict": "fail", "usd": 0.50, "turns": 5, "seconds": 25.0, "denied": 0},
    ]
    rep_drop = build_report(acc_drop_runs, expected_tasks=1)
    expect(rep_drop["paired"]["adr0009_bar"]["status"] == "fail", "ADR-0009 bar should fail when accuracy drops")

    _test_adr0010_gate(expect)
    _test_same_context(expect)

    # Earlier plain ``` fence must not swallow a later ```json summary fence.
    fence_answer = (
        "Snippet:\n```\nfn demo() {}\n```\n\nSummary:\n```json\n"
        + json.dumps({
            "files": ["pkg/mod/file.py", "pkg/mod/other.rs"],
            "symbols": ["execute", "handle"],
            "call_path": ["entry", "middle", "leaf"],
            "facts": ["default timeout is 30"],
        })
        + "\n```\n"
    )
    g_fence = grade_answer(norm_task, fence_answer, corpus)
    expect(g_fence["verdict"] == "pass" and g_fence["parsed_json"], f"plain fence swallowed json fence: {g_fence}")

    # Bare class/method names match any segment of qualified Class.method or mod::fn.
    expect(_symbol_matches("ConnectionMetadataBuilder", "ConnectionMetadataBuilder.build"), "bare class failed to match Class.method")
    expect(_symbol_matches("EntityPersistExecutor", "EntityPersistExecutor.execute"), "bare class failed to match EntityPersistExecutor.execute")
    expect(_symbol_matches("build", "ConnectionMetadataBuilder.build"), "bare method failed to match Class.method")
    expect(not _symbol_matches("Other.build", "ConnectionMetadataBuilder.build"), "wrong qualified symbol unexpectedly matched")

    # Impact task accepts target_symbol in prose/facts when JSON symbols lists callers.
    imp_task = {
        "id": "unit-impact",
        "corpus": "unit",
        "category": "impact",
        "target_symbol": "shorten",
        "required_files": ["pkg/caller.ts"],
        "required_symbols": ["shorten"],
    }
    imp_ans = (
        "Direct callers of `shorten`:\n```json\n"
        + json.dumps({"files": ["pkg/caller.ts"], "symbols": ["DriverUtils.buildAlias"]})
        + "\n```"
    )
    g_imp = grade_answer(imp_task, imp_ans, {"pkg/caller.ts"})
    expect(g_imp["verdict"] == "pass" and g_imp["parsed_json"], f"impact target_symbol in prose failed: {g_imp}")

    # regrade flips verdict in dry-run without mutating disk, and updates atomically with --write.
    rg_tmp = tempfile.mkdtemp(prefix="explore-regrade-test-")
    try:
        rg_file = os.path.join(rg_tmp, "unit-impact.spoor.1.json")
        orig_run = {
            "task": "unit-impact",
            "corpus": "unit",
            "category": "impact",
            "arm": "spoor",
            "n": 1,
            "model": "m",
            "verdict": "fail",
            "usd": 0.1,
            "turns": 2,
            "seconds": 3.0,
            "denied": 0,
            "answer": imp_ans,
            "grade": {"verdict": "fail", "score": 0.5},
        }
        with open(rg_file, "w", encoding="utf-8") as fh:
            json.dump(orig_run, fh)
        rg_manifest = {"corpora": {"unit": {}}, "tasks": [imp_task], "subsets": {}}
        orig_load = globals()["load_manifest"]
        orig_fetch = globals()["fetch"]
        orig_scan = globals()["scan_corpus"]
        globals()["load_manifest"] = lambda task_set="tuned": rg_manifest
        globals()["fetch"] = lambda n, c, d: rg_tmp
        globals()["scan_corpus"] = lambda r: ({"pkg/caller.ts": ""}, 0)
        try:
            ns_dry = argparse.Namespace(set="tuned", out=rg_tmp, cache=rg_tmp, write=False, json=None, task=None, subset=None, category=None, corpus=None)
            buf = io.StringIO()
            old_stdout = sys.stdout
            sys.stdout = buf
            try:
                rc = cmd_regrade(ns_dry)
            finally:
                sys.stdout = old_stdout
            expect(rc == 0 and "fail -> pass" in buf.getvalue(), f"regrade dry-run output unexpected: {buf.getvalue()}")
            with open(rg_file, encoding="utf-8") as fh:
                expect(json.load(fh)["verdict"] == "fail", "regrade dry-run mutated file on disk")

            ns_write = argparse.Namespace(set="tuned", out=rg_tmp, cache=rg_tmp, write=True, json=None, task=None, subset=None, category=None, corpus=None)
            sys.stdout = io.StringIO()
            try:
                rc2 = cmd_regrade(ns_write)
            finally:
                sys.stdout = old_stdout
            with open(rg_file, encoding="utf-8") as fh:
                expect(rc2 == 0 and json.load(fh)["verdict"] == "pass", "regrade --write did not update verdict")
        finally:
            globals()["load_manifest"] = orig_load
            globals()["fetch"] = orig_fetch
            globals()["scan_corpus"] = orig_scan
    finally:
        shutil.rmtree(rg_tmp, ignore_errors=True)

    # 5. Cross-arm CLI PATH isolation (`_block_clis_on_path`).
    with tempfile.TemporaryDirectory(prefix="explore-cli-iso-") as td:
        real_bin = os.path.join(td, "real-spoor")
        with open(real_bin, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho ok-spoor\n")
        os.chmod(real_bin, 0o755)
        iso_env = _block_clis_on_path(
            td,
            {"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            ("codegraph",),
            allow_bins={"spoor": real_bin},
        )
        p_ok = subprocess.run(["spoor"], env=iso_env, capture_output=True, text=True)
        expect(p_ok.returncode == 0 and p_ok.stdout.strip() == "ok-spoor", f"allow_bins spoor failed: {p_ok}")
        p_blk = subprocess.run(["codegraph"], env=iso_env, capture_output=True, text=True)
        expect(p_blk.returncode == 126 and "disabled in this benchmark arm" in p_blk.stderr, f"blocked CLI did not exit 126: {p_blk}")

    # 5b. Rival arms: ARMS, held-out restriction, client filtering, PATH isolation,
    #     `.mcp.json` / plugin config, and rival paired comparisons.
    expect(all(a in ARMS for a in ("cbm", "semble", "serena", "lsp")), f"rival arms missing from ARMS: {ARMS}")
    expect(tuple(HELDOUT_ARMS) == ("stock", "spoor", "codegraph"), f"held-out arms changed: {HELDOUT_ARMS}")
    expect(DEFAULT_RIVALS_DIR == "/tmp/spoor-rivals", f"rivals default changed: {DEFAULT_RIVALS_DIR}")
    for arm, own_tools in (
        ("cbm", [f"mcp__{CBM_MCP_SERVER}__search_code", f"mcp__{CBM_MCP_SERVER}__index_repository"]),
        ("semble", ["mcp__semble__search", "mcp__semble__find_related"]),
        ("serena", ["mcp__serena__initial_instructions", "mcp__serena__serena_repl"]),
        ("lsp", ["LSP"]),
    ):
        init_rival = {
            "claude_code_version": "1",
            "tools": ["Read", "Grep", *own_tools],
            "skills": ["other"],
            "agents": ["a"],
        }
        client = _client_of(init_rival, arm)
        expect(
            client["tools"] == ["Grep", "Read"] and client["version"] == "1" and client["skills"] == ["other"],
            f"{arm} client filtering wrong: {client}",
        )
        expect(
            all(t in client["tools"] for t in own_tools) is False,
            f"{arm} own tools leaked into client: {client}",
        )

    with tempfile.TemporaryDirectory(prefix="explore-rival-cfg-") as td:
        repo = os.path.join(td, "repo")
        pristine = os.path.join(td, "pristine")
        os.makedirs(repo)
        os.makedirs(pristine)
        with open(os.path.join(pristine, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("def Alpha():\n    return 1\n")
        rivals = os.path.join(td, "rivals")
        os.makedirs(os.path.join(rivals, "hf-home"))
        run_dir = os.path.join(td, "run")
        os.makedirs(run_dir)

        def fake_bin(name, body="exit 0\n"):
            path = os.path.join(td, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n" + body)
            os.chmod(path, 0o755)
            return path

        cbm_log = os.path.join(td, "cbm.log")
        fake_cbm = fake_bin("cbm", f"printf '%s\\n' \"$*\" >> '{cbm_log}'\nexit 0\n")
        cbm_env = {**os.environ}
        _prepare_cbm_repo(repo, run_dir, cbm_env, fake_cbm, "django")
        cbm_cfg = json.load(open(os.path.join(repo, ".mcp.json"), encoding="utf-8"))
        cbm_srv = cbm_cfg["mcpServers"].get(CBM_MCP_SERVER)
        expect(
            cbm_srv and cbm_srv["command"] == fake_cbm and cbm_srv["args"] == []
            and cbm_srv.get("alwaysLoad") is True
            and cbm_srv["env"]["HOME"] == os.path.join(run_dir, "cbm-home")
            and cbm_srv["env"]["XDG_CACHE_HOME"] == os.path.join(run_dir, "cbm-cache"),
            f"cbm .mcp.json wrong: {cbm_cfg}",
        )
        expect("cli index_repository --repo-path" in open(cbm_log, encoding="utf-8").read(),
               f"cbm pre-index command wrong: {open(cbm_log, encoding='utf-8').read()}")

        os.unlink(os.path.join(repo, ".mcp.json"))
        semble_log = os.path.join(td, "semble.log")
        fake_semble = fake_bin("semble", f"printf '%s\\n' \"$*\" >> '{semble_log}'\nexit 0\n")
        _prepare_semble_repo(repo, run_dir, cbm_env, fake_semble, rivals, {"required_symbols": ["Alpha"]})
        semble_cfg = json.load(open(os.path.join(repo, ".mcp.json"), encoding="utf-8"))
        semble_srv = semble_cfg["mcpServers"].get("semble")
        expect(
            semble_srv and semble_srv["command"] == fake_semble and semble_srv["args"] == []
            and semble_srv.get("alwaysLoad") is True
            and semble_srv["env"]["SEMBLE_CACHE_LOCATION"] == os.path.join(run_dir, "semble-cache")
            and semble_srv["env"]["HF_HOME"] == os.path.join(rivals, "hf-home")
            and semble_srv["env"]["HF_HUB_OFFLINE"] == "1",
            f"semble .mcp.json wrong: {semble_cfg}",
        )
        expect("search Alpha" in open(semble_log, encoding="utf-8").read(),
               f"semble pre-index command wrong: {open(semble_log, encoding='utf-8').read()}")

        os.unlink(os.path.join(repo, ".mcp.json"))
        serena_log = os.path.join(td, "serena.log")
        fake_serena = fake_bin(
            "serena",
            f"printf '%s\\n' \"$*\" >> '{serena_log}'\n"
            "if [ \"$1\" = project ]; then exit 0; fi\nexit 0\n",
        )
        seconds, status, _ = _prepare_serena_repo(repo, run_dir, cbm_env, fake_serena, "ruff")
        serena_cfg = json.load(open(os.path.join(repo, ".mcp.json"), encoding="utf-8"))
        serena_srv = serena_cfg["mcpServers"].get("serena")
        expect(
            status == "ok" and serena_srv and serena_srv["command"] == fake_serena
            and serena_srv["args"][:2] == ["start-mcp-server", "--context"]
            and "--context" in serena_srv["args"] and "claude-code" in serena_srv["args"]
            and "--project" in serena_srv["args"] and repo in serena_srv["args"]
            and serena_srv.get("alwaysLoad") is True
            and serena_srv["env"]["HOME"] == os.path.join(run_dir, "serena-home"),
            f"serena .mcp.json wrong: {serena_cfg}",
        )
        expect("project index --language rust" in open(serena_log, encoding="utf-8").read(),
               f"serena pre-index command wrong: {open(serena_log, encoding='utf-8').read()}")

        os.unlink(os.path.join(repo, ".mcp.json"))
        slow_serena = fake_bin("slow-serena", "exec sleep 5\n")
        old_timeout = globals()["SERENA_INDEX_TIMEOUT"]
        globals()["SERENA_INDEX_TIMEOUT"] = 0.2
        try:
            _, slow_status, slow_note = _prepare_serena_repo(repo, run_dir, cbm_env, slow_serena, "django")
        finally:
            globals()["SERENA_INDEX_TIMEOUT"] = old_timeout
        expect(slow_status == "timeout_lazy_fallback" and slow_note,
               f"serena timeout status wrong: {slow_status} {slow_note}")
        expect(os.path.isfile(os.path.join(repo, ".mcp.json")),
               "serena .mcp.json missing after index timeout")

        lsp_dir = os.path.join(td, "lspbins")
        os.makedirs(lsp_dir)
        lsp_bins = {}
        for key, name in (("pyright", "pyright-langserver"), ("gopls", "gopls"),
                          ("tsls", "typescript-language-server"), ("rust_analyzer", "rust-analyzer")):
            lsp_bins[key] = fake_bin(name)
        plugin_dir = _write_lsp_plugin(run_dir, lsp_bins)
        plugin = json.load(open(os.path.join(plugin_dir, ".claude-plugin", "plugin.json"), encoding="utf-8"))
        servers = plugin.get("lspServers") or {}
        expect(
            set(servers) == {"pyright", "gopls", "tsls", "rust-analyzer"}
            and servers["pyright"]["command"] == "pyright-langserver"
            and servers["gopls"]["args"] == ["serve"]
            and servers["tsls"]["extensionToLanguage"][".ts"] == "typescript"
            and servers["rust-analyzer"]["extensionToLanguage"][".rs"] == "rust"
            and servers["pyright"]["env"]["HOME"] == os.path.join(run_dir, "lsp-home"),
            f"lsp plugin.json wrong: {plugin}",
        )

        # PATH isolation for the lsp arm exposes the pinned servers and blocks both CLIs.
        iso = _block_clis_on_path(
            os.path.join(td, "iso-run"),
            {"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            ("spoor", "codegraph"),
            allow_bins=_lsp_allow_bins(lsp_bins, rivals),
        )
        p_lsp = subprocess.run(["gopls"], env=iso, capture_output=True, text=True)
        expect(p_lsp.returncode == 0, f"allowed LSP server failed through PATH: {p_lsp}")
        for blocked in ("spoor", "codegraph"):
            p_b = subprocess.run([blocked], env=iso, capture_output=True, text=True)
            expect(p_b.returncode == 126, f"{blocked} not blocked on PATH for lsp arm: {p_b}")

        # `_build_pair_comparison` generates rival_vs_spoor keys for present arms.
        rival_runs = []
        for arm in ("stock", "spoor", "cbm", "semble", "serena", "lsp"):
            for verdict, usd, turns in (("pass", 1.0 if arm != "spoor" else 0.6, 10 if arm != "spoor" else 7),):
                rival_runs.append({
                    "task": "t1", "corpus": "py", "category": "comprehension", "arm": arm, "n": 1,
                    "model": "m", "verdict": verdict, "usd": usd, "turns": turns, "seconds": 10.0,
                    "denied": 0, "final_context_tokens": 1000, "total_tool_calls": 3,
                })
        rep_rivals = build_report(rival_runs, expected_tasks=1)
        for key in ("stock_vs_spoor", "cbm_vs_spoor", "semble_vs_spoor", "serena_vs_spoor", "lsp_vs_spoor"):
            expect(key in rep_rivals["comparisons"], f"missing {key} comparison: {rep_rivals['comparisons'].keys()}")
        text_rivals = format_report(rep_rivals)
        for key in ("cbm vs spoor", "semble vs spoor", "serena vs spoor", "lsp vs spoor"):
            expect(f"== paired: {key}" in text_rivals, f"missing {key} section in report")

    # 6. `_parse_claude_output` on both single JSON and stream-json --verbose.
    single_env, single_trace = _parse_claude_output(json.dumps({"type": "result", "total_cost_usd": 0.12, "num_turns": 3, "result": "ok"}))
    expect(single_env.get("num_turns") == 3 and single_trace is None, f"single JSON parse failed: {single_env}, {single_trace}")

    long_text = "n" * 500  # the trace keeps every argument whole
    first_usage = {"input_tokens": 100, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 2000}
    stream_lines = [
        json.dumps({"type": "system", "subtype": "init", "claude_code_version": "9", "tools": ["Read", "mcp__stock__x"], "skills": ["b", "a"]}),
        # One reply in two events: its calls belong to the same turn.
        json.dumps({
            "type": "assistant",
            "message": {
                "id": "msg_1",
                "usage": first_usage,
                "content": [{"type": "tool_use", "id": "u1", "name": "mcp__codegraph__codegraph_explore", "input": {"query": "x"}}],
            },
        }),
        json.dumps({
            "type": "assistant",
            "message": {
                "id": "msg_1",
                "usage": first_usage,
                "content": [{"type": "tool_use", "id": "u2", "name": "Read", "input": {"file_path": "a.py", "note": long_text}}],
            },
        }),
        json.dumps({
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "u1", "content": [{"type": "text", "text": "hello world"}]},
                    {"type": "tool_result", "tool_use_id": "u2", "content": "12345"},
                ],
            },
        }),
        json.dumps({
            "type": "assistant",
            "message": {
                "usage": {"input_tokens": 50, "cache_read_input_tokens": 18000, "cache_creation_input_tokens": 1500},
                "content": [{"type": "text", "text": "done"}],
            },
        }),
        json.dumps({"type": "result", "total_cost_usd": 0.25, "num_turns": 2, "result": "done"}),
    ]
    st_env, st_trace = _parse_claude_output("\n".join(stream_lines))
    expect(st_env.get("num_turns") == 2 and abs((st_env.get("total_cost_usd") or 0) - 0.25) < 1e-9, f"stream result parse failed: {st_env}")
    expect(st_trace is not None and st_trace["final_context_tokens"] == 19550, f"stream final_context_tokens failed: {st_trace}")
    expect(st_trace is not None and st_trace["first_request_tokens"] == 7100, f"stream first_request_tokens failed: {st_trace}")
    expect(st_trace is not None and st_trace["total_tool_calls"] == 2, f"stream total_tool_calls failed: {st_trace}")
    expect(st_trace is not None and st_trace["tool_result_chars"]["codegraph"] == 11 and st_trace["tool_result_chars"]["file_access"] == 5, f"stream tool_result_chars failed: {st_trace}")
    expect(
        st_trace is not None
        and len(st_trace.get("call_log") or []) == 2
        and st_trace["call_log"][0] == {"turn": 1, "tool": "mcp__codegraph__codegraph_explore", "args": "query=x", "input": {"query": "x"}, "chars": 11}
        and st_trace["call_log"][1] == {"turn": 1, "tool": "Read", "args": "file_path=a.py", "input": {"file_path": "a.py", "note": long_text}, "chars": 5},
        f"stream call_log failed: {st_trace}",
    )

    # 6b. `one_run` writer persists `call_log` and trace fields from stream-json.
    with tempfile.TemporaryDirectory(prefix="explore-writer-") as td:
        pristine = os.path.join(td, "pristine")
        out_dir = os.path.join(td, "out")
        os.makedirs(pristine)
        os.makedirs(out_dir)
        with open(os.path.join(pristine, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        stream_path = os.path.join(td, "stream.jsonl")
        fake_claude = os.path.join(td, "claude")
        with open(fake_claude, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncat >/dev/null\ncat '" + stream_path + "'\n")
        os.chmod(fake_claude, 0o755)
        writer_task = {
            "id": "unit-writer",
            "corpus": "unit",
            "category": "comprehension",
            "prompt": "p",
            "required_files": ["a.py"],
            "required_symbols": ["x"],
        }

        def writer_run(n, text, no_stream_json):
            with open(stream_path, "w", encoding="utf-8") as fh:
                fh.write(text)
            ns = argparse.Namespace(
                out=out_dir,
                tmp=os.path.join(td, "tmp"),
                claude=fake_claude,
                model="m",
                effort=None,
                run_usd=1.0,
                timeout=30,
                keep=False,
                no_stream_json=no_stream_json,
                cache=None,
                no_codegraph_cache=False,
            )
            one_run(writer_task, "stock", n, ns, pristine, None)
            with open(os.path.join(out_dir, f"unit-writer.stock.{n}.json"), encoding="utf-8") as fh:
                return json.load(fh)

        saved_stream = writer_run(1, "\n".join(stream_lines), False)
        expect("error" not in saved_stream, f"writer stream errored: {saved_stream.get('error')}")
        expect(
            saved_stream.get("call_log") == [
                {"turn": 1, "tool": "mcp__codegraph__codegraph_explore", "args": "query=x", "input": {"query": "x"}, "chars": 11},
                {"turn": 1, "tool": "Read", "args": "file_path=a.py", "input": {"file_path": "a.py", "note": long_text}, "chars": 5},
            ],
            f"writer stream call_log failed: {saved_stream.get('call_log')}",
        )
        expect(
            saved_stream.get("first_request_tokens") == 7100
            and saved_stream.get("client") == {"version": "9", "tools": ["Read"], "skills": ["a", "b"], "agents": []},
            f"writer first request or client failed: {saved_stream}",
        )
        expect(
            isinstance(saved_stream.get("call_log"), list)
            and len(saved_stream.get("call_log")) == saved_stream.get("total_tool_calls") == 2,
            f"writer stream call_log count failed: {saved_stream.get('call_log')}, {saved_stream.get('total_tool_calls')}",
        )
        expect(
            st_trace is not None
            and saved_stream.get("final_context_tokens") == st_trace["final_context_tokens"]
            and saved_stream.get("tool_calls") == st_trace["tool_calls"]
            and saved_stream.get("total_tool_calls") == st_trace["total_tool_calls"]
            and saved_stream.get("tool_result_chars") == st_trace["tool_result_chars"],
            f"writer stream trace fields diverged: {saved_stream} vs {st_trace}",
        )

        zero_lines = [
            json.dumps({
                "type": "assistant",
                "message": {
                    "usage": {"input_tokens": 10, "cache_read_input_tokens": 20},
                    "content": [{"type": "text", "text": "done"}],
                },
            }),
            json.dumps({"type": "result", "total_cost_usd": 0.01, "num_turns": 1, "result": "done"}),
        ]
        saved_zero = writer_run(2, "\n".join(zero_lines), False)
        expect("error" not in saved_zero, f"writer zero-call errored: {saved_zero.get('error')}")
        expect("call_log" in saved_zero, f"writer zero-call call_log missing: {saved_zero}")
        expect(saved_zero.get("call_log") == [], f"writer zero-call call_log not empty: {saved_zero.get('call_log')}")
        expect(saved_zero.get("total_tool_calls") == 0, f"writer zero-call total_tool_calls failed: {saved_zero.get('total_tool_calls')}")

        # A denial says which call was refused, in the saved run and in the report.
        refused = {"tool_name": "Bash", "tool_use_id": "u9", "tool_input": {"command": "sudo ls", "description": "d"}}
        saved_denied = writer_run(4, json.dumps({
            "type": "result", "total_cost_usd": 0.01, "num_turns": 2, "result": "done", "permission_denials": [refused],
        }), False)
        expect(
            saved_denied.get("denied") == 1
            and saved_denied.get("denials") == [{"tool": "Bash", "args": "command=sudo ls", "input": refused["tool_input"]}],
            f"writer denial failed: {saved_denied}",
        )
        expect(saved_zero.get("denials") == [], f"writer run without denials failed: {saved_zero.get('denials')}")
        old_denied = {k: v for k, v in saved_denied.items() if k != "denials"} | {"n": 5}
        text_denied = format_report(build_report([saved_denied, old_denied]))
        for line in ("unit-writer.stock.4: Bash command=sudo ls", "unit-writer.stock.5: tool not recorded"):
            expect(line in text_denied, f"report does not say {line!r}: {text_denied}")

        plain_json = json.dumps({"type": "result", "total_cost_usd": 0.01, "num_turns": 1, "result": "done"})
        saved_plain = writer_run(3, plain_json, True)
        expect("error" not in saved_plain, f"writer plain JSON errored: {saved_plain.get('error')}")
        expect(
            "call_log" not in saved_plain and "total_tool_calls" not in saved_plain,
            f"writer plain JSON unexpectedly saved trace fields: {saved_plain}",
        )

    # 7. `_stop_codegraph_daemon` handles missing / invalid / non-existent pid files gracefully.
    with tempfile.TemporaryDirectory(prefix="explore-cg-pid-") as td:
        _stop_codegraph_daemon(td)  # missing .codegraph/
        cg_dir = os.path.join(td, ".codegraph")
        os.makedirs(cg_dir, exist_ok=True)
        with open(os.path.join(cg_dir, "daemon.pid"), "w", encoding="utf-8") as fh:
            json.dump({"pid": 99999999, "version": "1.6.7", "socketPath": "/tmp/none.sock", "startedAt": 0}, fh)
        _stop_codegraph_daemon(td)  # dead/non-existent pid should not raise

    # 8. 3-arm report (`stock`, `spoor`, `codegraph`) & residual context metrics.
    three_arm_runs = [
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "stock", "n": 1, "model": "m",
         "verdict": "pass", "usd": 1.00, "turns": 20, "seconds": 100.0, "denied": 0,
         "final_context_tokens": 50000, "total_tool_calls": 18},
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "codegraph", "n": 1, "model": "m",
         "verdict": "pass", "usd": 0.60, "turns": 8, "seconds": 60.0, "denied": 0,
         "final_context_tokens": 68000, "total_tool_calls": 6},
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "spoor", "n": 1, "model": "m",
         "verdict": "pass", "usd": 0.50, "turns": 6, "seconds": 45.0, "denied": 0,
         "final_context_tokens": 28000, "total_tool_calls": 5},
    ]
    rep3 = build_report(three_arm_runs, expected_tasks=1)
    text3 = format_report(rep3)
    expect(set(rep3["comparisons"]) == {"stock_vs_spoor", "stock_vs_codegraph", "codegraph_vs_spoor"}, f"3-arm comparisons keys wrong: {rep3['comparisons'].keys()}")
    expect(rep3["paired"] == rep3["comparisons"]["stock_vs_spoor"], "paired alias diverged from stock_vs_spoor")
    expect("== paired: stock vs codegraph" in text3 and "== paired: codegraph vs spoor" in text3, f"missing 3-arm sections:\n{text3}")
    expect("final ctx (tok)" in text3, f"missing final ctx (tok) in formatted report:\n{text3}")

    # 8b. spoor-prompt-context arm: listed, client normalization, pairing, and setup path.
    expect("spoor-prompt-context" in ARMS, "spoor-prompt-context missing from ARMS")
    expect(tuple(HELDOUT_ARMS) == ("stock", "spoor", "codegraph"), f"held-out arms changed: {HELDOUT_ARMS}")
    init_pc = {
        "claude_code_version": "1",
        "tools": ["Read", "mcp__spoor__graph", "mcp__spoor__search_code"],
        "skills": ["spoor", "other"],
        "agents": ["a"],
    }
    cl_pc = _client_of(init_pc, "spoor-prompt-context")
    cl_sp = _client_of(init_pc, "spoor")
    expect(
        cl_pc == cl_sp and cl_pc["tools"] == ["Read"] and cl_pc["skills"] == ["other"],
        f"spoor-prompt-context client differs: {cl_pc} vs {cl_sp}",
    )
    pc_runs = [
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "spoor", "n": 1, "model": "m",
         "verdict": "pass", "usd": 0.50, "turns": 6, "seconds": 45.0, "denied": 0,
         "final_context_tokens": 28000, "total_tool_calls": 5},
        {"task": "t1", "corpus": "py", "category": "comprehension", "arm": "spoor-prompt-context", "n": 1,
         "model": "m", "verdict": "pass", "usd": 0.45, "turns": 5, "seconds": 40.0, "denied": 0,
         "final_context_tokens": 27000, "total_tool_calls": 4},
    ]
    rep_pc = build_report(pc_runs, expected_tasks=1)
    expect(
        "spoor_vs_spoor_prompt_context" in rep_pc["comparisons"],
        f"missing spoor_vs_spoor_prompt_context comparison: {rep_pc['comparisons'].keys()}",
    )
    text_pc = format_report(rep_pc)
    expect("== paired: spoor vs spoor-prompt-context" in text_pc, f"missing prompt-context section:\n{text_pc}")

    with tempfile.TemporaryDirectory(prefix="explore-pc-arm-") as td:
        pristine = os.path.join(td, "pristine")
        out_dir = os.path.join(td, "out")
        os.makedirs(pristine)
        os.makedirs(out_dir)
        with open(os.path.join(pristine, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("def AlphaWidget():\n    return 1\n")
        spoor_log = os.path.join(td, "spoor.log")
        claude_log = os.path.join(td, "claude.log")
        stream_path = os.path.join(td, "stream.jsonl")
        with open(stream_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join([
                json.dumps({"type": "system", "subtype": "init", "tools": ["Read"], "skills": [], "claude_code_version": "1"}),
                json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 10}, "content": [{"type": "text", "text": "done"}]}}),
                json.dumps({"type": "result", "total_cost_usd": 0.01, "num_turns": 1, "result": "done"}),
            ]))
        fake_spoor = os.path.join(td, "spoor")
        with open(fake_spoor, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{spoor_log}'\nexit 0\n")
        os.chmod(fake_spoor, 0o755)
        fake_claude = os.path.join(td, "claude")
        with open(fake_claude, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{claude_log}'\ncat >/dev/null\ncat '{stream_path}'\n")
        os.chmod(fake_claude, 0o755)
        pc_task = {
            "id": "unit-pc-arm",
            "corpus": "unit",
            "category": "comprehension",
            "prompt": "p",
            "required_files": ["a.py"],
            "required_symbols": ["AlphaWidget"],
        }
        ns_pc = argparse.Namespace(
            out=out_dir,
            tmp=os.path.join(td, "tmp"),
            claude=fake_claude,
            spoor=fake_spoor,
            spoor_sha256="deadbeef",
            codegraph="",
            model="m",
            effort=None,
            run_usd=1.0,
            timeout=30,
            keep=False,
            no_stream_json=False,
            cache=None,
            no_codegraph_cache=False,
        )
        res_pc = one_run(pc_task, "spoor-prompt-context", 1, ns_pc, pristine, "1.2.3")
        expect(res_pc.get("spoor_version") == "1.2.3" and res_pc.get("spoor_sha256") == "deadbeef",
               f"prompt-context run missing spoor version/sha: {res_pc.get('spoor_version')}, {res_pc.get('spoor_sha256')}")
        called = open(spoor_log, encoding="utf-8").read().splitlines()
        expect(any("setup --agent claude --scope project" in c and "--prompt-context" in c for c in called),
               f"prompt-context setup flag missing: {called}")
        expect(any(c.startswith("index ") for c in called) and any(c.startswith("status ") for c in called),
               f"prompt-context index/status missing: {called}")
        expect(called and called[-1] == "daemon stop", f"prompt-context daemon not stopped: {called}")
        cargs = open(claude_log, encoding="utf-8").read()
        expect("--mcp-config" in cargs and "mcp__spoor__graph" in cargs, f"prompt-context claude args missing MCP config: {cargs}")

    return failures


def _check_tasks(tasks, corpora, trees, per_category, per_corpus):
    """Verify a task set against the real source trees. Returns the number of problems."""
    bad = 0
    seen_ids = set()
    task_bad = 0
    cat_counts = collections.Counter()
    corp_counts = collections.Counter()
    print(f"   {'task':36} {'corpus':12} {'category':14} {'f':>2} {'s':>2} {'h':>2} {'k':>2}  status")
    for task in tasks:
        probs = []
        tid = task["id"]
        corp = task["corpus"]
        cat = task["category"]
        if tid in seen_ids:
            probs.append("duplicate task id")
        seen_ids.add(tid)
        if cat not in CATEGORIES:
            probs.append(f"unknown category {cat!r}")
        if corp not in trees:
            probs.append(f"unknown corpus {corp!r}")
            bad += 1
            task_bad += 1
            print(f"   {tid:36} {corp:12} {cat:14}  -  -  -  -  {'; '.join(probs)}")
            continue
        cat_counts[cat] += 1
        corp_counts[corp] += 1

        prompt = task.get("prompt", "")
        plower = prompt.lower()
        for banned in ("spoor", "no_ignore", "include_noise"):
            if banned in plower:
                probs.append(f"prompt mentions {banned!r}")
        if not prompt.rstrip().endswith(UNIFORM_JSON_INSTRUCTION):
            probs.append("prompt missing uniform JSON instruction suffix")

        files = trees[corp]
        req_files = [normalize_path(p) for p in task.get("required_files", [])]
        req_syms = task.get("required_symbols", [])
        req_hops = task.get("required_hops", [])
        req_facts = task.get("required_facts", [])
        forb_files = [normalize_path(p) for p in task.get("forbidden_files", [])]
        anchors = task.get("verify_anchors", [])

        if not req_files:
            probs.append("no required_files")
        if not req_syms:
            probs.append("no required_symbols")
        if not anchors:
            probs.append("no verify_anchors")

        missing_req_files = [p for p in req_files if p not in files]
        if missing_req_files:
            probs.append(f"missing required_files: {missing_req_files}")
        overlap = sorted(set(req_files) & set(forb_files))
        if overlap:
            probs.append(f"forbidden overlaps required: {overlap}")
        missing_forb = [p for p in forb_files if p not in files]
        if missing_forb:
            probs.append(f"missing forbidden_files: {missing_forb}")

        for anc in anchors:
            ap = normalize_path(anc.get("file", ""))
            at = anc.get("text", "")
            if ap not in files:
                probs.append(f"anchor file missing: {ap}")
            elif not at or at not in files[ap]:
                probs.append(f"anchor text not found in {ap}: {at[:50]!r}")

        req_blob = "\n".join(files[p] for p in req_files if p in files)
        for sym in req_syms:
            tail = _symbol_tail(sym)
            if not word_re(tail).search(req_blob):
                probs.append(f"symbol not found in required_files: {sym}")

        if cat == "call_path":
            if not (3 <= len(req_hops) <= 5):
                probs.append(f"call_path needs 3-5 hops, got {len(req_hops)}")
            for hop in req_hops:
                tail = _symbol_tail(hop)
                if not word_re(tail).search(req_blob):
                    probs.append(f"hop not found in required_files: {hop}")

        if cat in ("debugging", "comprehension") and not req_facts:
            probs.append(f"{cat} task has no required_facts")
        for fact in req_facts:
            expr, is_regex, label = _fact_spec(fact)
            if not _fact_matches(fact, req_blob):
                # Allow verifying facts with `corpus_anchor` when wording paraphrases code.
                anchor_expr = fact.get("corpus_anchor") if isinstance(fact, dict) else None
                if not (anchor_expr and anchor_expr in req_blob):
                    probs.append(f"fact not verifiable in required_files: {label}")

        if cat == "impact":
            target = task.get("target_symbol") or req_syms[0]
            for p in req_files:
                if TEST_PATH_RE.search(p):
                    probs.append(f"impact required_file looks like test path: {p}")
                if p in files and not has_code_reference(p, files[p], target):
                    probs.append(f"impact file lacks non-comment/string code ref to {target}: {p}")

        # Synthetic grader checks per task.
        corpus_keys = set(files)
        g_json = grade_answer(task, _synthetic_complete_json(task), corpus_keys)
        if g_json["verdict"] != "pass" or not g_json["parsed_json"] or g_json["score"] != 1.0:
            probs.append(f"synthetic complete JSON failed: {g_json}")

        g_prose = grade_answer(task, _synthetic_complete_prose(task), corpus_keys)
        if g_prose["verdict"] != "pass" or g_prose["parsed_json"] or g_prose["score"] != 1.0:
            probs.append(f"synthetic complete prose failed: {g_prose}")

        partial_missing_file = {
            "files": req_files[:-1],
            "symbols": req_syms,
            "call_path": req_hops,
            "facts": [_fact_spec(f)[2] for f in req_facts],
        }
        g_pf = grade_answer(task, "```json\n" + json.dumps(partial_missing_file) + "\n```", corpus_keys)
        if g_pf["verdict"] != "fail" or not g_pf["missing_files"]:
            probs.append(f"synthetic missing-file did not fail: {g_pf}")

        partial_missing_sym = {
            "files": req_files,
            "symbols": req_syms[:-1],
            "call_path": [],
            "facts": [_fact_spec(f)[2] for f in req_facts],
        }
        g_ps = grade_answer(task, "```json\n" + json.dumps(partial_missing_sym) + "\n```", corpus_keys)
        if g_ps["verdict"] != "fail":
            probs.append(f"synthetic missing-symbol did not fail: {g_ps}")

        if req_facts:
            partial_missing_fact = {
                "files": req_files,
                "symbols": req_syms,
                "call_path": req_hops,
                "facts": [_fact_spec(f)[2] for f in req_facts[:-1]],
            }
            g_pk = grade_answer(task, "```json\n" + json.dumps(partial_missing_fact) + "\n```", corpus_keys)
            if g_pk["verdict"] != "fail" or not g_pk["missing_facts"]:
                probs.append(f"synthetic missing-fact did not fail: {g_pk}")

        if req_hops:
            partial_rev = {
                "files": req_files,
                "symbols": req_syms,
                "call_path": list(reversed(req_hops)),
                "facts": [_fact_spec(f)[2] for f in req_facts],
            }
            g_rev = grade_answer(task, "```json\n" + json.dumps(partial_rev) + "\n```", corpus_keys)
            if g_rev["verdict"] != "fail" or not g_rev["missing_hops"]:
                probs.append(f"synthetic reversed call_path did not fail: {g_rev}")

        wrong_halluc = {
            "files": req_files + ["does/not/exist/hallucinated.xyz"],
            "symbols": req_syms,
            "call_path": req_hops,
            "facts": [_fact_spec(f)[2] for f in req_facts],
        }
        g_wh = grade_answer(task, "```json\n" + json.dumps(wrong_halluc) + "\n```", corpus_keys)
        if g_wh["verdict"] != "fail" or "does/not/exist/hallucinated.xyz" not in g_wh["invalid_files"]:
            probs.append(f"synthetic hallucinated file did not fail: {g_wh}")

        if forb_files:
            with_forb = {
                "files": req_files + [forb_files[0]],
                "symbols": req_syms,
                "call_path": req_hops,
                "facts": [_fact_spec(f)[2] for f in req_facts],
            }
            g_fb = grade_answer(task, "```json\n" + json.dumps(with_forb) + "\n```", corpus_keys)
            if g_fb["verdict"] != "fail" or forb_files[0] not in g_fb["forbidden_hits"]:
                probs.append(f"synthetic forbidden file did not fail: {g_fb}")

        g_empty = grade_answer(task, "", corpus_keys)
        if g_empty["verdict"] != "fail" or g_empty["score"] != 0.0:
            probs.append(f"synthetic empty answer did not fail: {g_empty}")

        bad += bool(probs)
        task_bad += bool(probs)
        print(
            f"   {tid:36} {corp:12} {cat:14} {len(req_files):2d} {len(req_syms):2d} "
            f"{len(req_hops):2d} {len(req_facts):2d}  {'; '.join(probs) or 'ok'}"
        )

    print(f"\n   {len(tasks) - task_bad}/{len(tasks)} tasks check pass; "
          f"categories={dict(sorted(cat_counts.items()))}; corpora={dict(sorted(corp_counts.items()))}")
    if any(cat_counts[c] != per_category for c in CATEGORIES):
        bad += 1
        print(f"   ERROR: expected {per_category} tasks per category, got {dict(cat_counts)}")
    if any(corp_counts[c] != per_corpus for c in corpora):
        bad += 1
        print(f"   ERROR: expected {per_corpus} tasks per corpus, got {dict(corp_counts)}")
    return bad


def cmd_check(args):
    manifest = load_manifest()
    corpora = manifest["corpora"]
    tasks = manifest["tasks"]
    subsets = manifest.get("subsets", {})

    bad = 0
    print("== corpora")
    trees = {}
    langs = set()
    for name, meta in corpora.items():
        lang = str(meta.get("language", "")).lower()
        langs.add(lang)
        root = fetch(name, meta, args.cache)
        files, total_bytes = scan_corpus(root)
        unpacked_mb = total_bytes / (1024 * 1024)
        trees[name] = files
        probs = []
        if len(files) < MIN_SEARCHABLE_FILES:
            probs.append(f"only {len(files)} searchable files (< {MIN_SEARCHABLE_FILES})")
        if unpacked_mb > MAX_UNPACKED_MB:
            probs.append(f"{unpacked_mb:.1f} MB unpacked (> {MAX_UNPACKED_MB:.0f} MB)")
        bad += bool(probs)
        status = "; ".join(probs) or "ok"
        print(f"   {name:16} {lang:12} {len(files):6d} files  {unpacked_mb:6.1f} MB  {status}")

    missing_langs = [l for l in REQUIRED_LANGS if l not in langs]
    if missing_langs:
        bad += 1
        print(f"   ERROR: missing required languages: {', '.join(missing_langs)}")
    if len(corpora) != 4:
        bad += 1
        print(f"   ERROR: expected 4 corpora, found {len(corpora)}")

    print("\n== tasks (tuned)")
    bad += _check_tasks(tasks, corpora, trees, per_category=5, per_corpus=5)

    print("\n== tasks (heldout)")
    held = load_manifest("heldout")["tasks"]
    bad += _check_tasks(held, corpora, trees, per_category=5, per_corpus=5)
    # A task about code that a tuned or retired task also needs would not be new to spoor.
    known_files = {(t["corpus"], p) for t in known_tasks() for p in t["required_files"]}
    for t in held:
        shared = [p for p in t["required_files"] if (t["corpus"], p) in known_files]
        if shared:
            bad += 1
            print(f"   ERROR: {t['id']} requires files of tuned or retired tasks: {shared}")

    print("\n== subsets")
    task_by_id = {t["id"]: t for t in tasks}
    for sname, sids in subsets.items():
        unknown = [i for i in sids if i not in task_by_id]
        dups = [i for i, c in collections.Counter(sids).items() if c > 1]
        sprob = []
        if unknown:
            sprob.append(f"unknown: {unknown}")
        if dups:
            sprob.append(f"duplicates: {dups}")
        if sname == "smoke4":
            scats = {task_by_id[i]["category"] for i in sids if i in task_by_id}
            scorps = {task_by_id[i]["corpus"] for i in sids if i in task_by_id}
            if len(sids) != 4 or len(scats) != 4 or len(scorps) != 4:
                sprob.append(f"smoke4 must cover 4 corpora and 4 categories (got {len(scorps)} corpora, {len(scats)} categories)")
        bad += bool(sprob)
        print(f"   {sname:16} {len(sids)} tasks  {'; '.join(sprob) or 'ok'}")
    if "smoke4" not in subsets:
        bad += 1
        print("   ERROR: missing required subset 'smoke4'")

    print("\n== self-tests")
    st_failures = _run_self_tests()
    if st_failures:
        bad += len(st_failures)
        for msg in st_failures:
            print(f"   FAIL: {msg}")
    else:
        print("   grader, agent_env, cli_isolation, stream_json, run_writer, check_tmp_space, same_context, report, adr0010_gate, regrade: ok")

    return 1 if bad else 0


# ---- regrade ($0) ----------------------------------------------------------

def cmd_regrade(args):
    out_dir = args.out
    if not os.path.isdir(out_dir):
        print(f"no runs in {out_dir}")
        return 1
    manifest = load_manifest(args.set)
    selected = _filter_tasks(
        manifest,
        getattr(args, "task", None),
        getattr(args, "subset", None),
        getattr(args, "category", None),
        getattr(args, "corpus", None),
    )
    task_by_id = {t["id"]: t for t in selected}
    entries = []
    for name in sorted(os.listdir(out_dir)):
        if not name.endswith(".json") or name == "summary.json":
            continue
        path = os.path.join(out_dir, name)
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        if isinstance(run, dict) and run.get("task") in task_by_id:
            entries.append((path, run))
    if not entries:
        print(f"no runs matching filters in {out_dir}")
        return 1

    needed_corpora = sorted({task_by_id[r["task"]]["corpus"] for _, r in entries})
    corpus_sets = {}
    for cname in needed_corpora:
        root = fetch(cname, manifest["corpora"][cname], args.cache)
        files, _ = scan_corpus(root)
        corpus_sets[cname] = set(files)

    changes = []
    regraded_runs = []
    for path, run in entries:
        task = task_by_id[run["task"]]
        if run.get("verdict") == "error" or "error" in run:
            regraded_runs.append(run)
            continue
        old_verdict = run.get("verdict")
        new_grade = grade_answer(task, run.get("answer"), corpus_sets[task["corpus"]])
        updated = dict(run)
        updated["grade"] = new_grade
        updated["verdict"] = new_grade["verdict"]
        if updated["verdict"] != old_verdict:
            changes.append((run["task"], run.get("arm", "?"), run.get("n", 1), old_verdict, updated["verdict"]))
        if args.write:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(updated, fh, indent=1, ensure_ascii=False)
            os.replace(tmp, path)
        regraded_runs.append(updated)

    mode_label = "written" if args.write else "dry-run"
    print(f"== regrade ({len(regraded_runs)} runs, {len(changes)} verdict changes, {mode_label})")
    for tid, arm, n, old_v, new_v in changes:
        print(f"   {tid}.{arm}.{n}: {old_v} -> {new_v}")
    if not changes:
        print("   no verdict changes")
    print()

    report = build_report(regraded_runs, tasks_meta=manifest["tasks"], expected_tasks=len(task_by_id))
    # The gate is about the whole set, so a filtered report leaves it out.
    if len(task_by_id) == len(manifest["tasks"]) and {r["arm"] for r in regraded_runs} >= set(HELDOUT_ARMS):
        report["adr0010_gate"] = adr0010_gate(regraded_runs, manifest["tasks"], args.set)
    print(format_report(report))
    json_out = getattr(args, "json", None)
    if json_out:
        out_path = os.path.abspath(json_out)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, out_path)
    return 0


# ---- CLI -------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    default_cache = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "spoor-bench")
    default_out = os.path.join(os.path.dirname(HERE), "evals", "results", "explore")

    c = sub.add_parser("check", help="verify corpora, tasks, grader, and self-tests ($0)")
    r = sub.add_parser("run", help="run paired stock / spoor / codegraph evaluation; spends tokens")
    p = sub.add_parser("report", help="summarize saved evaluation runs")
    rg = sub.add_parser("regrade", help="re-grade saved runs against current grader/manifest ($0)")

    r.add_argument("--model", required=True, help="model for claude --model")
    r.add_argument("--effort", default=None, help="optional effort level forwarded to claude --effort")
    r.add_argument("--max-usd", type=float, required=True, help="do not start runs that could exceed this total")
    r.add_argument("--run-usd", type=float, default=2.0, help="per-run budget cap (default 2)")
    r.add_argument("--runs", type=int, default=1, help="runs per task and arm (default 1)")
    r.add_argument(
        "--arm",
        nargs="+",
        choices=ARMS,
        default=None,
        help=(
            "arms to run: stock, spoor, codegraph, spoor-prompt-context, cbm, semble, serena, lsp "
            "(default: stock spoor; all three gate arms with --set heldout)"
        ),
    )
    r.add_argument("--jobs", type=int, default=3, help="concurrent runs (default 3)")
    r.add_argument("--timeout", type=int, default=1200, help="seconds per run (default 1200)")
    r.add_argument("--tmp", default=None, help="temporary directory for isolated run copies")
    r.add_argument("--keep", action="store_true", help="keep temporary run directories")
    r.add_argument("--claude", default="claude", help="Claude Code binary")
    r.add_argument("--spoor", default="spoor", help="spoor binary, for --arm spoor or spoor-prompt-context")
    r.add_argument("--codegraph", default="codegraph", help="CodeGraph binary, for --arm codegraph")
    r.add_argument("--cbm", default=None, help="codebase-memory-mcp binary, for --arm cbm")
    r.add_argument("--semble", default=None, help="Semble binary, for --arm semble")
    r.add_argument("--serena", default=None, help="Serena binary, for --arm serena")
    r.add_argument(
        "--rivals-dir",
        default=DEFAULT_RIVALS_DIR,
        help=f"directory with provisioned rival binaries and caches (default {DEFAULT_RIVALS_DIR})",
    )
    r.add_argument(
        "--no-codegraph-cache",
        action="store_true",
        help="rebuild .codegraph/ from scratch per run instead of reusing cached corpus index",
    )
    r.add_argument(
        "--no-stream-json",
        action="store_true",
        help="use --output-format json instead of stream-json --verbose (omits final_context_tokens and tool_calls)",
    )

    p.add_argument("--json", default=None, metavar="OUT", help="write structured report JSON to OUT")
    rg.add_argument("--json", default=None, metavar="OUT", help="write regraded report JSON to OUT")
    rg.add_argument("--write", action="store_true", help="update saved JSON files atomically in place")

    for s in (c, r, rg):
        s.add_argument("--cache", default=default_cache, help=f"corpus archive cache directory (default {default_cache})")
    for s in (r, p, rg):
        s.add_argument("--set", choices=TASK_SETS, default="tuned", help="task set (default tuned)")
        s.add_argument("--out", default=None, help="results directory (default evals/results/explore[-heldout])")
        s.add_argument("--task", nargs="+", metavar="ID", help="only these task IDs")
        s.add_argument("--subset", default=None, help="named subset from explore_tasks.json (e.g. smoke4)")
        s.add_argument("--category", nargs="+", choices=CATEGORIES, help="only these task categories")
        s.add_argument("--corpus", nargs="+", metavar="NAME", help="only these corpora")

    args = ap.parse_args()
    if args.cmd != "check" and args.out is None:
        args.out = default_out + ("-heldout" if args.set == "heldout" else "")
    return {"check": cmd_check, "run": cmd_run, "report": cmd_report, "regrade": cmd_regrade}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
