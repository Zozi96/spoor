#!/usr/bin/env python3
"""Draw frozen design and held-out commit sets for bench/commit_gates.py (#84).

Design set: exact `choose()` rules from #84 over the last 860 non-merge commits
of Django, Hugo, TypeORM, and Ruff (seed 20270101, 60 concept commits per repo,
and all test-touching commits among them).

Held-out set: commits STRICTLY EARLIER than the oldest commit in each repo's
860-commit design window (using the same filter and a fixed seed 20270102):
30 concept commits per gated repo and up to 30 test commits per gated repo,
plus 20 concept commits (and matching test commits) from three extra repos in
other languages (Java: gson, Ruby: sidekiq, C#: fluentvalidation), marked
`gated: false`.

The clones need their full history up to the revisions in `LANG`; what they have
checked out does not matter. A set that is already there is compared, not
replaced: results are comparable only on the same commits.
"""
import argparse
import json
import random
import re
import subprocess
from pathlib import Path

LANG = {
    "django": (
        ".py",
        r"^tests/|/tests/|(^|/)test_[^/]*$",
        "https://github.com/django/django.git",
        "de3886e0",
        True,
    ),
    "hugo": (
        ".go",
        r"_test\.go$|/testdata/|testhelpers",
        "https://github.com/gohugoio/hugo.git",
        "d423ec6a",
        True,
    ),
    "typeorm": (
        ".ts",
        r"^(packages/typeorm/)?test/|/test/|\.test\.|\.spec\.",
        "https://github.com/typeorm/typeorm.git",
        "965f18cc",
        True,
    ),
    "ruff": (
        ".rs",
        r"/tests/|/resources/|/snapshots/|(^|/)tests?\.rs$|/mdtest/",
        "https://github.com/astral-sh/ruff.git",
        "77fde8a7",
        True,
    ),
    "gson": (
        ".java",
        r"(^|/)src/test/|Test\.java$|Tests\.java$",
        "https://github.com/google/gson.git",
        "e44a74aa",
        False,
    ),
    "sidekiq": (
        ".rb",
        r"(^|/)test/|(^|/)spec/|_test\.rb$|_spec\.rb$|test_[^/]*\.rb$",
        "https://github.com/sidekiq/sidekiq.git",
        "db3a06ee",
        False,
    ),
    "fluentvalidation": (
        ".cs",
        r"(\.Tests/|/Tests/|Tests?\.cs$)",
        "https://github.com/FluentValidation/FluentValidation.git",
        "5903fa6",
        False,
    ),
}

CHORE = re.compile(
    r"(?i)bump|upgrade|release|changelog|typo|revert|dependenc|"
    r"update (npm|rust crate|aws|prek)|vendored|lint|cleanup|clean up|"
    r"pinned|docs?:|doc'd|translations|^build|^ci|^chore|^test"
)
SKIP_PREFIXES = ("docs/", "scripts/", "website/", "apps/")


def git(clone: Path, *args) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=clone,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        errors="replace",
        check=True,
    ).stdout


def clean_subject(subject: str) -> str:
    q = re.sub(r"\(#\d+\)\s*$", "", subject).strip()
    q = re.sub(r"^\[[^\]]*\]\s*", "", q)
    q = re.sub(r"^((Fixed|Refs)\s+)?#\d+([, ]+#\d+)*\s*--?\s*", "", q).strip()
    return q


def parse_log(log_text: str, ext: str, test_pat: str):
    is_test = re.compile(test_pat).search
    found = []
    for block in log_text.split("\x01")[1:]:
        head, _, rest = block.partition("\n")
        if "\x02" not in head:
            continue
        sha, subject = head.split("\x02", 1)
        files = [l.split("\t", 1) for l in rest.strip().splitlines() if "\t" in l]
        q = clean_subject(subject)
        src = [
            (s, p)
            for s, p in files
            if p.endswith(ext) and not is_test(p) and not p.startswith(SKIP_PREFIXES)
        ]
        gold = [p for s, p in src if s == "M"]
        touched_tests = [
            p
            for s, p in files
            if is_test(p)
            and p.endswith(ext)
            and s == "M"
            and "/resources/" not in p
            and "/testdata/" not in p
        ]
        if (
            gold
            and 1 <= len(src) <= 4
            and len(files) <= 25
            and len(q.split()) >= 4
            and not CHORE.search(subject)
        ):
            found.append(
                {
                    "sha": sha,
                    "parent": sha + "^",
                    "query": q,
                    "edited": gold,
                    "touched_tests": touched_tests,
                }
            )
    return found


def existing_tests(clone: Path, parent: str, candidates: list[str]) -> list[str]:
    if not candidates:
        return []
    ls = git(clone, "ls-tree", "-r", "--name-only", parent).splitlines()
    present = set(ls)
    return [p for p in candidates if p in present]


def verify_parent_exists(clone: Path, sha: str) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--verify", f"{sha}^"],
        cwd=clone,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return r.returncode == 0


def build_record(repo: str, clone: Path, row: dict, gated: bool, tasks: list[str]) -> dict:
    gold_tests = existing_tests(clone, row["parent"], row["touched_tests"]) if "tests" in tasks else []
    return {
        "repo": repo,
        "gated": gated,
        "sha": row["sha"],
        "parent": row["parent"],
        "query": row["query"],
        "edited": row["edited"],
        "gold_tests": gold_tests,
        "tasks": tasks,
    }


def write_set(path: Path, drawn: dict, overwrite: bool) -> bool:
    """Write a set, or say whether the one that is there has the same commits."""
    text = json.dumps(drawn, indent=2) + "\n"
    if path.exists() and not overwrite:
        same = path.read_text(encoding="utf-8") == text
        print(f"{path}: {'the same' if same else 'DIFFERENT, kept as it was (--overwrite replaces it)'}")
        return same
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path} ({len(drawn['items'])} items)")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpora", default="/tmp/spoor-corpora")
    ap.add_argument("--design-out", default="bench/commits_design.json")
    ap.add_argument("--heldout-out", default="bench/commits_heldout.json")
    ap.add_argument("--overwrite", action="store_true", help="replace sets that are already there")
    args = ap.parse_args()
    corpora = Path(args.corpora)

    design_meta = {}
    design_items = []
    heldout_meta = {}
    heldout_items = []

    for repo, (ext, test_pat, url, rev, gated) in LANG.items():
        clone = corpora / repo
        head_sha = git(clone, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()
        if gated:
            design_meta[repo] = {"url": url, "base_rev": head_sha, "ext": ext, "test_pat": test_pat, "gated": True}
            # Exact #84 design window: -860 non-merge commits
            log_d = git(clone, "log", "--no-merges", "--no-renames", "--name-status", "--format=%x01%H%x02%s", "-860", head_sha)
            cand_d = parse_log(log_d, ext, test_pat)
            random.Random(20270101).shuffle(cand_d)
            picked_d = cand_d[:60]
            for row in picked_d:
                if not verify_parent_exists(clone, row["sha"]):
                    continue
                rec = build_record(repo, clone, row, True, ["concept", "tests"])
                if not rec["gold_tests"]:
                    rec["tasks"] = ["concept"]
                design_items.append(rec)

            # Find oldest commit inside the exact -860 non-merge design window
            win_shas = git(clone, "log", "--no-merges", "--format=%H", "-860", head_sha).splitlines()
            cutoff = win_shas[-1] + "^"
            # Held-out: strictly earlier than cutoff (scan up to 5000 commits before cutoff)
            heldout_meta[repo] = {
                "url": url,
                "base_rev": head_sha,
                "cutoff_parent": cutoff,
                "ext": ext,
                "test_pat": test_pat,
                "gated": True,
            }
            log_h = git(
                clone,
                "log",
                "--no-merges",
                "--no-renames",
                "--name-status",
                "--format=%x01%H%x02%s",
                "-5000",
                cutoff,
            )
            cand_h = parse_log(log_h, ext, test_pat)
            design_shas = {r["sha"] for r in cand_d}
            cand_h = [r for r in cand_h if r["sha"] not in design_shas]
            random.Random(20270102).shuffle(cand_h)

            concept_h = []
            tests_h = []
            chosen_by_sha = {}
            for row in cand_h:
                if len(concept_h) >= 30 and len(tests_h) >= 30:
                    break
                if not verify_parent_exists(clone, row["sha"]):
                    continue
                want_c = len(concept_h) < 30
                want_t = len(tests_h) < 30 and bool(row["touched_tests"])
                if not want_c and not want_t:
                    continue
                gt = existing_tests(clone, row["parent"], row["touched_tests"]) if want_t else []
                tasks = []
                if want_c:
                    tasks.append("concept")
                    concept_h.append(row["sha"])
                if want_t and gt:
                    tasks.append("tests")
                    tests_h.append(row["sha"])
                if tasks:
                    chosen_by_sha[row["sha"]] = {
                        "repo": repo,
                        "gated": True,
                        "sha": row["sha"],
                        "parent": row["parent"],
                        "query": row["query"],
                        "edited": row["edited"],
                        "gold_tests": gt,
                        "tasks": tasks,
                    }
            heldout_items.extend(chosen_by_sha.values())
            print(
                f"{repo:16} design concept={sum(1 for r in design_items if r['repo']==repo and 'concept' in r['tasks']):2} "
                f"tests={sum(1 for r in design_items if r['repo']==repo and 'tests' in r['tasks']):2} | "
                f"heldout concept={len(concept_h):2} tests={len(tests_h):2}"
            )
        else:
            # Extra non-gated language repos: 20 concept commits (and matching test commits)
            heldout_meta[repo] = {"url": url, "base_rev": head_sha, "ext": ext, "test_pat": test_pat, "gated": False}
            log_e = git(clone, "log", "--no-merges", "--no-renames", "--name-status", "--format=%x01%H%x02%s", "-1500", head_sha)
            cand_e = parse_log(log_e, ext, test_pat)
            random.Random(20270103).shuffle(cand_e)
            count_e = 0
            tests_e = 0
            for row in cand_e:
                if count_e >= 20:
                    break
                if not verify_parent_exists(clone, row["sha"]):
                    continue
                gt = existing_tests(clone, row["parent"], row["touched_tests"])
                tasks = ["concept"] + (["tests"] if gt else [])
                heldout_items.append({
                    "repo": repo,
                    "gated": False,
                    "sha": row["sha"],
                    "parent": row["parent"],
                    "query": row["query"],
                    "edited": row["edited"],
                    "gold_tests": gt,
                    "tasks": tasks,
                })
                count_e += 1
                if gt:
                    tests_e += 1
            print(f"{repo:16} extra (non-gated) concept={count_e:2} tests={tests_e:2}")

    same_d = write_set(Path(args.design_out), {"repos": design_meta, "items": design_items}, args.overwrite)
    same_h = write_set(Path(args.heldout_out), {"repos": heldout_meta, "items": heldout_items}, args.overwrite)
    raise SystemExit(0 if same_d and same_h else 1)


if __name__ == "__main__":
    main()
