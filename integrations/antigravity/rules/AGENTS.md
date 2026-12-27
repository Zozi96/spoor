# spoor

In indexed or 500+ file repos:
- Start symbol, call-path, debugging, and impact questions with `graph(mode="explore")` (symbols, paths, or body terms; up to 6 targets per call) or `mode="callers"`. Do not re-read the source lines they show, nor grep again a caller list that a `text check` line closes.
- Prefer `search_code` (batch via `also`) and `find_files` over `Grep`/`Glob`/`rg`/`find`; use `Read` only for whole files or unindexed ranges.
- Omit `path` for the current project; keep the default **Budget** and **Index**.
- Follow hook redirects; fan-out and **Dangling Reference** notes are advice only.
