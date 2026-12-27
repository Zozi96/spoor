# spoor

In indexed or 500+ file repositories:
- Start architecture, symbol, multi-symbol, call-path, and blast-radius questions with `graph(mode="explore")` — it accepts `Name`, `Type.method`, `module::symbol`, multiple symbols, file paths, or natural-language questions and returns current verbatim on-disk source (`<n>\t<line>`) plus connecting call paths, callers, and callees in 1 call (4,000-token default, <5ms). Batch 1–2 parallel multi-symbol `explore` calls instead of sequential `read_code` slices. Treat verbatim code blocks in `explore` output as current on-disk source: do **not** re-open shown lines with `Read`; pass `compact: true` for metadata only.
- Prefer `search_code` (batching related queries via `also`) and `find_files` over `Grep`/`Glob`/`rg`/`find`.
- Batch independent calls in parallel. Use `Read` only for unshown lines/full files; reserve `read_code` for surgical symbol, outline, or window reads in very large files (not sequential tiny slices).
- Pass absolute `path` to MCP tools; keep default **Index** and **Budget** (`hidden: true` only for dotfiles; `no_ignore`/`include_noise` only when diagnostics report skipped files you need).
- If a hook redirects a search, run the command it returns. Fan-out and **Dangling Reference** notes are advice only.
