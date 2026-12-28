#!/usr/bin/env python3
"""Draw the starting points of a held-out task set for bench/explore_eval.py.

ADR-0010's amended Phase 1 gate needs tasks that nobody has used to tune spoor.
Whoever writes them knows what spoor is good at, so chance picks where each one
starts, and the seed is a commit made before the draw.

  bench/explore_draw.py --seed <commit> [--cache DIR]

It prints 20 slots (5 per category and 5 per corpus) with candidates in order:

- impact: functions defined once in the corpus and referenced in the code of 3 to
  8 other production files. Take the first whose callers can be settled by reading.
- the other categories: production files of 150 to 1,500 lines. Take the first
  that a task of that category can start from. Note why any was skipped.

Files that a tuned or a retired task requires are never drawn. No spoor binary is used.
"""
import argparse
import collections
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import explore_eval  # noqa: E402

EXTENSIONS = {"python": (".py",), "go": (".go",), "typescript": (".ts", ".tsx"), "rust": (".rs",)}
FUNCTION_RE = {
    "python": re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(\w+)", re.M),
    "go": re.compile(r"^func[ \t]+(?:\([^)\n]*\)[ \t]*)?(\w+)", re.M),
    "typescript": re.compile(
        r"^(?:export[ \t]+)?(?:default[ \t]+)?(?:async[ \t]+)?function[ \t]+(\w+)"
        r"|^[ \t]+(?:(?:public|protected|private|static|async|override)[ \t]+)*"
        r"(?!(?:if|for|while|switch|catch|return|constructor|super|function)\b)(\w+)(?:<[^>\n]*>)?\([^;\n]*(?:\{|\(|,)?$",
        re.M,
    ),
    "rust": re.compile(r"^[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(?:(?:const|async|unsafe)[ \t]+)*fn[ \t]+(\w+)", re.M),
}
# Not the product: vendored, generated, documentation or data-only sources.
SKIP_RE = re.compile(r"(^|/)(vendor|third_party|docs?|locale|migrations|resources|fixtures|sample|playground|scripts)/|\.d\.ts$|generated")
CANDIDATES = 12
MIN_LINES, MAX_LINES = 150, 1500
MIN_CALLERS, MAX_CALLERS = 3, 8


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", required=True, help="full hash of a commit made before the draw")
    ap.add_argument("--cache", default=os.path.join(os.path.expanduser("~/.cache"), "spoor-bench"))
    args = ap.parse_args()
    manifest = explore_eval.load_manifest()
    corpora = manifest["corpora"]
    known = {(t["corpus"], p) for t in explore_eval.known_tasks() for p in t["required_files"]}
    rng = random.Random(args.seed)

    # Each category takes two tasks from a different corpus and one from each of the
    # others, so categories and corpora all end up with 5.
    doubled = sorted(corpora)
    rng.shuffle(doubled)
    for category, twice in zip(explore_eval.CATEGORIES, doubled):
        for corpus in sorted([*corpora, twice]):
            lang = corpora[corpus]["language"]
            files, _ = explore_eval.scan_corpus(explore_eval.fetch(corpus, corpora[corpus], args.cache))
            code = {p: t for p, t in files.items() if p.endswith(EXTENSIONS[lang])}
            production = {p: t for p, t in code.items()
                          if not explore_eval.TEST_PATH_RE.search(p) and not SKIP_RE.search(p)}
            pool = sorted(p for p, t in production.items()
                          if MIN_LINES <= t.count("\n") <= MAX_LINES and (corpus, p) not in known)
            print(f"\n== {category} / {corpus}")
            if category != "impact":
                for path in rng.sample(pool, CANDIDATES):
                    print(f"   {path}")
                continue
            defined = collections.defaultdict(list)
            for path, text in sorted(code.items()):
                for m in FUNCTION_RE[lang].finditer(text):
                    defined[next(g for g in m.groups() if g)].append(path)
            names = sorted(n for n, where in defined.items() if len(where) == 1 and where[0] in set(pool))
            rng.shuffle(names)
            shown = 0
            for name in names:
                rx = explore_eval.word_re(name)
                users = [p for p, t in sorted(production.items()) if p != defined[name][0] and name in t
                         and rx.search(t) and explore_eval.has_code_reference(p, t, name)]
                if MIN_CALLERS <= len(users) <= MAX_CALLERS:
                    print(f"   {name}  ({defined[name][0]}, {len(users)} files)")
                    shown += 1
                    if shown == CANDIDATES:
                        break
    return 0


if __name__ == "__main__":
    sys.exit(main())
