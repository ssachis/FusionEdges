"""FusionEdges checker as an MCP server (stdio), so any coding agent can grade its own integration.

    python3 -m fusionedges mcp                      (Claude Code, Cursor, Copilot... start it for you; see README)

Tools
  snapshot_host(project_path, component)            call BEFORE changing the project: copies the host's source and
                                                    records how its built site renders at 1280px and 390px
  check_integration(project_path, component, ...)   call AFTER each change: builds, opens it in a real browser,
                                                    compares with the snapshot and runs every check. Returns PASS or
                                                    the failing checks with how to fix them (+ screenshots)

No AI call and no network: the verdict is deterministic, the same as the FusionEdges studies use. Snapshots live in
~/.fusionedges/snapshots/. Protocol: JSON-RPC 2.0, one message per line (MCP stdio transport).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

PROTOCOL = "2025-06-18"
IGNORE = shutil.ignore_patterns("node_modules", "dist", "build", ".next", "out", ".git", ".turbo", ".cache",
                                ".vercel", ".env", ".env.local", ".fusionedges")

TOOLS = [
    {"name": "snapshot_host",
     "description": ("Record the host project BEFORE you integrate a component into it: its source, and how its built "
                     "site renders at desktop (1280px) and phone (390px) width. Call once, before your first edit. "
                     "check_integration compares against this snapshot to catch anything you broke in the host."),
     "inputSchema": {"type": "object", "properties": {
         "project_path": {"type": "string", "description": "Absolute path of the host project (folder with package.json or index.html)"},
         "component": {"type": "string", "description": "What you are adding, e.g. navbar, footer, header", "default": "navbar"}},
         "required": ["project_path"]}},
    {"name": "check_integration",
     "description": ("Verify the integration AFTER each change: builds the project, opens it in a real browser at "
                     "1280px and 390px, and checks that it builds, the component is rendered exactly once, every "
                     "imported package is declared, images exist, there are no new runtime errors, nothing scrolls "
                     "sideways on a phone, and (with donor_path) that the donor's own component code is used. Returns "
                     "PASS, or each failing check with how to fix it, plus screenshots. Keep fixing and calling this "
                     "until it returns PASS."),
     "inputSchema": {"type": "object", "properties": {
         "project_path": {"type": "string", "description": "Same path as given to snapshot_host"},
         "component": {"type": "string", "description": "Defaults to the component given to snapshot_host"},
         "donor_path": {"type": "string", "description": "Optional: local folder of the repo the component comes from"},
         "contract": {"type": "object", "description": ("Optional acceptance contract: {selector, preserved: [texts that "
                                                         "must stay visible exactly once], ...} (FusionEdges contracts.py)")},
         "include_screenshots": {"type": "boolean", "default": True}},
         "required": ["project_path"]}},
]


def _snap_dir(project: Path) -> Path:
    return Path.home() / ".fusionedges" / "snapshots" / hashlib.sha256(str(project).encode()).hexdigest()[:16]


def snapshot_host(project_path: str, component: str = "navbar") -> dict:
    from . import browser
    from .pipeline import scan_for
    from .verify import run_build
    project = Path(project_path).expanduser().resolve()
    if not project.is_dir():
        return _err(f"No such folder: {project}")
    d = _snap_dir(project)
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(project, d / "before", ignore=IGNORE, symlinks=False)
    sc = scan_for(d / "before", d / "before", False, component)
    base, note = None, ""
    ok, why = browser.available()
    if not ok:
        note = f"Browser checks unavailable here ({why}); only build and code checks will run."
    else:
        b = run_build(project)
        root = browser.site_root(project) if b.get("ok") is not False else None
        if root is None:
            note = ("The host does not build (or has no built site) BEFORE your change, so there is no browser "
                    "baseline: new runtime errors cannot be told apart from old ones. " + (b.get("reason") or ""))
        else:
            base = browser.inspect(root, component, shots=d / "before-shots", wait_ms=2000)
            if base.get("skipped"):
                note, base = "Could not open the host in the browser: " + str(base.get("reason")), None
    meta = {"project": str(project), "component": component, "framework": sc["source"]["framework"],
            "facts": [f for f in sc["facts"] if f.get("kind") == "host-script-coupling"],
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "baseline": bool(base), "note": note}
    (d / "meta.json").write_text(json.dumps(meta, indent=1))
    if base:
        (d / "baseline.json").write_text(json.dumps(base))
    text = (f"Snapshot saved for {project} ({meta['framework'] or 'unknown framework'}, component: {component}). "
            + ("Browser baseline recorded at 1280px and 390px. " if base else "") + note
            + "\nNow make your change, then call check_integration.")
    return {"content": [{"type": "text", "text": text}], "isError": False}


def check_integration(project_path: str, component: str | None = None, donor_path: str | None = None,
                      contract: dict | None = None, include_screenshots: bool = True) -> dict:
    from . import browser, checker
    project = Path(project_path).expanduser().resolve()
    d = _snap_dir(project)
    if not (d / "meta.json").is_file():
        return _err("No snapshot for this project. Call snapshot_host BEFORE changing it (if you already changed it, "
                    "snapshot a clean copy of the original and pass that path to both tools).")
    meta = json.loads((d / "meta.json").read_text())
    comp = component or meta["component"]
    base = json.loads((d / "baseline.json").read_text()) if (d / "baseline.json").is_file() else None
    if contract:
        from .contracts import validate
        try:
            validate(contract)
        except ValueError as e:
            return _err(f"Invalid contract: {e}")
    shots = d / "checks" / time.strftime("%Y%m%d-%H%M%S")
    v = checker.verify(project, d / "before", comp, meta.get("framework") or "", donor=Path(donor_path).expanduser() if donor_path else None,
                       facts=meta.get("facts"), base=base, contract=contract, shots=shots,
                       use_browser=browser.available()[0], can_build=True)
    if v["pass"]:
        head = f"PASS: the {comp} builds, renders at 1280px and 390px, and every check passes."
    else:
        head = checker.feedback_text(v, comp)
    summary = {"pass": v["pass"], "failing": [{k: f[k] for k in ("key", "label", "value", "missing")} for f in v["failures"]],
               "build": v["build"], "screenshots": v["screenshots"],
               "baseline": bool(base), "note": meta.get("note") or ""}
    content = [{"type": "text", "text": head + "\n\nRESULT JSON:\n" + json.dumps(summary, indent=1)}]
    if include_screenshots:
        for p in v["screenshots"]:
            content.append({"type": "image", "mimeType": "image/png",
                            "data": base64.b64encode(Path(p).read_bytes()).decode("ascii")})
    return {"content": content, "isError": False}


def _err(msg: str) -> dict:
    return {"content": [{"type": "text", "text": msg}], "isError": True}


def handle(msg: dict) -> dict | None:
    """One JSON-RPC message -> the response (None for notifications)."""
    mid, method, params = msg.get("id"), msg.get("method", ""), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": "fusionedges-checker", "version": "0.1.0"},
                  "instructions": ("Call snapshot_host before editing a project, then check_integration after each "
                                   "change until it returns PASS.")}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        fn = {"snapshot_host": snapshot_host, "check_integration": check_integration}.get(name)
        if fn is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        try:
            with contextlib.redirect_stdout(sys.stderr):   # stdout carries only protocol messages
                result = fn(**args)
        except TypeError as e:
            result = _err(f"Bad arguments: {e}")
        except Exception as e:      # noqa: BLE001 - report, never crash the server
            result = _err(f"{name} failed: {e}")
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            out = handle(msg)
        if out is not None:
            stdout.write(json.dumps(out) + "\n")
            stdout.flush()


if __name__ == "__main__":
    serve()
