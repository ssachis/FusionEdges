"""Checker, feedback loop, parallel attempts, screenshots in AI requests, MCP server (no network, no real build)."""
import base64
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from fusionedges import checker, llm, loop, mcp_server, paths
from fusionedges.prompts import default_prompt
from tests import fake_llm

FIX = Path(__file__).resolve().parent / "fixtures"
HOST, DONOR = FIX / "host_react", FIX / "react_donor"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

APP = (HOST / "src/App.jsx").read_text().replace(
    'import Footer from "./components/Footer";', 'import Footer from "./components/Footer";\nimport Navbar from "./components/Navbar";')
APP = APP[:APP.index("<header")] + "<Navbar />" + APP[APP.index("</header>") + len("</header>"):]
NAV_WITH_ICONS = ('import { useState } from "react";\nimport { FiMenu } from "react-icons/fi";\n'
                  'export default function Navbar() {\n  const [open, setOpen] = useState(false);\n'
                  '  return (<header className="navbar"><a className="navbar__brand" href="/">Orbit</a>'
                  '<button className="navbar__toggle" onClick={() => setOpen(!open)}><FiMenu /></button>'
                  '<nav className="navbar__links"><a href="/">Home</a><a href="/about">About</a></nav></header>);\n}\n')
NAV_OK = NAV_WITH_ICONS.replace('import { FiMenu } from "react-icons/fi";\n', "").replace("<FiMenu />", "Menu")


def answer(nav):
    return (f"<<<FILE src/components/Navbar.jsx>>>\n{nav}<<<END>>>\n<<<FILE src/App.jsx>>>\n{APP}<<<END>>>\n<<<DONE>>>\nok")


def fake_build(project):
    return {"skipped": False, "ok": True, "reason": "", "output": "built"}


class Recorder:
    """Fake provider: returns answers in order (last one repeats) and keeps every request."""
    def __init__(self, *answers):
        self.answers, self.requests, self.lock = list(answers), [], threading.Lock()

    def __call__(self, system, messages, tools, max_tokens):
        with self.lock:
            self.requests.append(messages)
            text = self.answers[min(len(self.requests) - 1, len(self.answers) - 1)]
        return {"role": "assistant", "text": text, "tool_calls": []}, {"in": 1000, "out": 200}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.project = self.tmp / "run" / "project"
        shutil.copytree(HOST, self.project)

    def tearDown(self):
        llm.CUSTOM.clear()
        os.environ.pop("FUSIONEDGES_PROVIDERS", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def verify_with(self, browser_fn):
        return lambda out, shots: checker.verify(out, HOST, "navbar", "vite", donor=DONOR, base=None, shots=shots,
                                                 build_fn=fake_build, browser_fn=browser_fn)


def browser_ok(project, component, shots=None, base=None, contract=None):
    return {"skipped": False, "problems": [], "pass": True, "viewports": {}}


class CheckerTest(Base):
    def test_feedback_names_the_failing_check_and_how_to_fix_it(self):
        (self.project / "src/components/Navbar.jsx").write_text(NAV_WITH_ICONS)
        (self.project / "src/App.jsx").write_text(APP)
        v = checker.verify(self.project, HOST, "navbar", "vite", donor=DONOR, build_fn=fake_build, browser_fn=browser_ok)
        self.assertFalse(v["pass"])
        self.assertEqual([f["key"] for f in v["failures"]], ["deps"])
        text = checker.feedback_text(v, "navbar")
        self.assertIn("react-icons", text)
        self.assertIn("how to fix", text)

    def test_passes_when_every_check_passes(self):
        (self.project / "src/components/Navbar.jsx").write_text(NAV_OK)
        (self.project / "src/App.jsx").write_text(APP)
        v = checker.verify(self.project, HOST, "navbar", "vite", donor=DONOR, build_fn=fake_build, browser_fn=browser_ok)
        self.assertTrue(v["pass"], v["failures"])

    def test_browser_that_could_not_run_is_not_a_pass(self):
        (self.project / "src/components/Navbar.jsx").write_text(NAV_OK)
        (self.project / "src/App.jsx").write_text(APP)
        skipped = lambda *a, **k: {"skipped": True, "reason": "no built site to open"}  # noqa: E731
        v = checker.verify(self.project, HOST, "navbar", "vite", donor=DONOR, build_fn=fake_build, browser_fn=skipped)
        self.assertFalse(v["pass"])
        self.assertIn("browser", [f["key"] for f in v["failures"]])

    def test_npm_peer_conflict_gets_the_install_hint(self):
        (self.project / "src/components/Navbar.jsx").write_text(NAV_OK)
        (self.project / "src/App.jsx").write_text(APP)
        eresolve = lambda p: {"skipped": False, "ok": False, "reason": "npm install failed",  # noqa: E731
                              "output": "npm error code ERESOLVE\nnpm error peer react@\"^19\" from some-lib"}
        v = checker.verify(self.project, HOST, "navbar", "vite", donor=DONOR, build_fn=eresolve, browser_fn=browser_ok)
        text = checker.feedback_text(v, "navbar")
        self.assertIn("ERESOLVE", text)
        self.assertIn("peerDependencies", text)
        self.assertIsNone(v["browser"])


class LoopTest(Base):
    def test_repairs_until_every_check_passes(self):
        rec = Recorder(answer(NAV_WITH_ICONS), answer(NAV_OK))
        fake_llm.install(("fake", rec))
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_ok), "navbar", rounds=6,
                            rounds_dir=self.tmp / "rounds")
        self.assertTrue(res["loop"]["passed"])
        self.assertEqual(res["loop"]["rounds_used"], 2)           # stops at the first pass
        self.assertEqual(res["loop"]["rounds"][0]["failures"], ["deps"])
        second = rec.requests[1][0]["text"]
        self.assertIn("react-icons", second)
        self.assertIn("CURRENT FILES YOU WROTE", second)
        self.assertEqual(res["api_calls"], 2)

    def test_stops_at_round_budget_and_sends_screenshots_for_browser_failures(self):
        rec = Recorder(answer(NAV_OK))
        fake_llm.install(("fake", rec))

        def browser_bad(project, component, shots=None, base=None, contract=None):
            shot = None
            if shots:
                shots.mkdir(parents=True, exist_ok=True)
                shot = shots / "desktop.png"
                shot.write_bytes(PNG)
            return {"skipped": False, "problems": ["On phone (390px) the page scrolls sideways."], "pass": False,
                    "viewports": {"desktop": {"screenshot": str(shot) if shot else None}}}
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_bad), "navbar", rounds=3,
                            rounds_dir=self.tmp / "rounds")
        self.assertFalse(res["loop"]["passed"])
        self.assertEqual(res["loop"]["rounds_used"], 3)
        self.assertEqual(len(rec.requests), 3)
        self.assertTrue(rec.requests[1][0].get("images"), "browser failure should send the screenshot")
        self.assertIn("scrolls sideways", rec.requests[1][0]["text"])


class FreshStartTest(Base):
    """loop-fresh (Debugging Decay Index): same failing checks k rounds in a row -> reset to the host, resend round 1."""
    def _git_baseline(self):
        import subprocess
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
        subprocess.run(g + ["init", "-q"], cwd=self.project, check=True)
        subprocess.run(g + ["add", "-A"], cwd=self.project, check=True)
        subprocess.run(g + ["commit", "-q", "-m", "FusionEdges baseline"], cwd=self.project, check=True)

    def test_resets_and_resends_the_first_request_after_a_repeated_failure(self):
        self._git_baseline()
        stray = "<<<FILE src/stray.js>>>\nexport const x = 1;\n<<<END>>>\n"
        rec = Recorder(stray + answer(NAV_WITH_ICONS), answer(NAV_WITH_ICONS), answer(NAV_OK))
        fake_llm.install(("fake", rec))
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_ok), "navbar", rounds=6,
                            rounds_dir=self.tmp / "rounds", fresh_after=2)
        self.assertTrue(res["loop"]["passed"])
        self.assertEqual(res["loop"]["rounds_used"], 3)
        self.assertEqual(res["loop"]["fresh_starts"], 1)
        self.assertEqual(rec.requests[2][0]["text"], rec.requests[0][0]["text"])   # round 3 = the round-1 request
        self.assertNotIn("CURRENT FILES YOU WROTE", rec.requests[2][0]["text"])
        self.assertFalse((self.project / "src/stray.js").exists(), "reset must remove files from the failed attempt")
        self.assertEqual([r_["attempt"] for r_ in res["loop"]["rounds"]], [1, 1, 2])

    def test_plain_loop_never_restarts(self):
        self._git_baseline()
        rec = Recorder(answer(NAV_WITH_ICONS), answer(NAV_WITH_ICONS), answer(NAV_OK))
        fake_llm.install(("fake", rec))
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_ok), "navbar", rounds=6,
                            rounds_dir=self.tmp / "rounds")
        self.assertEqual(res["loop"]["fresh_starts"], 0)
        self.assertIn("CURRENT FILES YOU WROTE", rec.requests[2][0]["text"])

    def test_different_failures_do_not_trigger_a_restart(self):
        self._git_baseline()
        calls = {"n": 0}

        def browser_alternating(project, component, shots=None, base=None, contract=None):
            calls["n"] += 1
            bad = calls["n"] % 2 == 1
            return {"skipped": False, "problems": ["blank page"] if bad else [], "pass": not bad, "viewports": {}}
        rec = Recorder(answer(NAV_WITH_ICONS), answer(NAV_OK), answer(NAV_OK))
        fake_llm.install(("fake", rec))
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_alternating), "navbar", rounds=6,
                            rounds_dir=self.tmp / "rounds", fresh_after=2)
        self.assertEqual(res["loop"]["fresh_starts"], 0)


class ImageRefusalTest(Base):
    def test_request_is_retried_without_screenshots_when_refused(self):
        seen = []

        def picky(system, messages, tools, max_tokens):
            seen.append(bool(messages[-1].get("images")))
            if messages[-1].get("images"):
                raise llm.LLMError("provider error (HTTP 400): image input not supported")
            return {"role": "assistant", "text": answer(NAV_OK), "tool_calls": []}, {"in": 10, "out": 10}
        fake_llm.install(("fake", picky))
        calls = {"n": 0}

        def browser_once_bad(project, component, shots=None, base=None, contract=None):
            calls["n"] += 1
            if calls["n"] > 1:
                return browser_ok(project, component)
            shots.mkdir(parents=True, exist_ok=True)
            (shots / "desktop.png").write_bytes(PNG)
            return {"skipped": False, "problems": ["On desktop (1280px) no navbar is visible."], "pass": False,
                    "viewports": {"desktop": {"screenshot": str(shots / "desktop.png")}}}
        res = loop.run_loop("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"}, "donor": {},
                            "facts": []}, lambda m: None, self.verify_with(browser_once_bad), "navbar", rounds=4,
                            rounds_dir=self.tmp / "rounds")
        self.assertEqual(seen, [False, True, False])     # round 2 refused with images, retried without
        self.assertTrue(res["loop"]["passed"])
        self.assertNotIn("repair_error", res)


class ParallelTest(Base):
    def test_first_attempt_to_pass_wins_and_its_files_are_kept(self):
        rec = Recorder(answer(NAV_OK))
        fake_llm.install(("fake", rec))
        base_verify = self.verify_with(browser_ok)

        def verify(out, shots):        # only attempt 2 can pass
            v = base_verify(out, shots)
            if "try-2" not in str(out):
                v = {**v, "pass": False, "failures": [{"key": "browser", "label": "b", "value": "v", "missing": [], "hint": ""}]}
            return v
        res = loop.run_parallel("Add the navbar", HOST, DONOR, self.project, {"source": {"framework": "vite"},
                                "donor": {}, "facts": []}, lambda m: None, verify, "navbar", n=3, rounds=2)
        self.assertEqual(res["parallel"]["winner"], 2)
        self.assertEqual(res["parallel"]["chosen_by"], "first to pass")
        self.assertIn("Navbar", (self.project / "src/App.jsx").read_text())
        self.assertTrue((self.project / "src/components/Navbar.jsx").exists())
        self.assertEqual(res["api_calls"], sum(1 for _ in rec.requests))     # every attempt's tokens are counted
        self.assertNotIn("error", res)

    def test_winner_install_is_moved_not_linked(self):
        win = self.tmp / "attempts" / "try-1" / "project"
        shutil.copytree(HOST, win)
        (win / "node_modules" / "react").mkdir(parents=True)
        (win / "node_modules" / "react" / "package.json").write_text('{"version": "18.2.0"}')
        loop._replace_tree(self.project, win)
        nm = self.project / "node_modules"
        self.assertTrue(nm.is_dir() and not nm.is_symlink())
        self.assertTrue((nm / "react" / "package.json").is_file())


class PipelineWiringTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old = (paths.HOME, paths.EXAMPLES, paths.OUTPUT, paths.DB)
        paths.HOME, paths.EXAMPLES, paths.OUTPUT = self.tmp, self.tmp / "examples", self.tmp / "output"
        paths.DB = paths.OUTPUT / "runs.db"
        os.environ["FUSIONEDGES_LOOP_ROUNDS"] = "2"

    def tearDown(self):
        paths.HOME, paths.EXAMPLES, paths.OUTPUT, paths.DB = self._old
        llm.CUSTOM.clear()
        for k in ("FUSIONEDGES_PROVIDERS", "FUSIONEDGES_LOOP_ROUNDS"):
            os.environ.pop(k, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_loop_edit_mode_runs_through_the_pipeline(self):
        from fusionedges.pipeline import run
        calls = []

        def spy(system, messages, tools, max_tokens):
            calls.append(messages)
            return fake_llm.smart(system, messages, tools, max_tokens)
        fake_llm.install(("fake", spy))
        rec = run({"mode": "prompt", "edit": "loop", "source": str(FIX / "next_host"), "donor": str(DONOR),
                   "add_component": True, "component": "navbar", "prompt": default_prompt(False, False, "navbar"),
                   "build": False, "browser": False}, lambda m: None)
        lp = rec["feedback_loop"]["loop"]
        self.assertEqual(lp["rounds_used"], 2)
        self.assertFalse(lp["passed"])                        # no build and no browser: never a pass
        self.assertIn("router", lp["rounds"][0]["failures"])  # the naive answer leaves react-router in a Next app
        self.assertIn("No foreign router code left", calls[1][0]["text"])
        self.assertEqual(rec["status"], "done")


class ImagePayloadTest(unittest.TestCase):
    def test_openai_compatible_request_carries_screenshots(self):
        tmp = Path(tempfile.mkdtemp())
        shot = tmp / "desktop.png"
        shot.write_bytes(PNG)
        sent = {}
        old = llm._post
        llm._post = lambda url, headers, payload, timeout=180: sent.update(payload) or {
            "choices": [{"message": {"content": "ok"}}], "usage": {}}
        try:
            llm._openai(llm.SPECS["gemini"], "m", "k", "sys", [{"role": "user", "text": "look", "images": [str(shot)]}], [], 100)
        finally:
            llm._post = old
            shutil.rmtree(tmp, ignore_errors=True)
        content = sent["messages"][1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "look"})
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_plain_text_request_is_unchanged(self):
        sent = {}
        old = llm._post
        llm._post = lambda url, headers, payload, timeout=180: sent.update(payload) or {
            "choices": [{"message": {"content": "ok"}}], "usage": {}}
        try:
            llm._openai(llm.SPECS["gemini"], "m", "k", "sys", [{"role": "user", "text": "hi"}], [], 100)
        finally:
            llm._post = old
        self.assertEqual(sent["messages"][1], {"role": "user", "content": "hi"})


class McpServerTest(unittest.TestCase):
    def roundtrip(self, *msgs):
        out = io.StringIO()
        mcp_server.serve(io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out)
        return [json.loads(l) for l in out.getvalue().splitlines()]

    def test_initialize_list_and_missing_snapshot(self):
        r = self.roundtrip({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                           {"jsonrpc": "2.0", "method": "notifications/initialized"},
                           {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                           {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                            "params": {"name": "check_integration", "arguments": {"project_path": "/nope/x"}}},
                           {"jsonrpc": "2.0", "id": 4, "method": "nope"})
        self.assertEqual([m["id"] for m in r], [1, 2, 3, 4])      # the notification gets no answer
        self.assertEqual(r[0]["result"]["serverInfo"]["name"], "fusionedges-checker")
        self.assertEqual({t["name"] for t in r[1]["result"]["tools"]}, {"snapshot_host", "check_integration"})
        self.assertTrue(r[2]["result"]["isError"])
        self.assertIn("snapshot_host", r[2]["result"]["content"][0]["text"])
        self.assertEqual(r[3]["error"]["code"], -32601)

    def test_snapshot_then_check_without_a_browser(self):
        tmp = Path(tempfile.mkdtemp())
        home = os.environ.get("HOME")
        os.environ["HOME"] = str(tmp)
        proj = tmp / "site"
        shutil.copytree(HOST, proj)
        from fusionedges import browser, checker as ch, verify
        saved = (browser.available, verify.run_build, ch.run_build)
        browser.available = lambda: (False, "no browser in tests")
        verify.run_build = fake_build
        try:
            s = mcp_server.snapshot_host(str(proj), "navbar")
            self.assertFalse(s["isError"])
            (proj / "src/components/Navbar.jsx").write_text(NAV_WITH_ICONS)
            (proj / "src/App.jsx").write_text(APP)
            orig = ch.verify

            def verify_fake_build(*a, **k):
                k["build_fn"] = fake_build
                return orig(*a, **k)
            ch.verify = verify_fake_build
            try:
                r = mcp_server.check_integration(str(proj), donor_path=str(DONOR))
            finally:
                ch.verify = orig
            text = r["content"][0]["text"]
            self.assertIn("react-icons", text)
            self.assertIn('"pass": false', text)
        finally:
            browser.available, verify.run_build, ch.run_build = saved
            os.environ["HOME"] = home or ""
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class ExperimentRunnerTest(unittest.TestCase):
    """Study 2's first launch crashed after each worker's first task: the runner paired the new arms in a table
    that only accepts report runs. The runner must get through several tasks with all three arms."""
    def test_runner_survives_loop_and_parallel_arms(self):
        from unittest import mock
        from fusionedges import experiment
        tmp = Path(tempfile.mkdtemp())
        old = (paths.HOME, paths.OUTPUT)
        paths.HOME, paths.OUTPUT = tmp, tmp / "output"
        n = {"i": 0}

        def fake_run(params, log=None, run_id=None):
            n["i"] += 1
            return {"id": f"{run_id}-{n['i']}", "mode": params["mode"], "checks": {"outcome": "failed", "score": "0/1"},
                    "agent": {}, "models": []}
        spec = {"name": "t-runner", "conditions": ["prompt", "loop", "parallel"], "repeats": 1,
                "tasks": [{"source": "s1", "donor": "d1"}, {"source": "s2", "donor": "d2"}]}
        try:
            with mock.patch.object(experiment, "run", fake_run), mock.patch.object(experiment.time, "sleep", lambda s: None):
                experiment.run_experiment(spec, log=lambda m: None)
            prog = json.loads((tmp / "experiments/progress/t-runner.json").read_text())
            self.assertEqual(len([k for k in prog if not k.startswith("pair|")]), 6)
        finally:
            paths.HOME, paths.OUTPUT = old
            shutil.rmtree(tmp, ignore_errors=True)


class BlockParserTest(unittest.TestCase):
    """gemini-3.5-flash-lite often skips <<<END>>>; the strict parser silently dropped those files (Study 2, 9 Nov:
    54 of 73 files parsed in the failed loop runs; 41 of Study 1's 60 agent-alone runs lost at least one file)."""
    def parse(self, text):
        from fusionedges.agents import _BLOCK
        return [(m.group(1), m.group(2)) for m in _BLOCK.finditer(text)]

    def test_closed_block(self):
        self.assertEqual(self.parse("<<<FILE a.js>>>\nA\n<<<END>>>\n<<<DONE>>>"), [("a.js", "A")])

    def test_missing_end_before_done_or_next_block(self):
        self.assertEqual(self.parse("<<<FILE a.js>>>\nA\n<<<DONE>>>\nsummary"), [("a.js", "A")])
        self.assertEqual(self.parse("<<<FILE a.js>>>\nA\n<<<FILE b.js>>>\nB\n<<<END>>>\n<<<DONE>>>"),
                         [("a.js", "A"), ("b.js", "B")])
        self.assertEqual(self.parse("<<<FILE a.js>>>\nA\n<<<DELETE c.js>>>\n<<<DONE>>>"), [("a.js", "A")])

    def test_truncated_block_is_still_rejected(self):
        self.assertEqual(self.parse("<<<FILE a.js>>>\nexport default function Na"), [])

    def test_loop_applies_files_without_end_marker(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            proj = tmp / "run" / "project"
            shutil.copytree(HOST, proj)
            no_end = answer(NAV_OK).replace("<<<END>>>\n", "")
            fake_llm.install(("fake", Recorder(no_end)))
            res = loop.run_loop("Add the navbar", HOST, DONOR, proj, {"source": {"framework": "vite"}, "donor": {},
                                "facts": []}, lambda m: None,
                                lambda out, shots: checker.verify(out, HOST, "navbar", "vite", donor=DONOR,
                                                                  build_fn=fake_build, browser_fn=browser_ok), "navbar", rounds=2)
            self.assertTrue(res["loop"]["passed"], res["loop"])
            self.assertEqual(sorted(res["files_written"]), ["src/App.jsx", "src/components/Navbar.jsx"])
        finally:
            llm.CUSTOM.clear()
            os.environ.pop("FUSIONEDGES_PROVIDERS", None)
            shutil.rmtree(tmp, ignore_errors=True)


class NodeBuiltinDeps(unittest.TestCase):
    def test_node_builtins_are_not_missing_deps(self):
        import re
        from fusionedges import checks
        code = "import path from 'path'\nimport { readFileSync } from 'node:fs'\nimport fs from 'fs/promises'\nimport x from 'lodash'\n"
        found = {checks._pkg_name(m.group(1) or m.group(2)) for m in checks._IMPORT_PKG.finditer(code)}
        missing = sorted(found - {"react"} - checks.BUILTIN_PKGS - {"@"})
        missing = [m for m in missing if not m.startswith(("@/", "~/", "node:"))]
        assert missing == ["lodash"]
        assert {"path", "fs", "url", "crypto"} <= checks.NODE_BUILTINS


class SingleCountsRenderSites(unittest.TestCase):
    def _site(self, home):
        import tempfile
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        (d / "src/Component").mkdir(parents=True)
        (d / "package.json").write_text('{"dependencies":{"react":"18"}}')
        (d / "src/App.jsx").write_text("import Navbar from './Component/Navbar'\nimport Home from './Component/Home'\n"
                                        "export default function App(){return <><Navbar /><Home/></>}\n")
        (d / "src/Component/Navbar.jsx").write_text("export default function Navbar(){return <nav>x</nav>}\n")
        (d / "src/Component/Home.jsx").write_text(home)
        return d

    def test_root_and_page_both_render_navbar(self):
        from fusionedges import checks
        site = self._site("import Navbar from './Navbar'\nexport default function Home(){return <div><Navbar /></div>}\n")
        single = checks.component_checks(site, site, "navbar", {"ok": True}, "react-vite")["checks"]["single"]
        self.assertIs(single["pass"], False)
        self.assertIn("src/Component/Home.jsx", single["missing"][0])

    def test_section_header_in_page_is_not_a_second_navbar(self):
        from fusionedges import checks
        site = self._site("import SectionHeader from './SectionHeader'\nexport default function Home(){return <SectionHeader/>}\n")
        (site / "src/Component/SectionHeader.jsx").write_text("export default function SectionHeader(){return <h2/>}\n")
        single = checks.component_checks(site, site, "navbar", {"ok": True}, "react-vite")["checks"]["single"]
        self.assertIs(single["pass"], True)


class KeptHostContent(unittest.TestCase):
    def test_gutted_page_fails_and_navbar_rewrite_does_not(self):
        import shutil, tempfile
        from pathlib import Path
        from fusionedges import checks
        src = Path(tempfile.mkdtemp()); (src / "src").mkdir()
        (src / "package.json").write_text('{"dependencies":{"react":"18"}}')
        page = "export default function Home(){\n" + "".join(f"  const a{i} = {i};\n" for i in range(40)) + "  return <div/>\n}\n"
        (src / "src/Home.jsx").write_text(page)
        (src / "src/Navbar.jsx").write_text(page.replace("Home", "Navbar"))
        out = Path(tempfile.mkdtemp()) / "o"; shutil.copytree(src, out)
        (out / "src/Navbar.jsx").write_text("export default function Navbar(){return <nav/>}\n")   # own component: allowed
        self.assertIs(checks.component_checks(src, out, "navbar", {"ok": True}, "")["checks"]["kept"]["pass"], True)
        (out / "src/Home.jsx").write_text("export default function Home(){return <h1>Home Page</h1>}\n")
        kept = checks.component_checks(src, out, "navbar", {"ok": True}, "")["checks"]["kept"]
        self.assertIs(kept["pass"], False)
        self.assertIn("src/Home.jsx", kept["missing"][0])

    def test_output_label_is_stripped_from_file_paths(self):
        from fusionedges import agents
        m = agents._BLOCK.search("<<<FILE output:src/App.jsx>>>\nx\n<<<END>>>")
        import re
        self.assertEqual(re.sub(r"^(?:output|source):", "", m.group(1)), "src/App.jsx")


class KeptHostCss(unittest.TestCase):
    def test_removed_keyframes_and_classes_still_used_fail(self):
        import shutil, tempfile
        from pathlib import Path
        from fusionedges import checks
        src = Path(tempfile.mkdtemp()); (src / "src").mkdir()
        (src / "package.json").write_text('{"dependencies":{"react":"18"}}')
        (src / "src/index.css").write_text("@keyframes fadeIn{from{opacity:0}to{opacity:1}}\n.chip{color:red}\n.unused{color:blue}\n.dark{x:1}\n")
        (src / "src/Home.jsx").write_text('export default function H(){return <div className="animate-[fadeIn_1s] chip dark:bg-black"><button/></div>}\n')
        out = Path(tempfile.mkdtemp()) / "o"; shutil.copytree(src, out)
        (out / "src/index.css").write_text("body{margin:0}\n")
        kept = checks.component_checks(src, out, "navbar", {"ok": True}, "")["checks"]["kept"]
        self.assertIs(kept["pass"], False)
        joined = " ".join(kept["missing"])
        self.assertIn("'fadeIn'", joined); self.assertIn("'chip'", joined)
        self.assertNotIn("'unused'", joined); self.assertNotIn("'dark'", joined)   # dark:bg-black is a variant, not the class
