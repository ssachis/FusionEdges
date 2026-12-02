# NavTransfer-Bench (v0.1, draft)

Can a coding agent move a navbar from one web app into another one built with a different framework, without breaking
the host site? 50 real tasks: a **Next.js donor** navbar goes into an existing **React host** (Vite or Create React
App), each pinned to exact GitHub commits.

| Split | Tasks | Origin |
| --- | --- | --- |
| dev | 30 | FusionEdges Studies 1-2 (methods were designed while looking at these) |
| test | 20 | FusionEdges Study 3: repos pushed after 2026-11-06, chosen by a recorded rule (`experiments/study3_make_tasks.py`) |

## Run your agent

```bash
python -m fusionedges.bench list --split test
python -m fusionedges.bench run --agent "my-agent --prompt-file \$FE_PROMPT_FILE" --split test --out runs/my-agent --repeats 2
python -m fusionedges.bench summary runs/my-agent
```

Your command runs inside the prepared host folder with `FE_TASK_ID`, `FE_TASK_DIR`, `FE_HOST_DIR` (edit this),
`FE_DONOR_DIR` (read only) and `FE_PROMPT_FILE` (the task text). Optionally write `$FE_TASK_DIR/usage.json` with
`{"tokens": ..., "requests": ...}` so cost is reported. To score a folder by hand: `prepare TASK WORKDIR`, edit
`WORKDIR/host`, then `score TASK WORKDIR`.

## Score

Pass = the host builds, every applicable check passes (the donor's component is used, mounted once, the rest of the
site kept, dependencies and assets present...) and the browser check passes at 1280 px and 390 px (navbar visible and
styled, host headings intact, no new errors). How far that matches human judgment: [SCORER.md](SCORER.md).
Report pass rate, pass@k and pass^k, tokens per pass, **and the number of attempts or rounds used**.

## Files

- `tasks.jsonl`, `tasks.sha256`: the tasks (`make_tasks.py` rebuilds them from the frozen study specs)
- `labels/labels.jsonl`: 260 quality labels for 240 results (blinded AI review + human ratings; `make_labels.py`)
- `SCORER.md`: scorer accuracy and blind spots
- `run-task-check.command`: checks every task still downloads and builds (do-nothing agent, 0% expected)

Repos are referenced by URL and commit only; no host or donor code is redistributed. Each belongs to its owner under
its own licence.
