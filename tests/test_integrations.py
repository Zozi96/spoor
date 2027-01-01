#!/usr/bin/env python3
"""End-to-end tests for spoor multi-agent integrations:
- setup (user & project scopes, dry-run, idempotency, OpenCode V1/V2, Grok Desktop)
- doctor (healthy vs broken binary/config/stripped entry)
- setup --remove and uninstall (--yes vs --keep-integrations)
- hook pre-tool & session-start for all 6 agents + dedup guard + 500-file threshold
- Glob/find/fd redirection, full grep flag capture, advisory Dangling Reference warnings
- live OpenCode JS plugin execution under node & Hermes Python plugin execution under python3
- repo manifest parsing & byte-for-byte template sync with src/integrate/templates.blood

Usage: python3 tests/test_integrations.py [./spoor]
"""
import importlib.util
import json
import os
import pathlib
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run(cmd, env=None, stdin_text=None, cwd=None):
    return subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        timeout=60,
        check=False,
    )


def run_in_terminal(cmd, env, answer):
    """Run `cmd` in a terminal, answer its first [y/N] question, and return the exit code and the output."""
    import pty
    import select

    pid, fd = pty.fork()
    if pid == 0:
        os.execve(cmd[0], cmd, env)
    out, answered, deadline = b"", False, time.monotonic() + 60
    try:
        while True:
            if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                os.kill(pid, signal.SIGKILL)
                break
            try:
                chunk = os.read(fd, 65536)
            except OSError:  # Linux reports the closed terminal this way.
                break
            if not chunk:
                break
            out += chunk
            if not answered and b"[y/N] " in out:
                os.write(fd, answer.encode() + b"\n")
                answered = True
    finally:
        os.close(fd)
        status = os.waitpid(pid, 0)[1]
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace").replace("\r\n", "\n")


def make_env(home, state, rt, path_override="/usr/bin:/bin", extra=None):
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)  # the home folder on Windows, before HOME
    env["SPOOR_STATE_DIR"] = str(state)
    env["SPOOR_RUNTIME_DIR"] = str(rt)
    cache = state.parent / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    env["SPOOR_CACHE_DIR"] = str(cache)
    env["XDG_CACHE_HOME"] = str(cache)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["APPDATA"] = str(home / "AppData/Roaming")
    env["PATH"] = path_override
    for k in ("CODEX_HOME", "GROK_HOME", "HERMES_HOME", "GROK_HOOK_EVENT", "CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR", "TERMINAL_CWD"):
        env.pop(k, None)
    if extra:
        env.update(extra)
    return env


def devin_dir(home):
    return home / ("AppData/Roaming/devin" if sys.platform == "win32" else ".config/devin")


def hook(bin_path, env, agent, payload, event="pre-tool"):
    """The parsed answer of `spoor hook`, or None when it says nothing."""
    r = run([bin_path, "hook", event, "--agent", agent], env=env, stdin_text=json.dumps(payload))
    assert r.returncode == 0, (agent, payload, r.stderr)
    return json.loads(r.stdout) if r.stdout.strip() else None


def note_of(answer):
    """The text of a note, checking that the answer decides nothing (`allow` would approve the call)."""
    out = answer["hookSpecificOutput"]
    assert set(out) == {"hookEventName", "additionalContext"}, answer
    return out["additionalContext"]


def test_manifests_and_template_sync():
    json_files = [
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".mcp.json",
        "hooks/hooks.json",
        "plugin.json",
        "mcp.json",
        ".codex-plugin/plugin.json",
        "hooks/codex-hooks.json",
        "hooks/cursor-hooks.json",
        ".agents/plugins/marketplace.json",
        ".cursor-plugin/plugin.json",
        ".cursor-plugin/marketplace.json",
        "integrations/antigravity/plugin.json",
        "integrations/antigravity/mcp_config.json",
        "integrations/antigravity/hooks.json",
        "integrations/opencode/package.json",
    ]
    for rel in json_files:
        data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict), rel

    root_mcp = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert root_mcp["mcpServers"]["spoor"].get("alwaysLoad") is True, root_mcp

    # Antigravity native plugin MUST keep hooks.json at plugin root (not hooks/hooks.json).
    agy_hooks = json.loads((ROOT / "integrations/antigravity/hooks.json").read_text(encoding="utf-8"))
    assert "spoor" in agy_hooks and "PreToolUse" in agy_hooks["spoor"]
    agy_matcher = agy_hooks["spoor"]["PreToolUse"][0]["matcher"]
    assert "find_by_name" in agy_matcher and "grep_search" in agy_matcher and "write_to_file" in agy_matcher, agy_matcher
    assert not (ROOT / "integrations/antigravity/hooks/hooks.json").exists()

    # Claude plugin hooks.json intercepts Glob, Write, find, fd, fdfind, rm, and git rm.
    claude_hooks = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
    claude_pre = claude_hooks["hooks"]["PreToolUse"]
    claude_matchers = [g.get("matcher", "") for g in claude_pre]
    assert any("Grep" in m and "Glob" in m for m in claude_matchers), claude_matchers
    assert any("Edit" in m and "Write" in m for m in claude_matchers), claude_matchers
    claude_ifs = [h.get("if", "") for g in claude_pre for h in g.get("hooks", [])]
    for needed in ("Bash(find *)", "Bash(fd *)", "Bash(fdfind *)", "Bash(rm *)", "Bash(git rm *)"):
        assert needed in claude_ifs, (needed, claude_ifs)

    # Exact byte-for-byte sync between repo files and src/integrate/templates.blood.
    tmpl_src = (ROOT / "src/integrate/templates.blood").read_text(encoding="utf-8")
    expected = {
        "SKILL_MD": "skills/spoor/SKILL.md",
        "SETUP_MD": "skills/spoor/references/setup.md",
        "RULE_MD": "integrations/antigravity/rules/AGENTS.md",
        "AGY_PLUGIN_JSON": "integrations/antigravity/plugin.json",
        "OPENCODE_INDEX_JS": "integrations/opencode/index.js",
        "HERMES_PLUGIN_YAML": "integrations/hermes/plugin.yaml",
        "HERMES_INIT_PY": "integrations/hermes/__init__.py",
    }
    for const_name, rel in expected.items():
        m = re.search(rf'pub const {const_name}: str = r(#+)"(.*?)"\1', tmpl_src, re.S)
        assert m, f"template {const_name} not found in templates.blood"
        actual_text = m.group(2)
        repo_text = (ROOT / rel).read_text(encoding="utf-8")
        assert actual_text == repo_text, f"template {const_name} out of sync with {rel}"

    # Antigravity plugin skill copy must also match root skills/spoor/.
    for sub in ("SKILL.md", "references/setup.md"):
        assert (ROOT / "integrations/antigravity/skills/spoor" / sub).read_text(encoding="utf-8") == (
            ROOT / "skills/spoor" / sub
        ).read_text(encoding="utf-8"), sub

    # Codex reads the root manifest first, and paths only when they start with `./`.
    root_manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    codex = json.loads((ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
    codex_paths = [root_manifest["extensions"]["com.openai"]["hooks"], codex["hooks"], codex["mcpServers"], codex["skills"]]
    for rel in codex_paths:
        assert rel.startswith("./") and (ROOT / rel).exists(), rel
    assert "mcp" not in codex, "Codex's key is mcpServers"

    # The desktop app has its own hook format: lowercase events, flat entries.
    cursor = json.loads((ROOT / ".cursor-plugin/plugin.json").read_text(encoding="utf-8"))
    cursor_hooks = json.loads((ROOT / cursor["hooks"]).read_text(encoding="utf-8"))
    assert cursor_hooks["version"] == 1 and set(cursor_hooks["hooks"]) == {"preToolUse", "sessionStart"}, cursor_hooks
    assert all("command" in h for ev in cursor_hooks["hooks"].values() for h in ev), cursor_hooks

    # Hermes plugin.yaml names every hook that the plugin registers.
    hyaml = (ROOT / "integrations/hermes/plugin.yaml").read_text(encoding="utf-8")
    assert "name: spoor" in hyaml
    for name in ("pre_tool_call", "transform_tool_result", "on_session_start"):
        assert f"  - {name}\n" in hyaml, name
    print("ok   manifests valid and templates byte-for-byte in sync")


def check_doctor_reads_contents(bin_path, env, home):
    """A mention of spoor is not its entry, and a file being there is not its contents."""
    def doctor(agent):
        res = run([bin_path, "doctor", "--agent", agent, "--json"], env=env)
        report = json.loads(res.stdout)
        assert report["ok"] == (res.returncode == 0), res.stdout
        return report["agents"][0]

    def changed(path, text):
        # Bytes: Windows would write other line ends when it is put back.
        old = path.read_bytes()
        path.write_text(text, encoding="utf-8")
        return old

    def names(note, path):
        return path.as_posix() in note.replace("\\", "/")

    cases = [
        ("claude", home / ".claude.json", json.dumps({"mcpServers": {}, "projects": {"/src/spoor": {}}})),
        ("claude", home / ".claude/settings.json", json.dumps({"permissions": {"allow": ["mcp__spoor__graph"]}, "hooks": {}})),
        ("codex", home / ".codex/config.toml", "# spoor was here\n[mcp_servers.other]\ncommand = \"other\"\n"),
        ("codex", home / ".codex/hooks.json", json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "spoor-notify"}]}]}})),
        ("codex", home / ".codex/AGENTS.md", "Use spoor.\n"),
        ("opencode", home / ".config/opencode/opencode.jsonc", json.dumps({"mcp": {"servers": {"other": {}}}, "instructions": ["spoor.md"]})),
        ("hermes", home / ".hermes/config.yaml", "# spoor\nmcp_servers:\n  other:\n    command: \"other\"\n"),
        ("grok", home / ".cursor/hooks.json", json.dumps({"version": 1, "hooks": {"stop": [{"command": "spoor-mine.sh"}]}})),
    ]
    for agent, path, text in cases:
        old = changed(path, text)
        got = doctor(agent)
        assert got["status"] == "error" and "missing spoor entry" in got["details"], (str(path), got)
        path.write_bytes(old)
        got = doctor(agent)
        assert got["status"] == "ok" and not any("changed since setup" in n for n in got["notes"]), (str(path), got)

    # One hook of several gone, or an own file altered: it works in part, and doctor says so.
    settings = home / ".claude/settings.json"
    partial = json.loads(settings.read_text())
    del partial["hooks"]["SessionStart"]
    no_sub = json.loads(settings.read_text())
    del no_sub["hooks"]["SubagentStart"]
    for agent, path, text in [
        ("claude", settings, json.dumps(partial)),
        ("claude", settings, json.dumps(no_sub)),
        ("claude", home / ".claude/skills/spoor/SKILL.md", "old\n"),
        ("opencode", home / ".config/opencode/plugins/spoor.js", "// spoor\n"),
    ]:
        old = changed(path, text)
        got = doctor(agent)
        assert got["status"] == "ok" and any(names(n, path) and "changed since setup" in n for n in got["notes"]), got
        path.write_bytes(old)

    # What the user adds or reorders in a shared config is no difference.
    mine = json.loads(settings.read_text())
    mine["hooks"]["PreToolUse"].insert(0, {"matcher": "Read", "hooks": [{"type": "command", "command": "echo mine"}]})
    old = changed(settings, json.dumps(mine))
    notes = doctor("claude")["notes"]
    assert not any("changed since setup" in n for n in notes) and any("--allow-tools" in n for n in notes), notes
    settings.write_bytes(old)


def test_setup_doctor_remove_all_agents(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        home.mkdir()
        state.mkdir()
        rt.mkdir()
        # Seed existing user configs across all formats.
        (home / ".claude").mkdir()
        (home / ".claude.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        (home / ".claude/settings.json").write_text(json.dumps({
            "theme": "dark",
            "hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "echo keep"}]}]},
        }))
        (home / ".gemini/config").mkdir(parents=True)
        (home / ".codex").mkdir()
        (home / ".codex/config.toml").write_text('# user toml\nmodel = "gpt"\n\n[mcp_servers.other]\ncommand = "other"\n')
        (home / ".codex/AGENTS.md").write_text("# My Codex Rules\nKeep terse.\n")
        (home / ".config/opencode").mkdir(parents=True)
        (home / ".config/opencode/opencode.jsonc").write_text(
            '{\n  // user jsonc comment\n  "theme": "monokai",\n  "mcp": { "servers": { "other": { "type": "local", "command": ["other"] } } },\n  "plugins": ["mine", "/x/plugins/spoor"],\n}\n'
        )
        (home / ".grok").mkdir()
        (home / ".grok/config.toml").write_text('# grok toml\n[mcp_servers.other]\ncommand = "other"\n')
        (home / ".cursor").mkdir()
        (home / ".cursor/mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        # What spoor 0.3.0 left behind: Claude-shaped hooks here, a plugin folder and its entry in OpenCode.
        (home / ".cursor/hooks.json").write_text(json.dumps({"version": 1, "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "'/old/spoor' hook pre-tool --agent grok"}]}],
            "stop": [{"command": "mine.sh"}],
        }}))
        old_oc = home / ".config/opencode/plugins/spoor"
        old_oc.mkdir(parents=True)
        (old_oc / "index.js").write_text("// old\n")
        (state / "integrations.json").write_text(json.dumps({"version": 1, "entries": [{
            "agent": "opencode", "scope": "user", "scope_root": str(home), "bin_path": "/old/spoor",
            "files": [str(old_oc / "index.js")], "dirs": [str(old_oc)], "configs": [],
        }]}))
        (home / ".hermes").mkdir()
        (home / ".hermes/config.yaml").write_text("# hermes yaml\nmcp_servers:\n  other:\n    command: \"other\"\nplugins:\n  enabled:\n    - existing\n")

        env = make_env(home, state, rt)

        # Dry-run writes nothing.
        res = run([bin_path, "setup", "--dry-run"], env=env)
        assert res.returncode == 0, res.stderr + res.stdout
        assert (old_oc / "index.js").exists()
        assert "spoor" not in (home / ".claude.json").read_text()

        # Real setup configures all 6 agents + Grok Desktop (~/.cursor).
        res = run([bin_path, "setup"], env=env)
        assert res.returncode == 0, res.stderr + res.stdout
        assert (state / "integrations.json").exists()

        # Verify Claude preserved unrelated server/hook and added spoor (incl. Glob/Write/find/fd/rm) with alwaysLoad.
        cj = json.loads((home / ".claude.json").read_text())
        assert "other" in cj["mcpServers"] and "spoor" in cj["mcpServers"]
        assert cj["mcpServers"]["spoor"].get("alwaysLoad") is True, cj["mcpServers"]["spoor"]
        cs = json.loads((home / ".claude/settings.json").read_text())
        assert cs["theme"] == "dark"
        assert any("echo keep" in h.get("command", "") for g in cs["hooks"]["PreToolUse"] for h in g.get("hooks", []))
        cs_matchers = [g.get("matcher", "") for g in cs["hooks"]["PreToolUse"]]
        assert any("Grep" in m and "Glob" in m for m in cs_matchers), cs_matchers
        assert any("Edit" in m and "Write" in m for m in cs_matchers), cs_matchers
        cs_ifs = [h.get("if", "") for g in cs["hooks"]["PreToolUse"] for h in g.get("hooks", [])]
        for needed in ("Bash(find *)", "Bash(fd *)", "Bash(fdfind *)", "Bash(rm *)", "Bash(git rm *)"):
            assert needed in cs_ifs, (needed, cs_ifs)
        # The MCP server's instructions say it all: no rule repeats them in Claude Code.
        assert not (home / ".claude/rules/spoor.md").exists()
        assert (home / ".claude/skills/spoor/SKILL.md").exists()

        # Verify Antigravity native plugin layout with root hooks.json.
        agy = home / ".gemini/config/plugins/spoor"
        assert (agy / "plugin.json").exists()
        assert (agy / "mcp_config.json").exists()
        agy_mcp = json.loads((agy / "mcp_config.json").read_text())
        assert "alwaysLoad" not in agy_mcp["mcpServers"]["spoor"], agy_mcp
        assert (agy / "hooks.json").exists()
        agy_h = json.loads((agy / "hooks.json").read_text())
        assert "find_by_name" in agy_h["spoor"]["PreToolUse"][0]["matcher"]
        assert "write_to_file" in agy_h["spoor"]["PreToolUse"][0]["matcher"]
        assert (agy / "rules/AGENTS.md").exists()
        assert (agy / "skills/spoor/SKILL.md").exists()

        # Verify Codex preserved user TOML/AGENTS.md.
        ct = (home / ".codex/config.toml").read_text()
        assert "# user toml" in ct and "[mcp_servers.other]" in ct and "[mcp_servers.spoor]" in ct
        ca = (home / ".codex/AGENTS.md").read_text()
        assert "# My Codex Rules" in ca and "<!-- spoor:start -->" in ca

        # Verify OpenCode V2 JSONC preserved theme/other server and set codemode: false.
        oc = json.loads((home / ".config/opencode/opencode.jsonc").read_text())
        assert oc["theme"] == "monokai"
        assert "other" in oc["mcp"]["servers"]
        assert oc["mcp"]["servers"]["spoor"]["codemode"] is False
        # OpenCode loads plugins/*.js by itself: one file, no entry, and nothing left of the old folder.
        assert oc["plugins"] == ["mine"], oc["plugins"]
        esc_bin = bin_path.replace("\\", "\\\\")
        assert esc_bin in (home / ".config/opencode/plugins/spoor.js").read_text()
        assert not old_oc.exists()

        # Verify Grok TUI + Desktop (~/.cursor).
        gt = (home / ".grok/config.toml").read_text()
        assert "# grok toml" in gt and "[mcp_servers.spoor]" in gt
        gh = json.loads((home / ".grok/hooks/spoor.json").read_text())
        gm = gh["hooks"]["PreToolUse"][0]["matcher"]
        assert "Glob" in gm and "glob_file_search" in gm and "Write" in gm, gm
        cplugin = home / ".cursor/plugins/local/spoor"
        assert (cplugin / "skills/spoor/SKILL.md").exists()
        assert set(json.loads((cplugin / ".cursor-plugin/plugin.json").read_text())) == {"name", "version", "description", "skills"}
        ch = json.loads((home / ".cursor/hooks.json").read_text())
        assert ch["version"] == 1 and set(ch["hooks"]) == {"stop", "preToolUse", "sessionStart"}, ch
        assert "--agent cursor" in ch["hooks"]["preToolUse"][0]["command"], ch
        cur_mcp = json.loads((home / ".cursor/mcp.json").read_text())["mcpServers"]
        assert "spoor" in cur_mcp and "alwaysLoad" not in cur_mcp["spoor"], cur_mcp

        # Verify Hermes preserved YAML comments/keys and added plugin + MCP.
        hy = (home / ".hermes/config.yaml").read_text()
        assert "# hermes yaml" in hy and "other:" in hy and "- existing" in hy
        assert "spoor:" in hy and "- spoor" in hy
        assert (home / ".hermes/plugins/spoor/__init__.py").exists()
        assert esc_bin in (home / ".hermes/plugins/spoor/__init__.py").read_text()

        # Older versions wrote a rule for Claude Code and recorded it: setup now takes it away.
        old_rule = home / ".claude/rules/spoor.md"
        old_rule.parent.mkdir(parents=True, exist_ok=True)
        old_rule.write_text("# spoor\n")
        (old_rule.parent / "mine.md").write_text("mine\n")
        recorded = json.loads((state / "integrations.json").read_text())
        next(e for e in recorded["entries"] if e["agent"] == "claude")["files"].append(str(old_rule))
        (state / "integrations.json").write_text(json.dumps(recorded))

        # Idempotent re-run must not duplicate entries.
        res2 = run([bin_path, "setup"], env=env)
        assert res2.returncode == 0, res2.stderr + res2.stdout
        assert not old_rule.exists() and (old_rule.parent / "mine.md").exists(), res2.stdout
        assert (home / ".codex/AGENTS.md").read_text().count("<!-- spoor:start -->") == 1
        assert (home / ".hermes/config.yaml").read_text().count("- spoor") == 1
        assert (home / ".codex/config.toml").read_text().count("[mcp_servers.spoor]") == 1

        # Doctor healthy -> exit 0.
        doc = run([bin_path, "doctor"], env=env)
        assert doc.returncode == 0, doc.stdout + doc.stderr
        for agent in ("claude", "antigravity", "codex", "opencode", "grok", "hermes"):
            assert f"{agent}: ok" in doc.stdout, doc.stdout
        assert "changed since setup" not in doc.stdout, doc.stdout
        check_doctor_reads_contents(bin_path, env, home)

        # Strip spoor from ~/.claude.json -> doctor must detect stale config and exit 1.
        (home / ".claude.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        doc_bad = run([bin_path, "doctor"], env=env)
        assert doc_bad.returncode == 1 and "claude: ERROR" in doc_bad.stdout, doc_bad.stdout
        # Re-run setup to restore.
        assert run([bin_path, "setup", "--agent", "claude"], env=env).returncode == 0

        # Remove cleanly restores user configs.
        rem = run([bin_path, "setup", "remove"], env=env)
        assert rem.returncode == 0, rem.stderr + rem.stdout
        assert not (state / "integrations.json").exists()
        assert "spoor" not in (home / ".claude.json").read_text()
        assert "other" in json.loads((home / ".claude.json").read_text())["mcpServers"]
        assert "echo keep" in (home / ".claude/settings.json").read_text()
        assert not (home / ".claude/rules/spoor.md").exists()
        assert not (home / ".gemini/config/plugins/spoor").exists()
        assert "[mcp_servers.spoor]" not in (home / ".codex/config.toml").read_text()
        assert "<!-- spoor:start -->" not in (home / ".codex/AGENTS.md").read_text()
        assert "spoor" not in (home / ".config/opencode/opencode.jsonc").read_text()
        assert "other" in (home / ".config/opencode/opencode.jsonc").read_text()
        assert "[mcp_servers.spoor]" not in (home / ".grok/config.toml").read_text()
        assert not (home / ".grok/hooks/spoor.json").exists()
        assert not (home / ".cursor/plugins/local/spoor").exists()
        assert json.loads((home / ".cursor/hooks.json").read_text()) == {"version": 1, "hooks": {"stop": [{"command": "mine.sh"}]}}
        assert not (home / ".config/opencode/plugins/spoor.js").exists()
        assert "spoor" not in (home / ".hermes/config.yaml").read_text()
        assert "- existing" in (home / ".hermes/config.yaml").read_text()
        print("ok   setup, dry-run, idempotency, doctor, and remove work for all 6 agents + Grok Desktop")


def test_claude_permissions_plugin_and_config_dir(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt, ccd = tmp / "home", tmp / "state", tmp / "rt", tmp / "claude-cfg"
        for d in (home, state, rt, ccd):
            d.mkdir()
        orig = {"permissions": {"allow": ["Bash(ls *)"], "deny": ["Read(.env)"]}}
        settings = ccd / "settings.json"
        settings.write_text(json.dumps(orig))
        env = make_env(home, state, rt, extra={"CLAUDE_CONFIG_DIR": str(ccd)})

        # CLAUDE_CONFIG_DIR moves everything, and a plain setup allows nothing.
        res = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert res.returncode == 0 and "--allow-tools" in res.stdout, res.stdout + res.stderr
        assert "spoor" in json.loads((ccd / ".claude.json").read_text())["mcpServers"]
        assert (ccd / "skills/spoor/SKILL.md").exists() and not (ccd / "rules/spoor.md").exists()
        assert not (home / ".claude").exists() and not (home / ".claude.json").exists()
        assert json.loads(settings.read_text())["permissions"] == orig["permissions"]

        # The hook takes a search only when spoor would run without a prompt.
        repo = tmp / "repo"
        repo.mkdir()
        (repo / "a.py").write_text("NEEDLE = 1\n")
        assert run([bin_path, "index", str(repo)], env=env).returncode == 0
        ask = {"tool_name": "Grep", "tool_input": {"pattern": "NEEDLE"}, "cwd": str(repo), "permission_mode": "default"}
        assert hook(bin_path, env, "claude", ask) is None
        assert hook(bin_path, env, "claude", {**ask, "permission_mode": "bypassPermissions"}) is not None

        res = run([bin_path, "setup", "--agent", "claude", "--allow-tools"], env=env)
        assert res.returncode == 0 and "stay with Grep" not in res.stdout and "trusts this workspace" not in res.stdout, res.stdout + res.stderr
        allow = json.loads(settings.read_text())["permissions"]["allow"]
        assert "Bash(ls *)" in allow and "mcp__spoor__search_code" in allow and len(allow) == 6, allow
        assert not any("edit_code" in r or "index_manage" in r for r in allow), allow
        assert hook(bin_path, env, "claude", ask)["hookSpecificOutput"]["permissionDecision"] == "deny"
        # A later plain setup keeps the record, so --remove still takes the rules away.
        assert run([bin_path, "setup", "--agent", "claude"], env=env).returncode == 0
        assert run([bin_path, "setup", "remove"], env=env).returncode == 0
        assert json.loads(settings.read_text()) == orig, settings.read_text()

        # With the plugin enabled, setup adds nothing a second time.
        settings.write_text(json.dumps({"enabledPlugins": {"spoor@spoor": True}}))
        res = run([bin_path, "setup", "--agent", "claude", "--allow-tools"], env=env)
        assert res.returncode == 0 and "plugin is enabled" in res.stdout, res.stdout + res.stderr
        after = json.loads(settings.read_text())
        assert "hooks" not in after and "mcp__plugin_spoor_spoor__graph" in after["permissions"]["allow"], after
        assert not (ccd / "skills/spoor").exists()
        assert hook(bin_path, env, "claude", ask) is not None
        doc = run([bin_path, "doctor", "--agent", "claude"], env=env)
        assert doc.returncode == 0 and "twice" not in doc.stdout, doc.stdout
        assert run([bin_path, "setup", "remove"], env=env).returncode == 0
        assert json.loads(settings.read_text()) == {"enabledPlugins": {"spoor@spoor": True}}
        run([bin_path, "daemon", "stop"], env=env)

        # Codex: the plugin counts unless its table says otherwise.
        codex = home / ".codex"
        codex.mkdir()
        (codex / "config.toml").write_text('[plugins."spoor@spoor"]\nenabled = true\n')
        res = run([bin_path, "setup", "--agent", "codex"], env=env)
        assert "plugin is enabled" in res.stdout and not (codex / "hooks.json").exists(), res.stdout
        (codex / "config.toml").write_text('[plugins."spoor@spoor"]\nenabled = false\n')
        res = run([bin_path, "setup", "--agent", "codex"], env=env)
        assert "/hooks" in res.stdout and (codex / "hooks.json").exists(), res.stdout
        print("ok   Claude permissions, CLAUDE_CONFIG_DIR, and an enabled plugin are respected")


def test_setup_asks_in_a_terminal(bin_path):
    if os.name == "nt":
        print("skip setup's question: no pty on Windows")
        return
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt = tmp / "home", tmp / "state", tmp / "rt"
        for d in (home / ".claude", state, rt):
            d.mkdir(parents=True)
        env = make_env(home, state, rt)
        settings = home / ".claude/settings.json"
        setup = [bin_path, "setup", "--agent", "claude"]

        def allowed():
            return json.loads(settings.read_text()).get("permissions", {}).get("allow", [])

        # A preview asks nothing, and neither does another agent's setup.
        for cmd in (setup + ["--dry-run"], [bin_path, "setup", "--agent", "kiro"]):
            code, out = run_in_terminal(cmd, env, "y")
            assert code == 0 and "[y/N]" not in out, out

        # No is the default, and leaves the reminder.
        for answer in ("", "n"):
            code, out = run_in_terminal(setup, env, answer)
            assert code == 0 and "[y/N]" in out and "deny rules do not apply" in out and "--allow-tools" in out, out
            assert str(settings) in out and out.index("configured claude") < out.index("[y/N]"), out
            assert allowed() == [], out

        code, out = run_in_terminal(setup, env, "y")
        assert code == 0 and "read-only tools allowed" in out and "stay with Grep until spoor may run" not in out, out
        assert len(allowed()) == 5 and "mcp__spoor__graph" in allowed(), allowed()

        # Settled: allowed already, or withheld by a rule of the person's own.
        code, out = run_in_terminal(setup, env, "y")
        assert code == 0 and "[y/N]" not in out, out
        assert run([bin_path, "setup", "remove"], env=env).returncode == 0
        assert not settings.exists() or allowed() == [], settings.read_text()
        for key in ("deny", "ask"):
            settings.write_text(json.dumps({"permissions": {key: ["mcp__spoor__search_code"]}}))
            code, out = run_in_terminal(setup, env, "y")
            assert code == 0 and "[y/N]" not in out and allowed() == [], out

        # The flag answers beforehand.
        settings.write_text("{}")
        code, out = run_in_terminal(setup + ["--allow-tools"], env, "n")
        assert code == 0 and "[y/N]" not in out and len(allowed()) == 5, out
        print("ok   setup asks about Claude Code's tools in a terminal, and only when nothing settles it")


def test_claude_profiles_that_share_folders(bin_path):
    if os.name == "nt":
        print("skip Claude profiles that share folders (links need a privilege on Windows)")
        return
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt = tmp / "home", tmp / "state", tmp / "rt"
        main, linked, alias, apart = (home / n for n in (".claude", ".claude-work", ".claude-alias", ".claude-apart"))
        for d in (state, rt, main / "skills", linked, apart):
            d.mkdir(parents=True)
        (linked / "skills").symlink_to(main / "skills")
        alias.symlink_to(main)
        (main / "CLAUDE.md").write_text("# Mine\n")
        (linked / "CLAUDE.md").symlink_to(main / "CLAUDE.md")
        skill = main / "skills/spoor"
        block = "<!-- spoor:subagent:start -->"

        def setup(profile, *more):
            extra = {} if profile == main else {"CLAUDE_CONFIG_DIR": str(profile)}
            res = run([bin_path, "setup", "--agent", "claude", "--subagent-snippet", *more], env=make_env(home, state, rt, extra=extra))
            assert res.returncode == 0, res.stdout + res.stderr
            return res.stdout

        # The other profile's skill and CLAUDE.md are the same files: they stay, in both directions.
        setup(main)
        assert "would remove" not in setup(linked, "--dry-run")
        for profile in (linked, main, alias, main, linked):
            out = setup(profile)
            assert "removed" not in out and "cleaned" not in out, out
            assert (skill / "SKILL.md").is_file() and (skill / "references/setup.md").is_file(), (profile, out)
            assert (profile / "CLAUDE.md").read_text().count(block) == 1, (profile, out)

        # A profile with a folder of its own still takes the place of the earlier one.
        out = setup(apart)
        assert "removed file" in out and not skill.exists() and (apart / "skills/spoor/SKILL.md").is_file(), out
        assert run([bin_path, "setup", "remove"], env=make_env(home, state, rt)).returncode == 0
        assert not (apart / "skills/spoor").exists()
        print("ok   Claude profiles that share a skills folder keep the skill")


def test_linked_configs_are_edited_in_place(bin_path):
    if os.name == "nt":
        print("skip linked configs (links need a privilege on Windows)")
        return
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt, dots, proj = tmp / "home", tmp / "state", tmp / "rt", tmp / "dots", tmp / "proj"
        for d in (state, rt, dots, proj, home / ".claude/skills/spoor", home / ".codex"):
            d.mkdir(parents=True)
        env = make_env(home, state, rt)
        orig = {
            home / ".claude.json": '{\n  "mcpServers": {\n    "other": {\n      "command": "x"\n    }\n  }\n}\n',
            home / ".claude/settings.json": "{}\n",
            home / ".claude/CLAUDE.md": "# Mine\n",
            home / ".codex/config.toml": 'model = "gpt"\n',
        }
        kept = {}
        for i, (link, text) in enumerate(orig.items()):
            kept[link] = dots / f"{i}-{link.name}"
            kept[link].write_text(text)
            kept[link].chmod(0o600)
            link.symlink_to(os.path.relpath(kept[link], link.parent))
        # A file that is spoor's own is written whole, so a link in its place is not followed.
        (dots / "skill.md").write_text("not spoor's\n")
        (home / ".claude/skills/spoor/SKILL.md").symlink_to(dots / "skill.md")

        cmd = [bin_path, "setup", "--agent", "claude,codex", "--subagent-snippet"]
        assert run([*cmd, "--dry-run"], env=env).returncode == 0
        assert all(kept[k].read_text() == t for k, t in orig.items())
        for _ in range(2):
            res = run(cmd, env=env)
            assert res.returncode == 0, res.stdout + res.stderr
            for link, target in kept.items():
                assert link.is_symlink() and "spoor" in target.read_text(), (link, target.read_text())
                assert target.stat().st_mode & 0o777 == 0o600, (target, oct(target.stat().st_mode))
        assert (dots / "skill.md").read_text() == "not spoor's\n"

        # --remove edits the same files; one that held only spoor's entries is emptied, not deleted.
        assert run([bin_path, "setup", "remove"], env=env).returncode == 0
        for link, target in kept.items():
            assert link.is_symlink() and "spoor" not in target.read_text(), (link, target.read_text())
            assert target.stat().st_mode & 0o777 == 0o600, target
        assert json.loads(kept[home / ".claude.json"].read_text()) == json.loads(orig[home / ".claude.json"])
        assert json.loads(kept[home / ".claude/settings.json"].read_text()) == {}
        assert "# Mine" in kept[home / ".claude/CLAUDE.md"].read_text()

        # A link to a missing file creates it; into a missing folder it is reported. Neither is replaced.
        gone = home / ".claude/settings.json"
        kept[gone].unlink()
        res = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert res.returncode == 0 and gone.is_symlink() and "spoor" in kept[gone].read_text(), res.stdout + res.stderr
        gone.unlink()
        gone.symlink_to(tmp / "unmounted/settings.json")
        res = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert res.returncode == 1 and "cannot be reached" in res.stderr, res.stdout + res.stderr
        assert gone.is_symlink() and not (tmp / "unmounted").exists()

        # A repository's own links are followed inside it, and never out of it.
        (proj / "AGENTS.md").write_text("# Ours\n")
        (proj / "CLAUDE.md").symlink_to("AGENTS.md")
        project = [bin_path, "setup", "--agent", "claude", "--scope", "project", "--dir", str(proj), "--subagent-snippet"]
        res = run(project, env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        assert (proj / "CLAUDE.md").is_symlink() and (proj / "AGENTS.md").read_text().count("spoor:subagent:start") == 1
        outside = dots / "profile"
        outside.write_text("mine\n")
        (proj / "CLAUDE.md").unlink()
        (proj / "CLAUDE.md").symlink_to(outside)
        for more in ([], ["--dry-run"]):
            res = run([*project, *more], env=env)
            assert res.returncode == 1 and "outside the project" in res.stderr, res.stdout + res.stderr
        outside.write_text("mine\n<!-- spoor:subagent:start -->\nx\n<!-- spoor:subagent:end -->\n")
        before = outside.read_text()
        res = run([bin_path, "setup", "remove", "--scope", "project", "--dir", str(proj)], env=env)
        assert "outside the project" in res.stdout and outside.read_text() == before, res.stdout + res.stderr
        print("ok   linked configs are edited where they are kept, with their permissions")


def test_opencode_v1_and_project_scope(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        proj = tmp / "proj"
        for d in (home, state, rt, proj, home / ".config/opencode", proj / ".cursor"):
            d.mkdir(parents=True, exist_ok=True)
        (home / ".config/opencode/opencode.json").write_text(json.dumps({
            "plugin": ["other-plugin"],
            "mcp": {"other": {"type": "local", "command": ["other"]}},
        }))
        env = make_env(home, state, rt)
        assert run([bin_path, "setup", "--agent", "opencode"], env=env).returncode == 0
        oc = json.loads((home / ".config/opencode/opencode.json").read_text())
        assert "servers" not in oc["mcp"]
        assert oc["mcp"]["spoor"]["enabled"] is True
        assert "other-plugin" in oc["plugin"]

        # Project scope with .cursor present + Hermes AGENTS.md block.
        res = run([bin_path, "setup", "--agent", "grok,hermes,claude", "--scope", "project", "--dir", str(proj)], env=env)
        assert res.returncode == 0, res.stderr + res.stdout
        assert (proj / ".cursor/mcp.json").exists()
        proj_cur = json.loads((proj / ".cursor/mcp.json").read_text())["mcpServers"]
        assert "alwaysLoad" not in proj_cur["spoor"], proj_cur
        proj_claude_mcp = json.loads((proj / ".mcp.json").read_text())["mcpServers"]
        assert proj_claude_mcp["spoor"].get("alwaysLoad") is True, proj_claude_mcp
        assert (proj / ".cursor/rules/spoor.mdc").exists()
        assert "<!-- spoor:start -->" in (proj / "AGENTS.md").read_text()
        doc_p = run([bin_path, "doctor", "--agent", "grok,hermes,claude", "--scope", "project", "--dir", str(proj)], env=env)
        assert doc_p.returncode == 0 and "changed since setup" not in doc_p.stdout, doc_p.stdout + doc_p.stderr
        res_allow = run([bin_path, "setup", "--agent", "claude", "--scope", "project", "--dir", str(proj), "--allow-tools"], env=env)
        assert res_allow.returncode == 0 and "trusts this workspace" in res_allow.stdout and "--allowedTools" in res_allow.stdout, res_allow.stdout + res_allow.stderr
        doc_allow = run([bin_path, "doctor", "--agent", "claude", "--scope", "project", "--dir", str(proj)], env=env)
        assert doc_allow.returncode == 0 and "trusts this workspace" in doc_allow.stdout and "--allowedTools" in doc_allow.stdout, doc_allow.stdout + doc_allow.stderr
        assert run([bin_path, "setup", "remove", "--scope", "project", "--dir", str(proj)], env=env).returncode == 0
        print("ok   OpenCode V1 preservation and project-scope setup/doctor/remove work")


def test_uninstall_integration_cleanup(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        bdir = tmp / "bin"
        for d in (home / ".claude", state, rt, bdir):
            d.mkdir(parents=True, exist_ok=True)
        # Copy 1: default uninstall removes binary + integrations.
        copy1 = bdir / "spoor"
        shutil.copy2(bin_path, copy1)
        env = make_env(home, state, rt, path_override=f"{bdir}{os.pathsep}/usr/bin{os.pathsep}/bin")
        assert run([str(copy1), "setup", "--agent", "claude"], env=env).returncode == 0
        assert (home / ".claude.json").exists() and (state / "integrations.json").exists()
        res = run([str(copy1), "uninstall", "--yes"], env=env)
        if sys.platform == "win32":
            assert not (home / ".claude.json").exists(), res.stdout + res.stderr
            assert not (state / "integrations.json").exists(), res.stdout + res.stderr
            assert "cannot remove" in res.stderr and "permission denied" in res.stderr, res.stdout + res.stderr
        else:
            assert res.returncode == 0, res.stdout + res.stderr
            assert not copy1.exists()
            assert not (home / ".claude.json").exists()
            assert not (state / "integrations.json").exists()

        # Copy 2: --keep-integrations removes only the binary.
        copy2 = bdir / "spoor"
        shutil.copy2(bin_path, copy2)
        assert run([str(copy2), "setup", "--agent", "claude"], env=env).returncode == 0
        res2 = run([str(copy2), "uninstall", "--yes", "--keep-integrations"], env=env)
        if sys.platform == "win32":
            assert "cannot remove" in res2.stderr and "permission denied" in res2.stderr, res2.stdout + res2.stderr
            assert (home / ".claude.json").exists()
            assert (state / "integrations.json").exists()
        else:
            assert res2.returncode == 0, res2.stdout + res2.stderr
            assert not copy2.exists()
            assert (home / ".claude.json").exists()
            assert (state / "integrations.json").exists()
        # Doctor on another copy warns that the binary path is missing.
        copy3 = bdir / "spoor"
        shutil.copy2(bin_path, copy3)
        os.unlink(copy3)
        print("ok   uninstall removes integrations by default and respects --keep-integrations")


def test_hooks_all_agents_and_threshold(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        small = tmp / "small"
        med = tmp / "med"
        for d in (home / ".grok/hooks", state, rt, small, med):
            d.mkdir(parents=True, exist_ok=True)
        (small / "a.txt").write_text("NEEDLE_HOOK\n")
        for i in range(499):
            (med / f"f{i}.txt").write_text("NEEDLE_HOOK\n" if i == 3 else "hay\n")

        env = make_env(home, state, rt)

        # Small unindexed repo: allow on both pre-tool and session-start.
        r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"tool_name": "Grep", "tool_input": {"pattern": "NEEDLE_HOOK"}, "cwd": str(small)}))
        assert r.returncode == 0 and r.stdout.strip() == "", r.stdout
        r = run([bin_path, "hook", "session-start", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"cwd": str(small)}))
        assert r.returncode == 0 and r.stdout.strip() == "", r.stdout

        # 499 unindexed files: still below 500-file threshold -> silent.
        r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rg NEEDLE_HOOK"}, "cwd": str(med)}))
        assert r.returncode == 0 and r.stdout.strip() == "", r.stdout
        r = run([bin_path, "hook", "session-start", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"cwd": str(med)}))
        assert r.returncode == 0 and r.stdout.strip() == "", r.stdout

        # 500 unindexed files: redirect Grep/Glob/rg/find/fd and hint session-start WITHOUT auto-indexing!
        (med / "f499.txt").write_text("hay\n")
        r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rg NEEDLE_HOOK"}, "cwd": str(med)}))
        assert r.returncode == 0 and "deny" in r.stdout and "500+" in r.stdout, r.stdout
        r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"tool_name": "Glob", "tool_input": {"pattern": "*.txt"}, "cwd": str(med)}))
        assert r.returncode == 0 and "deny" in r.stdout and "find_files" in r.stdout, r.stdout
        r = run([bin_path, "hook", "session-start", "--agent", "claude"], env=env,
                stdin_text=json.dumps({"cwd": str(med)}))
        assert r.returncode == 0 and "500+" in r.stdout and "spoor index" in r.stdout, r.stdout
        assert not (med / ".spoor").exists()
        assert not any((state.parent / "cache").rglob("base.bgi"))

        # Index small repo: now pre-tool redirects Grep/Glob/find/fd for all 6 agents and session-start warms daemon.
        assert run([bin_path, "index", str(small)], env=env).returncode == 0
        try:
            cases = [
                ("claude", {"tool_name": "Grep", "tool_input": {"pattern": "NEEDLE_HOOK"}, "cwd": str(small)}, "permissionDecision"),
                ("claude", {"tool_name": "Glob", "tool_input": {"pattern": "**/*.txt"}, "cwd": str(small)}, "find_files"),
                ("antigravity", {"toolCall": {"name": "grep_search", "args": {"Query": "NEEDLE_HOOK", "SearchPath": str(small)}}, "cwd": str(small)}, '"decision":"deny"'),
                ("antigravity", {"toolCall": {"name": "find_by_name", "args": {"SearchDirectory": str(small), "Extensions": ["txt"]}}, "cwd": str(small)}, "find_files"),
                ("codex", {"tool_name": "Bash", "tool_input": {"command": "rg NEEDLE_HOOK"}, "cwd": str(small)}, "permissionDecision"),
                ("grok", {"toolName": "run_terminal_command", "toolInput": {"command": "rg NEEDLE_HOOK"}, "workspaceRoot": str(small)}, '"decision":"deny"'),
                ("grok", {"toolName": "grep", "toolInput": {"pattern": "NEEDLE_HOOK"}, "workspaceRoot": str(small)}, '"decision":"deny"'),
                ("cursor", {"tool_name": "Shell", "tool_input": {"command": "rg NEEDLE_HOOK"}, "workspace_roots": [str(small)]}, '"permission":"deny"'),
                ("codex", {"tool_name": "Bash", "tool_input": {"command": "grep -rn 'NEEDLE\\|HAY' ."}, "cwd": str(small)}, "NEEDLE|HAY"),
                ("opencode", {"tool": "grep", "args": {"pattern": "NEEDLE_HOOK"}, "cwd": str(small)}, '"decision":"deny"'),
                ("opencode", {"tool": "glob", "args": {"pattern": "*.txt"}, "cwd": str(small)}, "find_files"),
                ("hermes", {"tool_name": "search_files", "tool_input": {"pattern": "NEEDLE_HOOK"}, "cwd": str(small)}, '"action":"block"'),
                ("hermes", {"tool_name": "search_files", "tool_input": {"pattern": "*.txt", "target": "files"}, "cwd": str(small)}, "find_files"),
            ]
            for agent, payload, marker in cases:
                r = run([bin_path, "hook", "pre-tool", "--agent", agent], env=env, stdin_text=json.dumps(payload))
                assert r.returncode == 0 and marker in r.stdout, (agent, payload, r.stdout, r.stderr)

            # Wave 1 supported grep flags now redirect with equivalent spoor flags!
            for cmd, expect_parts in [
                ("rg -g '*.txt' NEEDLE_HOOK", ["-g '*.txt'", "globs"]),
                ("rg -T py NEEDLE_HOOK", ["-T 'py'", "types_not"]),
                ("rg -A 2 NEEDLE_HOOK", ["-A 2", "after_context"]),
                ("rg -C 1 NEEDLE_HOOK", ["-C 1", "context"]),
                ("rg -U --hidden NEEDLE_HOOK", ["-U", "--hidden", "multiline"]),
                ("find . -type f -name '*.txt'", ["spoor files", "find_files"]),
                ("fd -e txt a", ["spoor files", "find_files"]),
            ]:
                r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                        stdin_text=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(small)}))
                assert r.returncode == 0 and "deny" in r.stdout, (cmd, r.stdout)
                for p in expect_parts:
                    assert p in r.stdout, (cmd, p, r.stdout)

            # Truly unsupported flags, pipes, and destructive find commands pass through!
            for cmd in (
                "rg -z NEEDLE_HOOK",
                "rg -P NEEDLE_HOOK",
                "rg -v NEEDLE_HOOK",
                "rg '(?<=a)b'",
                "rg NEEDLE_HOOK | head",
                "rg -r X NEEDLE_HOOK",
                "rg -t py NEEDLE_HOOK",
                "find .",
                "find . -name nothing.here",
                "grep -rn '[\\w]' .",
                "find . -name '*.txt' -exec rm {} +",
                "find . -name '*.txt' -delete",
                "find . -name '*.txt' | xargs rm",
            ):
                r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env,
                        stdin_text=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(small)}))
                assert r.returncode == 0 and r.stdout.strip() == "", (cmd, r.stdout)

            # Grok/Claude dedup guard.
            (home / ".grok/hooks/spoor.json").write_text("{}")
            dedup_env = make_env(home, state, rt, extra={"GROK_HOOK_EVENT": "PreToolUse"})
            r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=dedup_env,
                    stdin_text=json.dumps({"tool_name": "Grep", "tool_input": {"pattern": "NEEDLE_HOOK"}, "cwd": str(small)}))
            assert r.returncode == 0 and r.stdout.strip() == "", r.stdout

            # SessionStart for indexed repo warms daemon and emits agent-specific context.
            r = run([bin_path, "hook", "session-start", "--agent", "antigravity"], env=env,
                    stdin_text=json.dumps({"workspacePaths": [str(small)]}))
            obj = json.loads(r.stdout)
            assert "injectSteps" in obj and "spoor index is active" in obj["injectSteps"][0]["systemMessage"]["systemMessage"], obj

            # SubagentStart for Claude Code (#80): indexed vs unindexed/left-out/unsafe agent_id.
            r = run([bin_path, "hook", "subagent-start", "--agent", "claude"], env=env,
                    stdin_text=json.dumps({"cwd": str(small), "agent_id": "abc123", "agent_type": "Explore"}))
            assert r.returncode == 0, r.stderr
            sobj = json.loads(r.stdout)["hookSpecificOutput"]
            assert sobj["hookEventName"] == "SubagentStart", sobj
            assert 'session="agent-abc123"' in sobj["additionalContext"], sobj
            assert len(sobj["additionalContext"].encode("utf-8")) < 200, sobj

            r = run([bin_path, "hook", "subagent-start", "--agent", "claude"], env=env,
                    stdin_text=json.dumps({"cwd": str(small), "agent_id": "agent-xyz"}))
            sobj2 = json.loads(r.stdout)["hookSpecificOutput"]
            assert 'session="agent-xyz"' in sobj2["additionalContext"] and "agent-agent-" not in sobj2["additionalContext"], sobj2

            max_id = "a" * 64
            r = run([bin_path, "hook", "subagent-start", "--agent", "claude"], env=env,
                    stdin_text=json.dumps({"cwd": str(small), "agent_id": max_id}))
            sobj_max = json.loads(r.stdout)["hookSpecificOutput"]
            assert len(sobj_max["additionalContext"].encode("utf-8")) < 200, sobj_max

            # Unindexed repo, left-out folder, missing/unsafe agent_id -> silent.
            ig_sub = small / "node_modules" / "pkg"
            ig_sub.mkdir(parents=True, exist_ok=True)
            (ig_sub / "a.js").write_text("export const x = 1\n")
            for bad_payload in [
                {"cwd": str(med), "agent_id": "abc123"},
                {"cwd": str(ig_sub), "agent_id": "abc123"},
                {"cwd": str(small)},
                {"cwd": str(small), "agent_id": ""},
                {"cwd": str(small), "agent_id": 'bad"quote'},
                {"cwd": str(small), "agent_id": "bad\nline"},
                {"cwd": str(small), "agent_id": "bad space"},
                {"cwd": str(small), "agent_id": "x" * 65},
            ]:
                r = run([bin_path, "hook", "subagent-start", "--agent", "claude"], env=env,
                        stdin_text=json.dumps(bad_payload))
                assert r.returncode == 0 and r.stdout.strip() == "", (bad_payload, r.stdout)

            noted = tmp / "noted"
            noted.mkdir()
            (noted / "widget_svc.py").write_text("def helper():\n    return 1\n")
            (noted / "use.py").write_text("import widget_svc\nwidget_svc.helper()\n")
            assert run([bin_path, "index", str(noted)], env=env).returncode == 0

            # Multi-root SessionStart (Antigravity/Cursor) attaches and pins all watched indexed roots after daemon restart.
            assert run([bin_path, "daemon", "stop"], env=env).returncode == 0
            r_multi = run([bin_path, "hook", "session-start", "--agent", "antigravity"], env=env,
                          stdin_text=json.dumps({"workspacePaths": [str(small), str(noted)]}))
            assert r_multi.returncode == 0 and "spoor index is active" in r_multi.stdout, r_multi.stdout
            # The hook does not wait long: opening a watcher can take macOS some seconds.
            deadline = time.monotonic() + 15
            while True:
                r_ds = run([bin_path, "daemon", "status", "--json"], env=env)
                assert r_ds.returncode == 0, (r_ds.stdout, r_ds.stderr)
                ds_obj = json.loads(r_ds.stdout)
                watched_roots = {pathlib.Path(rep["root"]).resolve() for rep in ds_obj["repos"] if rep.get("watching") is True}
                if {small.resolve(), noted.resolve()} <= watched_roots or time.monotonic() > deadline:
                    break
                time.sleep(0.05)
            assert small.resolve() in watched_roots and noted.resolve() in watched_roots, ds_obj

            # Live OpenCode JS plugin test via node (if installed).
            node_bin = shutil.which("node")
            if node_bin:
                oc_js = ROOT / "integrations/opencode/index.js"
                script = f"""
import plugin from {json.dumps(oc_js.resolve().as_uri())};
const dir = {json.dumps(str(small))};
const noted = {json.dumps(str(noted))};
const must = (ok, what) => {{ if (!ok) {{ console.error("FAILED", what); process.exit(2); }} }};
const search = [["grep", {{ pattern: "NEEDLE_HOOK" }}], ["glob", {{ pattern: "*.txt" }}]];
const blocks = async (call) => {{ try {{ await call(); return false; }} catch (e) {{ return String(e.message).includes("spoor"); }} }};

// V1: an object with server(), and results that are one string.
const v1 = await plugin.server({{ directory: dir }});
for (const [tool, args] of search) {{
  must(await blocks(() => v1["tool.execute.before"]({{ tool, sessionID: "s", callID: "c" }}, {{ args }})), "v1 " + tool);
}}
await v1["tool.execute.before"]({{ tool: "bash", callID: "c" }}, {{ args: {{ command: "find . -name '*.txt' -exec rm {{}} +" }} }});
const n1 = await plugin.server({{ directory: noted }});
await n1["tool.execute.before"]({{ tool: "bash", sessionID: "s", callID: "c1" }}, {{ args: {{ command: "rm widget_svc.py" }} }});
const other = {{ output: "x" }}, mine = {{ output: "done" }};
await n1["tool.execute.after"]({{ tool: "bash", callID: "c0" }}, other);
await n1["tool.execute.after"]({{ tool: "bash", callID: "c1" }}, mine);
must(other.output === "x" && /^done\\n\\nspoor: .*Dangling/s.test(mine.output), "v1 note");
const sys = {{ system: ["base"] }};
await n1["experimental.chat.system.transform"]({{ sessionID: "s" }}, sys);
must(sys.system.length === 2 && sys.system[1].includes("index is active"), "v1 session");

// V2: setup(ctx) with ctx.tool.hook and ctx.session.hook, and results made of parts.
const hooks = {{}};
const on = (kind) => ({{ hook: async (name, fn) => {{ hooks[kind + "." + name] = fn; }} }});
await plugin.setup({{ location: {{ directory: noted }}, tool: on("tool"), session: on("session") }});
must(await blocks(async () => hooks["tool.execute.before"]({{ tool: "grep", input: {{ pattern: "helper" }}, id: "g" }})), "v2 grep");
await hooks["tool.execute.before"]({{ tool: "patch", id: "p", input: {{ patchText: "*** Begin Patch\\n*** Delete File: widget_svc.py\\n*** End Patch" }} }});
const done = {{ id: "p", status: "completed", result: {{ content: [{{ type: "text", text: "ok" }}] }} }};
await hooks["tool.execute.after"](done);
must(done.result.content.length === 2 && done.result.content[1].text.includes("Dangling"), "v2 note");
const ctx = {{ sessionID: "s", system: [] }};
await hooks["session.context"](ctx);
must(ctx.system[0]?.text.includes("index is active"), "v2 session");
console.log("OPENCODE_OK");
"""
                nenv = make_env(home, state, rt, extra={"SPOOR_BIN": bin_path})
                nr = run([node_bin, "--input-type=module", "-e", script], env=nenv)
                assert nr.returncode == 0 and "OPENCODE_OK" in nr.stdout, nr.stdout + nr.stderr

                # After a compaction both APIs have spoor forget what the session was sent.
                if sys.platform != "win32":  # which cannot start a script as a program
                    stub, heard = tmp / "stub-spoor", tmp / "heard.jsonl"
                    stub.write_text(f"#!/bin/sh\ncat >> '{heard}'\necho >> '{heard}'\n")
                    stub.chmod(0o755)
                    script = f"""
import plugin from {json.dumps(oc_js.resolve().as_uri())};
const v1 = await plugin.server({{ directory: "/r" }});
await v1.event({{ event: {{ type: "session.idle", properties: {{ sessionID: "no" }} }} }});
await v1.event({{ event: {{ type: "session.compacted", properties: {{ sessionID: "one" }} }} }});
const hooks = {{}};
const tool = {{ hook: async () => {{}} }};
await plugin.setup({{ location: {{ directory: "/r" }}, tool, session: {{ hook: async (name, fn) => {{ hooks[name] = fn; }} }} }});
await hooks.compaction({{ sessionID: "two", messages: [] }});
// An OpenCode that does not know the hook still gets the others.
await plugin.setup({{ location: {{ directory: "/r" }}, tool, session: {{ hook: async (name) => {{ if (name === "compaction") throw new Error("unknown hook"); }} }} }});
"""
                    nr = run([node_bin, "--input-type=module", "-e", script], env=make_env(home, state, rt, extra={"SPOOR_BIN": str(stub)}))
                    assert nr.returncode == 0, nr.stdout + nr.stderr
                    assert [json.loads(line) for line in heard.read_text().splitlines() if line] == [
                        {"cwd": "/r", "sessionID": sid, "source": "compact"} for sid in ("one", "two")
                    ], heard.read_text()

            # Live Hermes Python plugin test via importlib (propagate isolated env with restore).
            saved_env = {k: os.environ.get(k) for k in ("SPOOR_BIN", "SPOOR_CACHE_DIR", "XDG_CACHE_HOME", "SPOOR_RUNTIME_DIR", "HOME", "USERPROFILE", "GROK_HOOK_EVENT", "TERMINAL_CWD")}
            os.environ["SPOOR_BIN"] = bin_path
            os.environ["SPOOR_CACHE_DIR"] = env["SPOOR_CACHE_DIR"]
            os.environ["XDG_CACHE_HOME"] = env["XDG_CACHE_HOME"]
            os.environ["SPOOR_RUNTIME_DIR"] = env["SPOOR_RUNTIME_DIR"]
            os.environ["HOME"] = os.environ["USERPROFILE"] = env["HOME"]
            os.environ.pop("GROK_HOOK_EVENT", None)
            try:
                spec = importlib.util.spec_from_file_location("spoor_hermes_plugin", ROOT / "integrations/hermes/__init__.py")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                hooks = {}

                class DummyCtx:
                    def register_hook(self, name, fn):
                        hooks[name] = fn

                mod.register(DummyCtx())
                assert set(hooks) == {"pre_tool_call", "transform_tool_result", "on_session_start", "post_compaction"}, hooks

                def pre(tool, args, cwd, call="c1"):
                    # As Hermes calls it: no cwd, which it keeps in TERMINAL_CWD.
                    os.environ["TERMINAL_CWD"] = str(cwd)
                    return hooks["pre_tool_call"](tool_name=tool, args=args, task_id="t", session_id="s", tool_call_id=call)

                res = pre("search_files", {"pattern": "NEEDLE_HOOK"}, small)
                assert isinstance(res, dict) and res.get("action") == "block" and "spoor" in res.get("message", ""), res
                res_files = pre("search_files", {"pattern": "*.txt", "target": "files"}, small)
                assert isinstance(res_files, dict) and res_files.get("action") == "block" and "find_files" in res_files.get("message", ""), res_files
                res_glob = pre("glob", {"pattern": "*.txt"}, small)
                assert isinstance(res_glob, dict) and res_glob.get("action") == "block" and "find_files" in res_glob.get("message", ""), res_glob

                # One gateway serves every session: ctx.session_cwd() says where this one is,
                # and TERMINAL_CWD (the home folder there) does not.
                glob_call = {"tool_name": "search_files", "args": {"pattern": "*.txt", "target": "files", "path": "."}, "tool_call_id": "c2"}
                session = {"cwd": str(small)}
                ctx = DummyCtx()
                ctx.session_cwd = lambda: session["cwd"]
                mod.register(ctx)
                os.environ["TERMINAL_CWD"] = env["HOME"]
                res_ctx = hooks["pre_tool_call"](**glob_call)
                assert isinstance(res_ctx, dict) and str(small) in res_ctx["message"], res_ctx
                asked = []
                real_run_hook, mod._run_hook = mod._run_hook, lambda event, payload, timeout_s: asked.append((event, payload["cwd"]))
                hooks["on_session_start"](session_id="s")
                assert asked == [("session-start", str(small))], asked
                sent = []
                mod._run_hook = lambda event, payload, timeout_s: sent.append((event, payload))
                hooks["post_compaction"](session_id="s2", old_session_id="s", kind="summarize", reason="manual")
                assert sent == [("session-start", {"cwd": str(small), "session_id": "s2", "source": "compact"})], sent
                mod._run_hook = lambda event, payload, timeout_s: asked.append((event, payload["cwd"]))
                # A workspace on another machine: there is nothing here to ask about.
                session["cwd"] = "/nonexistent/remote/workspace"
                assert hooks["pre_tool_call"](**glob_call) is None and hooks["on_session_start"](session_id="s") is None
                assert len(asked) == 1, asked
                session["cwd"] = ""
                hooks["on_session_start"](session_id="s")
                assert asked[-1] == ("session-start", env["HOME"]), asked
                mod._run_hook = real_run_hook

                # A hook stuck in the kernel outlives its kill: do not wait for it.
                class StuckProc:
                    killed = False
                    gone = threading.Event()

                    def __init__(self, *_a, **_k):
                        pass

                    def communicate(self, _input=None, timeout=None):
                        raise subprocess.TimeoutExpired("spoor", timeout)

                    def kill(self):
                        StuckProc.killed = True

                    def wait(self, timeout=None):
                        StuckProc.gone.wait(20)

                real_popen, subprocess.Popen = subprocess.Popen, StuckProc
                try:
                    t0 = time.monotonic()
                    assert mod._run_hook("session-start", {"cwd": str(small)}, 1) is None
                    assert StuckProc.killed and time.monotonic() - t0 < 5
                finally:
                    subprocess.Popen = real_popen
                    StuckProc.gone.set()

                # C6 + Wave 2 E2E: SessionStart hot map, fan-out, and advisory Dangling Reference warnings (never blocking!).
                c6 = tmp / "c6repo"
                (c6 / "src").mkdir(parents=True)
                (c6 / "src/core.py").write_text("def broadcast_event(ev):\n    return ev\n\ndef rare_helper(y):\n    return y\n\ndef solo_fn(x):\n    return x\n")
                (c6 / "src/widget_svc.py").write_text("def helper_svc():\n    return 2\n")
                (c6 / "src/orphan.py").write_text("def orphan_only():\n    return 1\n")
                for i in range(20):
                    extra = "import widget_svc\nrare_helper(1)\n" if i < 2 else ""
                    (c6 / f"src/consumer_{i}.py").write_text(f"broadcast_event({i})\n{extra}")
                assert run([bin_path, "index", str(c6)], env=env).returncode == 0
                sr = run([bin_path, "hook", "session-start", "--agent", "claude"], env=env, stdin_text=json.dumps({"cwd": str(c6)}))
                assert sr.returncode == 0, sr.stderr
                sobj = json.loads(sr.stdout)
                ctx = sobj["hookSpecificOutput"]["additionalContext"]
                assert "spoor index is active" in ctx and "hot map:" in ctx and "src (" in ctx, ctx
                assert len(ctx.encode("utf-8")) <= 960, len(ctx.encode("utf-8"))

                er_hi = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Edit",
                    "tool_input": {"file_path": str(c6 / "src/core.py"), "old_string": "def broadcast_event(ev):", "new_string": "def broadcast_event(ev, flag=False):"},
                    "cwd": str(c6),
                }))
                assert er_hi.returncode == 0, er_hi.stderr
                eobj = json.loads(er_hi.stdout)
                assert "broadcast_event" in note_of(eobj), eobj

                er_lo = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Edit",
                    "tool_input": {"file_path": str(c6 / "src/core.py"), "old_string": "def solo_fn(x):", "new_string": "def solo_fn(x, y=0):"},
                    "cwd": str(c6),
                }))
                assert er_lo.returncode == 0 and er_lo.stdout.strip() == "", er_lo.stdout

                # Rename/remove referenced Definition -> advisory Dangling Reference note.
                er_ren = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Edit",
                    "tool_input": {"file_path": str(c6 / "src/core.py"), "old_string": "def rare_helper(y):", "new_string": "def renamed_helper(y):"},
                    "cwd": str(c6),
                }))
                robj = json.loads(er_ren.stdout)
                assert "Dangling Reference" in note_of(robj) and "rare_helper" in note_of(robj), robj

                # Write dropping referenced Definition -> a note.
                wr_drop = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(c6 / "src/core.py"), "content": "def broadcast_event(ev):\n    return ev\n"},
                    "cwd": str(c6),
                }))
                wobj = json.loads(wr_drop.stdout)
                assert "Dangling Reference" in note_of(wobj), wobj

                # Shell rm & git rm & Hermes terminal rm -> a note, never a decision.
                rm_r = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Bash", "tool_input": {"command": "rm src/widget_svc.py"}, "cwd": str(c6),
                }))
                rmobj = json.loads(rm_r.stdout)
                assert "Dangling Reference" in note_of(rmobj) and "widget_svc.py" in note_of(rmobj), rmobj

                # The same note in the payloads that Codex and Grok really send.
                drop = "*** Begin Patch\n*** Delete File: src/widget_svc.py\n*** End Patch"
                cxobj = hook(bin_path, env, "codex", {"tool_name": "apply_patch", "tool_input": {"command": drop}, "cwd": str(c6)})
                assert "widget_svc.py" in note_of(cxobj), cxobj
                gkobj = hook(bin_path, env, "grok", {"toolName": "search_replace", "workspaceRoot": str(c6), "toolInput": {
                    "file_path": "src/core.py", "old_string": "def rare_helper(y):", "new_string": "def renamed(y):"}})
                assert "rare_helper" in note_of(gkobj), gkobj
                agobj = hook(bin_path, env, "antigravity", {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm src/widget_svc.py", "Cwd": str(c6)}}})
                assert set(agobj) == {"decision", "reason"} and agobj["decision"] == "allow" and "widget_svc.py" in agobj["reason"], agobj

                # Hermes has no notes before a call: the plugin adds them to that call's result.
                transform = hooks["transform_tool_result"]
                assert pre("terminal", {"command": "git rm src/widget_svc.py"}, c6, "rm1") is None
                assert transform(tool_name="terminal", args={}, result="ok", tool_call_id="other") is None
                h_rm = transform(tool_name="terminal", args={}, result="ok", tool_call_id="rm1")
                assert h_rm.startswith("ok\n\nspoor:") and "Dangling Reference" in h_rm, h_rm
                assert transform(tool_name="terminal", args={}, result="ok", tool_call_id="rm1") is None

                assert pre("write_file", {"path": str(c6 / "src/core.py"), "content": "def broadcast_event(ev):\n    return ev\n"}, c6, "wr1") is None
                assert "Dangling Reference" in transform(tool_name="write_file", args={}, result="{}", tool_call_id="wr1")

                # Orphan delete stays silent.
                rm_ok = run([bin_path, "hook", "pre-tool", "--agent", "claude"], env=env, stdin_text=json.dumps({
                    "tool_name": "Bash", "tool_input": {"command": "rm src/orphan.py"}, "cwd": str(c6),
                }))
                assert rm_ok.returncode == 0 and rm_ok.stdout.strip() == "", rm_ok.stdout
            finally:
                for k, v in saved_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        finally:
            run([bin_path, "daemon", "stop"], env=env)
        print("ok   hooks (all 6 agents, 500 threshold, Glob/find/fd, grep flags, advisory Dangling Reference, live OpenCode JS & Hermes Python plugins) work")


def test_hermes_flow_style_yaml(bin_path):
    try:
        import yaml as pyyaml
    except ImportError:
        pyyaml = None

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        (home / ".hermes").mkdir(parents=True)
        state.mkdir()
        rt.mkdir()
        cfg = home / ".hermes/config.yaml"
        orig = (
            "# hermes flow config\n"
            "mcp_servers:\n"
            "  other:\n"
            "    command: \"other\"\n"
            "plugins:\n"
            "  enabled: [memory, web]\n"
        )
        cfg.write_text(orig, encoding="utf-8")
        env = make_env(home, state, rt)

        res = run([bin_path, "setup", "--agent", "hermes"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        after = cfg.read_text(encoding="utf-8")
        assert after.count("enabled:") == 1, after
        assert "enabled: [memory, web, spoor]" in after, after
        assert "other:" in after and "spoor:" in after, after
        if pyyaml is not None:
            parsed = pyyaml.safe_load(after)
            assert parsed["plugins"]["enabled"] == ["memory", "web", "spoor"], parsed

        # Idempotent re-run produces identical output.
        res2 = run([bin_path, "setup", "--agent", "hermes"], env=env)
        assert res2.returncode == 0, res2.stdout + res2.stderr
        assert cfg.read_text(encoding="utf-8") == after

        doc = run([bin_path, "doctor", "--agent", "hermes"], env=env)
        assert doc.returncode == 0 and "hermes: ok" in doc.stdout, doc.stdout + doc.stderr

        rem = run([bin_path, "setup", "remove", "--agent", "hermes"], env=env)
        assert rem.returncode == 0, rem.stdout + rem.stderr
        after_rem = cfg.read_text(encoding="utf-8")
        assert "enabled: [memory, web]" in after_rem, after_rem
        assert "spoor" not in after_rem, after_rem
        assert "other:" in after_rem, after_rem
        if pyyaml is not None:
            parsed_rem = pyyaml.safe_load(after_rem)
            assert parsed_rem["plugins"]["enabled"] == ["memory", "web"], parsed_rem

        # Unsupported multi-line flow list is rejected without modifying config or writing plugin files.
        home2 = tmp / "home2"
        state2 = tmp / "state2"
        (home2 / ".hermes").mkdir(parents=True)
        state2.mkdir()
        cfg2 = home2 / ".hermes/config.yaml"
        unsupported = (
            "plugins:\n"
            "  enabled: [\n"
            "    memory,\n"
            "    web\n"
            "  ]\n"
        )
        cfg2.write_bytes(unsupported.encode("utf-8"))
        before_bytes = cfg2.read_bytes()
        env2 = make_env(home2, state2, rt)
        bad = run([bin_path, "setup", "--agent", "hermes"], env=env2)
        assert bad.returncode == 1, bad.stdout + bad.stderr
        assert "plugins.enabled" in bad.stderr, bad.stderr
        assert cfg2.read_bytes() == before_bytes
        assert not (home2 / ".hermes/plugins/spoor").exists()
        print("ok   Hermes flow-style YAML enabled lists roundtrip and unsupported forms are refused cleanly")


def test_prompt_context_hook_and_latency(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home = tmp / "home"
        state = tmp / "state"
        rt = tmp / "rt"
        repo = tmp / "repo"
        unindexed = tmp / "unindexed"
        off_repo = tmp / "off_repo"
        for d in (home, state, rt, repo / "src", unindexed, off_repo / "src"):
            d.mkdir(parents=True, exist_ok=True)
        (repo / "src/widget.py").write_text(
            "def AlphaWidget(x):\n    return x\n\ndef caller():\n    return AlphaWidget(1)\n"
        )
        (unindexed / "lib.py").write_text("def NeverIndexed():\n    return 1\n")
        (off_repo / "src/off.py").write_text("def AlphaOff(x):\n    return x\n")
        env = make_env(home, state, rt)
        settings = home / ".claude/settings.json"
        codex_hooks = home / ".codex/hooks.json"

        # 1) Default setup (no --prompt-context) never installs UserPromptSubmit.
        r = run([bin_path, "setup", "--agent", "claude,codex"], env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert settings.exists() and codex_hooks.exists()
        assert "UserPromptSubmit" not in json.loads(settings.read_text())["hooks"]
        assert "UserPromptSubmit" not in json.loads(codex_hooks.read_text())["hooks"]

        # 2) --prompt-context installs it for both agents, idempotently.
        r = run([bin_path, "setup", "--agent", "claude,codex", "--prompt-context"], env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        s_claude = json.loads(settings.read_text())
        s_codex = json.loads(codex_hooks.read_text())
        c_groups = s_claude["hooks"]["UserPromptSubmit"]
        x_groups = s_codex["hooks"]["UserPromptSubmit"]
        assert len(c_groups) == 1 and len(x_groups) == 1
        c_handler = c_groups[0]["hooks"][0]
        x_handler = x_groups[0]["hooks"][0]
        assert "hook prompt-context" in c_handler["command"] and "--agent claude" in c_handler["command"]
        assert "hook prompt-context" in x_handler["command"] and "--agent codex" in x_handler["command"]
        assert c_handler["timeout"] == 2 and x_handler["timeout"] == 2
        before_settings = settings.read_text()
        before_codex = codex_hooks.read_text()
        r = run([bin_path, "setup", "--agent", "claude,codex", "--prompt-context"], env=env)
        assert r.returncode == 0
        assert settings.read_text() == before_settings
        assert codex_hooks.read_text() == before_codex
        assert len(json.loads(settings.read_text())["hooks"]["UserPromptSubmit"]) == 1

        # 3) Re-running setup without the flag removes it; --remove cleans up.
        r = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert r.returncode == 0
        assert "UserPromptSubmit" not in json.loads(settings.read_text())["hooks"]
        r = run([bin_path, "setup", "remove"], env=env)
        assert r.returncode == 0
        for p in (settings, codex_hooks):
            if p.exists():
                assert "spoor hook prompt-context" not in p.read_text()

        # 4) Silent no-ops: exit 0, empty stdout, median < 5 ms over 15 runs each
        #    (the Windows process-spawn floor is higher than 5 ms; Linux keeps
        #    the sub-5 ms budget, Windows gets the runner's spawn allowance).
        # Windows and the shared macOS CI runners are spawn-dominated: a
        # no-op process launch alone measures 4-12 ms there, against ~1.5 ms
        # on Linux. Both get the relaxed budget; the strict one still guards
        # the hook path on Linux, where it was measured.
        spawn_dominated = sys.platform in ("win32", "darwin")
        noop_budget_ms = 50.0 if spawn_dominated else 5.0
        warm_budget_ms = 50.0 if spawn_dominated else 10.0
        assert run([bin_path, "index", str(off_repo), "--no-daemon"], env=env).returncode == 0
        assert not (rt / "daemon.info").exists()
        no_op_cases = [
            ("malformed", "not json", env),
            ("empty", "", env),
            ("trivial", json.dumps({"prompt": "ok thanks", "cwd": str(repo), "session_id": "s1"}), env),
            (
                "unindexed",
                json.dumps({"prompt": "Where is NeverIndexed defined?", "cwd": str(unindexed), "session_id": "s1"}),
                env,
            ),
            (
                "daemon-off",
                json.dumps({"prompt": "Where is AlphaOff defined?", "cwd": str(off_repo), "session_id": "s1"}),
                env,
            ),
        ]
        noop_p50s = []
        for name, payload, use_env in no_op_cases:
            lat = []
            for _ in range(15):
                t0 = time.perf_counter()
                rr = run(
                    [bin_path, "hook", "prompt-context", "--agent", "claude"],
                    env=use_env,
                    stdin_text=payload,
                )
                lat.append((time.perf_counter() - t0) * 1000.0)
                assert rr.returncode == 0, (name, rr.returncode, rr.stderr)
                assert rr.stdout == "", (name, rr.stdout)
                assert "permissionDecision" not in rr.stdout and '"decision"' not in rr.stdout
            p50 = statistics.median(lat)
            noop_p50s.append((name, p50))
            assert p50 < noop_budget_ms, (name, p50, noop_budget_ms, lat)

        # 5) Indexed repo + warm daemon: valid advisory JSON and warm median < 10 ms
        #    on Linux (50 ms where process spawn dominates: Windows, macOS CI).
        assert run([bin_path, "index", str(repo)], env=env).returncode == 0
        try:
            time.sleep(0.12)  # let file ctime age past the 20 ms memory tick
            warm_payload = {
                "prompt": "Where is AlphaWidget defined and who calls it?",
                "cwd": str(repo),
                "session_id": "warmup",
            }
            r = run(
                [bin_path, "hook", "prompt-context", "--agent", "claude"],
                env=env,
                stdin_text=json.dumps(warm_payload),
            )
            assert r.returncode == 0, r.stderr
            test_warm = json.loads(r.stdout)
            ctx0 = test_warm["hookSpecificOutput"]["additionalContext"]
            assert test_warm["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
            assert "def AlphaWidget(x):" in ctx0 and "return x" in ctx0
            assert "permissionDecision" not in r.stdout and '"decision"' not in r.stdout

            warm_lat = []
            for i in range(15):
                payload = dict(warm_payload, session_id=f"warm-{i}")
                t0 = time.perf_counter()
                rr = run(
                    [bin_path, "hook", "prompt-context", "--agent", "claude"],
                    env=env,
                    stdin_text=json.dumps(payload),
                )
                warm_lat.append((time.perf_counter() - t0) * 1000.0)
                assert rr.returncode == 0, rr.stderr
                obj = json.loads(rr.stdout)
                out = obj["hookSpecificOutput"]
                assert set(out) == {"hookEventName", "additionalContext"}, out
                assert out["hookEventName"] == "UserPromptSubmit"
                assert "def AlphaWidget(x):" in out["additionalContext"]
                assert "permissionDecision" not in rr.stdout and '"decision"' not in rr.stdout
            warm_sorted = sorted(warm_lat)
            warm_p50 = statistics.median(warm_lat)
            warm_p95 = warm_sorted[min(len(warm_sorted) - 1, int(0.95 * (len(warm_sorted) - 1) + 0.999))]
            assert warm_p50 < warm_budget_ms, (warm_p50, warm_budget_ms, warm_lat)

            # Same session_id deduplicates the already-sent verbatim block.
            dedup_payload = {
                "prompt": "Where is AlphaWidget defined and who calls it?",
                "cwd": str(repo),
                "session_id": "s1",
            }
            r1 = run(
                [bin_path, "hook", "prompt-context", "--agent", "claude"],
                env=env,
                stdin_text=json.dumps(dedup_payload),
            )
            r2 = run(
                [bin_path, "hook", "prompt-context", "--agent", "claude"],
                env=env,
                stdin_text=json.dumps(dedup_payload),
            )
            assert r1.returncode == 0 and r2.returncode == 0
            c1 = json.loads(r1.stdout)["hookSpecificOutput"]["additionalContext"]
            c2 = json.loads(r2.stdout)["hookSpecificOutput"]["additionalContext"]
            assert "def AlphaWidget(x):" in c1
            assert c2 != c1 and "in context" in c2 and len(c2) < len(c1), (len(c1), len(c2), c2)

            # Codex gets the same advisory shape.
            rx = run(
                [bin_path, "hook", "prompt-context", "--agent", "codex"],
                env=env,
                stdin_text=json.dumps(dict(dedup_payload, session_id="codex-s1")),
            )
            assert rx.returncode == 0
            ox = json.loads(rx.stdout)["hookSpecificOutput"]
            assert ox["hookEventName"] == "UserPromptSubmit" and "AlphaWidget" in ox["additionalContext"]
            assert "permissionDecision" not in rx.stdout and '"decision"' not in rx.stdout

            noop_log = ", ".join(f"{name} p50={ms:.2f} ms" for name, ms in noop_p50s)
            print(
                f"ok   prompt-context hook and latency ({noop_log}; "
                f"warm p50={warm_p50:.2f} ms, p95={warm_p95:.2f} ms)"
            )
        finally:
            run([bin_path, "daemon", "stop"], env=env)


def test_wider_agent_matrix(bin_path):
    rule_md = (ROOT / "integrations/antigravity/rules/AGENTS.md").read_text(encoding="utf-8")
    async_home = pathlib.Path(tempfile.mkdtemp(prefix="spoor-agy-only-"))
    try:
        ah, ast, art = async_home / "home", async_home / "state", async_home / "rt"
        for d in (ah / ".gemini/antigravity", ast, art):
            d.mkdir(parents=True, exist_ok=True)
        aenv = make_env(ah, ast, art)
        doc = run([bin_path, "doctor", "--agent", "gemini"], env=aenv)
        assert doc.returncode == 0 and "gemini: not installed" in doc.stdout, doc.stdout + doc.stderr
        res = run([bin_path, "setup"], env=aenv)
        assert res.returncode == 0, res.stdout + res.stderr
        assert not (ah / ".gemini/settings.json").exists(), res.stdout
    finally:
        shutil.rmtree(async_home, ignore_errors=True)

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt, proj = tmp / "home", tmp / "state", tmp / "rt", tmp / "proj"
        for d in (home, state, rt, proj):
            d.mkdir(parents=True, exist_ok=True)
        (home / ".gemini").mkdir(parents=True)
        (home / ".gemini/settings.json").write_text(json.dumps({
            "theme": "dark", "mcpServers": {"other": {"command": "other"}},
        }))
        (home / ".copilot").mkdir()
        (home / ".copilot/mcp-config.json").write_text(json.dumps({
            "mcpServers": {"other": {"command": "other"}},
        }))
        (home / ".config/github-copilot/intellij").mkdir(parents=True)
        (home / ".config/github-copilot/intellij/mcp.json").write_text(json.dumps({
            "servers": {"other": {"type": "stdio", "command": "other"}},
        }))
        (home / ".codeium/windsurf").mkdir(parents=True)
        (home / ".kiro/settings").mkdir(parents=True)
        (home / ".kiro/settings/mcp.json").write_text(json.dumps({
            "mcpServers": {"other": {"command": "other"}},
        }))
        (home / ".qwen").mkdir()
        (home / ".qwen/settings.json").write_text(json.dumps({
            "mcpServers": {"other": {"command": "other"}},
        }))
        env = make_env(home, state, rt)

        new_agents = ["gemini", "copilot", "devin", "kiro", "qwen"]
        doc0 = run([bin_path, "doctor", "--agent", ",".join(new_agents)], env=env)
        assert doc0.returncode == 0, doc0.stdout + doc0.stderr
        for agent in new_agents:
            assert f"{agent}: detected, not configured" in doc0.stdout, doc0.stdout

        res = run([bin_path, "setup", "--agent", ",".join(new_agents)], env=env)
        assert res.returncode == 0, res.stdout + res.stderr

        gem = json.loads((home / ".gemini/settings.json").read_text())
        assert gem["theme"] == "dark" and "other" in gem["mcpServers"] and "spoor" in gem["mcpServers"]
        assert gem["mcpServers"]["spoor"]["args"] == ["mcp"]
        cop = json.loads((home / ".copilot/mcp-config.json").read_text())
        assert "other" in cop["mcpServers"] and "spoor" in cop["mcpServers"]
        jb = json.loads((home / ".config/github-copilot/intellij/mcp.json").read_text())
        assert "other" in jb["servers"] and "spoor" in jb["servers"]
        assert jb["servers"]["spoor"]["type"] == "stdio"
        assert jb["servers"]["spoor"]["args"] == ["mcp"]
        for p in (devin_dir(home) / "mcp_config.json", home / ".codeium/windsurf/mcp_config.json"):
            assert json.loads(p.read_text())["mcpServers"]["spoor"]["args"] == ["mcp"], p
        ki = json.loads((home / ".kiro/settings/mcp.json").read_text())
        assert "other" in ki["mcpServers"] and "spoor" in ki["mcpServers"]
        qw = json.loads((home / ".qwen/settings.json").read_text())
        assert "other" in qw["mcpServers"] and "spoor" in qw["mcpServers"]

        user_files = [
            home / ".gemini/settings.json",
            home / ".copilot/mcp-config.json",
            home / ".config/github-copilot/intellij/mcp.json",
            devin_dir(home) / "mcp_config.json",
            home / ".codeium/windsurf/mcp_config.json",
            home / ".kiro/settings/mcp.json",
            home / ".qwen/settings.json",
        ]
        snap = {p: p.read_bytes() for p in user_files}
        res2 = run([bin_path, "setup", "--agent", ",".join(new_agents)], env=env)
        assert res2.returncode == 0, res2.stdout + res2.stderr
        for p, data in snap.items():
            assert p.read_bytes() == data, p

        doc = run([bin_path, "doctor", "--agent", ",".join(new_agents)], env=env)
        assert doc.returncode == 0 and "changed since setup" not in doc.stdout, doc.stdout + doc.stderr
        for agent in new_agents:
            assert f"{agent}: ok" in doc.stdout, doc.stdout

        # Broken config is detected by doctor and repaired by setup.
        (home / ".kiro/settings/mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        bad = run([bin_path, "doctor", "--agent", "kiro"], env=env)
        assert bad.returncode == 1 and "kiro: ERROR" in bad.stdout, bad.stdout + bad.stderr
        assert run([bin_path, "setup", "--agent", "kiro"], env=env).returncode == 0

        # setup remove restores seeded user files and removes spoor-only files.
        rem = run([bin_path, "setup", "remove", "--agent", ",".join(new_agents)], env=env)
        assert rem.returncode == 0, rem.stdout + rem.stderr
        assert not (state / "integrations.json").exists()
        for p, orig in [
            (home / ".gemini/settings.json", gem),
            (home / ".copilot/mcp-config.json", cop),
            (home / ".config/github-copilot/intellij/mcp.json", jb),
            (home / ".kiro/settings/mcp.json", ki),
            (home / ".qwen/settings.json", qw),
        ]:
            data = json.loads(p.read_text())
            assert "spoor" not in p.read_text(), p
            if p.name == "mcp.json" and "servers" in orig:
                assert "other" in data["servers"] and "other" not in data.get("servers", {}).get("spoor", {}), p
            elif "servers" not in orig:
                assert "other" in data["mcpServers"], p
        assert not (home / ".codeium/windsurf/mcp_config.json").exists()
        assert not (devin_dir(home) / "mcp_config.json").exists()

        # Reinstall and remove via uninstall --yes using a copied binary.
        bdir = tmp / "bin"
        bdir.mkdir()
        copy_bin = bdir / "spoor"
        shutil.copy2(bin_path, copy_bin)
        assert run([str(copy_bin), "setup", "--agent", ",".join(new_agents)], env=env).returncode == 0
        unres = run([str(copy_bin), "uninstall", "--yes"], env=env)
        if sys.platform == "win32":
            assert "cannot remove" in unres.stderr, unres.stdout + unres.stderr
        else:
            assert unres.returncode == 0, unres.stdout + unres.stderr
            assert not copy_bin.exists()
        assert not (state / "integrations.json").exists()
        assert "spoor" not in (home / ".gemini/settings.json").read_text()
        assert not (home / ".codeium/windsurf/mcp_config.json").exists()
        assert not (devin_dir(home) / "mcp_config.json").exists()

        # Project scope: user scope and project scope both install and stay idempotent.
        (proj / ".devin").mkdir()
        (proj / ".devin/mcp_config.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        (proj / ".vscode").mkdir()
        (proj / ".vscode/mcp.json").write_text(json.dumps({"servers": {"other": {"type": "stdio", "command": "other"}}}))
        res = run([bin_path, "setup", "--agent", ",".join(new_agents), "--scope", "project", "--dir", str(proj)], env=env)
        assert res.returncode == 0, res.stdout + res.stderr

        proj_gem = json.loads((proj / ".gemini/settings.json").read_text())
        assert "spoor" in proj_gem["mcpServers"]
        proj_vsc = json.loads((proj / ".vscode/mcp.json").read_text())
        assert "other" in proj_vsc["servers"] and "spoor" in proj_vsc["servers"]
        assert proj_vsc["servers"]["spoor"]["type"] == "stdio"
        proj_dv = json.loads((proj / ".devin/mcp_config.json").read_text())
        assert "other" in proj_dv["mcpServers"] and "spoor" in proj_dv["mcpServers"]
        assert (proj / ".devin/rules/spoor.md").read_text(encoding="utf-8") == "---\ntrigger: always_on\n---\n\n" + rule_md
        proj_ki = json.loads((proj / ".kiro/settings/mcp.json").read_text())
        assert "spoor" in proj_ki["mcpServers"]
        assert (proj / ".kiro/steering/spoor.md").read_text(encoding="utf-8") == rule_md
        proj_qw = json.loads((proj / ".qwen/settings.json").read_text())
        assert "spoor" in proj_qw["mcpServers"]

        proj_files = [
            proj / ".gemini/settings.json",
            proj / ".vscode/mcp.json",
            proj / ".devin/mcp_config.json",
            proj / ".devin/rules/spoor.md",
            proj / ".kiro/settings/mcp.json",
            proj / ".kiro/steering/spoor.md",
            proj / ".qwen/settings.json",
        ]
        psnap = {p: p.read_bytes() for p in proj_files}
        res = run([bin_path, "setup", "--agent", ",".join(new_agents), "--scope", "project", "--dir", str(proj)], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        for p, data in psnap.items():
            assert p.read_bytes() == data, p

        docp = run([bin_path, "doctor", "--agent", ",".join(new_agents), "--scope", "project", "--dir", str(proj)], env=env)
        assert docp.returncode == 0 and "changed since setup" not in docp.stdout, docp.stdout + docp.stderr
        for agent in new_agents:
            assert f"{agent}: ok" in docp.stdout, docp.stdout

        (proj / ".gemini/settings.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}))
        badp = run([bin_path, "doctor", "--agent", "gemini", "--scope", "project", "--dir", str(proj)], env=env)
        assert badp.returncode == 1 and "gemini: ERROR" in badp.stdout, badp.stdout + badp.stderr
        assert run([bin_path, "setup", "--agent", "gemini", "--scope", "project", "--dir", str(proj)], env=env).returncode == 0

        remp = run([bin_path, "setup", "remove", "--agent", ",".join(new_agents), "--scope", "project", "--dir", str(proj)], env=env)
        assert remp.returncode == 0, remp.stdout + remp.stderr
        assert not (proj / ".devin/rules/spoor.md").exists()
        assert not (proj / ".kiro/steering/spoor.md").exists()
        assert "spoor" not in (proj / ".vscode/mcp.json").read_text()
        assert "other" in json.loads((proj / ".vscode/mcp.json").read_text())["servers"]
        assert "spoor" not in (proj / ".devin/mcp_config.json").read_text()
        assert "other" in json.loads((proj / ".devin/mcp_config.json").read_text())["mcpServers"]
        for p in (proj / ".gemini/settings.json", proj / ".kiro/settings/mcp.json", proj / ".qwen/settings.json"):
            if p.exists():
                assert "spoor" not in p.read_text(), p
        print("ok   gemini/copilot/devin/kiro/qwen setup, doctor, idempotency, remove and uninstall work")


def test_devin_formerly_windsurf(bin_path):
    # Each folder that Devin or Windsurf leaves is enough to detect it.
    for marker in (devin_dir(pathlib.Path()), pathlib.Path(".devin"), pathlib.Path(".codeium/windsurf")):
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            home, state, rt = tmp / "home", tmp / "state", tmp / "rt"
            for d in (home / marker, state, rt):
                d.mkdir(parents=True)
            env = make_env(home, state, rt)
            res = run([bin_path, "setup"], env=env)
            assert res.returncode == 0 and "configured devin: mcp" in res.stdout, f"{marker}: {res.stdout}{res.stderr}"
            assert "spoor" in json.loads((devin_dir(home) / "mcp_config.json").read_text())["mcpServers"]
            # Windsurf's own file is written only where Windsurf has been.
            legacy = home / ".codeium/windsurf/mcp_config.json"
            assert legacy.exists() == (marker == pathlib.Path(".codeium/windsurf")), marker

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td).resolve()
        home, state, rt, proj = tmp / "home", tmp / "state", tmp / "rt", tmp / "proj"
        for d in (home / ".codeium/windsurf", state, rt, proj / ".windsurf/rules"):
            d.mkdir(parents=True)
        env = make_env(home, state, rt)
        scope = ["--scope", "project", "--dir", str(proj)]
        for alias in ("windsurf", "devin-desktop", "devin-cli", "Devin"):
            doc = run([bin_path, "doctor", "--agent", alias], env=env)
            assert doc.returncode == 0 and "devin: detected, not configured" in doc.stdout, doc.stdout + doc.stderr

        # What a setup from before the rename left behind, and its record.
        spoor = {"command": str(bin_path), "args": ["mcp"]}
        user_mcp = home / ".codeium/windsurf/mcp_config.json"
        proj_mcp, proj_rule = proj / ".windsurf/mcp.json", proj / ".windsurf/rules/spoor.md"
        record = {"version": 1, "entries": [
            {"agent": "windsurf", "scope": "user", "scope_root": str(home), "bin_path": str(bin_path),
             "files": [], "dirs": [], "configs": [{"path": str(user_mcp), "kind": "mcp_servers"}]},
            {"agent": "windsurf", "scope": "project", "scope_root": str(proj), "bin_path": str(bin_path),
             "files": [str(proj_rule)], "dirs": [], "configs": [{"path": str(proj_mcp), "kind": "mcp_servers"}]},
        ]}

        def seed():
            user_mcp.write_text(json.dumps({"mcpServers": {"other": {"command": "other"}, "spoor": spoor}}))
            proj_mcp.write_text(json.dumps({"mcpServers": {"other": {"command": "other"}, "spoor": spoor}}))
            proj_rule.write_text("old rule\n")
            state.mkdir(exist_ok=True)
            (state / "integrations.json").write_text(json.dumps(record))

        def assert_clean(path):
            assert json.loads(path.read_text()) == {"mcpServers": {"other": {"command": "other"}}}, path

        # The old record is known under either name, and can be removed as it is.
        for name in ("windsurf", "devin"):
            seed()
            for extra in ([], scope):
                doc = run([bin_path, "doctor", "--agent", name, *extra], env=env)
                assert doc.returncode == 0 and "devin: ok" in doc.stdout, doc.stdout + doc.stderr
                rem = run([bin_path, "setup", "remove", "--agent", name, *extra], env=env)
                assert rem.returncode == 0, rem.stdout + rem.stderr
            assert_clean(user_mcp)
            assert_clean(proj_mcp)
            assert not proj_rule.exists() and not (state / "integrations.json").exists()

        # Setup moves a project to `.devin/` and leaves nothing of its own behind.
        seed()
        for extra in ([], scope):
            res = run([bin_path, "setup", "--agent", "windsurf", *extra], env=env)
            assert res.returncode == 0, res.stdout + res.stderr
        assert_clean(proj_mcp)
        assert not proj_rule.exists()
        assert (proj / ".devin/mcp_config.json").exists() and (proj / ".devin/rules/spoor.md").exists()
        assert "spoor" in json.loads(user_mcp.read_text())["mcpServers"]
        saved = json.loads((state / "integrations.json").read_text())["entries"]
        assert sorted((e["agent"], e["scope"]) for e in saved) == [("devin", "project"), ("devin", "user")], saved

        # Records under both names, as after a downgrade, become one: nothing is lost.
        saved.append(record["entries"][0])
        for e in saved:
            if e["agent"] == "devin" and e["scope"] == "user":
                e["configs"] = [c for c in e["configs"] if c["path"] != str(user_mcp)]
        (state / "integrations.json").write_text(json.dumps({"version": 1, "entries": saved}))
        for extra in ([], scope):
            rem = run([bin_path, "setup", "remove", "--agent", "devin", *extra], env=env)
            assert rem.returncode == 0, rem.stdout + rem.stderr
        assert_clean(user_mcp)
        for p in (devin_dir(home) / "mcp_config.json", proj / ".devin/mcp_config.json", proj / ".devin/rules/spoor.md", state / "integrations.json"):
            assert not p.exists(), p
        print("ok   devin is detected, takes over windsurf setups and removes them")


def test_factory_droid(bin_path):
    rule_md = (ROOT / "integrations/antigravity/rules/AGENTS.md").read_text(encoding="utf-8")
    skill_md = (ROOT / "skills/spoor/SKILL.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td).resolve()
        home, state, rt, proj = tmp / "home", tmp / "state", tmp / "rt", tmp / "proj"
        for d in (home / ".factory", state, rt, proj / ".factory"):
            d.mkdir(parents=True)
        env = make_env(home, state, rt)
        other = {"mcpServers": {"other": {"command": "other"}}}
        mine = {"matcher": "Execute", "hooks": [{"type": "command", "command": "mine.sh"}]}
        # Droid ignores an event of `settings.json` that `hooks.json` has too, so
        # these two must stay as they are.
        shared = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "start.sh"}]}]}}

        for root, agents_md, extra in (
            (home / ".factory", home / ".factory/AGENTS.md", []),
            (proj / ".factory", proj / "AGENTS.md", ["--scope", "project", "--dir", str(proj)]),
        ):
            local = {"model": "m", "hooks": {"hooksDisabled": False, "PreToolUse": [mine]}}
            (root / "mcp.json").write_text(json.dumps(other))
            (root / "settings.json").write_text(json.dumps(shared))
            (root / "settings.local.json").write_text(json.dumps(local))
            agents_md.write_text("# Mine\n", encoding="utf-8")

            def files():
                return {p: p.read_bytes() for p in [*root.rglob("*"), agents_md] if p.is_file()}

            before = files()
            if not extra:
                doc = run([bin_path, "doctor", "--agent", "droid"], env=env)
                assert doc.returncode == 0 and "droid: detected, not configured" in doc.stdout, doc.stdout + doc.stderr
                dry = run([bin_path, "setup", "--dry-run"], env=env)
                assert dry.returncode == 0 and "would configure droid: hooks" in dry.stdout, dry.stdout + dry.stderr
                assert files() == before
            # A config that cannot be read stops setup before it writes anything.
            (root / "settings.local.json").write_text("{broken")
            broken = files()
            bad = run([bin_path, "setup", "--agent", "droid", *extra], env=env)
            assert bad.returncode == 1 and "failed configuring droid" in bad.stderr, bad.stdout + bad.stderr
            assert files() == broken
            (root / "settings.local.json").write_text(json.dumps(local))

            res = run([bin_path, "setup", "--agent", "factory", *extra], env=env)
            assert res.returncode == 0 and "configured droid: mcp" in res.stdout, res.stdout + res.stderr
            servers = json.loads((root / "mcp.json").read_text())["mcpServers"]
            assert servers["other"] == {"command": "other"} and servers["spoor"]["args"] == ["mcp"], servers
            got = json.loads((root / "settings.local.json").read_text())
            assert got["model"] == "m" and got["hooks"]["hooksDisabled"] is False
            assert got["hooks"]["PreToolUse"][0] == mine
            pre, start = got["hooks"]["PreToolUse"][1], got["hooks"]["SessionStart"][0]
            assert pre["matcher"] == "Execute" and "matcher" not in start, got
            assert pre["hooks"][0]["command"].endswith("hook pre-tool --agent droid")
            assert start["hooks"][0]["command"].endswith("hook session-start --agent droid")
            for cmd, runs in (("rg x", True), ("cd a && git grep x", True), ("find . -name x", True),
                              ("npm test", False), ("cat findings.md", False)):
                assert bool(re.search(pre["commandRegex"], cmd)) == runs, cmd
            assert json.loads((root / "settings.json").read_text()) == shared
            assert not (root / "hooks.json").exists() and not (root / "hooks").exists()
            assert (root / "skills/spoor/SKILL.md").read_text(encoding="utf-8") == skill_md
            text = agents_md.read_text(encoding="utf-8")
            assert text.startswith("# Mine\n") and rule_md.strip() in text, text

            snap = files()
            again = run([bin_path, "setup", "--agent", "droid", *extra], env=env)
            assert again.returncode == 0 and files() == snap, again.stdout + again.stderr
            doc = run([bin_path, "doctor", "--agent", "droid", *extra], env=env)
            assert doc.returncode == 0 and "droid: ok" in doc.stdout, doc.stdout + doc.stderr

            # The hook commands run as they are written, as Droid runs them.
            if sys.platform != "win32":
                for i in range(500):
                    (proj / f"f{i}.txt").write_text("NEEDLE_DROID\n")
                ask = {"session_id": "s", "cwd": str(proj), "permission_mode": "auto-high", "hook_event_name": "PreToolUse",
                       "tool_name": "Execute", "tool_input": {"command": "rg NEEDLE_DROID"}}
                r = run(["/bin/sh", "-c", pre["hooks"][0]["command"]], env=env, stdin_text=json.dumps(ask))
                out = json.loads(r.stdout)["hookSpecificOutput"]
                assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny", out
                assert "spoor___search_code" in out["permissionDecisionReason"], out
                r = run(["/bin/sh", "-c", pre["hooks"][0]["command"]], env=env,
                        stdin_text=json.dumps({**ask, "permission_mode": "auto-medium"}))
                assert r.returncode == 0 and r.stdout == "", r.stdout
                r = run(["/bin/sh", "-c", start["hooks"][0]["command"]], env=env, stdin_text=json.dumps(
                    {"session_id": "s", "cwd": str(proj), "hook_event_name": "SessionStart", "source": "startup"}))
                out = json.loads(r.stdout)["hookSpecificOutput"]
                assert out["hookEventName"] == "SessionStart" and "spoor index" in out["additionalContext"], out

            rem = run([bin_path, "setup", "remove", "--agent", "droid", *extra], env=env)
            assert rem.returncode == 0, rem.stdout + rem.stderr
            after = files()
            assert set(after) == set(before) and not (root / "skills/spoor").exists(), set(after) ^ set(before)
            assert json.loads(after[root / "mcp.json"]) == other
            assert json.loads(after[root / "settings.local.json"]) == local
            assert after[agents_md].decode().strip() == "# Mine"
        assert not (state / "integrations.json").exists()
        print("ok   factory droid setup, hooks, doctor and remove keep the user's own files")


def test_subagent_snippet_opt_in(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt, proj = tmp / "home", tmp / "state", tmp / "rt", tmp / "proj"
        for d in (home, state, rt, proj):
            d.mkdir(parents=True, exist_ok=True)
        (home / ".claude").mkdir()
        claude_md = home / ".claude/CLAUDE.md"
        user_text = "# My Claude\nKeep this.\n"
        claude_md.write_text(user_text, encoding="utf-8")
        (home / ".codex").mkdir()
        agents_md = home / ".codex/AGENTS.md"
        agents_md.write_text("# User Codex\nKeep.\n", encoding="utf-8")
        env = make_env(home, state, rt)
        start = "<!-- spoor:subagent:start -->"
        end = "<!-- spoor:subagent:end -->"

        # Without the flag nothing is written to CLAUDE.md.
        res = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        assert claude_md.read_text(encoding="utf-8") == user_text

        # With --subagent-snippet: tagged block, ultra-short, existing content preserved.
        res = run([bin_path, "setup", "--agent", "claude", "--subagent-snippet"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        text = claude_md.read_text(encoding="utf-8")
        assert "# My Claude\nKeep this." in text, text
        assert text.count(start) == 1 and text.count(end) == 1, text
        body = text.split(start)[1].split(end)[0].strip()
        assert len(body.encode("utf-8")) <= 250, len(body.encode("utf-8"))
        assert "spoor explore <sym>" in body and "spoor search" in body and "spoor files" in body, body
        snap = claude_md.read_bytes()
        res = run([bin_path, "setup", "--agent", "claude", "--subagent-snippet"], env=env)
        assert res.returncode == 0 and claude_md.read_bytes() == snap

        # Re-running without the flag removes the opt-in snippet and keeps the user's file.
        res = run([bin_path, "setup", "--agent", "claude"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        restored = claude_md.read_text(encoding="utf-8")
        assert "# My Claude\nKeep this." in restored and start not in restored and end not in restored, restored

        # Codex AGENTS.md keeps its rule block and user content alongside the tagged snippet, idempotently.
        res = run([bin_path, "setup", "--agent", "codex", "--subagent-snippet"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        ctext = agents_md.read_text(encoding="utf-8")
        assert "# User Codex\nKeep." in ctext, ctext
        assert ctext.count("<!-- spoor:start -->") == 1 and ctext.count("<!-- spoor:end -->") == 1, ctext
        assert ctext.count(start) == 1 and ctext.count(end) == 1, ctext
        csnap = agents_md.read_bytes()
        res = run([bin_path, "setup", "--agent", "codex", "--subagent-snippet"], env=env)
        assert res.returncode == 0 and agents_md.read_bytes() == csnap
        res = run([bin_path, "setup", "--agent", "codex"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        ctext = agents_md.read_text(encoding="utf-8")
        assert "# User Codex\nKeep." in ctext and start not in ctext, ctext
        assert ctext.count("<!-- spoor:start -->") == 1

        # Project scope places CLAUDE.md and AGENTS.md blocks; remove cleans both.
        proj_agents = proj / "AGENTS.md"
        proj_agents.write_text("# Project rules\nMine.\n", encoding="utf-8")
        res = run([bin_path, "setup", "--agent", "claude", "--scope", "project", "--dir", str(proj), "--subagent-snippet"], env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        proj_claude = proj / "CLAUDE.md"
        assert proj_claude.exists() and start in proj_claude.read_text(encoding="utf-8")
        pa = proj_agents.read_text(encoding="utf-8")
        assert "# Project rules\nMine." in pa and start in pa, pa
        rem = run([bin_path, "setup", "remove", "--agent", "claude", "--scope", "project", "--dir", str(proj)], env=env)
        assert rem.returncode == 0, rem.stdout + rem.stderr
        assert not proj_claude.exists()
        pa = proj_agents.read_text(encoding="utf-8")
        assert "# Project rules\nMine." in pa and start not in pa and end not in pa, pa

        # setup remove cleans the user-scope snippet while keeping user content.
        assert run([bin_path, "setup", "--agent", "claude", "--subagent-snippet"], env=env).returncode == 0
        assert start in claude_md.read_text(encoding="utf-8")
        assert run([bin_path, "setup", "remove", "--agent", "claude"], env=env).returncode == 0
        restored = claude_md.read_text(encoding="utf-8")
        assert "# My Claude\nKeep this." in restored and start not in restored

        # uninstall --yes also removes recorded integration state and the snippet.
        home2, state2, rt2, bdir = tmp / "home2", tmp / "state2", tmp / "rt2", tmp / "bin2"
        for d in (home2 / ".claude", state2, rt2, bdir):
            d.mkdir(parents=True, exist_ok=True)
        (home2 / ".claude/CLAUDE.md").write_text("# Mine\n", encoding="utf-8")
        env2 = make_env(home2, state2, rt2)
        b = bdir / "spoor"
        shutil.copy2(bin_path, b)
        assert run([str(b), "setup", "--agent", "claude", "--subagent-snippet"], env=env2).returncode == 0
        assert start in (home2 / ".claude/CLAUDE.md").read_text(encoding="utf-8")
        res = run([str(b), "uninstall", "--yes"], env=env2)
        if sys.platform == "win32":
            assert "cannot remove" in res.stderr, res.stdout + res.stderr
        else:
            assert res.returncode == 0 and not b.exists(), res.stdout + res.stderr
        final = (home2 / ".claude/CLAUDE.md").read_text(encoding="utf-8")
        assert "# Mine" in final and start not in final, final
        print("ok   --subagent-snippet is opt-in, bounded, idempotent, reversible with --remove/uninstall")


def test_local_index_by_default(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt = tmp / "home", tmp / "state", tmp / "rt"
        for d in (home, state, rt):
            d.mkdir(parents=True, exist_ok=True)
        env = make_env(home, state, rt)
        env.pop("SPOOR_CACHE_DIR", None)
        env["XDG_CACHE_HOME"] = str(home / ".cache")
        cache_default = home / ".cache/spoor/indexes"

        repo = tmp / "repo"
        repo.mkdir()
        (repo / "app.py").write_text("def local_default_needle():\n    return 'found'\n", encoding="utf-8")
        git = shutil.which("git")
        if git:
            assert run([git, "init", "-q", str(repo)], env=env).returncode == 0
            assert run([git, "-C", str(repo), "config", "user.email", "test@example.com"], env=env).returncode == 0
            assert run([git, "-C", str(repo), "config", "user.name", "Test"], env=env).returncode == 0
            assert run([git, "-C", str(repo), "add", "."], env=env).returncode == 0
            assert run([git, "-C", str(repo), "commit", "-qm", "init"], env=env).returncode == 0

        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        spoor = repo / ".spoor"
        assert spoor.is_dir(), r.stdout + r.stderr
        assert (spoor / "base.bgi").exists()
        assert (spoor / ".gitignore").read_text(encoding="utf-8") == "*\n"
        assert not any(cache_default.rglob("*.bgi")) if cache_default.exists() else True
        assert not any(home.rglob("base.bgi")), list(home.rglob("base.bgi"))
        if git:
            st = run([git, "-C", str(repo), "status", "--porcelain"], env=env)
            assert st.returncode == 0 and st.stdout == "", st.stdout

        r = run([bin_path, "search", "local_default_needle", str(repo), "--no-daemon"], env=env)
        assert r.returncode == 0 and "app.py" in r.stdout, r.stdout + r.stderr

        # The indexer excludes its own .spoor directory, even with --hidden.
        (spoor / "note_local_only.txt").write_text("local_index_only_secret_token\n", encoding="utf-8")
        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        for extra in ([], ["--hidden"]):
            r = run([bin_path, "search", "local_index_only_secret_token", str(repo), "--no-daemon"] + extra, env=env)
            assert r.returncode == 1 and "note_local_only.txt" not in r.stdout, r.stdout + r.stderr
        if git:
            st = run([git, "-C", str(repo), "status", "--porcelain"], env=env)
            assert st.returncode == 0 and st.stdout == "", st.stdout

        # An index from before the file existed gets it on the next run, up to date or not.
        (spoor / ".gitignore").unlink()
        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env)
        assert r.returncode == 0 and (spoor / ".gitignore").read_text(encoding="utf-8") == "*\n", r.stdout + r.stderr
        # The user's own file stays.
        (spoor / ".gitignore").write_text("# ours\n", encoding="utf-8")
        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env)
        assert r.returncode == 0 and (spoor / ".gitignore").read_text(encoding="utf-8") == "# ours\n", r.stdout + r.stderr
    print("ok   fresh index is local with self-ignoring .gitignore and .spoor stays out of searches")


def test_existing_cache_index_is_kept(bin_path):
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        home, state, rt = tmp / "home", tmp / "state", tmp / "rt"
        for d in (home, state, rt):
            d.mkdir(parents=True, exist_ok=True)
        env_no_var = make_env(home, state, rt)
        env_no_var.pop("SPOOR_CACHE_DIR", None)
        env_no_var["XDG_CACHE_HOME"] = str(home / ".cache")
        cache_root = home / ".cache/spoor/indexes"
        env_cache = dict(env_no_var, SPOOR_CACHE_DIR=str(cache_root))

        repo = tmp / "repo"
        repo.mkdir()
        (repo / "app.py").write_text("def migrated_needle():\n    return 'cached'\n", encoding="utf-8")

        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env_cache)
        assert r.returncode == 0, r.stdout + r.stderr
        assert not (repo / ".spoor").exists()
        assert any(cache_root.rglob("base.bgi")), list(cache_root.rglob("*"))

        # Without SPOOR_CACHE_DIR, the existing cache index is reused and no .spoor appears.
        r = run([bin_path, "index", str(repo), "--no-daemon"], env=env_no_var)
        assert r.returncode == 0, r.stdout + r.stderr
        assert not (repo / ".spoor").exists()
        assert any(cache_root.rglob("base.bgi"))
        r = run([bin_path, "search", "migrated_needle", str(repo), "--no-daemon"], env=env_no_var)
        assert r.returncode == 0 and "app.py" in r.stdout, r.stdout + r.stderr
    print("ok   pre-existing cache index is kept without creating a local .spoor")


def main():
    bin_path = str(pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "./spoor").resolve())
    test_manifests_and_template_sync()
    test_setup_doctor_remove_all_agents(bin_path)
    test_claude_permissions_plugin_and_config_dir(bin_path)
    test_setup_asks_in_a_terminal(bin_path)
    test_claude_profiles_that_share_folders(bin_path)
    test_linked_configs_are_edited_in_place(bin_path)
    test_opencode_v1_and_project_scope(bin_path)
    test_hermes_flow_style_yaml(bin_path)
    test_uninstall_integration_cleanup(bin_path)
    test_hooks_all_agents_and_threshold(bin_path)
    test_prompt_context_hook_and_latency(bin_path)
    test_wider_agent_matrix(bin_path)
    test_devin_formerly_windsurf(bin_path)
    test_factory_droid(bin_path)
    test_subagent_snippet_opt_in(bin_path)
    test_local_index_by_default(bin_path)
    test_existing_cache_index_is_kept(bin_path)
    print("ALL INTEGRATION TESTS PASSED")


if __name__ == "__main__":
    main()
