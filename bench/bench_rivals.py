#!/usr/bin/env python3
"""Reproducible non-LLM rival benchmark harness (issue #41, ADR-0009 §3).

Measures items 1-3 across spoor and four rivals on the pinned corpora from
bench/explore_tasks.json (0 LLM tokens):

  1. Always-loaded MCP schema overhead (tools/list + initialize.instructions).
  2. Cold index build time, disk footprint, and in-repo dotfile pollution.
  3. Warm query latency (median of N runs after warmup) over a persistent
     stdio MCP/LSP session per corpus, plus per-call output bytes/tokens and
     expected-file hit verification.

Rivals:
  - spoor                (warm `spoor mcp` stdio backed by daemon)
  - codegraph            (tree-sitter symbol/relationship graph; MCP + repo .codegraph/)
  - codebase-memory-mcp  (tree-sitter knowledge graph MCP)
  - semble               (Model2Vec + BM25 hybrid semantic search MCP)
  - serena               (LSP-backed coding-agent MCP; both tools & repl schemas)
  - lsp                  (pyright-langserver, gopls, typescript-language-server,
                          rust-analyzer over stdio)

Binary paths can be overridden via environment variables:
  CODEGRAPH_BIN, CBM_BIN, SEMBLE_BIN, SERENA_BIN, PYRIGHT_BIN, GOPLS_BIN,
  TSLS_BIN, RUST_ANALYZER_BIN
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import queue
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MANIFEST_PATH = HERE / "explore_tasks.json"

# Exact verified anchors in the four pinned corpora from bench/explore_tasks.json.
# LSP positions use 1-based line and 0-based UTF-8 column (converted to 0-based line on send).
QUERIES: dict[str, dict[str, dict[str, Any]]] = {
    "django": {
        "anchor_file": "django/core/handlers/wsgi.py",
        "def": {
            "symbol": "WSGIHandler",
            "expect_files": ["django/core/handlers/wsgi.py"],
            "min_hits": 1,
        },
        "callers": {
            "symbol": "constant_time_compare",
            "file": "django/utils/crypto.py",
            "line": 65,
            "col": 4,
            "expect_files": [
                "django/contrib/auth/__init__.py",
                "django/contrib/auth/hashers.py",
                "django/contrib/auth/tokens.py",
                "django/core/signing.py",
                "django/middleware/csrf.py",
            ],
            "min_hits": 4,
        },
        "explore": {
            "symbol": "MigrationExecutor",
            "file": "django/db/migrations/executor.py",
            "line": 10,
            "col": 6,
            "expect_files": ["django/db/migrations/executor.py"],
            "min_hits": 1,
        },
        "search": {
            "query": "InvalidMigrationPlan",
            "expect_files": ["django/db/migrations/executor.py"],
            "min_hits": 1,
        },
    },
    "hugo": {
        "anchor_file": "hugolib/hugo_sites.go",
        "def": {
            "symbol": "HugoSites",
            "expect_files": ["hugolib/hugo_sites.go"],
            "min_hits": 1,
        },
        "callers": {
            "symbol": "MakePathRelative",
            "file": "hugolib/filesystems/basefs.go",
            "line": 356,
            "col": 28,
            "expect_files": [
                "commands/server.go",
                "internal/js/esbuild/resolve.go",
                "tpl/openapi/openapi3/openapi3.go",
                "resources/resource_transformers/tocss/dartsass/transform.go",
            ],
            "min_hits": 3,
        },
        "explore": {
            "symbol": "HugoSites",
            "file": "hugolib/hugo_sites.go",
            "line": 64,
            "col": 5,
            "expect_files": ["hugolib/hugo_sites.go"],
            "min_hits": 1,
        },
        "search": {
            "query": "cleanDestinationDir",
            "expect_files": ["commands/hugobuilder.go"],
            "min_hits": 1,
        },
    },
    "typeorm": {
        "anchor_file": "packages/typeorm/src/data-source/DataSource.ts",
        "def": {
            "symbol": "DataSource",
            "expect_files": ["packages/typeorm/src/data-source/DataSource.ts"],
            "min_hits": 1,
        },
        "callers": {
            "symbol": "shorten",
            "file": "packages/typeorm/src/util/StringUtils.ts",
            "line": 80,
            "col": 16,
            "expect_files": [
                "packages/typeorm/src/driver/DriverUtils.ts",
                "packages/typeorm/src/metadata/EntityMetadata.ts",
            ],
            "min_hits": 2,
        },
        "explore": {
            "symbol": "EntityPersistExecutor",
            "file": "packages/typeorm/src/persistence/EntityPersistExecutor.ts",
            "line": 20,
            "col": 13,
            "expect_files": ["packages/typeorm/src/persistence/EntityPersistExecutor.ts"],
            "min_hits": 1,
        },
        "search": {
            "query": "OptimisticLockVersionMismatchError",
            "expect_files": ["packages/typeorm/src/error/OptimisticLockVersionMismatchError.ts"],
            "min_hits": 1,
        },
    },
    "ruff": {
        "anchor_file": "crates/ruff_linter/src/linter.rs",
        "def": {
            "symbol": "check_path",
            "expect_files": ["crates/ruff_linter/src/linter.rs"],
            "min_hits": 1,
        },
        "callers": {
            "symbol": "resolve_root_settings",
            "file": "crates/ruff_workspace/src/resolver.rs",
            "line": 451,
            "col": 7,
            "expect_files": [
                "crates/ruff/src/resolve.rs",
                "crates/ruff_server/src/session/index/ruff_settings.rs",
            ],
            "min_hits": 2,
        },
        "explore": {
            "symbol": "LinterSettings",
            "file": "crates/ruff_linter/src/settings/mod.rs",
            "line": 213,
            "col": 11,
            "expect_files": ["crates/ruff_linter/src/settings/mod.rs"],
            "min_hits": 1,
        },
        "search": {
            "query": "NoqaMapping",
            "expect_files": ["crates/ruff_linter/src/noqa.rs"],
            "min_hits": 1,
        },
    },
}


def approx_tokens(nbytes: int) -> int:
    return math.ceil(nbytes / 4)


def dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            fp = Path(root) / name
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                pass
    return total


def find_bin(env_var: str, candidates: list[str], work_dir: Path) -> str | None:
    if os.environ.get(env_var):
        return os.environ[env_var]
    for cand in candidates:
        p = Path(cand)
        if p.is_absolute() and p.is_file() and os.access(p, os.X_OK):
            return str(p)
        wp = work_dir / cand
        if wp.is_file() and os.access(wp, os.X_OK):
            return str(wp)
        which = shutil.which(cand)
        if which:
            return which
    return None


def resolve_rust_analyzer(work_dir: Path) -> str | None:
    if os.environ.get("RUST_ANALYZER_BIN"):
        return os.environ["RUST_ANALYZER_BIN"]
    if shutil.which("rustup"):
        try:
            r = subprocess.run(["rustup", "which", "rust-analyzer"], capture_output=True, text=True, timeout=10)
            p = r.stdout.strip()
            if r.returncode == 0 and p and Path(p).is_file():
                return p
        except Exception:
            pass
    return find_bin("RUST_ANALYZER_BIN", ["rust-analyzer", "/opt/cargo/bin/rust-analyzer"], work_dir)


def resolve_bins(spoor_bin: str, work_dir: Path) -> dict[str, str | None]:
    return {
        "spoor": str(Path(spoor_bin).resolve()),
        "codegraph": find_bin("CODEGRAPH_BIN", ["codegraph"], work_dir),
        "cbm": find_bin("CBM_BIN", ["cbm/codebase-memory-mcp", "codebase-memory-mcp"], work_dir),
        "semble": find_bin("SEMBLE_BIN", ["venv-semble/bin/semble", "semble"], work_dir),
        "serena": find_bin("SERENA_BIN", ["venv-serena/bin/serena", "serena"], work_dir),
        "pyright": find_bin("PYRIGHT_BIN", ["node/node_modules/.bin/pyright-langserver", "pyright-langserver"], work_dir),
        "gopls": find_bin("GOPLS_BIN", ["bin/gopls", "gopls"], work_dir),
        "tsls": find_bin("TSLS_BIN", ["node/node_modules/.bin/typescript-language-server", "typescript-language-server"], work_dir),
        "rust_analyzer": resolve_rust_analyzer(work_dir),
    }


def ensure_corpora(work_dir: Path, names: list[str]) -> dict[str, Path]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    base = work_dir / "corpora"
    base.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name in names:
        info = manifest["corpora"][name]
        dest = base / name
        if dest.is_dir() and any(dest.iterdir()):
            out[name] = dest
            continue
        tar_path = base / f"{name}.tar.gz"
        print(f"Downloading {name} from {info['url']} ...", flush=True)
        urllib.request.urlretrieve(info["url"], tar_path)
        h = hashlib.sha256()
        with tar_path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != info["sha256"]:
            raise RuntimeError(f"sha256 mismatch for {name}: {h.hexdigest()} != {info['sha256']}")
        tmp_ex = base / f".extract-{name}"
        if tmp_ex.exists():
            shutil.rmtree(tmp_ex)
        tmp_ex.mkdir(parents=True)
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(tmp_ex, filter="data")
        (tmp_ex / info["root"]).rename(dest)
        tmp_ex.rmdir()
        tar_path.unlink()
        out[name] = dest
    return out


class StdioJsonRpc:
    """Line-delimited JSON-RPC client (MCP stdio)."""

    def __init__(self, cmd: list[str], env: dict[str, str], cwd: str | None = None, name: str = "mcp"):
        self.name = name
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
            bufsize=-1,
        )
        self._id = 0
        self._q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._t_out = threading.Thread(target=self._read_stdout, daemon=True)
        self._t_err = threading.Thread(target=self._read_stderr, daemon=True)
        self._t_out.start()
        self._t_err.start()

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                self._q.put(json.loads(line))
            except Exception:
                continue
        self._q.put(None)

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for raw in self.proc.stderr:
            if len(self._stderr_lines) < 200:
                self._stderr_lines.append(raw.decode("utf-8", errors="replace").rstrip())

    def send(self, obj: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        data = (json.dumps(obj) + "\n").encode("utf-8")
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        self._id += 1
        rid = self._id
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"{self.name}: timeout waiting for {method} (id={rid}); stderr={' | '.join(self._stderr_lines[-5:])}")
            try:
                msg = self._q.get(timeout=rem)
            except queue.Empty:
                raise TimeoutError(f"{self.name}: timeout waiting for {method} (id={rid}); stderr={' | '.join(self._stderr_lines[-5:])}")
            if msg is None:
                raise RuntimeError(f"{self.name}: EOF waiting for {method}; stderr={' | '.join(self._stderr_lines[-10:])}")
            if msg.get("id") == rid:
                return msg

    def initialize(self, timeout: float = 60.0) -> dict[str, Any]:
        res = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "spoor-bench-rivals", "version": "1.0"},
            },
            timeout=timeout,
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        return res

    def call_tool(self, name: str, arguments: dict[str, Any], timeout: float = 30.0) -> tuple[float, dict[str, Any], int]:
        t0 = time.perf_counter()
        res = self.request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        ms = (time.perf_counter() - t0) * 1000.0
        result_obj = res.get("result", res.get("error", {}))
        # Measure the text payload returned to the model (exact UTF-8 bytes of content texts, or JSON fallback).
        if isinstance(result_obj, dict) and isinstance(result_obj.get("content"), list):
            text_parts = [c.get("text", "") for c in result_obj["content"] if isinstance(c, dict)]
            out_bytes = len("\n".join(text_parts).encode("utf-8"))
        else:
            out_bytes = len(json.dumps(result_obj, separators=(",", ":")).encode("utf-8"))
        return ms, res, out_bytes

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class LspClient:
    """Content-Length framed JSON-RPC client for stdio LSP servers."""

    def __init__(self, cmd: list[str], env: dict[str, str], cwd: str, name: str = "lsp"):
        self.name = name
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
            bufsize=-1,
        )
        self._id = 0
        self._q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._progress: dict[Any, str] = {}
        self._progress_lock = threading.Lock()
        self._last_progress = time.monotonic()
        self._t_out = threading.Thread(target=self._read_stdout, daemon=True)
        self._t_err = threading.Thread(target=self._read_stderr, daemon=True)
        self._t_out.start()
        self._t_err.start()

    def _read_exact(self, stream, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = stream.read(n - len(buf))
            if not chunk:
                return b""
            buf.extend(chunk)
        return bytes(buf)

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        stream = self.proc.stdout
        while True:
            headers: dict[str, str] = {}
            while True:
                line = stream.readline()
                if not line:
                    self._q.put(None)
                    return
                if line in (b"\r\n", b"\n"):
                    break
                if b":" in line:
                    k, v = line.decode("ascii", errors="replace").split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            cl_str = headers.get("content-length")
            if not cl_str:
                continue
            body = self._read_exact(stream, int(cl_str))
            if not body:
                self._q.put(None)
                return
            try:
                msg = json.loads(body.decode("utf-8", errors="replace"))
            except Exception:
                continue
            if msg.get("method") == "$/progress":
                params = msg.get("params") or {}
                tok = params.get("token")
                kind = (params.get("value") or {}).get("kind", "")
                with self._progress_lock:
                    self._last_progress = time.monotonic()
                    if kind == "begin":
                        self._progress[tok] = (params.get("value") or {}).get("title", "")
                    elif kind == "end":
                        self._progress.pop(tok, None)
                continue
            if msg.get("method") in ("window/workDoneProgress/create", "workspace/configuration", "client/registerCapability"):
                # Acknowledge server-initiated requests immediately so servers never stall.
                if "id" in msg:
                    if msg["method"] == "workspace/configuration":
                        items = msg.get("params", {}).get("items", [])
                        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": [{} for _ in items]})
                    else:
                        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": None})
                continue
            self._q.put(msg)

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for raw in self.proc.stderr:
            if len(self._stderr_lines) < 200:
                self._stderr_lines.append(raw.decode("utf-8", errors="replace").rstrip())

    def _send(self, obj: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        body = json.dumps(obj).encode("utf-8")
        frame = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
        self.proc.stdin.write(frame)
        self.proc.stdin.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict[str, Any], timeout: float = 30.0) -> tuple[float, dict[str, Any], int]:
        self._id += 1
        rid = self._id
        t0 = time.perf_counter()
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"{self.name}: timeout on {method}; stderr={' | '.join(self._stderr_lines[-5:])}")
            try:
                msg = self._q.get(timeout=rem)
            except queue.Empty:
                raise TimeoutError(f"{self.name}: timeout on {method}; stderr={' | '.join(self._stderr_lines[-5:])}")
            if msg is None:
                raise RuntimeError(f"{self.name}: EOF on {method}; stderr={' | '.join(self._stderr_lines[-10:])}")
            if msg.get("id") == rid:
                ms = (time.perf_counter() - t0) * 1000.0
                out_bytes = len(json.dumps(msg.get("result", msg.get("error", {})), separators=(",", ":")).encode("utf-8"))
                return ms, msg, out_bytes

    def active_progress(self) -> list[str]:
        with self._progress_lock:
            return list(self._progress.values())

    def close(self) -> None:
        try:
            self.request("shutdown", {}, timeout=3.0)
            self.notify("exit", {})
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def tool_text(resp: dict[str, Any]) -> str:
    res = resp.get("result")
    if isinstance(res, dict) and isinstance(res.get("content"), list):
        return "\n".join(c.get("text", "") for c in res["content"] if isinstance(c, dict))
    return json.dumps(resp, ensure_ascii=False)


def check_hit(text: str, expect_files: list[str], min_hits: int, allow_dotted: bool = False) -> tuple[bool, int, list[str]]:
    norm = text.replace("\\", "/")
    found: list[str] = []
    for f in expect_files:
        if f in norm:
            found.append(f)
            continue
        if allow_dotted:
            mod = re.sub(r"\.(py|go|ts|tsx|js|jsx|rs)$", "", f)
            mod = re.sub(r"/__init__$", "", mod)
            dotted = mod.replace("/", ".")
            if re.search(rf"(?:^|[.\s\"'`(/]){re.escape(dotted)}(?:$|[.\s\"'`)/:])", norm):
                found.append(f)
                continue
            if f.endswith(".go") and "/" in f:
                pkg = os.path.dirname(f).replace("/", ".")
                if re.search(rf"(?:^|[.\s\"'`(/]){re.escape(pkg)}\.[A-Za-z_]", norm):
                    found.append(f)
                    continue
    return len(found) >= min_hits, len(found), found


def measure_stats(samples: list[tuple[float, int, bool, int, str | None]]) -> dict[str, Any]:
    if not samples:
        return {"status": "error", "error": "no samples"}
    times = [s[0] for s in samples]
    bytes_list = [s[1] for s in samples]
    last_hit, last_found, last_err = samples[-1][2], samples[-1][3], samples[-1][4]
    return {
        "status": "ok" if last_err is None else "error",
        "median_ms": round(statistics.median(times), 2),
        "min_ms": round(min(times), 2),
        "max_ms": round(max(times), 2),
        "output_bytes": int(statistics.median(bytes_list)),
        "output_tokens": approx_tokens(int(statistics.median(bytes_list))),
        "hit": last_hit,
        "hits_found": last_found,
        **({"error": last_err} if last_err else {}),
    }


def snapshot_top(repo: Path) -> set[str]:
    return {p.name for p in repo.iterdir()}


def clean_pollution(repo: Path, before: set[str]) -> tuple[list[str], int]:
    added: list[str] = []
    added_bytes = 0
    for p in repo.iterdir():
        if p.name not in before:
            added.append(p.name)
            added_bytes += dir_bytes(p)
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                try:
                    p.unlink()
                except OSError:
                    pass
    return sorted(added), added_bytes


def measure_schemas(bins: dict[str, str | None], work_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    tmp = work_dir / "schema-probe"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)

    def probe(key: str, cmd: list[str], extra_env: dict[str, str], call_initial: bool = False) -> None:
        env = os.environ.copy()
        env.update(extra_env)
        c = StdioJsonRpc(cmd, env, name=key)
        try:
            init = c.initialize(timeout=60.0)
            tl = c.request("tools/list", {}, timeout=30.0)
            tools = tl.get("result", {}).get("tools", [])
            tl_bytes = len(json.dumps(tl.get("result", {}), separators=(",", ":")).encode("utf-8"))
            inst = (init.get("result", {}).get("instructions") or "")
            inst_bytes = len(inst.encode("utf-8"))
            entry: dict[str, Any] = {
                "server_info": init.get("result", {}).get("serverInfo"),
                "tool_count": len(tools),
                "tools": [t["name"] for t in tools],
                "tools_list_bytes": tl_bytes,
                "tools_list_tokens": approx_tokens(tl_bytes),
                "instructions_bytes": inst_bytes,
                "instructions_tokens": approx_tokens(inst_bytes),
                "total_bytes": tl_bytes + inst_bytes,
                "total_tokens": approx_tokens(tl_bytes + inst_bytes),
            }
            if call_initial:
                _, ii, ii_bytes = c.call_tool("initial_instructions", {}, timeout=30.0)
                entry["initial_instructions_bytes"] = ii_bytes
                entry["initial_instructions_tokens"] = approx_tokens(ii_bytes)
                entry["total_with_initial_bytes"] = tl_bytes + inst_bytes + ii_bytes
                entry["total_with_initial_tokens"] = approx_tokens(tl_bytes + inst_bytes + ii_bytes)
            out[key] = entry
        finally:
            c.close()

    rt = tmp / "spoor-rt"
    rt.mkdir(mode=0o700)
    probe("spoor", [bins["spoor"], "mcp"], {"SPOOR_CACHE_DIR": str(tmp / "spoor-cache"), "SPOOR_RUNTIME_DIR": str(rt)})

    if bins["codegraph"]:
        cg_dir = tmp / "codegraph-probe"
        cg_dir.mkdir()
        probe(
            "codegraph",
            [bins["codegraph"], "serve", "--mcp", "--no-telemetry", "--path", str(cg_dir)],
            {
                "CODEGRAPH_TELEMETRY": "0",
                "DO_NOT_TRACK": "1",
                "CODEGRAPH_NO_UPDATE_CHECK": "1",
            },
        )

    if bins["cbm"]:
        cbm_home = tmp / "cbm-home"
        cbm_home.mkdir()
        probe("codebase-memory-mcp", [bins["cbm"]], {"HOME": str(cbm_home), "XDG_CACHE_HOME": str(tmp / "cbm-cache"), "XDG_DATA_HOME": str(tmp / "cbm-data")})

    if bins["semble"]:
        sem_home = tmp / "semble-home"
        sem_home.mkdir()
        probe(
            "semble",
            [bins["semble"]],
            {"HOME": str(sem_home), "SEMBLE_CACHE_LOCATION": str(tmp / "semble-cache"), "HF_HOME": str(work_dir / "hf-home")},
        )

    if bins["serena"]:
        ser_home = tmp / "serena-home"
        ser_home.mkdir()
        ser_env = {
            "HOME": str(ser_home),
            "PATH": f"{work_dir / 'bin'}:{work_dir / 'node/node_modules/.bin'}:{os.environ['PATH']}",
        }
        probe("serena-claude-repl", [bins["serena"], "start-mcp-server", "--context", "claude-code", "--agent-interface", "repl", "--enable-web-dashboard", "False"], ser_env, call_initial=True)
        probe("serena-claude-tools", [bins["serena"], "start-mcp-server", "--context", "claude-code", "--agent-interface", "tools", "--enable-web-dashboard", "False"], ser_env, call_initial=True)

    out["lsp"] = {
        "note": "Claude Code built-in LSP tool (no external MCP server); backend servers benchmarked directly over stdio."
    }
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def bench_spoor(spoor_bin: str, corpus: str, repo: Path, state_dir: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    cache_dir = state_dir / "cache"
    rt_dir = state_dir / "rt"
    cache_dir.mkdir(parents=True, exist_ok=True)
    rt_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(rt_dir, 0o700)
    env = os.environ.copy()
    env["SPOOR_CACHE_DIR"] = str(cache_dir)
    env["SPOOR_RUNTIME_DIR"] = str(rt_dir)

    before = snapshot_top(repo)
    t0 = time.perf_counter()
    p = subprocess.run([spoor_bin, "index", str(repo)], env=env, capture_output=True, text=True, timeout=idx_timeout)
    cold_ms = (time.perf_counter() - t0) * 1000.0
    if p.returncode != 0:
        return {"index": {"status": "error", "error": p.stderr[:300]}, "queries": {}}
    # Ensure daemon is attached before timing warm MCP queries (matches real agent session).
    subprocess.run([spoor_bin, "status", str(repo)], env=env, capture_output=True, text=True, timeout=30)
    disk_bytes = dir_bytes(cache_dir)
    added, added_bytes = clean_pollution(repo, before)

    q = QUERIES[corpus]
    client = StdioJsonRpc([spoor_bin, "mcp"], env, name=f"spoor-{corpus}")
    results: dict[str, Any] = {}
    try:
        client.initialize(timeout=30.0)
        specs = [
            ("def", "graph", {"mode": "def", "path": str(repo), "target": q["def"]["symbol"]}, q["def"]),
            ("callers", "graph", {"mode": "callers", "path": str(repo), "target": q["callers"]["symbol"]}, q["callers"]),
            ("explore", "graph", {"mode": "explore", "path": str(repo), "target": q["explore"]["symbol"]}, q["explore"]),
            ("search", "search_code", {"pattern": q["search"]["query"], "path": str(repo), "fixed": True}, q["search"]),
        ]
        for qname, tool, args, meta in specs:
            for _ in range(warmup):
                client.call_tool(tool, args, timeout=q_timeout)
            samples = []
            for _ in range(runs):
                ms, resp, ob = client.call_tool(tool, args, timeout=q_timeout)
                is_err = bool(resp.get("result", {}).get("isError")) or ("error" in resp)
                txt = tool_text(resp)
                hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"])
                samples.append((ms, ob, hit, nfound, txt[:200] if is_err else None))
            results[qname] = measure_stats(samples)
    finally:
        client.close()
        subprocess.run([spoor_bin, "daemon", "stop"], env=env, capture_output=True, text=True, timeout=15)

    return {
        "index": {
            "status": "ok",
            "cold_build_ms": round(cold_ms, 1),
            "disk_bytes": disk_bytes + added_bytes,
            "repo_pollution": added,
        },
        "queries": results,
    }


def _stop_codegraph_daemon(repo: Path) -> None:
    pid_path = repo / ".codegraph" / "daemon.pid"
    if not pid_path.is_file():
        return
    try:
        raw = pid_path.read_text(encoding="utf-8").strip()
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


def bench_codegraph(codegraph_bin: str, corpus: str, repo: Path, state_dir: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    env = os.environ.copy()
    env.update({
        "CODEGRAPH_TELEMETRY": "0",
        "DO_NOT_TRACK": "1",
        "CODEGRAPH_NO_UPDATE_CHECK": "1",
    })
    # CodeGraph 1.6.7 exposes only codegraph_explore by default; its optional
    # MCP toolset lets us measure the documented node/search/callers/explore
    # queries over the same session. Schema overhead above stays default.
    query_env = dict(env)
    query_env["CODEGRAPH_MCP_TOOLS"] = "explore,search,callers,node"

    _stop_codegraph_daemon(repo)
    shutil.rmtree(repo / ".codegraph", ignore_errors=True)
    before = snapshot_top(repo)
    t0 = time.perf_counter()
    try:
        p = subprocess.run(
            [codegraph_bin, "init", "--yes", "--local-only", str(repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=idx_timeout,
        )
        if p.returncode != 0:
            added, _ = clean_pollution(repo, before)
            return {"index": {"status": "error", "error": (p.stderr or p.stdout)[:300], "repo_pollution": added}, "queries": {}}
        s = subprocess.run(
            [codegraph_bin, "sync", str(repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=idx_timeout,
        )
        if s.returncode != 0:
            added, _ = clean_pollution(repo, before)
            return {"index": {"status": "error", "error": (s.stderr or s.stdout)[:300], "repo_pollution": added}, "queries": {}}
        cold_ms = (time.perf_counter() - t0) * 1000.0
        root_before = snapshot_top(repo)
        added = sorted(name for name in root_before if name not in before)
        disk_bytes = dir_bytes(repo / ".codegraph")

        q = QUERIES[corpus]
        client = StdioJsonRpc(
            [codegraph_bin, "serve", "--mcp", "--no-telemetry", "--path", str(repo)],
            query_env,
            name=f"codegraph-{corpus}",
        )
        results: dict[str, Any] = {}
        try:
            client.initialize(timeout=60.0)
            specs = [
                ("def", "codegraph_node", {"symbol": q["def"]["symbol"], "projectPath": str(repo)}, q["def"]),
                ("callers", "codegraph_callers", {"symbol": q["callers"]["symbol"], "file": q["callers"]["file"], "projectPath": str(repo)}, q["callers"]),
                ("explore", "codegraph_explore", {"query": q["explore"]["symbol"], "projectPath": str(repo)}, q["explore"]),
            ]
            results["search"] = {"status": "unsupported", "note": "CodeGraph exposes symbol/graph tools only (no arbitrary text/regex search)."}
            for qname, tool, args, meta in specs:
                for _ in range(warmup):
                    client.call_tool(tool, args, timeout=q_timeout)
                samples = []
                for _ in range(runs):
                    ms, resp, ob = client.call_tool(tool, args, timeout=q_timeout)
                    is_err = bool(resp.get("result", {}).get("isError")) or ("error" in resp)
                    txt = tool_text(resp)
                    hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"])
                    samples.append((ms, ob, hit, nfound, txt[:200] if is_err else None))
                results[qname] = measure_stats(samples)
        finally:
            client.close()
    except subprocess.TimeoutExpired:
        _stop_codegraph_daemon(repo)
        added, _ = clean_pollution(repo, before)
        return {"index": {"status": "timeout", "error": f"init/sync timed out after {idx_timeout:.0f}s", "repo_pollution": added}, "queries": {}}
    except TimeoutError as exc:
        results = {"session_error": {"status": "error", "error": str(exc)[:300]}}
        _stop_codegraph_daemon(repo)
        added, _ = clean_pollution(repo, before)
        return {"index": {"status": "error", "error": str(exc)[:300], "repo_pollution": added}, "queries": results}
    finally:
        _stop_codegraph_daemon(repo)
        added_pollution, _ = clean_pollution(repo, before)

    return {
        "index": {
            "status": "ok",
            "cold_build_ms": round(cold_ms, 1),
            "disk_bytes": disk_bytes,
            "repo_pollution": added_pollution,
            "note": "Index lives in <repo>/.codegraph; measured with CODEGRAPH_TELEMETRY=0.",
        },
        "queries": results,
    }


def bench_cbm(cbm_bin: str, corpus: str, repo: Path, state_dir: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    home = state_dir / "home"
    cache = state_dir / "cache"
    data = state_dir / "data"
    for d in (home, cache, data):
        d.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({"HOME": str(home), "XDG_CACHE_HOME": str(cache), "XDG_DATA_HOME": str(data)})

    before = snapshot_top(repo)
    client = StdioJsonRpc([cbm_bin], env, name=f"cbm-{corpus}")
    results: dict[str, Any] = {}
    proj_name = f"bench-{corpus}"
    try:
        client.initialize(timeout=60.0)
        t0 = time.perf_counter()
        _, idx_resp, _ = client.call_tool("index_repository", {"repo_path": str(repo), "name": proj_name}, timeout=idx_timeout)
        idx_txt = tool_text(idx_resp)
        if bool(idx_resp.get("result", {}).get("isError")) or "error" in idx_resp:
            added, _ = clean_pollution(repo, before)
            return {"index": {"status": "error", "error": idx_txt[:300], "repo_pollution": added}, "queries": {}}
        # Poll if index_repository ran asynchronously.
        try:
            idx_obj = json.loads(idx_txt)
        except Exception:
            idx_obj = {}
        while isinstance(idx_obj, dict) and idx_obj.get("status") in ("indexing", "pending", "running", "in_progress"):
            if (time.perf_counter() - t0) > idx_timeout:
                added, _ = clean_pollution(repo, before)
                return {"index": {"status": "timeout", "cold_build_ms": round(idx_timeout * 1000, 1), "repo_pollution": added}, "queries": {}}
            time.sleep(0.5)
            _, st_resp, _ = client.call_tool("index_status", {"project": proj_name}, timeout=30.0)
            try:
                idx_obj = json.loads(tool_text(st_resp))
            except Exception:
                break
        cold_ms = (time.perf_counter() - t0) * 1000.0
        # Resolve exact project id returned by CBM if present.
        if isinstance(idx_obj, dict) and idx_obj.get("project"):
            proj_name = str(idx_obj["project"])
        disk_bytes = dir_bytes(home) + dir_bytes(cache) + dir_bytes(data)
        added = sorted(p.name for p in repo.iterdir() if p.name not in before)
        added_bytes = sum(dir_bytes(repo / n) for n in added)

        q = QUERIES[corpus]
        specs = [
            ("def", "search_graph", {"project": proj_name, "name_pattern": f"^{q['def']['symbol']}$"}, q["def"]),
            ("callers", "trace_path", {"project": proj_name, "function_name": q["callers"]["symbol"], "direction": "inbound", "depth": 1}, q["callers"]),
            ("explore", "search_graph", {"project": proj_name, "name_pattern": f"^{q['explore']['symbol']}$", "include_connected": True}, q["explore"]),
            ("search", "search_code", {"project": proj_name, "pattern": q["search"]["query"], "regex": False}, q["search"]),
        ]
        for qname, tool, args, meta in specs:
            for _ in range(warmup):
                client.call_tool(tool, args, timeout=q_timeout)
            samples = []
            for _ in range(runs):
                ms, resp, ob = client.call_tool(tool, args, timeout=q_timeout)
                is_err = bool(resp.get("result", {}).get("isError")) or ("error" in resp)
                txt = tool_text(resp)
                hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"], allow_dotted=True)
                samples.append((ms, ob, hit, nfound, txt[:200] if is_err else None))
            results[qname] = measure_stats(samples)
    except TimeoutError as exc:
        clean_pollution(repo, before)
        return {"index": {"status": "timeout", "error": str(exc)[:300]}, "queries": results}
    finally:
        client.close()
        subprocess.run([cbm_bin, "daemon", "stop"], env=env, capture_output=True, text=True, timeout=15)
        clean_pollution(repo, before)

    return {
        "index": {
            "status": "ok",
            "cold_build_ms": round(cold_ms, 1),
            "disk_bytes": disk_bytes + added_bytes,
            "repo_pollution": added,
        },
        "queries": results,
    }


def bench_semble(semble_bin: str, corpus: str, repo: Path, state_dir: Path, hf_home: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    home = state_dir / "home"
    cache = state_dir / "cache"
    home.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "HOME": str(home),
        "SEMBLE_CACHE_LOCATION": str(cache),
        "HF_HOME": str(hf_home),
        "HF_HUB_OFFLINE": "1",
    })

    before = snapshot_top(repo)
    client = StdioJsonRpc([semble_bin], env, name=f"semble-{corpus}")
    results: dict[str, Any] = {}
    q = QUERIES[corpus]
    try:
        client.initialize(timeout=60.0)
        # Semble indexes lazily on the first tool call.
        t0 = time.perf_counter()
        _, first_resp, _ = client.call_tool("search", {"query": q["search"]["query"], "repo": str(repo), "top_k": 5}, timeout=idx_timeout)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        if bool(first_resp.get("result", {}).get("isError")) or "error" in first_resp:
            added, _ = clean_pollution(repo, before)
            return {"index": {"status": "error", "error": tool_text(first_resp)[:300], "repo_pollution": added}, "queries": {}}
        disk_bytes = dir_bytes(cache)
        added = sorted(p.name for p in repo.iterdir() if p.name not in before)
        added_bytes = sum(dir_bytes(repo / n) for n in added)

        specs = [
            ("def", "search", {"query": q["def"]["symbol"], "repo": str(repo), "top_k": 5}, q["def"]),
            ("explore", "find_related", {"file_path": q["explore"]["file"], "line": q["explore"]["line"], "repo": str(repo), "top_k": 5}, q["explore"]),
            ("search", "search", {"query": q["search"]["query"], "repo": str(repo), "top_k": 5}, q["search"]),
        ]
        results["callers"] = {"status": "unsupported", "note": "Semble exposes search and find_related only (no call-graph/reference tool)."}
        for qname, tool, args, meta in specs:
            for _ in range(warmup):
                client.call_tool(tool, args, timeout=q_timeout)
            samples = []
            for _ in range(runs):
                ms, resp, ob = client.call_tool(tool, args, timeout=q_timeout)
                is_err = bool(resp.get("result", {}).get("isError")) or ("error" in resp)
                txt = tool_text(resp)
                hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"])
                samples.append((ms, ob, hit, nfound, txt[:200] if is_err else None))
            results[qname] = measure_stats(samples)
    except TimeoutError as exc:
        clean_pollution(repo, before)
        return {"index": {"status": "timeout", "error": str(exc)[:300]}, "queries": results}
    finally:
        client.close()
        clean_pollution(repo, before)

    return {
        "index": {
            "status": "ok",
            "cold_build_ms": round(cold_ms, 1),
            "disk_bytes": disk_bytes + added_bytes,
            "repo_pollution": added,
            "note": "Excludes one-time 18.1 MiB Model2Vec + sparse model downloads (pre-fetched in HF_HOME).",
        },
        "queries": results,
    }


def extract_serena_session(text: str) -> str:
    m = re.search(r"session id is `([A-Za-z0-9_-]+)`", text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"session[^A-Za-z0-9_-]{1,20}`([A-Za-z0-9_-]{4,64})`", text, re.IGNORECASE)
    if m:
        return m.group(1)
    return "default"


def bench_serena(serena_bin: str, corpus: str, repo: Path, state_dir: Path, work_dir: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    home = state_dir / "home"
    home.mkdir(parents=True, exist_ok=True)
    ra_path = resolve_rust_analyzer(work_dir)
    ra_dir = f"{Path(ra_path).parent}:" if ra_path else ""
    env = os.environ.copy()
    env.update({
        "HOME": str(home),
        "PATH": f"{ra_dir}{work_dir / 'bin'}:{work_dir / 'node/node_modules/.bin'}:{os.environ['PATH']}",
        "GOPATH": str(state_dir / "gopath"),
        "GOMODCACHE": str(state_dir / "gomodcache"),
        "GOCACHE": str(state_dir / "gocache"),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", "/opt/rustup"),
        "CARGO_HOME": os.environ.get("CARGO_HOME", "/opt/cargo"),
        "RUSTUP_TOOLCHAIN": os.environ.get("RUSTUP_TOOLCHAIN", "stable"),
    })
    lang_map = {"django": "python", "hugo": "go", "typeorm": "typescript", "ruff": "rust"}
    lang_args = ["--language", lang_map[corpus]] if corpus in lang_map else []
    before = snapshot_top(repo)
    idx_status = "ok"
    idx_note: str | None = None
    cold_ms = 0.0
    try:
        t0 = time.perf_counter()
        p = subprocess.run([serena_bin, "project", "index", *lang_args, str(repo)], env=env, capture_output=True, text=True, timeout=idx_timeout)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        if p.returncode != 0:
            idx_status = "error"
            idx_note = (p.stderr or p.stdout).strip()[:240]
    except subprocess.TimeoutExpired:
        cold_ms = idx_timeout * 1000.0
        idx_status = "timeout"
        idx_note = f"project index timed out after {idx_timeout:.0f}s; warm queries run lazily via --project"

    q = QUERIES[corpus]
    client = StdioJsonRpc(
        [
            serena_bin,
            "start-mcp-server",
            "--context", "claude-code",
            "--agent-interface", "tools",
            "--enable-web-dashboard", "False",
            "--project", str(repo),
        ],
        env,
        cwd=str(repo),
        name=f"serena-{corpus}",
    )
    results: dict[str, Any] = {}
    try:
        client.initialize(timeout=60.0)
        client.call_tool("initial_instructions", {}, timeout=30.0)
        results["search"] = {"status": "unsupported", "note": "claude-code context intentionally omits search_for_pattern (delegates to native Grep)."}
        specs = [
            ("def", "find_symbol", {"name_path_pattern": q["def"]["symbol"]}, q["def"]),
            ("callers", "find_referencing_symbols", {"name_path": q["callers"]["symbol"], "relative_path": q["callers"]["file"]}, q["callers"]),
            ("explore", "get_symbols_overview", {"relative_path": q["explore"]["file"]}, q["explore"]),
        ]
        for qname, tool, args, meta in specs:
            for _ in range(warmup):
                try:
                    client.call_tool(tool, args, timeout=q_timeout)
                except TimeoutError:
                    break
            samples = []
            for _ in range(runs):
                try:
                    ms, resp, ob = client.call_tool(tool, args, timeout=q_timeout)
                    is_err = bool(resp.get("result", {}).get("isError")) or ("error" in resp)
                    txt = tool_text(resp)
                    if qname == "explore" and not is_err and meta["symbol"] in txt:
                        hit, nfound = True, 1
                    else:
                        hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"])
                    samples.append((ms, ob, hit, nfound, txt[:200] if is_err else None))
                except TimeoutError as exc:
                    samples.append((q_timeout * 1000.0, 0, False, 0, str(exc)[:200]))
                    break
            results[qname] = measure_stats(samples)
    except Exception as exc:
        results["session_error"] = {"status": "error", "error": str(exc)[:240]}
    finally:
        client.close()

    added = sorted(p.name for p in repo.iterdir() if p.name not in before)
    added_bytes = sum(dir_bytes(repo / n) for n in added)
    disk_bytes = dir_bytes(home) + added_bytes
    clean_pollution(repo, before)

    idx_entry: dict[str, Any] = {
        "status": idx_status,
        "cold_build_ms": round(cold_ms, 1),
        "disk_bytes": disk_bytes,
        "repo_pollution": added,
    }
    if idx_note:
        idx_entry["note"] = idx_note
    return {"index": idx_entry, "queries": results}


def lsp_cmd_for(corpus: str, bins: dict[str, str | None]) -> tuple[list[str] | None, str]:
    if corpus == "django":
        return ([bins["pyright"], "--stdio"] if bins["pyright"] else None), "python"
    if corpus == "hugo":
        return ([bins["gopls"], "serve"] if bins["gopls"] else None), "go"
    if corpus == "typeorm":
        return ([bins["tsls"], "--stdio"] if bins["tsls"] else None), "typescript"
    if corpus == "ruff":
        return ([bins["rust_analyzer"]] if bins["rust_analyzer"] else None), "rust"
    return None, "unknown"


def bench_lsp(bins: dict[str, str | None], corpus: str, repo: Path, state_dir: Path, runs: int, warmup: int, idx_timeout: float, q_timeout: float) -> dict[str, Any]:
    cmd, lang_id = lsp_cmd_for(corpus, bins)
    if not cmd:
        return {"index": {"status": "unsupported", "error": "server binary not found"}, "queries": {}}
    home = state_dir / "home"
    cache = state_dir / "cache"
    home.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    ra_dir = f"{Path(bins['rust_analyzer']).parent}:" if bins.get("rust_analyzer") else ""
    env = os.environ.copy()
    env.update({
        "HOME": str(home),
        "XDG_CACHE_HOME": str(cache),
        "PATH": f"{ra_dir}{os.environ['PATH']}",
        "GOPATH": str(state_dir / "gopath"),
        "GOMODCACHE": str(state_dir / "gomodcache"),
        "GOCACHE": str(state_dir / "gocache"),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", "/opt/rustup"),
        "CARGO_HOME": os.environ.get("CARGO_HOME", "/opt/cargo"),
        "RUSTUP_TOOLCHAIN": os.environ.get("RUSTUP_TOOLCHAIN", "stable"),
    })
    before = snapshot_top(repo)
    client = LspClient(cmd, env, cwd=str(repo), name=f"lsp-{corpus}")
    results: dict[str, Any] = {}
    q = QUERIES[corpus]
    opened: set[str] = set()

    def ensure_open(rel: str) -> str:
        full = repo / rel
        uri = full.as_uri()
        if uri not in opened:
            opened.add(uri)
            text = full.read_text(encoding="utf-8", errors="replace")
            client.notify("textDocument/didOpen", {
                "textDocument": {"uri": uri, "languageId": lang_id, "version": 1, "text": text}
            })
        return uri

    try:
        t0 = time.perf_counter()
        client.request("initialize", {
            "processId": os.getpid(),
            "rootUri": repo.as_uri(),
            "workspaceFolders": [{"uri": repo.as_uri(), "name": corpus}],
            "capabilities": {
                "window": {"workDoneProgress": True},
                "workspace": {"symbol": {}},
                "textDocument": {
                    "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                    "references": {},
                    "definition": {},
                },
            },
        }, timeout=idx_timeout)
        client.notify("initialized", {})
        ensure_open(q["anchor_file"])
        # Wait briefly for initial indexing progress to start and finish.
        time.sleep(0.5)
        deadline = t0 + idx_timeout
        while client.active_progress() and time.monotonic() < deadline:
            time.sleep(0.25)
        # Probe workspace/symbol until server answers non-error or timeout.
        _, ws_probe, _ = client.request("workspace/symbol", {"query": q["def"]["symbol"]}, timeout=max(5.0, deadline - time.monotonic()))
        # Wait again if the probe triggered deferred indexing.
        time.sleep(0.25)
        while client.active_progress() and time.monotonic() < deadline:
            time.sleep(0.25)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        if "error" in ws_probe:
            idx_status = "error"
            idx_err = str(ws_probe["error"])[:200]
        else:
            idx_status = "ok"
            idx_err = None
        disk_bytes = dir_bytes(home) + dir_bytes(cache) + dir_bytes(state_dir / "gocache") + dir_bytes(state_dir / "gopath")
        added = sorted(p.name for p in repo.iterdir() if p.name not in before)
        added_bytes = sum(dir_bytes(repo / n) for n in added)

        results["search"] = {"status": "unsupported", "note": "LSP protocol has no arbitrary text/regex search."}

        # def -> workspace/symbol
        def run_def():
            return client.request("workspace/symbol", {"query": q["def"]["symbol"]}, timeout=q_timeout)

        # callers -> textDocument/references
        callers_uri = ensure_open(q["callers"]["file"])
        def run_callers():
            return client.request("textDocument/references", {
                "textDocument": {"uri": callers_uri},
                "position": {"line": q["callers"]["line"] - 1, "character": q["callers"]["col"]},
                "context": {"includeDeclaration": False},
            }, timeout=q_timeout)

        # explore -> textDocument/documentSymbol (closest native overview)
        explore_uri = ensure_open(q["explore"]["file"])
        def run_explore():
            return client.request("textDocument/documentSymbol", {"textDocument": {"uri": explore_uri}}, timeout=q_timeout)

        for qname, fn, meta in [
            ("def", run_def, q["def"]),
            ("callers", run_callers, q["callers"]),
            ("explore", run_explore, q["explore"]),
        ]:
            for _ in range(warmup):
                try:
                    fn()
                except TimeoutError:
                    break
            samples = []
            for _ in range(runs):
                try:
                    ms, resp, ob = fn()
                    err = json.dumps(resp["error"])[:200] if "error" in resp else None
                    # For documentSymbol, the server returns symbols for the requested file itself.
                    if qname == "explore" and err is None and resp.get("result"):
                        hit, nfound = True, 1
                    else:
                        txt = json.dumps(resp.get("result", []))
                        hit, nfound, _ = check_hit(txt, meta["expect_files"], meta["min_hits"])
                    samples.append((ms, ob, hit, nfound, err))
                except TimeoutError as exc:
                    samples.append((q_timeout * 1000.0, 0, False, 0, str(exc)[:200]))
                    break
            results[qname] = measure_stats(samples)
    except TimeoutError as exc:
        clean_pollution(repo, before)
        return {"index": {"status": "timeout", "error": str(exc)[:300]}, "queries": results}
    except Exception as exc:
        clean_pollution(repo, before)
        return {"index": {"status": "error", "error": str(exc)[:300]}, "queries": results}
    finally:
        client.close()
        clean_pollution(repo, before)

    entry: dict[str, Any] = {
        "status": idx_status,
        "cold_build_ms": round(cold_ms, 1),
        "disk_bytes": disk_bytes + added_bytes,
        "repo_pollution": added,
    }
    if idx_err:
        entry["error"] = idx_err
    return {"index": entry, "queries": results}


def collect_versions(bins: dict[str, str | None]) -> dict[str, str]:
    vers: dict[str, str] = {}
    for key, cmd in [
        ("spoor", [bins["spoor"], "--version"]),
        ("codegraph", [bins["codegraph"], "--version"] if bins["codegraph"] else None),
        ("codebase-memory-mcp", [bins["cbm"], "--version"] if bins["cbm"] else None),
        ("semble", [bins["semble"], "--version"] if bins["semble"] else None),
        ("serena", [bins["serena"], "--version"] if bins["serena"] else None),
        ("pyright-langserver", [str(Path(bins["pyright"]).with_name("pyright")), "--version"] if bins["pyright"] else None),
        ("gopls", [bins["gopls"], "version"] if bins["gopls"] else None),
        ("typescript-language-server", [bins["tsls"], "--version"] if bins["tsls"] else None),
        ("rust-analyzer", [bins["rust_analyzer"], "--version"] if bins["rust_analyzer"] else None),
    ]:
        if not cmd:
            vers[key] = "not installed"
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            vers[key] = (r.stdout or r.stderr).strip().splitlines()[0]
        except Exception as exc:
            vers[key] = f"error: {exc}"
    return vers


def render_markdown(data: dict[str, Any]) -> str:
    lines = ["# Non-LLM Rival Benchmark Results (#41)", ""]
    lines.append("## Tool Versions")
    for k, v in data["versions"].items():
        lines.append(f"- `{k}`: `{v}`")
    lines += ["", "## Always-Loaded MCP Schema Overhead", "", "| Server | Tools | `tools/list` (B / tok) | `instructions` (B / tok) | Total (B / tok) |", "|---|---:|---:|---:|---:|"]
    for k, v in data["schemas"].items():
        if "tool_count" not in v:
            lines.append(f"| `{k}` | — | — | — | {v.get('note', '')} |")
            continue
        extra = ""
        if "initial_instructions_bytes" in v:
            extra = f" (+`initial_instructions`: {v['initial_instructions_bytes']:,} B / {v['initial_instructions_tokens']:,} tok)"
        lines.append(f"| `{k}` | {v['tool_count']} | {v['tools_list_bytes']:,} / {v['tools_list_tokens']:,} | {v['instructions_bytes']:,} / {v['instructions_tokens']:,} | {v['total_bytes']:,} / {v['total_tokens']:,}{extra} |")

    lines += ["", "## Cold Index Build Time & Disk Footprint", "", "| Corpus | Tool | Status | Cold build (ms) | Disk (B) | Repo pollution |", "|---|---|---|---:|---:|---|"]
    for corpus, by_rival in data["results"].items():
        for rival, res in by_rival.items():
            idx = res["index"]
            lines.append(
                f"| `{corpus}` | `{rival}` | {idx.get('status')} | {idx.get('cold_build_ms', '—')} | {idx.get('disk_bytes', '—')} | {', '.join(idx.get('repo_pollution', [])) or 'none'} |"
            )

    lines += ["", "## Warm Query Latency, Output Tokens & Hits", "", "| Corpus | Query | Tool | Status | Median (ms) | Min–Max (ms) | Output (B / tok) | Hit |", "|---|---|---|---|---:|---:|---:|---|"]
    for corpus, by_rival in data["results"].items():
        for qname in ("def", "callers", "explore", "search"):
            for rival, res in by_rival.items():
                qr = res["queries"].get(qname, {"status": "missing"})
                if qr.get("status") == "ok":
                    lines.append(f"| `{corpus}` | `{qname}` | `{rival}` | ok | {qr['median_ms']} | {qr['min_ms']}–{qr['max_ms']} | {qr['output_bytes']:,} / {qr['output_tokens']:,} | {'PASS' if qr['hit'] else 'miss'} ({qr['hits_found']}) |")
                else:
                    lines.append(f"| `{corpus}` | `{qname}` | `{rival}` | {qr.get('status')} | — | — | — | {qr.get('note', qr.get('error', ''))[:60]} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spoor", default="./spoor")
    ap.add_argument("--work-dir", default="/tmp/spoor-rivals")
    ap.add_argument("--corpora", nargs="+", default=["django", "hugo", "typeorm", "ruff"])
    ap.add_argument("--rivals", nargs="+", default=["spoor", "codegraph", "codebase-memory-mcp", "semble", "serena", "lsp"])
    ap.add_argument("--runs", type=int, default=7)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--index-timeout", type=float, default=180.0)
    ap.add_argument("--query-timeout", type=float, default=30.0)
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--markdown", dest="md_out", default=None)
    args = ap.parse_args()

    work_dir = Path(args.work_dir).resolve()
    bins = resolve_bins(args.spoor, work_dir)
    corpora = ensure_corpora(work_dir, args.corpora)
    hf_home = work_dir / "hf-home"
    hf_home.mkdir(parents=True, exist_ok=True)
    state_root = work_dir / "state"
    state_root.mkdir(parents=True, exist_ok=True)

    def rmtree_force(target: Path) -> None:
        if not target.exists():
            return
        def on_err(func, path, exc_info):
            try:
                os.chmod(path, 0o700)
                func(path)
            except OSError:
                pass
        shutil.rmtree(target, onerror=on_err)

    print("Collecting versions ...", flush=True)
    versions = collect_versions(bins)
    print("Probing MCP schemas ...", flush=True)
    schemas = measure_schemas(bins, work_dir)

    results: dict[str, dict[str, Any]] = {}
    for corpus in args.corpora:
        repo = corpora[corpus]
        results[corpus] = {}
        for rival in args.rivals:
            print(f"=== {corpus} / {rival} ===", flush=True)
            sdir = state_root / corpus / rival
            rmtree_force(sdir)
            sdir.mkdir(parents=True, exist_ok=True)
            if rival == "spoor":
                res = bench_spoor(bins["spoor"], corpus, repo, sdir, args.runs, args.warmup, args.index_timeout, args.query_timeout)
            elif rival == "codegraph":
                res = bench_codegraph(bins["codegraph"], corpus, repo, sdir, args.runs, args.warmup, args.index_timeout, args.query_timeout) if bins["codegraph"] else {"index": {"status": "missing"}, "queries": {}}
            elif rival == "codebase-memory-mcp":
                res = bench_cbm(bins["cbm"], corpus, repo, sdir, args.runs, args.warmup, args.index_timeout, args.query_timeout) if bins["cbm"] else {"index": {"status": "missing"}, "queries": {}}
            elif rival == "semble":
                res = bench_semble(bins["semble"], corpus, repo, sdir, hf_home, args.runs, args.warmup, args.index_timeout, args.query_timeout) if bins["semble"] else {"index": {"status": "missing"}, "queries": {}}
            elif rival == "serena":
                res = bench_serena(bins["serena"], corpus, repo, sdir, work_dir, args.runs, args.warmup, args.index_timeout, args.query_timeout) if bins["serena"] else {"index": {"status": "missing"}, "queries": {}}
            elif rival == "lsp":
                res = bench_lsp(bins, corpus, repo, sdir, args.runs, args.warmup, args.index_timeout, args.query_timeout)
            else:
                raise ValueError(f"unknown rival: {rival}")
            results[corpus][rival] = res
            print(f"  index: {res['index']}", flush=True)
            for qn, qv in res["queries"].items():
                print(f"  {qn}: {qv}", flush=True)

    payload = {
        "schema": "spoor.rivals/v1",
        "runs": args.runs,
        "warmup": args.warmup,
        "index_timeout_s": args.index_timeout,
        "versions": versions,
        "schemas": schemas,
        "results": results,
    }
    md = render_markdown(payload)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.md_out:
        Path(args.md_out).write_text(md, encoding="utf-8")
    print("\n" + md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
