"""Zero-dependency Hermes Agent plugin for spoor.

`pre_tool_call` asks the native `spoor hook` about searches, edits and deletes:
it blocks a search that spoor answers better, and keeps any note about an edit
until `transform_tool_result` can add it to that call's result, because Hermes
has no other way to pass a note to the model. `on_session_start` warms up the
daemon and attaches watched repos. `post_compaction` tells spoor that the model
lost the results it had. Always fails open if the binary is absent, times out,
or returns invalid JSON.
"""

import json
import os
import subprocess
import threading
from collections import OrderedDict

SPOOR_BIN = os.environ.get("SPOOR_BIN", "spoor")
_PRE_TOOL_TIMEOUT_S = 5
_SESSION_TIMEOUT_S = 10
_TOOLS = frozenset((
    "search_files", "glob", "grep", "terminal", "bash",
    "patch", "edit_file", "edit", "write_file", "write",
))
_MAX_PENDING_NOTES = 64
# Tool call id -> note, from before the call until its result is ready.
_notes = OrderedDict()
# The PluginContext Hermes registered this plugin with.
_ctx = None


def _run_hook(event, payload, timeout_s):
    try:
        proc = subprocess.Popen(
            [SPOOR_BIN, "hook", event, "--agent", "hermes"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        try:
            out, _ = proc.communicate(json.dumps(payload), timeout=timeout_s)
        except subprocess.TimeoutExpired:
            # `subprocess.run` would wait here for the process to die, which one
            # blocked on a network mount does not do until the mount answers.
            proc.kill()
            threading.Thread(target=proc.wait, daemon=True).start()
            return None
        if proc.returncode != 0:
            return None
        text = (out or "").strip()
        if not text:
            return None
        return json.loads(text)
    except Exception:
        return None


def _session_cwd():
    """The folder this session's tools run in, or None when it is not on this machine.

    The hooks do not receive it. One gateway process serves every session, so
    neither its own folder nor TERMINAL_CWD (the home folder, by default) says
    which one this session is in; only a Hermes without `ctx.session_cwd` has
    nothing better.
    """
    try:
        cwd = _ctx.session_cwd()
    except Exception:
        cwd = ""
    cwd = os.path.expanduser(cwd or os.environ.get("TERMINAL_CWD") or os.getcwd())
    return cwd if os.path.isdir(cwd) else None


def _on_pre_tool_call(tool_name="", args=None, tool_call_id="", **_kwargs):
    name = str(tool_name or "").lower()
    if name not in _TOOLS:
        return None
    cwd = _session_cwd()
    if cwd is None:
        return None
    res = _run_hook(
        "pre-tool",
        {
            "tool_name": name,
            "tool_input": args if isinstance(args, dict) else {},
            "cwd": cwd,
        },
        _PRE_TOOL_TIMEOUT_S,
    )
    if not isinstance(res, dict):
        return None
    if res.get("action") == "block" and res.get("message"):
        return {"action": "block", "message": str(res["message"])}
    if res.get("additionalContext") and tool_call_id:
        while len(_notes) >= _MAX_PENDING_NOTES:
            _notes.popitem(last=False)
        _notes[tool_call_id] = str(res["additionalContext"])
    return None


def _on_transform_tool_result(result=None, tool_call_id="", **_kwargs):
    note = _notes.pop(tool_call_id, None) if tool_call_id else None
    if note is None or not isinstance(result, str):
        return None
    return f"{result}\n\n{note}"


def _start_session(session_id, source):
    cwd = _session_cwd()
    if cwd is None:
        return
    payload = {"cwd": cwd}
    if session_id:
        payload["session_id"] = str(session_id)
    if source:
        payload["source"] = source
    _run_hook("session-start", payload, _SESSION_TIMEOUT_S)


def _on_session_start(session_id=None, **_kwargs):
    _start_session(session_id, "")


def _on_post_compaction(session_id=None, **_kwargs):
    _start_session(session_id, "compact")


def register(ctx):
    global _ctx
    _ctx = ctx
    ctx.register_hook("pre_tool_call", _on_pre_tool_call)
    ctx.register_hook("transform_tool_result", _on_transform_tool_result)
    ctx.register_hook("on_session_start", _on_session_start)
    # A Hermes without this event logs a warning and never calls it.
    ctx.register_hook("post_compaction", _on_post_compaction)
