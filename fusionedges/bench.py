"""NavTransfer-Bench: transfer a navbar from a Next.js donor into an existing React site, scored the same way for any agent.

    python -m fusionedges.bench list   [--split dev|test]
    python -m fusionedges.bench prepare TASK_ID WORKDIR          # host copy (git baseline) + donor + TASK.md
    python -m fusionedges.bench score   TASK_ID WORKDIR [--json]   # build, browser at 1280 px and 390 px, every check
    python -m fusionedges.bench run --agent "CMD" --split test --out runs/my-agent [--repeats 2]
    python -m fusionedges.bench run --agent fusionedges:loop ...   # the FusionEdges baselines: prompt, loop, loop-fresh
    python -m fusionedges.bench summary runs/my-agent

An external agent is any shell command. It runs inside WORKDIR/host with these environment variables:
    FE_TASK_ID, FE_TASK_DIR (WORKDIR), FE_HOST_DIR (edit this), FE_DONOR_DIR (read only), FE_PROMPT_FILE (TASK.md)
It may write FE_TASK_DIR/usage.json = {"tokens": int, "requests": int} so cost is reported with the score.

A task passes when the edited host builds, every applicable check passes, and the browser check passes at both widths
(the `strict_success` definition of FusionEdges Studies 1-3). Scorer version = checks.CHECKS_VERSION + browser probe v11.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "bench" / "tasks.jsonl"
SCORER_VERSION = "checks-v{checks}+browser-v11"
COMPONENT = "navbar"


def load_tasks(path: Path = TASKS, split: str | None = None) -> list:
    rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    return [t for t in rows if split in (None, "all") or t["split"] == split]


def get_task(task_id: str, path: Path = TASKS) -> dict:
    for t in load_tasks(path):
        if t["id"] == task_id:
            return t
    raise SystemExit(f"No task '{task_id}' in {path}")


def _repos(task: dict, log=lambda m: None):
    from .repos import fetch
    return fetch(task["host"], log), fetch(task["donor"], log)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def task_markdown(task: dict) -> str:
    return (f"# Task {task['id']}\n\nThe site to edit is in `host/` (a React app, built with {task['host_build']}). "
            f"The donor Next.js app is in `donor/` (read only).\n\n{task['prompt']}\n")


def prepare(task: dict, workdir: Path, log=print) -> dict:
    """WORKDIR/host = the host at its pinned commit with a git baseline commit; WORKDIR/donor = the donor (reference)."""
    from .pipeline import COPY_IGNORE, _git_commit
    from .diffs import BASELINE_MSG
    workdir = Path(workdir)
    if (workdir / "host").exists():
        raise SystemExit(f"{workdir}/host already exists: use a fresh folder for every attempt")
    host, donor = _repos(task, log)
    if task.get("donor_file_sha256"):
        got = _sha(donor.path / task["donor_component_file"])
        if got != task["donor_file_sha256"]:
            raise SystemExit(f"Donor file changed since the task was frozen ({got[:12]} != {task['donor_file_sha256'][:12]})")
    workdir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(host.path, workdir / "host", ignore=COPY_IGNORE, symlinks=False)
    _git_commit(workdir / "host", f"{BASELINE_MSG}: {task['id']} host at {host.commit[:12]}", log)
    shutil.copytree(donor.path, workdir / "donor", ignore=COPY_IGNORE, symlinks=False)
    (workdir / "TASK.md").write_text(task_markdown(task))
    (workdir / "task.json").write_text(json.dumps(task, indent=1))
    return {"host": str(workdir / "host"), "donor": str(workdir / "donor"), "host_commit": host.commit,
            "donor_commit": donor.commit}


def score(task: dict, project: Path, log=print, shots: Path | None = None) -> dict:
    """Score an edited host folder. Deterministic, no AI calls."""
    from . import browser, checker
    from .checks import CHECKS_VERSION
    from .pipeline import scan_for
    project = Path(project)
    host, donor = _repos(task, log=lambda m: None)
    sc = scan_for(host.path, donor.path, False, COMPONENT)
    base = browser.baseline(host.public(), COMPONENT, log)
    v = checker.verify(project, host.path, COMPONENT, sc["source"]["framework"], donor=donor.path, facts=sc["facts"],
                       base=base, contract=task.get("acceptance"), shots=shots)
    checks = {k: c.get("pass") for k, c in ((v.get("checks") or {}).get("checks") or {}).items()}
    return {"task": task["id"], "pass": bool(v["pass"]), "scorer": SCORER_VERSION.format(checks=CHECKS_VERSION),
            "build_ok": (v.get("build") or {}).get("ok"), "browser_pass": (v.get("browser") or {}).get("pass"),
            "checks": checks, "failures": [{"key": f["key"], "value": f["value"]} for f in v["failures"]],
            "browser_problems": (v.get("browser") or {}).get("problems") or []}


def _builtin(arm: str, task: dict, log) -> tuple[Path, dict]:
    """Run a FusionEdges arm (prompt, loop, loop-fresh) the way the studies did; return its project and usage."""
    from .experiment import CONDITIONS
    from .pipeline import run
    mode, edit = CONDITIONS[arm]
    rec = run({"mode": mode, "edit": edit, "source": task["host"], "donor": task["donor"], "add_component": True,
               "component": COMPONENT, "prompt": task["prompt"], "build": True, "auto_compare": False,
               "experiment": "bench", "acceptance": task.get("acceptance")}, log=lambda m: log("    " + m))
    agent = rec.get("agent") or {}
    usage = {"tokens": agent.get("tokens") or agent.get("total_tokens"), "requests": agent.get("api_calls"),
             "run_id": rec.get("id"), "agent_error": agent.get("error")}
    return Path(rec["project"]), usage


def run_agent(agent: str, tasks: list, out: Path, repeats: int = 1, log=print, timeout: int = 3600) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    done = {(r["task"], r["repeat"]) for r in map(json.loads, results.read_text().splitlines())} if results.exists() else set()
    for rep in range(1, repeats + 1):
        for i, task in enumerate(tasks, 1):
            if (task["id"], rep) in done:
                continue
            log(f"\n=== {task['id']} · repeat {rep}/{repeats} · {i}/{len(tasks)} ===")
            t0, usage, err = time.time(), {}, None
            try:
                if agent.startswith("fusionedges:"):
                    project, usage = _builtin(agent.split(":", 1)[1], task, log)
                else:
                    wd = out / "work" / f"{task['id']}-r{rep}"
                    prepare(task, wd, log)
                    env = {**os.environ, "FE_TASK_ID": task["id"], "FE_TASK_DIR": str(wd), "FE_HOST_DIR": str(wd / "host"),
                           "FE_DONOR_DIR": str(wd / "donor"), "FE_PROMPT_FILE": str(wd / "TASK.md")}
                    p = subprocess.run(agent, shell=True, cwd=wd / "host", env=env, timeout=timeout,
                                       capture_output=True, text=True)
                    (wd / "agent.log").write_text(p.stdout[-200000:] + "\n--- stderr ---\n" + p.stderr[-100000:])
                    if p.returncode:
                        err = f"agent exited {p.returncode}"
                    if (wd / "usage.json").is_file():
                        usage = json.loads((wd / "usage.json").read_text())
                    project = wd / "host"
                s = score(task, project, log)
            except subprocess.TimeoutExpired:
                s, err = {"task": task["id"], "pass": False, "failures": [{"key": "timeout", "value": f"{timeout}s"}]}, "timeout"
            except Exception as e:      # noqa: BLE001 - one task never stops the run
                s, err = {"task": task["id"], "pass": False, "failures": [{"key": "error", "value": str(e)[:300]}]}, str(e)[:300]
            row = {**s, "repeat": rep, "split": task["split"], "agent": agent, "seconds": round(time.time() - t0, 1),
                   "usage": usage, "error": err}
            with results.open("a") as f:
                f.write(json.dumps(row) + "\n")
            log(f"    -> {'PASS' if row['pass'] else 'fail'}" + (f" ({err})" if err else ""))
    return results


def summary(results: Path) -> dict:
    rows = [json.loads(l) for l in Path(results).read_text().splitlines() if l.strip()]
    by_task = {}
    for r in rows:
        by_task.setdefault(r["task"], []).append(bool(r["pass"]))
    from math import comb
    k = min(len(v) for v in by_task.values())
    out = {"agent": rows[0]["agent"] if rows else None, "runs": len(rows), "tasks": len(by_task),
           "pass_rate": round(sum(r["pass"] for r in rows) / len(rows), 3) if rows else None,
           "tasks_solved_at_least_once": sum(any(v) for v in by_task.values()),
           f"pass@{k}": round(sum(any(v) for v in by_task.values()) / len(by_task), 3) if by_task else None,
           f"pass^{k}": round(sum(comb(sum(v), k) / comb(len(v), k) for v in by_task.values()) / len(by_task), 3) if by_task else None,
           "tokens_per_pass": None, "errors": sum(1 for r in rows if r.get("error"))}
    toks = [((r.get("usage") or {}).get("tokens") or 0) for r in rows]
    if any(toks) and out["pass_rate"]:
        out["tokens_per_pass"] = round(sum(toks) / max(1, sum(r["pass"] for r in rows)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m fusionedges.bench", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list"); ls.add_argument("--split", default="all")
    pr = sub.add_parser("prepare"); pr.add_argument("task"); pr.add_argument("workdir")
    sc = sub.add_parser("score"); sc.add_argument("task"); sc.add_argument("workdir"); sc.add_argument("--json", action="store_true")
    rn = sub.add_parser("run"); rn.add_argument("--agent", required=True); rn.add_argument("--split", default="test")
    rn.add_argument("--out", required=True); rn.add_argument("--repeats", type=int, default=1)
    rn.add_argument("--tasks", help="comma-separated task ids (default: the whole split)")
    rn.add_argument("--timeout", type=int, default=3600)
    sm = sub.add_parser("summary"); sm.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for t in load_tasks(split=a.split):
            print(f"{t['id']:40} {t['split']:5} {t['host_build']:14} {t['donor_component_file']}")
        return 0
    if a.cmd == "prepare":
        print(json.dumps(prepare(get_task(a.task), Path(a.workdir)), indent=1))
        return 0
    if a.cmd == "score":
        wd = Path(a.workdir)
        s = score(get_task(a.task), wd / "host" if (wd / "host").is_dir() else wd)
        if a.json:
            print(json.dumps(s, indent=1))
        else:
            print(("PASS" if s["pass"] else "FAIL") + f"  {s['task']}  ({s['scorer']})")
            for f in s["failures"]:
                print(f"  x {f['key']}: {f['value'][:160]}")
        return 0 if s["pass"] else 1
    if a.cmd == "run":
        tasks = load_tasks(split=a.split)
        if a.tasks:
            want = set(a.tasks.split(","))
            tasks = [t for t in tasks if t["id"] in want]
        res = run_agent(a.agent, tasks, Path(a.out), a.repeats, timeout=a.timeout)
        print(json.dumps(summary(res), indent=1))
        return 0
    if a.cmd == "summary":
        p = Path(a.out)
        print(json.dumps(summary(p / "results.jsonl" if p.is_dir() else p), indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
