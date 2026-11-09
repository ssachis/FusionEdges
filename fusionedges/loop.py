"""Feedback loop: the agent integrates, the checker grades, the agent is told exactly what failed, repeat.

    run_loop      one agent, up to `rounds` rounds (FUSIONEDGES_LOOP_ROUNDS, default 6)
    run_parallel  `n` agents at once (FUSIONEDGES_PARALLEL, default 3), each up to `rounds` rounds
                  (FUSIONEDGES_PARALLEL_ROUNDS, default 2), each in its own copy of the project. The first attempt
                  that passes every check wins and the others stop after their current round; if none passes, the
                  attempt with the fewest failing checks is kept.

Round 1 is built exactly like the agent-alone arm's first request (agents.oneshot_first_message). Every later round
is a fresh, small request: the failing checks with how to fix them, the build output when it fails, the files written
so far, package.json, and (FUSIONEDGES_LOOP_IMAGES=1, default) the desktop and phone screenshots of the current
result when the browser check fails. The loop stops at the first pass: no tokens are spent on a result that works.
"""
from __future__ import annotations

import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agents import Workspace, apply_blocks, oneshot_first_message
from .checker import feedback_text
from .llm import LLMError, Session
from .prompts import ONESHOT_SYSTEM
from .scanner import read


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


def settings() -> dict:
    return {"loop_rounds": _env_int("FUSIONEDGES_LOOP_ROUNDS", 6),
            "parallel": _env_int("FUSIONEDGES_PARALLEL", 3),
            "parallel_rounds": _env_int("FUSIONEDGES_PARALLEL_ROUNDS", 2),
            "images": os.environ.get("FUSIONEDGES_LOOP_IMAGES", "1") != "0"}


def _ask(s: Session, msgs: list, log) -> str:
    """One answer; asks it to continue when it was cut off before <<<DONE>>> (same as the one-shot editor)."""
    text = ""
    for _ in range(4):
        msg = s.chat(ONESHOT_SYSTEM, msgs, None, max_tokens=16000)
        text += msg.get("text", "")
        if "<<<DONE>>>" in text or not msg.get("text"):
            break
        msgs = msgs + [{"role": "assistant", "text": msg.get("text", "")},
                       {"role": "user", "text": "Continue exactly where you stopped (finish the current file block), "
                                                "then end with <<<DONE>>>."}]
        log("[loop] answer was cut off; asking it to continue")
    return text


def run_loop(task: str, source: Path, donor: Path, output: Path, scan: dict, log, verify, component: str = "",
             started_from: str = "source", rounds: int = 6, budget_chars: int | None = None, images: bool = True,
             stop: threading.Event | None = None, label: str = "loop", rounds_dir: Path | None = None,
             report: dict | None = None) -> dict:
    """`verify(output, shots_dir)` -> checker.verify(...) result. Returns the usual agent totals plus "loop"."""
    output = Path(output)
    s = Session(label, log)
    ws = Workspace({"source": source, "donor": donor, "output": output}, writable="output", build_enabled=False)
    first, context_info = oneshot_first_message(task, source, donor, scan, log, report=report, component=component,
                                                started_from=started_from, budget_chars=budget_chars)
    messages = [{"role": "user", "text": first}]
    applied = {"written": [], "deleted": [], "copied": [], "errors": []}
    rounds_log, history = [], []
    passed, stopped_by_other, run_error, summary, last = False, False, "", "", None
    builds = build_failures = no_files = 0

    def current_files(room=14000):
        files = []
        for p in sorted(set(applied["written"])):
            body = read(output / p)[:min(8000, max(room, 0))]
            if body:
                files.append(f"===== output:{p} =====\n{body}")
                room -= len(body)
        return files

    r = 0
    while r < rounds:
        r += 1
        if stop is not None and stop.is_set():
            stopped_by_other = True
            log(f"[{label}] another attempt already passed; stopping")
            r -= 1
            break
        try:
            try:
                text = _ask(s, messages, log)
            except LLMError as e:
                from .experiment import QUOTA
                if not messages[-1].get("images") or QUOTA.search(str(e)):
                    raise
                # a provider/model that refuses images must not end the loop: same request, text only
                log(f"[{label}] the request with screenshots failed ({str(e)[:120]}); retrying without them")
                messages = [{k: v for k, v in m.items() if k != "images"} for m in messages]
                images = False
                text = _ask(s, messages, log)
        except LLMError as e:
            run_error = str(e)
            log(f"[{label}] round {r} could not be completed: {run_error[:200]}")
            r -= 1
            if not (applied["written"] or applied["copied"] or applied["deleted"]):
                raise
            break
        got = apply_blocks(text, ws)
        try:
            with open(output.parent / f"answers-{label}.txt", "a", encoding="utf-8") as fh:
                fh.write(f"\n\n===== round {r} ({len(text):,} chars) =====\n{text}")
        except OSError:
            pass
        for k in applied:
            applied[k] += got[k]
        if "<<<DONE>>>" in text:
            summary = text.split("<<<DONE>>>", 1)[1].strip() or summary
        if not (got["written"] or got["copied"] or got["deleted"]):
            no_files += 1
            log(f"[{label}] round {r}: no <<<FILE>>> blocks in the answer")
            rounds_log.append({"round": r, "pass": False, "failures": ["no-files"], "files": []})
            if no_files >= 2:
                break
            messages = [{"role": "user", "text": (
                (messages[0]["text"] if r == 1 else "TASK:\n" + task + "\n\n" + (feedback_text(last, component) if last else ""))
                + "\n\nYou did not output any <<<FILE ...>>> blocks. Output the files now in the required format, then <<<DONE>>>.")}]
            continue
        v = verify(output, (Path(rounds_dir) / f"round-{r}") if rounds_dir else None)
        last = v
        if not v["build"].get("skipped"):
            builds += 1
            build_failures += v["build"].get("ok") is False
        keys = [f["key"] for f in v["failures"]]
        rounds_log.append({"round": r, "pass": v["pass"], "failures": keys, "files": got["written"],
                           "build_ok": v["build"].get("ok")})
        log(f"[{label}] round {r}/{rounds}: " + ("PASSES every check" if v["pass"] else "failing: " + ", ".join(keys)))
        if v["pass"]:
            passed = True
            if stop is not None:
                stop.set()
            break
        if r >= rounds:
            break
        history.append(f"round {r}: failing " + ", ".join(f"{f['key']} ({f['value'][:60]})" for f in v["failures"]))
        need_donor = any(k in ("donor_code", "mounted", "changed") for k in keys)
        text = (f"Round {r + 1} of {rounds}. You are adding the {component or 'requested component'} to the OUTPUT "
                f"project (a copy of the {started_from}). An automatic checker built it, opened it in a real browser at "
                f"1280px and 390px, and ran the acceptance checks.\n\nTASK:\n{task}\n\n" + feedback_text(v, component)
                + ("\n\nEARLIER ROUNDS:\n" + "\n".join(history[:-1]) if len(history) > 1 else "")
                + "\n\nCURRENT FILES YOU WROTE:\n" + ("\n\n".join(current_files()) or "(none)")
                + "\n\nOUTPUT package.json:\n" + read(output / "package.json")[:1500]
                + ("\n\nTHE DONOR AND HOST FILES FROM ROUND 1 (for reference):\n" + first[:12000] if need_donor else "")
                + "\n\nFix every failing check without breaking what already works. Output only the files that change, "
                  "in the same <<<FILE ...>>> format, then <<<DONE>>>.")
        shots = v["screenshots"] if images and "browser" in keys and v["build"].get("ok") else []
        if shots:
            log(f"[{label}] sending the failures and {len(shots)} screenshot(s) back")
        messages = [{"role": "user", "text": text, **({"images": shots} if shots else {})}]
    t = s.totals()
    t.update({"summary": summary[:3000], "attempts": r, "builds": builds, "build_failures": build_failures,
              "retries": max(0, builds - 1), "files_written": sorted(set(applied["written"])),
              "files_deleted": applied["deleted"], "files_copied": applied["copied"],
              "apply_errors": applied["errors"], "tool_calls": 0, "context": context_info,
              "loop": {"label": label, "max_rounds": rounds, "rounds_used": r, "passed": passed,
                       "stopped_by_other": stopped_by_other, "rounds": rounds_log,
                       "last_failures": [f["key"] for f in (last or {}).get("failures", [])] if last else ["not-checked"],
                       "last_build_ok": (last or {}).get("build", {}).get("ok") if last else None}})
    if run_error:
        t["error" if not applied["written"] else "repair_error"] = run_error[:600]
    return t


def _score(res: dict) -> tuple:
    """Higher is better: passed, then built, then fewer failing checks."""
    lp = res.get("loop") or {}
    return (bool(lp.get("passed")), lp.get("last_build_ok") is True, -len(lp.get("last_failures") or ["x"] * 99))


def _keep_linked_modules(folder, names):
    """copytree ignore: skip a real node_modules (each attempt installs its own) but keep a linked one (warm cache)."""
    return [n for n in names if n == "node_modules" and not (Path(folder) / n).is_symlink()]


def _replace_tree(dst: Path, src: Path):
    """dst becomes a copy of src (dst's .git kept, so the run's diff is still against the original host). The winner's
    node_modules is moved, not linked: a link would escape .gitignore's node_modules/ rule and enter the diff."""
    for p in list(dst.iterdir()):
        if p.name == ".git":
            continue
        if p.is_symlink() or p.is_file():
            p.unlink()
        else:
            shutil.rmtree(p)
    shutil.copytree(src, dst, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "node_modules"))
    nm = src / "node_modules"
    if nm.is_symlink() or nm.is_dir():
        shutil.move(str(nm), str(dst / "node_modules"))


def run_parallel(task: str, source: Path, donor: Path, project: Path, scan: dict, log, verify, component: str = "",
                 started_from: str = "source", n: int = 3, rounds: int = 2, budget_chars: int | None = None,
                 images: bool = True, report: dict | None = None) -> dict:
    """n loops at once in copies of `project`; the winner's files end up in `project`."""
    project = Path(project)
    root = project.parent / "attempts"
    stop = threading.Event()
    order, lock = [], threading.Lock()
    dirs = []
    for k in range(1, n + 1):
        d = root / f"try-{k}" / "project"
        if d.exists():
            shutil.rmtree(d.parent)
        shutil.copytree(project, d, symlinks=True, ignore=_keep_linked_modules)
        dirs.append(d)

    def one(k):
        time.sleep(2 * (k - 1))      # stagger the first requests a little
        lg = lambda m: log(f"[try {k}] {m}")  # noqa: E731
        try:
            res = run_loop(task, source, donor, dirs[k - 1], scan, lg, verify, component, started_from, rounds,
                           budget_chars, images, stop=stop, label=f"try{k}", rounds_dir=dirs[k - 1].parent / "rounds",
                           report=report)
        except Exception as e:      # noqa: BLE001 - one failed attempt must not stop the others
            lg(f"stopped: {e}")
            return {"error": str(e)[:600], "loop": {"passed": False, "last_failures": ["error"], "rounds_used": 0}}
        if (res.get("loop") or {}).get("passed"):
            with lock:
                order.append(k)
        return res

    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(one, range(1, n + 1)))
    if order:
        win, how = order[0], "first to pass"
    else:
        tried = [k for k in range(1, n + 1) if (results[k - 1].get("loop") or {}).get("rounds_used")]
        win = max(tried, key=lambda k: _score(results[k - 1])) if tried else None
        how = "fewest failing checks (none passed)" if win else "none"
    if win:
        _replace_tree(project, dirs[win - 1])
        log(f"[parallel] keeping attempt {win} ({how})")
    tot = {"api_calls": 0, "input_tokens": 0, "output_tokens": 0, "est_cost_usd": 0.0, "ai_seconds": 0.0}
    models, fallbacks = set(), []
    for res in results:
        for key in tot:
            tot[key] += res.get(key) or 0
        models |= set(res.get("models") or [])
        fallbacks += res.get("fallbacks") or []
    chosen = results[win - 1] if win else {}
    out = {**tot, "est_cost_usd": round(tot["est_cost_usd"], 5), "models": sorted(models), "fallbacks": fallbacks,
           "summary": chosen.get("summary", ""), "attempts": sum((r_.get("loop") or {}).get("rounds_used") or 0 for r_ in results),
           "builds": sum(r_.get("builds") or 0 for r_ in results),
           "build_failures": sum(r_.get("build_failures") or 0 for r_ in results),
           "retries": sum(r_.get("retries") or 0 for r_ in results),
           "files_written": chosen.get("files_written", []), "files_deleted": chosen.get("files_deleted", []),
           "files_copied": chosen.get("files_copied", []), "apply_errors": chosen.get("apply_errors", []),
           "tool_calls": 0, "context": chosen.get("context") or next((r_.get("context") for r_ in results if r_.get("context")), {}),
           "loop": chosen.get("loop"),
           "parallel": {"n": n, "rounds_each": rounds, "winner": win, "chosen_by": how,
                        "tries": [{"try": k, "passed": bool((r_.get("loop") or {}).get("passed")),
                                   "rounds_used": (r_.get("loop") or {}).get("rounds_used"),
                                   "stopped_by_other": bool((r_.get("loop") or {}).get("stopped_by_other")),
                                   "last_failures": (r_.get("loop") or {}).get("last_failures"),
                                   "tokens": (r_.get("input_tokens") or 0) + (r_.get("output_tokens") or 0),
                                   "error": r_.get("error") or r_.get("repair_error") or ""}
                                  for k, r_ in enumerate(results, 1)]}}
    errors = [r_.get("error") or r_.get("repair_error") for r_ in results if r_.get("error") or r_.get("repair_error")]
    if not win:
        out["error"] = errors[0] if errors else "no attempt produced any files"
    elif not order and errors:
        from .experiment import QUOTA
        quota = [e for e in errors if QUOTA.search(e)]
        if quota:       # no attempt passed and one was cut short by the quota: redo the whole run later
            out["error"] = quota[0]
    return out


def run_for_pipeline(edit: str, task: str, source: Path, donor: Path, project: Path, scan: dict, log, verify,
                     component: str, started_from: str, budget_chars: int | None) -> dict:
    cfg = settings()
    if edit == "parallel":
        log(f"[parallel] {cfg['parallel']} agents at once, up to {cfg['parallel_rounds']} rounds each; the first to "
            f"pass every check wins")
        return run_parallel(task, source, donor, project, scan, log, verify, component, started_from,
                            cfg["parallel"], cfg["parallel_rounds"], budget_chars, cfg["images"])
    log(f"[loop] one agent, up to {cfg['loop_rounds']} rounds; it stops at the first round that passes every check")
    return run_loop(task, source, donor, project, scan, log, verify, component, started_from, cfg["loop_rounds"],
                    budget_chars, cfg["images"], rounds_dir=project.parent / "rounds")
