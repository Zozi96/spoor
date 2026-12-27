# spoor

In indexed or 500+ file repos:
- Start symbol, call-path, debugging, and impact questions with `graph(mode="explore")` (symbols, paths, or body terms -> verbatim `<n>\t<line>` source + graph in <5ms; do not re-read shown lines, nor grep callers that a `text check` line closes; `compact: true` for metadata).
- Fetch follow-up definitions together in one multi-symbol `graph(mode="explore")` (up to 6 targets) and batch independent calls in parallel instead of serial `Read` calls; use `Read` only for whole files or unindexed ranges.
- Prefer `search_code` (batch via `also`) and `find_files` over `Grep`/`Glob`/`rg`/`find`. Omit `path` for the current project; keep default **Budget** and **Index**.
- Follow hook redirects; fan-out and **Dangling Reference** notes are advice only.
