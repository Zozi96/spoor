# spoor

In indexed or 500+ file repos:
- Start symbol, call-path, debugging, and impact questions with `graph(mode="explore")` (symbols, paths, or body terms -> verbatim `<n>\t<line>` source + graph in <5ms; do not re-read shown lines with `Read`; `compact: true` for metadata).
- Prefer `search_code` (batch via `also`) and `find_files` over `Grep`/`Glob`/`rg`/`find`.
- Batch independent calls in parallel; use `Read` for unshown/full files. Pass absolute `path`; keep default **Budget** and **Index**.
- Follow hook redirects; fan-out and **Dangling Reference** notes are advice only.
