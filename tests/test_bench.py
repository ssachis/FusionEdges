"""NavTransfer-Bench harness: tasks file, prepare, run with an external agent, summary (scoring itself = checker.verify)."""
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fusionedges import bench

ROOT = Path(__file__).resolve().parent.parent


def git_repo(path: Path, files: dict) -> Path:
    path.mkdir(parents=True)
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
    subprocess.run(g + ["init", "-q"], cwd=path, check=True)
    subprocess.run(g + ["add", "-A"], cwd=path, check=True)
    subprocess.run(g + ["commit", "-q", "-m", "init"], cwd=path, check=True)
    return path


class TasksFileTest(unittest.TestCase):
    def test_fifty_frozen_tasks_with_two_splits(self):
        tasks = bench.load_tasks()
        self.assertEqual(len(tasks), 50)
        self.assertEqual(sum(t["split"] == "dev" for t in tasks), 30)
        self.assertEqual(len(bench.load_tasks(split="test")), 20)
        self.assertEqual(len({t["id"] for t in tasks}), 50)
        for t in tasks:
            self.assertIn("/tree/", t["host"]); self.assertIn("/tree/", t["donor"])   # pinned to a commit
            self.assertEqual(len(t["donor_file_sha256"]), 64)
            self.assertIn("selector", t["acceptance"])

    def test_tasks_file_matches_its_checksum(self):
        text = (ROOT / "bench/tasks.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(text).hexdigest(), (ROOT / "bench/tasks.sha256").read_text().split()[0])


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        host = git_repo(self.tmp / "host-src", {"package.json": "{}", "src/Navbar.jsx": "export default () => <nav/>;\n",
                                                "node_modules/x/index.js": "junk"})
        donor = git_repo(self.tmp / "donor-src", {"package.json": "{}", "components/Navbar.tsx": "export const Navbar = 1;\n"})
        self.task = {"id": "t1", "split": "test", "host": str(host), "donor": str(donor), "host_build": "vite",
                     "host_nav_file": "src/Navbar.jsx", "donor_component_file": "components/Navbar.tsx",
                     "donor_file_sha256": hashlib.sha256((donor / "components/Navbar.tsx").read_bytes()).hexdigest(),
                     "prompt": "Transfer the donor's navbar.", "acceptance": {"selector": "nav"}}

    def test_prepare_copies_host_with_a_baseline_commit_and_the_donor(self):
        wd = self.tmp / "wd"
        bench.prepare(self.task, wd, log=lambda m: None)
        self.assertTrue((wd / "host/src/Navbar.jsx").is_file())
        self.assertFalse((wd / "host/node_modules").exists())
        log = subprocess.run(["git", "log", "--format=%s"], cwd=wd / "host", capture_output=True, text=True).stdout
        self.assertIn("FusionEdges baseline", log)
        self.assertTrue((wd / "donor/components/Navbar.tsx").is_file())
        self.assertIn("Transfer the donor's navbar.", (wd / "TASK.md").read_text())

    def test_prepare_refuses_a_changed_donor_file_and_a_reused_folder(self):
        bad = {**self.task, "donor_file_sha256": "0" * 64}
        with self.assertRaises(SystemExit):
            bench.prepare(bad, self.tmp / "wd1", log=lambda m: None)
        bench.prepare(self.task, self.tmp / "wd2", log=lambda m: None)
        with self.assertRaises(SystemExit):
            bench.prepare(self.task, self.tmp / "wd2", log=lambda m: None)

    def test_run_calls_any_agent_command_in_the_host_folder_then_scores_it(self):
        agent = ('echo "export default () => <nav>donor</nav>;" > src/Navbar.jsx && '
                 'echo "{\\"tokens\\": 1234, \\"requests\\": 2}" > "$FE_TASK_DIR/usage.json" && test -f "$FE_PROMPT_FILE"')
        seen = {}

        def fake_score(task, project, log=print, shots=None):
            seen["text"] = (Path(project) / "src/Navbar.jsx").read_text()
            return {"task": task["id"], "pass": True, "failures": []}
        with mock.patch.object(bench, "score", fake_score):
            res = bench.run_agent(agent, [self.task], self.tmp / "out", repeats=2, log=lambda m: None)
        rows = [json.loads(l) for l in res.read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertIn("donor", seen["text"])
        self.assertEqual(rows[0]["usage"]["tokens"], 1234)
        s = bench.summary(res)
        self.assertEqual((s["pass_rate"], s["pass@2"], s["pass^2"], s["tokens_per_pass"]), (1.0, 1.0, 1.0, 1234))

    def test_run_resumes_and_records_a_failing_agent_without_stopping(self):
        with mock.patch.object(bench, "score", lambda t, p, log=print, shots=None: {"task": t["id"], "pass": False, "failures": []}):
            bench.run_agent("exit 3", [self.task], self.tmp / "out", log=lambda m: None)
            res = bench.run_agent("exit 3", [self.task], self.tmp / "out", log=lambda m: None)   # nothing new
        rows = [json.loads(l) for l in res.read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["error"], "agent exited 3")


if __name__ == "__main__":
    unittest.main()
