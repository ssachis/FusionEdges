"""The FusionEdges checker: one verdict for "did the component land, and did the host survive?".

It runs exactly the checks that decide a study run (build, browser at 1280px and 390px, the frozen acceptance
contract, the static component checks, the optional framework constraints), so the feedback an agent gets inside
the loop is the same verdict it is graded on afterwards. In Study 1 the agent's repair loop only saw the build and
the browser; 19 of its 46 failed runs stopped while a check it was never told about still failed.

    verify(...)        -> {"pass", "failures": [{key, label, value, missing, hint}], "build", "browser", "checks",
                           "screenshots": [png paths], "signature"}
    feedback_text(v)   -> the plain-words message an agent receives

The checks look at outcomes (does it build, does every import resolve to a declared package, is the host's text
still there, does the page render at both widths), not at a particular pair of frameworks.
"""
from __future__ import annotations

import threading
from pathlib import Path

from . import browser as _browser
from .checks import component_checks
from .verify import run_build

# Playwright's sync API is per thread; parallel attempts build at the same time but open the browser one at a time.
_BROWSER_LOCK = threading.Lock()

HINTS = {
    "build": "The build fails. Read the error below and fix its cause; do not delete the component to make it pass.",
    "install": ("npm could not install the dependencies. If the log says ERESOLVE / peer dependency, a package you "
                "added needs a different React (or other peer) than the host has: pick a version of that package whose "
                "peerDependencies accept the host's versions, or drop the package and build that piece with what the "
                "host already has. Never change the host's react / react-dom versions."),
    "changed": "Nothing in the project changed. Write the files that add the component.",
    "donor_code": ("The donor's own component is not in the result. Port the donor's implementation (its markup, "
                   "names and text), adapted to this project; do not write a new component from scratch."),
    "mounted": ("The component is not rendered: the app's entry never imports it. Import it and render it where the "
                "site's old one was (e.g. in App or the shared layout)."),
    "deps": ("Code imports packages that package.json does not declare. Add each one to dependencies with a version "
             "compatible with the host, or remove the import and implement that part without it."),
    "assets": "Images the component uses do not exist. Copy them into public/ (or next to the file) or remove the reference.",
    "kept": "You removed or gutted the site's own pages/components (listed below). Restore their original content exactly and change ONLY the navigation: remove the old navbar usage, do not replace pages with placeholders. For a removed CSS animation/class/variable: put the site's original definition back in its stylesheet and add the donor's styles alongside it. Delete any stray copy (<<<DELETE path>>>).",
    "single": "More than one copy of the component is rendered. Remove the site's old one so exactly one remains; if both the app root (App.jsx/layout) and the pages render it, keep it in ONE place only (listed below).",
    "router": "Router code from another setup was left in. Use the host's own routing (or plain links) instead.",
    "use_client": 'Files using hooks or event handlers in a Next.js app need "use client" as their first line.',
    "browser_api": "window/document is used while rendering. Move it into useEffect or guard it with typeof window.",
    "css_import": "Global CSS may only be imported from the root layout in Next.js; use a CSS module or move the import.",
    "host_scripts": "The site's own scripts look up these classes/ids, which are gone now. Keep them on the new markup.",
    "controlled_target": ("The host's framework or React major version changed. Keep the host's framework and its "
                          "react / react-dom versions exactly as they were; adapt the component to them instead."),
    "browser": ("This is what a user sees when the built site is opened in a real browser. Screenshots of the current "
                "result are attached when available. Keep the host's own content and layout; change only the component."),
}


def _build_check(project: Path, can_build: bool, build_fn) -> dict:
    if not can_build:
        return {"skipped": True, "ok": None, "reason": "build turned off", "output": ""}
    return build_fn(project)


def verify(project, source, component: str, framework: str, *, donor=None, facts=None, base=None, contract=None,
           constraints=None, shots=None, use_browser: bool = True, can_build: bool = True,
           build_fn=run_build, browser_fn=None) -> dict:
    """Build, open in the browser, run every check. `source` is the host before the change."""
    project, source = Path(project), Path(source)
    browser_fn = browser_fn or _browser.check
    build = _build_check(project, can_build, build_fn)
    seen = None
    if component and use_browser and build.get("ok") is not False:
        with _BROWSER_LOCK:
            seen = browser_fn(project, component, shots=Path(shots) if shots else None, base=base, contract=contract)
    res = component_checks(source, project, component, build, framework, donor=Path(donor) if donor else None,
                           facts=facts, browser=seen)
    if constraints and (project / "package.json").is_file():
        from .pilot import constrain_result
        try:
            res = constrain_result(res, project, constraints)
        except (ValueError, KeyError) as e:     # unreadable package.json is itself a failure
            res["checks"]["controlled_target"] = {"label": "Target framework and React major preserved", "pass": False,
                                                  "value": f"could not read package.json ({e})", "missing": []}
    failures = []
    for key, c in res["checks"].items():
        if c.get("pass") is False:
            hint_key = "install" if key == "build" and build.get("reason") == "npm install failed" else key
            failures.append({"key": key, "label": c.get("label", key), "value": str(c.get("value", ""))[:300],
                             "missing": [str(x)[:200] for x in (c.get("missing") or [])[:8]],
                             "hint": HINTS.get(hint_key, "")})
    # a browser check that could not run is not a pass (Study 1's loop treated "skipped" as "no problems")
    if component and use_browser and build.get("ok") is not False and (seen is None or seen.get("skipped")):
        failures.append({"key": "browser", "label": "Works in the browser (desktop + phone)",
                         "value": "could not open the built site: " + str((seen or {}).get("reason", "not run"))[:200],
                         "missing": [], "hint": "Make sure the build writes a site with an index.html (dist/ or build/)."})
    if build.get("ok") is not True and not any(f["key"] == "build" for f in failures):
        failures.append({"key": "build", "label": "Builds", "value": build.get("reason") or "not run", "missing": [],
                         "hint": HINTS["build"]})
    shots_out = []
    for vp in ("desktop", "mobile"):
        p = (((seen or {}).get("viewports") or {}).get(vp) or {}).get("screenshot")
        if p and Path(p).is_file():
            shots_out.append(p)
    applicable = [c.get("pass") for c in res["checks"].values() if c.get("pass") is not None]
    passed = (not failures and build.get("ok") is True and bool(applicable) and all(applicable)
              and seen is not None and seen.get("pass") is True and not seen.get("skipped")) if component and use_browser \
        else (not failures and build.get("ok") is True and bool(applicable) and all(applicable))
    return {"pass": bool(passed), "failures": failures, "build": {k: build.get(k) for k in ("ok", "skipped", "reason")},
            "build_output": (build.get("output") or "")[-3000:], "browser": seen, "checks": res,
            "screenshots": shots_out, "signature": tuple(sorted(f["key"] + ":" + f["value"][:80] for f in failures))}


def feedback_text(v: dict, component: str = "component") -> str:
    """What the agent is told after a failed round, in plain words, most important first."""
    order = ["build", "controlled_target", "changed", "donor_code", "mounted", "deps", "assets", "kept", "single", "router",
             "use_client", "browser_api", "css_import", "host_scripts", "browser"]
    fs = sorted(v["failures"], key=lambda f: order.index(f["key"]) if f["key"] in order else len(order))
    lines = [f"The {component} is NOT done yet. {len(fs)} check(s) fail:"]
    for i, f in enumerate(fs, 1):
        lines.append(f"\n{i}. {f['label']}: {f['value']}")
        if f["missing"] and f["key"] != "browser":
            lines.append("   details: " + "; ".join(f["missing"]))
        if f["key"] == "browser" and f["missing"]:
            lines.extend(f"   - {m}" for m in f["missing"])
        if f["hint"]:
            lines.append("   how to fix: " + f["hint"])
    if any(f["key"] == "build" for f in fs) and v.get("build_output"):
        lines.append("\nBUILD / INSTALL OUTPUT (end):\n" + v["build_output"][-2500:])
    return "\n".join(lines)
