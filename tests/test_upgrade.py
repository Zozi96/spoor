#!/usr/bin/env python3
"""Offline end-to-end tests for `spoor upgrade`.

Covers the happy-path replacement and fail-closed rejection of bad checksums,
duplicate checksum entries, path traversal members, and symlink members, plus
`--check` and `--dry-run` leaving the running binary untouched. No network.

Usage: python3 tests/test_upgrade.py [./spoor]
"""
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run(cmd, env=None, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=cwd, timeout=120, check=False)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_tar(path, entries):
    """entries: list of (name, kind, payload/linkname, mode)."""
    with tarfile.open(path, "w:gz") as tf:
        for name, kind, payload, mode in entries:
            ti = tarfile.TarInfo(name)
            ti.mode = mode
            if kind == "file":
                data = payload if isinstance(payload, bytes) else payload.encode("utf-8")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            elif kind == "symlink":
                ti.type = tarfile.SYMTYPE
                ti.linkname = payload
                tf.addfile(ti)
            else:
                raise ValueError(kind)


def make_env(tmp):
    home = tmp / "home"
    state = tmp / "state"
    rt = tmp / "rt"
    for d in (home, state, rt):
        d.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["SPOOR_STATE_DIR"] = str(state)
    env["SPOOR_RUNTIME_DIR"] = str(rt)
    env["SPOOR_CACHE_DIR"] = str(tmp / "cache")
    env["XDG_CACHE_HOME"] = str(tmp / "cache")
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    return env


def copy_binary(src, dest_dir):
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "spoor"
    shutil.copy2(src, dest)
    os.chmod(dest, 0o755)
    return dest


def main():
    bin_src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "./spoor").resolve()
    assert bin_src.is_file(), f"missing binary: {bin_src}"

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        env = make_env(tmp)
        try:
            # Valid archive containing exactly ./spoor (the real binary) and real checksums.
            good_archive = tmp / "spoor-9.9.9-linux-test.tar.gz"
            binary_bytes = bin_src.read_bytes()
            make_tar(good_archive, [("spoor", "file", binary_bytes, 0o755)])
            good_hash = sha256_of(good_archive)
            good_sums = tmp / "SHA256SUMS-good"
            good_sums.write_text(f"{good_hash}  {good_archive.name}\n", encoding="utf-8")

            # 1) --check and --dry-run never modify the binary.
            bdir = tmp / "bin-check"
            b = copy_binary(bin_src, bdir)
            before = b.read_bytes()
            r = run([str(b), "upgrade", "--check", "--version", "9.9.9"], env=env)
            assert r.returncode == 0, r.stdout + r.stderr
            assert "update available" in r.stdout and "9.9.9" in r.stdout, r.stdout
            assert b.read_bytes() == before
            r = run([str(b), "upgrade", "--archive", str(good_archive), "--checksums", str(good_sums), "--version", "9.9.9", "--dry-run"], env=env)
            assert r.returncode == 0, r.stdout + r.stderr
            assert "dry run" in r.stdout, r.stdout
            assert b.read_bytes() == before
            assert not list(bdir.glob(".spoor-upgrade-*")), list(bdir.iterdir())
            print("ok   --check and --dry-run leave the binary intact")

            # 2) Happy path: verifies, stages, smoke-tests, replaces, restarts daemon, and preserves watched repos.
            wrepo = tmp / "watched_repo"
            wrepo.mkdir()
            (wrepo / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
            bdir = tmp / "bin-ok"
            b = copy_binary(bin_src, bdir)
            rw = run([str(b), "index", "watch", str(wrepo)], env=env)
            assert rw.returncode == 0, rw.stdout + rw.stderr
            old_inode = b.stat().st_ino
            r = run([str(b), "upgrade", "--archive", str(good_archive), "--checksums", str(good_sums), "--version", "9.9.9", "--yes"], env=env)
            assert r.returncode == 0, r.stdout + r.stderr
            ver = run([str(b), "--version"], env=env)
            assert ver.returncode == 0 and ver.stdout.strip().startswith("spoor "), ver.stdout + ver.stderr
            assert b.stat().st_ino != old_inode or b.read_bytes() == binary_bytes
            assert not list(bdir.glob(".spoor-upgrade-*")), list(bdir.iterdir())
            ds = run([str(b), "daemon", "status", "--json"], env=env)
            assert ds.returncode == 0, ds.stdout + ds.stderr
            ds_obj = json.loads(ds.stdout)
            watched_roots = {pathlib.Path(rep["root"]).resolve() for rep in ds_obj["repos"] if rep.get("watching") is True}
            assert ds_obj["running"] is True and wrepo.resolve() in watched_roots, ds_obj
            daemon_log = pathlib.Path(env["SPOOR_RUNTIME_DIR"]) / "daemon.log"
            assert daemon_log.is_file() and daemon_log.stat().st_size > 0, daemon_log
            print("ok   offline upgrade replaces binary, restarts daemon, and re-attaches watched repos")

            # 2b) SPOOR_NO_DAEMON=1 stops old daemon and leaves daemon stopped after upgrade.
            env_nod = dict(env)
            env_nod["SPOOR_NO_DAEMON"] = "1"
            r_nod = run([str(b), "upgrade", "--archive", str(good_archive), "--checksums", str(good_sums), "--version", "9.9.9", "--yes"], env=env_nod)
            assert r_nod.returncode == 0, r_nod.stdout + r_nod.stderr
            ds_nod = run([str(b), "daemon", "status", "--json"], env=env)
            assert ds_nod.returncode == 1 and json.loads(ds_nod.stdout)["running"] is False, ds_nod.stdout
            print("ok   SPOOR_NO_DAEMON=1 skips daemon restart during upgrade")

            # 3) Fail-closed cases leave the original binary untouched.
            bad_cases = []
            bad_sums = tmp / "SHA256SUMS-bad"
            bad_sums.write_text(f"{'0' * 64}  {good_archive.name}\n", encoding="utf-8")
            bad_cases.append(("wrong sha256", good_archive, bad_sums))

            dup_sums = tmp / "SHA256SUMS-dup"
            dup_sums.write_text(
                f"{good_hash}  {good_archive.name}\n{'0' * 64}  {good_archive.name}\n",
                encoding="utf-8",
            )
            bad_cases.append(("duplicate checksum entry", good_archive, dup_sums))

            trav_archive = tmp / "traversal.tar.gz"
            make_tar(trav_archive, [("../evil", "file", b"evil\n", 0o755)])
            trav_sums = tmp / "SHA256SUMS-trav"
            trav_sums.write_text(f"{sha256_of(trav_archive)}  {trav_archive.name}\n", encoding="utf-8")
            bad_cases.append(("path traversal member", trav_archive, trav_sums))

            sym_archive = tmp / "symlink.tar.gz"
            make_tar(sym_archive, [("spoor", "symlink", "/bin/sh", 0o777)])
            sym_sums = tmp / "SHA256SUMS-sym"
            sym_sums.write_text(f"{sha256_of(sym_archive)}  {sym_archive.name}\n", encoding="utf-8")
            bad_cases.append(("symlink member", sym_archive, sym_sums))

            for idx, (label, archive, sums) in enumerate(bad_cases):
                bdir = tmp / f"bin-bad-{idx}"
                b = copy_binary(bin_src, bdir)
                before = b.read_bytes()
                r = run([str(b), "upgrade", "--archive", str(archive), "--checksums", str(sums), "--version", "9.9.9", "--yes"], env=env)
                assert r.returncode != 0, (label, r.stdout, r.stderr)
                assert b.read_bytes() == before, label
                assert not (tmp / "evil").exists(), label
                assert not list(bdir.glob(".spoor-upgrade-*")), label
            print("ok   fail-closed rejects bad checksum, duplicate entry, traversal and symlink")
        finally:
            run([str(bin_src), "daemon", "stop"], env=env)

    print("ALL UPGRADE TESTS PASSED")


if __name__ == "__main__":
    main()
